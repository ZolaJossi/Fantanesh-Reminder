# FPL Deadline Reminder Telegram Bot

Automatically reminds your Fantasy Premier League Telegram group to set their squads **2 hours before every Gameweek deadline**, pulling live deadlines and opening fixtures directly from the official FPL API (`fantasy.premierleague.com`).

## What's Inside

- `fpl_client.py` — Official FPL API client & HTML reminder formatter (shows local time + UK time, countdown, pre-deadline checklist, and opening fixtures).
- `state.py` — Tracks sent Gameweeks in `state.json` so restarts or repeated checks never double-post.
- `remind_once.py` + `.github/workflows/fpl_reminder.yml` — **Free, zero-server mode** (standard library only, runs on GitHub Actions every 15 minutes).
- `bot.py` + `Dockerfile` — **Always-on interactive bot mode** with exact-minute scheduling plus `/deadline`, `/status`, `/chatid`, and `/testreminder` commands.
- `tests/test_fpl_bot.py` — Unit tests verifying deadline parsing, 2-hour window logic, duplicate protection, and message formatting.

---

## Step 1: Create Your Telegram Bot

1. Open Telegram and message **@BotFather**.
2. Send `/newbot`, choose a name (e.g. `FPL Deadline Reminder`) and username (ending in `bot`).
3. Copy the **Bot Token** BotFather gives you.
4. Add the new bot to your FPL Telegram group.

## Step 2: Get Your Group's Chat ID

Pick whichever method is easiest:

- **Method A (No code needed):**
  1. Send any message in your FPL Telegram group (e.g. `hello`).
  2. Open `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates` in a browser.
  3. Find `"chat":{"id":-100...}` — that negative number is your `TELEGRAM_CHAT_ID`.
- **Method B (Using `bot.py`):**
  1. Run `python bot.py` with just `TELEGRAM_BOT_TOKEN` set.
  2. Type `/chatid` inside your FPL group and copy the ID it replies with.

*(If your group uses Telegram Forum Topics and you want reminders posted to a specific topic, also grab the `message_thread_id` and set `TELEGRAM_THREAD_ID`.)*

---

## Step 3: Deploy (Choose One)

### Option A: Free Serverless Deployment via GitHub Actions (Recommended)

No VPS or credit card required.

1. Push this folder to a **private GitHub repository**.
2. Go to **Settings → Secrets and variables → Actions → Secrets** and add:
   - `TELEGRAM_BOT_TOKEN` — your BotFather token
   - `TELEGRAM_CHAT_ID` — your group chat ID (e.g. `-1001234567890`)
   - *(Optional)* `TELEGRAM_THREAD_ID` — topic ID if using a forum group
3. *(Optional)* Under **Settings → Secrets and variables → Actions → Variables**, set `TIMEZONE` (defaults to `Africa/Addis_Ababa`) or `REMIND_BEFORE_MINUTES` (defaults to `120`).
4. Go to **Settings → Actions → General → Workflow permissions** and enable **Read and write permissions** (so the workflow can save `state.json` after sending a reminder).
5. Test it right away: go to **Actions → FPL Deadline Telegram Reminder → Run workflow**, check **force**, and click **Run workflow**.

### Option B: Always-On Interactive Bot (VPS, Render, Railway, or Local)

Gives you exact-to-the-second scheduling plus `/deadline`, `/status`, `/chatid`, and `/testreminder` in the group.

```bash
python -m venv .venv
source .venv/bin/activate   # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID
python bot.py
```

Or run with Docker:

```bash
docker build -t fpl-reminder-bot .
docker run -d --restart unless-stopped --env-file .env -v $(pwd)/state.json:/app/state.json fpl-reminder-bot
```

---

## Running Tests Locally

```bash
python -m unittest discover -s tests -v
```

You can also preview a live reminder without posting to Telegram:

```bash
python remind_once.py --force --dry-run
```
