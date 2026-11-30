"""SQLite persistence layer for GJW_Watcher."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


@dataclass(slots=True)
class SiteState:
    site_id: str
    etag: str | None
    last_modified: str | None
    last_page_hash: str | None
    seeded: bool


@dataclass(slots=True)
class StoredVacancy:
    site_id: str
    item_key: str
    title: str
    url: str
    date_text: str
    content_hash: str


class WatcherDB:
    """Thin, deterministic SQLite wrapper for site state and vacancy tracking."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sites_state (
                site_id TEXT PRIMARY KEY,
                etag TEXT,
                last_modified TEXT,
                last_page_hash TEXT,
                last_checked_at TEXT,
                last_status TEXT,
                last_error TEXT,
                seeded INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS vacancies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                site_id TEXT NOT NULL,
                item_key TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                date_text TEXT NOT NULL DEFAULT '',
                content_hash TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_updated_at TEXT NOT NULL,
                update_count INTEGER NOT NULL DEFAULT 0,
                UNIQUE(site_id, item_key)
            );

            CREATE INDEX IF NOT EXISTS idx_vacancies_site_updated
                ON vacancies(site_id, last_updated_at DESC);
            """
        )
        self.conn.commit()

    def get_site_state(self, site_id: str) -> SiteState | None:
        row = self.conn.execute(
            "SELECT site_id, etag, last_modified, last_page_hash, seeded "
            "FROM sites_state WHERE site_id = ?",
            (site_id,),
        ).fetchone()
        if not row:
            return None
        return SiteState(
            site_id=row["site_id"],
            etag=row["etag"],
            last_modified=row["last_modified"],
            last_page_hash=row["last_page_hash"],
            seeded=bool(row["seeded"]),
        )

    def upsert_site_state(
        self,
        site_id: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        last_page_hash: str | None = None,
        last_status: str = "ok",
        last_error: str | None = None,
        seeded: bool | None = None,
    ) -> None:
        now = utc_now_iso()
        existing = self.get_site_state(site_id)
        final_seeded = int(seeded if seeded is not None else (existing.seeded if existing else False))
        self.conn.execute(
            """
            INSERT INTO sites_state (
                site_id, etag, last_modified, last_page_hash,
                last_checked_at, last_status, last_error, seeded
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(site_id) DO UPDATE SET
                etag = COALESCE(excluded.etag, sites_state.etag),
                last_modified = COALESCE(excluded.last_modified, sites_state.last_modified),
                last_page_hash = COALESCE(excluded.last_page_hash, sites_state.last_page_hash),
                last_checked_at = excluded.last_checked_at,
                last_status = excluded.last_status,
                last_error = excluded.last_error,
                seeded = excluded.seeded
            """,
            (site_id, etag, last_modified, last_page_hash, now, last_status, last_error, final_seeded),
        )
        self.conn.commit()

    def get_vacancies_map(self, site_id: str) -> dict[str, StoredVacancy]:
        rows = self.conn.execute(
            "SELECT site_id, item_key, title, url, date_text, content_hash "
            "FROM vacancies WHERE site_id = ?",
            (site_id,),
        ).fetchall()
        return {
            r["item_key"]: StoredVacancy(
                site_id=r["site_id"],
                item_key=r["item_key"],
                title=r["title"],
                url=r["url"],
                date_text=r["date_text"],
                content_hash=r["content_hash"],
            )
            for r in rows
        }

    def insert_vacancy(self, v: StoredVacancy) -> None:
        now = utc_now_iso()
        self.conn.execute(
            """
            INSERT INTO vacancies (
                site_id, item_key, title, url, date_text,
                content_hash, first_seen_at, last_updated_at, update_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            ON CONFLICT(site_id, item_key) DO NOTHING
            """,
            (v.site_id, v.item_key, v.title, v.url, v.date_text, v.content_hash, now, now),
        )
        self.conn.commit()

    def update_vacancy(self, v: StoredVacancy) -> None:
        now = utc_now_iso()
        self.conn.execute(
            """
            UPDATE vacancies
            SET title = ?, url = ?, date_text = ?, content_hash = ?,
                last_updated_at = ?, update_count = update_count + 1
            WHERE site_id = ? AND item_key = ?
            """,
            (v.title, v.url, v.date_text, v.content_hash, now, v.site_id, v.item_key),
        )
        self.conn.commit()

    def export_vacancies_markdown(self, md_path: Path, limit: int = 150) -> None:
        """Write a human-readable Markdown table of latest vacancies for GitHub browsing."""
        md_path.parent.mkdir(parents=True, exist_ok=True)
        rows = self.conn.execute(
            """
            SELECT site_id, title, url, date_text, last_updated_at, update_count
            FROM vacancies
            ORDER BY last_updated_at DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        lines = [
            "# Latest Tracked Government & PSU Vacancies",
            "",
            f"_Last updated: {utc_now_iso()} | Showing latest {len(rows)} entries._",
            "",
            "| Portal | Title | Date / Note | Status | Last Seen |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for r in rows:
            safe_title = r["title"].replace("|", "/").replace("\n", " ").strip()
            safe_date = (r["date_text"] or "-").replace("|", "/").strip()
            status = f"Updated ({r['update_count']}x)" if r["update_count"] > 0 else "New"
            link_md = f"[{safe_title}]({r['url']})" if r["url"] else safe_title
            lines.append(
                f"| `{r['site_id']}` | {link_md} | {safe_date} | {status} | {r['last_updated_at']} |"
            )

        md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def close(self) -> None:
        self.conn.close()
