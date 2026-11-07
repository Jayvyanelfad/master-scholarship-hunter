"""Tests for the unified Opportunity Hunter digest."""

from datetime import UTC, date, datetime
import unittest

from my_actor.language_rules import LanguageEngine
from my_actor.music_rules import MusicEngine
from my_actor.opportunity_digest import (
    SECTION_ORDER,
    build_digest_html,
    build_sections,
    digest_subject,
)
from my_actor.opportunity_extraction import RawOpportunity
from my_actor.opportunity_models import EvidenceProvenance
from my_actor.runner import EngineOutcome, RunResult
from my_actor.technology_rules import TechnologyEngine

TODAY = date(2030, 1, 1)
FETCHED = datetime(2029, 12, 20, 12, 0, tzinfo=UTC)


def _evidence(url: str):
    return (
        EvidenceProvenance(
            claim="fixture claim",
            source_url=url,
            source_type="reputable_job_board",
            retrieved_at=FETCHED,
            confidence="high",
        ),
    )


def tech(title: str, **overrides) -> RawOpportunity:
    fields = dict(
        title=title,
        organization="Example Labs",
        official_url="https://example.org/jobs/1",
        discovery_url="https://example.org/careers",
        fetched_at=FETCHED,
        description=(
            "Remote worldwide. Build LLM applications in Python. "
            "Salary USD 3000 per month. Entry level."
        ),
        location_text="Remote worldwide",
        country_text="Remote",
        compensation_text="USD 3000 per month",
        employment_text="Full-time junior engineer",
        deadline_text="Applications close 30 June 2030",
        eligibility_text="Open to applicants in India. Authorized to work in India.",
        skills_text="Python, LLM",
        experience_text="0-1 years experience",
        evidence=_evidence("https://example.org/jobs/1"),
    )
    fields.update(overrides)
    return RawOpportunity(**fields)


def music(title: str, **overrides) -> RawOpportunity:
    fields = dict(
        title=title,
        organization="Example Festival",
        official_url="https://example.org/music/1",
        discovery_url="https://example.org/open-calls",
        fetched_at=FETCHED,
        description=(
            "Open call for saxophone players. Performance fee, travel costs and "
            "accommodation provided."
        ),
        location_text="Lisbon",
        country_text="Portugal",
        compensation_text="Performance fee of EUR 1500",
        employment_text="Festival performance",
        deadline_text="Applications close 30 June 2030",
        eligibility_text="Open to musicians of all backgrounds.",
        skills_text="Saxophone, improvisation",
        support_text="Performance fee, travel costs, accommodation",
        evidence=_evidence("https://example.org/music/1"),
    )
    fields.update(overrides)
    return RawOpportunity(**fields)


def language(title: str, **overrides) -> RawOpportunity:
    fields = dict(
        title=title,
        organization="Example NGO",
        official_url="https://example.org/programme/1",
        discovery_url="https://example.org/careers",
        fetched_at=FETCHED,
        description=(
            "Remote worldwide bilingual role. English and French required. "
            "Salary EUR 2200 per month."
        ),
        location_text="Remote worldwide",
        country_text="Remote",
        compensation_text="Salary EUR 2200 per month",
        employment_text="Full-time programme assistant",
        deadline_text="Applications close 30 June 2030",
        eligibility_text="Open to applicants of all nationalities.",
        skills_text="Translation, localization",
        language_text="English, French",
        evidence=_evidence("https://example.org/programme/1"),
    )
    fields.update(overrides)
    return RawOpportunity(**fields)


def run_with(technology=(), music_records=(), language_records=()) -> RunResult:
    return RunResult(
        requested=("technology", "music", "language"),
        outcomes={
            "technology": EngineOutcome(
                engine="technology",
                evaluations=tuple(TechnologyEngine().evaluate(item, today=TODAY) for item in technology),
            ),
            "music": EngineOutcome(
                engine="music",
                evaluations=tuple(MusicEngine().evaluate(item, today=TODAY) for item in music_records),
            ),
            "language": EngineOutcome(
                engine="language",
                evaluations=tuple(LanguageEngine().evaluate(item, today=TODAY) for item in language_records),
            ),
        },
    )


def section(html: str, anchor: str) -> str:
    start = html.find(f'<section id="{anchor}">')
    if start < 0:
        return ""
    end = html.find("</section>", start)
    return html[start:end]


class EscapingTests(unittest.TestCase):
    def test_untrusted_title_is_escaped(self):
        html = build_digest_html(run=run_with(technology=(tech("<script>alert(1)</script>"),)))
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_untrusted_organization_is_escaped(self):
        html = build_digest_html(
            run=run_with(technology=(tech("Role", organization='"><img src=x onerror=1>'),))
        )
        self.assertNotIn("<img src=x", html)

    def test_non_http_links_are_not_rendered(self):
        html = build_digest_html(
            scholarships=[
                {
                    "title": "Suspicious scholarship",
                    "recommendation": "include",
                    "match_status": "strong_match",
                    "official_url": "javascript:alert(1)",
                }
            ]
        )
        self.assertNotIn("javascript:", html)

    def test_no_environment_secrets_are_embedded(self):
        html = build_digest_html(run=run_with(technology=(tech("Role"),)))
        self.assertNotIn("GMAIL", html)
        self.assertNotIn("APIFY_TOKEN", html)


