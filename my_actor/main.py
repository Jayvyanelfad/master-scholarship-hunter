"""Main entry point for Opportunity Hunter.

The scholarship crawl is unchanged when the run selects ``scholarships``.  The
technology, music and language engines are discovered and evaluated
independently, each inside its own failure boundary, and every engine can be
run on its own.
"""

from __future__ import annotations

import asyncio
import json

from apify import Actor, Event
from crawlee.crawlers import BeautifulSoupCrawler

from .opportunity_adapters import build_opportunity_adapters
from .opportunity_discovery import OpportunityDiscoverer
from .opportunity_tracking import (
    KeyValueTrackingRepository, mark_reported, scholarship_notification_ids,
    update_source_health, update_state,
)
from .pipeline import build_limit_diagnostic, plan_run, rejection_breakdown
from .routes import router
from .routes import configure_routing
from .routes import drain_final_records
from .routes import get_requests_enqueued
from .routes import get_requests_seen
from .routes import get_source_health
from .routes import reset_deduplication
from .runner import DISCOVERY_ENGINES, SCHOLARSHIPS, run_engines, select_engines
from .source_adapters import build_adapters
from .sources import status_table
from .search_discovery import discover_with_brave
from .dynamic_discovery import build_dynamic_adapters
from .dataset_records import push_dataset_records, raise_if_all_dataset_pushes_failed

DEFAULT_START_URL = (
    "https://www.wemakescholars.com/"
    "Masters-scholarships-in-computer-sciences-and-information-technology-to-study-abroad"
)


def _crawler_request_total(crawler: object) -> int:
    """Best-effort read of the crawler's own request total.

    Crawlee exposes final statistics (requests_finished/requests_total);
    the exact attribute shape varies, so every access is defensive and a
    missing counter simply reads as zero. Router-side enqueue accounting
    remains the primary signal.
    """
    statistics = getattr(crawler, "statistics", None)
    state = getattr(statistics, "state", statistics)
    for name in ("requests_total", "requestsTotal", "total_requests"):
        try:
            value = getattr(state, name, None)
        except Exception:
            continue
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return int(value)
    return 0


