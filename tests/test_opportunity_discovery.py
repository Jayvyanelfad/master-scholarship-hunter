"""Tests for source orchestration: isolation, dedup, pacing and diagnostics."""

from datetime import UTC, datetime
import unittest

from my_actor.opportunity_adapters.base import DiscoveryPage, OpportunityAdapter
from my_actor.opportunity_adapters.resartis import ResArtisAdapter
from my_actor.opportunity_discovery import (
    DiscoveryReport,
    FetchResult,
    OpportunityDiscoverer,
    _disallowed_paths,
)
from my_actor.opportunity_extraction import RawOpportunity
from my_actor.opportunity_models import EvidenceProvenance

NOW = datetime(2030, 1, 1, tzinfo=UTC)


def make_record(title: str, url: str) -> RawOpportunity:
    return RawOpportunity(
        title=title,
        organization="Example",
        official_url=url,
        discovery_url=url,
        fetched_at=NOW,
        evidence=(
            EvidenceProvenance(
                claim="fixture",
                source_url=url,
                source_type="reputable_job_board",
                retrieved_at=NOW,
                confidence="medium",
            ),
        ),
    )


class StaticAdapter(OpportunityAdapter):
    """Adapter that returns fixed records for a fixed URL."""

    def __init__(self, records: tuple[RawOpportunity, ...], **kwargs) -> None:
        defaults = dict(
            source_id="static",
            display_name="Static",
            engine="technology",
            discovery_urls=("https://static.example/feed",),
            source_type="reputable_job_board",
        )
        defaults.update(kwargs)
        super().__init__(**defaults)
        self._records = records

    def parse_page(self, payload, url, *, fetched_at):
        return DiscoveryPage(records=self._records)


class FollowAdapter(OpportunityAdapter):
    """Adapter with a listing page that points at detail pages."""

    def __init__(self, records: tuple[RawOpportunity, ...], **kwargs) -> None:
        defaults = dict(
            source_id="follow",
            display_name="Follow",
            engine="music",
            discovery_urls=("https://follow.example/list",),
            source_type="official_cultural_organisation",
            max_records=2,
            max_pages=3,
        )
        defaults.update(kwargs)
        super().__init__(**defaults)
        self._records = records

    def parse_page(self, payload, url, *, fetched_at):
        if url.endswith("/list"):
            return DiscoveryPage(
                follow_urls=("https://follow.example/detail/1", "https://follow.example/detail/2")
            )
        index = 0 if url.endswith("/1") else 1
        return DiscoveryPage(records=(self._records[index],))


class PageBudgetAdapter(OpportunityAdapter):
    """Adapter whose listing produces one detail URL per page."""

    def __init__(self, **kwargs) -> None:
        defaults = dict(
            source_id="page-budget",
            display_name="Page budget",
            engine="technology",
            discovery_urls=("https://budget.example/page/0",),
            max_records=10,
            max_pages=3,
        )
        defaults.update(kwargs)
        super().__init__(**defaults)

    def parse_page(self, payload, url, *, fetched_at):
        index = int(url.rsplit("/", 1)[-1])
        host = url.split("/", 3)[2]
        return DiscoveryPage(
            records=(make_record(f"Page {index}", f"https://{host}/record/{index}"),),
            follow_urls=(f"https://budget.example/page/{index + 1}",)
            if index < 3
            else (),
        )


def fetcher_for(mapping: dict[str, FetchResult]):
    calls: list[str] = []

    def fetch(url: str) -> FetchResult:
        calls.append(url)
        return mapping.get(url, FetchResult(url=url, error="HTTP 404"))

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


