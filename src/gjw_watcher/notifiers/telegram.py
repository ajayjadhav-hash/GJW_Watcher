"""Free Telegram Bot API notifier."""

from __future__ import annotations

import asyncio
import html
import logging

import httpx

from gjw_watcher.config import Settings
from gjw_watcher.parser import VacancyEvent

logger = logging.getLogger(__name__)


def format_telegram_message(event: VacancyEvent) -> str:
    """Format a single vacancy event into safe Telegram HTML."""
    badge = "🆕 <b>NEW VACANCY</b>" if event.event_type == "NEW" else "🔄 <b>VACANCY UPDATED</b>"
    site_name = html.escape(event.site_name)
    title = html.escape(event.title)
    url = html.escape(event.url, quote=True)

    lines = [
        badge,
        f"🏛 <b>Portal:</b> {site_name}",
        f"📌 <b>Title:</b> {title}",
    ]
    if event.previous_title and event.previous_title != event.title:
        lines.append(f"↩️ <b>Previous:</b> {html.escape(event.previous_title)}")
    if event.date_text:
        lines.append(f"📅 <b>Date/Note:</b> {html.escape(event.date_text)}")
    if event.url:
        lines.append(f'🔗 <a href="{url}">Open Official Notice</a>')

    text = "\n".join(lines)
    return text[:4000]


async def send_telegram_events(events: list[VacancyEvent], settings: Settings) -> int:
    """Send Telegram alerts for all events. Returns count of successfully sent messages."""
    if not settings.telegram_enabled or not events:
        return 0
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        logger.warning("Telegram enabled but TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is missing.")
        return 0

    api_url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    sent = 0
    async with httpx.AsyncClient(timeout=15) as client:
        for ev in events:
            payload = {
                "chat_id": settings.telegram_chat_id,
                "text": format_telegram_message(ev),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
            try:
                resp = await client.post(api_url, json=payload)
                if resp.status_code == 429:
                    retry_after = resp.json().get("parameters", {}).get("retry_after", 3)
                    await asyncio.sleep(float(retry_after))
                    resp = await client.post(api_url, json=payload)
                resp.raise_for_status()
                sent += 1
            except Exception as exc:
                logger.error("Failed to send Telegram alert for '%s': %s", ev.title, exc)
            await asyncio.sleep(0.1)

    return sent
