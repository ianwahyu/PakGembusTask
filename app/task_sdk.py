from __future__ import annotations

import asyncio
import logging
import os
import signal
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class TaskContext:
    task_name: str
    run_id: str
    session_profile: str | None
    session_path: Path | None
    api_id: int | None
    api_hash: str | None
    log_path: Path | None


def load_task_context() -> TaskContext:
    session_path_raw = os.getenv("TASK_SESSION_PATH", "").strip()
    api_id_raw = os.getenv("TG_API_ID", "").strip()
    log_path_raw = os.getenv("TASK_LOG_PATH", "").strip()

    return TaskContext(
        task_name=os.getenv("TASK_NAME", "").strip(),
        run_id=os.getenv("TASK_RUN_ID", "").strip(),
        session_profile=os.getenv("TASK_SESSION_PROFILE", "").strip() or None,
        session_path=Path(session_path_raw).resolve() if session_path_raw else None,
        api_id=int(api_id_raw) if api_id_raw else None,
        api_hash=os.getenv("TG_API_HASH", "").strip() or None,
        log_path=Path(log_path_raw).resolve() if log_path_raw else None,
    )


def build_task_logger(name: str = "task") -> logging.Logger:
    return logging.getLogger(name)


class GracefulStop:
    def __init__(self) -> None:
        self._event = asyncio.Event()

    @property
    def is_stopped(self) -> bool:
        return self._event.is_set()

    async def wait(self) -> None:
        await self._event.wait()

    def stop(self) -> None:
        self._event.set()

    def install(self) -> None:
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(signum, self.stop)
            except NotImplementedError:
                signal.signal(signum, lambda _sig, _frame: self.stop())


def build_telethon_client(context: TaskContext):
    from telethon import TelegramClient

    if context.session_path is None:
        raise RuntimeError("TASK_SESSION_PATH is required for Telethon task")
    if context.api_id is None or not context.api_hash:
        raise RuntimeError("TG_API_ID and TG_API_HASH are required for Telethon task")
    return TelegramClient(str(context.session_path), context.api_id, context.api_hash)

