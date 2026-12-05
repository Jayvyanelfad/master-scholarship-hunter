"""Tests for persistent tracking, change detection and expiry safety."""

from datetime import UTC, datetime, timedelta
import unittest

from my_actor.opportunity_tracking import (
    InMemoryTrackingRepository,
    empty_state,
    fingerprint,
    mark_reported,
    needs_report,
    reportable_entries,
    scholarship_notification_ids,
    update_state,
)

NOW = datetime(2030, 1, 1, tzinfo=UTC)
LATER = NOW + timedelta(days=1)


def opportunity(**overrides):
    data = {
        "identifier": "technology:abc",
        "title": "Junior AI Engineer",
        "organization": "Example Labs",
        "category": "technology_job",
        "match_status": "strong_match",
        "compensation_or_support": "USD 3000 per month",
        "eligibility_requirements": ["Skills: python"],
        "application_deadline": "2030-06-30T00:00:00+00:00",
        "last_verified_at": "2029-12-31T00:00:00+00:00",
    }
    data.update(overrides)
    return data


class NewOpportunityTests(unittest.TestCase):
    def test_first_update_marks_it_new(self):
        state, diff = update_state(None, [opportunity()], now=NOW)
        self.assertEqual(diff.new, ("technology:abc",))
        self.assertEqual(diff.total_tracked, 1)
        entry = state["opportunities"]["technology:abc"]
        self.assertEqual(entry["first_discovered"], NOW.isoformat())
        self.assertEqual(entry["pending_changes"], ["new"])

    def test_opportunity_without_identifier_is_skipped(self):
        _state, diff = update_state(None, [{"title": "no id"}], now=NOW)
        self.assertEqual(diff.new, ())
        self.assertEqual(diff.total_tracked, 0)