class DiscoveryTests(unittest.TestCase):
    def test_records_are_collected_per_engine(self):
        adapter = StaticAdapter((make_record("Job", "https://static.example/1"),))
        fetcher = fetcher_for(
            {"https://static.example/feed": FetchResult(url="x", payload="payload", status=200)}
        )
        report = OpportunityDiscoverer(
            [adapter], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        self.assertEqual(len(report.records), 1)
        self.assertEqual(len(report.by_engine()["technology"]), 1)

    def test_unreachable_source_is_isolated(self):
        good = StaticAdapter(
            (make_record("Job", "https://static.example/1"),), source_id="good"
        )
        bad = StaticAdapter(
            (), source_id="bad", discovery_urls=("https://bad.example/feed",)
        )
        fetcher = fetcher_for(
            {"https://static.example/feed": FetchResult(url="x", payload="p", status=200)}
        )
        report = OpportunityDiscoverer(
            [bad, good], fetcher=fetcher, sleep=lambda _s: None
        ).discover()

        self.assertEqual(len(report.records), 1)
        bad_run = next(run for run in report.sources if run.source_id == "bad")
        self.assertTrue(bad_run.errors)
        self.assertFalse(bad_run.ok)

    def test_parser_crash_does_not_stop_other_sources(self):
        class Exploding(StaticAdapter):
            def parse_page(self, payload, url, *, fetched_at):
                raise ValueError("boom")

        exploding = Exploding((), source_id="exploding")
        good = StaticAdapter(
            (make_record("Job", "https://static.example/1"),), source_id="good"
        )
        fetcher = fetcher_for(
            {
                "https://static.example/feed": FetchResult(url="x", payload="p", status=200),
                "https://static.example/feed2": FetchResult(url="x", payload="p", status=200),
            }
        )
        exploding.discovery_urls = ("https://static.example/feed2",)
        report = OpportunityDiscoverer(
            [exploding, good], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        self.assertEqual(len(report.records), 1)
        run = next(run for run in report.sources if run.source_id == "exploding")
        self.assertTrue(any("parse failed" in error for error in run.errors))

    def test_duplicate_urls_across_sources_are_collapsed(self):
        record = make_record("Job", "https://example.com/same")
        first = StaticAdapter((record,), source_id="first")
        second = StaticAdapter((record,), source_id="second")
        fetcher = fetcher_for(
            {"https://static.example/feed": FetchResult(url="x", payload="p", status=200)}
        )
        report = OpportunityDiscoverer(
            [first, second], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        self.assertEqual(len(report.records), 1)

    def test_disabled_source_is_reported_not_fetched(self):
        adapter = StaticAdapter(
            (), source_id="off", enabled=False, status_reason="Endpoint removed."
        )
        fetcher = fetcher_for({})
        report = OpportunityDiscoverer(
            [adapter], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        run = report.sources[0]
        self.assertFalse(run.attempted)
        self.assertEqual(run.skipped_reason, "Endpoint removed.")
        self.assertEqual(fetcher.calls, [])

    def test_politeness_delay_is_applied_per_fetch(self):
        adapter = StaticAdapter(
            (make_record("Job", "https://static.example/1"),), delay_seconds=1.5
        )
        fetcher = fetcher_for(
            {"https://static.example/feed": FetchResult(url="x", payload="p", status=200)}
        )
        slept: list[float] = []
        OpportunityDiscoverer(
            [adapter], fetcher=fetcher, sleep=slept.append
        ).discover()
        self.assertEqual(slept, [1.5])

    def test_follow_urls_are_visited_within_budget(self):
        records = (
            make_record("First", "https://follow.example/detail/1"),
            make_record("Second", "https://follow.example/detail/2"),
        )
        adapter = FollowAdapter(records)
        fetcher = fetcher_for(
            {
                "https://follow.example/robots.txt": FetchResult(url="x", status=404),
                "https://follow.example/list": FetchResult(url="x", payload="list", status=200),
                "https://follow.example/detail/1": FetchResult(url="x", payload="d1", status=200),
                "https://follow.example/detail/2": FetchResult(url="x", payload="d2", status=200),
            }
        )
        report = OpportunityDiscoverer(
            [adapter], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        self.assertEqual(len(report.records), 2)

    def test_zero_page_limit_fetches_nothing(self):
        adapter = PageBudgetAdapter(max_pages=0)
        fetcher = fetcher_for({})
        report = OpportunityDiscoverer(
            [adapter], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        run = report.sources[0]
        self.assertEqual(run.pages_fetched, 0)
        self.assertEqual(run.records, 0)
        self.assertEqual(run.urls_skipped, 1)
        self.assertEqual(fetcher.calls, [])

    def test_one_page_limit_fetches_only_the_listing_page(self):
        adapter = PageBudgetAdapter(max_pages=1)
        fetcher = fetcher_for(
            {"https://budget.example/page/0": FetchResult(url="x", payload="p", status=200)}
        )
        report = OpportunityDiscoverer(
            [adapter], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        run = report.sources[0]
        self.assertEqual(run.pages_fetched, 1)
        self.assertEqual(run.records, 1)
        self.assertEqual(run.detail_links_discovered, 1)
        self.assertEqual(run.urls_skipped, 1)
        self.assertEqual(fetcher.calls, ["https://budget.example/page/0"])

    def test_multiple_page_limit_is_per_adapter_and_includes_details(self):
        first = PageBudgetAdapter(source_id="first", max_pages=2)
        second = PageBudgetAdapter(
            source_id="second",
            discovery_urls=("https://other.example/page/0",),
            max_pages=1,
        )
        fetcher = fetcher_for(
            {
                "https://budget.example/page/0": FetchResult(url="x", payload="p", status=200),
                "https://budget.example/page/1": FetchResult(url="x", payload="p", status=201),
                "https://other.example/page/0": FetchResult(url="x", payload="p", status=202),
            }
        )
        report = OpportunityDiscoverer(
            [first, second], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        self.assertEqual([run.pages_fetched for run in report.sources], [2, 1])
        self.assertEqual([run.records for run in report.sources], [2, 1])
        self.assertEqual(report.sources[0].http_statuses, [200, 201])
        self.assertEqual(report.sources[1].http_statuses, [202])
        self.assertEqual(len(report.records), 3)

    def test_diagnostics_separate_request_and_parse_failures(self):
        class Failing(PageBudgetAdapter):
            def parse_page(self, payload, url, *, fetched_at):
                raise ValueError("invalid fixture")

        adapter = Failing(
            discovery_urls=("https://failure.example/page/0",),
            max_pages=2,
        )
        fetcher = fetcher_for(
            {"https://failure.example/page/0": FetchResult(url="x", payload="p", status=500)}
        )
        report = OpportunityDiscoverer(
            [adapter], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        run = report.sources[0]
        self.assertEqual(run.http_statuses, [500])
        self.assertEqual(len(run.parsing_failures), 1)
        self.assertEqual(run.request_failures, [])

    def test_res_artis_listing_and_detail_pages_are_traversed(self):
        listing = """
        <a href="/open-call/one/">One Residency</a>
        <a href="/open-call/two/">Two Residency</a>
        """
        detail = """
        <html><head><title>Residency - Res Artis</title></head>
        <body><h1>Residency</h1>
        <p>Open call for artists and musicians. Travel costs are covered.</p>
        <div>Related Listing Example Residency Application deadline 2030-11-06
        Location Greece Link to more information https://example.org/apply</div>
        </body></html>
        """
        fetcher = fetcher_for(
            {
                "https://resartis.org/robots.txt": FetchResult(url="x", status=404),
                "https://resartis.org/resartis-open-calls/": FetchResult(
                    url="x", payload=listing, status=200
                ),
                "https://resartis.org/open-call/one/": FetchResult(
                    url="x", payload=detail, status=200
                ),
                "https://resartis.org/open-call/two/": FetchResult(
                    url="x",
                    payload=detail.replace("2030-11-06", "2030-11-07").replace(
                        "https://example.org/apply", "https://example.org/apply/two"
                    ),
                    status=200,
                ),
            }
        )
        report = OpportunityDiscoverer(
            [ResArtisAdapter()], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        run = report.sources[0]
        self.assertEqual(run.pages_fetched, 3)
        self.assertEqual(run.detail_links_discovered, 2)
        self.assertEqual(run.records, 2)
        self.assertEqual(len(report.records), 2)

    def test_robots_disallow_skips_the_source(self):
        adapter = FollowAdapter((make_record("A", "https://follow.example/detail/1"),))
        fetcher = fetcher_for(
            {
                "https://follow.example/robots.txt": FetchResult(
                    url="x", payload="User-agent: *\nDisallow: /list\n", status=200
                )
            }
        )
        report = OpportunityDiscoverer(
            [adapter], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        run = report.sources[0]
        self.assertIn("robots.txt", run.skipped_reason)
        self.assertEqual(report.records, ())

    def test_diagnostics_include_every_source(self):
        ok = StaticAdapter((make_record("Job", "https://static.example/1"),), source_id="ok")
        bad = StaticAdapter((), source_id="bad", discovery_urls=("https://bad.example/x",))
        fetcher = fetcher_for(
            {"https://static.example/feed": FetchResult(url="x", payload="p", status=200)}
        )
        report = OpportunityDiscoverer(
            [ok, bad], fetcher=fetcher, sleep=lambda _s: None
        ).discover()
        diagnostics = report.diagnostics()
        self.assertEqual(len(diagnostics["sources"]), 2)
        self.assertEqual(diagnostics["total_records"], 1)

    def test_empty_report_is_safe(self):
        report = DiscoveryReport()
        self.assertEqual(report.by_engine(), {})
        self.assertEqual(report.diagnostics()["total_records"], 0)


class RobotsParsingTests(unittest.TestCase):
    def test_wildcard_group_applies(self):
        robots = "User-agent: *\nDisallow: /private\nDisallow: /tmp\n"
        self.assertEqual(_disallowed_paths(robots, "OpportunityHunter/1.0"), ("/private", "/tmp"))

    def test_named_group_applies_to_our_agent(self):
        robots = (
            "User-agent: Googlebot\nDisallow: /google\n\n"
            "User-agent: OpportunityHunter\nDisallow: /blocked\n"
        )
        self.assertEqual(_disallowed_paths(robots, "OpportunityHunter/1.0"), ("/blocked",))

    def test_unrelated_group_is_ignored(self):
        robots = "User-agent: Googlebot\nDisallow: /google\n"
        self.assertEqual(_disallowed_paths(robots, "OpportunityHunter/1.0"), ())

    def test_empty_robots_allows_everything(self):
        self.assertEqual(_disallowed_paths("", "OpportunityHunter/1.0"), ())


if __name__ == "__main__":
    unittest.main()
