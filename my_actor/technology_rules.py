"""Paid remote technology job and internship engine.

Independent of the scholarship matcher.  It answers eight questions from
verbatim source text and refuses to promote an unproven answer into a strong
match:

1. Is the role explicitly paid?
2. Is it explicitly remote?
3. Does it avoid requiring relocation or office attendance?
4. Is the remote scope explicitly open to India (or worldwide)?
5. Is work authorization in India verified?
6. Do the required skills overlap the applicant's real skills?
7. Is the seniority suitable for a student graduating in 2027?
8. Is the deadline still open, where one is stated?

A role merely labelled "remote" is never assumed open to an applicant living in
India, and unknown authorization is never inferred.
"""

from __future__ import annotations

from datetime import date
import hashlib

from .applicant_profile import APPLICANT_PROFILE
from .engines import (
    EngineEvaluation,
    Gate,
    decide_status,
    missing_evidence as gates_missing_evidence,
    rejection_reasons,
)
from .opportunity_extraction import (
    CompensationKind,
    RawOpportunity,
    RemoteScope,
    Seniority,
    WorkMode,
    classify_compensation,
    classify_remote_scope,
    classify_seniority,
    classify_work_mode,
    clean,
    deadline_state,
    extract_required_years,
    find_skills,
    next_deadline,
    states_india_residence,
    states_work_authorization,
)
from .opportunity_models import (
    MatchStatus,
    Opportunity,
    OpportunityCategory,
    TechnologyWorkDetails,
    WorkArrangement,
)

REQUIRED_GATES = (
    "evidence",
    "paid",
    "remote",
    "relocation",
    "remote_india_eligibility",
    "work_authorization",
    "skills",
    "seniority",
)

_SUITABLE_SENIORITY = {Seniority.INTERNSHIP, Seniority.ENTRY, Seniority.JUNIOR}
_UNSUITABLE_SENIORITY = {Seniority.SENIOR, Seniority.LEAD}

# Canonicalized from the single source of truth, never hand-maintained.
APPLICANT_SKILLS: frozenset[str] = frozenset(
    find_skills(" ".join(APPLICANT_PROFILE.technical_skills))
)

_WORK_ARRANGEMENT = {
    WorkMode.REMOTE: WorkArrangement.REMOTE,
    WorkMode.HYBRID: WorkArrangement.HYBRID,
    WorkMode.ON_SITE: WorkArrangement.ON_SITE,
    WorkMode.UNKNOWN: WorkArrangement.UNKNOWN,
}


def _stable_identifier(*parts: str) -> str:
    basis = "|".join(part.strip().lower() for part in parts if part.strip())
    return "technology:" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def _is_internship(raw: RawOpportunity) -> bool:
    text = f"{raw.title} {raw.employment_text}".lower()
    return "intern" in text or "placement" in text or "apprentice" in text


