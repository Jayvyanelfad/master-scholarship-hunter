"""Registry of real opportunity sources.

Only sources whose parser exists *and* whose endpoint was verified are enabled.
A source that is declared but unreachable stays ``enabled=False`` with a status
reason, so diagnostics never imply discovery that did not happen.
"""

from __future__ import annotations

from .arbeitnow import ArbeitnowAdapter
from .base import DiscoveryPage, OpportunityAdapter, SourceStatus
from .remoteok import RemoteOkAdapter
from .resartis import ResArtisAdapter
from .weworkremotely import WeWorkRemotelyAdapter

ENGINES = ("technology", "music", "language")


def build_opportunity_adapters(engine: str | None = None) -> list[OpportunityAdapter]:
    """Return adapters for one engine, or all engines when ``engine`` is None."""
    adapters: list[OpportunityAdapter] = [
        RemoteOkAdapter(),
        WeWorkRemotelyAdapter(engine="technology"),
        ArbeitnowAdapter(engine="technology"),
        WeWorkRemotelyAdapter(engine="language"),
        ArbeitnowAdapter(engine="language"),
        ResArtisAdapter(),
    ]
    if engine is None:
        return adapters
    return [adapter for adapter in adapters if adapter.engine == engine]


def source_statuses(engine: str | None = None) -> list[SourceStatus]:
    return [
        SourceStatus(
            source_id=adapter.source_id,
            display_name=adapter.display_name,
            engine=adapter.engine,
            enabled=adapter.enabled,
            status_reason=adapter.status_reason,
            discovery_urls=adapter.discovery_urls,
            source_type=adapter.source_type,
            notes=adapter.notes,
        )
        for adapter in build_opportunity_adapters(engine)
    ]


__all__ = [
    "DiscoveryPage",
    "ENGINES",
    "OpportunityAdapter",
    "SourceStatus",
    "build_opportunity_adapters",
    "source_statuses",
]
