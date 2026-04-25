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
from datetime import datetime, timedelta
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import Settings
from app.database import Database
from app.discovery import discover_sessions, discover_tasks, task_log_filename
from app.models import ProfileRecord, ProfileScheduleRecord, RuntimeState, SessionProfile, TaskRecord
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


@dataclass(slots=True)
class ActiveProfileRun:
    profile: ProfileRecord
    task: TaskRecord
    session_profile: SessionProfile
    process: asyncio.subprocess.Process
    run_id: str
    started_at: datetime
    mode: str
    restart_count: int
    log_path: Path
    log_handle: object
    profile_schedule_id: int | None = None
    duration_minutes: int | None = None
    watcher_task: asyncio.Task[None] | None = None
    timeout_task: asyncio.Task[None] | None = None
    intentional_stop: bool = False
    stop_reason: str | None = None


class TaskRuntimeManager:
    def __init__(self, settings: Settings, database: Database) -> None:
        self.settings = settings
        self.database = database
        self.logger = logging.getLogger("controller.runtime")
        self.scheduler = AsyncIOScheduler(timezone=str(settings.timezone))
        self._lock = asyncio.Lock()
        self._active: ActiveProcess | None = None
        self._pending_restart: asyncio.Task[None] | None = None
        self._active_profiles: dict[int, ActiveProfileRun] = {}
        self._pending_profile_restarts: dict[int, asyncio.Task[None]] = {}
        self._notify_admins: Callable[[str], Awaitable[None]] | None = None

    def set_notifier(self, notifier: Callable[[str], Awaitable[None]]) -> None:
        self._notify_admins = notifier

    async def start(self) -> None:
        await self.refresh_catalogs()
        self.scheduler.start()
        await self.restore_active_task()
        await self.reconcile_profiles()

    async def shutdown(self) -> None:
        if self._pending_restart is not None:
            self._pending_restart.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._pending_restart
        for pending in list(self._pending_profile_restarts.values()):
            pending.cancel()
        for pending in list(self._pending_profile_restarts.values()):
            with contextlib.suppress(asyncio.CancelledError):
                await pending
        self._pending_profile_restarts.clear()
        self.scheduler.shutdown(wait=False)
        await self.stop_all_profiles(reason="controller shutdown", notify=False)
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
        self.database.clear_runtime_state(status="idle")

    async def reconcile_schedule(self, *, start_if_missing: bool = True) -> None:
        await self.reconcile_profiles(start_if_missing=start_if_missing)

    async def reconcile_profiles(self, *, start_if_missing: bool = True) -> None:
        async with self._lock:
            await self._reconcile_profiles_locked(start_if_missing=start_if_missing)

    async def handle_schedule_tick(self, slot_time: str) -> None:
        async with self._lock:
            if self.database.get_scheduler_status() != "active":
                return
            schedules = [
                schedule
                for schedule in self.database.list_enabled_profile_schedules()
                if schedule.daily_time == slot_time
            ]
            winners: dict[int, ProfileScheduleRecord] = {}
            skipped: list[ProfileScheduleRecord] = []
            for schedule in sorted(schedules, key=lambda item: (item.profile_id, item.order_index, item.id)):
                if schedule.profile_id not in winners:
                    winners[schedule.profile_id] = schedule
                else:
                    skipped.append(schedule)
            for skipped_schedule in skipped:
                self.database.add_event(
                    level="INFO",
                    kind="profile_schedule_skipped",
                    task_id=skipped_schedule.task_id,
                    task_name=skipped_schedule.task_name,
                    message=f"{skipped_schedule.task_name} skipped for profile {skipped_schedule.profile_name} at {slot_time}.",
                    details={"slot_time": slot_time, "profile_id": skipped_schedule.profile_id},
                )
            for schedule in winners.values():
                try:
                    await self._start_profile_takeover_locked(schedule, reason="scheduled")
                except ValueError as exc:
                    self.database.add_event(
                        level="ERROR",
                        kind="profile_schedule_failed",
                        task_id=schedule.task_id,
                        task_name=schedule.task_name,
                        message=f"Profile schedule failed: {exc}",
                        details={"profile_id": schedule.profile_id, "schedule_id": schedule.id},
                    )

    async def run_task_now(self, task_id: int) -> None:
        async with self._lock:
            task = self.database.get_task(task_id)
            if task is None:
                raise ValueError("Task not found")
            if not task.enabled:
                raise ValueError("Task nonaktif. Enable dulu sebelum dijalankan.")
            if not task.available:
                raise ValueError("Task file is not available in tasks folder")
            if task.session_profile_id is not None and self._session_in_use(task.session_profile_id):
                raise ValueError("Session sedang dipakai profile aktif.")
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

        unique_times = sorted({schedule.daily_time for schedule in self.database.list_enabled_profile_schedules()})
        for slot_time in unique_times:
            hours, minutes = slot_time.split(":", maxsplit=1)
            self.scheduler.add_job(
                self.handle_schedule_tick,
                CronTrigger(hour=int(hours), minute=int(minutes), timezone=str(self.settings.timezone)),
                args=[slot_time],
                id=f"slot:{slot_time}",
                replace_existing=True,
            )

    async def run_profile_now(self, profile_id: int) -> None:
        async with self._lock:
            await self._start_profile_default_locked(profile_id, reason="manual")

    async def stop_profile(self, profile_id: int, reason: str = "manual stop", notify: bool = True) -> None:
        async with self._lock:
            await self._stop_profile_process_locked(profile_id, reason, notify=notify)

    async def stop_all_profiles(self, reason: str = "manual stop", notify: bool = True) -> None:
        async with self._lock:
            for profile_id in list(self._active_profiles):
                await self._stop_profile_process_locked(profile_id, reason, notify=notify)

    def profile_runtime_states(self):
        return self.database.list_profile_runtime_states()

    def active_profile_count(self) -> int:
        return len(self._active_profiles)

    async def _reconcile_profiles_locked(self, *, start_if_missing: bool) -> None:
        active_ids = set(self._active_profiles)
        profiles = [profile for profile in self.database.list_profiles() if profile.enabled]
        profile_ids = {profile.id for profile in profiles}
        for stale_profile_id in active_ids - profile_ids:
            await self._stop_profile_process_locked(stale_profile_id, "profile disabled", notify=True)

        if not start_if_missing:
            return

        for profile in profiles:
            if profile.id in self._active_profiles:
                continue
            active_schedule = self._active_takeover_schedule_for_profile(profile.id)
            if active_schedule is not None and self.database.get_scheduler_status() == "active":
                await self._start_profile_takeover_locked(active_schedule, reason="reconcile")
            elif profile.default_task_id is not None:
                with contextlib.suppress(ValueError):
                    await self._start_profile_default_locked(profile.id, reason="reconcile")

    def _active_takeover_schedule_for_profile(self, profile_id: int) -> ProfileScheduleRecord | None:
        now = self._now()
        candidates: list[tuple[datetime, int, ProfileScheduleRecord]] = []
        for schedule in self.database.list_enabled_profile_schedules():
            if schedule.profile_id != profile_id:
                continue
            hours, minutes = schedule.daily_time.split(":", maxsplit=1)
            start_at = datetime.combine(now.date(), datetime.min.time(), tzinfo=now.tzinfo).replace(
                hour=int(hours),
                minute=int(minutes),
            )
            if start_at > now:
                start_at -= timedelta(days=1)
            end_at = start_at + timedelta(minutes=schedule.duration_minutes)
            if start_at <= now < end_at:
                candidates.append((start_at, schedule.order_index, schedule))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], -item[1]), reverse=True)
        return candidates[0][2]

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

    async def _start_profile_default_locked(self, profile_id: int, *, reason: str, restart_count: int = 0) -> None:
        profile = self.database.get_profile(profile_id)
        if profile is None:
            raise ValueError("Profile tidak ditemukan.")
        if not profile.enabled:
            raise ValueError("Profile nonaktif.")
        if profile.session_profile_id is None:
            raise ValueError("Profile belum punya session.")
        if profile.default_task_id is None:
            raise ValueError("Profile belum punya default task.")
        task = self.database.get_task(profile.default_task_id)
        if task is None or not task.available:
            raise ValueError("Default task profile tidak tersedia.")
        session_profile = self.database.get_session_profile(profile.session_profile_id)
        if session_profile is None or not session_profile.available:
            raise ValueError("Session profile tidak tersedia.")
        if self._session_in_use(session_profile.id, exclude_profile_id=profile.id):
            raise ValueError("Session sedang dipakai profile lain.")
        if profile.id in self._active_profiles:
            await self._stop_profile_process_locked(profile.id, "profile default restart", notify=True)
        await self._start_profile_task_locked(
            profile,
            task,
            session_profile,
            mode="DEFAULT",
            reason=reason,
            restart_count=restart_count,
            profile_schedule_id=None,
            duration_minutes=None,
        )

    async def _start_profile_takeover_locked(self, schedule: ProfileScheduleRecord, *, reason: str) -> None:
        profile = self.database.get_profile(schedule.profile_id)
        if profile is None or not profile.enabled:
            return
        if profile.session_profile_id is None:
            raise ValueError("Profile belum punya session.")
        task = self.database.get_task(schedule.task_id)
        if task is None or not task.available:
            raise ValueError("Takeover task tidak tersedia.")
        session_profile = self.database.get_session_profile(profile.session_profile_id)
        if session_profile is None or not session_profile.available:
            raise ValueError("Session profile tidak tersedia.")
        if self._session_in_use(session_profile.id, exclude_profile_id=profile.id):
            raise ValueError("Session sedang dipakai profile lain.")
        if profile.id in self._active_profiles:
            await self._stop_profile_process_locked(profile.id, "profile takeover", notify=True)
        await self._start_profile_task_locked(
            profile,
            task,
            session_profile,
            mode="TAKEOVER",
            reason=reason,
            restart_count=0,
            profile_schedule_id=schedule.id,
            duration_minutes=schedule.duration_minutes,
        )

    async def _start_profile_task_locked(
        self,
        profile: ProfileRecord,
        task: TaskRecord,
        session_profile: SessionProfile,
        *,
        mode: str,
        reason: str,
        restart_count: int,
        profile_schedule_id: int | None,
        duration_minutes: int | None,
    ) -> None:
        pending = self._pending_profile_restarts.pop(profile.id, None)
        if pending is not None:
            pending.cancel()

        run_id = uuid.uuid4().hex
        env = self._build_task_env(
            task,
            session_profile,
            run_id=run_id,
            profile=profile,
            profile_mode=mode,
            profile_schedule_id=profile_schedule_id,
        )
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
        process = await asyncio.create_subprocess_exec(*command, **spawn_kwargs)
        active = ActiveProfileRun(
            profile=profile,
            task=task,
            session_profile=session_profile,
            process=process,
            run_id=run_id,
            started_at=started_at,
            mode=mode,
            restart_count=restart_count,
            log_path=log_path,
            log_handle=log_handle,
            profile_schedule_id=profile_schedule_id,
            duration_minutes=duration_minutes,
        )
        self._active_profiles[profile.id] = active
        self.database.update_task(
            task.id,
            last_run_at=started_at.isoformat(),
            total_restarts=(task.total_restarts or 0) + restart_count,
        )
        self.database.add_event(
            level="INFO",
            kind="profile_task_started",
            task_id=task.id,
            task_name=task.name,
            message=f"Started {task.name} for profile {profile.name} ({mode}).",
            details={
                "profile_id": profile.id,
                "profile_name": profile.name,
                "pid": process.pid,
                "mode": mode,
                "reason": reason,
                "profile_schedule_id": profile_schedule_id,
            },
        )
        self._persist_profile_runtime_locked(active, status="running", last_error=None)
        await self._notify(
            notice(
                "run",
                "Profile task started",
                [
                    kv("Profile", profile.name, code_style=True),
                    kv("Task", task.name, code_style=True),
                    kv("Mode", mode, code_style=True),
                    kv("PID", process.pid, code_style=True),
                    kv("Session", session_profile.name, code_style=True),
                ],
            )
        )
        active.watcher_task = asyncio.create_task(self._watch_profile_process(active))
        if mode == "TAKEOVER" and duration_minutes:
            active.timeout_task = asyncio.create_task(self._profile_takeover_timeout(profile.id, run_id, duration_minutes))

    async def _stop_profile_process_locked(self, profile_id: int, reason: str, *, notify: bool) -> None:
        active = self._active_profiles.get(profile_id)
        if active is None:
            profile = self.database.get_profile(profile_id)
            self.database.clear_profile_runtime_state(
                profile_id,
                profile_name=profile.name if profile else None,
                status="idle",
            )
            return

        pending = self._pending_profile_restarts.pop(profile_id, None)
        if pending is not None:
            pending.cancel()
        if active.timeout_task is not None:
            active.timeout_task.cancel()

        active.intentional_stop = True
        active.stop_reason = reason
        self._persist_profile_runtime_locked(active, status="stopping", last_error=None)

        process = active.process
        await self._signal_process(process, signal_name="SIGINT", timeout_seconds=10)
        if process.returncode is None:
            await self._signal_process(process, signal_name="SIGTERM", timeout_seconds=5)
        if process.returncode is None:
            process.kill()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(process.wait(), timeout=5)
        await self._finalize_profile_exit_locked(active, process.returncode, notify=notify)

    async def _watch_profile_process(self, active: ActiveProfileRun) -> None:
        return_code = await active.process.wait()
        async with self._lock:
            current = self._active_profiles.get(active.profile.id)
            if current is None or current.run_id != active.run_id:
                self._close_log_handle(active)
                return
            await self._finalize_profile_exit_locked(active, return_code, notify=not active.intentional_stop)

    async def _profile_takeover_timeout(self, profile_id: int, run_id: str, duration_minutes: int) -> None:
        try:
            await asyncio.sleep(duration_minutes * 60)
            async with self._lock:
                active = self._active_profiles.get(profile_id)
                if active is None or active.run_id != run_id or active.mode != "TAKEOVER":
                    return
                await self._stop_profile_process_locked(profile_id, "takeover duration finished", notify=True)
        except asyncio.CancelledError:
            return

    async def _finalize_profile_exit_locked(
        self,
        active: ActiveProfileRun,
        return_code: int | None,
        *,
        notify: bool,
    ) -> None:
        current = self._active_profiles.get(active.profile.id)
        if current is None or current.run_id != active.run_id:
            self._close_log_handle(active)
            return
        self._active_profiles.pop(active.profile.id, None)
        if active.timeout_task is not None:
            active.timeout_task.cancel()
        self._close_log_handle(active)
        self.database.update_task(active.task.id, last_exit_code=return_code)

        if active.intentional_stop:
            level = "INFO"
            kind = "profile_task_stopped"
            message = f"Stopped {active.task.name} for profile {active.profile.name}: {active.stop_reason or 'requested'}."
        elif return_code == 0:
            level = "INFO"
            kind = "profile_task_finished"
            message = f"{active.task.name} finished for profile {active.profile.name}."
        else:
            level = "ERROR"
            kind = "profile_task_crashed"
            message = f"{active.task.name} crashed for profile {active.profile.name} with code {return_code}."

        self.database.add_event(
            level=level,
            kind=kind,
            task_id=active.task.id,
            task_name=active.task.name,
            message=message,
            details={
                "profile_id": active.profile.id,
                "profile_name": active.profile.name,
                "mode": active.mode,
                "return_code": return_code,
                "reason": active.stop_reason,
            },
        )

        should_return_to_default = (
            active.mode == "TAKEOVER"
            and (not active.intentional_stop or active.stop_reason == "takeover duration finished")
        )
        if should_return_to_default:
            self.database.clear_profile_runtime_state(
                active.profile.id,
                profile_name=active.profile.name,
                status="returning_default",
                last_error=None if return_code == 0 or active.intentional_stop else message,
            )
            if notify:
                await self._notify(
                    notice(
                        "info" if return_code == 0 or active.intentional_stop else "warning",
                        "Takeover selesai",
                        [
                            kv("Profile", active.profile.name, code_style=True),
                            kv("Task", active.task.name, code_style=True),
                            kv("Exit code", return_code, code_style=True),
                            kv("Next", "default task", code_style=True),
                        ],
                    )
                )
            with contextlib.suppress(ValueError):
                await self._start_profile_default_locked(active.profile.id, reason="return_to_default")
            return

        if active.intentional_stop:
            self.database.clear_profile_runtime_state(active.profile.id, profile_name=active.profile.name, status="idle")
            return

        should_restart = bool(active.task.auto_restart and active.profile.enabled)
        if should_restart:
            restart_count = active.restart_count + 1
            delay_seconds = BACKOFF_DELAYS[min(restart_count - 1, len(BACKOFF_DELAYS) - 1)]
            self.database.set_profile_runtime_state(
                profile_id=active.profile.id,
                profile_name=active.profile.name,
                active_task_id=active.task.id,
                active_task_name=active.task.name,
                profile_schedule_id=None,
                run_id=None,
                pid=None,
                started_at=None,
                mode=active.mode,
                status="restart_pending",
                restart_count=restart_count,
                last_error=message,
            )
            if notify:
                await self._notify(
                    notice(
                        "warning",
                        "Default task crashed",
                        [
                            kv("Profile", active.profile.name, code_style=True),
                            kv("Task", active.task.name, code_style=True),
                            kv("Restart", f"{delay_seconds}s", code_style=True),
                        ],
                    )
                )
            self._pending_profile_restarts[active.profile.id] = asyncio.create_task(
                self._restart_profile_default_after_delay(active.profile.id, restart_count, delay_seconds)
            )
            return

        self.database.clear_profile_runtime_state(
            active.profile.id,
            profile_name=active.profile.name,
            status="error",
            last_error=message,
        )

    async def _restart_profile_default_after_delay(
        self,
        profile_id: int,
        restart_count: int,
        delay_seconds: int,
    ) -> None:
        try:
            await asyncio.sleep(delay_seconds)
            async with self._lock:
                self._pending_profile_restarts.pop(profile_id, None)
                if profile_id in self._active_profiles:
                    return
                with contextlib.suppress(ValueError):
                    await self._start_profile_default_locked(
                        profile_id,
                        reason="auto_restart",
                        restart_count=restart_count,
                    )
        except asyncio.CancelledError:
            return

    def _session_in_use(self, session_profile_id: int, *, exclude_profile_id: int | None = None) -> bool:
        if self._active is not None and self._active.task.session_profile_id == session_profile_id:
            return True
        for profile_id, active in self._active_profiles.items():
            if exclude_profile_id is not None and profile_id == exclude_profile_id:
                continue
            if active.session_profile.id == session_profile_id:
                return True
        return False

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
        profile: ProfileRecord | None = None,
        profile_mode: str | None = None,
        profile_schedule_id: int | None = None,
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
        task_api_id = session_profile.api_id if session_profile and session_profile.api_id else self.settings.controller_api_id
        task_api_hash = (
            session_profile.api_hash
            if session_profile and session_profile.api_hash
            else self.settings.controller_api_hash
        )
        env["TG_API_ID"] = str(task_api_id) if task_api_id else ""
        env["TG_API_HASH"] = task_api_hash or ""
        env["PROFILE_ID"] = str(profile.id) if profile else ""
        env["PROFILE_NAME"] = profile.name if profile else ""
        env["PROFILE_MODE"] = profile_mode or ""
        env["PROFILE_SCHEDULE_ID"] = str(profile_schedule_id) if profile_schedule_id is not None else ""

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

    def _persist_profile_runtime_locked(
        self,
        active: ActiveProfileRun,
        *,
        status: str,
        last_error: str | None,
    ) -> None:
        self.database.set_profile_runtime_state(
            profile_id=active.profile.id,
            profile_name=active.profile.name,
            active_task_id=active.task.id,
            active_task_name=active.task.name,
            profile_schedule_id=active.profile_schedule_id,
            run_id=active.run_id,
            pid=active.process.pid,
            started_at=active.started_at.isoformat(),
            mode=active.mode,
            status=status,
            restart_count=active.restart_count,
            last_error=last_error,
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