class TechnologyEngine:
    """Evaluate one technology opportunity against the applicant profile."""

    engine_id = "technology"

    def evaluate(self, raw: RawOpportunity, *, today: date | None = None) -> EngineEvaluation:
        internship = _is_internship(raw)
        category = (
            OpportunityCategory.TECHNOLOGY_INTERNSHIP
            if internship
            else OpportunityCategory.TECHNOLOGY_JOB
        )

        location_text = " ".join((raw.location_text, raw.description, raw.employment_text))
        work_mode = classify_work_mode(location_text)
        scope = classify_remote_scope(location_text, work_mode=work_mode)
        compensation = classify_compensation(f"{raw.compensation_text} {raw.description}")
        seniority = classify_seniority(
            f"{raw.experience_text} {raw.title}", employment_text=raw.employment_text
        )
        required_years = extract_required_years(raw.experience_text)
        if required_years is None:
            required_years = extract_required_years(raw.description)
        required_skills = find_skills(raw.skills_text) or find_skills(
            f"{raw.title} {raw.description}"
        )
        matched_skills = tuple(
            skill for skill in required_skills if skill in APPLICANT_SKILLS
        )
        auth_text = f"{raw.eligibility_text} {raw.description} {raw.location_text}"
        deadline = deadline_state(raw.deadline_text, today=today)

        gates = (
            self._evidence_gate(raw),
            self._paid_gate(compensation),
            self._remote_gate(work_mode),
            self._relocation_gate(work_mode, location_text),
            self._india_scope_gate(scope),
            self._authorization_gate(auth_text),
            self._skills_gate(required_skills, matched_skills),
            self._seniority_gate(seniority, required_years),
            self._deadline_gate(deadline),
        )

        status = decide_status(gates, required=REQUIRED_GATES)
        missing = gates_missing_evidence(tuple(g for g in gates if g.name in REQUIRED_GATES))
        excluded = rejection_reasons(gates)

        if status is MatchStatus.STRONG_MATCH:
            reasons = tuple(
                gate.detail
                for gate in gates
                if gate.name in REQUIRED_GATES and gate.status in {"eligible", "not_applicable"}
            )
        elif status is MatchStatus.REJECTED:
            reasons = excluded
        else:
            reasons = tuple(f"Needs verification: {item}" for item in missing) or tuple(
                gate.detail for gate in gates if gate.status == "eligible"
            )

        details = TechnologyWorkDetails(
            employment_kind="internship" if internship else "job",
            paid_compensation_verified=compensation is CompensationKind.PAID,
            work_authorization_eligibility=self._auth_answer(auth_text),
            remote_eligibility={
                WorkMode.REMOTE: "eligible",
                WorkMode.HYBRID: "excluded",
                WorkMode.ON_SITE: "excluded",
                WorkMode.UNKNOWN: "unknown",
            }[work_mode],
            remote_scope=scope.value,
            seniority=seniority.value,
            compensation_kind=compensation.value,
        )

        opportunity = Opportunity(
            identifier=_stable_identifier(raw.official_url, raw.title),
            category=category,
            title=clean(raw.title) or "Unknown technology opportunity",
            organization=clean(raw.organization) or "Unknown organization",
            official_url=raw.official_url,
            discovery_url=raw.discovery_url,
            country=clean(raw.country_text) or "Not stated",
            location=clean(raw.location_text) or "Not stated",
            work_arrangement=_WORK_ARRANGEMENT[work_mode],
            compensation_or_support=clean(raw.compensation_text) or "Unknown",
            application_deadline=(
                _to_datetime(next_deadline(raw.deadline_text, today=today))
            ),
            eligibility_requirements=self._requirements(raw, required_skills, required_years),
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
            return Gate("evidence", "eligible", "Source evidence recorded for this posting.")
        return Gate(
            "evidence", "unknown", "No source evidence was captured for this posting."
        )

    @staticmethod
    def _paid_gate(compensation: CompensationKind) -> Gate:
        if compensation is CompensationKind.PAID:
            return Gate("paid", "eligible", "Compensation is explicitly stated and paid.")
        if compensation is CompensationKind.UNPAID:
            return Gate("paid", "excluded", "The posting states the role is unpaid.")
        return Gate("paid", "unknown", "Paid compensation is not stated.")

    @staticmethod
    def _remote_gate(work_mode: WorkMode) -> Gate:
        if work_mode is WorkMode.REMOTE:
            return Gate("remote", "eligible", "The role is explicitly remote.")
        if work_mode is WorkMode.HYBRID:
            return Gate("remote", "excluded", "The role is hybrid and needs office attendance.")
        if work_mode is WorkMode.ON_SITE:
            return Gate("remote", "excluded", "The role is on-site.")
        return Gate("remote", "unknown", "Remote work is not stated.")

    @staticmethod
    def _relocation_gate(work_mode: WorkMode, text: str) -> Gate:
        if work_mode in {WorkMode.HYBRID, WorkMode.ON_SITE}:
            return Gate(
                "relocation", "excluded", "The role requires relocation or office attendance."
            )
        if "relocation required" in text.lower() or "must relocate" in text.lower():
            return Gate("relocation", "excluded", "The posting requires relocation.")
        return Gate("relocation", "eligible", "No relocation is required.")

    @staticmethod
    def _india_scope_gate(scope: RemoteScope) -> Gate:
        if scope is RemoteScope.WORLDWIDE:
            return Gate(
                "remote_india_eligibility", "eligible",
                "The role is remote worldwide, which includes India.",
            )
        if scope is RemoteScope.INDIA:
            return Gate(
                "remote_india_eligibility", "eligible",
                "The role is explicitly open to remote workers in India.",
            )
        if scope is RemoteScope.SPECIFIED_COUNTRY:
            return Gate(
                "remote_india_eligibility", "excluded",
                "The remote role is restricted to another country.",
            )
        if scope is RemoteScope.NOT_REMOTE:
            return Gate(
                "remote_india_eligibility", "excluded",
                "The role is not remote, so India residency is not supported.",
            )
        if scope is RemoteScope.TIME_ZONE:
            return Gate(
                "remote_india_eligibility", "unknown",
                "The role restricts by time zone; India eligibility is unconfirmed.",
            )
        return Gate(
            "remote_india_eligibility", "unknown",
            "Remote scope does not state whether applicants in India are eligible.",
        )

    @staticmethod
    def _authorization_gate(auth_text: str) -> Gate:
        india = states_india_residence(auth_text)
        authorization = states_work_authorization(auth_text)
        if india:
            return Gate(
                "work_authorization", "eligible",
                "The posting explicitly addresses applicants or work authorization in India.",
            )
        if authorization:
            return Gate(
                "work_authorization", "unknown",
                "Work authorization is required but India eligibility was not confirmed.",
            )
        return Gate(
            "work_authorization", "unknown",
            "Work authorization in India is not stated and is never inferred.",
        )

    @staticmethod
    def _auth_answer(auth_text: str) -> str:
        return "eligible" if states_india_residence(auth_text) else "unknown"

    @staticmethod
    def _skills_gate(required: tuple[str, ...], matched: tuple[str, ...]) -> Gate:
        if not required:
            return Gate(
                "skills", "unknown", "The posting does not state required skills."
            )
        if matched:
            return Gate(
                "skills", "eligible",
                f"Required skills match the profile: {', '.join(sorted(matched))}.",
            )
        return Gate(
            "skills", "excluded",
            f"Required skills do not match the profile: {', '.join(sorted(required))}.",
        )

    @staticmethod
    def _seniority_gate(seniority: Seniority, required_years: int | None) -> Gate:
        if required_years is not None and required_years >= 2:
            return Gate(
                "seniority", "excluded",
                f"The role requires {required_years}+ years of experience.",
            )
        if seniority in _UNSUITABLE_SENIORITY:
            return Gate(
                "seniority", "excluded",
                f"Seniority '{seniority.value}' is above the applicant's level.",
            )
        if seniority in _SUITABLE_SENIORITY:
            return Gate(
                "seniority", "eligible",
                f"Seniority '{seniority.value}' suits a 2027 graduate.",
            )
        return Gate(
            "seniority", "unknown",
            "The posting does not state a junior, graduate or internship seniority.",
        )

    @staticmethod
    def _deadline_gate(state: str) -> Gate:
        if state == "expired":
            return Gate("deadline", "excluded", "The application deadline has passed.")
        if state in {"active", "upcoming"}:
            return Gate("deadline", "eligible", "The application deadline is still open.")
        return Gate(
            "deadline", "not_applicable",
            "No deadline was stated; the posting is treated as open.",
        )

    # -- presentation -----------------------------------------------------

    @staticmethod
    def _requirements(
        raw: RawOpportunity, required_skills: tuple[str, ...], required_years: int | None
    ) -> tuple[str, ...]:
        requirements: list[str] = []
        if required_skills:
            requirements.append("Skills: " + ", ".join(sorted(required_skills)))
        if required_years is not None:
            requirements.append(f"Experience: {required_years}+ years")
        if clean(raw.eligibility_text):
            requirements.append("Eligibility: " + clean(raw.eligibility_text))
        return tuple(requirements)


def _to_datetime(value: date | None):
    if value is None:
        return None
    from datetime import UTC, datetime as _datetime

    return _datetime(value.year, value.month, value.day, tzinfo=UTC)