class SectionRoutingTests(unittest.TestCase):
    def test_every_section_is_present(self):
        html = build_digest_html(run=run_with())
        for anchor, title in SECTION_ORDER:
            with self.subTest(section=anchor):
                self.assertIn(f'<section id="{anchor}">', html)

    def test_paid_remote_job_lands_in_section_two(self):
        html = build_digest_html(run=run_with(technology=(tech("Junior AI Engineer"),)))
        self.assertIn("Junior AI Engineer", section(html, "technology_jobs"))
        self.assertNotIn("Junior AI Engineer", section(html, "technology_internships"))

    def test_internship_lands_in_section_three(self):
        html = build_digest_html(
            run=run_with(
                technology=(
                    tech("AI Engineering Intern", employment_text="Internship", experience_text="No experience"),
                )
            )
        )
        self.assertIn("AI Engineering Intern", section(html, "technology_internships"))

    def test_paid_gig_lands_in_section_four(self):
        html = build_digest_html(run=run_with(music_records=(music("Saxophone Soloist"),)))
        self.assertIn("Saxophone Soloist", section(html, "saxophone_gigs"))

    def test_residency_lands_in_section_five(self):
        residency = music(
            "Contemporary Music Residency",
            description=(
                "Residency for creative musicians including saxophonists. Monthly "
                "stipend and accommodation provided."
            ),
            compensation_text="Monthly stipend",
            support_text="Monthly stipend, accommodation",
        )
        html = build_digest_html(run=run_with(music_records=(residency,)))
        self.assertIn("Contemporary Music Residency", section(html, "music_supported"))

    def test_bilingual_job_lands_in_section_six(self):
        html = build_digest_html(run=run_with(language_records=(language("Bilingual Programme Assistant"),)))
        self.assertIn("Bilingual Programme Assistant", section(html, "bilingual_jobs"))

    def test_fellowship_lands_in_section_seven(self):
        fellowship = language(
            "International Development Fellowship",
            description=(
                "Fellowship for African nationals. Monthly stipend, travel and "
                "accommodation provided. English and French working languages."
            ),
            compensation_text="Monthly stipend",
            employment_text="Fellowship",
            support_text="Monthly stipend, travel, accommodation",
            eligibility_text="Open to African nationals.",
            location_text="Geneva",
        )
        html = build_digest_html(run=run_with(language_records=(fellowship,)))
        self.assertIn("International Development Fellowship", section(html, "international"))


class VerificationSectionTests(unittest.TestCase):
    def _possible(self):
        return tech(
            "Junior AI Engineer",
            eligibility_text="Open to remote candidates.",
            description="Remote worldwide. Salary USD 3000 per month. Python.",
        )

    def test_possible_match_is_never_in_a_confirmed_section(self):
        html = build_digest_html(run=run_with(technology=(self._possible(),)))
        for anchor in ("technology_jobs", "technology_internships"):
            self.assertNotIn("Junior AI Engineer", section(html, anchor))
        self.assertIn("Junior AI Engineer", section(html, "needs_verification"))

    def test_possible_match_is_labelled_as_not_confirmed(self):
        html = build_digest_html(run=run_with(technology=(self._possible(),)))
        self.assertIn("Possible match only", section(html, "needs_verification"))


class RejectionSectionTests(unittest.TestCase):
    def test_rejected_opportunity_lists_its_reason(self):
        unpaid = tech(
            "Unpaid Marketing Intern",
            employment_text="Internship",
            compensation_text="Unpaid internship",
            description="Unpaid remote worldwide internship.",
        )
        html = build_digest_html(run=run_with(technology=(unpaid,)))
        rejected = section(html, "rejected")
        self.assertIn("Unpaid Marketing Intern", rejected)
        self.assertIn("unpaid", rejected.lower())
        self.assertNotIn("Unpaid Marketing Intern", section(html, "technology_jobs"))


class ScholarshipSectionTests(unittest.TestCase):
    def test_only_strict_scholarships_are_included(self):
        items = [
            {"title": "Strict", "recommendation": "include", "match_status": "strong_match"},
            {"title": "Weak", "recommendation": "review", "match_status": "possible_match"},
        ]
        sections = build_sections(scholarships=items)
        rendered = " ".join(sections.scholarships)
        self.assertIn("Strict", rendered)
        self.assertNotIn("Weak", rendered)


class SubjectTests(unittest.TestCase):
    def test_subject_counts_confirmed_and_pending(self):
        run = run_with(technology=(tech("Role"),), music_records=(music("Gig"),))
        sections = build_sections(run=run)
        subject = digest_subject(sections)
        self.assertIn("2 confirmed", subject)
        self.assertIn("needing verification", subject)

    def test_empty_digest_subject_is_safe(self):
        subject = digest_subject(build_sections(run=run_with()))
        self.assertIn("0 confirmed", subject)


class TrackingSectionTests(unittest.TestCase):
    def test_changed_and_expired_entries_are_listed(self):
        class Diff:
            new = ()
            changed = (("technology:abc", ("compensation_or_support",)),)
            expired = ("technology:def",)

        state = {
            "opportunities": {
                "technology:abc": {"opportunity": {"title": "Changed Role"}},
                "technology:def": {
                    "opportunity": {
                        "title": "Closed Role",
                        "application_deadline": "2029-01-01T00:00:00+00:00",
                    }
                },
            }
        }
        sections = build_sections(run=run_with(), tracking_state=state, tracking_diff=Diff())
        joined = " ".join(sections.recently_changed)
        self.assertIn("Changed Role", joined)
        self.assertIn("deadline passed", joined)


if __name__ == "__main__":
    unittest.main()
