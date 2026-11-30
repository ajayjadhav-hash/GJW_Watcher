"""Concurrent check runner for GJW_Watcher."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from gjw_watcher.config import Settings, SiteConfig
from gjw_watcher.db import WatcherDB
from gjw_watcher.fetcher import FetchResult, fetch_site
from gjw_watcher.notifiers import send_email_digest, send_telegram_events
from gjw_watcher.parser import VacancyEvent, diff_vacancies, parse_vacancies

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RunSummary:
    sites_checked: int = 0
    sites_failed: int = 0
    sites_not_modified: int = 0
    new_count: int = 0
    updated_count: int = 0
    telegram_sent: int = 0
    email_sent: bool = False
    events: list[VacancyEvent] = field(default_factory=list)


async def _fetch_with_limit(
    sem: asyncio.Semaphore,
    site: SiteConfig,
    etag: str | None,
    last_modified: str | None,
    timeout: int,
) -> FetchResult:
    async with sem:
        return await fetch_site(
            site,
            etag=etag,
            last_modified=last_modified,
            timeout=timeout,
        )


async def check_sites_once(
    settings: Settings,
    sites: list[SiteConfig],
    *,
    dry_run: bool = False,
    seed_only: bool = False,
) -> RunSummary:
    """Fetch all enabled sites concurrently, diff vacancies, persist, and notify."""
    db = WatcherDB(settings.db_path)
    summary = RunSummary(sites_checked=len(sites))
    sem = asyncio.Semaphore(settings.max_concurrent_fetches)

    try:
        states = {s.id: db.get_site_state(s.id) for s in sites}
        tasks = [
            _fetch_with_limit(
                sem,
                site,
                states[site.id].etag if states[site.id] else None,
                states[site.id].last_modified if states[site.id] else None,
                settings.request_timeout_seconds,
            )
            for site in sites
        ]
        results = await asyncio.gather(*tasks)

        all_events: list[VacancyEvent] = []
        db_changed = False

        for site, res in zip(sites, results):
            state = states[site.id]
            if not res.ok:
                summary.sites_failed += 1
                logger.warning("Fetch failed for %s (%s): %s", site.id, site.url, res.error)
                if not dry_run:
                    db.upsert_site_state(
                        site.id,
                        last_status="error",
                        last_error=res.error,
                    )
                continue

            if res.not_modified:
                summary.sites_not_modified += 1
                if not dry_run:
                    db.upsert_site_state(site.id, last_status="304_not_modified")
                continue

            page_hash, parsed = parse_vacancies(res.text, site)
            is_first_run = not (state and state.seeded)

            if not is_first_run and state and state.last_page_hash == page_hash:
                if not dry_run:
                    db.upsert_site_state(
                        site.id,
                        etag=res.etag,
                        last_modified=res.last_modified,
                        last_status="unchanged",
                    )
                continue

            stored_map = db.get_vacancies_map(site.id)
            events, to_insert, to_update = diff_vacancies(
                site, parsed, stored_map, is_first_run=is_first_run
            )

            if not dry_run:
                for item in to_insert:
                    db.insert_vacancy(item)
                for item in to_update:
                    db.update_vacancy(item)
                db.upsert_site_state(
                    site.id,
                    etag=res.etag,
                    last_modified=res.last_modified,
                    last_page_hash=page_hash,
                    last_status="ok",
                    last_error=None,
                    seeded=True,
                )
                if to_insert or to_update:
                    db_changed = True

            if not is_first_run or site.notify_on_first_run:
                summary.new_count += sum(1 for e in events if e.event_type == "NEW")
                summary.updated_count += sum(1 for e in events if e.event_type == "UPDATED")
            all_events.extend(events)

            logger.info(
                "[%s] parsed=%d new=%d updated=%d first_run=%s",
                site.id,
                len(parsed),
                len(to_insert),
                len(to_update),
                is_first_run,
            )

        if db_changed and not dry_run:
            db.export_vacancies_markdown(settings.vacancies_md_path)

        summary.events = all_events
        if all_events and not dry_run and not seed_only:
            summary.telegram_sent = await send_telegram_events(all_events, settings)
            summary.email_sent = send_email_digest(all_events, settings)

        return summary
    finally:
        db.close()
