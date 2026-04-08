from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import Settings
from app.database import Database
from app.discovery import discover_sessions, discover_tasks, task_log_filename
from app.models import RuntimeState, SessionProfile, TaskRecord
from app.schedule_logic import format_local_date, next_schedule, winner_for_now, winner_for_time
from app.ui_text import kv, notice

BACKOFF_DELAYS = (10, 30, 60, 300)


@dataclass(slots=True)
class ActiveProcess:
    task: TaskRecord
    process: asyncio.subprocess.Process
    run_id: str
    started_at: datetime
    reason: str
    restart_count: int
    log_path: Path
    log_handle: object
    watcher_task: asyncio.Task[None] | None = None
    intentional_stop: bool = False
    stop_reason: str | None = None
    manual_until: datetime | None = None


class TaskRuntimeManager:
    def __init__(self, settings: Settings, database: Database) -> None:
        self.settings = settings
        self.database = database
        self.logger = logging.getLogger("controller.runtime")
        self.scheduler = AsyncIOScheduler(timezone=str(settings.timezone))
        self._lock = asyncio.Lock()
        self._active: ActiveProcess | None = None
        self._pending_restart: asyncio.Task[None] | None = None
        self._notify_admins: Callable[[str], Awaitable[None]] | None = None

    def set_notifier(self, notifier: Callable[[str], Awaitable[None]]) -> None:
        self._notify_admins = notifier

    async def start(self) -> None:
        await self.refresh_catalogs()
        self.scheduler.start()
        await self.restore_active_task()

    async def shutdown(self) -> None:
        if self._pending_restart is not None:
            self._pending_restart.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._pending_restart
        self.scheduler.shutdown(wait=False)
        await self.stop_active_task(reason="controller shutdown", notify=False)

    async def refresh_catalogs(self) -> tuple[int, int]:
        discovered_tasks = discover_tasks(self.settings.tasks_dir)
        discovered_sessions = discover_sessions(self.settings.sessions_dir)

        self.database.sync_tasks(discovered_tasks)
        self.database.sync_session_profiles(discovered_sessions)
        self._reschedule_jobs()

        self.logger.info("Catalog refreshed: %s tasks, %s sessions", len(discovered_tasks), len(discovered_sessions))
        return len(discovered_tasks), len(discovered_sessions)

    async def restore_active_task(self) -> None:
        async with self._lock:
            await self._reconcile_schedule_locked(start_if_missing=True)

    async def reconcile_schedule(self, *, start_if_missing: bool = True) -> None:
        async with self._lock:
            await self._reconcile_schedule_locked(start_if_missing=start_if_missing)

    async def handle_schedule_tick(self, slot_time: str) -> None:
        async with self._lock:
            if self.database.get_scheduler_status() != "active":
                if self._active is not None:
                    self._persist_runtime_locked(self._active, status="running", last_error=None)
                else:
                    self.database.clear_runtime_state(status="idle")
                return
            tasks = self.database.list_tasks()
            winner, skipped = winner_for_time(tasks, slot_time)
            for skipped_task in skipped:
                self.database.add_event(
                    level="INFO",
                    kind="schedule_skipped",
                    task_id=skipped_task.id,
                    task_name=skipped_task.name,
                    message=f"{skipped_task.name} skipped because another task has higher priority at {slot_time}.",
                    details={"slot_time": slot_time},
                )
            if winner is None:
                return
            if self._active and self._active.task.id == winner.id:
                self._persist_runtime_locked(self._active, status="running", last_error=None)
                return
            if self._active is not None:
                await self._stop_process_locked("schedule preemption", notify=True)
            await self._start_task_locked(winner, reason="scheduled", restart_count=0, manual_until=None)

    async def run_task_now(self, task_id: int) -> None:
        async with self._lock:
            task = self.database.get_task(task_id)
            if task is None:
                raise ValueError("Task not found")
            if not task.enabled:
                raise ValueError("Task nonaktif. Enable dulu sebelum dijalankan.")
            if not task.available:
                raise ValueError("Task file is not available in tasks folder")
            if self._active is not None:
                await self._stop_process_locked("manual run requested", notify=True)
            manual_until = None
            next_slot = next_schedule(self.database.list_tasks(), self._now())
            if next_slot is not None:
                manual_until = next_slot.scheduled_at
            await self._start_task_locked(task, reason="manual", restart_count=0, manual_until=manual_until)

    async def stop_active_task(self, reason: str = "manual stop", notify: bool = True) -> None:
        async with self._lock:
            await self._stop_process_locked(reason, notify=notify)

    async def pause_scheduler(self) -> None:
        async with self._lock:
            self.database.set_scheduler_status("paused")
            if self._active is not None:
                self._persist_runtime_locked(self._active, status="running", last_error=None)
            else:
                self.database.clear_runtime_state(status="idle")

    async def resume_scheduler(self) -> None:
        async with self._lock:
            self.database.set_scheduler_status("active")
            await self._reconcile_schedule_locked(start_if_missing=True)

    def runtime_state(self) -> RuntimeState:
        return self.database.get_runtime_state()

    def controller_log_path(self) -> Path:
        return self.settings.controller_log_path

    def task_log_path(self, task: TaskRecord) -> Path:
        return self.settings.task_logs_dir / task_log_filename(task.name)

    def _reschedule_jobs(self) -> None:
        for job in self.scheduler.get_jobs():
            self.scheduler.remove_job(job.id)

        unique_times = sorted({task.daily_time for task in self.database.list_schedule_tasks() if task.daily_time})
        for slot_time in unique_times:
            if slot_time is None:
                continue
            hours, minutes = slot_time.split(":", maxsplit=1)
            self.scheduler.add_job(
                self.handle_schedule_tick,
                CronTrigger(hour=int(hours), minute=int(minutes), timezone=str(self.settings.timezone)),
                args=[slot_time],
                id=f"slot:{slot_time}",
                replace_existing=True,
            )

    async def _reconcile_schedule_locked(self, *, start_if_missing: bool) -> None:
        scheduler_status = self.database.get_scheduler_status()
        tasks = self.database.list_tasks()
        winner = winner_for_now(tasks, self._now())

        if scheduler_status != "active":
            if self._active is not None:
                self._persist_runtime_locked(self._active, status="running", last_error=None)
            else:
                self.database.clear_runtime_state(status="idle")
            return

        if self._active is None:
            if winner is not None and start_if_missing:
                await self._start_task_locked(winner.task, reason="scheduled", restart_count=0, manual_until=None)
            elif winner is None:
                self.database.clear_runtime_state(status="idle")
            return

        if self._active.reason == "manual":
            self._persist_runtime_locked(self._active, status="running", last_error=None)
            return

        if winner is None:
            await self._stop_process_locked("schedule no longer has an active task", notify=True)
            return

        if winner.task.id != self._active.task.id:
            await self._stop_process_locked("schedule mismatch recovery", notify=True)
            await self._start_task_locked(winner.task, reason="scheduled", restart_count=0, manual_until=None)
            return

        self._persist_runtime_locked(self._active, status="running", last_error=None)

    async def _start_task_locked(
        self,
        task: TaskRecord,
        *,
        reason: str,
        restart_count: int,
        manual_until: datetime | None,
    ) -> None:
        if self._pending_restart is not None:
            self._pending_restart.cancel()
            self._pending_restart = None

        session_profile = self.database.get_session_profile(task.session_profile_id) if task.session_profile_id else None
        run_id = uuid.uuid4().hex
        env = self._build_task_env(task, session_profile, run_id=run_id)
        started_at = self._now()
        log_path = self.task_log_path(task)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = open(log_path, "ab", buffering=0)

        cwd = self._resolve_working_dir(task)
        spawn_kwargs: dict[str, object] = {
            "cwd": str(cwd),
            "env": env,
            "stdout": log_handle,
            "stderr": asyncio.subprocess.STDOUT,
        }
        if os.name == "nt":
            spawn_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            spawn_kwargs["start_new_session"] = True

        command = self._build_exec_command(task, env)
        process = await asyncio.create_subprocess_exec(
            *command,
            **spawn_kwargs,
        )

        active = ActiveProcess(
            task=task,
            process=process,
            run_id=run_id,
            started_at=started_at,
            reason=reason,
            restart_count=restart_count,
            log_path=log_path,
            log_handle=log_handle,
            manual_until=manual_until,
        )
        self._active = active

        self.database.update_task(
            task.id,
            last_run_at=started_at.isoformat(),
            total_restarts=(task.total_restarts or 0) + restart_count,
        )

        self.database.add_event(
            level="INFO",
            kind="task_started",
            task_id=task.id,
            task_name=task.name,
            message=f"Started {task.name} ({reason}).",
            details={"pid": process.pid, "reason": reason, "restart_count": restart_count},
        )
        self._persist_runtime_locked(active, status="running", last_error=None)

        uptime = ""
        session_name = session_profile.name if session_profile else "-"
        msg = (
            f"Task Started\n"
            f"{'━' * 20}\n"
            f"Task: {task.name}\n"
            f"Reason: {reason}\n"
            f"PID: {process.pid}\n"
            f"Session: {session_name}\n"
            f"Time: {format_local_date(started_at)}"
        )
        await self._notify(
            notice(
                "run",
                "Task started",
                [
                    kv("Task", task.name, code_style=True),
                    kv("Reason", reason, code_style=True),
                    kv("PID", process.pid, code_style=True),
                    kv("Session", session_name, code_style=True),
                    kv("Time", format_local_date(started_at), code_style=True),
                ],
            )
        )

        active.watcher_task = asyncio.create_task(self._watch_process(active))

    async def _stop_process_locked(self, reason: str, *, notify: bool) -> None:
        active = self._active
        if active is None:
            self.database.clear_runtime_state(status="idle")
            return

        if self._pending_restart is not None:
            self._pending_restart.cancel()
            self._pending_restart = None

        active.intentional_stop = True
        active.stop_reason = reason
        self._persist_runtime_locked(active, status="stopping", last_error=None)

        process = active.process
        await self._signal_process(process, signal_name="SIGINT", timeout_seconds=10)
        if process.returncode is None:
            await self._signal_process(process, signal_name="SIGTERM", timeout_seconds=5)
        if process.returncode is None:
            process.kill()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                self.logger.warning("Process %s refused SIGKILL timeout", process.pid)

        await self._finalize_exit_locked(active, process.returncode, notify=notify)

    async def _watch_process(self, active: ActiveProcess) -> None:
        return_code = await active.process.wait()
        async with self._lock:
            if self._active is None or self._active.run_id != active.run_id:
                self._close_log_handle(active)
                return
            await self._finalize_exit_locked(active, return_code, notify=not active.intentional_stop)

    def _format_uptime(self, started_at: datetime) -> str:
        delta = self._now() - started_at
        total_seconds = int(delta.total_seconds())
        if total_seconds < 60:
            return f"{total_seconds}s"
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours > 0:
            return f"{hours}j {minutes}m"
        return f"{minutes}m {seconds}s"

    async def _finalize_exit_locked(self, active: ActiveProcess, return_code: int | None, *, notify: bool) -> None:
        if self._active is None or self._active.run_id != active.run_id:
            self._close_log_handle(active)
            return

        self._active = None
        self._close_log_handle(active)

        uptime = self._format_uptime(active.started_at) if active.started_at else "-"

        if active.intentional_stop:
            message = f"Stopped {active.task.name}: {active.stop_reason or 'requested'}."
            self.database.add_event(
                level="INFO",
                kind="task_stopped",
                task_id=active.task.id,
                task_name=active.task.name,
                message=message,
                details={"return_code": return_code, "reason": active.stop_reason},
            )
            self.database.update_task(active.task.id, last_exit_code=return_code)
            self.database.clear_runtime_state(status="idle")
            if notify:
                msg = (
                    f"Task Stopped\n"
                    f"{'━' * 20}\n"
                    f"Task: {active.task.name}\n"
                    f"Reason: {active.stop_reason or 'requested'}\n"
                    f"Uptime: {uptime}\n"
                    f"Exit code: {return_code}"
                )
                await self._notify(
                    notice(
                        "stop",
                        "Task stopped",
                        [
                            kv("Task", active.task.name, code_style=True),
                            kv("Reason", active.stop_reason or "requested", code_style=True),
                            kv("Uptime", uptime, code_style=True),
                            kv("Exit code", return_code, code_style=True),
                        ],
                    )
                )
            return

        error_message = f"{active.task.name} exited unexpectedly with code {return_code}."
        self.database.add_event(
            level="ERROR",
            kind="task_crashed",
            task_id=active.task.id,
            task_name=active.task.name,
            message=error_message,
            details={"return_code": return_code, "reason": active.reason},
        )
        self.database.update_task(active.task.id, last_exit_code=return_code)

        if active.reason == "manual":
            should_restart = bool(
                active.task.auto_restart
                and active.manual_until is not None
                and self._now() < active.manual_until
            )
        else:
            winner = winner_for_now(self.database.list_tasks(), self._now())
            should_restart = bool(active.task.auto_restart and winner and winner.task.id == active.task.id)

        if should_restart:
            restart_count = active.restart_count + 1
            delay_seconds = BACKOFF_DELAYS[min(restart_count - 1, len(BACKOFF_DELAYS) - 1)]
            next_slot = next_schedule(self.database.list_tasks(), self._now())
            self.database.set_runtime_state(
                active_task_id=active.task.id,
                active_task_name=active.task.name,
                run_id=None,
                pid=None,
                started_at=None,
                reason=active.reason,
                status="restart_pending",
                restart_count=restart_count,
                last_error=error_message,
                next_schedule_at=next_slot.scheduled_at.isoformat() if next_slot else None,
                next_schedule_task_id=next_slot.task.id if next_slot else None,
                next_schedule_task_name=next_slot.task.name if next_slot else None,
            )
            msg = (
                f"Task Crashed\n"
                f"{'━' * 20}\n"
                f"Task: {active.task.name}\n"
                f"Exit code: {return_code}\n"
                f"Uptime: {uptime}\n"
                f"Auto-restart: {delay_seconds}s (attempt {restart_count})"
            )
            await self._notify(
                notice(
                    "warning",
                    "Task crashed",
                    [
                        kv("Task", active.task.name, code_style=True),
                        kv("Exit code", return_code, code_style=True),
                        kv("Uptime", uptime, code_style=True),
                        kv("Auto-restart", f"{delay_seconds}s (attempt {restart_count})", code_style=True),
                    ],
                )
            )
            self._pending_restart = asyncio.create_task(
                self._restart_after_delay(
                    task_id=active.task.id,
                    reason=active.reason,
                    restart_count=restart_count,
                    delay_seconds=delay_seconds,
                    manual_until=active.manual_until,
                )
            )
            return

        self.database.clear_runtime_state(status="idle", last_error=error_message)
        if notify:
            msg = (
                f"Task Crashed\n"
                f"{'━' * 20}\n"
                f"Task: {active.task.name}\n"
                f"Exit code: {return_code}\n"
                f"Uptime: {uptime}"
            )
            await self._notify(
                notice(
                    "error",
                    "Task crashed",
                    [
                        kv("Task", active.task.name, code_style=True),
                        kv("Exit code", return_code, code_style=True),
                        kv("Uptime", uptime, code_style=True),
                    ],
                )
            )

    async def _restart_after_delay(
        self,
        *,
        task_id: int,
        reason: str,
        restart_count: int,
        delay_seconds: int,
        manual_until: datetime | None,
    ) -> None:
        try:
            await asyncio.sleep(delay_seconds)
            async with self._lock:
                self._pending_restart = None
                if self._active is not None:
                    return
                task = self.database.get_task(task_id)
                if task is None or not task.available:
                    return
                if not task.enabled:
                    return

                if reason == "manual":
                    if manual_until is None or self._now() >= manual_until:
                        return
                else:
                    winner = winner_for_now(self.database.list_tasks(), self._now())
                    if winner is None or winner.task.id != task_id:
                        return

                await self._start_task_locked(
                    task,
                    reason=reason,
                    restart_count=restart_count,
                    manual_until=manual_until,
                )
        except asyncio.CancelledError:
            return

    _EXTENSION_RUNNERS: dict[str, list[str]] = {
        ".py": ["python"],
        ".sh": ["bash", "sh"],
        ".bash": ["bash"],
        ".js": ["node"],
        ".ts": ["npx", "ts-node"],
        ".rb": ["ruby"],
        ".pl": ["perl"],
        ".lua": ["lua"],
        ".bat": [],
        ".cmd": [],
        ".ps1": ["pwsh", "powershell"],
        ".exe": [],
    }

    _SELF_RUN_EXTENSIONS: frozenset[str] = frozenset({".bat", ".cmd", ".exe"})

    def _resolve_runner(self, task: TaskRecord, env: dict[str, str]) -> str | None:
        if task.task_type != "discovered_file":
            return None

        config_runner = env.get("TASK_CONFIG_RUNNER", "").strip()

        if task.runner:
            if task.runner.lower() in ("none", "direct", "self"):
                return None
            return task.runner

        if config_runner:
            if config_runner.lower() in ("none", "direct", "self"):
                return None
            return config_runner

        ext = Path(task.relative_path).suffix.lower()

        if ext in self._SELF_RUN_EXTENSIONS:
            return None

        candidates = self._EXTENSION_RUNNERS.get(ext, [self.settings.python_bin or sys.executable])
        for candidate in candidates:
            if shutil.which(candidate):
                return candidate

        return candidates[0] if candidates else (self.settings.python_bin or sys.executable)

    def _build_exec_command(self, task: TaskRecord, env: dict[str, str]) -> list[str]:
        if task.task_type == "command":
            if not task.entry_command:
                raise ValueError("Task command belum punya executable utama.")
            args = self._parse_task_args(task.entry_args_json)
            return [task.entry_command, *args]

        if not task.relative_path:
            raise ValueError("Task file tidak punya relative path.")

        script_path = self.settings.tasks_dir / task.relative_path
        runner = self._resolve_runner(task, env)
        if runner is None:
            return [str(script_path)]
        return [runner, str(script_path)]

    @staticmethod
    def _parse_task_args(raw: str | None) -> list[str]:
        if not raw:
            return []
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("Argumen task command bukan JSON array yang valid.") from exc
        if not isinstance(decoded, list) or not all(isinstance(item, str) for item in decoded):
            raise ValueError("Argumen task command harus berupa array string.")
        return decoded

    def _resolve_working_dir(self, task: TaskRecord) -> Path:
        if not task.working_dir:
            return self.settings.base_dir
        candidate = Path(task.working_dir)
        if not candidate.is_absolute():
            candidate = self.settings.base_dir / candidate
        return candidate.resolve()

    def _build_task_env(
        self,
        task: TaskRecord,
        session_profile: SessionProfile | None,
        *,
        run_id: str,
    ) -> dict[str, str]:
        env = os.environ.copy()
        existing_pythonpath = env.get("PYTHONPATH", "").strip()
        project_path = str(self.settings.base_dir)
        env["PYTHONPATH"] = (
            f"{project_path}{os.pathsep}{existing_pythonpath}"
            if existing_pythonpath
            else project_path
        )

        env["TASK_NAME"] = task.name
        env["TASK_RUN_ID"] = run_id
        env["TASK_LOG_PATH"] = str(self.task_log_path(task))
        env["TASK_SESSION_PROFILE"] = session_profile.name if session_profile else ""
        env["TASK_SESSION_PATH"] = (
            str((self.settings.sessions_dir / session_profile.relative_path).resolve())
            if session_profile
            else ""
        )
        env["TG_API_ID"] = str(session_profile.api_id) if session_profile and session_profile.api_id else ""
        env["TG_API_HASH"] = session_profile.api_hash if session_profile and session_profile.api_hash else ""

        for config in self.database.list_task_configs(task.id):
            env[f"TASK_CONFIG_{config.key}"] = config.value

        return env

    async def _signal_process(
        self,
        process: asyncio.subprocess.Process,
        *,
        signal_name: str,
        timeout_seconds: int,
    ) -> None:
        if process.returncode is not None:
            return

        if os.name == "nt":
            if signal_name == "SIGINT":
                process.send_signal(signal.CTRL_BREAK_EVENT)
            elif signal_name == "SIGTERM":
                process.terminate()
        else:
            signum = signal.SIGINT if signal_name == "SIGINT" else signal.SIGTERM
            os.killpg(process.pid, signum)

        try:
            await asyncio.wait_for(process.wait(), timeout=timeout_seconds)
        except asyncio.TimeoutError:
            return

    def _persist_runtime_locked(self, active: ActiveProcess, *, status: str, last_error: str | None) -> None:
        next_slot = next_schedule(self.database.list_tasks(), self._now())
        self.database.set_runtime_state(
            active_task_id=active.task.id,
            active_task_name=active.task.name,
            run_id=active.run_id,
            pid=active.process.pid,
            started_at=active.started_at.isoformat(),
            reason=active.reason,
            status=status,
            restart_count=active.restart_count,
            last_error=last_error,
            next_schedule_at=next_slot.scheduled_at.isoformat() if next_slot else None,
            next_schedule_task_id=next_slot.task.id if next_slot else None,
            next_schedule_task_name=next_slot.task.name if next_slot else None,
            scheduler_status=self.database.get_scheduler_status(),
        )

    async def _notify(self, message: str) -> None:
        if self._notify_admins is None:
            return
        try:
            await self._notify_admins(message)
        except Exception:
            self.logger.exception("Failed to notify admins")

    @staticmethod
    def _close_log_handle(active: ActiveProcess) -> None:
        try:
            active.log_handle.close()
        except Exception:
            return

    def _now(self) -> datetime:
        return datetime.now(self.settings.timezone)
