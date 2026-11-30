"""Async HTTP and optional Playwright fetcher with ETag/Last-Modified support."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import httpx

from gjw_watcher.config import SiteConfig

logger = logging.getLogger(__name__)

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass(slots=True)
class FetchResult:
    site_id: str
    ok: bool
    not_modified: bool = False
    text: str = ""
    etag: str | None = None
    last_modified: str | None = None
    error: str | None = None


async def _fetch_http(
    site: SiteConfig,
    *,
    etag: str | None,
    last_modified: str | None,
    timeout: int,
) -> FetchResult:
    headers = dict(_DEFAULT_HEADERS)
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    last_err: str | None = None
    for attempt in range(1, 3):
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                follow_redirects=True,
                verify=site.verify_ssl,
                headers=headers,
            ) as client:
                resp = await client.get(site.url)

            if resp.status_code == 304:
                return FetchResult(
                    site_id=site.id,
                    ok=True,
                    not_modified=True,
                    etag=etag,
                    last_modified=last_modified,
                )

            resp.raise_for_status()
            return FetchResult(
                site_id=site.id,
                ok=True,
                text=resp.text,
                etag=resp.headers.get("ETag"),
                last_modified=resp.headers.get("Last-Modified"),
            )
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < 2:
                await asyncio.sleep(1.0 * attempt)

    return FetchResult(site_id=site.id, ok=False, error=last_err)


async def _fetch_playwright(site: SiteConfig, *, timeout: int) -> FetchResult:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.warning(
            "Playwright not installed; falling back to HTTP for site '%s'", site.id
        )
        return await _fetch_http(site, etag=None, last_modified=None, timeout=timeout)

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                ignore_https_errors=not site.verify_ssl,
                user_agent=_DEFAULT_HEADERS["User-Agent"],
            )
            page = await context.new_page()
            await page.goto(site.url, wait_until="networkidle", timeout=timeout * 1000)
            html = await page.content()
            await browser.close()
        return FetchResult(site_id=site.id, ok=True, text=html)
    except Exception as exc:
        return FetchResult(
            site_id=site.id,
            ok=False,
            error=f"Playwright {type(exc).__name__}: {exc}",
        )


async def fetch_site(
    site: SiteConfig,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    timeout: int = 25,
) -> FetchResult:
    """Fetch a single site using HTTP or Playwright depending on site.mode."""
    if site.mode == "playwright":
        return await _fetch_playwright(site, timeout=timeout)
    return await _fetch_http(
        site,
        etag=etag,
        last_modified=last_modified,
        timeout=timeout,
    )
