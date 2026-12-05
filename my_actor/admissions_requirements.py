"""Extract published admissions/examination signals without judging eligibility."""

from __future__ import annotations

import re

_EXAMS = ("IELTS", "TOEFL", "PTE", "Duolingo English Test", "GRE", "GMAT")
_OTHER = ("interview", "research proposal", "portfolio", "work experience", "entrance examination", "entrance exam")


def extract_admission_requirements(text: str) -> list[dict[str, str]]:
    """Return exact nearby official prose and a conservative requirement state."""
    findings: list[dict[str, str]] = []
    for name in (*_EXAMS, *_OTHER):
        pattern = re.compile(rf"[^.?!]{{0,180}}\b{re.escape(name)}\b[^.?!]{{0,220}}[.?!]", re.I)
        match = pattern.search(text or "")
        if not match:
            continue
        evidence = re.sub(r"\s+", " ", match.group(0)).strip()
        lowered = evidence.lower()
        if any(term in lowered for term in ("not required", "no requirement", "not necessary")):
            status = "not_required"
        elif any(term in lowered for term in ("waived", "waiver", "may be exempt", "exemption")):
            status = "waivable"
        elif any(term in lowered for term in ("optional", "if available", "recommended")):
            status = "optional"
        elif any(term in lowered for term in ("required", "must", "minimum", "submit")):
            status = "required"
        else:
            status = "unknown"
        findings.append({"requirement": name, "status": status, "evidence": evidence})
    return findings
