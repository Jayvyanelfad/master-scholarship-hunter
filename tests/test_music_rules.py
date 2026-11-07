"""Behavioral tests for the saxophone and creative opportunity engine."""

from datetime import UTC, date, datetime
import unittest

from my_actor.opportunity_extraction import RawOpportunity, SupportKind
from my_actor.opportunity_models import (
    EvidenceProvenance,
    MatchStatus,
    MusicCreativeDetails,
    OpportunityCategory,
)
from my_actor.music_rules import MusicEngine

TODAY = date(2030, 1, 1)
FETCHED = datetime(2029, 12, 20, 12, 0, tzinfo=UTC)


def evidence(*claims: str) -> tuple[EvidenceProvenance, ...]:
    return tuple(
        EvidenceProvenance(
            claim=claim,
            source_url="https://example.org/open-call",
            source_type="official_festival",
            retrieved_at=FETCHED,
            confidence="high",
        )
        for claim in claims
    )


def raw(**overrides) -> RawOpportunity:
    fields = {
        "title": "Saxophone Soloist — Contemporary Music Festival",
        "organization": "Example Contemporary Festival",
        "official_url": "https://example.org/open-call",
        "discovery_url": "https://example.org/opportunities",
        "fetched_at": FETCHED,
        "description": (
            "Open call for saxophone players, contemporary and improvised music. "
            "We provide a performance fee, travel costs and accommodation."
        ),
        "location_text": "Lisbon, Portugal",
        "country_text": "Portugal",
        "compensation_text": "Performance fee of EUR 1500",
        "employment_text": "Festival performance",
        "deadline_text": "Applications close 30 April 2030",
        "eligibility_text": "Open to musicians of all backgrounds. No formal qualification required.",
        "skills_text": "Saxophone, improvisation, contemporary music",
        "experience_text": "Volunteer and live performance experience welcome",
        "support_text": "Performance fee, travel costs, accommodation",
        "language_text": "English",
        "evidence": evidence(
            "Performance fee of EUR 1500", "Travel costs and accommodation provided",
            "Saxophone players invited to apply",
        ),
    }
    fields.update(overrides)
    return RawOpportunity(**fields)


