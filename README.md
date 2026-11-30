# GJW_Watcher — Zero-Cost Government & PSU Job Monitor

A **100% free** automated watcher that monitors Government & PSU recruitment websites in parallel, detects **new vacancies** and **updates/corrigendums**, logs them to `data/VACANCIES.md`, and sends instant alerts via **Telegram** and **Email**.

Designed to run **purely on GitHub Actions (\$0, unlimited minutes on a public repo)** — or locally / on an Oracle Cloud Always Free VM for 1-minute polling.

---

## Quick Start (Pure GitHub Repo — \$0)

### 1. Create a Telegram Bot (Free, 2 mins)
1. Message **[@BotFather](https://t.me/BotFather)** on Telegram → send `/newbot` → copy your **Bot Token**.
2. Send any message to your new bot, then visit:
   `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates`
   Copy your `chat.id` number.

### 2. Optional: Setup Gmail Alerts (Free, 2 mins)
1. Turn on **2-Step Verification** on your Google Account.
2. Go to **Google Account → Security → App Passwords** and create a password for `GJW_Watcher`.

### 3. Push to GitHub & Add Secrets
1. Push this repository to a **public** GitHub repository (public repos get unlimited free GitHub Actions minutes).
2. Go to **Settings → Secrets and variables → Actions → Repository secrets** and add:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - *(Optional for email)* `SMTP_USER` (your Gmail), `SMTP_PASSWORD` (16-char App Password), `EMAIL_TO`
3. *(Optional)* Under **Variables**, set `EMAIL_ENABLED` to `true` if you want email digests too.
4. Go to **Actions → Watch Govt & PSU Jobs → Run workflow** once to seed the initial database!
   - The first run records existing vacancies without spamming you; every subsequent run alerts you on **new** or **updated** postings and updates [data/VACANCIES.md](data/VACANCIES.md).

---

## Adding More Govt / PSU Sites
Edit [`config/sites.yaml`](config/sites.yaml) directly on GitHub to add up to 100+ portals.
You can test any URL locally before adding it:
```bash
pip install -e .
gjw-watcher test-site "https://www.isro.gov.in/Careers.html"
```

## Local / 1-Minute Mode
```bash
cp .env.example .env   # fill in your tokens
pip install -e ".[dev]"
gjw-watcher check-once --seed   # seed initial state
gjw-watcher test-notify         # verify Telegram/Email
gjw-watcher run --interval 60   # poll every 60 seconds
```
