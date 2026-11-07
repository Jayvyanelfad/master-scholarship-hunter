"""Translate an evaluated scholarship record into the shared opportunity contract.

The existing strict scholarship evaluator returns a flat dictionary (see
``my_actor.profile_rules.evaluate_scholarship``) that the crawler assembles
into a dataset record (see ``my_actor.pipeline.assemble_record``).  This module
is the single supported bridge from that legacy shape to
``my_actor.opportunity_models.Opportunity``.

Fidelity rules, all of them deliberate:

* A match is never upgraded.  Only ``strong_match``, ``possible_match`` and
  ``rejected`` survive as themselves; every other or missing value becomes
  ``needs_verification``.
* A legacy ``strong_match`` that no longer satisfies the shared contract is
  downgraded to ``needs_verification`` and the reason is recorded, never
  silently repaired.
* Unknown answers stay ``"unknown"``.  They are listed as missing evidence so
  no downstream consumer can mistake them for an eligibility decision.
* No URL and no timestamp is ever invented.  A record that cannot be
  represented without fabrication raises ``UnsupportedRecordError``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
import hashlib
from typing import Any

from .opportunity_models import (
    EvidenceProvenance,
    MatchStatus,
    Opportunity,
    OpportunityCategory,
    ScholarshipDetails,
    WorkArrangement,
)


class UnsupportedRecordError(ValueError):
    """Raised when a record cannot be bridged without inventing evidence."""


_LEGACY_MATCH_STATUS = {
    "strong_match": MatchStatus.STRONG_MATCH,
    "possible_match": MatchStatus.POSSIBLE_MATCH,
    "rejected": MatchStatus.REJECTED,
}

# Legacy gate field -> what a reader must still verify.  Each entry names the
# dataset field holding the decision and the missing-evidence sentence used
# when that decision is not affirmative.
_MISSING_EVIDENCE_BY_GATE = (
    ("nationality_match", "Nationality eligibility for Benin"),
    ("destination_match", "Destination-country eligibility"),
    ("application_from_abroad", "Application-from-abroad eligibility"),
    ("deadline_state", "A parseable application deadline"),
)

_AFFIRMATIVE = {"eligible", "verified_full", "active", "upcoming"}


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _first_text(record: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = _text(record.get(key))
        if value:
            return value
    return ""


def _parse_timestamp(value: Any) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_deadline(record: Mapping[str, Any]) -> datetime | None:
    """Return the evaluated deadline, but only when it is actually upcoming."""
    if _text(record.get("deadline_state")) not in {"active", "upcoming"}:
        return None
    deadlines = record.get("deadlines")
    if not isinstance(deadlines, (list, tuple)):
        return None
    for item in deadlines:
        text = _text(item)
        if not text:
            continue
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            continue
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    return None


def _build_evidence(record: Mapping[str, Any], retrieved_at: datetime) -> tuple[EvidenceProvenance, ...]:
    evidence: list[EvidenceProvenance] = []
    seen: set[tuple[str, str]] = set()
    for key, value in record.items():
        if not (str(key).endswith("_evidence") and isinstance(value, list)):
            continue
        for item in value:
            if not isinstance(item, Mapping):
                continue
            claim = _text(item.get("claim"))
            source_url = _text(item.get("source_url"))
            if not claim or not source_url.startswith(("https://", "http://")):
                continue
            signature = (claim, source_url)
            if signature in seen:
                continue
            seen.add(signature)
            evidence.append(
                EvidenceProvenance(
                    claim=claim,
                    source_url=source_url,
                    source_type=_text(item.get("source_type")) or "unknown",
                    retrieved_at=retrieved_at,
                    confidence=_text(item.get("confidence")) or "unknown",
                )
            )
    return tuple(evidence)


def _build_eligibility_requirements(record: Mapping[str, Any]) -> tuple[str, ...]:
    labels = (
        ("degree_requirements", "Degree"),
        ("field_requirements", "Field"),
        ("nationality_requirements", "Nationality"),
        ("cgpa_requirements", "CGPA"),
    )
    requirements: list[str] = []
    for key, label in labels:
        value = _text(record.get(key))
        if value:
            requirements.append(f"{label}: {value}")
    return tuple(requirements)


def _build_missing_evidence(record: Mapping[str, Any], funding_verified: bool) -> tuple[str, ...]:
    missing: list[str] = []
    if not funding_verified:
        missing.append("Verified full tuition plus living support")
    for key, description in _MISSING_EVIDENCE_BY_GATE:
        if _text(record.get(key)).lower() not in _AFFIRMATIVE:
            missing.append(description)
    if _text(record.get("verification_status")) != "verified":
        missing.append("Official verification of the opportunity page")
    requirements_missing = record.get("profile_requirements_missing")
    if isinstance(requirements_missing, (list, tuple)):
        for item in requirements_missing:
            text = _text(item)
            if text and text not in missing:
                missing.append(text)
    return tuple(missing)


def _build_unresolved_notes(record: Mapping[str, Any]) -> tuple[str, ...]:
    notes: list[str] = []
    warnings = record.get("warnings")
    if isinstance(warnings, (list, tuple)):
        for item in warnings:
            text = _text(item)
            if text and text not in notes:
                notes.append(text)
    return tuple(notes)


def _stable_identifier(canonical_url: str, official_url: str) -> str:
    """Deterministic identity: discovery record plus its official page.

    Both URLs participate, so two scholarship announcements that resolve to
    different official pages are never collapsed into one opportunity.
    """
    basis = f"{canonical_url}|{official_url}"
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]
    return f"masters_scholarship:{digest}"


def opportunity_from_scholarship_record(record: Mapping[str, Any]) -> Opportunity:
    """Bridge one evaluated scholarship record into an ``Opportunity``.

    The input is the dictionary produced by the strict scholarship pipeline.
    The output is authoritative about *what was proven*, never about what the
    next engine hopes to prove.
    """
    if not isinstance(record, Mapping):
        raise UnsupportedRecordError("A scholarship record must be a mapping.")

    record_type = _text(record.get("record_type")).lower()
    if record_type and record_type != "scholarship":
        raise UnsupportedRecordError(
            f"Only scholarship records can be bridged here; got {record_type!r}."
        )

    official_url = _first_text(record, "official_url", "url", "discovery_url")
    discovery_url = _first_text(record, "discovery_url", "official_url", "url")
    if not official_url.startswith(("https://", "http://")):
        raise UnsupportedRecordError("The record has no usable official URL.")
    if not discovery_url.startswith(("https://", "http://")):
        raise UnsupportedRecordError("The record has no usable discovery URL.")

    verified_at = _parse_timestamp(record.get("verification_timestamp")) or _parse_timestamp(
        record.get("discovery_timestamp")
    )
    if verified_at is None:
        raise UnsupportedRecordError(
            "The record has neither a verification nor a discovery timestamp."
        )

    funding_verified = _text(record.get("funding_status")) == "verified_full"
    details = ScholarshipDetails(
        degree_level=_first_text(record, "degree_requirements") or "Master's",
        full_tuition_verified=funding_verified,
        living_support_verified=funding_verified,
        nationality_eligibility=_text(record.get("nationality_match")).lower() or "unknown",
        destination_eligibility=_text(record.get("destination_match")).lower() or "unknown",
        application_location_eligibility=(
            _text(record.get("application_from_abroad")).lower() or "unknown"
        ),
    )

    missing_evidence = _build_missing_evidence(record, funding_verified)
    unresolved_notes = list(_build_unresolved_notes(record))
    match_status = _LEGACY_MATCH_STATUS.get(
        _text(record.get("match_status")).lower(), MatchStatus.NEEDS_VERIFICATION
    )

    reasons = record.get("reasons")
    match_reasons = tuple(
        _text(item) for item in reasons if _text(item)
    ) if isinstance(reasons, (list, tuple)) else ()

    canonical_url = _first_text(record, "canonical_url") or official_url

    def build(status: MatchStatus) -> Opportunity:
        return Opportunity(
            identifier=_stable_identifier(canonical_url, official_url),
            category=OpportunityCategory.MASTERS_SCHOLARSHIP,
            title=_first_text(record, "title") or "Unknown scholarship",
            organization=_first_text(record, "provider", "source_name", "source_id") or "Unknown",
            official_url=official_url,
            discovery_url=discovery_url,
            country=_first_text(record, "destination"),
            location=_first_text(record, "destination"),
            work_arrangement=WorkArrangement.NOT_APPLICABLE,
            compensation_or_support=_first_text(record, "funding") or "Unknown",
            application_deadline=_parse_deadline(record),
            eligibility_requirements=_build_eligibility_requirements(record),
            evidence=_build_evidence(record, verified_at),
            match_status=status,
            match_reasons=match_reasons,
            missing_evidence=missing_evidence,
            last_verified_at=verified_at,
            category_details=details,
            unresolved_notes=tuple(unresolved_notes),
        )

    try:
        return build(match_status)
    except ValueError as error:
        if match_status is not MatchStatus.STRONG_MATCH:
            raise
        # The legacy evaluator called this a strong match, but the shared
        # contract disagrees. Downgrade instead of overstating, and say why.
        unresolved_notes.append(
            f"Legacy record claimed a strong match but the shared contract "
            f"could not verify it: {error}"
        )
        return build(MatchStatus.NEEDS_VERIFICATION)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def opportunity_to_record(opportunity: Opportunity) -> dict[str, Any]:
    """Serialize an ``Opportunity`` into a JSON-safe dataset dictionary."""
    details = opportunity.category_details
    details_record: dict[str, Any] = {"type": type(details).__name__}
    for key, value in asdict(details).items():
        details_record[key] = list(value) if isinstance(value, tuple) else value
    return {
        "identifier": opportunity.identifier,
        "category": opportunity.category.value,
        "title": opportunity.title,
        "organization": opportunity.organization,
        "official_url": opportunity.official_url,
        "discovery_url": opportunity.discovery_url,
        "country": opportunity.country,
        "location": opportunity.location,
        "work_arrangement": opportunity.work_arrangement.value,
        "compensation_or_support": opportunity.compensation_or_support,
        "application_deadline": _iso(opportunity.application_deadline),
        "eligibility_requirements": list(opportunity.eligibility_requirements),
        "evidence": [
            {
                "claim": item.claim,
                "source_url": item.source_url,
                "source_type": item.source_type,
                "retrieved_at": _iso(item.retrieved_at),
                "confidence": item.confidence,
            }
            for item in opportunity.evidence
        ],
        "match_status": opportunity.match_status.value,
        "match_reasons": list(opportunity.match_reasons),
        "missing_evidence": list(opportunity.missing_evidence),
        "unresolved_notes": list(opportunity.unresolved_notes),
        "last_verified_at": _iso(opportunity.last_verified_at),
        "category_details": details_record,
    }


def attach_normalized_opportunity(record: dict[str, Any]) -> dict[str, Any]:
    """Add the normalized opportunity view to a legacy dataset record.

    Additive and fail-soft by design: every legacy field is preserved, and a
    record that cannot be represented without fabrication is returned unchanged
    with an ``opportunity_error`` explanation instead of being dropped.
    """
    if not isinstance(record, dict):
        return record
    try:
        opportunity = opportunity_from_scholarship_record(record)
    except UnsupportedRecordError as error:
        record.setdefault("opportunity_error", str(error))
        return record
    except Exception as error:  # pragma: no cover - defensive
        record.setdefault("opportunity_error", f"Normalization failed: {error}")
        return record
    record["opportunity"] = opportunity_to_record(opportunity)
    return record
