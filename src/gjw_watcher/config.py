"""Configuration models and YAML/env loaders for GJW_Watcher."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram
    telegram_enabled: bool = True
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Email (Gmail SMTP)
    email_enabled: bool = False
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_to: str = ""

    # Storage & Config
    db_path: Path = Path("data/gjw_watcher.db")
    vacancies_md_path: Path = Path("data/VACANCIES.md")
    sites_config: Path = Path("config/sites.yaml")

    # Fetcher tuning
    request_timeout_seconds: int = 25
    max_concurrent_fetches: int = 12
    log_level: str = "INFO"


class SiteConfig(BaseModel):
    """Configuration for a single Government or PSU recruitment portal."""

    id: str = Field(..., min_length=1, description="Unique slug identifier")
    name: str = Field(..., min_length=1, description="Human-readable portal name")
    url: str = Field(..., min_length=1, description="Target URL to monitor")
    enabled: bool = True
    mode: Literal["http", "playwright", "rss"] = "http"
    verify_ssl: bool = True
    interval_seconds: int = 300

    # CSS selectors (optional — falls back to smart generic link extraction)
    container_selector: str | None = None
    item_selector: str | None = None
    title_selector: str | None = None
    link_selector: str | None = None
    date_selector: str | None = None

    # Optional keyword filtering (empty = alert on all postings)
    keywords_include: list[str] = Field(default_factory=list)
    keywords_exclude: list[str] = Field(default_factory=list)

    # Set true only if you want alerts on the very first scrape of this site
    notify_on_first_run: bool = False


def load_sites(config_path: Path) -> list[SiteConfig]:
    """Load and validate enabled sites from a YAML configuration file."""
    if not config_path.exists():
        raise FileNotFoundError(f"Sites config not found: {config_path}")

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    raw_sites = raw.get("sites", [])
    sites = [SiteConfig.model_validate(item) for item in raw_sites]
    return [s for s in sites if s.enabled]
