"""Unified, independently runnable engine orchestration.

A run selects one or more engines.  Each engine is discovered and evaluated
inside its own boundary: a failure in one engine is reported and the others
still run.  No engine's schema or rules are reused by another.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .engines import EngineEvaluation
from .language_rules import LanguageEngine
from .music_rules import MusicEngine
from .opportunity_adapters import build_opportunity_adapters
from .opportunity_bridge import opportunity_to_record
from .opportunity_discovery import DiscoveryReport, OpportunityDiscoverer
from .opportunity_extraction import RawOpportunity
from .opportunity_models import MatchStatus
from .technology_rules import TechnologyEngine

SCHOLARSHIPS = "scholarships"
TECHNOLOGY = "technology"
MUSIC = "music"
LANGUAGE = "language"

# Public option name -> internal engine id.
ENGINE_ALIASES = {
    "scholarships": SCHOLARSHIPS,
    "scholarship": SCHOLARSHIPS,
    "technology": TECHNOLOGY,
    "tech": TECHNOLOGY,
    "music": MUSIC,
    "creative": MUSIC,
    "language": LANGUAGE,
    "languages": LANGUAGE,
    "international": LANGUAGE,
}

DISCOVERY_ENGINES = (TECHNOLOGY, MUSIC, LANGUAGE)
ALL_ENGINES = (SCHOLARSHIPS, TECHNOLOGY, MUSIC, LANGUAGE)


def select_engines(selection: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Normalize a user selection into engine ids, preserving order."""
    if not selection:
        return (SCHOLARSHIPS,)
    chosen: list[str] = []
    for raw in selection:
        name = str(raw or "").strip().lower()
        if not name:
            continue
        if name in {"all", "*", "everything"}:
            return ALL_ENGINES
        engine = ENGINE_ALIASES.get(name)
        if engine and engine not in chosen:
            chosen.append(engine)
    return tuple(chosen) or (SCHOLARSHIPS,)


