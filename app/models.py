from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(slots=True)
class DiscoveredTask:
    relative_path: str
    absolute_path: Path


@dataclass(slots=True)
class DiscoveredSession:
    name: str
    relative_path: str
    absolute_path: Path


@dataclass(slots=True)
class SessionProfile:
    id: int
    name: str
    relative_path: str
    api_id: int | None
    api_hash: str | None
    active: bool
    available: bool
    last_seen_at: str | None
    created_at: str
    updated_at: str


@dataclass(slots=True)
class TaskRecord:
    id: int
    name: str
    relative_path: str
    task_type: str
    enabled: bool
    available: bool
    daily_time: str | None
    schedule_enabled: bool
    order_index: int
    session_profile_id: int | None
    session_profile_name: str | None
    auto_restart: bool
    last_seen_at: str | None
    created_at: str
    updated_at: str
    runner: str | None = None
    entry_command: str | None = None
    entry_args_json: str | None = None
    working_dir: str | None = None
    last_run_at: str | None = None
    last_exit_code: int | None = None
    total_restarts: int = 0


@dataclass(slots=True)
class RuntimeState:
    active_task_id: int | None
    active_task_name: str | None
    run_id: str | None
    pid: int | None
    started_at: str | None
    reason: str | None
    status: str | None
    restart_count: int
    last_error: str | None
    next_schedule_at: str | None
    next_schedule_task_id: int | None
    next_schedule_task_name: str | None
    scheduler_status: str
    updated_at: str


@dataclass(slots=True)
class EventRecord:
    id: int
    created_at: str
    level: str
    kind: str
    task_id: int | None
    task_name: str | None
    message: str
    details_json: str | None


@dataclass(slots=True)
class TaskConfig:
    task_id: int
    key: str
    value: str
    updated_at: str


@dataclass(slots=True)
class ProfileRecord:
    id: int
    name: str
    session_profile_id: int | None
    session_profile_name: str | None
    default_task_id: int | None
    default_task_name: str | None
    enabled: bool
    schedule_enabled: bool
    created_at: str
    updated_at: str


@dataclass(slots=True)
class ProfileScheduleRecord:
    id: int
    profile_id: int
    profile_name: str | None
    task_id: int
    task_name: str | None
    daily_time: str
    duration_minutes: int
    enabled: bool
    order_index: int
    created_at: str
    updated_at: str


@dataclass(slots=True)
class ProfileRuntimeRecord:
    profile_id: int
    profile_name: str | None
    active_task_id: int | None
    active_task_name: str | None
    profile_schedule_id: int | None
    run_id: str | None
    pid: int | None
    started_at: str | None
    mode: str | None
    status: str
    restart_count: int
    last_error: str | None
    updated_at: str


@dataclass(slots=True)
class SlotWinner:
    task: TaskRecord
    anchor_at: datetime


@dataclass(slots=True)
class NextSchedule:
    task: TaskRecord
    scheduled_at: datetime
