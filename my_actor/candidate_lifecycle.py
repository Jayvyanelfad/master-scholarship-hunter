"""Explicit retention states between discovery and strict eligibility."""

from __future__ import annotations


def candidate_status(record: dict[str, object]) -> str:
    """Classify an evidence record without relaxing any strict gate."""
    if str(record.get("deadline_state", "")).lower() == "expired":
        return "expired"
    if str(record.get("match_status", "")).lower() == "strong_match":
        return "verified_eligible"
    for key in ("degree_match", "field_match", "funding_status", "nationality_match", "destination_match", "application_from_abroad", "residence_match"):
        if str(record.get(key, "")).lower() == "excluded":
            return "ineligible"
    if str(record.get("verification_status", "")).lower() != "verified":
        return "official_verification_pending"
    if str(record.get("nationality_match", "")).lower() == "unknown":
        return "needs_nationality_verification"
    if str(record.get("funding_status", "")).lower() == "unknown":
        return "needs_funding_verification"
    if str(record.get("degree_match", "")).lower() == "unknown":
        return "needs_degree_verification"
    if str(record.get("deadline_state", "")).lower() == "unknown":
        return "needs_deadline_verification"
    return "potentially_relevant"


def attach_candidate_lifecycle(record: dict[str, object]) -> dict[str, object]:
    """Attach state and evidence URLs while preserving the normalized record."""
    record["candidate_status"] = candidate_status(record)
    urls = []
    for key in ("discovery_url", "official_url", "url"):
        value = str(record.get(key, "")).strip()
        if value and value not in urls:
            urls.append(value)
    record["evidence_urls"] = urls
    return record
