"""Official Fantasy Premier League API client and reminder message formatter.

Uses only the Python standard library so it works in both always-on bots
and zero-dependency serverless/cron runners.
"""

from __future__ import annotations

import html
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

FPL_BOOTSTRAP_URL = "https://fantasy.premierleague.com/api/bootstrap-static/"
FPL_FIXTURES_URL = "https://fantasy.premierleague.com/api/fixtures/?event={event_id}"
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; FPLDeadlineReminderBot/1.0; "
        "+https://fantasy.premierleague.com/)"
    ),
    "Accept": "application/json",
}


@dataclass(frozen=True)
class FixtureSummary:
    home_team: str
    away_team: str
    kickoff_utc: datetime | None


@dataclass(frozen=True)
class GameweekInfo:
    event_id: int
    name: str
    deadline_utc: datetime
    is_next: bool
    finished: bool
    opening_fixtures: tuple[FixtureSummary, ...] = ()

    def seconds_until_deadline(self, now_utc: datetime | None = None) -> float:
        now = now_utc or datetime.now(timezone.utc)
        return (self.deadline_utc - now).total_seconds()


def _fetch_json(url: str, timeout: int = 20) -> Any:
    request = urllib.request.Request(url, headers=DEFAULT_HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _parse_iso_utc(timestamp: str) -> datetime:
    cleaned = timestamp.replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def extract_next_gameweek(
    bootstrap_data: dict[str, Any],
    now_utc: datetime | None = None,
) -> GameweekInfo | None:
    """Return the next upcoming Gameweek from FPL bootstrap-static payload."""
    now = now_utc or datetime.now(timezone.utc)
    events = bootstrap_data.get("events", [])
    if not events:
        return None

    # Prefer the event flagged as is_next whose deadline has not passed.
    candidates: list[GameweekInfo] = []
    for event in events:
        deadline_raw = event.get("deadline_time")
        if not deadline_raw:
            continue
        deadline_utc = _parse_iso_utc(deadline_raw)
        gw = GameweekInfo(
            event_id=int(event["id"]),
            name=str(event.get("name") or f"Gameweek {event['id']}"),
            deadline_utc=deadline_utc,
            is_next=bool(event.get("is_next", False)),
            finished=bool(event.get("finished", False)),
        )
        if gw.deadline_utc > now and not gw.finished:
            candidates.append(gw)

    if not candidates:
        return None

    flagged_next = [gw for gw in candidates if gw.is_next]
    if flagged_next:
        return min(flagged_next, key=lambda gw: gw.deadline_utc)
    return min(candidates, key=lambda gw: gw.deadline_utc)


def extract_opening_fixtures(
    fixtures_data: list[dict[str, Any]],
    teams_by_id: dict[int, str],
    limit: int = 3,
) -> tuple[FixtureSummary, ...]:
    """Return up to `limit` earliest fixtures for the Gameweek."""
    parsed: list[FixtureSummary] = []
    for fixture in fixtures_data:
        kickoff_raw = fixture.get("kickoff_time")
        kickoff_utc = _parse_iso_utc(kickoff_raw) if kickoff_raw else None
        home = teams_by_id.get(int(fixture.get("team_h", -1)), "TBA")
        away = teams_by_id.get(int(fixture.get("team_a", -1)), "TBA")
        parsed.append(FixtureSummary(home_team=home, away_team=away, kickoff_utc=kickoff_utc))

    parsed.sort(key=lambda item: item.kickoff_utc or datetime.max.replace(tzinfo=timezone.utc))
    return tuple(parsed[:limit])


def fetch_next_gameweek(
    include_fixtures: bool = True,
    now_utc: datetime | None = None,
    timeout: int = 20,
) -> GameweekInfo | None:
    """Fetch the next upcoming Gameweek (and optional opening fixtures) from FPL."""
    bootstrap = _fetch_json(FPL_BOOTSTRAP_URL, timeout=timeout)
    gw = extract_next_gameweek(bootstrap, now_utc=now_utc)
    if gw is None or not include_fixtures:
        return gw

    teams_by_id = {
        int(team["id"]): str(team.get("short_name") or team.get("name") or "TBA")
        for team in bootstrap.get("teams", [])
    }

    try:
        fixtures_raw = _fetch_json(
            FPL_FIXTURES_URL.format(event_id=gw.event_id),
            timeout=timeout,
        )
        opening = extract_opening_fixtures(fixtures_raw, teams_by_id, limit=3)
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        opening = ()

    return GameweekInfo(
        event_id=gw.event_id,
        name=gw.name,
        deadline_utc=gw.deadline_utc,
        is_next=gw.is_next,
        finished=gw.finished,
        opening_fixtures=opening,
    )


def format_countdown(seconds: float) -> str:
    """Format a positive duration in seconds into a human-readable countdown."""
    total_minutes = max(0, int(round(seconds / 60)))
    days, rem_minutes = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(rem_minutes, 60)

    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")
    return " ".join(parts)


def format_reminder_message(
    gw: GameweekInfo,
    tz_name: str = "Africa/Addis_Ababa",
    now_utc: datetime | None = None,
    is_test: bool = False,
) -> str:
    """Build an HTML-formatted Telegram reminder message."""
    local_tz = ZoneInfo(tz_name)
    uk_tz = ZoneInfo("Europe/London")

    local_dt = gw.deadline_utc.astimezone(local_tz)
    uk_dt = gw.deadline_utc.astimezone(uk_tz)
    local_tz_label = local_dt.tzname() or tz_name
    uk_tz_label = uk_dt.tzname() or "UK"

    remaining_secs = gw.seconds_until_deadline(now_utc)
    countdown_str = format_countdown(remaining_secs)

    prefix = "🧪 <b>[TEST]</b> " if is_test else ""
    safe_gw_name = html.escape(gw.name)

    lines = [
        f"{prefix}⏰ <b>FPL {safe_gw_name} Deadline Alert!</b>",
        "",
        f"⏳ <b>Time left:</b> {html.escape(countdown_str)}",
        f"🗓 <b>Deadline:</b> {local_dt.strftime('%a, %d %b %Y • %H:%M')} {html.escape(local_tz_label)}",
        f"🇬🇧 <b>UK Time:</b> {uk_dt.strftime('%a, %d %b • %H:%M')} {html.escape(uk_tz_label)}",
        "",
        "<b>Quick Pre-Deadline Checklist:</b>",
        "• Finalize your transfers (check flags &amp; press conferences)",
        "• Lock in your <b>Captain</b> &amp; <b>Vice-Captain</b>",
        "• Double-check your bench order",
        "• Confirm any active chips (Wildcard, Bench Boost, Triple Captain, Free Hit)",
    ]

    if gw.opening_fixtures:
        lines.append("")
        lines.append("⚽ <b>Opening Fixtures:</b>")
        for fixture in gw.opening_fixtures:
            matchup = f"{html.escape(fixture.home_team)} vs {html.escape(fixture.away_team)}"
            if fixture.kickoff_utc:
                ko_local = fixture.kickoff_utc.astimezone(local_tz)
                lines.append(f"• {matchup} ({ko_local.strftime('%a %H:%M')} {html.escape(local_tz_label)})")
            else:
                lines.append(f"• {matchup}")

    lines.extend(
        [
            "",
            '👉 <a href="https://fantasy.premierleague.com/my-team">Open My Team on FPL</a>',
        ]
    )
    return "\n".join(lines)
