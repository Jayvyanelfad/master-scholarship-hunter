"""Fetch, isolate and report real opportunity sources.

Adapters stay pure parsers.  This module owns the network, the politeness
policy (delay, robots.txt for HTML sources), per-source failure isolation and
the diagnostics that make a run auditable.

Nothing here turns a listing into an eligibility proof: it only fetches what a
source publishes and hands it to an engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import time
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .opportunity_adapters import OpportunityAdapter
from .opportunity_extraction import RawOpportunity

USER_AGENT = "OpportunityHunter/1.0 (Apify Actor; contact via Actor run log)"

# Sources that serve JSON/RSS do not need a robots fetch; HTML sources do.
_HTML_SOURCE_TYPES = {"official_cultural_organisation", "official_programme"}


@dataclass(frozen=True)
class FetchResult:
    url: str
    payload: str = ""
    status: int | None = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.payload)


Fetcher = Callable[[str], FetchResult]


def urllib_fetcher(url: str, *, timeout: float = 25.0) -> FetchResult:
    """Fetch a URL with a descriptive user agent. Never raises."""
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https sources
            charset = response.headers.get_content_charset() or "utf-8"
            return FetchResult(
                url=url,
                payload=response.read().decode(charset, errors="replace"),
                status=getattr(response, "status", 200),
            )
    except HTTPError as error:
        return FetchResult(url=url, status=error.code, error=f"HTTP {error.code}")
    except URLError as error:
        return FetchResult(url=url, error=f"Network error: {error.reason}")
    except Exception as error:  # pragma: no cover - defensive
        return FetchResult(url=url, error=f"Fetch failed: {error}")


@dataclass
class SourceRun:
    """What happened to one source during a run."""

    source_id: str
    display_name: str
    engine: str
    attempted: bool = True
    skipped_reason: str = ""
    pages_fetched: int = 0
    records: int = 0
    detail_links_discovered: int = 0
    urls_skipped: int = 0
    http_statuses: list[int] = field(default_factory=list)
    parsing_failures: list[str] = field(default_factory=list)
    request_failures: list[str] = field(default_factory=list)
    last_successful_verification: str = ""
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.attempted and not self.skipped_reason and self.records > 0

    def as_diagnostics(self) -> dict:
        return {
            "source_id": self.source_id,
            "display_name": self.display_name,
            "engine": self.engine,
            "attempted": self.attempted,
            "ok": self.ok,
            "skipped_reason": self.skipped_reason,
            "pages_fetched": self.pages_fetched,
            "records": self.records,
            "detail_links_discovered": self.detail_links_discovered,
            "urls_skipped": self.urls_skipped,
            "http_statuses": list(self.http_statuses),
            "parsing_failures": list(self.parsing_failures),
            "request_failures": list(self.request_failures),
            "last_successful_verification": self.last_successful_verification,
            "errors": list(self.errors),
            "notes": list(self.notes),
        }


@dataclass
class DiscoveryReport:
    records: tuple[RawOpportunity, ...] = ()
    sources: tuple[SourceRun, ...] = ()
    grouped: dict[str, tuple[RawOpportunity, ...]] = field(default_factory=dict)

    def by_engine(self) -> dict[str, tuple[RawOpportunity, ...]]:
        return dict(self.grouped)

    def diagnostics(self) -> dict:
        return {
            "sources": [run.as_diagnostics() for run in self.sources],
            "total_records": len(self.records),
        }


class OpportunityDiscoverer:
    """Runs adapters with per-source isolation and polite pacing."""

    def __init__(
        self,
        adapters: list[OpportunityAdapter],
        *,
        fetcher: Fetcher = urllib_fetcher,
        max_records_per_source: int = 25,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        respect_robots: bool = True,
    ) -> None:
        self._adapters = adapters
        self._fetcher = fetcher
        self._max_records = max_records_per_source
        self._sleep = sleep
        self._clock = clock
        self._respect_robots = respect_robots
        self._robots_cache: dict[str, tuple[bool, str]] = {}

    def discover(self) -> DiscoveryReport:
        all_records: list[RawOpportunity] = []
        runs: list[SourceRun] = []
        grouped: dict[str, list[RawOpportunity]] = {}
        seen_urls: set[str] = set()

        for adapter in self._adapters:
            run = SourceRun(
                source_id=adapter.source_id,
                display_name=adapter.display_name,
                engine=adapter.engine,
            )
            if not adapter.enabled:
                run.attempted = False
                run.skipped_reason = adapter.status_reason or "Source is disabled."
                runs.append(run)
                continue

            source_records = self._run_adapter(adapter, run, seen_urls)
            run.records = len(source_records)
            grouped.setdefault(adapter.engine, []).extend(source_records)
            all_records.extend(source_records)
            runs.append(run)

        return DiscoveryReport(
            records=tuple(all_records),
            sources=tuple(runs),
            grouped={engine: tuple(items) for engine, items in grouped.items()},
        )

    # -- internals --------------------------------------------------------

    def _run_adapter(
        self, adapter: OpportunityAdapter, run: SourceRun, seen_urls: set[str]
    ) -> list[RawOpportunity]:
        collected: list[RawOpportunity] = []
        queued: list[str] = list(adapter.discovery_urls)
        visited: set[str] = set()
        budget = max(0, min(adapter.max_records, self._max_records))
        request_budget = max(0, budget + len(adapter.discovery_urls))
        page_budget = max(0, adapter.max_pages)
        requests_made = 0

        while queued and len(collected) < budget and requests_made < request_budget:
            url = queued.pop(0)
            if url in visited:
                continue
            visited.add(url)
            if run.pages_fetched >= page_budget:
                run.urls_skipped += 1
                continue

            if self._respect_robots and adapter.source_type in _HTML_SOURCE_TYPES:
                allowed, reason = self._robots_allows(url)
                if not allowed:
                    run.skipped_reason = reason
                    return collected

            requests_made += 1
            result = self._fetch(url, adapter)
            if result.status is not None:
                run.http_statuses.append(result.status)
            if not result.ok:
                error = f"{url}: {result.error or 'empty response'}"
                run.request_failures.append(error)
                run.errors.append(error)
                continue
            run.pages_fetched += 1

            try:
                page = adapter.parse_page(result.payload, url, fetched_at=self._clock())
            except Exception as error:  # isolation: one bad parser must not stop the run
                failure = f"{url}: parse failed ({error})"
                run.parsing_failures.append(failure)
                run.errors.append(failure)
                continue
            run.last_successful_verification = self._clock().isoformat()

            for record in page.records:
                if len(collected) >= budget:
                    break
                key = (record.official_url or record.discovery_url).strip().lower()
                if not key or key in seen_urls:
                    continue
                seen_urls.add(key)
                collected.append(record)

            run.detail_links_discovered += len(page.follow_urls)
            for follow in page.follow_urls:
                if follow not in visited and follow not in queued:
                    queued.append(follow)

        if queued:
            run.urls_skipped += len(queued)
        if not collected and not run.errors:
            run.notes.append("Source responded but yielded no matching records.")
        return collected

    def _fetch(self, url: str, adapter: OpportunityAdapter) -> FetchResult:
        if adapter.delay_seconds > 0:
            self._sleep(adapter.delay_seconds)
        return self._fetcher(url)

    def _robots_allows(self, url: str) -> tuple[bool, str]:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin in self._robots_cache:
            allowed, reason = self._robots_cache[origin]
            return allowed, reason

        result = self._fetcher(f"{origin}/robots.txt")
        if not result.ok or result.status == 404:
            self._robots_cache[origin] = (True, "")
            return True, ""

        disallowed = _disallowed_paths(result.payload, USER_AGENT)
        path = parsed.path or "/"
        for prefix in disallowed:
            if prefix and path.startswith(prefix):
                reason = f"robots.txt disallows {path} for this user agent."
                self._robots_cache[origin] = (False, reason)
                return False, reason
        self._robots_cache[origin] = (True, "")
        return True, ""


def _disallowed_paths(robots_text: str, user_agent: str) -> tuple[str, ...]:
    """Return Disallow prefixes applying to ``user_agent`` (exact group or ``*``)."""
    groups: dict[str, list[str]] = {}
    agents: list[str] = []
    disallows: list[str] = []

    def flush() -> None:
        for agent in agents:
            groups.setdefault(agent, []).extend(disallows)

    for raw_line in (robots_text or "").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "user-agent":
            if disallows:
                flush()
                agents = []
                disallows = []
            agents.append(value.lower())
        elif key == "disallow" and value:
            disallows.append(value)
    if disallows:
        flush()

    token = user_agent.split("/")[0].lower()
    paths: list[str] = []
    for name, values in groups.items():
        if name == "*" or name in token or token in name:
            paths.extend(values)
    return tuple(dict.fromkeys(paths))
