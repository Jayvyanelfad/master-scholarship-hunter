"""Contract tests for the legacy-scholarship to Opportunity bridge.

The bridge is the only supported way to express an already-evaluated
scholarship record in the shared, category-aware contract.  It must be
faithful: it never upgrades a match, never invents a URL or a timestamp, and
never converts an unknown eligibility answer into a positive one.
"""

from datetime import UTC, date, datetime
import unittest

from my_actor.opportunity_bridge import (
    UnsupportedRecordError,
    opportunity_from_scholarship_record,
)
from my_actor.opportunity_models import (
    MatchStatus,
    Opportunity,
    OpportunityCategory,
    ScholarshipDetails,
    WorkArrangement,
)
from my_actor.profile_rules import evaluate_scholarship

VERIFIED_AT = "2026-03-01T09:30:00+00:00"
DISCOVERED_AT = "2026-02-28T18:00:00+00:00"


def evaluated_record(**overrides):
    record = {
        "record_type": "scholarship",
        "title": "DAAD Master's Scholarship in Computer Science",
        "url": "https://www.daad.de/en/scholarship",
        "discovery_url": "https://www.wemakescholars.com/daad",
        "official_url": "https://www.daad.de/en/scholarship",
        "canonical_url": "https://www.wemakescholars.com/daad",
        "source_id": "daad",
        "source_name": "DAAD",
        "provider": "DAAD",
        "destination": "Germany",
        "degree_requirements": "Master's degree programme",
        "field_requirements": "Computer Science",
        "nationality_requirements": "All countries",
        "funding": "Full tuition fees and monthly stipend",
        "cgpa_requirements": "",
        "degree_match": "eligible",
        "field_match": "eligible",
        "funding_status": "verified_full",
        "nationality_match": "eligible",
        "destination_match": "eligible",
        "application_from_abroad": "eligible",
        "residence_match": "unknown",
        "cgpa_match": "unknown",
        "deadline_state": "upcoming",
        "deadlines": ["2027-06-30"],
        "verification_status": "verified",
        "match_status": "strong_match",
        "match_score": 100,
        "recommendation": "include",
        "reasons": [
            "Structured degree field includes Master's study.",
            "Benefits explicitly cover tuition and living/stipend support.",
        ],
        "warnings": ["No residence eligibility rule was stated."],
        "profile_requirements_missing": [],
        "degree_evidence": [
            {
                "claim": "Structured degree field includes Master's study.",
                "source_url": "https://www.daad.de/en/scholarship",
                "source_type": "official_government",
                "confidence": "high",
            }
        ],
        "funding_evidence": [
            {
                "claim": "Benefits explicitly cover tuition and living/stipend support.",
                "source_url": "https://www.daad.de/en/scholarship",
                "source_type": "official_government",
                "confidence": "high",
            }
        ],
        "discovery_timestamp": DISCOVERED_AT,
        "verification_timestamp": VERIFIED_AT,
    }
    record.update(overrides)
    return record


class ScholarshipBridgeTests(unittest.TestCase):
    def test_verified_record_becomes_a_masters_scholarship_opportunity(self):
        opportunity = opportunity_from_scholarship_record(evaluated_record())
        self.assertIsInstance(opportunity, Opportunity)
        self.assertEqual(opportunity.category, OpportunityCategory.MASTERS_SCHOLARSHIP)
        self.assertEqual(opportunity.match_status, MatchStatus.STRONG_MATCH)
        self.assertEqual(opportunity.organization, "DAAD")
        self.assertEqual(opportunity.country, "Germany")
        self.assertEqual(opportunity.work_arrangement, WorkArrangement.NOT_APPLICABLE)
        self.assertEqual(opportunity.official_url, "https://www.daad.de/en/scholarship")
        self.assertEqual(opportunity.discovery_url, "https://www.wemakescholars.com/daad")

    def test_scholarship_details_mirror_the_legacy_gates(self):
        details = opportunity_from_scholarship_record(evaluated_record()).category_details
        self.assertIsInstance(details, ScholarshipDetails)
        self.assertTrue(details.full_tuition_verified)
        self.assertTrue(details.living_support_verified)
        self.assertEqual(details.nationality_eligibility, "eligible")
        self.assertEqual(details.destination_eligibility, "eligible")
        self.assertEqual(details.application_location_eligibility, "eligible")

    def test_deadline_is_parsed_from_the_evaluated_deadline_list(self):
        opportunity = opportunity_from_scholarship_record(evaluated_record())
        self.assertEqual(
            opportunity.application_deadline, datetime(2027, 6, 30, tzinfo=UTC)
        )

    def test_expired_or_unknown_deadline_is_not_invented(self):
        expired = opportunity_from_scholarship_record(
            evaluated_record(deadline_state="expired", match_status="rejected")
        )
        unknown = opportunity_from_scholarship_record(
            evaluated_record(deadline_state="unknown", deadlines=[], match_status="possible_match")
        )
        self.assertIsNone(expired.application_deadline)
        self.assertIsNone(unknown.application_deadline)

    def test_evidence_preserves_source_url_and_retrieval_time(self):
        opportunity = opportunity_from_scholarship_record(evaluated_record())
        self.assertEqual(len(opportunity.evidence), 2)
        first = opportunity.evidence[0]
        self.assertEqual(first.source_url, "https://www.daad.de/en/scholarship")
        self.assertEqual(first.source_type, "official_government")
        self.assertEqual(first.confidence, "high")
        self.assertEqual(first.retrieved_at, datetime(2026, 3, 1, 9, 30, tzinfo=UTC))

    def test_identifier_is_deterministic_and_url_specific(self):
        first = opportunity_from_scholarship_record(evaluated_record())
        again = opportunity_from_scholarship_record(evaluated_record())
        other = opportunity_from_scholarship_record(
            evaluated_record(official_url="https://www.daad.de/en/other", url="https://www.daad.de/en/other")
        )
        self.assertEqual(first.identifier, again.identifier)
        self.assertNotEqual(first.identifier, other.identifier)

    def test_residence_unknown_is_kept_as_an_unresolved_note_only(self):
        opportunity = opportunity_from_scholarship_record(evaluated_record())
        self.assertEqual(opportunity.missing_evidence, ())
        self.assertIn("No residence eligibility rule was stated.", opportunity.unresolved_notes)


