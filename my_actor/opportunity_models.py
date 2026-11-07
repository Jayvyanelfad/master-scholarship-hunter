"""Normalized, category-aware opportunity contracts for Opportunity Hunter.
The shared fields make results comparable while each category retains its own
matching evidence.  This module performs no crawling and makes no eligibility
assumptions: unresolved evidence is represented explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class OpportunityCategory(StrEnum):
    MASTERS_SCHOLARSHIP = "masters_scholarship"
    TECHNOLOGY_JOB = "technology_job"
    TECHNOLOGY_INTERNSHIP = "technology_internship"
    MUSIC_CREATIVE = "music_creative"
    LANGUAGE_INTERNATIONAL = "language_international"


class MatchStatus(StrEnum):
    STRONG_MATCH = "strong_match"
    POSSIBLE_MATCH = "possible_match"
    REJECTED = "rejected"
    NEEDS_VERIFICATION = "needs_verification"


class WorkArrangement(StrEnum):
    REMOTE = "remote"
    ON_SITE = "on_site"
    HYBRID = "hybrid"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"


# Spellings that must never be read as positive eligibility evidence.  The
# comparison is case-insensitive and whitespace-insensitive so "Unknown" and
# " not verified " behave exactly like "unknown".
UNKNOWN_VALUES = frozenset(
    {"", "unknown", "not verified", "unverified", "not stated", "pending", "n/a"}
)


def is_unknown(value: str | None) -> bool:
    """Return True when a free-text eligibility value asserts nothing."""
    if value is None:
        return True
    return " ".join(value.split()).lower() in UNKNOWN_VALUES


@dataclass(frozen=True)
class EvidenceProvenance:
    """A source-backed claim used for discovery or matching."""

    claim: str
    source_url: str
    source_type: str
    retrieved_at: datetime
    confidence: str = "unknown"


@dataclass(frozen=True)
class ScholarshipDetails:
    degree_level: str
    full_tuition_verified: bool
    living_support_verified: bool
    nationality_eligibility: str = "unknown"
    destination_eligibility: str = "unknown"
    application_location_eligibility: str = "unknown"


@dataclass(frozen=True)
class TechnologyWorkDetails:
    employment_kind: str
    paid_compensation_verified: bool
    work_authorization_eligibility: str = "unknown"
    remote_eligibility: str = "unknown"
    # Who the remote role is actually open to.  A role merely labelled
    # "remote" is not open to an applicant in India.
    remote_scope: str = "unknown"
    seniority: str = "unknown"
    compensation_kind: str = "unknown"


@dataclass(frozen=True)
class MusicCreativeDetails:
    opportunity_kind: str
    non_salary_support: tuple[str, ...] = ()
    notation_required: str = "unknown"
    music_qualification_required: str = "unknown"
    # Documented support, classified by ``my_actor.opportunity_extraction``.
    support_classification: tuple[str, ...] = ()


@dataclass(frozen=True)
class LanguageInternationalDetails:
    languages: tuple[str, ...]
    opportunity_kind: str
    language_proficiency_requirements: str = "unknown"
    translation_or_localization_related: bool = False
    remote_scope: str = "unknown"


CategoryDetails = ScholarshipDetails | TechnologyWorkDetails | MusicCreativeDetails | LanguageInternationalDetails


def _require_known(name: str, value: str) -> None:
    if is_unknown(value):
        raise ValueError(
            f"A strong match requires a known {name}; got {value!r}. "
            "Record it as needs_verification or possible_match instead."
        )


def _require_verified(name: str, value: bool) -> None:
    if not value:
        raise ValueError(f"A strong match requires {name}=True; it is unverified.")


def _assert_gates_are_verified(details: "CategoryDetails") -> None:
    """Reject a strong match whose required eligibility is still unknown.

    This is the shared, category-agnostic guarantee behind ``MatchStatus``:
    an unknown eligibility value stays unknown.  A caller cannot bypass it by
    leaving ``missing_evidence`` empty, because the category details are
    inspected directly.
    """
    if isinstance(details, ScholarshipDetails):
        _require_verified("full_tuition_verified", details.full_tuition_verified)
        _require_verified("living_support_verified", details.living_support_verified)
        _require_known("nationality_eligibility", details.nationality_eligibility)
        _require_known("destination_eligibility", details.destination_eligibility)
        _require_known("application_location_eligibility", details.application_location_eligibility)
        return
    if isinstance(details, TechnologyWorkDetails):
        _require_verified("paid_compensation_verified", details.paid_compensation_verified)
        _require_known("work_authorization_eligibility", details.work_authorization_eligibility)
        _require_known("remote_eligibility", details.remote_eligibility)
        _require_known("remote_scope", details.remote_scope)
        # The applicant is remote-only, will not relocate, and lives in India.
        # Only an explicitly worldwide or India-scoped remote role qualifies.
        if details.remote_scope not in {"worldwide", "india"}:
            raise ValueError(
                f"A strong match requires remote_scope in ('worldwide', 'india'); "
                f"got {details.remote_scope!r}. Record it as possible_match instead."
            )
        return
    if isinstance(details, MusicCreativeDetails):
        _require_known("notation_required", details.notation_required)
        _require_known("music_qualification_required", details.music_qualification_required)
        material = {
            "fee", "stipend", "travel", "accommodation", "meals", "grant", "in_kind",
        }
        if not set(details.support_classification) & material:
            raise ValueError(
                "A strong match requires documented material support "
                "(fee/stipend/travel/accommodation/meals/grant/in-kind); "
                f"got {details.support_classification!r}."
            )
        return
    if isinstance(details, LanguageInternationalDetails):
        _require_known(
            "language_proficiency_requirements", details.language_proficiency_requirements
        )
        if not details.languages:
            raise ValueError("A strong match requires the opportunity's languages to be stated.")


@dataclass(frozen=True)
class Opportunity:
    """Common representation used by all future discovery engines.

    A ``strong_match`` is only accepted when three conditions hold: it carries
    no missing evidence, it cites at least one evidence record, and every
    category-specific eligibility gate is affirmatively verified.  Callers
    that cannot prove those gates create a ``needs_verification`` or
    ``possible_match`` record instead, so unknown evidence is never converted
    into eligibility by this shared layer.
    """

    identifier: str
    category: OpportunityCategory
    title: str
    organization: str
    official_url: str
    discovery_url: str
    country: str
    location: str
    work_arrangement: WorkArrangement
    compensation_or_support: str
    application_deadline: datetime | None
    eligibility_requirements: tuple[str, ...]
    evidence: tuple[EvidenceProvenance, ...]
    match_status: MatchStatus
    match_reasons: tuple[str, ...]
    missing_evidence: tuple[str, ...]
    last_verified_at: datetime
    category_details: CategoryDetails
    # Residual uncertainty that is recorded but does not block the decision:
    # for example a residence rule that was never stated.  It is kept separate
    # from ``missing_evidence`` so an already-verified record is not downgraded
    # merely to document an unanswered side question.
    unresolved_notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.identifier.strip():
            raise ValueError("Opportunity identifier is required.")
        if not self.official_url.startswith(("https://", "http://")):
            raise ValueError("An official URL is required.")
        if not self.discovery_url.startswith(("https://", "http://")):
            raise ValueError("A discovery URL is required.")
        expected = {
            OpportunityCategory.MASTERS_SCHOLARSHIP: ScholarshipDetails,
            OpportunityCategory.TECHNOLOGY_JOB: TechnologyWorkDetails,
            OpportunityCategory.TECHNOLOGY_INTERNSHIP: TechnologyWorkDetails,
            OpportunityCategory.MUSIC_CREATIVE: MusicCreativeDetails,
            OpportunityCategory.LANGUAGE_INTERNATIONAL: LanguageInternationalDetails,
        }[self.category]
        if not isinstance(self.category_details, expected):
            raise ValueError(f"{self.category.value} requires {expected.__name__}.")
        if isinstance(self.category_details, TechnologyWorkDetails):
            expected_kind = "job" if self.category is OpportunityCategory.TECHNOLOGY_JOB else "internship"
            if self.category_details.employment_kind != expected_kind:
                raise ValueError(f"{self.category.value} requires employment_kind={expected_kind!r}.")
        if self.match_status is MatchStatus.STRONG_MATCH:
            if self.missing_evidence:
                raise ValueError("A strong match cannot have missing evidence.")
            if not self.evidence:
                raise ValueError("A strong match requires at least one evidence record.")
            _assert_gates_are_verified(self.category_details)
