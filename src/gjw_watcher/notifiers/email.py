"""Free Gmail SMTP email digest notifier."""

from __future__ import annotations

import html
import logging
import smtplib
from email.message import EmailMessage

from gjw_watcher.config import Settings
from gjw_watcher.parser import VacancyEvent

logger = logging.getLogger(__name__)


def build_email_bodies(events: list[VacancyEvent]) -> tuple[str, str]:
    """Build (plain_text, html_body) digest for a list of vacancy events."""
    plain_lines = [f"GJW_Watcher detected {len(events)} job update(s):\n"]
    html_rows: list[str] = []

    for ev in events:
        tag = "NEW" if ev.event_type == "NEW" else "UPDATED"
        plain_lines.append(f"[{tag}] {ev.site_name}: {ev.title}")
        if ev.date_text:
            plain_lines.append(f"  Date/Note: {ev.date_text}")
        plain_lines.append(f"  Link: {ev.url}\n")

        badge_color = "#16a34a" if ev.event_type == "NEW" else "#d97706"
        date_html = (
            f"<br><small style='color:#555;'>Date/Note: {html.escape(ev.date_text)}</small>"
            if ev.date_text
            else ""
        )
        html_rows.append(
            f"""
            <tr>
              <td style="padding:10px;border-bottom:1px solid #e5e7eb;vertical-align:top;">
                <span style="background:{badge_color};color:#fff;padding:2px 8px;border-radius:4px;font-size:12px;font-weight:bold;">{tag}</span>
              </td>
              <td style="padding:10px;border-bottom:1px solid #e5e7eb;">
                <strong>{html.escape(ev.site_name)}</strong><br>
                <a href="{html.escape(ev.url, quote=True)}" style="color:#1d4ed8;text-decoration:none;font-weight:600;">{html.escape(ev.title)}</a>
                {date_html}
              </td>
            </tr>
            """
        )

    html_body = f"""
    <html>
      <body style="font-family:Arial,sans-serif;color:#111827;">
        <h2 style="margin-bottom:8px;">Govt &amp; PSU Job Alert ({len(events)} update(s))</h2>
        <table style="width:100%;border-collapse:collapse;border:1px solid #e5e7eb;">
          {''.join(html_rows)}
        </table>
      </body>
    </html>
    """
    return "\n".join(plain_lines), html_body


def send_email_digest(events: list[VacancyEvent], settings: Settings) -> bool:
    """Send a single SMTP digest email for all events in this run."""
    if not settings.email_enabled or not events:
        return False
    if not settings.smtp_user or not settings.smtp_password:
        logger.warning("Email enabled but SMTP_USER or SMTP_PASSWORD is missing.")
        return False

    recipient = settings.email_to or settings.smtp_user
    plain_body, html_body = build_email_bodies(events)

    msg = EmailMessage()
    msg["Subject"] = f"[GJW_Watcher] {len(events)} Govt/PSU Job Update(s)"
    msg["From"] = settings.smtp_user
    msg["To"] = recipient
    msg.set_content(plain_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
        return True
    except Exception as exc:
        logger.error("Failed to send email digest: %s", exc)
        return False
