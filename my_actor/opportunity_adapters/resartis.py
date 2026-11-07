"""Res Artis open-call adapter (music and creative engine).

Res Artis publishes arts residencies and open calls.  Each detail page renders a
compact "Related Listing" block with the application deadline, location and the
organiser's own link, which is the only part parsed as structured fact.

The listing page is discovery only: a residency appearing there is not proof
that a saxophonist is eligible.
"""

from __future__ import annotations

from datetime import datetime
import re
from urllib.parse import urljoin

from ..opportunity_extraction import clean, RawOpportunity
from .base import DiscoveryPage, OpportunityAdapter, evidence, strip_html

LISTING_URL = "https://resartis.org/resartis-open-calls/"

_OPEN_CALL_HREF = re.compile(
    r"""href=["'](?P<href>[^"']*?/open-call/[^"'#?]+)["']""", re.I
)
_TITLE = re.compile(r"<h1[^>]*>(?P<text>.*?)</h1>", re.I | re.S)
_PAGE_TITLE = re.compile(r"<title[^>]*>(?P<text>.*?)</title>", re.I | re.S)

_DEADLINE = re.compile(r"Application deadline\s+(\d{4}-\d{2}-\d{2})", re.I)
_LOCATION = re.compile(
    r"Location\s+(?P<location>.+?)\s+"
    r"(?:Residency starts|Residency ends|Link to more information|Application deadline|$)",
    re.I | re.S,
)
_ORGANISATION = re.compile(
    r"Related Listing\s+(?P<name>.+?)\s+Application deadline", re.I | re.S
)
_MORE_INFO = re.compile(r"Link to more information\s+(?P<url>https?://\S+)", re.I)
_ELIGIBILITY = re.compile(
    r"(?:Open call|Eligibility|Who can apply|Applicants must)\s*[:\-]?\s*"
    r"(?P<text>.+?)(?=(?:Related Listing|Application deadline|Location|"
    r"Residency starts|Residency ends|Link to more information|$))",
    re.I | re.S,
)

_SUPPORT_WORDS = (
    "fee", "stipend", "travel", "accommodation", "housing", "meals", "grant",
    "bursary", "funding", "covered", "provided",
)
_ELIGIBILITY_PHRASES = (
    "open to", "applicants", "who can apply", "eligibility", "artists and musicians",
    "artists, musicians", "artists of all disciplines", "for artists",
)


def _first_support_sentence(text: str) -> str:
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        lowered = sentence.lower()
        if any(word in lowered for word in _SUPPORT_WORDS) and 20 <= len(sentence) <= 320:
            return clean(sentence)
    return ""


def _eligibility_sentence(text: str) -> str:
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        lowered = sentence.lower()
        if any(phrase in lowered for phrase in _ELIGIBILITY_PHRASES):
            return clean(sentence)
    return ""


class ResArtisAdapter(OpportunityAdapter):
    def __init__(self) -> None:
        super().__init__(
            source_id="resartis",
            display_name="Res Artis open calls",
            engine="music",
            source_type="official_cultural_organisation",
            discovery_urls=(LISTING_URL,),
            official_domains=("resartis.org",),
            max_records=20,
            max_pages=21,
            delay_seconds=2.0,
            notes=(
                "Arts-residency network. The listing page is discovery only; each "
                "open call's own page supplies the deadline, location and organiser link."
            ),
        )

    def parse_page(self, payload: str, url: str, *, fetched_at: datetime) -> DiscoveryPage:
        if "/open-call/" in url:
            record = self._parse_detail(payload, url, fetched_at=fetched_at)
            return DiscoveryPage(records=(record,) if record else ())
        return DiscoveryPage(follow_urls=self._parse_listing(payload, url))

    @staticmethod
    def _parse_listing(payload: str, url: str) -> tuple[str, ...]:
        seen: list[str] = []
        for match in _OPEN_CALL_HREF.finditer(payload or ""):
            link = urljoin(url, match.group("href"))
            if link not in seen:
                seen.append(link)
        return tuple(seen)

    def _parse_detail(
        self, payload: str, url: str, *, fetched_at: datetime
    ) -> RawOpportunity | None:
        html = payload or ""
        text = strip_html(html)
        related_marker = text.lower().find("related listing")
        body = text[:related_marker] if related_marker >= 0 else text
        related = text[related_marker:] if related_marker >= 0 else ""

        title = ""
        for pattern in (_TITLE, _PAGE_TITLE):
            found = pattern.search(html)
            if found:
                title = clean(strip_html(found.group("text")))
                title = re.sub(r"\s*[-–|]\s*Res Artis\s*$", "", title).strip()
                if title:
                    break
        if not title:
            return None

        deadline_match = _DEADLINE.search(related)
        location_match = _LOCATION.search(related)
        organisation_match = _ORGANISATION.search(related)
        more_info_match = _MORE_INFO.search(related)
        eligibility = _eligibility_sentence(body)

        deadline = deadline_match.group(1) if deadline_match else ""
        location = clean(location_match.group("location")) if location_match else ""
        organisation = (
            clean(organisation_match.group("name")) if organisation_match else ""
        )
        official = more_info_match.group("url") if more_info_match else url
        description = body[:4000]
        support_sentence = _first_support_sentence(description)

        claims: list[str] = [f"Open call published on Res Artis: '{title}'."]
        if deadline:
            claims.append(f"Application deadline published as {deadline}.")
        if location:
            claims.append(f"Location published as {location}.")
        if organisation:
            claims.append(f"Organisation published as {organisation}.")
        if eligibility:
            claims.append(f"Eligibility information published as: {eligibility}")
        if support_sentence:
            claims.append(f"Open call states: {support_sentence}")

        return RawOpportunity(
            title=title,
            organization=organisation or "Unknown organisation",
            official_url=official,
            discovery_url=url,
            fetched_at=fetched_at,
            description=description,
            location_text=location,
            country_text=location,
            compensation_text="",
            employment_text="Open call",
            deadline_text=deadline,
            eligibility_text=eligibility,
            skills_text="",
            experience_text=description,
            support_text=support_sentence,
            language_text=description,
            evidence=tuple(
                evidence(
                    claim=claim,
                    url=official,
                    source_type="official_cultural_organisation",
                    retrieved_at=fetched_at,
                    confidence="medium" if "Res Artis" in claim else "high",
                )
                for claim in claims
            ),
        )
