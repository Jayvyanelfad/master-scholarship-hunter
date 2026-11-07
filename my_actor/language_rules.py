"""English/French and international programme opportunity engine.

Distinguishes jobs, internships, fellowships, grants, cultural programmes and
volunteer roles, because "compensation" means something different in each.  It
never promotes the applicant to a certified translator or professional
interpreter, and it checks country eligibility, working languages, deadlines
and remote restrictions against the verified profile.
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
    CompensationKind,
    RawOpportunity,
    RemoteScope,
    SupportKind,
    classify_compensation,
    classify_remote_scope,
    classify_support,
    classify_work_mode,
    clean,
    deadline_state,
    find_languages,
    has_material_support,
    is_translation_or_localization,
    lowered,
    next_deadline,
    WorkMode,
)
from .opportunity_models import (
    MatchStatus,
    Opportunity,
    OpportunityCategory,
    LanguageInternationalDetails,
    WorkArrangement,
)

# The applicant's verified working languages.  Fon is a real language but is
# never assumed to be an opportunity's working language.
APPLICANT_LANGUAGES = frozenset({"English", "French"})

REQUIRED_GATES = (
    "evidence",
    "language_match",
    "translation_credential",
    "support",
    "country_eligibility",
)

_KIND_PATTERNS = (
    ("internship", re.compile(r"\bintern(?:ship)?\b|\btrainee\b", re.I)),
    ("fellowship", re.compile(r"\bfellowship\b|\bfellow\b", re.I)),
    ("grant", re.compile(r"\bgrant\b|\bbursary\b|\baward\b", re.I)),
    ("volunteer", re.compile(r"\bvolunteer\b|\bvoluntary\b", re.I)),
    # A paid post outranks a general "programme" mention: "Bilingual Programme
    # Assistant" is a job, not a cultural programme.
    ("job", re.compile(r"\bjob\b|\bposition\b|\bofficer\b|\bassistant\b|\bcoordinator\b", re.I)),
    ("cultural_programme", re.compile(r"\bcultural\b|\bexchange\b|\bprogramme\b|\bprogram\b", re.I)),
)

_CREDENTIAL_TERMS = (
    "certified translator", "certified translation", "accredited interpreter",
    "certified interpreter", "translation degree", "degree in translation",
    "professional translator certification", "sworn translator", "traducteur assermenté",
)

_LANGUAGE_REQUIREMENT_TERMS = (
    "required", "fluent", "fluency", "proficiency", "proficient", "working language",
    "bilingual", "native", "c1", "b2", "c2",
)

_FOREIGN_LANGUAGES = (
    "German", "Spanish", "Portuguese", "Arabic", "Mandarin", "Chinese", "Japanese",
    "Italian", "Dutch", "Russian", "Swahili", "Yoruba",
)
FOREIGN_LANGUAGE_ALIASES = {
    "German": ("german", "deutsch"),
    "Spanish": ("spanish", "español", "espanol"),
    "Portuguese": ("portuguese", "português", "portugues"),
    "Arabic": ("arabic",),
    "Mandarin": ("mandarin", "chinese"),
    "Japanese": ("japanese",),
    "Italian": ("italian",),
    "Dutch": ("dutch",),
    "Russian": ("russian",),
    "Swahili": ("swahili",),
    "Yoruba": ("yoruba",),
}

# Country/eligibility statements that include a Beninese citizen in India.
_OPEN_ELIGIBILITY = (
    "all nationalities", "all countries", "any nationality", "worldwide",
    "open worldwide", "international applicants", "all applicants",
    "open to applicants of all nationalities", "global",
)
_INCLUSIVE_ELIGIBILITY = (
    "benin", "beninese", "india", "indian", "african", "africa",
    "francophone", "developing countries", "sub-saharan", "non-eu",
    "non-eu/eea", "west africa",
)
# Closed sets that exclude the applicant by nationality.
_EXCLUSIVE_ELIGIBILITY = (
    "us citizens only", "u.s. citizens only", "american citizens only",
    "eu nationals only", "eu citizens only", "european union citizens only",
    "uk citizens only", "british citizens only", "canadian citizens only",
    "australian citizens only", "indian nationals only", "german nationals only",
    "must be a us citizen", "must be an eu citizen",
)

_KIND_LABELS = {
    "job": "Remote job",
    "internship": "Remote internship",
    "fellowship": "International fellowship",
    "grant": "Language-related grant",
    "cultural_programme": "Cultural exchange programme",
    "volunteer": "Volunteer opportunity",
}

_REMOTE_REQUIRED_KINDS = {"job", "internship"}


def _stable_identifier(*parts: str) -> str:
    basis = "|".join(part.strip().lower() for part in parts if part.strip())
    return "language:" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def classify_opportunity_kind(title: str, employment_text: str = "") -> str:
    """Classify from the title first; employment text is only a fallback.

    The title names the opportunity; an employment field often just repeats the
    contract type ("full-time programme assistant") and would otherwise turn a
    cultural exchange into a job.
    """
    for text in (clean(title), clean(employment_text)):
        for kind, pattern in _KIND_PATTERNS:
            if pattern.search(text):
                return kind
        if text:
            break
    return "job"


def _foreign_languages(text: str) -> tuple[str, ...]:
    value = lowered(text)
    return tuple(
        language
        for language, aliases in FOREIGN_LANGUAGE_ALIASES.items()
        if any(re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", value) for alias in aliases)
    )


class LanguageEngine:
    """Evaluate one bilingual or international opportunity."""

    engine_id = "language"

    def evaluate(self, raw: RawOpportunity, *, today: date | None = None) -> EngineEvaluation:
        kind = classify_opportunity_kind(raw.title, raw.employment_text)
        combined = " ".join(
            (
                raw.title, raw.description, raw.eligibility_text, raw.language_text,
                raw.skills_text, raw.experience_text,
            )
        )
        languages = find_languages(f"{raw.language_text} {raw.description} {raw.title}")
        foreign = _foreign_languages(f"{raw.language_text} {raw.description}")
        credential = self._credential_answer(combined)

        compensation = classify_compensation(f"{raw.compensation_text} {raw.description}")
        support = classify_support(f"{raw.support_text} {raw.compensation_text} {raw.description}")
        work_mode = classify_work_mode(f"{raw.location_text} {raw.description}")
        scope = classify_remote_scope(f"{raw.location_text} {raw.description}", work_mode=work_mode)
        country = self._country_answer(f"{raw.eligibility_text} {raw.description}")
        deadline = deadline_state(raw.deadline_text, today=today)

        gates = (
            self._evidence_gate(raw),
            self._language_gate(languages, foreign),
            self._credential_gate(credential),
            self._support_gate(kind, compensation, support),
            self._country_gate(country),
            self._remote_gate(kind, work_mode, scope),
            self._deadline_gate(deadline),
        )

        required = REQUIRED_GATES + (
            ("remote",) if kind in _REMOTE_REQUIRED_KINDS else ()
        )
        status = decide_status(gates, required=required)
        missing = gates_missing_evidence(tuple(g for g in gates if g.name in required))

        if status is MatchStatus.STRONG_MATCH:
            reasons = tuple(
                gate.detail for gate in gates
                if gate.name in required and gate.status in {"eligible", "not_applicable"}
            )
        elif status is MatchStatus.REJECTED:
            reasons = rejection_reasons(gates)
        else:
            reasons = tuple(f"Needs verification: {item}" for item in missing)

        details = LanguageInternationalDetails(
            languages=languages,
            opportunity_kind=kind,
            language_proficiency_requirements=self._proficiency_answer(languages, foreign),
            translation_or_localization_related=is_translation_or_localization(combined),
            remote_scope=scope.value,
        )

        opportunity = Opportunity(
            identifier=_stable_identifier(raw.official_url, raw.title),
            category=OpportunityCategory.LANGUAGE_INTERNATIONAL,
            title=clean(raw.title) or "Unknown language opportunity",
            organization=clean(raw.organization) or "Unknown organization",
            official_url=raw.official_url,
            discovery_url=raw.discovery_url,
            country=clean(raw.country_text) or "Not stated",
            location=clean(raw.location_text) or "Not stated",
            work_arrangement={
                WorkMode.REMOTE: WorkArrangement.REMOTE,
                WorkMode.HYBRID: WorkArrangement.HYBRID,
                WorkMode.ON_SITE: WorkArrangement.ON_SITE,
                WorkMode.UNKNOWN: WorkArrangement.UNKNOWN,
            }[work_mode],
            compensation_or_support=self._support_summary(raw, compensation, support),
            application_deadline=_to_datetime(next_deadline(raw.deadline_text, today=today)),
            eligibility_requirements=self._requirements(raw, languages),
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
            return Gate("evidence", "eligible", "Programme details are backed by source evidence.")
        return Gate("evidence", "unknown", "No source evidence was captured.")

    @staticmethod
    def _language_answer(languages: tuple[str, ...], foreign: tuple[str, ...]) -> str:
        if any(language in APPLICANT_LANGUAGES for language in languages):
            return "eligible"
        if foreign:
            return "excluded"
        return "unknown"

    def _language_gate(self, languages: tuple[str, ...], foreign: tuple[str, ...]) -> Gate:
        answer = self._language_answer(languages, foreign)
        if answer == "eligible":
            matched = [language for language in languages if language in APPLICANT_LANGUAGES]
            return Gate(
                "language_match", "eligible",
                f"Required working languages match fluent languages: {', '.join(matched)}.",
            )
        if answer == "excluded":
            return Gate(
                "language_match", "excluded",
                f"The opportunity requires a language the applicant does not speak: {', '.join(foreign)}.",
            )
        return Gate(
            "language_match", "unknown",
            "The opportunity does not state its required working languages.",
        )

    @staticmethod
    def _credential_answer(text: str) -> str:
        return "required" if any(term in lowered(text) for term in _CREDENTIAL_TERMS) else "not_required"

    @staticmethod
    def _credential_gate(credential: str) -> Gate:
        if credential == "required":
            return Gate(
                "translation_credential", "unknown",
                "A certified translator or translation credential is required, which the "
                "applicant has not verified.",
            )
        return Gate(
            "translation_credential", "eligible",
            "No formal translation credential is required.",
        )

    @staticmethod
    def _support_gate(
        kind: str, compensation: CompensationKind, support: tuple[SupportKind, ...]
    ) -> Gate:
        if kind in _REMOTE_REQUIRED_KINDS:
            if compensation is CompensationKind.PAID:
                return Gate("support", "eligible", "The role is explicitly paid.")
            if compensation is CompensationKind.UNPAID:
                return Gate("support", "excluded", "The role is unpaid.")
            return Gate("support", "unknown", "Paid compensation is not stated.")
        # Fellowship / grant / cultural / volunteer: meaningful documented support.
        if has_material_support(support):
            labels = ", ".join(
                kind_value.value for kind_value in support
                if kind_value not in {SupportKind.NONE, SupportKind.UNKNOWN}
            )
            return Gate("support", "eligible", f"Documented support: {labels}.")
        if SupportKind.NONE in support:
            return Gate("support", "excluded", "No financial or logistical support is offered.")
        if compensation is CompensationKind.PAID:
            return Gate("support", "eligible", "The opportunity is explicitly paid.")
        return Gate("support", "unknown", "Financial or logistical support is not stated.")

    @staticmethod
    def _country_answer(text: str) -> str:
        value = lowered(text)
        if any(term in value for term in _EXCLUSIVE_ELIGIBILITY):
            return "excluded"
        if any(term in value for term in _OPEN_ELIGIBILITY):
            return "eligible"
        if any(term in value for term in _INCLUSIVE_ELIGIBILITY):
            return "eligible"
        return "unknown"

    def _country_gate(self, answer: str) -> Gate:
        if answer == "eligible":
            return Gate(
                "country_eligibility", "eligible",
                "Country eligibility explicitly includes a Beninese citizen resident in India.",
            )
        if answer == "excluded":
            return Gate(
                "country_eligibility", "excluded",
                "The programme is restricted to nationalities that exclude Benin.",
            )
        return Gate(
            "country_eligibility", "unknown",
            "Country eligibility for Benin was not stated.",
        )

    @staticmethod
    def _remote_gate(kind: str, work_mode: WorkMode, scope: RemoteScope) -> Gate:
        if kind not in _REMOTE_REQUIRED_KINDS:
            return Gate(
                "remote", "not_applicable",
                "This opportunity type is not a paid job, so remote work is not required.",
            )
        if work_mode in {WorkMode.HYBRID, WorkMode.ON_SITE}:
            return Gate("remote", "excluded", "The role requires relocation or office attendance.")
        if work_mode is not WorkMode.REMOTE:
            return Gate("remote", "unknown", "Remote work is not stated.")
        if scope in {RemoteScope.WORLDWIDE, RemoteScope.INDIA}:
            return Gate("remote", "eligible", "The role is remote and open to applicants in India.")
        if scope is RemoteScope.SPECIFIED_COUNTRY:
            return Gate("remote", "excluded", "The remote role is restricted to another country.")
        return Gate("remote", "unknown", "Remote scope does not confirm India eligibility.")

    @staticmethod
    def _deadline_gate(state: str) -> Gate:
        if state == "expired":
            return Gate("deadline", "excluded", "The application deadline has passed.")
        if state in {"active", "upcoming"}:
            return Gate("deadline", "eligible", "The application deadline is still open.")
        return Gate(
            "deadline", "not_applicable",
            "No deadline was stated; the opportunity is treated as open.",
        )

    # -- presentation -----------------------------------------------------

    @staticmethod
    def _proficiency_answer(languages: tuple[str, ...], foreign: tuple[str, ...]) -> str:
        if any(language in APPLICANT_LANGUAGES for language in languages):
            return "verified"
        if foreign:
            return "excluded"
        return "unknown"

    @staticmethod
    def _support_summary(
        raw: RawOpportunity, compensation: CompensationKind, support: tuple[SupportKind, ...]
    ) -> str:
        if clean(raw.compensation_text):
            return clean(raw.compensation_text)
        material = [
            kind.value for kind in support
            if kind not in {SupportKind.NONE, SupportKind.UNKNOWN}
        ]
        if material:
            return ", ".join(material)
        if compensation is CompensationKind.UNPAID:
            return "Unpaid"
        return "Unknown"

    @staticmethod
    def _requirements(raw: RawOpportunity, languages: tuple[str, ...]) -> tuple[str, ...]:
        requirements: list[str] = []
        if languages:
            requirements.append("Languages: " + ", ".join(languages))
        if clean(raw.eligibility_text):
            requirements.append("Eligibility: " + clean(raw.eligibility_text))
        if clean(raw.skills_text):
            requirements.append("Skills: " + clean(raw.skills_text))
        return tuple(requirements)


def _to_datetime(value: date | None):
    if value is None:
        return None
    from datetime import UTC, datetime as _datetime

    return _datetime(value.year, value.month, value.day, tzinfo=UTC)
