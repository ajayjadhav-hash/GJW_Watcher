"""HTML/RSS parsing, normalization, and NEW vs UPDATED diff engine."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urljoin

import feedparser
from bs4 import BeautifulSoup, Tag

from gjw_watcher.config import SiteConfig
from gjw_watcher.db import StoredVacancy

_WHITESPACE_RE = re.compile(r"\s+")

_NOISE_LINK_TITLES = {
    "home",
    "about",
    "about us",
    "contact",
    "contact us",
    "skip to main content",
    "skip to content",
    "privacy policy",
    "terms of use",
    "disclaimer",
    "sitemap",
    "login",
    "sign in",
    "register",
    "back",
    "top",
    "read more",
    "click here",
    "view all",
    "more",
    "english",
    "hindi",
    "हिन्दी",
}


@dataclass(slots=True)
class ParsedVacancy:
    item_key: str
    title: str
    url: str
    date_text: str
    content_hash: str


@dataclass(slots=True)
class VacancyEvent:
    event_type: Literal["NEW", "UPDATED"]
    site_id: str
    site_name: str
    title: str
    url: str
    date_text: str
    previous_title: str | None = None


def normalize_text(text: str) -> str:
    """Collapse whitespace and strip surrounding spaces."""
    return _WHITESPACE_RE.sub(" ", text or "").strip()


def sha256_text(text: str) -> str:
    """Return hex SHA-256 digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_valid_link(href: str, title: str) -> bool:
    if not href or not title:
        return False
    low_href = href.strip().lower()
    if low_href.startswith(("#", "javascript:", "mailto:", "tel:")):
        return False
    low_title = title.strip().lower()
    if len(low_title) < 4 or low_title in _NOISE_LINK_TITLES:
        return False
    return True


def _make_item_key(url: str, title: str) -> str:
    """Stable identifier preferring URL, falling back to normalized title."""
    base = url.strip() if url else normalize_text(title).lower()
    return sha256_text(base)[:24]


def _make_content_hash(title: str, url: str, date_text: str) -> str:
    payload = f"{normalize_text(title)}|{url.strip()}|{normalize_text(date_text)}"
    return sha256_text(payload)


def _select_container(soup: BeautifulSoup, selector: str | None) -> Tag:
    if selector:
        for part in [s.strip() for s in selector.split(",") if s.strip()]:
            found = soup.select_one(part)
            if found:
                return found
    return soup.body or soup


def _extract_from_rss(raw_text: str, site: SiteConfig) -> list[ParsedVacancy]:
    feed = feedparser.parse(raw_text)
    items: list[ParsedVacancy] = []
    seen: set[str] = set()
    for entry in feed.entries:
        title = normalize_text(getattr(entry, "title", ""))
        link = urljoin(site.url, getattr(entry, "link", "").strip())
        date_text = normalize_text(
            getattr(entry, "published", "") or getattr(entry, "updated", "")
        )
        if not title:
            continue
        key = _make_item_key(link, title)
        if key in seen:
            continue
        seen.add(key)
        items.append(
            ParsedVacancy(
                item_key=key,
                title=title,
                url=link,
                date_text=date_text,
                content_hash=_make_content_hash(title, link, date_text),
            )
        )
    return items


def parse_vacancies(raw_text: str, site: SiteConfig) -> tuple[str, list[ParsedVacancy]]:
    """Parse HTML or RSS into a normalized page hash and deduplicated vacancy items."""
    if site.mode == "rss":
        items = _extract_from_rss(raw_text, site)
        page_sig = "\n".join(f"{i.item_key}:{i.content_hash}" for i in items)
        return sha256_text(page_sig), items

    soup = BeautifulSoup(raw_text, "html.parser")
    # Remove scripts, styles, nav/footer noise before extraction
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    container = _select_container(soup, site.container_selector)
    items: list[ParsedVacancy] = []
    seen_keys: set[str] = set()

    if site.item_selector:
        rows = container.select(site.item_selector)
        for row in rows:
            link_el = (
                row.select_one(site.link_selector)
                if site.link_selector
                else row.find("a", href=True)
            )
            href = link_el.get("href", "").strip() if link_el else ""
            full_url = urljoin(site.url, href) if href else site.url

            if site.title_selector:
                title_el = row.select_one(site.title_selector)
                title = normalize_text(title_el.get_text(" ", strip=True)) if title_el else ""
            elif link_el:
                title = normalize_text(link_el.get_text(" ", strip=True))
            else:
                title = normalize_text(row.get_text(" ", strip=True))

            date_text = ""
            if site.date_selector:
                date_el = row.select_one(site.date_selector)
                date_text = normalize_text(date_el.get_text(" ", strip=True)) if date_el else ""

            if not _is_valid_link(href or full_url, title):
                continue

            key = _make_item_key(full_url, title)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            items.append(
                ParsedVacancy(
                    item_key=key,
                    title=title,
                    url=full_url,
                    date_text=date_text,
                    content_hash=_make_content_hash(title, full_url, date_text),
                )
            )

    # Generic fallback if no item_selector matched or none was configured
    if not items:
        for a in container.find_all("a", href=True):
            href = a.get("href", "").strip()
            title = normalize_text(a.get_text(" ", strip=True))
            if not _is_valid_link(href, title):
                continue
            full_url = urljoin(site.url, href)
            key = _make_item_key(full_url, title)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            items.append(
                ParsedVacancy(
                    item_key=key,
                    title=title,
                    url=full_url,
                    date_text="",
                    content_hash=_make_content_hash(title, full_url, ""),
                )
            )

    page_sig = "\n".join(f"{i.item_key}:{i.content_hash}" for i in items)
    return sha256_text(page_sig), items


def matches_keywords(title: str, site: SiteConfig) -> bool:
    """Return True if title passes include/exclude keyword filters."""
    low = title.lower()
    if site.keywords_include and not any(k.lower() in low for k in site.keywords_include):
        return False
    if site.keywords_exclude and any(k.lower() in low for k in site.keywords_exclude):
        return False
    return True


def diff_vacancies(
    site: SiteConfig,
    parsed: list[ParsedVacancy],
    stored: dict[str, StoredVacancy],
    *,
    is_first_run: bool,
) -> tuple[list[VacancyEvent], list[StoredVacancy], list[StoredVacancy]]:
    """
    Compare parsed items against stored DB records.

    Returns: (events_to_notify, to_insert, to_update)
    """
    events: list[VacancyEvent] = []
    to_insert: list[StoredVacancy] = []
    to_update: list[StoredVacancy] = []

    for item in parsed:
        existing = stored.get(item.item_key)
        candidate = StoredVacancy(
            site_id=site.id,
            item_key=item.item_key,
            title=item.title,
            url=item.url,
            date_text=item.date_text,
            content_hash=item.content_hash,
        )
        if existing is None:
            to_insert.append(candidate)
            if (not is_first_run or site.notify_on_first_run) and matches_keywords(item.title, site):
                events.append(
                    VacancyEvent(
                        event_type="NEW",
                        site_id=site.id,
                        site_name=site.name,
                        title=item.title,
                        url=item.url,
                        date_text=item.date_text,
                    )
                )
        elif existing.content_hash != item.content_hash:
            to_update.append(candidate)
            if matches_keywords(item.title, site):
                events.append(
                    VacancyEvent(
                        event_type="UPDATED",
                        site_id=site.id,
                        site_name=site.name,
                        title=item.title,
                        url=item.url,
                        date_text=item.date_text,
                        previous_title=existing.title,
                    )
                )

    return events, to_insert, to_update
