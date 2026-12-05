"""Verified, centralized applicant data for every Opportunity Hunter engine.

This module intentionally separates facts that are known from facts that need
verification.  Matchers must treat ``EvidenceStatus.UNKNOWN`` as unresolved;
it is never a positive eligibility signal.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Generic, TypeVar


class EvidenceStatus(StrEnum):
    """Whether a profile fact is verified, unknown, or explicitly unavailable."""

    VERIFIED = "verified"
    UNKNOWN = "unknown"
    NOT_PROVIDED = "not_provided"


class Language(StrEnum):
    ENGLISH = "English"
    FRENCH = "French"
    FON = "Fon"


T = TypeVar("T")


@dataclass(frozen=True)
class ProfileEvidence(Generic[T]):
    """A value whose absence must not be silently replaced with a guess."""

    value: T | None
    status: EvidenceStatus
    note: str = ""

    def __post_init__(self) -> None:
        if self.status is EvidenceStatus.VERIFIED and self.value is None:
            raise ValueError("Verified profile evidence requires a value.")
        if self.status is not EvidenceStatus.VERIFIED and self.value is not None:
            raise ValueError("Unverified profile evidence cannot assert a value.")


@dataclass(frozen=True)
class Location:
    country: str
    city: str


@dataclass(frozen=True)
class Education:
    degree: str
    institution: str
    period: str
    expected_completion_year: int
    expected_completion_month: int = 6


@dataclass(frozen=True)
class ProjectExperience:
    name: str
    description: str
    stage: str


@dataclass(frozen=True)
class CareerPreferences:
    paid_jobs_only: bool
    paid_internships_only: bool
    remote_only: bool
    no_relocation: bool
    current_work_country: str
    work_authorization_in_india: ProfileEvidence[str]


@dataclass(frozen=True)
class ScholarshipPreferences:
    masters_only: bool
    fully_funded_only: bool
    require_full_tuition_and_living_support: bool
    citizenship: str
    citizenship_country: str
    current_study_country: str
    preferred_destinations: tuple[str, ...]
    target_degree_level: str
    target_field: str
    # This pre-existing value belongs to the scholarship engine and is retained
    # solely so importing the profile does not relax its existing rule set.
    legacy_cgpa: float
    legacy_cgpa_scale: float


@dataclass(frozen=True)
class MusicPreferences:
    instrument: str
    volunteer_role: str
    performance_countries: tuple[str, ...]
    holds_music_diploma: ProfileEvidence[bool]
    formal_qualification: ProfileEvidence[str]
    reads_sheet_notation: ProfileEvidence[bool]
    classical_music_only: bool
    interested_opportunity_types: tuple[str, ...]
    accepts_paid_opportunities: bool
    accepts_meaningful_non_salary_support: bool
    accepted_non_salary_support: tuple[str, ...]


@dataclass(frozen=True)
class LanguageInternationalPreferences:
    target_languages: tuple[Language, ...]
    interested_opportunity_types: tuple[str, ...]
    additional_language_advantage: Language


@dataclass(frozen=True)
class ApplicantProfile:
    citizenship: str
    current_location: Location
    education: Education
    languages: tuple[tuple[Language, str], ...]
    technical_skills: tuple[str, ...]
    projects: tuple[ProjectExperience, ...]
    career_preferences: CareerPreferences
    scholarship_preferences: ScholarshipPreferences
    music_preferences: MusicPreferences
    language_international_preferences: LanguageInternationalPreferences

    def language_level(self, language: Language) -> str | None:
        return dict(self.languages).get(language)

    def legacy_scholarship_profile(self) -> dict[str, object]:
        """Return the existing scholarship evaluator contract unchanged.

        Every value is derived from this profile so the scholarship engine has
        exactly one source of truth.  Editing the profile cannot silently
        diverge from the strict matcher's view of the applicant.
        """
        preferences = self.scholarship_preferences
        return {
            "nationality": preferences.citizenship_country,
            "current_country": self.current_location.country,
            "current_study_location": preferences.current_study_country,
            "degree": preferences.target_degree_level,
            "field": preferences.target_field,
            "cgpa": preferences.legacy_cgpa,
            "cgpa_scale": preferences.legacy_cgpa_scale,
            "expected_btech_completion": (
                f"{self.education.expected_completion_year:04d}-"
                f"{self.education.expected_completion_month:02d}"
            ),
            "preferred_destinations": list(preferences.preferred_destinations),
            "full_funding_only": preferences.fully_funded_only,
        }


_SCHOLARSHIP_DESTINATIONS = (
    "Germany", "France", "Netherlands", "Belgium", "Finland", "Sweden",
    "Norway", "Denmark", "United Kingdom", "Ireland", "Canada", "Australia",
    "Austria", "Switzerland", "Luxembourg", "Japan", "Singapore",
    "United States", "China", "Italy", "Spain", "Portugal", "South Korea",
)


APPLICANT_PROFILE = ApplicantProfile(
    citizenship="Beninese",
    current_location=Location(country="India", city="Pune"),
    education=Education(
        degree="B.Tech Computer Science and Engineering",
        institution="Symbiosis Institute of Technology, Pune",
        period="2023–2027",
        expected_completion_year=2027,
    ),
    languages=((Language.ENGLISH, "fluent"), (Language.FRENCH, "fluent"), (Language.FON, "fluent")),
    technical_skills=(
        "Python", "JavaScript", "React", "Next.js", "Node.js", "Express", "HTML and CSS",
        "REST APIs", "PostgreSQL", "Supabase", "Google Gemini API", "Prompt engineering",
        "AI agents and LLM applications", "Generative AI", "n8n (introductory)",
        "Apify", "Crawlee", "BeautifulSoup", "Git and GitHub", "Playwright", "Vercel", "Render",
    ),
    projects=(
        ProjectExperience("CareerPath AI", "AI-powered learning and career guidance platform.", "completed"),
        ProjectExperience("Master Scholarship Hunter", "Scholarship discovery and eligibility verification.", "active"),
        ProjectExperience("CyberShield AI", "Phishing detection platform.", "completed"),
        ProjectExperience("Suryoday Vrudhashram multilingual website", "Multilingual website.", "completed"),
        ProjectExperience("StudyLens", "Project in progress.", "in_progress"),
        ProjectExperience("DoKpon", "Concept stage only.", "concept"),
    ),
    career_preferences=CareerPreferences(
        paid_jobs_only=True,
        paid_internships_only=True,
        remote_only=True,
        no_relocation=True,
        current_work_country="India",
        work_authorization_in_india=ProfileEvidence(
            value=None,
            status=EvidenceStatus.UNKNOWN,
            note="Authorization for paid remote employment from India has not been verified.",
        ),
    ),
    scholarship_preferences=ScholarshipPreferences(
        masters_only=True,
        fully_funded_only=True,
        require_full_tuition_and_living_support=True,
        citizenship="Beninese",
        citizenship_country="Benin",
        current_study_country="India",
        preferred_destinations=_SCHOLARSHIP_DESTINATIONS,
        target_degree_level="Master",
        target_field="Computer Science / IT / AI",
        legacy_cgpa=6.0,
        legacy_cgpa_scale=10.0,
    ),
    music_preferences=MusicPreferences(
        instrument="Saxophone",
        volunteer_role="Volunteer saxophonist",
        performance_countries=("Benin", "South Africa", "India"),
        holds_music_diploma=ProfileEvidence(value=True, status=EvidenceStatus.VERIFIED),
        formal_qualification=ProfileEvidence(
            value=None,
            status=EvidenceStatus.UNKNOWN,
            note="A music diploma is reported, but its qualification name and institution are unverified.",
        ),
        reads_sheet_notation=ProfileEvidence(
            value=False,
            status=EvidenceStatus.VERIFIED,
            note="The applicant does not read musical sheet notation.",
        ),
        classical_music_only=False,
        interested_opportunity_types=(
            "contemporary performances", "live gigs", "festivals", "artist residencies",
            "competitions", "cultural exchanges", "grants", "supported artistic programmes",
        ),
        accepts_paid_opportunities=True,
        accepts_meaningful_non_salary_support=True,
        accepted_non_salary_support=("travel", "accommodation"),
    ),
    language_international_preferences=LanguageInternationalPreferences(
        target_languages=(Language.ENGLISH, Language.FRENCH),
        interested_opportunity_types=(
            "bilingual jobs", "bilingual internships", "translation", "localization",
            "international fellowships", "grants", "cultural programmes", "exchanges",
        ),
        additional_language_advantage=Language.FON,
    ),
)
