"""We Work Remotely RSS adapter (technology and language engines)."""

from __future__ import annotations

from datetime import datetime
from xml.etree import ElementTree

from ..opportunity_extraction import clean, RawOpportunity
from .base import DiscoveryPage, OpportunityAdapter, evidence, strip_html

FEEDS = {
    "technology": "https://weworkremotely.com/categories/remote-programming-jobs.rss",
    "language": "https://weworkremotely.com/categories/remote-customer-support-jobs.rss",
}


class WeWorkRemotelyAdapter(OpportunityAdapter):
    """Parses a We Work Remotely category feed.

    Titles arrive as ``Company: Role`` and ``region`` states who may apply
    (``Anywhere in the World`` or a country restriction).
    """

    def __init__(self, *, engine: str = "technology") -> None:
        feed = FEEDS.get(engine, FEEDS["technology"])
        super().__init__(
            source_id=f"weworkremotely_{engine}",
            display_name="We Work Remotely",
            engine=engine,
            source_type="reputable_job_board",
            discovery_urls=(feed,),
            official_domains=("weworkremotely.com",),
            max_records=30,
            max_pages=1,
            delay_seconds=2.0,
            notes="Public RSS category feed restricted to fully remote roles.",
        )

    def parse_page(self, payload: str, url: str, *, fetched_at: datetime) -> DiscoveryPage:
        try:
            root = ElementTree.fromstring(payload)
        except ElementTree.ParseError:
            return DiscoveryPage()

        records: list[RawOpportunity] = []
        for item in root.iter("item"):
            title = clean(item.findtext("title"))
            link = clean(item.findtext("link"))
            if not title or not link:
                continue
            region = clean(item.findtext("region")) or "Remote"
            category = clean(item.findtext("category"))
            description = strip_html(item.findtext("description") or "")

            organization, role = title, title
            if ": " in title:
                organization, role = [part.strip() for part in title.split(": ", 1)]

            claims = [
                f"Feed publishes the role '{role}' for '{organization}'.",
                f"Feed states the region is '{region}'.",
                "The role appears in a fully remote job feed.",
            ]
            if category:
                claims.append(f"Feed category: {category}.")

            records.append(
                RawOpportunity(
                    title=role,
                    organization=organization,
                    official_url=link,
                    discovery_url=url,
                    fetched_at=fetched_at,
                    description=description,
                    location_text=region,
                    country_text=region,
                    compensation_text="",
                    employment_text=f"Remote position ({category})" if category else "Remote position",
                    deadline_text="",
                    eligibility_text=f"Region: {region}",
                    skills_text=category,
                    experience_text=description,
                    support_text="",
                    language_text=description,
                    evidence=tuple(
                        evidence(
                            claim=claim,
                            url=link,
                            source_type="reputable_job_board",
                            retrieved_at=fetched_at,
                            confidence="medium",
                        )
                        for claim in claims
                    ),
                )
            )
        return DiscoveryPage(records=tuple(records))
