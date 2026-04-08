from __future__ import annotations

import contextlib
import tempfile
import unittest
from pathlib import Path

from app.database import Database


class DatabaseHybridTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path.cwd() / "data"
        root.mkdir(parents=True, exist_ok=True)
        self.tempdir = None
        self.db_path = root / f"test-controller-{next(tempfile._get_candidate_names())}.sqlite3"
        self.database = Database(self.db_path)
        self.database.initialize()

    def tearDown(self) -> None:
        self.database.close()
        with contextlib.suppress(FileNotFoundError):
            self.db_path.unlink()

    def test_create_command_task_persists_hybrid_fields(self) -> None:
        task_id = self.database.create_command_task(
            name="cmd-test",
            entry_command="python",
            entry_args_json='["-V"]',
            working_dir="tasks",
        )
        task = self.database.get_task(task_id)
        self.assertIsNotNone(task)
        assert task is not None
        self.assertEqual(task.task_type, "command")
        self.assertEqual(task.entry_command, "python")
        self.assertEqual(task.entry_args_json, '["-V"]')
        self.assertEqual(task.working_dir, "tasks")
        self.assertTrue(task.enabled)
        self.assertTrue(task.schedule_enabled)

    def test_scheduler_status_round_trip(self) -> None:
        self.assertEqual(self.database.get_scheduler_status(), "active")
        self.database.set_scheduler_status("paused")
        self.assertEqual(self.database.get_scheduler_status(), "paused")


if __name__ == "__main__":
    unittest.main()
