"""Behavioral tests for the English/French and international opportunity engine."""

from datetime import UTC, date, datetime
import unittest

from my_actor.opportunity_extraction import RawOpportunity, SupportKind
from my_actor.opportunity_models import (
    EvidenceProvenance,
    LanguageInternationalDetails,
    MatchStatus,
    OpportunityCategory,
)
from my_actor.language_rules import LanguageEngine

TODAY = date(2030, 1, 1)
FETCHED = datetime(2029, 12, 20, 12, 0, tzinfo=UTC)


def evidence(*claims: str) -> tuple[EvidenceProvenance, ...]:
    return tuple(
        EvidenceProvenance(
            claim=claim,
            source_url="https://example.org/programme",
            source_type="official_ngo",
            retrieved_at=FETCHED,
            confidence="high",
        )
        for claim in claims
    )


def raw(**overrides) -> RawOpportunity:
    fields = {
        "title": "Bilingual Programme Assistant (English/French)",
        "organization": "Example International NGO",
        "official_url": "https://example.org/programme",
        "discovery_url": "https://example.org/careers",
        "fetched_at": FETCHED,
        "description": (
            "Remote worldwide bilingual role supporting international programmes. "
            "English and French required. Salary EUR 2200 per month."
        ),
        "location_text": "Remote worldwide",
        "country_text": "Remote",
        "compensation_text": "Salary EUR 2200 per month",
        "employment_text": "Full-time programme assistant",
        "deadline_text": "Applications close 30 April 2030",
        "eligibility_text": "Open to applicants of all nationalities.",
        "skills_text": "Translation, localization, project support",
        "experience_text": "Entry level",
        "support_text": "",
        "language_text": "English, French",
        "evidence": evidence(
            "English and French required", "Salary EUR 2200 per month",
            "Remote worldwide",
        ),
    }
    fields.update(overrides)
    return RawOpportunity(**fields)