class ScholarshipBridgeFidelityTests(unittest.TestCase):
    def test_possible_match_stays_possible_and_keeps_unknowns_unknown(self):
        record = evaluated_record(
            match_status="possible_match",
            funding_status="unknown",
            nationality_match="unknown",
            verification_status="unverified",
        )
        opportunity = opportunity_from_scholarship_record(record)
        self.assertEqual(opportunity.match_status, MatchStatus.POSSIBLE_MATCH)
        self.assertEqual(opportunity.category_details.nationality_eligibility, "unknown")
        self.assertFalse(opportunity.category_details.full_tuition_verified)
        self.assertTrue(
            any("full tuition" in item.lower() for item in opportunity.missing_evidence)
        )

    def test_rejected_record_stays_rejected(self):
        record = evaluated_record(match_status="rejected", funding_status="excluded")
        opportunity = opportunity_from_scholarship_record(record)
        self.assertEqual(opportunity.match_status, MatchStatus.REJECTED)

    def test_unknown_legacy_status_becomes_needs_verification_not_strong(self):
        for status in ("", None, "unclassified", "needs_verification"):
            with self.subTest(status=status):
                opportunity = opportunity_from_scholarship_record(
                    evaluated_record(match_status=status, verification_status="unverified")
                )
                self.assertEqual(opportunity.match_status, MatchStatus.NEEDS_VERIFICATION)

    def test_legacy_strong_match_is_downgraded_when_a_gate_is_unverified(self):
        record = evaluated_record(funding_status="unknown", verification_status="unverified")
        opportunity = opportunity_from_scholarship_record(record)
        self.assertEqual(opportunity.match_status, MatchStatus.NEEDS_VERIFICATION)
        self.assertTrue(
            any("strong match" in note.lower() for note in opportunity.unresolved_notes)
        )

    def test_missing_profile_requirements_are_reported_as_missing_evidence(self):
        record = evaluated_record(
            match_status="possible_match",
            profile_requirements_missing=["work_experience"],
        )
        opportunity = opportunity_from_scholarship_record(record)
        self.assertIn("work_experience", opportunity.missing_evidence)

    def test_record_without_any_usable_url_is_rejected(self):
        with self.assertRaises(UnsupportedRecordError):
            opportunity_from_scholarship_record(
                evaluated_record(url="", official_url="", discovery_url="", canonical_url="")
            )

    def test_record_without_a_usable_timestamp_is_rejected(self):
        with self.assertRaises(UnsupportedRecordError):
            opportunity_from_scholarship_record(
                evaluated_record(verification_timestamp="", discovery_timestamp="")
            )

    def test_non_scholarship_record_type_is_rejected(self):
        with self.assertRaises(UnsupportedRecordError):
            opportunity_from_scholarship_record(evaluated_record(record_type="technology_job"))


class ScholarshipBridgeEndToEndTests(unittest.TestCase):
    def test_strict_matcher_output_survives_the_bridge_unchanged(self):
        today = date(2030, 1, 1)
        evaluated = evaluate_scholarship(
            title="Golden scholarship",
            url="https://www.daad.de/en/golden",
            source_type="official_government",
            degree="Master's",
            field="Computer Science",
            funding="full tuition fees and monthly stipend",
            nationality="all countries",
            destination="Germany",
            application_location="international applicants",
            deadline="30 June 2035",
            verification_status="verified",
            today=today,
        )
        self.assertEqual(evaluated["match_status"], "strong_match")
        record = evaluated_record(
            **evaluated,
            official_url="https://www.daad.de/en/golden",
            url="https://www.daad.de/en/golden",
        )
        opportunity = opportunity_from_scholarship_record(record)
        self.assertEqual(opportunity.match_status, MatchStatus.STRONG_MATCH)
        self.assertEqual(
            opportunity.category_details.nationality_eligibility, "eligible"
        )


if __name__ == "__main__":
    unittest.main()