class MusicStrongMatchTests(unittest.TestCase):
    def setUp(self):
        self.engine = MusicEngine()

    def test_paid_festival_gig_is_a_strong_match(self):
        result = self.engine.evaluate(raw(), today=TODAY)
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(result.opportunity.category, OpportunityCategory.MUSIC_CREATIVE)

    def test_support_is_classified_explicitly(self):
        details = self.engine.evaluate(raw(), today=TODAY).opportunity.category_details
        self.assertIsInstance(details, MusicCreativeDetails)
        for kind in (SupportKind.FEE, SupportKind.TRAVEL, SupportKind.ACCOMMODATION):
            self.assertIn(kind.value, details.support_classification)

    def test_supported_unpaid_exchange_can_still_be_strong(self):
        result = self.engine.evaluate(
            raw(
                title="International Artist Exchange — Saxophone",
                compensation_text="",
                description=(
                    "An artist exchange for saxophone players. Travel costs, "
                    "accommodation and meals are covered. No participation fee."
                ),
                support_text="Travel costs, accommodation and meals covered",
                deadline_text="Applications close 30 April 2030",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        details = result.opportunity.category_details
        self.assertIn("travel", details.support_classification)

    def test_residency_with_stipend_is_a_strong_match(self):
        result = self.engine.evaluate(
            raw(
                title="Contemporary Music Artist Residency",
                description=(
                    "Residency for creative musicians including saxophonists. "
                    "Monthly stipend, studio access and accommodation provided."
                ),
                compensation_text="Monthly stipend",
                support_text="Monthly stipend, studio access, accommodation",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)


class MusicRejectionTests(unittest.TestCase):
    def setUp(self):
        self.engine = MusicEngine()

    def test_exposure_only_opportunity_is_not_a_strong_match(self):
        result = self.engine.evaluate(
            raw(
                title="Saxophone Gig — Exposure Only",
                compensation_text="",
                description=(
                    "We offer great exposure and networking opportunity. "
                    "No payment and no travel support."
                ),
                support_text="Exposure and networking only",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)

    def test_opportunity_requiring_sheet_music_reading_is_rejected(self):
        result = self.engine.evaluate(
            raw(
                title="Orchestral Saxophone Audition",
                description=(
                    "Orchestral saxophone audition. Candidates must read sheet music "
                    "and demonstrate sight-reading. Performance fee paid."
                ),
                support_text="Performance fee",
                skills_text="Saxophone, sheet music reading, sight reading",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)
        self.assertEqual(result.gate("notation").status, "excluded")

    def test_classical_only_opportunity_is_not_automatically_rejected(self):
        result = self.engine.evaluate(
            raw(
                title="Classical Saxophone Ensemble",
                description=(
                    "Classical saxophone ensemble seeking players. Performance fee, "
                    "travel and accommodation provided. No sheet music requirement."
                ),
                support_text="Performance fee, travel, accommodation",
            ),
            today=TODAY,
        )
        self.assertIn(result.status, {MatchStatus.STRONG_MATCH, MatchStatus.POSSIBLE_MATCH})

    def test_violin_only_opportunity_is_rejected_as_wrong_instrument(self):
        result = self.engine.evaluate(
            raw(
                title="Violin Soloist — Chamber Festival",
                description="Seeking a violinist for a chamber music festival. Performance fee paid.",
                skills_text="Violin, chamber music",
                support_text="Performance fee",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)
        self.assertEqual(result.gate("instrument").status, "excluded")

    def test_expired_deadline_is_rejected(self):
        result = self.engine.evaluate(
            raw(deadline_text="Applications close 15 March 2029"), today=TODAY
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)


class MusicUnknownEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = MusicEngine()

    def test_unverified_diploma_prevents_strong_match_when_qualification_required(self):
        result = self.engine.evaluate(
            raw(
                description=(
                    "Saxophone position. A formal music qualification or music diploma "
                    "is required. Performance fee and travel provided."
                ),
                eligibility_text="Formal music qualification required.",
                support_text="Performance fee, travel",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(
            result.opportunity.category_details.music_qualification_required, "required"
        )
        self.assertEqual(result.gate("qualification").status, "unknown")

    def test_missing_support_information_prevents_strong_match(self):
        result = self.engine.evaluate(
            raw(
                compensation_text="",
                description="Open call for saxophone players at a contemporary festival.",
                support_text="",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)

    def test_no_evidence_cannot_reach_strong_match(self):
        result = self.engine.evaluate(raw(evidence=()), today=TODAY)
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)

    def test_gig_without_deadline_can_still_be_strong(self):
        result = self.engine.evaluate(raw(deadline_text=""), today=TODAY)
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertIsNone(result.opportunity.application_deadline)


class MusicClassificationTests(unittest.TestCase):
    def test_opportunity_kinds_are_distinguished(self):
        cases = {
            "Saxophone Soloist — Contemporary Music Festival": "festival",
            "Contemporary Music Artist Residency": "residency",
            "International Saxophone Competition": "competition",
            "Saxophone Audition — Big Band": "audition",
            "Creative Arts Mobility Grant": "grant",
            "International Artist Exchange — Saxophone": "exchange",
            "Saxophone Masterclass Workshop": "workshop",
            "Paid Saxophone Gig — Wedding Band": "gig",
        }
        engine = MusicEngine()
        for title, expected in cases.items():
            with self.subTest(title=title):
                result = engine.evaluate(raw(title=title), today=TODAY)
                self.assertEqual(
                    result.opportunity.category_details.opportunity_kind, expected
                )

    def test_exposure_is_never_described_as_compensation(self):
        result = MusicEngine().evaluate(
            raw(
                compensation_text="",
                description="Great exposure and networking opportunity for saxophonists.",
                support_text="Exposure only",
            ),
            today=TODAY,
        )
        self.assertNotEqual(
            result.opportunity.compensation_or_support.strip().lower(), "paid"
        )
        self.assertIn("unknown", result.opportunity.compensation_or_support.lower())


if __name__ == "__main__":
    unittest.main()
