"""Command-line interface for GJW_Watcher."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from apscheduler.schedulers.blocking import BlockingScheduler

from gjw_watcher.config import Settings, SiteConfig, load_sites
from gjw_watcher.fetcher import fetch_site
from gjw_watcher.notifiers import send_email_digest, send_telegram_events
from gjw_watcher.parser import VacancyEvent, parse_vacancies
from gjw_watcher.runner import check_sites_once


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )


def _cmd_check_once(args: argparse.Namespace, settings: Settings) -> int:
    sites = load_sites(settings.sites_config)
    summary = asyncio.run(
        check_sites_once(
            settings,
            sites,
            dry_run=args.dry_run,
            seed_only=args.seed,
        )
    )
    print(
        f"Checked {summary.sites_checked} sites | "
        f"304={summary.sites_not_modified} | failed={summary.sites_failed} | "
        f"new={summary.new_count} | updated={summary.updated_count} | "
        f"telegram_sent={summary.telegram_sent} | email_sent={summary.email_sent}"
    )
    return 0


def _cmd_run(args: argparse.Namespace, settings: Settings) -> int:
    sites = load_sites(settings.sites_config)
    interval = max(30, args.interval)
    scheduler = BlockingScheduler()

    def _job() -> None:
        asyncio.run(check_sites_once(settings, sites))

    _job()
    scheduler.add_job(_job, "interval", seconds=interval, max_instances=1)
    print(f"Running GJW_Watcher every {interval}s across {len(sites)} sites. Press Ctrl+C to stop.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        print("Stopped.")
    return 0


def _cmd_test_notify(_args: argparse.Namespace, settings: Settings) -> int:
    sample = [
        VacancyEvent(
            event_type="NEW",
            site_id="test_portal",
            site_name="GJW_Watcher Test Portal",
            title="Test Recruitment Notification — Engineer / Officer 2026",
            url="https://upsc.gov.in/",
            date_text="Test Alert",
        )
    ]
    tg_count = asyncio.run(send_telegram_events(sample, settings))
    email_ok = send_email_digest(sample, settings)
    print(f"Telegram sent: {tg_count} | Email sent: {email_ok}")
    return 0


def _cmd_test_site(args: argparse.Namespace, settings: Settings) -> int:
    site = SiteConfig(
        id="preview",
        name="Preview",
        url=args.url,
        mode=args.mode,
        verify_ssl=not args.insecure,
        container_selector=args.container,
        item_selector=args.item,
    )
    res = asyncio.run(fetch_site(site, timeout=settings.request_timeout_seconds))
    if not res.ok:
        print(f"Fetch failed: {res.error}", file=sys.stderr)
        return 1
    _, items = parse_vacancies(res.text, site)
    print(f"Extracted {len(items)} items from {args.url}:")
    for idx, item in enumerate(items[:20], start=1):
        print(f"  {idx:2d}. {item.title} -> {item.url}")
    return 0


def _cmd_list_sites(_args: argparse.Namespace, settings: Settings) -> int:
    sites = load_sites(settings.sites_config)
    print(f"Enabled sites ({len(sites)}):")
    for s in sites:
        print(f"  - {s.id:<22} [{s.mode:<10}] {s.name} ({s.url})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gjw-watcher",
        description="Zero-cost Government & PSU job posting monitor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check-once", help="Check all enabled sites once and exit.")
    p_check.add_argument("--dry-run", action="store_true", help="Do not write DB or send alerts.")
    p_check.add_argument("--seed", action="store_true", help="Seed DB without sending alerts.")

    p_run = sub.add_parser("run", help="Run continuous scheduled polling (for PC / VM).")
    p_run.add_argument("--interval", type=int, default=60, help="Polling interval in seconds.")

    sub.add_parser("test-notify", help="Send a test alert to Telegram and Email.")
    sub.add_parser("list-sites", help="List all enabled sites in config/sites.yaml.")

    p_test_site = sub.add_parser("test-site", help="Preview extracted links from any URL.")
    p_test_site.add_argument("url", help="Target URL to inspect.")
    p_test_site.add_argument("--mode", choices=["http", "playwright", "rss"], default="http")
    p_test_site.add_argument("--insecure", action="store_true", help="Disable SSL verification.")
    p_test_site.add_argument("--container", default=None, help="Optional container CSS selector.")
    p_test_site.add_argument("--item", default=None, help="Optional item CSS selector.")

    return parser


def main(argv: list[str] | None = None) -> int:
    settings = Settings()
    _configure_logging(settings.log_level)
    parser = build_parser()
    args = parser.parse_args(argv)

    handlers = {
        "check-once": _cmd_check_once,
        "run": _cmd_run,
        "test-notify": _cmd_test_notify,
        "test-site": _cmd_test_site,
        "list-sites": _cmd_list_sites,
    }
    return handlers[args.command](args, settings)


if __name__ == "__main__":
    raise SystemExit(main())
