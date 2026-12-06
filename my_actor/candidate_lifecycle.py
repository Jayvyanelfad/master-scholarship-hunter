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
    funding = str(record.get("funding", "")).lower()
    funding_status = str(record.get("funding_status", "")).lower()
    if funding_status == "verified_full":
        record["funding_classification"] = "fully_funded"
    elif funding_status == "excluded":
        record["funding_classification"] = "partially_funded"
    elif "fully funded" in funding or "full funding" in funding or "full scholarship" in funding:
        record["funding_classification"] = "potentially_fully_funded"
    else:
        record["funding_classification"] = "unknown"
    deadline = str(record.get("deadline_state", "")).lower()
    verified = str(record.get("verification_status", "")).lower() == "verified"
    if deadline == "expired":
        record["freshness_status"] = "closed"
    elif deadline == "upcoming":
        record["freshness_status"] = "upcoming"
    elif deadline == "active" and verified:
        # A future deadline alone does not prove the form is open.
        record["freshness_status"] = "deadline_unknown"
    elif not verified:
        record["freshness_status"] = "unverified"
    else:
        record["freshness_status"] = "deadline_unknown"
    urls = []
    for key in ("discovery_url", "official_url", "url"):
        value = str(record.get(key, "")).strip()
        if value and value not in urls:
            urls.append(value)
    record["evidence_urls"] = urls
    from .admissions_requirements import extract_admission_requirements
    record["exam_requirements"] = extract_admission_requirements(
        str(record.get("admission_requirements", ""))
    )
    ielts = next((item for item in record["exam_requirements"] if item["requirement"] == "IELTS"), None)
    if ielts is None:
        record["ielts_status"] = "requirement_unclear"
    elif ielts["status"] == "not_required":
        record["ielts_status"] = "ielts_not_required"
    elif ielts["status"] == "waivable":
        record["ielts_status"] = "ielts_waiver_available"
    elif ielts["status"] == "required":
        record["ielts_status"] = "ielts_required"
    else:
        record["ielts_status"] = "requirement_unclear"
    # Ranking explains evidence strength; it never overrules a hard gate.
    score = 0
    score += 25 if str(record.get("nationality_match", "")) == "eligible" else 0
    score += 25 if str(record.get("funding_status", "")) == "verified_full" else 0
    score += 15 if str(record.get("degree_match", "")) == "eligible" else 0
    score += 15 if str(record.get("field_match", "")) == "eligible" else 0
    score += 10 if record["freshness_status"] in {"open", "upcoming"} else 0
    score += 10 if record["ielts_status"] in {"ielts_not_required", "ielts_waiver_available"} else 0
    record["profile_fit_score"] = score
    return record
