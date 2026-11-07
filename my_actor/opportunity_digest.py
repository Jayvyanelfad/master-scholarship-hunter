"""Unified Opportunity Hunter email digest.

Ten sections, every card auditable, every untrusted string escaped.  A
``possible_match`` never appears in a confirmed section; it belongs in
"needing verification".

The digest is built from the same objects the dataset receives, so the email
cannot show something the run did not record.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
import os
import smtplib
import ssl
from typing import Any

from .engines import EngineEvaluation
from .opportunity_bridge import opportunity_to_record
from .opportunity_models import MatchStatus, OpportunityCategory
from .runner import RunResult

SECTION_ORDER = (
    ("scholarships", "1. Fully funded Master's scholarships"),
    ("technology_jobs", "2. Paid remote technology jobs"),
    ("technology_internships", "3. Paid remote internships"),
    ("saxophone_gigs", "4. Saxophone gigs and paid performances"),
    ("music_supported", "5. Supported music and creative opportunities"),
    ("bilingual_jobs", "6. English/French jobs"),
    ("international", "7. International fellowships, grants and exchanges"),
    ("needs_verification", "8. Opportunities needing verification"),
    ("recently_changed", "9. Recently changed or closing opportunities"),
    ("rejected", "10. Rejected opportunity summary"),
)

_MUSIC_PERFORMANCE_KINDS = {"gig", "festival", "audition", "competition"}
# A fee-paying call in these shapes is a supported programme, not a gig.
_MUSIC_PROGRAMME_KINDS = {"residency", "exchange", "grant", "workshop"}


def _text(value: Any, default: str = "Not stated") -> str:
    if value is None or value == "" or value == [] or value == ():
        return escape(default)
    if isinstance(value, (list, tuple)):
        return escape("; ".join(str(item) for item in value))
    return escape(str(value))


def _date(value: Any) -> str:
    if not value:
        return "Not stated"
    return _text(str(value)[:10])


def _link(url: Any, label: str = "Official page") -> str:
    value = str(url or "").strip()
    if not value.lower().startswith(("http://", "https://")):
        return ""
    return (
        f'<a href="{escape(value, quote=True)}" rel="noopener noreferrer">'
        f"{escape(label)}</a>"
    )


def _evidence_items(opportunity: dict[str, Any], limit: int = 3) -> str:
    items = opportunity.get("evidence") or []
    if not items:
        return '<span class="muted">No evidence recorded.</span>'
    rendered = []
    for item in items[:limit]:
        claim = _text(item.get("claim") if isinstance(item, dict) else item)
        rendered.append(f"<li>{claim}</li>")
    return "<ul>" + "".join(rendered) + "</ul>"


def _list(items: Any, empty: str = "None") -> str:
    values = [str(item) for item in (items or []) if str(item).strip()]
    if not values:
        return f'<span class="muted">{escape(empty)}</span>'
    return "<ul>" + "".join(f"<li>{escape(value)}</li>" for value in values) + "</ul>"


def _badge(status: str) -> str:
    safe = escape(status)
    colour = {
        MatchStatus.STRONG_MATCH.value: "#1a7f37",
        MatchStatus.POSSIBLE_MATCH.value: "#9a6700",
        MatchStatus.NEEDS_VERIFICATION.value: "#9a6700",
        MatchStatus.REJECTED.value: "#b42318",
    }.get(status, "#57606a")
    return (
        f'<span style="background:{colour};color:#fff;padding:2px 8px;'
        f'border-radius:10px;font-size:11px;">{safe}</span>'
    )


def _card(opportunity: dict[str, Any], *, status_note: str = "") -> str:
    title = _text(opportunity.get("title"))
    organization = _text(opportunity.get("organization"))
    category = _text(opportunity.get("category"))
    link = _link(opportunity.get("official_url")) or _link(
        opportunity.get("discovery_url"), "Discovery page"
    )
    return f"""
    <div class="card">
      <h3>{title} {_badge(str(opportunity.get("match_status", "unknown")))}</h3>
      <p class="meta">{organization} &middot; {category}</p>
      <table>
        <tr><th>Location</th><td>{_text(opportunity.get("location"))} ({_text(opportunity.get("work_arrangement"))})</td></tr>
        <tr><th>Compensation / support</th><td>{_text(opportunity.get("compensation_or_support"))}</td></tr>
        <tr><th>Deadline</th><td>{_date(opportunity.get("application_deadline"))}</td></tr>
        <tr><th>Link</th><td>{link or '<span class="muted">Not available</span>'}</td></tr>
        <tr><th>Why it matches</th><td>{_list(opportunity.get("match_reasons"))}</td></tr>
        <tr><th>Missing information</th><td>{_list(opportunity.get("missing_evidence"), "Nothing outstanding")}</td></tr>
        <tr><th>Last verified</th><td>{_date(opportunity.get("last_verified_at"))}</td></tr>
        <tr><th>Evidence</th><td>{_evidence_items(opportunity)}</td></tr>
      </table>
      {_status_note_block(status_note)}
    </div>
    """


def _status_note_block(note: str) -> str:
    if not note:
        return ""
    return f'<p class="note">{escape(note)}</p>'


def _scholarship_card(item: dict[str, Any]) -> str:
    return f"""
    <div class="card">
      <h3>{_text(item.get("title"))} {_badge(str(item.get("match_status", "unknown")))}</h3>
      <p class="meta">{_text(item.get("provider"))} &middot; {_text(item.get("destination"))}</p>
      <table>
        <tr><th>Funding</th><td>{_text(item.get("funding"))}</td></tr>
        <tr><th>Degree</th><td>{_text(item.get("degree_requirements"))}</td></tr>
        <tr><th>Field</th><td>{_text(item.get("field_requirements"))}</td></tr>
        <tr><th>Deadlines</th><td>{_text(item.get("deadlines"))}</td></tr>
        <tr><th>Link</th><td>{_link(item.get("official_url") or item.get("url")) or '<span class="muted">Not available</span>'}</td></tr>
        <tr><th>Why it matches</th><td>{_list(item.get("reasons"))}</td></tr>
        <tr><th>Missing information</th><td>{_list(item.get("profile_requirements_missing"), "Nothing outstanding")}</td></tr>
        <tr><th>Last verified</th><td>{_date(item.get("verification_timestamp") or item.get("discovery_timestamp"))}</td></tr>
      </table>
    </div>
    """


@dataclass
class DigestSections:
    scholarships: list[str]
    technology_jobs: list[str]
    technology_internships: list[str]
    saxophone_gigs: list[str]
    music_supported: list[str]
    bilingual_jobs: list[str]
    international: list[str]
    needs_verification: list[str]
    recently_changed: list[str]
    rejected: list[str]

    def as_dict(self) -> dict[str, list[str]]:
        return {name: getattr(self, name) for name, _title in SECTION_ORDER}

    def total_confirmed(self) -> int:
        return sum(
            len(getattr(self, name))
            for name in (
                "scholarships", "technology_jobs", "technology_internships",
                "saxophone_gigs", "music_supported", "bilingual_jobs", "international",
            )
        )


def _route_strong(evaluation: EngineEvaluation) -> str:
    opportunity = evaluation.opportunity
    details = opportunity.category_details
    if opportunity.category in {
        OpportunityCategory.TECHNOLOGY_JOB, OpportunityCategory.TECHNOLOGY_INTERNSHIP
    }:
        if getattr(details, "employment_kind", "job") == "internship":
            return "technology_internships"
        return "technology_jobs"
    if opportunity.category is OpportunityCategory.MUSIC_CREATIVE:
        kind = getattr(details, "opportunity_kind", "")
        support = tuple(getattr(details, "support_classification", ()))
        # A documented performance fee makes it a paid performance; support-only
        # residencies, exchanges, grants and workshops stay in the supported section.
        if "fee" in support and kind not in _MUSIC_PROGRAMME_KINDS:
            return "saxophone_gigs"
        return "music_supported"
    if opportunity.category is OpportunityCategory.LANGUAGE_INTERNATIONAL:
        kind = getattr(details, "opportunity_kind", "")
        if kind in {"job", "internship", "volunteer"}:
            return "bilingual_jobs"
        return "international"
    return "needs_verification"


def _strong_scholarships(scholarships: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        item
        for item in scholarships
        if str(item.get("recommendation", "")).lower() == "include"
        and str(item.get("match_status", "")).lower() == MatchStatus.STRONG_MATCH.value
    ]


def build_sections(
    *,
    scholarships: list[dict[str, Any]] | None = None,
    run: RunResult | None = None,
    tracking_state: dict[str, Any] | None = None,
    tracking_diff: Any = None,
) -> DigestSections:
    sections = DigestSections(
        scholarships=[_scholarship_card(item) for item in _strong_scholarships(scholarships or [])],
        technology_jobs=[],
        technology_internships=[],
        saxophone_gigs=[],
        music_supported=[],
        bilingual_jobs=[],
        international=[],
        needs_verification=[],
        recently_changed=[],
        rejected=[],
    )

    if run is not None:
        for outcome in run.outcomes.values():
            for evaluation in outcome.evaluations:
                record = opportunity_to_record(evaluation.opportunity)
                if evaluation.status is MatchStatus.STRONG_MATCH:
                    section = _route_strong(evaluation)
                    getattr(sections, section).append(_card(record))
                elif evaluation.status in {
                    MatchStatus.POSSIBLE_MATCH, MatchStatus.NEEDS_VERIFICATION
                }:
                    sections.needs_verification.append(
                        _card(record, status_note="Possible match only — not confirmed.")
                    )
                elif evaluation.status is MatchStatus.REJECTED:
                    reasons = "; ".join(record.get("match_reasons") or [])
                    sections.rejected.append(
                        f"<li><strong>{_text(record.get('title'))}</strong> "
                        f"({_text(record.get('organization'))}) — {_text(reasons)}</li>"
                    )

    if tracking_state and tracking_diff is not None:
        entries = tracking_state.get("opportunities", {})
        for identifier, kinds in getattr(tracking_diff, "changed", ()):
            entry = entries.get(identifier, {})
            opportunity = entry.get("opportunity") or {}
            sections.recently_changed.append(
                f"<li><strong>{_text(opportunity.get('title'))}</strong> — "
                f"changed: {_text(', '.join(kinds))}</li>"
            )
        for identifier in getattr(tracking_diff, "expired", ()):
            entry = entries.get(identifier, {})
            opportunity = entry.get("opportunity") or {}
            sections.recently_changed.append(
                f"<li><strong>{_text(opportunity.get('title'))}</strong> — "
                f"deadline passed ({_date(opportunity.get('application_deadline'))})</li>"
            )
        for identifier in getattr(tracking_diff, "new", ()):
            entry = entries.get(identifier, {})
            opportunity = entry.get("opportunity") or {}
            if opportunity:
                sections.recently_changed.append(
                    f"<li><strong>{_text(opportunity.get('title'))}</strong> — newly discovered</li>"
                )

    return sections


def _render_section(anchor: str, title: str, cards: list[str], *, list_style: bool = False) -> str:
    count = len(cards)
    if not cards:
        body = '<p class="muted">None this run.</p>'
    elif list_style:
        body = "<ul>" + "".join(cards) + "</ul>"
    else:
        body = "".join(cards)
    return f"""
    <section id="{escape(anchor)}">
      <h2>{escape(title)} <span class="count">({count})</span></h2>
      {body}
    </section>
    """


def build_digest_html(
    *,
    scholarships: list[dict[str, Any]] | None = None,
    run: RunResult | None = None,
    tracking_state: dict[str, Any] | None = None,
    tracking_diff: Any = None,
    generated_at: datetime | None = None,
) -> str:
    moment = generated_at or datetime.now(UTC)
    sections = build_sections(
        scholarships=scholarships,
        run=run,
        tracking_state=tracking_state,
        tracking_diff=tracking_diff,
    )
    list_sections = {"recently_changed", "rejected"}
    rendered = []
    for key, title in SECTION_ORDER:
        rendered.append(
            _render_section(
                key, title, sections.as_dict()[key], list_style=key in list_sections
            )
        )
    summary = "".join(
        f'<li><a href="#{escape(key)}">{escape(title)}</a> '
        f"({len(sections.as_dict()[key])})</li>"
        for key, title in SECTION_ORDER
    )
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<title>Opportunity Hunter digest</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Roboto, sans-serif; color:#1f2328; }}
  h1 {{ font-size: 22px; margin-bottom: 4px; }}
  h2 {{ font-size: 17px; border-bottom:1px solid #d0d7de; padding-bottom:4px; margin-top:28px; }}
  .meta {{ color:#57606a; margin:2px 0 8px; }}
  .muted {{ color:#6e7781; }}
  .count {{ color:#57606a; font-weight:400; font-size:13px; }}
  .card {{ border:1px solid #d0d7de; border-radius:8px; padding:12px 14px; margin:12px 0; }}
  .card h3 {{ margin:0 0 2px; font-size:15px; }}
  table {{ border-collapse:collapse; width:100%; font-size:13px; }}
  th {{ text-align:left; vertical-align:top; width:170px; color:#57606a; font-weight:600; padding:3px 6px 3px 0; }}
  td {{ vertical-align:top; padding:3px 0; }}
  ul {{ margin:4px 0; padding-left:18px; }}
  .note {{ color:#9a6700; font-size:12px; margin:6px 0 0; }}
</style></head>
<body>
  <h1>Opportunity Hunter</h1>
  <p class="muted">Generated {escape(moment.isoformat(timespec="seconds"))} &middot;
     confirmed opportunities: {sections.total_confirmed()}</p>
  <ul>{summary}</ul>
  {"".join(rendered)}
</body></html>
"""


