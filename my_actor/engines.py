"""Shared engine contract for every Opportunity Hunter category.

Each engine turns verbatim ``RawOpportunity`` records into a canonical
``Opportunity`` plus an auditable list of gates.  The contract exists so the
runner, emailer and tracker can treat categories uniformly without letting one
category's rules leak into another.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .opportunity_extraction import RawOpportunity
from .opportunity_models import MatchStatus, Opportunity, OpportunityCategory


@dataclass(frozen=True)
class Gate:
    """One eligibility question the engine asked and answered."""

    name: str
    status: str  # eligible | excluded | unknown | not_applicable
    detail: str = ""

    @property
    def is_excluded(self) -> bool:
        return self.status == "excluded"

    @property
    def is_known(self) -> bool:
        return self.status in {"eligible", "excluded", "not_applicable"}


@dataclass(frozen=True)
class EngineEvaluation:
    """The canonical result of one engine run over one record."""

    opportunity: Opportunity
    gates: tuple[Gate, ...]

    @property
    def status(self) -> MatchStatus:
        return self.opportunity.match_status

    def gate(self, name: str) -> Gate | None:
        for gate in self.gates:
            if gate.name == name:
                return gate
        return None

    def excluded_gates(self) -> tuple[Gate, ...]:
        return tuple(gate for gate in self.gates if gate.is_excluded)

    def unknown_gates(self) -> tuple[Gate, ...]:
        return tuple(gate for gate in self.gates if gate.status == "unknown")


class Engine(Protocol):
    """An independently runnable opportunity category."""

    engine_id: str
    category: OpportunityCategory

    def evaluate(self, raw: RawOpportunity) -> EngineEvaluation:
        ...


def decide_status(gates: tuple[Gate, ...], *, required: tuple[str, ...]) -> MatchStatus:
    """Turn gate answers into a match status.

    * any excluded required gate -> rejected
    * every required gate eligible/not_applicable -> strong_match
    * otherwise -> possible_match (something real is still unknown)

    ``needs_verification`` is reserved for records that could not be parsed
    into a category at all; individual gates are what block a strong match.
    """
    if any(gate.is_excluded for gate in gates):
        return MatchStatus.REJECTED
    required_gates = [gate for gate in gates if gate.name in required]
    if required_gates and all(gate.status in {"eligible", "not_applicable"} for gate in required_gates):
        return MatchStatus.STRONG_MATCH
    return MatchStatus.POSSIBLE_MATCH


def missing_evidence(gates: tuple[Gate, ...]) -> tuple[str, ...]:
    """Describe exactly which answers are still unknown."""
    return tuple(
        gate.detail or f"{gate.name.replace('_', ' ')} not verified"
        for gate in gates
        if gate.status == "unknown"
    )


def rejection_reasons(gates: tuple[Gate, ...]) -> tuple[str, ...]:
    return tuple(
        gate.detail or f"{gate.name.replace('_', ' ')} is excluded"
        for gate in gates
        if gate.is_excluded
    )
