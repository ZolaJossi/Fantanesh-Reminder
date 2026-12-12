"""Unit tests for the FPL Deadline Reminder Telegram Bot."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fpl_client import (
    FixtureSummary,
    GameweekInfo,
    extract_next_gameweek,
    extract_opening_fixtures,
    format_countdown,
    format_reminder_message,
)
from remind_once import should_send_reminder
from state import ReminderState


class TestFplClient(unittest.TestCase):
    def test_extract_next_gameweek_prefers_is_next(self) -> None:
        now = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)
        payload = {
            "events": [
                {
                    "id": 15,
                    "name": "Gameweek 15",
                    "deadline_time": "2026-12-05T11:00:00Z",
                    "is_next": False,
                    "finished": True,
                },
                {
                    "id": 16,
                    "name": "Gameweek 16",
                    "deadline_time": "2026-12-12T11:00:00Z",
                    "is_next": True,
                    "finished": False,
                },
                {
                    "id": 17,
                    "name": "Gameweek 17",
                    "deadline_time": "2026-12-19T11:00:00Z",
                    "is_next": False,
                    "finished": False,
                },
            ]
        }
        gw = extract_next_gameweek(payload, now_utc=now)
        self.assertIsNotNone(gw)
        assert gw is not None
        self.assertEqual(gw.event_id, 16)
        self.assertEqual(gw.name, "Gameweek 16")
        self.assertEqual(gw.seconds_until_deadline(now), 7200.0)

    def test_extract_opening_fixtures_sorts_by_kickoff(self) -> None:
        teams = {1: "ARS", 2: "CHE", 3: "LIV", 4: "MCI"}
        fixtures = [
            {"team_h": 3, "team_a": 4, "kickoff_time": "2026-12-12T17:30:00Z"},
            {"team_h": 1, "team_a": 2, "kickoff_time": "2026-12-12T12:30:00Z"},
        ]
        opening = extract_opening_fixtures(fixtures, teams, limit=2)
        self.assertEqual(len(opening), 2)
        self.assertEqual(opening[0].home_team, "ARS")
        self.assertEqual(opening[0].away_team, "CHE")

    def test_format_countdown(self) -> None:
        self.assertEqual(format_countdown(7200), "2h")
        self.assertEqual(format_countdown(90 * 60), "1h 30m")
        self.assertEqual(format_countdown(26 * 3600 + 15 * 60), "1d 2h 15m")

    def test_format_reminder_message_contains_timezones_and_fixtures(self) -> None:
        deadline = datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc)
        now = deadline - timedelta(hours=2)
        gw = GameweekInfo(
            event_id=16,
            name="Gameweek 16",
            deadline_utc=deadline,
            is_next=True,
            finished=False,
            opening_fixtures=(
                FixtureSummary(
                    home_team="ARS",
                    away_team="CHE",
                    kickoff_utc=datetime(2026, 12, 12, 12, 30, tzinfo=timezone.utc),
                ),
            ),
        )
        msg = format_reminder_message(gw, tz_name="Africa/Addis_Ababa", now_utc=now)
        self.assertIn("FPL Gameweek 16 Deadline Alert!", msg)
        self.assertIn("2h", msg)
        self.assertIn("14:00 EAT", msg)
        self.assertIn("11:00 GMT", msg)
        self.assertIn("ARS vs CHE", msg)


class TestReminderWindowAndState(unittest.TestCase):
    def test_window_and_duplicate_prevention(self) -> None:
        deadline = datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc)
        gw = GameweekInfo(
            event_id=16,
            name="Gameweek 16",
            deadline_utc=deadline,
            is_next=True,
            finished=False,
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            state = ReminderState(Path(tmpdir) / "state.json")

            # 3 hours before: too early
            ok, _ = should_send_reminder(
                gw, state, now_utc=deadline - timedelta(hours=3)
            )
            self.assertFalse(ok)

            # 2 hours before: should send
            ok, _ = should_send_reminder(
                gw, state, now_utc=deadline - timedelta(hours=2)
            )
            self.assertTrue(ok)

            # Mark sent: should not send again
            state.mark_sent(gw.event_id)
            ok, _ = should_send_reminder(
                gw, state, now_utc=deadline - timedelta(minutes=110)
            )
            self.assertFalse(ok)

            # Force flag overrides already-sent check
            ok, _ = should_send_reminder(
                gw, state, now_utc=deadline - timedelta(minutes=110), force=True
            )
            self.assertTrue(ok)

            # After deadline: never send even with force
            ok, _ = should_send_reminder(
                gw, state, now_utc=deadline + timedelta(minutes=1), force=True
            )
            self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
