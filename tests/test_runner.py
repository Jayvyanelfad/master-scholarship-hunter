"""Tests for engine selection, isolation and run output."""

from datetime import UTC, date, datetime
import unittest

from my_actor.opportunity_discovery import DiscoveryReport, SourceRun
from my_actor.opportunity_extraction import RawOpportunity
from my_actor.opportunity_models import EvidenceProvenance, MatchStatus
from my_actor.runner import (
    ALL_ENGINES,
    EngineOutcome,
    RunResult,
    run_engines,
    select_engines,
)

TODAY = date(2030, 1, 1)
FETCHED = datetime(2029, 12, 20, 12, 0, tzinfo=UTC)


def record(**overrides) -> RawOpportunity:
    fields = {
        "title": "Junior AI Engineer (Remote)",
        "organization": "Example Labs",
        "official_url": "https://example.org/jobs/1",
        "discovery_url": "https://example.org/careers",
        "fetched_at": FETCHED,
        "description": (
            "Remote worldwide. Build LLM applications in Python. Salary USD 3000 per month. "
            "Entry level, 0-1 years experience."
        ),
        "location_text": "Remote worldwide",
        "country_text": "Remote",
        "compensation_text": "USD 3000 per month",
        "employment_text": "Full-time junior engineer",
        "eligibility_text": "Open to applicants in India. Authorized to work in India.",
        "skills_text": "Python, LLM",
        "experience_text": "0-1 years experience",
        "evidence": (
            EvidenceProvenance(
                claim="Remote worldwide",
                source_url="https://example.org/jobs/1",
                source_type="reputable_job_board",
                retrieved_at=FETCHED,
                confidence="high",
            ),
        ),
    }
    fields.update(overrides)
    return RawOpportunity(**fields)


class FakeDiscoverer:
    def __init__(self, report: DiscoveryReport) -> None:
        self._report = report
        self.called = False

    def discover(self) -> DiscoveryReport:
        self.called = True
        return self._report


class ExplodingDiscoverer:
    def discover(self) -> DiscoveryReport:
        raise RuntimeError("network exploded")


def report_with(technology=(), music=(), language=()) -> DiscoveryReport:
    grouped = {}
    runs = []
    for engine, records in (
        ("technology", technology),
        ("music", music),
        ("language", language),
    ):
        if records:
            grouped[engine] = tuple(records)
            runs.append(
                SourceRun(
                    source_id=f"{engine}_fixture",
                    display_name=engine,
                    engine=engine,
                    pages_fetched=1,
                    records=len(records),
                )
            )
    return DiscoveryReport(records=tuple(technology) + tuple(music) + tuple(language),
                           sources=tuple(runs), grouped=grouped)


class SelectionTests(unittest.TestCase):
    def test_default_is_scholarships(self):
        self.assertEqual(select_engines(None), ("scholarships",))
        self.assertEqual(select_engines([]), ("scholarships",))

    def test_all_expands(self):
        self.assertEqual(select_engines(["all"]), ALL_ENGINES)

    def test_aliases_and_order(self):
        self.assertEqual(select_engines(["languages", "tech"]), ("language", "technology"))

    def test_duplicates_are_removed(self):
        self.assertEqual(select_engines(["music", "music"]), ("music",))

    def test_unknown_values_are_ignored(self):
        self.assertEqual(select_engines(["nonsense"]), ("scholarships",))


