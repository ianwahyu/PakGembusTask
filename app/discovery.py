from __future__ import annotations

import shutil
from pathlib import Path

from app.models import DiscoveredSession, DiscoveredTask

TASK_EXTENSIONS = {".py", ".sh", ".bash", ".js", ".ts", ".rb", ".pl", ".lua", ".exe", ".bat", ".cmd", ".ps1"}

SKIP_DIRECTORIES = {"__pycache__", ".git", ".venv", "venv", "node_modules", "__pypackages__"}


def discover_tasks(tasks_dir: Path) -> list[DiscoveredTask]:
    tasks: list[DiscoveredTask] = []
    if not tasks_dir.is_dir():
        return tasks

    for path in sorted(tasks_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.name.startswith("."):
            continue
        if any(skip in path.parts for skip in SKIP_DIRECTORIES):
            continue

        ext = path.suffix.lower()
        has_known_ext = ext in TASK_EXTENSIONS
        is_executable = shutil.which(str(path)) is not None or _is_unix_executable(path)

        if not has_known_ext and not is_executable:
            continue

        relative_path = path.relative_to(tasks_dir).as_posix()
        tasks.append(DiscoveredTask(relative_path=relative_path, absolute_path=path.resolve()))

    return tasks


def _is_unix_executable(path: Path) -> bool:
    if not hasattr(path, "stat"):
        return False
    try:
        return path.stat().st_mode & 0o111 != 0
    except (OSError, AttributeError):
        return False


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
    dot_idx = safe_name.rfind(".")
    if dot_idx > 0:
        ext = safe_name[dot_idx:].lower()
        if ext in TASK_EXTENSIONS or len(ext) <= 5:
            safe_name = safe_name[:dot_idx]
    return f"{safe_name}.log"

