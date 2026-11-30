"""Offline unit tests for parsing, diffing, DB persistence, and formatting."""

from __future__ import annotations

from pathlib import Path

from gjw_watcher.config import SiteConfig, load_sites
from gjw_watcher.db import WatcherDB
from gjw_watcher.notifiers.email import build_email_bodies
from gjw_watcher.notifiers.telegram import format_telegram_message
from gjw_watcher.parser import diff_vacancies, parse_vacancies

SAMPLE_HTML_V1 = """
<html>
  <body>
    <nav><a href="/">Home</a><a href="/contact">Contact Us</a></nav>
    <main>
      <table class="jobs">
        <tbody>
          <tr>
            <td><a href="/advt/01-2026.pdf">Recruitment of Graduate Engineer Trainee (GATE 2026)</a></td>
            <td class="date">Last Date: 15-12-2026</td>
          </tr>
          <tr>
            <td><a href="/advt/02-2026.pdf">Scientist/Engineer 'SC' Electronics</a></td>
            <td class="date">Last Date: 20-12-2026</td>
          </tr>
        </tbody>
      </table>
    </main>
  </body>
</html>
"""

SAMPLE_HTML_V2 = """
<html>
  <body>
    <nav><a href="/">Home</a></nav>
    <main>
      <table class="jobs">
        <tbody>
          <tr>
            <td><a href="/advt/01-2026.pdf">Recruitment of Graduate Engineer Trainee (GATE 2026) - Last Date Extended</a></td>
            <td class="date">Last Date: 31-12-2026</td>
          </tr>
          <tr>
            <td><a href="/advt/02-2026.pdf">Scientist/Engineer 'SC' Electronics</a></td>
            <td class="date">Last Date: 20-12-2026</td>
          </tr>
          <tr>
            <td><a href="/advt/03-2026.pdf">Management Trainee (HR & Finance) Notification</a></td>
            <td class="date">Last Date: 10-01-2027</td>
          </tr>
        </tbody>
      </table>
    </main>
  </body>
</html>
"""


def test_parse_and_diff_new_and_updated(tmp_path: Path) -> None:
    site = SiteConfig(
        id="test_psu",
        name="Test PSU",
        url="https://example.gov.in/careers",
        container_selector="main",
        item_selector="tbody tr",
        date_selector=".date",
    )
    db = WatcherDB(tmp_path / "test.db")

    # First run: seeds DB, emits 0 notifications
    hash1, items1 = parse_vacancies(SAMPLE_HTML_V1, site)
    assert len(items1) == 2
    events1, ins1, upd1 = diff_vacancies(site, items1, db.get_vacancies_map(site.id), is_first_run=True)
    assert events1 == []
    assert len(ins1) == 2
    assert upd1 == []
    for item in ins1:
        db.insert_vacancy(item)
    db.upsert_site_state(site.id, last_page_hash=hash1, seeded=True)

    # Second run: 1 updated (date extended), 1 unchanged, 1 brand new
    hash2, items2 = parse_vacancies(SAMPLE_HTML_V2, site)
    assert hash2 != hash1
    assert len(items2) == 3

    events2, ins2, upd2 = diff_vacancies(site, items2, db.get_vacancies_map(site.id), is_first_run=False)
    assert len(ins2) == 1
    assert len(upd2) == 1
    assert len(events2) == 2

    types = {e.event_type: e for e in events2}
    assert "NEW" in types
    assert "Management Trainee" in types["NEW"].title
    assert "UPDATED" in types
    assert "Last Date Extended" in types["UPDATED"].title

    # Telegram & Email formatting sanity check
    tg_msg = format_telegram_message(events2[0])
    assert "<b>" in tg_msg and "https://example.gov.in/advt/" in tg_msg

    plain, html_body = build_email_bodies(events2)
    assert "NEW" in plain and "UPDATED" in plain
    assert "Test PSU" in html_body

    # Markdown export sanity check
    md_path = tmp_path / "VACANCIES.md"
    for item in ins2:
        db.insert_vacancy(item)
    for item in upd2:
        db.update_vacancy(item)
    db.export_vacancies_markdown(md_path)
    assert "Management Trainee" in md_path.read_text(encoding="utf-8")
    db.close()


def test_sites_yaml_loads_cleanly() -> None:
    sites = load_sites(Path("config/sites.yaml"))
    assert len(sites) >= 100
    assert len({s.id for s in sites}) == len(sites)
    assert all(s.url.startswith("https://") for s in sites)