class EngineIsolationTests(unittest.TestCase):
    def test_scholarship_only_run_does_no_discovery(self):
        discoverer = FakeDiscoverer(report_with())
        result = run_engines(["scholarships"], discoverer=discoverer)
        self.assertFalse(discoverer.called)
        self.assertIn("scholarships", result.outcomes)
        self.assertEqual(result.outcome("scholarships").evaluations, ())

    def test_technology_records_only_reach_the_technology_engine(self):
        discoverer = FakeDiscoverer(report_with(technology=(record(),)))
        result = run_engines(["technology"], discoverer=discoverer, today=TODAY)
        self.assertEqual(len(result.outcome("technology").evaluations), 1)
        self.assertEqual(result.outcome("technology").strong[0].status, MatchStatus.STRONG_MATCH)
        self.assertNotIn("music", result.outcomes)

    def test_discovery_crash_is_reported_and_does_not_raise(self):
        result = run_engines(
            ["technology", "music"], discoverer=ExplodingDiscoverer(), today=TODAY
        )
        self.assertIn("Discovery failed", result.outcome("technology").error)
        self.assertIn("Discovery failed", result.outcome("music").error)

    def test_one_bad_record_does_not_discard_the_engine(self):
        good = record(official_url="https://example.org/jobs/good")
        bad = record(official_url="https://example.org/jobs/bad", title="")
        discoverer = FakeDiscoverer(report_with(technology=(good, bad)))
        result = run_engines(["technology"], discoverer=discoverer, today=TODAY)
        outcome = result.outcome("technology")
        self.assertEqual(len(outcome.evaluations), 2)

    def test_failed_engines_are_listed(self):
        result = RunResult(requested=("technology",), outcomes={
            "technology": EngineOutcome(engine="technology", error="boom")
        })
        self.assertEqual(result.failed_engines, ("technology",))


class RunOutputTests(unittest.TestCase):
    def test_counts_are_aggregated(self):
        rejected = record(
            title="Unpaid Intern",
            employment_text="Internship",
            compensation_text="Unpaid",
            description="Unpaid remote worldwide internship.",
        )
        discoverer = FakeDiscoverer(report_with(technology=(record(), rejected)))
        result = run_engines(["technology"], discoverer=discoverer, today=TODAY)
        self.assertEqual(result.counts()["strong_match"], 1)
        self.assertEqual(result.counts()["rejected"], 1)

    def test_records_are_dataset_shaped(self):
        discoverer = FakeDiscoverer(report_with(technology=(record(),)))
        result = run_engines(["technology"], discoverer=discoverer, today=TODAY)
        records = result.records()
        self.assertEqual(len(records), 1)
        item = records[0]
        self.assertEqual(item["record_type"], "opportunity")
        self.assertEqual(item["engine"], "technology")
        self.assertIn("opportunity", item)
        self.assertIn("gates", item)
        self.assertTrue(item["gates"])

    def test_diagnostics_cover_engines_and_discovery(self):
        discoverer = FakeDiscoverer(report_with(technology=(record(),)))
        result = run_engines(["technology"], discoverer=discoverer, today=TODAY)
        diagnostics = result.diagnostics()
        self.assertIn("technology", diagnostics["engines"])
        self.assertEqual(diagnostics["discovery"]["total_records"], 1)

    def test_empty_run_is_safe(self):
        result = run_engines(["music"], discoverer=FakeDiscoverer(report_with()), today=TODAY)
        self.assertEqual(result.outcome("music").evaluations, ())
        self.assertEqual(result.records(), [])

    def test_music_record_routes_to_music_engine(self):
        music = record(
            title="Saxophone Soloist — Contemporary Music Festival",
            description=(
                "Open call for saxophone players. Performance fee, travel and "
                "accommodation provided."
            ),
            skills_text="Saxophone, improvisation",
            support_text="Performance fee, travel, accommodation",
            compensation_text="Performance fee of EUR 1500",
            eligibility_text="Open to musicians of all backgrounds.",
        )
        discoverer = FakeDiscoverer(report_with(music=(music,)))
        result = run_engines(["music"], discoverer=discoverer, today=TODAY)
        outcome = result.outcome("music")
        self.assertEqual(len(outcome.evaluations), 1)
        self.assertEqual(outcome.evaluations[0].opportunity.category.value, "music_creative")


if __name__ == "__main__":
    unittest.main()
