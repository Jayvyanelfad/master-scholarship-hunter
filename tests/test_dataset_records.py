import asyncio
from datetime import UTC, datetime
from enum import StrEnum
import json
import unittest

from my_actor.dataset_records import (
    DatasetRecordError,
    DatasetPushReport,
    normalize_dataset_record,
    push_dataset_records,
    raise_if_all_dataset_pushes_failed,
)


def scholarship_record(**overrides):
    record = {
        "record_type": "scholarship",
        "title": "Evidence-backed computing scholarship",
        "url": "https://example.edu/scholarships/computing",
        "official_url": "https://example.edu/scholarships/computing",
        "funding_status": "verified_full",
        "nationality_match": "eligible",
        "degree_match": "eligible",
        "field_match": "eligible",
        "deadline_state": "active",
        "match_status": "strong_match",
        "match_score": 100,
        "profile_fit_score": 100,
        "degree_evidence": [{"url": "https://example.edu/degree", "claim": "Master's"}],
        "funding_evidence": [{"url": "https://example.edu/funding", "claim": "Tuition and stipend"}],
        "opportunity": {
            "identifier": "example-computing",
            "title": "Evidence-backed computing scholarship",
            "organization": "Example University",
            "official_url": "https://example.edu/scholarships/computing",
            "application_deadline": datetime(2027, 6, 30, tzinfo=UTC),
            "evidence": [{"url": "https://example.edu/funding", "retrieved_at": datetime(2026, 12, 6, tzinfo=UTC)}],
            "match_status": "strong_match",
            "category_details": {"tuition": "full", "stipend": "confirmed"},
        },
    }
    record.update(overrides)
    return record


class DatasetRecordNormalisationTests(unittest.TestCase):
    def test_fully_populated_scholarship_is_json_safe_and_schema_compatible(self):
        record = normalize_dataset_record(scholarship_record())
        self.assertEqual(record["opportunity"]["application_deadline"], "2027-06-30T00:00:00+00:00")
        self.assertEqual(record["opportunity"]["evidence"][0]["retrieved_at"], "2026-12-06T00:00:00+00:00")
        json.dumps(record, allow_nan=False)

    def test_missing_optional_fields_are_allowed(self):
        record = normalize_dataset_record({"record_type": "opportunity", "title": "Lead"})
        self.assertEqual(record, {"record_type": "opportunity", "title": "Lead"})

    def test_null_optional_values_are_omitted_without_changing_decisions(self):
        record = normalize_dataset_record(
            scholarship_record(
                application_deadline=None,
                opportunity={"title": "Lead", "application_deadline": None, "last_verified_at": None},
            )
        )
        self.assertNotIn("application_deadline", record)
        self.assertNotIn("application_deadline", record["opportunity"])
        self.assertEqual(record["funding_status"], "verified_full")
        self.assertEqual(record["nationality_match"], "eligible")

    def test_nested_evidence_and_normalized_opportunity_are_preserved(self):
        record = normalize_dataset_record(scholarship_record())
        self.assertEqual(record["funding_evidence"][0]["claim"], "Tuition and stipend")
        self.assertEqual(record["opportunity"]["category_details"]["stipend"], "confirmed")

    def test_non_scholarship_record_with_unknown_deadline_is_supported(self):
        record = normalize_dataset_record(
            {
                "record_type": "opportunity",
                "engine": "technology",
                "title": "Technology lead",
                "application_deadline": None,
                "opportunity": {"title": "Technology lead", "application_deadline": None},
                "gates": [{"name": "field", "status": "possible", "detail": "Needs verification"}],
            }
        )
        self.assertNotIn("application_deadline", record)
        self.assertNotIn("application_deadline", record["opportunity"])
        json.dumps(record, allow_nan=False)

    def test_non_json_safe_value_has_actionable_field_error(self):
        with self.assertRaisesRegex(DatasetRecordError, "field='match_score'"):
            normalize_dataset_record(scholarship_record(match_score=float("nan")))

    def test_enum_and_collection_values_are_serialized(self):
        class Status(StrEnum):
            VERIFIED = "verified"

        record = normalize_dataset_record(
            scholarship_record(
                verification_status=Status.VERIFIED,
                warnings=("official evidence retained",),
            )
        )
        self.assertEqual(record["verification_status"], "verified")
        self.assertEqual(record["warnings"], ["official evidence retained"])

    def test_invalid_declared_field_type_has_actionable_error(self):
        with self.assertRaisesRegex(DatasetRecordError, "expected integer, got str"):
            normalize_dataset_record(scholarship_record(match_score="100"))


class DatasetPushAccountingTests(unittest.IsolatedAsyncioTestCase):
    async def test_successful_push_accounting(self):
        received = []

        async def push(record):
            received.append(record)

        saved, report = await push_dataset_records([scholarship_record()], push, log_error=lambda _: None)
        self.assertEqual((report.attempted, report.saved, report.rejected), (1, 1, 0))
        self.assertEqual(saved, received)

    async def test_failed_push_accounting_and_false_success_prevention(self):
        async def fail(_record):
            raise RuntimeError("schema validation failed")

        _, report = await push_dataset_records([scholarship_record()], fail, log_error=lambda _: None)
        self.assertEqual((report.attempted, report.saved, report.rejected), (1, 0, 1))
        self.assertTrue(report.all_failed)
        with self.assertRaisesRegex(RuntimeError, "Dataset persistence failed"):
            raise_if_all_dataset_pushes_failed(report, context="test")

    async def test_partial_failure_is_reported_without_losing_successful_records(self):
        calls = 0

        async def sometimes_fail(_record):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("temporary platform failure")

        saved, report = await push_dataset_records(
            [scholarship_record(), scholarship_record(title="Second")], sometimes_fail, log_error=lambda _: None
        )
        self.assertEqual((report.attempted, report.saved, report.rejected), (2, 1, 1))
        self.assertFalse(report.all_failed)
        self.assertEqual(len(saved), 1)

    async def test_zero_candidate_run_is_not_a_dataset_failure(self):
        async def push(_record):
            self.fail("push must not be called")

        saved, report = await push_dataset_records([], push, log_error=lambda _: None)
        self.assertEqual(saved, [])
        self.assertEqual(report, DatasetPushReport())
        raise_if_all_dataset_pushes_failed(report, context="empty run")
