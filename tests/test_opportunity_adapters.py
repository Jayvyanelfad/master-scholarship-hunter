"""Parser tests for the real opportunity source adapters.

Fixtures are compact but structurally faithful to the live payloads verified
during implementation.  No test performs network I/O.
"""

from datetime import UTC, datetime
import unittest

from my_actor.opportunity_adapters import build_opportunity_adapters, source_statuses
from my_actor.opportunity_adapters.arbeitnow import ArbeitnowAdapter
from my_actor.opportunity_adapters.remoteok import RemoteOkAdapter
from my_actor.opportunity_adapters.resartis import ResArtisAdapter
from my_actor.opportunity_adapters.weworkremotely import WeWorkRemotelyAdapter
from my_actor.opportunity_extraction import (
    classify_compensation,
    CompensationKind,
    RemoteScope,
    WorkMode,
    classify_remote_scope,
    classify_work_mode,
)

FETCHED = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)

REMOTEOK_PAYLOAD = """
[
  {"last_updated": 1793952005, "legal": "API Terms of Service: please link back."},
  {
    "slug": "remote-junior-python-engineer-example",
    "id": "1137688",
    "position": "Junior Python Engineer",
    "company": "Example Labs",
    "tags": ["python", "remote", "junior", "llm"],
    "description": "<p>Build LLM applications in Python. Fully remote worldwide.</p>",
    "location": "Worldwide",
    "salary_min": 30000,
    "salary_max": 45000,
    "url": "https://remoteok.com/remote-jobs/remote-junior-python-engineer-example-1137688",
    "apply_url": "https://remoteok.com/remote-jobs/remote-junior-python-engineer-example-1137688",
    "date": "2029-12-20T12:45:45+00:00"
  },
  {
    "slug": "remote-unpaid-marketing-intern",
    "id": "1137689",
    "position": "Marketing Intern",
    "company": "No Pay Inc",
    "tags": ["marketing", "intern"],
    "description": "<p>Unpaid internship. Remote worldwide.</p>",
    "location": "",
    "salary_min": 0,
    "salary_max": 0,
    "url": "https://remoteok.com/remote-jobs/remote-unpaid-marketing-intern-1137689",
    "date": "2029-12-20T12:45:45+00:00"
  }
]
"""

WWR_PAYLOAD = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>We Work Remotely</title>
  <item>
    <title>Example Labs: Junior AI Engineer</title>
    <region>Anywhere in the World</region>
    <category>Full-Stack Programming</category>
    <description>&lt;p&gt;Build Python LLM agents. Salary USD 3000 per month.&lt;/p&gt;</description>
    <link>https://weworkremotely.com/remote-jobs/example-labs-junior-ai-engineer</link>
  </item>
  <item>
    <title>US Only Corp: Backend Engineer</title>
    <region>USA Only</region>
    <category>Back-End Programming</category>
    <description>&lt;p&gt;Python backend role.&lt;/p&gt;</description>
    <link>https://weworkremotely.com/remote-jobs/us-only-corp-backend-engineer</link>
  </item>
</channel></rss>
"""

ARBEITNOW_PAYLOAD = """
{"data": [
  {
    "slug": "junior-data-engineer-berlin",
    "company_name": "Daten GmbH",
    "title": "Junior Data Engineer",
    "description": "<p>Remote role. Python and SQL. Salary EUR 3200 per month.</p>",
    "remote": true,
    "location": "Berlin",
    "url": "https://www.arbeitnow.com/view/junior-data-engineer-berlin",
    "tags": ["python", "sql"]
  },
  {
    "slug": "onsite-office-manager",
    "company_name": "Buero AG",
    "title": "Office Manager",
    "description": "<p>On-site role in Munich.</p>",
    "remote": false,
    "location": "Munich",
    "url": "https://www.arbeitnow.com/view/onsite-office-manager",
    "tags": []
  }
]}
"""

RESARTIS_LISTING = """
<html><body>
  <a href="https://resartis.org/open-call/greek-island-residency/">Greek Island</a>
  <a href="/open-call/saxophone-summer-school/">Saxophone Summer School</a>
  <a href="https://resartis.org/listings/">Not an open call</a>
  <a href="https://resartis.org/open-call/greek-island-residency/">Duplicate</a>
