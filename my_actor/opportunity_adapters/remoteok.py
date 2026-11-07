"""Remote OK public JSON API adapter (technology engine)."""

from __future__ import annotations

import json
from datetime import datetime

from ..opportunity_extraction import clean
from ..opportunity_extraction import RawOpportunity
from .base import DiscoveryPage, OpportunityAdapter, evidence, strip_html

API_URL = "https://remoteok.com/api"


def _salary_text(job: dict) -> str:
    low = job.get("salary_min") or 0
    high = job.get("salary_max") or 0
    if not low and not high:
        return ""
    if low and high and low != high:
        return (
            f"Published annual salary range {low} - {high} "
            f"(salary_min/salary_max as published; currency not stated)"
        )
    amount = low or high
    return f"Published annual salary {amount} (currency not stated)"


class RemoteOkAdapter(OpportunityAdapter):
    """Parses the Remote OK job feed.

    The API returns a leading metadata object followed by job records.  Only
    fields the feed actually publishes are carried through.
    """

    def __init__(self) -> None:
        super().__init__(
            source_id="remoteok",
            display_name="Remote OK",
            engine="technology",
            source_type="reputable_job_board",
            discovery_urls=(API_URL,),
            official_domains=("remoteok.com",),
            max_records=40,
            max_pages=1,
            delay_seconds=2.0,
            notes=(
                "Public JSON feed. Remote OK's terms ask for a link back to the "
                "listing page, which every record keeps as its discovery URL."
            ),
        )

    def parse_page(self, payload: str, url: str, *, fetched_at: datetime) -> DiscoveryPage:
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            return DiscoveryPage()
        if not isinstance(data, list):
            return DiscoveryPage()

        records: list[RawOpportunity] = []
        for job in data:
            if not isinstance(job, dict) or not job.get("position"):
                continue
            listing_url = clean(job.get("url")) or clean(job.get("apply_url"))
            if not listing_url:
                continue
            tags = [clean(tag) for tag in job.get("tags") or [] if clean(tag)]
            salary = _salary_text(job)
            location = clean(job.get("location")) or "Remote"
            description = strip_html(job.get("description") or "")

            claims = [f"Listing publishes the position '{clean(job.get('position'))}'."]
            if location:
                claims.append(f"Listing publishes location '{location}'.")
            if salary:
                claims.append(f"Listing publishes compensation: {salary}.")
            if tags:
                claims.append("Listing tags required skills: " + ", ".join(tags[:12]) + ".")

            records.append(
                RawOpportunity(
                    title=clean(job.get("position")),
                    organization=clean(job.get("company")) or "Unknown company",
                    official_url=listing_url,
                    discovery_url=url,
                    fetched_at=fetched_at,
                    description=description,
                    location_text=location,
                    country_text=location,
                    compensation_text=salary,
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
                            url=listing_url,
                            source_type="reputable_job_board",
                            retrieved_at=fetched_at,
                            confidence="medium",
                        )
                        for claim in claims
                    ),
                )
            )
        return DiscoveryPage(records=tuple(records))
