from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from app.models import (
    DiscoveredSession,
    DiscoveredTask,
    EventRecord,
    ProfileRecord,
    ProfileRuntimeRecord,
    ProfileScheduleRecord,
    RuntimeState,
    SessionProfile,
    TaskConfig,
    TaskRecord,
)


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(self.db_path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row

    def initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                PRAGMA foreign_keys = ON;

                CREATE TABLE IF NOT EXISTS allowed_users (
                    user_id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    relative_path TEXT NOT NULL UNIQUE,
                    api_id INTEGER,
                    api_hash TEXT,
                    active INTEGER NOT NULL DEFAULT 1,
                    available INTEGER NOT NULL DEFAULT 1,
                    last_seen_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    relative_path TEXT NOT NULL UNIQUE,
                    task_type TEXT NOT NULL DEFAULT 'discovered_file',
                    enabled INTEGER NOT NULL DEFAULT 0,
                    available INTEGER NOT NULL DEFAULT 1,
                    daily_time TEXT,
                    schedule_enabled INTEGER NOT NULL DEFAULT 1,
                    order_index INTEGER NOT NULL DEFAULT 0,
                    session_profile_id INTEGER,
                    auto_restart INTEGER NOT NULL DEFAULT 1,
                    entry_command TEXT,
                    entry_args_json TEXT,
                    working_dir TEXT,
                    last_seen_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (session_profile_id) REFERENCES session_profiles(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS runtime_state (
                    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
                    active_task_id INTEGER,
                    active_task_name TEXT,
                    run_id TEXT,
                    pid INTEGER,
                    started_at TEXT,
                    reason TEXT,
                    status TEXT,
                    restart_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    next_schedule_at TEXT,
                    next_schedule_task_id INTEGER,
                    next_schedule_task_name TEXT,
                    scheduler_status TEXT NOT NULL DEFAULT 'active',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    level TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    task_id INTEGER,
                    task_name TEXT,
                    message TEXT NOT NULL,
                    details_json TEXT
                );

                CREATE TABLE IF NOT EXISTS task_configs (
                    task_id INTEGER NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (task_id, key),
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    session_profile_id INTEGER,
                    default_task_id INTEGER,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    schedule_enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (session_profile_id) REFERENCES session_profiles(id) ON DELETE SET NULL,
                    FOREIGN KEY (default_task_id) REFERENCES tasks(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS profile_schedules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    profile_id INTEGER NOT NULL,
                    task_id INTEGER NOT NULL,
                    daily_time TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL DEFAULT 30,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    order_index INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE,
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS profile_runtime_state (
                    profile_id INTEGER PRIMARY KEY,
                    profile_name TEXT,
                    active_task_id INTEGER,
                    active_task_name TEXT,
                    profile_schedule_id INTEGER,
                    run_id TEXT,
                    pid INTEGER,
                    started_at TEXT,
                    mode TEXT,
                    status TEXT NOT NULL DEFAULT 'idle',
                    restart_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
                );
                """
            )
            self._connection.execute(
                """
                INSERT INTO runtime_state (
                    singleton_id,
                    active_task_id,
                    active_task_name,
                    run_id,
                    pid,
                    started_at,
                    reason,
                    status,
                    restart_count,
                    last_error,
                    next_schedule_at,
                    next_schedule_task_id,
                    next_schedule_task_name,
                    scheduler_status,
                    updated_at
                )
                VALUES (1, NULL, NULL, NULL, NULL, NULL, NULL, 'idle', 0, NULL, NULL, NULL, NULL, 'active', ?)
                ON CONFLICT(singleton_id) DO NOTHING
                """,
                (self._utcnow(),),
            )
            self._migrate_locked()

    def _migrate_locked(self) -> None:
        for column, col_type, default in [
            ("last_run_at", "TEXT", "NULL"),
            ("last_exit_code", "INTEGER", "NULL"),
            ("total_restarts", "INTEGER", "0"),
            ("runner", "TEXT", "NULL"),
            ("task_type", "TEXT", "'discovered_file'"),
            ("schedule_enabled", "INTEGER", "1"),
            ("entry_command", "TEXT", "NULL"),
            ("entry_args_json", "TEXT", "NULL"),
            ("working_dir", "TEXT", "NULL"),
        ]:
            try:
                self._connection.execute(
                    f"ALTER TABLE tasks ADD COLUMN {column} {col_type} DEFAULT {default}"
                )
            except sqlite3.OperationalError:
                pass
        try:
            self._connection.execute(
                "ALTER TABLE runtime_state ADD COLUMN scheduler_status TEXT DEFAULT 'active'"
            )
        except sqlite3.OperationalError:
            pass
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                session_profile_id INTEGER,
                default_task_id INTEGER,
                enabled INTEGER NOT NULL DEFAULT 1,
                schedule_enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (session_profile_id) REFERENCES session_profiles(id) ON DELETE SET NULL,
                FOREIGN KEY (default_task_id) REFERENCES tasks(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS profile_schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL,
                task_id INTEGER NOT NULL,
                daily_time TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL DEFAULT 30,
                enabled INTEGER NOT NULL DEFAULT 1,
                order_index INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE,
                FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS profile_runtime_state (
                profile_id INTEGER PRIMARY KEY,
                profile_name TEXT,
                active_task_id INTEGER,
                active_task_name TEXT,
                profile_schedule_id INTEGER,
                run_id TEXT,
                pid INTEGER,
                started_at TEXT,
                mode TEXT,
                status TEXT NOT NULL DEFAULT 'idle',
                restart_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
            );
            """
        )

    @staticmethod
    def _utcnow() -> str:
        return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

    def bootstrap_allowed_users(self, user_ids: set[int]) -> None:
        with self._lock, self._connection:
            for user_id in sorted(user_ids):
                self._connection.execute(
                    "INSERT OR IGNORE INTO allowed_users (user_id, created_at) VALUES (?, ?)",
                    (user_id, self._utcnow()),
                )

    def list_allowed_users(self) -> list[int]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT user_id FROM allowed_users ORDER BY user_id ASC"
            ).fetchall()
        return [int(row["user_id"]) for row in rows]

    def add_allowed_user(self, user_id: int) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT OR IGNORE INTO allowed_users (user_id, created_at) VALUES (?, ?)",
                (user_id, self._utcnow()),
            )

    def remove_allowed_user(self, user_id: int) -> None:
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM allowed_users WHERE user_id = ?", (user_id,))

    def sync_tasks(self, discovered_tasks: Sequence[DiscoveredTask]) -> None:
        now = self._utcnow()
        discovered = {task.relative_path: task for task in discovered_tasks}

        with self._lock, self._connection:
            rows = self._connection.execute(
                "SELECT id, relative_path, task_type FROM tasks ORDER BY order_index ASC, id ASC"
            ).fetchall()
            existing = {
                row["relative_path"]: row
                for row in rows
                if (row["task_type"] if "task_type" in row.keys() else "discovered_file") == "discovered_file"
            }
            max_order = self._connection.execute(
                "SELECT COALESCE(MAX(order_index), 0) AS max_order FROM tasks"
            ).fetchone()["max_order"]

            for relative_path in sorted(discovered):
                if relative_path in existing:
                    self._connection.execute(
                        """
                        UPDATE tasks
                        SET available = 1, last_seen_at = ?, updated_at = ?, name = ?, task_type = 'discovered_file'
                        WHERE relative_path = ?
                        """,
                        (now, now, relative_path, relative_path),
                    )
                else:
                    max_order += 1
                    self._connection.execute(
                        """
                        INSERT INTO tasks (
                            name,
                            relative_path,
                            task_type,
                            enabled,
                            available,
                            daily_time,
                            schedule_enabled,
                            order_index,
                            session_profile_id,
                            auto_restart,
                            entry_command,
                            entry_args_json,
                            working_dir,
                            last_seen_at,
                            created_at,
                            updated_at
                        )
                        VALUES (?, ?, 'discovered_file', 0, 1, NULL, 1, ?, NULL, 1, NULL, NULL, NULL, ?, ?, ?)
                        """,
                        (relative_path, relative_path, max_order, now, now, now),
                    )

            for relative_path in existing:
                if relative_path not in discovered:
                    self._connection.execute(
                        "UPDATE tasks SET available = 0, updated_at = ? WHERE relative_path = ?",
                        (now, relative_path),
                    )

            self._normalize_order_indexes_locked()

    def sync_session_profiles(self, discovered_sessions: Sequence[DiscoveredSession]) -> None:
        now = self._utcnow()
        discovered = {session.relative_path: session for session in discovered_sessions}

        with self._lock, self._connection:
            rows = self._connection.execute(
                "SELECT id, relative_path FROM session_profiles ORDER BY name ASC"
            ).fetchall()
            existing = {row["relative_path"]: row for row in rows}

            for relative_path, session in discovered.items():
                if relative_path in existing:
                    self._connection.execute(
                        """
                        UPDATE session_profiles
                        SET available = 1, last_seen_at = ?, updated_at = ?, name = ?
                        WHERE relative_path = ?
                        """,
                        (now, now, session.name, relative_path),
                    )
                else:
                    self._connection.execute(
                        """
                        INSERT INTO session_profiles (
                            name,
                            relative_path,
                            api_id,
                            api_hash,
                            active,
                            available,
                            last_seen_at,
                            created_at,
                            updated_at
                        )
                        VALUES (?, ?, NULL, NULL, 1, 1, ?, ?, ?)
                        """,
                        (session.name, relative_path, now, now, now),
                    )

            for relative_path in existing:
                if relative_path not in discovered:
                    self._connection.execute(
                        "UPDATE session_profiles SET available = 0, updated_at = ? WHERE relative_path = ?",
                        (now, relative_path),
                    )

    def list_tasks(self) -> list[TaskRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT t.*, s.name AS session_profile_name
                FROM tasks AS t
                LEFT JOIN session_profiles AS s ON s.id = t.session_profile_id
                ORDER BY t.order_index ASC, t.name ASC
                """
            ).fetchall()
        return [self._task_from_row(row) for row in rows]

    def list_schedule_tasks(self) -> list[TaskRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT t.*, s.name AS session_profile_name
                FROM tasks AS t
                LEFT JOIN session_profiles AS s ON s.id = t.session_profile_id
                WHERE t.enabled = 1 AND t.available = 1 AND t.schedule_enabled = 1 AND t.daily_time IS NOT NULL
                ORDER BY t.daily_time ASC, t.order_index ASC, t.name ASC
                """
            ).fetchall()
        return [self._task_from_row(row) for row in rows]

    def get_task(self, task_id: int) -> TaskRecord | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT t.*, s.name AS session_profile_name
                FROM tasks AS t
                LEFT JOIN session_profiles AS s ON s.id = t.session_profile_id
                WHERE t.id = ?
                """,
                (task_id,),
            ).fetchone()
        return self._task_from_row(row) if row else None

    def get_task_by_name(self, name: str) -> TaskRecord | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT t.*, s.name AS session_profile_name
                FROM tasks AS t
                LEFT JOIN session_profiles AS s ON s.id = t.session_profile_id
                WHERE t.name = ?
                """,
                (name,),
            ).fetchone()
        return self._task_from_row(row) if row else None

    def update_task(self, task_id: int, **fields: object) -> None:
        if not fields:
            return
        allowed_fields = {
            "enabled",
            "available",
            "daily_time",
            "order_index",
            "session_profile_id",
            "auto_restart",
            "name",
            "relative_path",
            "last_run_at",
            "last_exit_code",
            "total_restarts",
            "runner",
            "task_type",
            "schedule_enabled",
            "entry_command",
            "entry_args_json",
            "working_dir",
        }
        for key in fields:
            if key not in allowed_fields:
                raise ValueError(f"Unsupported task field: {key}")

        assignments = ", ".join(f"{key} = ?" for key in fields)
        values = [self._bool_to_int_if_needed(value) for value in fields.values()]
        values.extend([self._utcnow(), task_id])
        with self._lock, self._connection:
            self._connection.execute(
                f"UPDATE tasks SET {assignments}, updated_at = ? WHERE id = ?",
                values,
            )
            self._normalize_order_indexes_locked()

    def move_task(self, task_id: int, direction: str) -> None:
        if direction not in {"up", "down"}:
            raise ValueError("direction must be 'up' or 'down'")

        with self._lock, self._connection:
            rows = self._connection.execute(
                "SELECT id FROM tasks ORDER BY order_index ASC, name ASC"
            ).fetchall()
            ordered_ids = [int(row["id"]) for row in rows]
            if task_id not in ordered_ids:
                return
            index = ordered_ids.index(task_id)
            other_index = index - 1 if direction == "up" else index + 1
            if other_index < 0 or other_index >= len(ordered_ids):
                return
            ordered_ids[index], ordered_ids[other_index] = ordered_ids[other_index], ordered_ids[index]
            for order_index, current_id in enumerate(ordered_ids, start=1):
                self._connection.execute(
                    "UPDATE tasks SET order_index = ?, updated_at = ? WHERE id = ?",
                    (order_index, self._utcnow(), current_id),
                )

    def create_command_task(
        self,
        *,
        name: str,
        entry_command: str,
        entry_args_json: str | None = None,
        working_dir: str | None = None,
    ) -> int:
        now = self._utcnow()
        synthetic_path = f"__command__/{name}"
        with self._lock, self._connection:
            max_order = self._connection.execute(
                "SELECT COALESCE(MAX(order_index), 0) AS max_order FROM tasks"
            ).fetchone()["max_order"]
            cursor = self._connection.execute(
                """
                INSERT INTO tasks (
                    name,
                    relative_path,
                    task_type,
                    enabled,
                    available,
                    daily_time,
                    schedule_enabled,
                    order_index,
                    session_profile_id,
                    auto_restart,
                    entry_command,
                    entry_args_json,
                    working_dir,
                    last_seen_at,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, 'command', 1, 1, NULL, 1, ?, NULL, 1, ?, ?, ?, ?, ?, ?)
                """,
                (name, synthetic_path, int(max_order) + 1, entry_command, entry_args_json, working_dir, now, now, now),
            )
            return int(cursor.lastrowid)

    def list_session_profiles(self) -> list[SessionProfile]:
        with self._lock:
            rows = self._connection.execute("SELECT * FROM session_profiles ORDER BY name ASC").fetchall()
        return [self._session_from_row(row) for row in rows]

    def get_session_profile(self, session_profile_id: int) -> SessionProfile | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM session_profiles WHERE id = ?",
                (session_profile_id,),
            ).fetchone()
        return self._session_from_row(row) if row else None

    def update_session_profile(self, session_profile_id: int, **fields: object) -> None:
        if not fields:
            return
        allowed_fields = {"name", "api_id", "api_hash", "active", "available", "relative_path"}
        for key in fields:
            if key not in allowed_fields:
                raise ValueError(f"Unsupported session profile field: {key}")
        assignments = ", ".join(f"{key} = ?" for key in fields)
        values = [self._bool_to_int_if_needed(value) for value in fields.values()]
        values.extend([self._utcnow(), session_profile_id])
        with self._lock, self._connection:
            self._connection.execute(
                f"UPDATE session_profiles SET {assignments}, updated_at = ? WHERE id = ?",
                values,
            )

    def get_runtime_state(self) -> RuntimeState:
        with self._lock:
            row = self._connection.execute("SELECT * FROM runtime_state WHERE singleton_id = 1").fetchone()
        if row is None:
            return RuntimeState(
                active_task_id=None,
                active_task_name=None,
                run_id=None,
                pid=None,
                started_at=None,
                reason=None,
                status="idle",
                restart_count=0,
                last_error=None,
                next_schedule_at=None,
                next_schedule_task_id=None,
                next_schedule_task_name=None,
                scheduler_status="active",
                updated_at=self._utcnow(),
            )
        return self._runtime_from_row(row)

    def set_runtime_state(
        self,
        *,
        active_task_id: int | None,
        active_task_name: str | None,
        run_id: str | None,
        pid: int | None,
        started_at: str | None,
        reason: str | None,
        status: str,
        restart_count: int,
        last_error: str | None,
        next_schedule_at: str | None,
        next_schedule_task_id: int | None,
        next_schedule_task_name: str | None,
        scheduler_status: str | None = None,
    ) -> None:
        updated_at = self._utcnow()
        current_status = scheduler_status or self.get_scheduler_status()
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE runtime_state
                SET
                    active_task_id = ?,
                    active_task_name = ?,
                    run_id = ?,
                    pid = ?,
                    started_at = ?,
                    reason = ?,
                    status = ?,
                    restart_count = ?,
                    last_error = ?,
                    next_schedule_at = ?,
                    next_schedule_task_id = ?,
                    next_schedule_task_name = ?,
                    scheduler_status = ?,
                    updated_at = ?
                WHERE singleton_id = 1
                """,
                (
                    active_task_id,
                    active_task_name,
                    run_id,
                    pid,
                    started_at,
                    reason,
                    status,
                    restart_count,
                    last_error,
                    next_schedule_at,
                    next_schedule_task_id,
                    next_schedule_task_name,
                    current_status,
                    updated_at,
                ),
            )

    def clear_runtime_state(self, *, status: str = "idle", last_error: str | None = None) -> None:
        self.set_runtime_state(
            active_task_id=None,
            active_task_name=None,
            run_id=None,
            pid=None,
            started_at=None,
            reason=None,
            status=status,
            restart_count=0,
            last_error=last_error,
            next_schedule_at=None,
            next_schedule_task_id=None,
            next_schedule_task_name=None,
            scheduler_status=self.get_scheduler_status(),
        )

    def get_scheduler_status(self) -> str:
        with self._lock:
            row = self._connection.execute(
                "SELECT scheduler_status FROM runtime_state WHERE singleton_id = 1"
            ).fetchone()
        value = row["scheduler_status"] if row and "scheduler_status" in row.keys() else "active"
        return str(value or "active")

    def set_scheduler_status(self, status: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE runtime_state SET scheduler_status = ?, updated_at = ? WHERE singleton_id = 1",
                (status, self._utcnow()),
            )

    def add_event(
        self,
        *,
        level: str,
        kind: str,
        message: str,
        task_id: int | None = None,
        task_name: str | None = None,
        details: dict[str, object] | None = None,
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO events (created_at, level, kind, task_id, task_name, message, details_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._utcnow(),
                    level,
                    kind,
                    task_id,
                    task_name,
                    message,
                    json.dumps(details, ensure_ascii=True) if details else None,
                ),
            )

    def list_events(
        self,
        limit: int = 20,
        level: str | None = None,
        offset: int = 0,
    ) -> list[EventRecord]:
        with self._lock:
            query = "SELECT * FROM events"
            params: list[object] = []
            if level:
                query += " WHERE level = ?"
                params.append(level)
            query += " ORDER BY id DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])
            rows = self._connection.execute(query, params).fetchall()
        return [self._event_from_row(row) for row in rows]

    def count_events(self, level: str | None = None) -> int:
        with self._lock:
            query = "SELECT COUNT(*) as cnt FROM events"
            params: list[object] = []
            if level:
                query += " WHERE level = ?"
                params.append(level)
            row = self._connection.execute(query, params).fetchone()
        return int(row["cnt"]) if row else 0

    def list_task_configs(self, task_id: int) -> list[TaskConfig]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM task_configs WHERE task_id = ? ORDER BY key ASC",
                (task_id,),
            ).fetchall()
        return [self._config_from_row(row) for row in rows]

    def get_task_config(self, task_id: int, key: str) -> TaskConfig | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM task_configs WHERE task_id = ? AND key = ?",
                (task_id, key),
            ).fetchone()
        return self._config_from_row(row) if row else None

    def set_task_config(self, task_id: int, key: str, value: str) -> None:
        now = self._utcnow()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO task_configs (task_id, key, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(task_id, key) DO UPDATE SET value = ?, updated_at = ?
                """,
                (task_id, key, value, now, value, now),
            )

    def delete_task_config(self, task_id: int, key: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM task_configs WHERE task_id = ? AND key = ?",
                (task_id, key),
            )

    def create_profile(self, name: str) -> int:
        now = self._utcnow()
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                INSERT INTO profiles (
                    name,
                    session_profile_id,
                    default_task_id,
                    enabled,
                    schedule_enabled,
                    created_at,
                    updated_at
                )
                VALUES (?, NULL, NULL, 1, 1, ?, ?)
                """,
                (name, now, now),
            )
            return int(cursor.lastrowid)

    def list_profiles(self) -> list[ProfileRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT
                    p.*,
                    s.name AS session_profile_name,
                    t.name AS default_task_name
                FROM profiles AS p
                LEFT JOIN session_profiles AS s ON s.id = p.session_profile_id
                LEFT JOIN tasks AS t ON t.id = p.default_task_id
                ORDER BY p.name ASC
                """
            ).fetchall()
        return [self._profile_from_row(row) for row in rows]

    def get_profile(self, profile_id: int) -> ProfileRecord | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT
                    p.*,
                    s.name AS session_profile_name,
                    t.name AS default_task_name
                FROM profiles AS p
                LEFT JOIN session_profiles AS s ON s.id = p.session_profile_id
                LEFT JOIN tasks AS t ON t.id = p.default_task_id
                WHERE p.id = ?
                """,
                (profile_id,),
            ).fetchone()
        return self._profile_from_row(row) if row else None

    def update_profile(self, profile_id: int, **fields: object) -> None:
        if not fields:
            return
        allowed_fields = {"name", "session_profile_id", "default_task_id", "enabled", "schedule_enabled"}
        for key in fields:
            if key not in allowed_fields:
                raise ValueError(f"Unsupported profile field: {key}")
        assignments = ", ".join(f"{key} = ?" for key in fields)
        values = [self._bool_to_int_if_needed(value) for value in fields.values()]
        values.extend([self._utcnow(), profile_id])
        with self._lock, self._connection:
            self._connection.execute(
                f"UPDATE profiles SET {assignments}, updated_at = ? WHERE id = ?",
                values,
            )

    def delete_profile(self, profile_id: int) -> None:
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))

    def create_profile_schedule(
        self,
        *,
        profile_id: int,
        task_id: int,
        daily_time: str,
        duration_minutes: int,
    ) -> int:
        now = self._utcnow()
        with self._lock, self._connection:
            max_order = self._connection.execute(
                "SELECT COALESCE(MAX(order_index), 0) AS max_order FROM profile_schedules WHERE profile_id = ?",
                (profile_id,),
            ).fetchone()["max_order"]
            cursor = self._connection.execute(
                """
                INSERT INTO profile_schedules (
                    profile_id,
                    task_id,
                    daily_time,
                    duration_minutes,
                    enabled,
                    order_index,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (profile_id, task_id, daily_time, duration_minutes, int(max_order) + 1, now, now),
            )
            return int(cursor.lastrowid)

    def list_profile_schedules(self, profile_id: int | None = None) -> list[ProfileScheduleRecord]:
        with self._lock:
            query = """
                SELECT
                    ps.*,
                    p.name AS profile_name,
                    t.name AS task_name
                FROM profile_schedules AS ps
                LEFT JOIN profiles AS p ON p.id = ps.profile_id
                LEFT JOIN tasks AS t ON t.id = ps.task_id
            """
            params: list[object] = []
            if profile_id is not None:
                query += " WHERE ps.profile_id = ?"
                params.append(profile_id)
            query += " ORDER BY ps.daily_time ASC, ps.order_index ASC, ps.id ASC"
            rows = self._connection.execute(query, params).fetchall()
        return [self._profile_schedule_from_row(row) for row in rows]

    def list_enabled_profile_schedules(self) -> list[ProfileScheduleRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT
                    ps.*,
                    p.name AS profile_name,
                    t.name AS task_name
                FROM profile_schedules AS ps
                INNER JOIN profiles AS p ON p.id = ps.profile_id
                LEFT JOIN tasks AS t ON t.id = ps.task_id
                WHERE ps.enabled = 1 AND p.enabled = 1 AND p.schedule_enabled = 1
                ORDER BY ps.daily_time ASC, ps.order_index ASC, ps.id ASC
                """
            ).fetchall()
        return [self._profile_schedule_from_row(row) for row in rows]

    def get_profile_schedule(self, schedule_id: int) -> ProfileScheduleRecord | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT
                    ps.*,
                    p.name AS profile_name,
                    t.name AS task_name
                FROM profile_schedules AS ps
                LEFT JOIN profiles AS p ON p.id = ps.profile_id
                LEFT JOIN tasks AS t ON t.id = ps.task_id
                WHERE ps.id = ?
                """,
                (schedule_id,),
            ).fetchone()
        return self._profile_schedule_from_row(row) if row else None

    def update_profile_schedule(self, schedule_id: int, **fields: object) -> None:
        if not fields:
            return
        allowed_fields = {"profile_id", "task_id", "daily_time", "duration_minutes", "enabled", "order_index"}
        for key in fields:
            if key not in allowed_fields:
                raise ValueError(f"Unsupported profile schedule field: {key}")
        assignments = ", ".join(f"{key} = ?" for key in fields)
        values = [self._bool_to_int_if_needed(value) for value in fields.values()]
        values.extend([self._utcnow(), schedule_id])
        with self._lock, self._connection:
            self._connection.execute(
                f"UPDATE profile_schedules SET {assignments}, updated_at = ? WHERE id = ?",
                values,
            )

    def delete_profile_schedule(self, schedule_id: int) -> None:
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM profile_schedules WHERE id = ?", (schedule_id,))

    def set_profile_runtime_state(
        self,
        *,
        profile_id: int,
        profile_name: str | None,
        active_task_id: int | None,
        active_task_name: str | None,
        profile_schedule_id: int | None,
        run_id: str | None,
        pid: int | None,
        started_at: str | None,
        mode: str | None,
        status: str,
        restart_count: int,
        last_error: str | None,
    ) -> None:
        now = self._utcnow()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO profile_runtime_state (
                    profile_id,
                    profile_name,
                    active_task_id,
                    active_task_name,
                    profile_schedule_id,
                    run_id,
                    pid,
                    started_at,
                    mode,
                    status,
                    restart_count,
                    last_error,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET
                    profile_name = excluded.profile_name,
                    active_task_id = excluded.active_task_id,
                    active_task_name = excluded.active_task_name,
                    profile_schedule_id = excluded.profile_schedule_id,
                    run_id = excluded.run_id,
                    pid = excluded.pid,
                    started_at = excluded.started_at,
                    mode = excluded.mode,
                    status = excluded.status,
                    restart_count = excluded.restart_count,
                    last_error = excluded.last_error,
                    updated_at = excluded.updated_at
                """,
                (
                    profile_id,
                    profile_name,
                    active_task_id,
                    active_task_name,
                    profile_schedule_id,
                    run_id,
                    pid,
                    started_at,
                    mode,
                    status,
                    restart_count,
                    last_error,
                    now,
                ),
            )

    def clear_profile_runtime_state(
        self,
        profile_id: int,
        *,
        profile_name: str | None = None,
        status: str = "idle",
        last_error: str | None = None,
    ) -> None:
        self.set_profile_runtime_state(
            profile_id=profile_id,
            profile_name=profile_name,
            active_task_id=None,
            active_task_name=None,
            profile_schedule_id=None,
            run_id=None,
            pid=None,
            started_at=None,
            mode=None,
            status=status,
            restart_count=0,
            last_error=last_error,
        )

    def list_profile_runtime_states(self) -> list[ProfileRuntimeRecord]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM profile_runtime_state ORDER BY profile_name ASC, profile_id ASC"
            ).fetchall()
        return [self._profile_runtime_from_row(row) for row in rows]

    def get_profile_runtime_state(self, profile_id: int) -> ProfileRuntimeRecord | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM profile_runtime_state WHERE profile_id = ?",
                (profile_id,),
            ).fetchone()
        return self._profile_runtime_from_row(row) if row else None

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _normalize_order_indexes_locked(self) -> None:
        rows = self._connection.execute(
            "SELECT id FROM tasks ORDER BY order_index ASC, name ASC, id ASC"
        ).fetchall()
        for index, row in enumerate(rows, start=1):
            self._connection.execute(
                "UPDATE tasks SET order_index = ? WHERE id = ?",
                (index, row["id"]),
            )

    @staticmethod
    def _bool_to_int_if_needed(value: object) -> object:
        if isinstance(value, bool):
            return 1 if value else 0
        return value

    @staticmethod
    def _task_from_row(row: sqlite3.Row) -> TaskRecord:
        return TaskRecord(
            id=int(row["id"]),
            name=str(row["name"]),
            relative_path=str(row["relative_path"] or ""),
            task_type=str(row["task_type"]) if "task_type" in row.keys() and row["task_type"] else "discovered_file",
            enabled=bool(row["enabled"]),
            available=bool(row["available"]),
            daily_time=row["daily_time"],
            schedule_enabled=bool(row["schedule_enabled"]) if "schedule_enabled" in row.keys() else True,
            order_index=int(row["order_index"]),
            session_profile_id=int(row["session_profile_id"]) if row["session_profile_id"] is not None else None,
            session_profile_name=row["session_profile_name"],
            auto_restart=bool(row["auto_restart"]),
            last_seen_at=row["last_seen_at"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            runner=row["runner"] if "runner" in row.keys() else None,
            entry_command=row["entry_command"] if "entry_command" in row.keys() else None,
            entry_args_json=row["entry_args_json"] if "entry_args_json" in row.keys() else None,
            working_dir=row["working_dir"] if "working_dir" in row.keys() else None,
            last_run_at=row["last_run_at"] if "last_run_at" in row.keys() else None,
            last_exit_code=int(row["last_exit_code"]) if "last_exit_code" in row.keys() and row["last_exit_code"] is not None else None,
            total_restarts=int(row["total_restarts"]) if "total_restarts" in row.keys() and row["total_restarts"] is not None else 0,
        )

    @staticmethod
    def _session_from_row(row: sqlite3.Row) -> SessionProfile:
        return SessionProfile(
            id=int(row["id"]),
            name=str(row["name"]),
            relative_path=str(row["relative_path"]),
            api_id=int(row["api_id"]) if row["api_id"] is not None else None,
            api_hash=row["api_hash"],
            active=bool(row["active"]),
            available=bool(row["available"]),
            last_seen_at=row["last_seen_at"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _runtime_from_row(row: sqlite3.Row) -> RuntimeState:
        return RuntimeState(
            active_task_id=int(row["active_task_id"]) if row["active_task_id"] is not None else None,
            active_task_name=row["active_task_name"],
            run_id=row["run_id"],
            pid=int(row["pid"]) if row["pid"] is not None else None,
            started_at=row["started_at"],
            reason=row["reason"],
            status=row["status"],
            restart_count=int(row["restart_count"]),
            last_error=row["last_error"],
            next_schedule_at=row["next_schedule_at"],
            next_schedule_task_id=int(row["next_schedule_task_id"]) if row["next_schedule_task_id"] is not None else None,
            next_schedule_task_name=row["next_schedule_task_name"],
            scheduler_status=str(row["scheduler_status"]) if "scheduler_status" in row.keys() and row["scheduler_status"] else "active",
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _event_from_row(row: sqlite3.Row) -> EventRecord:
        return EventRecord(
            id=int(row["id"]),
            created_at=str(row["created_at"]),
            level=str(row["level"]),
            kind=str(row["kind"]),
            task_id=int(row["task_id"]) if row["task_id"] is not None else None,
            task_name=row["task_name"],
            message=str(row["message"]),
            details_json=row["details_json"],
        )

    @staticmethod
    def _config_from_row(row: sqlite3.Row) -> TaskConfig:
        return TaskConfig(
            task_id=int(row["task_id"]),
            key=str(row["key"]),
            value=str(row["value"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _profile_from_row(row: sqlite3.Row) -> ProfileRecord:
        return ProfileRecord(
            id=int(row["id"]),
            name=str(row["name"]),
            session_profile_id=int(row["session_profile_id"]) if row["session_profile_id"] is not None else None,
            session_profile_name=row["session_profile_name"],
            default_task_id=int(row["default_task_id"]) if row["default_task_id"] is not None else None,
            default_task_name=row["default_task_name"],
            enabled=bool(row["enabled"]),
            schedule_enabled=bool(row["schedule_enabled"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _profile_schedule_from_row(row: sqlite3.Row) -> ProfileScheduleRecord:
        return ProfileScheduleRecord(
            id=int(row["id"]),
            profile_id=int(row["profile_id"]),
            profile_name=row["profile_name"],
            task_id=int(row["task_id"]),
            task_name=row["task_name"],
            daily_time=str(row["daily_time"]),
            duration_minutes=int(row["duration_minutes"]),
            enabled=bool(row["enabled"]),
            order_index=int(row["order_index"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _profile_runtime_from_row(row: sqlite3.Row) -> ProfileRuntimeRecord:
        return ProfileRuntimeRecord(
            profile_id=int(row["profile_id"]),
            profile_name=row["profile_name"],
            active_task_id=int(row["active_task_id"]) if row["active_task_id"] is not None else None,
            active_task_name=row["active_task_name"],
            profile_schedule_id=int(row["profile_schedule_id"]) if row["profile_schedule_id"] is not None else None,
            run_id=row["run_id"],
            pid=int(row["pid"]) if row["pid"] is not None else None,
            started_at=row["started_at"],
            mode=row["mode"],
            status=str(row["status"]),
            restart_count=int(row["restart_count"]),
            last_error=row["last_error"],
            updated_at=str(row["updated_at"]),
        )
