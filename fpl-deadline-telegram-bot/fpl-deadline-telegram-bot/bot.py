"""Always-on interactive FPL Deadline Reminder Telegram Bot.

Automatically schedules an exact reminder 2 hours before every Fantasy Premier
League Gameweek deadline, re-syncs every 6 hours to catch schedule changes,
and provides group commands:
  /deadline      - Show the next Gameweek deadline and countdown
  /status        - Show sync status and next scheduled reminder time
  /chatid        - Print this chat's ID (handy during setup)
  /testreminder  - Send a test reminder to the configured group
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes

from fpl_client import GameweekInfo, fetch_next_gameweek, format_countdown, format_reminder_message
from state import ReminderState

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("fpl_bot")

REMINDER_JOB_NAME = "fpl_deadline_reminder"
SYNC_INTERVAL_SECONDS = 6 * 60 * 60  # Re-check FPL API every 6 hours


def get_config() -> dict[str, object]:
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    thread_id_raw = os.getenv("TELEGRAM_THREAD_ID", "").strip()
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN is required in your environment or .env file.")
    return {
        "token": token,
        "chat_id": chat_id,
        "thread_id": int(thread_id_raw) if thread_id_raw else None,
        "remind_before_minutes": int(os.getenv("REMIND_BEFORE_MINUTES", "120")),
        "timezone": os.getenv("TIMEZONE", "Africa/Addis_Ababa"),
        "state": ReminderState(Path(os.getenv("STATE_FILE", "state.json"))),
    }


async def send_deadline_reminder_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """JobQueue callback that posts the 2-hour Gameweek reminder."""
    cfg = context.bot_data["config"]
    chat_id = cfg["chat_id"]
    if not chat_id:
        logger.warning("TELEGRAM_CHAT_ID is not set; skipping scheduled reminder.")
        return

    state: ReminderState = cfg["state"]
    gw: GameweekInfo | None = fetch_next_gameweek(include_fixtures=True)
    if gw is None:
        logger.info("No upcoming Gameweek found at send time.")
        return

    if state.has_sent(gw.event_id):
        logger.info("Reminder for %s already sent; skipping.", gw.name)
        return

    text = format_reminder_message(gw=gw, tz_name=cfg["timezone"])
    send_kwargs = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": ParseMode.HTML,
        "disable_web_page_preview": True,
    }
    if cfg["thread_id"] is not None:
        send_kwargs["message_thread_id"] = cfg["thread_id"]

    await context.bot.send_message(**send_kwargs)
    state.mark_sent(gw.event_id)
    logger.info("Sent 2-hour reminder for %s to chat %s.", gw.name, chat_id)

    # Schedule a re-sync shortly after the deadline so the next Gameweek is queued.
    post_deadline_delay = max(60.0, gw.seconds_until_deadline() + 300.0)
    context.job_queue.run_once(
        sync_next_deadline_job,
        when=post_deadline_delay,
        name="fpl_post_deadline_resync",
    )


async def sync_next_deadline_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Fetch the next FPL deadline and schedule (or reschedule) the 2-hour alert."""
    cfg = context.bot_data["config"]
    state: ReminderState = cfg["state"]
    remind_before_minutes: int = cfg["remind_before_minutes"]

    # Clear any previously scheduled reminder job before rescheduling.
    for existing in context.job_queue.get_jobs_by_name(REMINDER_JOB_NAME):
        existing.schedule_removal()

    try:
        gw = fetch_next_gameweek(include_fixtures=False)
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to fetch FPL schedule: %s", exc)
        return

    if gw is None:
        context.bot_data["next_gw"] = None
        context.bot_data["next_reminder_utc"] = None
        logger.info("No upcoming FPL Gameweeks found.")
        return

    context.bot_data["next_gw"] = gw
    now_utc = datetime.now(timezone.utc)
    remind_at_utc = gw.deadline_utc - timedelta(minutes=remind_before_minutes)

    if state.has_sent(gw.event_id):
        context.bot_data["next_reminder_utc"] = None
        logger.info("%s reminder already sent; waiting for next Gameweek.", gw.name)
        return

    if remind_at_utc <= now_utc:
        # We are already inside the 2-hour window before the deadline.
        delay = 5.0
        context.bot_data["next_reminder_utc"] = now_utc + timedelta(seconds=delay)
    else:
        delay = (remind_at_utc - now_utc).total_seconds()
        context.bot_data["next_reminder_utc"] = remind_at_utc

    context.job_queue.run_once(
        send_deadline_reminder_job,
        when=delay,
        name=REMINDER_JOB_NAME,
    )
    logger.info(
        "Scheduled reminder for %s at %s UTC (in %s).",
        gw.name,
        context.bot_data["next_reminder_utc"].strftime("%Y-%m-%d %H:%M"),
        format_countdown(delay),
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    await update.message.reply_html(
        "⚽ <b>FPL Deadline Reminder Bot is active!</b>\n\n"
        "Commands:\n"
        "• /deadline — Check the next Gameweek deadline\n"
        "• /status — Check next scheduled 2-hour reminder\n"
        "• /chatid — Show this group's Chat ID\n"
        "• /testreminder — Preview the reminder message"
    )


async def cmd_chatid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat:
        return
    chat = update.effective_chat
    thread_line = ""
    if update.message.message_thread_id:
        thread_line = f"\nTopic Thread ID: <code>{update.message.message_thread_id}</code>"
    await update.message.reply_html(
        f"Chat ID for <b>{chat.title or chat.id}</b>:\n"
        f"<code>{chat.id}</code>{thread_line}"
    )


async def cmd_deadline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    cfg = context.bot_data["config"]
    gw = fetch_next_gameweek(include_fixtures=True)
    if gw is None:
        await update.message.reply_text("No upcoming FPL Gameweek found right now.")
        return

    local_tz = ZoneInfo(cfg["timezone"])
    uk_tz = ZoneInfo("Europe/London")
    local_dt = gw.deadline_utc.astimezone(local_tz)
    uk_dt = gw.deadline_utc.astimezone(uk_tz)
    countdown = format_countdown(gw.seconds_until_deadline())

    lines = [
        f"📅 <b>Next Deadline: {gw.name}</b>",
        f"⏳ <b>Time left:</b> {countdown}",
        f"🕒 <b>Local:</b> {local_dt.strftime('%a, %d %b %Y • %H:%M')} {local_dt.tzname()}",
        f"🇬🇧 <b>UK:</b> {uk_dt.strftime('%a, %d %b • %H:%M')} {uk_dt.tzname()}",
    ]
    await update.message.reply_html("\n".join(lines))


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    cfg = context.bot_data["config"]
    local_tz = ZoneInfo(cfg["timezone"])
    next_gw: GameweekInfo | None = context.bot_data.get("next_gw")
    next_reminder_utc: datetime | None = context.bot_data.get("next_reminder_utc")
    state_summary = cfg["state"].summary()

    if next_gw and next_reminder_utc:
        rem_local = next_reminder_utc.astimezone(local_tz)
        sched_text = (
            f"{next_gw.name} reminder set for "
            f"<b>{rem_local.strftime('%a, %d %b %Y • %H:%M')} {rem_local.tzname()}</b>"
        )
    elif next_gw:
        sched_text = f"{next_gw.name} reminder already sent."
    else:
        sched_text = "No upcoming Gameweek scheduled."

    last_gw = state_summary.get("last_sent_gameweek") or "None yet"
    await update.message.reply_html(
        "🤖 <b>Bot Status</b>\n"
        f"• <b>Next Alert:</b> {sched_text}\n"
        f"• <b>Lead Time:</b> {cfg['remind_before_minutes']} minutes before deadline\n"
        f"• <b>Target Chat ID:</b> <code>{cfg['chat_id'] or 'Not set'}</code>\n"
        f"• <b>Last Sent GW:</b> {last_gw}"
    )


async def cmd_testreminder(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    cfg = context.bot_data["config"]
    gw = fetch_next_gameweek(include_fixtures=True)
    if gw is None:
        await update.message.reply_text("No upcoming FPL Gameweek found to preview.")
        return

    text = format_reminder_message(gw=gw, tz_name=cfg["timezone"], is_test=True)
    await update.message.reply_html(text, disable_web_page_preview=True)


def main() -> None:
    cfg = get_config()
    application = Application.builder().token(str(cfg["token"])).build()
    application.bot_data["config"] = cfg

    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("chatid", cmd_chatid))
    application.add_handler(CommandHandler("deadline", cmd_deadline))
    application.add_handler(CommandHandler("status", cmd_status))
    application.add_handler(CommandHandler("testreminder", cmd_testreminder))

    # Sync immediately on startup, then every 6 hours.
    application.job_queue.run_repeating(
        sync_next_deadline_job,
        interval=SYNC_INTERVAL_SECONDS,
        first=2,
        name="fpl_periodic_sync",
    )

    logger.info("FPL Deadline Reminder Bot started.")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