def _as_list(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return []


async def _run_scholarship_crawl(actor_input: dict) -> tuple[list[dict], dict, dict]:
    """Run the existing scholarship pipeline and return its records."""
    raw_sources = actor_input.get("sources", None)
    if isinstance(raw_sources, str):
        raw_sources = [raw_sources]
    max_per_source = actor_input.get("max_results_per_source", 50)
    try:
        max_per_source = int(max_per_source)
    except (TypeError, ValueError):
        max_per_source = 50
    verify_official = actor_input.get("verify_official", True)
    if isinstance(verify_official, str):
        verify_official = verify_official.strip().lower() not in {"false", "0", "no", "off"}

    raw_start_urls = actor_input.get("start_urls", [{"url": DEFAULT_START_URL}])
    max_requests = actor_input.get("max_requests_per_crawl", 300)
    try:
        request_limit = max(1, int(max_requests))
    except (TypeError, ValueError):
        request_limit = 300

    user_start_urls: list[str] = []
    for item in raw_start_urls or []:
        if isinstance(item, str):
            if item.strip():
                user_start_urls.append(item.strip())
        elif isinstance(item, dict):
            url = item.get("url")
            if isinstance(url, str) and url.strip():
                user_start_urls.append(url.strip())

    user_start_urls = list(dict.fromkeys(user_start_urls))

    adapters = build_adapters()
    search_report = None
    dynamic_source_ids: list[str] = []
    if str(actor_input.get("search_provider", "none")).strip().lower() == "brave":
        try:
            search_report = discover_with_brave(
                max_queries=int(actor_input.get("search_query_limit", 24)),
                results_per_query=int(actor_input.get("search_results_per_query", 5)),
            )
            dynamic = build_dynamic_adapters(
                search_report.candidates,
                limit=int(actor_input.get("dynamic_search_lead_limit", 20)),
                per_domain=int(actor_input.get("dynamic_per_domain_limit", 2)),
            )
            adapters.extend(dynamic)
            dynamic_source_ids = [adapter.source_id for adapter in dynamic]
            user_start_urls.extend(adapter.discovery_urls[0] for adapter in dynamic)
            Actor.log.info("Search discovery: " + json.dumps(search_report.as_dict()))
        except Exception as error:
            Actor.log.warning(f"Search discovery failed without stopping official sources: {error}")

    # The source registry is authoritative: by default every enabled adapter is
    # scheduled. User Start URLs are additional legacy inputs; they never
    # suppress registry-driven discovery.
    selected_sources = raw_sources if isinstance(raw_sources, list) else None
    if selected_sources is not None and dynamic_source_ids:
        selected_sources = [*selected_sources, *dynamic_source_ids]
    plan = plan_run(
        sources_input=selected_sources,
        user_start_urls=user_start_urls,
        adapters=adapters,
    )
    configure_routing(
        source_ids=plan.active_ids,
        max_per_source=max_per_source,
        verify_official=bool(verify_official),
        adapters=adapters,
    )

    Actor.log.info(f"Configured start URLs: {len(user_start_urls)}")
    Actor.log.info(f"Enabled source adapters: {len(plan.active_ids)}")
    Actor.log.info("Discovery sources:")
    for source_id in plan.active_ids:
        Actor.log.info(f"- {source_id}")
    Actor.log.info(f"Discovery requests scheduled: {plan.scheduled_total}")
    for warning in plan.warnings:
        Actor.log.warning(warning)
    for source_id in plan.active_ids:
        Actor.log.info(
            f"[Source: {source_id}] Starting discovery "
            f"({len(plan.per_source_urls[source_id])} page(s))."
        )
    for entry in status_table():
        if entry["source_id"] not in set(plan.active_ids):
            Actor.log.info(
                f"[Source: {entry['source_id']}] skipped ({entry['status']}). {entry['reason']}"
            )

    if not plan.start_urls:
        Actor.log.error("No discovery URLs scheduled and no start URLs supplied.")
        return [], {}, {}

    reset_deduplication()
    Actor.log.info(f"Request limit: {request_limit}")
    Actor.log.info(f"Requests scheduled: {plan.scheduled_total}")
    crawler = BeautifulSoupCrawler(
        max_requests_per_crawl=request_limit,
        request_handler=router,
    )

    try:
        await crawler.run(plan.start_urls)
    except Exception as error:
        Actor.log.error(f"Crawler run failed: {error}")

    requests_completed = get_requests_seen()
    Actor.log.info(f"Requests completed: {requests_completed}")
    crawling = build_limit_diagnostic(
        scheduled=plan.scheduled_total,
        enqueued=get_requests_enqueued(),
        completed=requests_completed,
        limit=request_limit,
        stats_total=_crawler_request_total(crawler),
    )
    if crawling["request_limit_reached"]:
        Actor.log.warning(
            f"Request limit reached ({request_limit}): the research set may be "
            f"truncated. Raise max_requests_per_crawl to cover all discovery "
            f"and verification requests."
        )

    # Routes hold discovery records until official evidence is merged, so each
    # dataset item is one final scholarship record.
    _, scholarship_push_report = await push_dataset_records(
        drain_final_records(), Actor.push_data, log_error=Actor.log.error
    )
    Actor.log.info("Scholarship dataset persistence: " + json.dumps(scholarship_push_report.as_dict()))
    raise_if_all_dataset_pushes_failed(scholarship_push_report, context="scholarship crawl")

    dataset = await Actor.open_dataset()
    dataset_data = await dataset.get_data()
    scholarship_items = list(dataset_data.items)
    health = get_source_health()
    # A source that received no handler still belongs in the report: a zero is
    # materially different from a silently missing source.
    for source_id in plan.active_ids:
        health.setdefault(source_id, {"display_name": source_id, "discovered": 0, "official_fetched": 0, "verified": 0, "possible": 0, "strong_matches": 0, "rejected": 0, "errors": 0, "pages_seen": 0, "note": "No records returned."})

    reasons = rejection_breakdown(scholarship_items)
    diagnostics = {
        "scholarships_discovered": len(scholarship_items),
        "scholarships_verified": sum(item.get("verification_status") == "verified" for item in scholarship_items),
        "rejected": sum(item.get("match_status") == "rejected" for item in scholarship_items),
        "possible_matches": sum(item.get("match_status") == "possible_match" for item in scholarship_items),
        "expired": sum(item.get("deadline_state") == "expired" for item in scholarship_items),
        "funding_unknown": sum(item.get("funding_status") == "unknown" for item in scholarship_items),
        "nationality_unknown": sum(item.get("nationality_match") == "unknown" for item in scholarship_items),
        "destination_unknown": sum(item.get("destination_match") == "unknown" for item in scholarship_items),
        "strong_matches": sum(item.get("match_status") == "strong_match" for item in scholarship_items),
        "official_pages_checked": sum(entry.get("official_fetched", 0) for entry in health.values()),
        "source_errors": sum(entry.get("errors", 0) for entry in health.values()),
        "sources_configured": len(adapters),
        "sources_attempted": len(plan.active_ids),
        "sources_successful": sum(1 for entry in health.values() if not entry.get("errors", 0) and entry.get("pages_seen", 0)),
        "sources_failed": sum(1 for entry in health.values() if entry.get("errors", 0)),
        "sources_zero_records": sum(1 for entry in health.values() if not entry.get("errors", 0) and not entry.get("discovered", 0)),
        "candidates_deduplicated": max(0, sum(entry.get("discovered", 0) for entry in health.values()) - len(scholarship_items)),
        "discovery_pages_seen": sum(entry.get("pages_seen", 0) for entry in health.values()),
        "candidate_records_discovered": sum(entry.get("stored", 0) for entry in health.values()),
        "junk_pages_skipped": sum(entry.get("junk_skipped", 0) for entry in health.values()),
        "request_limit": crawling["request_limit"],
        "requests_scheduled": crawling["requests_scheduled"],
        "requests_completed": crawling["requests_completed"],
        "request_limit_reached": crawling["request_limit_reached"],
        "search_provider": search_report.provider if search_report else "not_configured",
        "search_candidates": len(search_report.candidates) if search_report else 0,
        "search_error": search_report.error if search_report else "",
        "dataset_records_attempted": scholarship_push_report.attempted,
        "dataset_records_saved": scholarship_push_report.saved,
        "dataset_records_rejected": scholarship_push_report.rejected,
        **{f"reason_{key}": value for key, value in reasons.items()},
    }
    Actor.log.info(
        "Scholarship diagnostics: "
        + ", ".join(f"{key}={value}" for key, value in diagnostics.items())
    )
    Actor.log.info("Source health summary:")
    for source_id in plan.active_ids:
        entry = health.get(source_id, {})
        discovered = entry.get("discovered", 0)
        Actor.log.info(
            f"{source_id}: discovered={discovered} "
            f"official_pages_checked={entry.get('official_fetched', 0)} "
            f"evidence_verified={entry.get('verified', 0)} "
            f"possible_matches={entry.get('possible', 0)} "
            f"strong_matches={entry.get('strong_matches', 0)} "
            f"rejected={entry.get('rejected', 0)} "
            f"junk_pages_skipped={entry.get('junk_skipped', 0)} "
            f"errors={entry.get('errors', 0)} {entry.get('note', '')}".rstrip()
        )
    return scholarship_items, health, diagnostics


async def main() -> None:
    async with Actor:

        async def on_aborting() -> None:
            await asyncio.sleep(1)
            await Actor.exit()

        Actor.on(Event.ABORTING, on_aborting)

        actor_input = await Actor.get_input() or {}
        send_email = actor_input.get("send_email", False) is True

        selection = _as_list(actor_input.get("engines"))
        if not selection:
            selection = _as_list(actor_input.get("opportunities"))
        selected = select_engines(selection)
        Actor.log.info(f"Selected engines: {', '.join(selected)}")

        scholarship_items: list[dict] = []
        health: dict = {}
        diagnostics: dict = {}

        if SCHOLARSHIPS in selected:
            scholarship_items, health, diagnostics = await _run_scholarship_crawl(actor_input)
        else:
            Actor.log.info("Scholarship crawl not selected; skipping it.")

        # ---- independent opportunity engines -----------------------------
        discovery_engines = [engine for engine in selected if engine in DISCOVERY_ENGINES]
        discoverer = None
        if discovery_engines:
            try:
                max_per_engine = int(actor_input.get("max_records_per_engine", 25))
            except (TypeError, ValueError):
                max_per_engine = 25
            max_per_engine = max(1, max_per_engine)
            adapters = []
            for engine in discovery_engines:
                adapters.extend(build_opportunity_adapters(engine))
            discoverer = OpportunityDiscoverer(
                adapters, max_records_per_source=max_per_engine
            )

        run = run_engines(selected, discoverer=discoverer)

        engine_records = run.records()
        saved_engine_records, engine_push_report = await push_dataset_records(
            engine_records, Actor.push_data, log_error=Actor.log.error
        )
        Actor.log.info("Opportunity dataset persistence: " + json.dumps(engine_push_report.as_dict()))
        raise_if_all_dataset_pushes_failed(engine_push_report, context="independent opportunity engines")

        engine_diagnostics = run.diagnostics()
        Actor.log.info("Engine diagnostics: " + json.dumps(engine_diagnostics, default=str))
        for engine, outcome in run.outcomes.items():
            if not outcome.ok:
                Actor.log.error(f"[Engine: {engine}] {outcome.error}")
            Actor.log.info(
                f"[Engine: {engine}] "
                + ", ".join(f"{status}={count}" for status, count in outcome.counts().items())
            )

        # ---- persistent tracking ------------------------------------------
        repository = KeyValueTrackingRepository()
        try:
            state = await repository.load()
        except Exception as error:
            Actor.log.warning(f"Could not load tracking state, starting fresh: {error}")
            state = {}
        tracked = [
            record["opportunity"]
            for record in saved_engine_records
            if isinstance(record.get("opportunity"), dict)
        ]
        tracked.extend(
            item["opportunity"]
            for item in scholarship_items
            if isinstance(item.get("opportunity"), dict)
        )
        state, diff = update_state(state, tracked)
        update_source_health(state, health)
        try:
            await repository.save(state)
            await Actor.set_value("opportunity-tracking-diff", diff.as_dict())
            await Actor.set_value("source-health-history", state.get("source_health_history", {}))
        except Exception as error:
            Actor.log.warning(f"Could not persist tracking state: {error}")
        Actor.log.info(
            f"Tracking: new={len(diff.new)} changed={len(diff.changed)} "
            f"expired={len(diff.expired)} total={diff.total_tracked}"
        )

        # ---- email ---------------------------------------------------------
        if not send_email:
            Actor.log.info("Email delivery disabled for this run; dataset output is preserved.")
        elif selected == (SCHOLARSHIPS,) and SCHOLARSHIPS in selected:
            from .emailer import send_scholarship_email
            try:
                digest_days = int(actor_input.get("email_digest_days", 7))
                deadline_days = int(actor_input.get("deadline_alert_days", 21))
            except (TypeError, ValueError):
                digest_days, deadline_days = 7, 21
            notification_ids = scholarship_notification_ids(
                state, diff, digest_days=max(1, digest_days), deadline_days=max(1, deadline_days)
            )
            if not notification_ids:
                Actor.log.info("Scholarship email suppressed: no new, changed, approaching-deadline, or digest-eligible lead.")
            else:
                await send_scholarship_email(scholarship_items, diagnostics, health)
                mark_reported(state, notification_ids)
                await repository.save(state)
                Actor.log.info(f"Scholarship email sent successfully for {len(notification_ids)} tracked lead(s).")
        else:
            from .opportunity_digest import send_opportunity_digest

            await send_opportunity_digest(
                scholarships=scholarship_items,
                run=run,
                tracking_state=state,
                tracking_diff=diff,
            )
            Actor.log.info("Opportunity Hunter digest sent successfully.")

        Actor.log.info("Opportunity Hunter finished successfully.")


if __name__ == "__main__":
    asyncio.run(main())
