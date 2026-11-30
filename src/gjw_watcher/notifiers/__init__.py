"""Notification dispatchers for GJW_Watcher."""

from gjw_watcher.notifiers.email import send_email_digest
from gjw_watcher.notifiers.telegram import send_telegram_events

__all__ = ["send_telegram_events", "send_email_digest"]