class ChangeDetectionTests(unittest.TestCase):
    def test_identical_opportunity_is_unchanged(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        _state, diff = update_state(state, [opportunity()], now=LATER)
        self.assertEqual(diff.unchanged, ("technology:abc",))
        self.assertEqual(diff.changed, ())

    def test_compensation_change_is_detected(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        _state, diff = update_state(
            state, [opportunity(compensation_or_support="USD 4000 per month")], now=LATER
        )
        kinds = dict(diff.changed)["technology:abc"]
        self.assertIn("compensation_or_support", kinds)

    def test_status_upgrade_is_recorded(self):
        state, _ = update_state(None, [opportunity(match_status="possible_match")], now=NOW)
        _state, diff = update_state(state, [opportunity(match_status="strong_match")], now=LATER)
        self.assertIn("match_status", dict(diff.changed)["technology:abc"])

    def test_eligibility_change_is_detected(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        _state, diff = update_state(
            state, [opportunity(eligibility_requirements=["Skills: python", "Languages: French"])],
            now=LATER,
        )
        self.assertIn("eligibility_requirements", dict(diff.changed)["technology:abc"])

    def test_first_discovered_survives_later_runs(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        state, _ = update_state(state, [opportunity()], now=LATER)
        self.assertEqual(state["opportunities"]["technology:abc"]["first_discovered"], NOW.isoformat())
        self.assertEqual(state["opportunities"]["technology:abc"]["last_seen"], LATER.isoformat())

    def test_quiet_opportunity_is_not_deleted(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        state, _ = update_state(state, [], now=LATER)
        self.assertIn("technology:abc", state["opportunities"])


class ExpiryTests(unittest.TestCase):
    def test_past_deadline_marks_expired(self):
        state, diff = update_state(
            None, [opportunity(application_deadline="2029-01-01T00:00:00+00:00")], now=NOW
        )
        self.assertIn("technology:abc", diff.expired)
        self.assertTrue(state["opportunities"]["technology:abc"]["expired"])

    def test_future_deadline_is_not_expired(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        self.assertFalse(state["opportunities"]["technology:abc"]["expired"])

    def test_missing_deadline_is_never_expired(self):
        state, diff = update_state(
            None, [opportunity(application_deadline=None)], now=NOW
        )
        self.assertEqual(diff.expired, ())
        self.assertFalse(state["opportunities"]["technology:abc"]["expired"])

    def test_unparseable_deadline_is_never_expired(self):
        state, _ = update_state(None, [opportunity(application_deadline="rolling")], now=NOW)
        self.assertFalse(state["opportunities"]["technology:abc"]["expired"])

    def test_expiry_is_reported_once(self):
        expired = opportunity(application_deadline="2029-01-01T00:00:00+00:00")
        state, diff = update_state(None, [expired], now=NOW)
        self.assertIn("technology:abc", diff.expired)
        _state, second = update_state(state, [expired], now=LATER)
        self.assertEqual(second.expired, ())


class ReportingTests(unittest.TestCase):
    def test_unreported_entry_needs_reporting(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        entry = state["opportunities"]["technology:abc"]
        self.assertTrue(needs_report(entry, now=NOW))

    def test_unchanged_recently_reported_entry_is_skipped(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        state = mark_reported(state, ["technology:abc"], now=NOW)
        entry = state["opportunities"]["technology:abc"]
        self.assertFalse(needs_report(entry, now=NOW + timedelta(days=1)))

    def test_changed_after_report_needs_reporting(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        state = mark_reported(state, ["technology:abc"], now=NOW)
        state, _ = update_state(
            state, [opportunity(compensation_or_support="USD 4000")], now=LATER
        )
        self.assertTrue(needs_report(state["opportunities"]["technology:abc"], now=LATER))

    def test_quiet_period_eventually_reports_again(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        state = mark_reported(state, ["technology:abc"], now=NOW)
        entry = state["opportunities"]["technology:abc"]
        self.assertTrue(needs_report(entry, now=NOW + timedelta(days=8), quiet_days=7))

    def test_reportable_entries_filters(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        self.assertEqual(len(reportable_entries(state, now=NOW)), 1)
        state = mark_reported(state, ["technology:abc"], now=NOW)
        self.assertEqual(len(reportable_entries(state, now=NOW + timedelta(days=1))), 0)

    def test_mark_reported_clears_pending_changes(self):
        state, _ = update_state(None, [opportunity()], now=NOW)
        state = mark_reported(state, ["technology:abc"], now=NOW)
        self.assertEqual(state["opportunities"]["technology:abc"]["pending_changes"], [])

    def test_no_empty_scholarship_digest_is_triggered(self):
        state, diff = update_state(None, [], now=NOW)
        self.assertEqual(scholarship_notification_ids(state, diff, now=NOW), ())

    def test_new_promising_scholarship_is_not_suppressed(self):
        scholarship = opportunity(identifier="scholarship:one", category="masters_scholarship", match_status="possible_match")
        state, diff = update_state(None, [scholarship], now=NOW)
        self.assertEqual(scholarship_notification_ids(state, diff, now=NOW), ("scholarship:one",))


class RepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_round_trip(self):
        repository = InMemoryTrackingRepository()
        state, _ = update_state(await repository.load(), [opportunity()], now=NOW)
        await repository.save(state)
        loaded = await repository.load()
        self.assertIn("technology:abc", loaded["opportunities"])

    async def test_saved_state_is_isolated_from_callers(self):
        repository = InMemoryTrackingRepository()
        state = empty_state()
        await repository.save(state)
        loaded = await repository.load()
        loaded["opportunities"]["x"] = {}
        self.assertNotIn("x", (await repository.load())["opportunities"])


class FingerprintTests(unittest.TestCase):
    def test_same_content_same_fingerprint(self):
        self.assertEqual(fingerprint(opportunity()), fingerprint(opportunity()))

    def test_different_content_different_fingerprint(self):
        self.assertNotEqual(
            fingerprint(opportunity()), fingerprint(opportunity(title="Other"))
        )

    def test_eligibility_order_does_not_matter(self):
        first = opportunity(eligibility_requirements=["a", "b"])
        second = opportunity(eligibility_requirements=["b", "a"])
        self.assertEqual(fingerprint(first), fingerprint(second))


if __name__ == "__main__":
    unittest.main()