def digest_subject(sections: DigestSections) -> str:
    confirmed = sections.total_confirmed()
    needs = len(sections.needs_verification)
    return (
        f"Opportunity Hunter — {confirmed} confirmed, {needs} needing verification"
    )


async def send_opportunity_digest(
    *,
    scholarships: list[dict[str, Any]] | None = None,
    run: RunResult | None = None,
    tracking_state: dict[str, Any] | None = None,
    tracking_diff: Any = None,
) -> None:
    """Send the unified digest using the existing Gmail environment variables."""
    from apify import Actor

    address = os.getenv("GMAIL_ADDRESS", "").strip()
    password = "".join(os.getenv("GMAIL_APP_PASSWORD", "").split())
    recipient = os.getenv("EMAIL_TO", "").strip()
    for name, value in (
        ("GMAIL_ADDRESS", address),
        ("GMAIL_APP_PASSWORD", password),
        ("EMAIL_TO", recipient),
    ):
        if not value:
            raise RuntimeError(f"Missing required environment variable: {name}")

    sections = build_sections(
        scholarships=scholarships, run=run, tracking_state=tracking_state,
        tracking_diff=tracking_diff,
    )
    html = build_digest_html(
        scholarships=scholarships, run=run, tracking_state=tracking_state,
        tracking_diff=tracking_diff,
    )

    from email.message import EmailMessage

    message = EmailMessage()
    message["From"] = address
    message["To"] = recipient
    message["Subject"] = digest_subject(sections)
    message.set_content(
        "This digest is best viewed as HTML. "
        f"Confirmed opportunities: {sections.total_confirmed()}."
    )
    message.add_alternative(html, subtype="html")

    try:
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30
        ) as server:
            server.login(address, password)
            server.send_message(message)
        Actor.log.info(
            "Opportunity digest sent.",
            confirmed=sections.total_confirmed(),
            needing_verification=len(sections.needs_verification),
        )
    except smtplib.SMTPAuthenticationError as error:
        raise RuntimeError(
            "Gmail authentication failed. Check GMAIL_ADDRESS and GMAIL_APP_PASSWORD."
        ) from error
    except smtplib.SMTPException as error:
        raise RuntimeError(f"Gmail SMTP error: {error}") from error
