"""Safely turn search API leads into bounded, unverified institutional crawls."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import ipaddress
import re
from urllib.parse import urlparse

from .search_discovery import SearchCandidate
from .source_adapters.base import DetailResult, SourceAdapter, blank_fields, extract_text, extract_title, is_generic_info_page
from .source_adapters.base import fill_prose_evidence
from .verification import extract_structured_fields

_BLOCKED_HOSTS = {"localhost", "localhost.localdomain", "metadata.google.internal"}
_SCHOLARSHIP_TERMS = ("scholarship", "fellowship", "funding", "tuition", "stipend", "master", "graduate")


def safe_public_https_url(url: str) -> bool:
    """Reject non-HTTPS, credentialed, loopback/private, and metadata URLs."""
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host or parsed.username or parsed.password or host in _BLOCKED_HOSTS:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return not host.endswith((".local", ".internal"))
    return not (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved or address.is_multicast)


def dynamic_candidates(candidates: tuple[SearchCandidate, ...], *, limit: int = 20, per_domain: int = 2) -> tuple[SearchCandidate, ...]:
    """Deduplicate safe, scholarship-relevant leads under domain/request caps."""
    selected: list[SearchCandidate] = []
    counts: dict[str, int] = {}
    seen: set[str] = set()
    for candidate in candidates:
        text = f"{candidate.title} {candidate.description}".lower()
        host = (urlparse(candidate.url).hostname or "").lower()
        key = candidate.url.rstrip("/").lower()
        if not safe_public_https_url(candidate.url) or key in seen or not any(term in text for term in _SCHOLARSHIP_TERMS):
            continue
        if counts.get(host, 0) >= max(1, per_domain):
            continue
        seen.add(key)
        counts[host] = counts.get(host, 0) + 1
        selected.append(candidate)
        if len(selected) >= max(0, limit):
            break
    return tuple(selected)


@dataclass
class DynamicOfficialLeadAdapter(SourceAdapter):
    """One exact search lead, intentionally unverified until corroborated.

    A search result's domain is not proof of institutional authority.  Its page
    is parsed and retained, but ``detail_is_official`` stays false so it cannot
    produce a strict match without a later explicit official verification hop.
    """

    def __init__(self, lead: SearchCandidate) -> None:
        host = (urlparse(lead.url).hostname or "").lower()
        digest = hashlib.sha256(lead.url.encode("utf-8")).hexdigest()[:12]
        super().__init__(
            source_id=f"dynamic_{digest}", display_name=f"Search lead: {host}",
            source_type="search_discovered_candidate", discovery_urls=(lead.url,),
            discovery_strategy="search_api_exact_page", max_pages=1, max_records=1,
            official_domains=(host,), detail_is_official=False, enabled=True,
            status_reason="Search lead retained pending institutional-source verification.",
            notes=f"Query: {lead.query}",
        )

    def is_listing_url(self, url: str) -> bool:
        return False

    def is_detail_url(self, url: str) -> bool:
        return url.rstrip("/") == self.discovery_urls[0].rstrip("/")

    def parse_detail(self, html: str, url: str) -> DetailResult:
        text, title = extract_text(html), extract_title(html)
        fields = fill_prose_evidence(extract_structured_fields(text), text, title)
        generic = is_generic_info_page(title, fields)
        if generic:
            return DetailResult(title=title, fields=blank_fields(), skip=True, skip_reason=generic)
        return DetailResult(title=title, fields=fields)


def build_dynamic_adapters(candidates: tuple[SearchCandidate, ...], *, limit: int, per_domain: int) -> list[DynamicOfficialLeadAdapter]:
    return [DynamicOfficialLeadAdapter(lead) for lead in dynamic_candidates(candidates, limit=limit, per_domain=per_domain)]
