"""Permitted search-provider discovery for newly published scholarship calls.

This module deliberately uses a documented JSON API, never scraped search
result HTML.  The optional Brave Search API key is read only at runtime from
the ``BRAVE_SEARCH_API_KEY`` Actor secret.  With no key configured it returns
a visible skipped diagnostic, allowing the official-source crawl to continue.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen


SEARCH_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
DESTINATIONS = (
    "Canada", "France", "Austria", "Australia", "United States", "Belgium", "China",
    "Germany", "Netherlands", "Sweden", "Norway", "Finland", "Switzerland",
    "United Kingdom", "Ireland", "Italy", "Spain", "Portugal", "Japan", "South Korea", "Singapore",
)
FIELDS = ("Computer Science", "Artificial Intelligence", "Data Science", "Cybersecurity")


@dataclass(frozen=True)
class SearchCandidate:
    title: str
    url: str
    description: str
    query: str


@dataclass(frozen=True)
class SearchDiscoveryReport:
    provider: str
    attempted: bool
    queries: tuple[str, ...] = ()
    candidates: tuple[SearchCandidate, ...] = ()
    pages_searched: int = 0
    error: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "attempted": self.attempted,
            "queries": list(self.queries),
            "candidates": len(self.candidates),
            "pages_searched": self.pages_searched,
            "error": self.error,
        }


def build_queries(*, limit: int = 24) -> tuple[str, ...]:
    """Generate varied, bounded queries instead of a small fixed list."""
    templates = (
        '"fully funded" Master scholarship {field} international students {country}',
        'Master scholarship "tuition" "stipend" {field} {country}',
        '2027 Master scholarship {field} African students {country}',
        'newly announced Master scholarship {field} international {country}',
    )
    queries: list[str] = [
        '"fully funded" Master scholarship "Benin" Computer Science',
        '"Erasmus Mundus" Master "Computer Science" scholarship 2027',
    ]
    # Rotate templates first so a bounded run covers many countries rather
    # than exhausting every variant for the first destination.
    for template in templates:
        for country in DESTINATIONS:
            for field in FIELDS:
                queries.append(template.format(country=country, field=field))
                if len(queries) >= max(1, limit):
                    return tuple(dict.fromkeys(queries))
    return tuple(dict.fromkeys(queries[: max(1, limit)]))


def _valid_result_url(url: object) -> str:
    value = str(url or "").strip()
    parsed = urlparse(value)
    return value if parsed.scheme == "https" and parsed.hostname else ""


def discover_with_brave(*, max_queries: int = 24, results_per_query: int = 5, api_key: str | None = None) -> SearchDiscoveryReport:
    """Fetch API results and retain leads for official-page verification.

    Results are discovery leads only; they never become eligible scholarships
    without the existing official verification pipeline.
    """
    queries = build_queries(limit=max_queries)
    key = (api_key if api_key is not None else os.getenv("BRAVE_SEARCH_API_KEY", "")).strip()
    if not key:
        return SearchDiscoveryReport(
            provider="brave_search_api", attempted=False, queries=queries,
            error="Skipped: BRAVE_SEARCH_API_KEY is not configured.",
        )
    candidates: list[SearchCandidate] = []
    seen: set[str] = set()
    for query in queries:
        params = urlencode({"q": query, "count": max(1, min(results_per_query, 20))})
        request = Request(
            f"{SEARCH_ENDPOINT}?{params}",
            headers={"Accept": "application/json", "X-Subscription-Token": key},
        )
        try:
            with urlopen(request, timeout=20) as response:  # noqa: S310 - fixed API endpoint
                payload = json.loads(response.read().decode("utf-8", errors="replace"))
        except Exception as error:
            return SearchDiscoveryReport(
                provider="brave_search_api", attempted=True, queries=queries,
                candidates=tuple(candidates), pages_searched=queries.index(query),
                error=f"Search API failed: {error}",
            )
        for item in payload.get("web", {}).get("results", []):
            url = _valid_result_url(item.get("url")) if isinstance(item, dict) else ""
            if not url or url in seen:
                continue
            seen.add(url)
            candidates.append(SearchCandidate(
                title=str(item.get("title") or "").strip(), url=url,
                description=str(item.get("description") or "").strip(), query=query,
            ))
    return SearchDiscoveryReport(
        provider="brave_search_api", attempted=True, queries=queries,
        candidates=tuple(candidates), pages_searched=len(queries),
    )