class LanguageStrongMatchTests(unittest.TestCase):
    def setUp(self):
        self.engine = LanguageEngine()

    def test_bilingual_remote_job_is_a_strong_match(self):
        result = self.engine.evaluate(raw(), today=TODAY)
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(result.opportunity.category, OpportunityCategory.LANGUAGE_INTERNATIONAL)

    def test_languages_and_kind_are_recorded(self):
        details = self.engine.evaluate(raw(), today=TODAY).opportunity.category_details
        self.assertIsInstance(details, LanguageInternationalDetails)
        self.assertIn("English", details.languages)
        self.assertIn("French", details.languages)
        self.assertEqual(details.opportunity_kind, "job")
        self.assertTrue(details.translation_or_localization_related)

    def test_fellowship_with_stipend_and_african_eligibility_is_strong(self):
        result = self.engine.evaluate(
            raw(
                title="International Development Fellowship",
                description=(
                    "Fellowship for African nationals. Monthly stipend, travel and "
                    "accommodation provided. Working languages English and French."
                ),
                compensation_text="Monthly stipend",
                employment_text="Fellowship",
                support_text="Monthly stipend, travel, accommodation",
                eligibility_text="Open to African nationals.",
                skills_text="Research, project support",
                location_text="Geneva, Switzerland",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(result.opportunity.category_details.opportunity_kind, "fellowship")

    def test_grant_for_francophone_african_applicants_is_strong(self):
        result = self.engine.evaluate(
            raw(
                title="Francophone Africa Translation Grant",
                description=(
                    "Grant for translators and localizers working in French and English "
                    "across Francophone Africa. Award of EUR 5000."
                ),
                compensation_text="Award of EUR 5000",
                employment_text="Grant",
                support_text="Grant of EUR 5000",
                eligibility_text="Open to applicants from Francophone African countries.",
                skills_text="Translation, localization",
                location_text="Remote",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(result.opportunity.category_details.opportunity_kind, "grant")

    def test_cultural_exchange_with_travel_support_is_strong(self):
        result = self.engine.evaluate(
            raw(
                title="Francophone Cultural Exchange Programme",
                description=(
                    "Cultural exchange for young professionals from Benin, Togo and India. "
                    "Travel costs and accommodation are covered."
                ),
                compensation_text="",
                employment_text="Cultural exchange",
                support_text="Travel costs and accommodation covered",
                eligibility_text="Open to applicants from Benin and India.",
                skills_text="",
                location_text="Cotonou, Benin",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(
            result.opportunity.category_details.opportunity_kind, "cultural_programme"
        )


class LanguageRejectionTests(unittest.TestCase):
    def setUp(self):
        self.engine = LanguageEngine()

    def test_unpaid_bilingual_internship_is_rejected(self):
        result = self.engine.evaluate(
            raw(
                title="Bilingual Communications Intern",
                employment_text="Internship",
                compensation_text="Unpaid internship",
                description="Unpaid internship. Remote worldwide. English and French required.",
                support_text="",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)

    def test_on_site_bilingual_job_is_rejected_because_relocation_is_refused(self):
        result = self.engine.evaluate(
            raw(
                location_text="Paris, France - on-site",
                description="On-site programme assistant role in Paris. English and French required. Salary EUR 2500 per month.",
                eligibility_text="Open to all nationalities.",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)

    def test_language_the_applicant_lacks_is_rejected(self):
        result = self.engine.evaluate(
            raw(
                title="German Speaking Programme Assistant",
                description="Fluent German required. Remote worldwide. Salary EUR 2000 per month.",
                language_text="German",
                skills_text="Project support",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)
        self.assertEqual(result.gate("language_match").status, "excluded")

    def test_country_restricted_fellowship_is_rejected(self):
        result = self.engine.evaluate(
            raw(
                title="International Fellowship",
                description="Fellowship with stipend and travel. US citizens only.",
                eligibility_text="US citizens only.",
                employment_text="Fellowship",
                support_text="Stipend, travel",
                location_text="Washington, United States",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)
        self.assertEqual(result.gate("country_eligibility").status, "excluded")

    def test_expired_deadline_is_rejected(self):
        result = self.engine.evaluate(
            raw(deadline_text="Applications close 15 March 2029"), today=TODAY
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)


class LanguageUnknownEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = LanguageEngine()

    def test_certified_translator_requirement_prevents_strong_match(self):
        result = self.engine.evaluate(
            raw(
                title="Certified Translator (French to English)",
                description=(
                    "Remote worldwide. Must be a certified translator or accredited "
                    "interpreter with a translation degree. Salary EUR 2600 per month."
                ),
                eligibility_text="Certified translator required.",
                skills_text="Translation",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(result.gate("translation_credential").status, "unknown")

    def test_does_not_claim_the_applicant_is_a_certified_translator(self):
        result = self.engine.evaluate(raw(), today=TODAY)
        self.assertNotIn(
            "certified",
            " ".join(result.opportunity.match_reasons).lower(),
        )

    def test_unknown_language_requirement_prevents_strong_match(self):
        result = self.engine.evaluate(
            raw(
                title="International Programme Officer",
                employment_text="Full-time position",
                language_text="",
                description="Remote worldwide programme role. Salary EUR 2000 per month.",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)

    def test_fellowship_without_support_prevents_strong_match(self):
        result = self.engine.evaluate(
            raw(
                title="International Fellowship",
                employment_text="Fellowship",
                compensation_text="",
                support_text="",
                description=(
                    "Fellowship for African nationals. English and French working languages. "
                    "Unpaid, no stipend."
                ),
                eligibility_text="Open to African nationals.",
                location_text="Geneva",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)

    def test_no_evidence_cannot_reach_strong_match(self):
        result = self.engine.evaluate(raw(evidence=()), today=TODAY)
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)


class LanguageClassificationTests(unittest.TestCase):
    def test_kinds_are_distinguished(self):
        cases = {
            "Bilingual Programme Assistant": "job",
            "Bilingual Communications Internship": "internship",
            "International Development Fellowship": "fellowship",
            "Francophone Translation Grant": "grant",
            "Francophone Cultural Exchange": "cultural_programme",
            "Volunteer French Language Assistant": "volunteer",
        }
        engine = LanguageEngine()
        for title, expected in cases.items():
            with self.subTest(title=title):
                result = engine.evaluate(raw(title=title), today=TODAY)
                self.assertEqual(
                    result.opportunity.category_details.opportunity_kind, expected
                )

    def test_fon_is_not_treated_as_a_required_opportunity_language(self):
        details = LanguageEngine().evaluate(raw(), today=TODAY).opportunity.category_details
        self.assertNotIn("Fon", details.languages)


if __name__ == "__main__":
    unittest.main()