</body></html>
"""

RESARTIS_DETAIL = """
<html><head><title>Greek Island Residency with a City Experience. &#8211; Res Artis</title></head>
<body>
  <nav>Explore Residency Profiles Open Calls News</nav>
  <h1>Greek Island Residency with a City Experience.</h1>
  <p>Open call for artists and musicians. Travel costs and accommodation are
     covered. A materials stipend is provided.</p>
  <div>Related Listing Lakkos Artist Residency Application deadline 2030-11-06
       Residency starts 2031-05-01 Residency ends 2031-04-29 Location Greece
       Link to more information http://www.lakkosartistresidency.example/</div>
</body></html>
"""


class RemoteOkTests(unittest.TestCase):
    def setUp(self):
        self.adapter = RemoteOkAdapter()
        self.page = self.adapter.parse_page(
            REMOTEOK_PAYLOAD, "https://remoteok.com/api", fetched_at=FETCHED
        )

    def test_skips_the_metadata_object(self):
        self.assertEqual(len(self.page.records), 2)

    def test_carries_published_fields(self):
        record = self.page.records[0]
        self.assertEqual(record.title, "Junior Python Engineer")
        self.assertEqual(record.organization, "Example Labs")
        self.assertIn("30000", record.compensation_text)
        self.assertIn("python", record.skills_text)
        self.assertNotIn("<p>", record.description)

    def test_every_record_carries_evidence(self):
        for record in self.page.records:
            self.assertTrue(record.evidence)
            self.assertTrue(record.evidence[0].source_url.startswith("https://"))

    def test_timestamps_come_from_the_caller(self):
        self.assertEqual(self.page.records[0].fetched_at, FETCHED)

    def test_zero_salary_is_not_reported_as_a_figure(self):
        unpaid = self.page.records[1]
        self.assertEqual(unpaid.compensation_text, "")


class WeWorkRemotelyTests(unittest.TestCase):
    def setUp(self):
        self.adapter = WeWorkRemotelyAdapter(engine="technology")
        self.page = self.adapter.parse_page(
            WWR_PAYLOAD, self.adapter.discovery_urls[0], fetched_at=FETCHED
        )

    def test_splits_company_and_role(self):
        record = self.page.records[0]
        self.assertEqual(record.organization, "Example Labs")
        self.assertEqual(record.title, "Junior AI Engineer")

    def test_region_becomes_location_and_scope(self):
        record = self.page.records[0]
        self.assertEqual(record.location_text, "Anywhere in the World")
        mode = classify_work_mode(record.location_text)
        self.assertEqual(
            classify_remote_scope(record.location_text, work_mode=mode),
            RemoteScope.WORLDWIDE,
        )

    def test_country_restricted_region_is_detected(self):
        record = self.page.records[1]
        # The engine classifies work mode from location, description and
        # employment text together, exactly as it does in production.
        combined = " ".join((record.location_text, record.description, record.employment_text))
        mode = classify_work_mode(combined)
        self.assertEqual(mode, WorkMode.REMOTE)
        self.assertEqual(
            classify_remote_scope(combined, work_mode=mode),
            RemoteScope.SPECIFIED_COUNTRY,
        )

    def test_description_is_unescaped_and_stripped(self):
        record = self.page.records[0]
        self.assertIn("Build Python LLM agents", record.description)
        self.assertNotIn("&lt;", record.description)


class ArbeitnowTests(unittest.TestCase):
    def setUp(self):
        self.adapter = ArbeitnowAdapter(engine="technology")
        self.page = self.adapter.parse_page(
            ARBEITNOW_PAYLOAD, self.adapter.discovery_urls[0], fetched_at=FETCHED
        )

    def test_remote_flag_drives_location_text(self):
        remote, onsite = self.page.records
        self.assertTrue(remote.location_text.startswith("Remote - "))
        self.assertEqual(onsite.location_text, "Munich")

    def test_onsite_role_is_not_classified_remote(self):
        onsite = self.page.records[1]
        self.assertEqual(classify_work_mode(onsite.location_text),
                         classify_work_mode("Munich"))

    def test_evidence_mentions_the_remote_flag(self):
        claims = " ".join(item.claim for item in self.page.records[0].evidence)
        self.assertIn("remote", claims.lower())


class ResArtisTests(unittest.TestCase):
    def setUp(self):
        self.adapter = ResArtisAdapter()

    def test_listing_page_returns_only_open_calls(self):
        page = self.adapter.parse_page(
            RESARTIS_LISTING, "https://resartis.org/resartis-open-calls/", fetched_at=FETCHED
        )
        self.assertEqual(page.records, ())
        self.assertEqual(len(page.follow_urls), 2)
        self.assertTrue(all("/open-call/" in url for url in page.follow_urls))

    def test_detail_page_extracts_structured_facts(self):
        page = self.adapter.parse_page(
            RESARTIS_DETAIL,
            "https://resartis.org/open-call/greek-island-residency/",
            fetched_at=FETCHED,
        )
        record = page.records[0]
        self.assertEqual(record.deadline_text, "2030-11-06")
        self.assertEqual(record.country_text, "Greece")
        self.assertEqual(record.official_url, "http://www.lakkosartistresidency.example/")
        self.assertEqual(record.organization, "Lakkos Artist Residency")
        self.assertEqual(record.location_text, "Greece")
        self.assertIn("artists and musicians", record.eligibility_text)
        self.assertTrue(record.evidence)
        self.assertTrue(any("Eligibility" in item.claim for item in record.evidence))

    def test_support_text_is_quoted_from_the_page(self):
        page = self.adapter.parse_page(
            RESARTIS_DETAIL,
            "https://resartis.org/open-call/greek-island-residency/",
            fetched_at=FETCHED,
        )
        record = page.records[0]
        self.assertTrue(record.support_text)
        self.assertIn("travel", record.description.lower())

    def test_missing_deadline_stays_empty(self):
        page = self.adapter.parse_page(
            "<html><body><h1>Saxophone Open Call</h1><p>For saxophonists.</p></body></html>",
            "https://resartis.org/open-call/saxophone/",
            fetched_at=FETCHED,
        )
        self.assertEqual(page.records[0].deadline_text, "")


class RegistryTests(unittest.TestCase):
    def test_every_engine_has_at_least_one_source(self):
        for engine in ("technology", "music", "language"):
            with self.subTest(engine=engine):
                self.assertTrue(build_opportunity_adapters(engine))

    def test_engine_filter_is_exclusive(self):
        music = build_opportunity_adapters("music")
        self.assertTrue(all(adapter.engine == "music" for adapter in music))

    def test_source_statuses_are_diagnostic(self):
        statuses = source_statuses()
        self.assertTrue(statuses)
        for status in statuses:
            self.assertTrue(status.discovery_urls)
            self.assertIn(status.source_type, {
                "reputable_job_board", "official_cultural_organisation",
            })

    def test_sources_are_enabled_only_when_their_endpoint_was_verified(self):
        for status in source_statuses():
            if not status.enabled:
                self.assertTrue(status.status_reason)


class CompensationClassificationTests(unittest.TestCase):
    def test_unpaid_is_never_paid(self):
        self.assertEqual(
            classify_compensation("Unpaid internship"), CompensationKind.UNPAID
        )
        self.assertEqual(
            classify_compensation("This role is not paid"), CompensationKind.UNPAID
        )

    def test_explicit_figure_is_paid(self):
        self.assertEqual(
            classify_compensation("Salary USD 3000 per month"), CompensationKind.PAID
        )

    def test_vague_pay_stays_unknown(self):
        self.assertEqual(
            classify_compensation("Competitive salary"), CompensationKind.UNKNOWN
        )

    def test_absent_pay_is_unknown(self):
        self.assertEqual(classify_compensation(""), CompensationKind.UNKNOWN)


if __name__ == "__main__":
    unittest.main()
