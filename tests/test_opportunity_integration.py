"""Compatibility tests for attaching normalized opportunities to dataset records.

The legacy scholarship record must keep every field it has today.  The
normalized representation is added alongside it, never in place of it, so
existing consumers (emailer, dashboards) keep working.
"""

from datetime import UTC, datetime
import json
import unittest

from my_actor.opportunity_bridge import (
    attach_normalized_opportunity,
    opportunity_to_record,
)
from my_actor.opportunity_models import MatchStatus, OpportunityCategory

LEGACY_FIELDS = (
    "record_type", "title", "url", "discovery_url", "official_url", "canonical_url",
    "source_id", "source_name", "source_provenance", "verification_status",
    "degree_requirements", "field_requirements", "nationality_requirements",
    "funding", "cgpa_requirements", "provider", "discovery_evidence",
    "official_evidence", "discovery_timestamp", "verification_timestamp",
    "student_profile", "match_status", "match_score", "recommendation",
    "reasons", "warnings", "profile_version", "profile_rule",
    "funding_status", "nationality_match", "destination_match",
    "application_from_abroad", "residence_match", "deadline_state", "deadlines",
    "degree_match", "field_match", "cgpa_match", "destination",
    "profile_requirements_missing",
)


def legacy_record(**overrides):
    record = {
        "record_type": "scholarship",
        "title": "DAAD Master's Scholarship",
        "url": "https://www.daad.de/en/scholarship",
        "discovery_url": "https://www.wemakescholars.com/daad",
        "official_url": "https://www.daad.de/en/scholarship",
        "canonical_url": "https://www.wemakescholars.com/daad",
        "source_id": "daad",
        "source_name": "DAAD",
        "source_provenance": [{"source_id": "daad", "role": "verification"}],
        "verification_status": "verified",
        "provider": "DAAD",
        "destination": "Germany",
        "degree_requirements": "Master's",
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
        "match_status": "strong_match",
        "match_score": 100,
        "recommendation": "include",
        "reasons": ["Benefits explicitly cover tuition and living/stipend support."],
        "warnings": ["No residence eligibility rule was stated."],
        "profile_requirements_missing": [],
        "profile_version": "evidence-v3",
        "profile_rule": "Master's only",
        "discovery_evidence": {},
        "official_evidence": {},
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
        "student_profile": {"nationality": "Benin"},
        "discovery_timestamp": "2026-02-28T18:00:00+00:00",
        "verification_timestamp": "2026-03-01T09:30:00+00:00",
    }
    record.update(overrides)
    return record


class BackwardCompatibilityTests(unittest.TestCase):
    def test_every_legacy_field_survives_attachment(self):
        record = attach_normalized_opportunity(legacy_record())
        for name in LEGACY_FIELDS:
            self.assertIn(name, record, name)

    def test_legacy_values_are_not_modified(self):
        original = legacy_record()
        record = attach_normalized_opportunity(dict(original))
        for name, value in original.items():
            self.assertEqual(record[name], value, name)

    def test_normalized_opportunity_is_added_alongside(self):
        record = attach_normalized_opportunity(legacy_record())
        opportunity = record["opportunity"]
        self.assertIsInstance(opportunity, dict)
        self.assertEqual(opportunity["category"], OpportunityCategory.MASTERS_SCHOLARSHIP.value)
        self.assertEqual(opportunity["match_status"], MatchStatus.STRONG_MATCH.value)

    def test_attached_opportunity_is_json_serializable(self):
        record = attach_normalized_opportunity(legacy_record())
        encoded = json.dumps(record)
        self.assertIn("opportunity", encoded)

    def test_attachment_is_idempotent(self):
        once = attach_normalized_opportunity(legacy_record())
        twice = attach_normalized_opportunity(dict(once))
        self.assertEqual(once["opportunity"], twice["opportunity"])


class DowngradeSafetyTests(unittest.TestCase):
    def test_legacy_strong_match_is_downgraded_when_unproven(self):
        record = attach_normalized_opportunity(
            legacy_record(funding_status="unknown", verification_status="unverified")
        )
        # The legacy record keeps its own status; the normalized view refuses
        # to repeat an unproven claim.
        self.assertEqual(record["match_status"], "strong_match")
        self.assertNotEqual(
            record["opportunity"]["match_status"], MatchStatus.STRONG_MATCH.value
        )
        self.assertEqual(record["opportunity"]["match_status"], "needs_verification")

    def test_bridge_never_upgrades_a_possible_match(self):
        record = attach_normalized_opportunity(
            legacy_record(match_status="possible_match", funding_status="unknown")
        )
        self.assertNotEqual(
            record["opportunity"]["match_status"], MatchStatus.STRONG_MATCH.value
        )

    def test_unknown_eligibility_stays_unknown_in_the_normalized_view(self):
        record = attach_normalized_opportunity(
            legacy_record(nationality_match="unknown", match_status="possible_match")
        )
        self.assertEqual(
            record["opportunity"]["category_details"]["nationality_eligibility"], "unknown"
        )


class AttachmentFailureTests(unittest.TestCase):
    def test_unbridgeable_record_is_returned_unchanged_without_an_opportunity(self):
        record = legacy_record(destination="")
        record.pop("verification_timestamp")
        record.pop("discovery_timestamp")
        result = attach_normalized_opportunity(record)
        self.assertNotIn("opportunity", result)
        self.assertEqual(result["title"], "DAAD Master's Scholarship")
        self.assertTrue(result.get("opportunity_error"))

    def test_attachment_never_raises_for_missing_urls(self):
        record = legacy_record(official_url="", url="", discovery_url="")
        result = attach_normalized_opportunity(record)
        self.assertNotIn("opportunity", result)
        self.assertIn("opportunity_error", result)


class SerializationTests(unittest.TestCase):
    def test_record_uses_iso_timestamps_and_plain_types(self):
        opportunity = attach_normalized_opportunity(legacy_record())["opportunity"]
        self.assertIsInstance(opportunity["last_verified_at"], str)
        self.assertIsInstance(opportunity["match_reasons"], list)
        self.assertIsInstance(opportunity["missing_evidence"], list)
        self.assertIsInstance(opportunity["evidence"], list)
        self.assertTrue(opportunity["evidence"])
        sample = opportunity["evidence"][0]
        self.assertIsInstance(sample["retrieved_at"], str)

    def test_deadline_is_serialized_as_iso_string(self):
        opportunity = attach_normalized_opportunity(legacy_record())["opportunity"]
        self.assertEqual(opportunity["application_deadline"], "2027-06-30T00:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
