"""Evidence-first parsing framework for non-scholarship opportunity sources.

Adapters are pure parsers: they receive a fetched payload (JSON, RSS or HTML)
and return ``RawOpportunity`` records that quote only what the source
published.  Network access lives in ``my_actor.opportunity_discovery`` so every
parser stays unit-testable without a browser.

Design rules, identical in spirit to the scholarship adapters:

* never invent a fact, a URL, or a timestamp,
* a listing/discovery page is not proof of eligibility,
* unknown values stay empty rather than guessed,
* source failures are isolated and reported, not hidden.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from html import unescape
import re
from urllib.parse import urljoin

from ..opportunity_extraction import RawOpportunity
from ..opportunity_models import EvidenceProvenance


def strip_html(value: str) -> str:
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", value or "", flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def absolute(base_url: str, href: str) -> str:
    return urljoin(base_url, (href or "").strip())


def evidence(
    *, claim: str, url: str, source_type: str, retrieved_at: datetime, confidence: str = "medium"
) -> EvidenceProvenance:
    return EvidenceProvenance(
        claim=claim,
        source_url=url,
        source_type=source_type,
        retrieved_at=retrieved_at,
        confidence=confidence,
    )


@dataclass(frozen=True)
class DiscoveryPage:
    """What one fetched page yielded."""

    records: tuple[RawOpportunity, ...] = ()
    follow_urls: tuple[str, ...] = ()


@dataclass
class OpportunityAdapter:
    """Declarative description of one opportunity source."""

    source_id: str = ""
    display_name: str = ""
    engine: str = ""
    source_type: str = "reputable_job_board"
    discovery_urls: tuple[str, ...] = ()
    official_domains: tuple[str, ...] = ()
    enabled: bool = True
    status_reason: str = ""
    max_records: int = 25
    max_pages: int = 2
    delay_seconds: float = 1.0
    notes: str = ""

    def parse_page(
        self, payload: str, url: str, *, fetched_at: datetime
    ) -> DiscoveryPage:
        raise NotImplementedError


@dataclass(frozen=True)
class SourceStatus:
    source_id: str
    display_name: str
    engine: str
    enabled: bool
    status_reason: str
    discovery_urls: tuple[str, ...]
    source_type: str = ""
    notes: str = ""
