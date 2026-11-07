"""Verbatim extraction and normalization primitives for every engine.

This module is deliberately dumb: it reads text that a source actually
published and returns classifications.  It never guesses an eligibility
answer, a salary, or a location.  Anything it cannot prove is reported as
``UNKNOWN`` so the category rules (and finally
``my_actor.opportunity_models``) can refuse to promote it.

Keeping extraction separate from matching means:

* adapters only carry verbatim evidence,
* rules stay deterministic and unit-testable without HTML,
* one parser fix benefits every engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
import re


class CompensationKind(StrEnum):
    PAID = "paid"
    UNPAID = "unpaid"
    UNKNOWN = "unknown"


class WorkMode(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ON_SITE = "on_site"
    UNKNOWN = "unknown"


class RemoteScope(StrEnum):
    """Who may actually take a remote role, as stated by the source."""

    WORLDWIDE = "worldwide"
    INDIA = "india"
    SPECIFIED_COUNTRY = "specified_country"
    TIME_ZONE = "time_zone"
    NOT_REMOTE = "not_remote"
    UNKNOWN = "unknown"


class Seniority(StrEnum):
    INTERNSHIP = "internship"
    ENTRY = "entry"
    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"
    LEAD = "lead"
    UNKNOWN = "unknown"


class SupportKind(StrEnum):
    FEE = "fee"
    STIPEND = "stipend"
    TRAVEL = "travel"
    ACCOMMODATION = "accommodation"
    MEALS = "meals"
    GRANT = "grant"
    IN_KIND = "in_kind"
    NONE = "none"
    UNKNOWN = "unknown"


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def lowered(value: object) -> str:
    return clean(value).lower()


# ---------------------------------------------------------------------------
# Compensation
# ---------------------------------------------------------------------------

UNPAID_TERMS = (
    "unpaid", "not paid", "no compensation", "no salary", "without pay",
    "volunteer position", "voluntary position", "academic credit only",
    "for academic credit", "expenses only", "no stipend",
)

_MONEY = r"(?:usd|eur|gbp|inr|chf|cad|aud|sgd|₹|€|£|\$)"
EXPLICIT_PAY_PATTERNS = (
    re.compile(rf"{_MONEY}\s?\d", re.I),
    re.compile(r"\d[\d,.]*\s?(?:k\b)?\s*(?:usd|eur|gbp|inr|chf|cad|aud|sgd|per month|per hour|/hour|/month|monthly|annually)", re.I),
)
_PAY_WORDS = re.compile(
    r"\b(?:salary|stipend|paid|honorarium|day rate|hourly rate|monthly rate)\b", re.I
)
# Pay is mentioned but no figure is given: the amount, and often whether the
# role is paid at all, stays unverified.
_VAGUE_PAY = (
    "competitive salary", "competitive compensation", "salary commensurate",
    "compensation commensurate", "market rate", "negotiable", "depending on experience",
    "salary doe", "doe",
)


def classify_compensation(text: str) -> CompensationKind:
    """Classify pay without confusing "unpaid" for "paid"."""
    value = lowered(text)
    if not value:
        return CompensationKind.UNKNOWN
    if any(term in value for term in UNPAID_TERMS):
        return CompensationKind.UNPAID
    if any(pattern.search(value) for pattern in EXPLICIT_PAY_PATTERNS):
        return CompensationKind.PAID
    if any(term in value for term in _VAGUE_PAY):
        return CompensationKind.UNKNOWN
    if _PAY_WORDS.search(value):
        return CompensationKind.PAID
    return CompensationKind.UNKNOWN


# ---------------------------------------------------------------------------
# Work arrangement and remote scope
# ---------------------------------------------------------------------------

_ONSITE_TERMS = (
    "on-site", "onsite", "on site", "in-office", "in office", "office-based",
    "office based", "relocation required", "must relocate", "relocate to",
)
_HYBRID_TERMS = ("hybrid", "partially remote", "part remote", "days in office")
_REMOTE_TERMS = (
    "remote", "work from home", "work-from-home", "wfh", "telecommute",
    "distributed team", "fully distributed", "work from anywhere",
    "anywhere in the world", "virtual position",
)
_REMOTE_NEGATIONS = ("not remote", "no remote", "remote not", "cannot be remote", "non-remote")


def classify_work_mode(text: str) -> WorkMode:
    value = lowered(text)
    if not value:
        return WorkMode.UNKNOWN
    if any(term in value for term in _REMOTE_NEGATIONS):
        return WorkMode.ON_SITE
    if any(term in value for term in _ONSITE_TERMS):
        return WorkMode.ON_SITE
    if any(term in value for term in _HYBRID_TERMS):
        return WorkMode.HYBRID
    if any(term in value for term in _REMOTE_TERMS):
        return WorkMode.REMOTE
    return WorkMode.UNKNOWN


_WORLDWIDE_TERMS = (
    "remote worldwide", "worldwide", "work from anywhere", "anywhere in the world",
    "globally remote", "global remote", "any country", "all countries",
    "location independent", "anywhere",
)
_INDIA_TERMS = ("india", "indian")
_TIMEZONE_TERMS = (
    "time zone", "timezone", "time-zone", "cet", "cest", "est", "pst", "utc",
    "overlap", "core hours",
)

# Country names a remote posting may restrict itself to.  Kept short and
# explicit: an unlisted country simply yields SPECIFIED_COUNTRY without a name,
# which is still enough to block a strong match.
_SCOPE_COUNTRIES = (
    "united states", "usa", "us only", "canada", "united kingdom", "uk only",
    "germany", "france", "netherlands", "spain", "portugal", "ireland",
    "nigeria", "kenya", "south africa", "australia", "singapore", "japan",
    "brazil", "mexico", "poland", "romania", "europe", "eu only", "emea",
    "apac", "latam",
)


def classify_remote_scope(text: str, *, work_mode: WorkMode | None = None) -> RemoteScope:
    """Decide who a remote role is actually open to.

    A role marked "remote" is *not* assumed open to an applicant in India; that
    requires an explicit worldwide or India statement.
    """
    value = lowered(text)
    mode = work_mode if work_mode is not None else classify_work_mode(value)
    if mode in {WorkMode.ON_SITE, WorkMode.HYBRID}:
        return RemoteScope.NOT_REMOTE
    if mode is not WorkMode.REMOTE:
        return RemoteScope.UNKNOWN
    if any(term in value for term in _INDIA_TERMS):
        return RemoteScope.INDIA
    if any(term in value for term in _WORLDWIDE_TERMS):
        return RemoteScope.WORLDWIDE
    if any(term in value for term in _TIMEZONE_TERMS):
        return RemoteScope.TIME_ZONE
    if any(term in value for term in _SCOPE_COUNTRIES):
        return RemoteScope.SPECIFIED_COUNTRY
    return RemoteScope.UNKNOWN


# ---------------------------------------------------------------------------
# Seniority and experience
# ---------------------------------------------------------------------------

_SENIORITY_PATTERNS = (
    (Seniority.LEAD, re.compile(r"\b(?:head of|director|principal|staff|chief|vp|vice president|manager)\b", re.I)),
    (Seniority.SENIOR, re.compile(r"\b(?:senior|sr\.?|lead engineer|expert)\b", re.I)),
    (Seniority.MID, re.compile(r"\b(?:mid[- ]level|intermediate|experienced)\b", re.I)),
    (Seniority.JUNIOR, re.compile(r"\b(?:junior|jr\.?|graduate|entry[- ]level|associate|trainee)\b", re.I)),
    (Seniority.INTERNSHIP, re.compile(r"\b(?:intern|internship|placement|apprentice)\b", re.I)),
)


def classify_seniority(text: str, *, employment_text: str = "") -> Seniority:
    combined = f"{clean(employment_text)} {clean(text)}"
    if not lowered(combined):
        return Seniority.UNKNOWN
    if re.search(r"\bintern(?:ship)?\b", combined, re.I):
        return Seniority.INTERNSHIP
    for kind, pattern in _SENIORITY_PATTERNS:
        if pattern.search(combined):
            return kind
    return Seniority.UNKNOWN


_YEARS_PATTERN = re.compile(
    r"(\d+)\s*(?:\+|plus)?\s*(?:-|–|to)?\s*(\d+)?\s*\+?\s*years?", re.I
)


def extract_required_years(text: str) -> int | None:
    """Return the strictest explicitly required years of experience.

    Conflicting statements resolve to the highest requirement, never the
    lowest: under-reading a requirement would let an unsuitable role through.
    A range such as "2-5 years" therefore yields 5.
    """
    value = clean(text)
    if not value:
        return None
    found: list[int] = []
    for match in _YEARS_PATTERN.finditer(value):
        numbers = [int(group) for group in match.groups() if group]
        if numbers:
            found.append(max(numbers))
    return max(found) if found else None


# ---------------------------------------------------------------------------
# Support classification (music / creative / language programmes)
# ---------------------------------------------------------------------------

_SUPPORT_PATTERNS = (
    (SupportKind.FEE, re.compile(r"\b(?:performance fee|artist fee|fee of|honorarium|paid fee|artist honorarium)\b", re.I)),
    (SupportKind.STIPEND, re.compile(r"\b(?:stipend|monthly allowance|per diem|salary)\b", re.I)),
    (SupportKind.TRAVEL, re.compile(r"\b(?:travel (?:costs?|support|grant|reimbursement)|flights?|airfare|air fare|transport(?:ation)? (?:costs?|covered|provided))\b", re.I)),
    (SupportKind.ACCOMMODATION, re.compile(r"\b(?:accommodation|housing|lodging|room and board|residency provided)\b", re.I)),
    (SupportKind.MEALS, re.compile(r"\b(?:meals?|catering|food allowance|board)\b", re.I)),
    (SupportKind.GRANT, re.compile(r"\b(?:grant|bursary|award(?:ed)?|funding of|financial support|subsidy)\b", re.I)),
    (SupportKind.IN_KIND, re.compile(r"\b(?:in[- ]kind|rehearsal space|studio access|equipment provided|instrument provided|mentorship)\b", re.I)),
)

_EXPOSURE_ONLY = (
    "exposure", "networking opportunity", "portfolio", "visibility",
    "recognition", "promotion", "experience only", "great opportunity to",
)

# Negation immediately before a support term means the opposite of support:
# "no travel support" must never be read as travel support.
_NEGATION_BEFORE = re.compile(
    r"(?:\bno\b|\bnot\b|\bwithout\b|\bnever\b|\bcannot\b|\bunable\b|n't)\s*(?:\w+\s*){0,3}$",
    re.I,
)


def _is_negated(value: str, start: int) -> bool:
    window = value[max(0, start - 40):start]
    return bool(_NEGATION_BEFORE.search(window))


def classify_support(text: str) -> tuple[SupportKind, ...]:
    """Return every documented form of support; ``NONE`` means exposed only."""
    value = lowered(text)
    if not value:
        return (SupportKind.UNKNOWN,)
    kinds: list[SupportKind] = []
    for kind, pattern in _SUPPORT_PATTERNS:
        for match in pattern.finditer(value):
            if _is_negated(value, match.start()):
                continue
            if kind not in kinds:
                kinds.append(kind)
            break
    if kinds:
        return tuple(kinds)
    if any(term in value for term in _EXPOSURE_ONLY):
        return (SupportKind.NONE,)
    return (SupportKind.UNKNOWN,)


def has_material_support(kinds: tuple[SupportKind, ...]) -> bool:
    """True when support is worth more than exposure alone."""
    material = {
        SupportKind.FEE, SupportKind.STIPEND, SupportKind.TRAVEL,
        SupportKind.ACCOMMODATION, SupportKind.MEALS, SupportKind.GRANT,
        SupportKind.IN_KIND,
    }
    return any(kind in material for kind in kinds)


# ---------------------------------------------------------------------------
# Deadlines
# ---------------------------------------------------------------------------

_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_DATE_PATTERNS = (
    re.compile(rf"(\d{{1,2}}\s+{_MONTH}\s*,?\s*\d{{4}})", re.I),
    re.compile(rf"({_MONTH}\s+\d{{1,2}},?\s*\d{{4}})", re.I),
    re.compile(r"(\d{4}-\d{2}-\d{2})"),
)
_DATE_FORMATS = ("%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y", "%Y-%m-%d")


def parse_dates(text: str) -> list[date]:
    """Return every parseable calendar date in ``text``, in source order."""
    value = clean(text)
    if not value:
        return []
    found: list[date] = []
    for pattern in _DATE_PATTERNS:
        for match in pattern.finditer(value):
            candidate = match.group(1).replace(",", "")
            for fmt in _DATE_FORMATS:
                try:
                    parsed = datetime.strptime(candidate, fmt).date()
                except ValueError:
                    continue
                if parsed not in found:
                    found.append(parsed)
                break
    return found


def next_deadline(text: str, *, today: date | None = None) -> date | None:
    """Nearest deadline that has not already passed."""
    reference = today or date.today()
    upcoming = [item for item in parse_dates(text) if item >= reference]
    return min(upcoming) if upcoming else None


def deadline_state(text: str, *, today: date | None = None) -> str:
    """Return active/upcoming/expired/unknown using only stated dates."""
    reference = today or date.today()
    parsed = parse_dates(text)
    if not parsed:
        return "unknown"
    upcoming = [item for item in parsed if item >= reference]
    if not upcoming:
        return "expired"
    return "active" if min(upcoming) == reference else "upcoming"


# ---------------------------------------------------------------------------
# Skills, languages and location restrictions
# ---------------------------------------------------------------------------

# Canonical skill -> spellings found in job/creative postings.
SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    "python": ("python",),
    "javascript": ("javascript", "js", "ecmascript"),
    "typescript": ("typescript",),
    "react": ("react", "react.js", "reactjs"),
    "next.js": ("next.js", "nextjs", "next js"),
    "node.js": ("node.js", "nodejs", "node"),
    "express": ("express", "express.js", "expressjs"),
    "html": ("html", "html5"),
    "css": ("css", "css3"),
    "rest": ("rest", "restful", "rest api", "rest apis"),
    "postgresql": ("postgresql", "postgres", "psql"),
    "supabase": ("supabase",),
    "gemini": ("gemini", "google gemini"),
    "llm": ("llm", "large language model", "llms"),
    "prompt engineering": ("prompt engineering", "prompt engineer"),
    "ai agents": ("ai agent", "ai agents", "agentic", "autonomous agent"),
    "generative ai": ("generative ai", "genai", "gen ai"),
    "n8n": ("n8n",),
    "apify": ("apify",),
    "crawlee": ("crawlee",),
    "beautifulsoup": ("beautifulsoup", "beautiful soup", "bs4"),
    "git": ("git", "github", "gitlab"),
    "playwright": ("playwright",),
    "vercel": ("vercel",),
    "render": ("render",),
    "machine learning": ("machine learning", "ml"),
    "deep learning": ("deep learning",),
    "computer vision": ("computer vision",),
    "nlp": ("nlp", "natural language processing"),
    "data science": ("data science", "data scientist"),
    "data engineering": ("data engineering", "data engineer", "etl"),
    "web scraping": ("web scraping", "scraping", "scraper"),
    "cybersecurity": ("cybersecurity", "cyber security", "security"),
    "qa automation": ("qa automation", "test automation", "selenium", "pytest"),
    "sql": ("sql", "mysql", "sqlite"),
}


def find_skills(text: str) -> tuple[str, ...]:
    """Return canonical skills explicitly named in the text."""
    value = lowered(text)
    if not value:
        return ()
    found: list[str] = []
    for skill, aliases in SKILL_ALIASES.items():
        for alias in aliases:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", value):
                found.append(skill)
                break
    return tuple(found)


LANGUAGE_ALIASES: dict[str, tuple[str, ...]] = {
    "English": ("english",),
    "French": ("french", "français", "francais", "francophone"),
    "Fon": ("fon",),
}


def find_languages(text: str) -> tuple[str, ...]:
    value = lowered(text)
    if not value:
        return ()
    return tuple(
        language
        for language, aliases in LANGUAGE_ALIASES.items()
        if any(re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", value) for alias in aliases)
    )


_TRANSLATION_TERMS = (
    "translation", "translator", "localization", "localisation",
    "localize", "localize", "interpretation", "interpreter", "bilingual",
    "francophone", "french-speaking", "french speaking",
)


def is_translation_or_localization(text: str) -> bool:
    value = lowered(text)
    return any(term in value for term in _TRANSLATION_TERMS)


_INDIA_RESIDENCE_SIGNALS = (
    "based in india", "residing in india", "reside in india", "india-based",
    "candidates in india", "applicants in india", "open to india",
    "eligible to work in india", "india only", "remote (india)",
    "remote - india", "remote, india",
)


def states_india_residence(text: str) -> bool:
    value = lowered(text)
    return any(term in value for term in _INDIA_RESIDENCE_SIGNALS)


_AUTH_REQUIRED_SIGNALS = (
    "must be authorized to work", "authorized to work", "authorised to work",
    "work authorization", "work authorisation", "right to work",
    "work permit", "visa sponsorship is not available",
    "no visa sponsorship", "unable to sponsor",
)


def states_work_authorization(text: str) -> bool:
    value = lowered(text)
    return any(term in value for term in _AUTH_REQUIRED_SIGNALS)


# ---------------------------------------------------------------------------
# Structured, evidence-bearing input to the rules
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RawOpportunity:
    """One opportunity as published by a source, before any matching.

    Every field is verbatim (or empty).  Nothing here is normalized into a
    decision; the category rules do that.
    """

    title: str
    organization: str
    official_url: str
    discovery_url: str
    fetched_at: datetime
    description: str = ""
    location_text: str = ""
    country_text: str = ""
    compensation_text: str = ""
    employment_text: str = ""
    deadline_text: str = ""
    eligibility_text: str = ""
    skills_text: str = ""
    experience_text: str = ""
    support_text: str = ""
    language_text: str = ""
    evidence: tuple = field(default_factory=tuple)


def utc_now() -> datetime:
    return datetime.now(UTC)
