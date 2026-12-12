"""One-shot FPL deadline checker for GitHub Actions or cron.

Uses only the Python standard library (zero pip dependencies).
Checks whether the next FPL Gameweek deadline is within the configured
reminder window (default: 2 hours before deadline) and sends a Telegram
message to the configured group chat if it has not already been sent.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from fpl_client import GameweekInfo, fetch_next_gameweek, format_reminder_message
from state import ReminderState


def should_send_reminder(
    gw: GameweekInfo,
    state: ReminderState,
    remind_before_minutes: int = 120,
    window_buffer_minutes: int = 10,
    now_utc: datetime | None = None,
    force: bool = False,
) -> tuple[bool, str]:
    """Decide whether a reminder should be dispatched right now."""
    remaining_minutes = gw.seconds_until_deadline(now_utc) / 60.0

    if remaining_minutes <= 0:
        return False, f"{gw.name} deadline has already passed."

    if force:
        return True, f"Force flag enabled for {gw.name}."

    if state.has_sent(gw.event_id):
        return False, f"Reminder for {gw.name} (GW {gw.event_id}) was already sent."

    upper_bound = remind_before_minutes + window_buffer_minutes
    if remaining_minutes <= upper_bound:
        return (
            True,
            f"{gw.name} is {remaining_minutes:.1f} min away (threshold: <= {upper_bound} min).",
        )

    return (
        False,
        f"{gw.name} is {remaining_minutes:.1f} min away; waiting until <= {upper_bound} min.",
    )


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    html_text: str,
    message_thread_id: str | None = None,
    timeout: int = 20,
) -> dict:
    """Send an HTML message via the Telegram Bot API using urllib."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": html_text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if message_thread_id:
        payload["message_thread_id"] = int(message_thread_id)

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))
        if not body.get("ok"):
            raise RuntimeError(f"Telegram API error: {body}")
        return body


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check next FPL Gameweek deadline and send a Telegram group reminder."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the formatted message instead of sending it to Telegram.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Send immediately even if outside the 2-hour window or already sent.",
    )
    parser.add_argument(
        "--state-file",
        default=os.getenv("STATE_FILE", "state.json"),
        help="Path to the JSON state file tracking sent Gameweeks.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    remind_before = int(os.getenv("REMIND_BEFORE_MINUTES", "120"))
    window_buffer = int(os.getenv("WINDOW_BUFFER_MINUTES", "10"))
    tz_name = os.getenv("TIMEZONE", "Africa/Addis_Ababa")
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    thread_id = os.getenv("TELEGRAM_THREAD_ID", "").strip() or None

    now_utc = datetime.now(timezone.utc)
    gw = fetch_next_gameweek(include_fixtures=True, now_utc=now_utc)
    if gw is None:
        print("No upcoming FPL Gameweek found (season may have ended).")
        return 0

    state = ReminderState(Path(args.state_file))
    should_send, reason = should_send_reminder(
        gw=gw,
        state=state,
        remind_before_minutes=remind_before,
        window_buffer_minutes=window_buffer,
        now_utc=now_utc,
        force=args.force,
    )
    print(reason)

    if not should_send:
        return 0

    message = format_reminder_message(
        gw=gw,
        tz_name=tz_name,
        now_utc=now_utc,
        is_test=args.force,
    )

    if args.dry_run:
        print("\n--- DRY RUN MESSAGE ---")
        print(message)
        print("-----------------------")
        return 0

    if not bot_token or not chat_id:
        print(
            "Error: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set.",
            file=sys.stderr,
        )
        return 1

    try:
        send_telegram_message(
            bot_token=bot_token,
            chat_id=chat_id,
            html_text=message,
            message_thread_id=thread_id,
        )
    except (urllib.error.URLError, RuntimeError, ValueError) as exc:
        print(f"Failed to send Telegram reminder: {exc}", file=sys.stderr)
        return 1

    if not args.force:
        state.mark_sent(gw.event_id, sent_at=now_utc)
        print(f"Sent reminder for {gw.name} and updated {args.state_file}.")
    else:
        print(f"Sent forced test reminder for {gw.name} (state not modified).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
