"""Saxophone, music and creative opportunity engine.

Separate from the scholarship and technology engines.  It accepts paid gigs,
supported artist programmes, residencies, competitions, exchanges, grants and
workshops, and refuses to treat exposure as compensation.

The applicant's real position is respected exactly:

* saxophone player with volunteer and live performance experience in Benin,
  South Africa and India,
* a music diploma whose name and institution are unverified,
* does **not** read sheet music,
* not focused on classical music.

Therefore a sheet-music requirement is a hard exclusion, a formal
qualification requirement cannot be a strong match, and classical-only calls
are neither fetishised nor automatically rejected.
"""

from __future__ import annotations

from datetime import date
import hashlib
import re

from .engines import (
    EngineEvaluation,
    Gate,
    decide_status,
    missing_evidence as gates_missing_evidence,
    rejection_reasons,
)
from .opportunity_extraction import (
    RawOpportunity,
    SupportKind,
    classify_support,
    clean,
    deadline_state,
    has_material_support,
    lowered,
    next_deadline,
)
from .opportunity_models import (
    MatchStatus,
    Opportunity,
    OpportunityCategory,
    MusicCreativeDetails,
    WorkArrangement,
)

REQUIRED_GATES = (
    "evidence",
    "relevant",
    "support",
    "notation",
    "qualification",
    "instrument",
)

_OPPORTUNITY_KINDS = (
    ("residency", re.compile(r"\bresiden(?:cy|cies)\b", re.I)),
    ("festival", re.compile(r"\bfestivals?\b", re.I)),
    ("competition", re.compile(r"\bcompetitions?\b|\bcontest\b", re.I)),
    ("audition", re.compile(r"\bauditions?\b", re.I)),
    ("grant", re.compile(r"\bgrants?\b|\bbursar(?:y|ies)\b", re.I)),
    ("exchange", re.compile(r"\bexchanges?\b|\bmobility\b", re.I)),
    ("workshop", re.compile(r"\bworkshops?\b|\bmasterclass\b|\bclasses\b", re.I)),
    ("gig", re.compile(r"\bgigs?\b|\bconcert\b|\blive music\b", re.I)),
)

_NOTATION_NEGATIONS = (
    "no sheet music", "sheet music is not", "sheet music not", "not required to read",
    "no sight reading", "no sight-reading", "no music notation", "without sheet music",
    "need not read", "do not need to read", "does not require", "no notation required",
    "no requirement to read",
)
_NOTATION_REQUIREMENTS = (
    "must read sheet music", "read sheet music", "read music", "reading music",
    "sight read", "sight-read", "sight reading", "sight-reading",
    "music notation", "musical notation",
)
_QUALIFICATION_TERMS = (
    "music degree", "degree in music", "conservatory", "diploma in music",
    "bachelor of music", "master of music", "formal music qualification",
    "formal qualification in music", "music qualification", "formal training in music",
)
_PROFESSIONAL_EXPERIENCE_TERMS = (
    "professional orchestra", "professional orchestral experience",
    "years of professional performance", "professional ensemble experience",
)

_SAXOPHONE_TERMS = ("saxophone", "saxophone player", "saxophonist", "sax ")
# Other instruments, used only to prove an explicit mismatch.
_OTHER_INSTRUMENTS = (
    "violin", "viola", "cello", "double bass", "piano", "trumpet", "trombone",
    "flute", "clarinet", "oboe", "bassoon", "harp", "guitar", "drums",
    "percussion", "singer", "vocalist",
)

_GENERIC_CREATIVE_TERMS = (
    "artist", "musician", "creative", "performance", "performer", "composer",
    "music", "cultural", "artistic",
)

SUPPORT_LABELS = {
    SupportKind.FEE.value: "Performance fee",
    SupportKind.STIPEND.value: "Stipend",
    SupportKind.TRAVEL.value: "Travel support",
    SupportKind.ACCOMMODATION.value: "Accommodation",
    SupportKind.MEALS.value: "Meals",
    SupportKind.GRANT.value: "Grant",
    SupportKind.IN_KIND.value: "In-kind support",
    SupportKind.NONE.value: "No support (exposure only)",
    SupportKind.UNKNOWN.value: "Support not stated",
}

_WORK_ARRANGEMENT = WorkArrangement.NOT_APPLICABLE


