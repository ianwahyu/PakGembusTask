from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from app.models import TaskRecord
from app.schedule_logic import next_schedule, winner_for_now, winner_for_time


def build_task(
    task_id: int,
    name: str,
    daily_time: str | None,
    *,
    order_index: int,
    enabled: bool = True,
    available: bool = True,
) -> TaskRecord:
    return TaskRecord(
        id=task_id,
        name=name,
        relative_path=name,
        task_type="discovered_file",
        enabled=enabled,
        available=available,
        daily_time=daily_time,
        schedule_enabled=True,
        order_index=order_index,
        session_profile_id=None,
        session_profile_name=None,
        auto_restart=True,
        last_seen_at=None,
        created_at="",
        updated_at="",
    )


class ScheduleLogicTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tz = ZoneInfo("Asia/Jakarta")

    def test_winner_for_now_uses_latest_anchor(self) -> None:
        tasks = [
            build_task(1, "xx1.py", "08:00", order_index=1),
            build_task(2, "xx2.py", "14:00", order_index=2),
        ]
        now = datetime(2026, 4, 6, 15, 0, tzinfo=self.tz)
        winner = winner_for_now(tasks, now)
        self.assertIsNotNone(winner)
        assert winner is not None
        self.assertEqual(winner.task.name, "xx2.py")

    def test_winner_before_first_slot_uses_previous_day_last_task(self) -> None:
        tasks = [
            build_task(1, "xx1.py", "08:00", order_index=1),
            build_task(2, "xx2.py", "14:00", order_index=2),
        ]
        now = datetime(2026, 4, 6, 1, 0, tzinfo=self.tz)
        winner = winner_for_now(tasks, now)
        self.assertIsNotNone(winner)
        assert winner is not None
        self.assertEqual(winner.task.name, "xx2.py")

    def test_same_time_uses_order_index(self) -> None:
        tasks = [
            build_task(1, "xx1.py", "14:00", order_index=2),
            build_task(2, "xx2.py", "14:00", order_index=1),
        ]
        winner, skipped = winner_for_time(tasks, "14:00")
        self.assertIsNotNone(winner)
        assert winner is not None
        self.assertEqual(winner.id, 2)
        self.assertEqual([task.id for task in skipped], [1])

    def test_next_schedule_rolls_to_next_day(self) -> None:
        tasks = [
            build_task(1, "xx1.py", "08:00", order_index=1),
            build_task(2, "xx2.py", "14:00", order_index=2),
        ]
        now = datetime(2026, 4, 6, 16, 30, tzinfo=self.tz)
        next_slot = next_schedule(tasks, now)
        self.assertIsNotNone(next_slot)
        assert next_slot is not None
        self.assertEqual(next_slot.task.name, "xx1.py")
        self.assertEqual(next_slot.scheduled_at.hour, 8)
        self.assertEqual(next_slot.scheduled_at.day, 7)

    def test_schedule_disabled_task_is_ignored(self) -> None:
        task_enabled = build_task(1, "xx1.py", "08:00", order_index=1)
        task_disabled = build_task(2, "xx2.py", "09:00", order_index=2)
        task_disabled.schedule_enabled = False
        now = datetime(2026, 4, 6, 8, 30, tzinfo=self.tz)
        winner = winner_for_now([task_enabled, task_disabled], now)
        self.assertIsNotNone(winner)
        assert winner is not None
        self.assertEqual(winner.task.name, "xx1.py")


if __name__ == "__main__":
    unittest.main()
