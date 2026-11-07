"""Arbeitnow job-board API adapter (technology and language engines).

The public feed publishes a ``remote`` boolean, which lets the engines respect
the applicant's remote-only requirement without guessing from prose.
"""

from __future__ import annotations

import json
from datetime import datetime

from ..opportunity_extraction import clean, RawOpportunity
from .base import DiscoveryPage, OpportunityAdapter, evidence, strip_html

API_URL = "https://www.arbeitnow.com/api/job-board-api"
DETAIL_URL = "https://www.arbeitnow.com/view/{slug}"


class ArbeitnowAdapter(OpportunityAdapter):
    def __init__(self, *, engine: str = "technology") -> None:
        super().__init__(
            source_id=f"arbeitnow_{engine}",
            display_name="Arbeitnow job board",
            engine=engine,
            source_type="reputable_job_board",
            discovery_urls=(API_URL,),
            official_domains=("arbeitnow.com",),
            max_records=40,
            max_pages=1,
            delay_seconds=2.0,
            notes="Public JSON job feed with an explicit remote flag.",
        )

    def parse_page(self, payload: str, url: str, *, fetched_at: datetime) -> DiscoveryPage:
        try:
            document = json.loads(payload)
        except json.JSONDecodeError:
            return DiscoveryPage()
        jobs = document.get("data") if isinstance(document, dict) else None
        if not isinstance(jobs, list):
            return DiscoveryPage()

        records: list[RawOpportunity] = []
        for job in jobs:
            if not isinstance(job, dict) or not job.get("title"):
                continue
            slug = clean(job.get("slug"))
            link = clean(job.get("url")) or (DETAIL_URL.format(slug=slug) if slug else "")
            if not link:
                continue
            location = clean(job.get("location")) or "Not stated"
            remote = job.get("remote") is True
            description = strip_html(job.get("description") or "")
            tags = [clean(tag) for tag in job.get("tags") or [] if clean(tag)]

            location_text = f"Remote - {location}" if remote else location
            claims = [f"Feed publishes the role '{clean(job.get('title'))}'."]
            claims.append(
                "Feed marks this role as remote." if remote else "Feed does not mark this role as remote."
            )
            claims.append(f"Feed publishes location '{location}'.")
            if tags:
                claims.append("Feed tags: " + ", ".join(tags[:12]) + ".")

            records.append(
                RawOpportunity(
                    title=clean(job.get("title")),
                    organization=clean(job.get("company_name")) or "Unknown company",
                    official_url=link,
                    discovery_url=url,
                    fetched_at=fetched_at,
                    description=description,
                    location_text=location_text,
                    country_text=location,
                    compensation_text="",
                    employment_text=" ".join(tags),
                    deadline_text="",
                    eligibility_text="",
                    skills_text=", ".join(tags),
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