def _stable_identifier(*parts: str) -> str:
    basis = "|".join(part.strip().lower() for part in parts if part.strip())
    return "music:" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def classify_opportunity_kind(title: str, description: str = "") -> str:
    text = f"{clean(title)} {clean(description)}"
    for kind, pattern in _OPPORTUNITY_KINDS:
        if pattern.search(text):
            return kind
    return "creative_opportunity"


def _contains_any(text: str, terms: tuple[str, ...]) -> bool:
    value = lowered(text)
    return any(term in value for term in terms)


class MusicEngine:
    """Evaluate one music or creative opportunity against the profile."""

    engine_id = "music"

    def evaluate(self, raw: RawOpportunity, *, today: date | None = None) -> EngineEvaluation:
        combined = " ".join(
            (
                raw.title, raw.description, raw.eligibility_text, raw.skills_text,
                raw.experience_text, raw.support_text,
            )
        )
        support_text = f"{raw.support_text} {raw.compensation_text} {raw.description}"
        support = classify_support(support_text)
        kind = classify_opportunity_kind(raw.title, raw.description)
        deadline = deadline_state(raw.deadline_text, today=today)

        notation_required = self._notation_answer(combined)
        qualification_required = self._qualification_answer(combined)

        gates = (
            self._evidence_gate(raw),
            self._relevance_gate(combined),
            self._support_gate(support),
            self._notation_gate(notation_required),
            self._qualification_gate(qualification_required),
            self._instrument_gate(combined),
            self._professional_experience_gate(raw.experience_text),
            self._deadline_gate(deadline),
        )

        status = decide_status(gates, required=REQUIRED_GATES)
        missing = gates_missing_evidence(tuple(g for g in gates if g.name in REQUIRED_GATES))

        if status is MatchStatus.STRONG_MATCH:
            reasons = tuple(
                gate.detail for gate in gates
                if gate.name in REQUIRED_GATES and gate.status in {"eligible", "not_applicable"}
            )
        elif status is MatchStatus.REJECTED:
            reasons = rejection_reasons(gates)
        else:
            reasons = tuple(f"Needs verification: {item}" for item in missing)

        details = MusicCreativeDetails(
            opportunity_kind=kind,
            non_salary_support=tuple(
                SUPPORT_LABELS[kind_value]
                for kind_value in support
                if kind_value not in {SupportKind.NONE, SupportKind.UNKNOWN}
            ),
            notation_required=notation_required,
            music_qualification_required=qualification_required,
            support_classification=tuple(kind_value.value for kind_value in support),
        )

        opportunity = Opportunity(
            identifier=_stable_identifier(raw.official_url, raw.title),
            category=OpportunityCategory.MUSIC_CREATIVE,
            title=clean(raw.title) or "Unknown creative opportunity",
            organization=clean(raw.organization) or "Unknown organization",
            official_url=raw.official_url,
            discovery_url=raw.discovery_url,
            country=clean(raw.country_text) or "Not stated",
            location=clean(raw.location_text) or "Not stated",
            work_arrangement=_WORK_ARRANGEMENT,
            compensation_or_support=self._support_summary(raw, support),
            application_deadline=_to_datetime(next_deadline(raw.deadline_text, today=today)),
            eligibility_requirements=self._requirements(raw),
            evidence=tuple(raw.evidence),
            match_status=status,
            match_reasons=reasons,
            missing_evidence=missing,
            last_verified_at=raw.fetched_at,
            category_details=details,
        )
        return EngineEvaluation(opportunity=opportunity, gates=gates)

    # -- gates ------------------------------------------------------------

    @staticmethod
    def _evidence_gate(raw: RawOpportunity) -> Gate:
        if raw.evidence:
            return Gate("evidence", "eligible", "Call details are backed by source evidence.")
        return Gate("evidence", "unknown", "No source evidence was captured for this call.")

    @staticmethod
    def _relevance_gate(text: str) -> Gate:
        if _contains_any(text, _SAXOPHONE_TERMS):
            return Gate("relevant", "eligible", "The call explicitly involves saxophone.")
        if _contains_any(text, _GENERIC_CREATIVE_TERMS):
            return Gate("relevant", "eligible", "The call is a music or creative opportunity.")
        return Gate(
            "relevant", "unknown",
            "The call is not clearly a music or creative opportunity.",
        )

    @staticmethod
    def _support_gate(support: tuple[SupportKind, ...]) -> Gate:
        if has_material_support(support):
            labels = ", ".join(
                SUPPORT_LABELS[kind.value] for kind in support
                if kind not in {SupportKind.NONE, SupportKind.UNKNOWN}
            )
            return Gate("support", "eligible", f"Documented support: {labels}.")
        if SupportKind.NONE in support:
            return Gate(
                "support", "excluded",
                "The call offers exposure only, which is not compensation or support.",
            )
        return Gate("support", "unknown", "Financial or logistical support is not stated.")

    @staticmethod
    def _notation_answer(text: str) -> str:
        value = lowered(text)
        if any(phrase in value for phrase in _NOTATION_NEGATIONS):
            return "not_required"
        if any(phrase in value for phrase in _NOTATION_REQUIREMENTS):
            return "required"
        return "not_required"

    @staticmethod
    def _notation_gate(notation_required: str) -> Gate:
        if notation_required == "required":
            return Gate(
                "notation", "excluded",
                "The call requires reading sheet music, which the applicant cannot do.",
            )
        return Gate("notation", "eligible", "No sheet-music requirement is stated.")

    @staticmethod
    def _qualification_answer(text: str) -> str:
        return "required" if _contains_any(text, _QUALIFICATION_TERMS) else "not_required"

    @staticmethod
    def _qualification_gate(qualification_required: str) -> Gate:
        if qualification_required == "required":
            return Gate(
                "qualification", "unknown",
                "A formal music qualification is required but the applicant's diploma "
                "details are unverified.",
            )
        return Gate("qualification", "eligible", "No formal music qualification is required.")

    @staticmethod
    def _instrument_gate(text: str) -> Gate:
        if _contains_any(text, _SAXOPHONE_TERMS):
            return Gate("instrument", "eligible", "Saxophone is explicitly accepted.")
        others = [name for name in _OTHER_INSTRUMENTS if name in lowered(text)]
        if others:
            return Gate(
                "instrument", "excluded",
                f"The call is for another instrument ({', '.join(sorted(set(others)))}).",
            )
        return Gate("instrument", "unknown", "The call does not state accepted instruments.")

    @staticmethod
    def _professional_experience_gate(experience_text: str) -> Gate:
        if _contains_any(experience_text, _PROFESSIONAL_EXPERIENCE_TERMS):
            return Gate(
                "professional_experience", "unknown",
                "Professional ensemble experience is required and cannot be verified "
                "from the profile.",
            )
        return Gate(
            "professional_experience", "not_applicable",
            "No professional-ensemble experience requirement is stated.",
        )

    @staticmethod
    def _deadline_gate(state: str) -> Gate:
        if state == "expired":
            return Gate("deadline", "excluded", "The application deadline has passed.")
        if state in {"active", "upcoming"}:
            return Gate("deadline", "eligible", "The application deadline is still open.")
        return Gate(
            "deadline", "not_applicable",
            "No deadline was stated; the call is treated as open.",
        )

    # -- presentation -----------------------------------------------------

    @staticmethod
    def _support_summary(raw: RawOpportunity, support: tuple[SupportKind, ...]) -> str:
        if clean(raw.compensation_text) and SupportKind.NONE not in support:
            return clean(raw.compensation_text)
        material = [
            SUPPORT_LABELS[kind.value] for kind in support
            if kind not in {SupportKind.NONE, SupportKind.UNKNOWN}
        ]
        if material:
            return "; ".join(material)
        if SupportKind.NONE in support:
            return "Unknown (exposure only stated)"
        return "Unknown"

    @staticmethod
    def _requirements(raw: RawOpportunity) -> tuple[str, ...]:
        requirements: list[str] = []
        if clean(raw.skills_text):
            requirements.append("Skills: " + clean(raw.skills_text))
        if clean(raw.eligibility_text):
            requirements.append("Eligibility: " + clean(raw.eligibility_text))
        return tuple(requirements)


def _to_datetime(value: date | None):
    if value is None:
        return None
    from datetime import UTC, datetime as _datetime

    return _datetime(value.year, value.month, value.day, tzinfo=UTC)
