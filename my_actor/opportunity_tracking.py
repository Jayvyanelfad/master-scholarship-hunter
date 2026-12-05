"""Persistent opportunity tracking and change detection.

State lives in the Actor key-value store between runs.  Tracking answers four
questions the digest needs:

* is this opportunity new?
* what changed since we last saw it (status, compensation, eligibility, deadline)?
* has it closed, and is that provable from a real deadline?
* have we already emailed it unchanged?

An opportunity is never marked expired without a parseable deadline in the
past, and records are never deleted for being quiet.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
from typing import Any, Protocol

STATE_VERSION = 1
DEFAULT_KEY = "opportunity-tracker"

# Fields whose change is worth telling the user about.
TRACKED_FIELDS = (
    "match_status",
    "compensation_or_support",
    "eligibility_requirements",
    "application_deadline",
    "title",
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def fingerprint(opportunity: dict[str, Any]) -> str:
    """Stable hash of the fields that define an unchanged opportunity."""
    parts: list[str] = []
    for name in TRACKED_FIELDS:
        value = opportunity.get(name)
        if isinstance(value, (list, tuple)):
            value = "|".join(sorted(str(item) for item in value))
        parts.append(f"{name}={value}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


@dataclass
class TrackingDiff:
    new: tuple[str, ...] = ()
    changed: tuple[tuple[str, tuple[str, ...]], ...] = ()
    unchanged: tuple[str, ...] = ()
    expired: tuple[str, ...] = ()
    total_tracked: int = 0

    def changed_ids(self) -> tuple[str, ...]:
        return tuple(identifier for identifier, _kinds in self.changed)

    def as_dict(self) -> dict[str, Any]:
        return {
            "new": list(self.new),
            "changed": [
                {"identifier": identifier, "changes": list(kinds)}
                for identifier, kinds in self.changed
            ],
            "unchanged": len(self.unchanged),
            "expired": list(self.expired),
            "total_tracked": self.total_tracked,
        }


def empty_state() -> dict[str, Any]:
    return {"version": STATE_VERSION, "opportunities": {}, "source_health_history": {}}


def update_source_health(
    state: dict[str, Any], health: dict[str, Any], *, now: datetime | None = None
) -> dict[str, Any]:
    """Persist compact per-source run facts for transparent incremental runs."""
    moment = now or _utc_now()
    history = state.setdefault("source_health_history", {})
    for source_id, entry in health.items():
        if not isinstance(entry, dict):
            continue
        errors = int(entry.get("errors", 0) or 0)
        record = history.setdefault(source_id, {"runs": 0, "failures": 0})
        record.update({
            "last_attempted_at": _iso(moment),
            "last_successful_fetch": _iso(moment) if not errors else record.get("last_successful_fetch", ""),
            "last_discovery_count": int(entry.get("discovered", 0) or 0),
            "last_failure_reason": str(entry.get("note", "")) if errors else "",
            "source_health": "failed" if errors else "healthy",
            "runs": int(record.get("runs", 0)) + 1,
            "failures": int(record.get("failures", 0)) + (1 if errors else 0),
        })
    return state


def update_state(
    state: dict[str, Any] | None,
    opportunities: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> tuple[dict[str, Any], TrackingDiff]:
    """Merge a fresh batch of normalised opportunities into tracked state."""
    moment = now or _utc_now()
    state = deepcopy(state) if state else empty_state()
    tracked = state.setdefault("opportunities", {})

    new: list[str] = []
    changed: list[tuple[str, tuple[str, ...]]] = []
    unchanged: list[str] = []
    expired: list[str] = []

    for opportunity in opportunities:
        identifier = str(opportunity.get("identifier") or "").strip()
        if not identifier:
            continue
        current = tracked.get(identifier)
        deadline = opportunity.get("application_deadline")
        deadline_at = _parse(deadline)
        is_expired = bool(deadline_at and deadline_at < moment)

        if current is None:
            tracked[identifier] = {
                "identifier": identifier,
                "first_discovered": _iso(moment),
                "last_seen": _iso(moment),
                "last_verified": opportunity.get("last_verified_at"),
                "first_reported": None,
                "last_reported": None,
                "reported_fingerprint": None,
                "pending_changes": ["new"],
                "expired": is_expired,
                "opportunity": opportunity,
            }
            new.append(identifier)
            if is_expired:
                expired.append(identifier)
            continue

        kinds: list[str] = []
        if is_expired and not current.get("expired"):
            kinds.append("expired")
            current["expired"] = True
        elif not is_expired:
            current["expired"] = False

        for name in TRACKED_FIELDS:
            before = current.get("opportunity", {}).get(name)
            after = opportunity.get(name)
            if before != after:
                kinds.append(name)

        current["last_seen"] = _iso(moment)
        current["last_verified"] = opportunity.get("last_verified_at")
        current["opportunity"] = opportunity
        if kinds:
            pending = [
                kind for kind in current.get("pending_changes", []) if kind != "new"
            ]
            current["pending_changes"] = sorted(set(pending) | set(kinds))
            changed.append((identifier, tuple(dict.fromkeys(kinds))))
            if "expired" in kinds:
                expired.append(identifier)
        else:
            unchanged.append(identifier)

    return state, TrackingDiff(
        new=tuple(new),
        changed=tuple(changed),
        unchanged=tuple(unchanged),
        expired=tuple(expired),
        total_tracked=len(tracked),
    )


def needs_report(
    entry: dict[str, Any], *, now: datetime | None = None, quiet_days: int = 7
) -> bool:
    """True when an entry should appear in a new digest."""
    moment = now or _utc_now()
    if not entry.get("last_reported"):
        return True
    if entry.get("pending_changes"):
        return True
    last = _parse(entry.get("last_reported"))
    if last is None:
        return True
    return moment - last >= timedelta(days=quiet_days)


def reportable_entries(
    state: dict[str, Any], *, now: datetime | None = None, quiet_days: int = 7
) -> list[dict[str, Any]]:
    moment = now or _utc_now()
    return [
        entry
        for entry in state.get("opportunities", {}).values()
        if needs_report(entry, now=moment, quiet_days=quiet_days)
    ]


def scholarship_notification_ids(
    state: dict[str, Any], diff: TrackingDiff, *, now: datetime | None = None,
    digest_days: int = 7, deadline_days: int = 21,
) -> tuple[str, ...]:
    """Return actionable scholarship IDs; never trigger an empty-result email.

    New/changed non-rejected leads are immediate.  Quiet unchanged leads are
    only included in the configured digest, while deadlines approaching within
    ``deadline_days`` are surfaced even between digests.
    """
    moment = now or _utc_now()
    changed = set(diff.new) | set(diff.changed_ids())
    selected: list[str] = []
    for identifier, entry in state.get("opportunities", {}).items():
        opportunity = entry.get("opportunity", {})
        if str(opportunity.get("category", "")) != "masters_scholarship":
            continue
        if str(opportunity.get("match_status", "")).lower() == "rejected" or entry.get("expired"):
            continue
        deadline = _parse(opportunity.get("application_deadline"))
        approaching = bool(deadline and moment <= deadline <= moment + timedelta(days=deadline_days))
        if identifier in changed or approaching or needs_report(entry, now=moment, quiet_days=digest_days):
            selected.append(identifier)
    return tuple(selected)


def mark_reported(
    state: dict[str, Any],
    identifiers: list[str] | tuple[str, ...],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    moment = now or _utc_now()
    tracked = state.setdefault("opportunities", {})
    for identifier in identifiers:
        entry = tracked.get(identifier)
        if entry is None:
            continue
        entry["last_reported"] = _iso(moment)
        if not entry.get("first_reported"):
            entry["first_reported"] = _iso(moment)
        entry["reported_fingerprint"] = fingerprint(entry.get("opportunity", {}))
        entry["pending_changes"] = []
    return state


class TrackingRepository(Protocol):
    async def load(self) -> dict[str, Any]:
        ...

    async def save(self, state: dict[str, Any]) -> None:
        ...


@dataclass
class InMemoryTrackingRepository:
    """Test double that behaves like a persistent store."""

    state: dict[str, Any] = field(default_factory=empty_state)

    async def load(self) -> dict[str, Any]:
        return deepcopy(self.state)

    async def save(self, state: dict[str, Any]) -> None:
        self.state = deepcopy(state)


class KeyValueTrackingRepository:
    """Apify key-value store repository (one JSON record per Actor run)."""

    def __init__(self, key: str = DEFAULT_KEY) -> None:
        self.key = key

    async def load(self) -> dict[str, Any]:
        from apify import Actor

        stored = await Actor.get_value(self.key)
        if not isinstance(stored, dict) or "opportunities" not in stored:
            return empty_state()
        stored.setdefault("version", STATE_VERSION)
        return stored

    async def save(self, state: dict[str, Any]) -> None:
        from apify import Actor

        await Actor.set_value(self.key, state)
