from __future__ import annotations

from pathlib import Path

from app.models import DiscoveredSession, DiscoveredTask


def discover_tasks(tasks_dir: Path) -> list[DiscoveredTask]:
    tasks: list[DiscoveredTask] = []
    for path in sorted(tasks_dir.rglob("*.py")):
        if path.name.startswith("."):
            continue
        if "__pycache__" in path.parts:
            continue
        relative_path = path.relative_to(tasks_dir).as_posix()
        tasks.append(DiscoveredTask(relative_path=relative_path, absolute_path=path.resolve()))
    return tasks


def discover_sessions(sessions_dir: Path) -> list[DiscoveredSession]:
    sessions: list[DiscoveredSession] = []
    for path in sorted(sessions_dir.rglob("*.session")):
        if path.name.startswith("."):
            continue
        relative_path = path.relative_to(sessions_dir).as_posix()
        sessions.append(
            DiscoveredSession(
                name=path.stem,
                relative_path=relative_path,
                absolute_path=path.resolve(),
            )
        )
    return sessions


def task_log_filename(task_name: str) -> str:
    safe_name = task_name.replace("/", "__").replace("\\", "__")
    if safe_name.lower().endswith(".py"):
        safe_name = safe_name[:-3]
    return f"{safe_name}.log"