@dataclass
class EngineOutcome:
    engine: str
    evaluations: tuple[EngineEvaluation, ...] = ()
    error: str = ""
    source_diagnostics: tuple[dict, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.error

    def counts(self) -> dict[str, int]:
        counts = {status.value: 0 for status in MatchStatus}
        for evaluation in self.evaluations:
            counts[evaluation.status.value] += 1
        return counts

    @property
    def strong(self) -> tuple[EngineEvaluation, ...]:
        return tuple(e for e in self.evaluations if e.status is MatchStatus.STRONG_MATCH)

    @property
    def possible(self) -> tuple[EngineEvaluation, ...]:
        return tuple(e for e in self.evaluations if e.status is MatchStatus.POSSIBLE_MATCH)

    @property
    def needs_verification(self) -> tuple[EngineEvaluation, ...]:
        return tuple(
            e for e in self.evaluations if e.status is MatchStatus.NEEDS_VERIFICATION
        )

    @property
    def rejected(self) -> tuple[EngineEvaluation, ...]:
        return tuple(e for e in self.evaluations if e.status is MatchStatus.REJECTED)


@dataclass
class RunResult:
    requested: tuple[str, ...]
    outcomes: dict[str, EngineOutcome] = field(default_factory=dict)
    discovery: DiscoveryReport | None = None

    def outcome(self, engine: str) -> EngineOutcome:
        return self.outcomes.get(engine, EngineOutcome(engine=engine))

    @property
    def failed_engines(self) -> tuple[str, ...]:
        return tuple(name for name, outcome in self.outcomes.items() if not outcome.ok)

    def counts(self) -> dict[str, int]:
        totals = {status.value: 0 for status in MatchStatus}
        for outcome in self.outcomes.values():
            for status, value in outcome.counts().items():
                totals[status] += value
        return totals

    def records(self) -> list[dict]:
        """Dataset records for every evaluated opportunity.

        Key fields are mirrored at the top level so dataset views and existing
        consumers can filter uniformly across scholarship and opportunity rows.
        """
        records: list[dict] = []
        for engine, outcome in self.outcomes.items():
            for evaluation in outcome.evaluations:
                opportunity = evaluation.opportunity
                serialized = opportunity_to_record(opportunity)
                records.append(
                    {
                        "record_type": "opportunity",
                        "engine": engine,
                        "title": opportunity.title,
                        "organization": opportunity.organization,
                        "match_status": opportunity.match_status.value,
                        "official_url": opportunity.official_url,
                        "url": opportunity.official_url,
                        "location": opportunity.location,
                        "application_deadline": serialized["application_deadline"],
                        "opportunity": serialized,
                        "gates": [
                            {"name": gate.name, "status": gate.status, "detail": gate.detail}
                            for gate in evaluation.gates
                        ],
                    }
                )
        return records

    def diagnostics(self) -> dict:
        return {
            "requested": list(self.requested),
            "engines": {
                name: {
                    "ok": outcome.ok,
                    "error": outcome.error,
                    "counts": outcome.counts(),
                    "sources": list(outcome.source_diagnostics),
                }
                for name, outcome in self.outcomes.items()
            },
            "discovery": self.discovery.diagnostics() if self.discovery else None,
        }


ENGINE_IMPLEMENTATIONS = {
    TECHNOLOGY: TechnologyEngine,
    MUSIC: MusicEngine,
    LANGUAGE: LanguageEngine,
}


def run_engines(
    selection: list[str] | tuple[str, ...] | None,
    *,
    discoverer: OpportunityDiscoverer | None = None,
    today: date | None = None,
) -> RunResult:
    """Discover and evaluate every selected non-scholarship engine.

    Scholarship discovery stays with the existing crawler; this runner reports
    an honest empty, successful outcome for it so callers see a uniform shape.
    """
    requested = select_engines(selection)
    result = RunResult(requested=requested)

    discovery_engines = [engine for engine in requested if engine in DISCOVERY_ENGINES]
    report: DiscoveryReport | None = None
    discovery_error = ""
    if discovery_engines:
        adapters = []
        for engine in discovery_engines:
            adapters.extend(build_opportunity_adapters(engine))
        try:
            report = (discoverer or OpportunityDiscoverer(adapters)).discover()
            result.discovery = report
        except Exception as error:  # a discovery crash must not kill the run
            discovery_error = f"Discovery failed: {error}"

    discovery_diagnostics: dict[str, list[dict]] = {}
    if report is not None:
        for run in report.sources:
            discovery_diagnostics.setdefault(run.engine, []).append(run.as_diagnostics())

    for engine in requested:
        if engine == SCHOLARSHIPS:
            result.outcomes[engine] = EngineOutcome(engine=engine)
            continue
        if discovery_error:
            result.outcomes[engine] = EngineOutcome(engine=engine, error=discovery_error)
            continue
        implementation = ENGINE_IMPLEMENTATIONS.get(engine)
        if implementation is None:
            result.outcomes[engine] = EngineOutcome(
                engine=engine, error=f"No implementation registered for '{engine}'."
            )
            continue

        records = report.by_engine().get(engine, ()) if report else ()
        result.outcomes[engine] = _evaluate_engine(
            engine,
            implementation(),
            records,
            discovery_diagnostics.get(engine, []),
            today=today,
        )
    return result


def _evaluate_engine(
    engine: str,
    implementation,
    records: tuple[RawOpportunity, ...],
    source_diagnostics: list[dict],
    *,
    today: date | None,
) -> EngineOutcome:
    evaluations: list[EngineEvaluation] = []
    errors: list[str] = []
    for record in records:
        try:
            evaluations.append(implementation.evaluate(record, today=today))
        except Exception as error:  # isolate one malformed opportunity
            errors.append(f"{record.official_url or record.title}: {error}")
    return EngineOutcome(
        engine=engine,
        evaluations=tuple(evaluations),
        error="; ".join(errors),
        source_diagnostics=tuple(source_diagnostics),
    )
