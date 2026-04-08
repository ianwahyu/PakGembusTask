from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


class SettingsError(RuntimeError):
    pass


@dataclass(slots=True)
class Settings:
    base_dir: Path
    bot_token: str
    controller_api_id: int
    controller_api_hash: str
    whitelist_user_ids: set[int]
    default_timezone: str
    python_bin: str
    tasks_dir: Path
    sessions_dir: Path
    logs_dir: Path
    data_dir: Path

    @property
    def timezone(self) -> ZoneInfo:
        return ZoneInfo(self.default_timezone)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "controller.sqlite3"

    @property
    def controller_log_path(self) -> Path:
        return self.logs_dir / "controller.log"

    @property
    def task_logs_dir(self) -> Path:
        return self.logs_dir / "tasks"

    @property
    def controller_session_path(self) -> Path:
        return self.data_dir / "controller_bot"

    def ensure_directories(self) -> None:
        for path in (self.tasks_dir, self.sessions_dir, self.logs_dir, self.data_dir, self.task_logs_dir):
            path.mkdir(parents=True, exist_ok=True)

    def validate_runtime(self) -> None:
        missing: list[str] = []
        if not self.bot_token:
            missing.append("BOT_TOKEN")
        if not self.controller_api_id:
            missing.append("CONTROLLER_API_ID")
        if not self.controller_api_hash:
            missing.append("CONTROLLER_API_HASH")
        if not self.whitelist_user_ids:
            missing.append("WHITELIST_USER_IDS")
        if missing:
            raise SettingsError(f"Missing required configuration: {', '.join(missing)}")


def _parse_int_csv(raw: str) -> set[int]:
    values: set[int] = set()
    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            continue
        try:
            values.add(int(piece))
        except ValueError as exc:
            raise SettingsError(f"Invalid Telegram user ID in WHITELIST_USER_IDS: {piece}") from exc
    return values


def _resolve_dir(base_dir: Path, raw: str | None, default_name: str) -> Path:
    value = (raw or default_name).strip() or default_name
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate.resolve()


def load_settings(base_dir: Path | None = None) -> Settings:
    root = (base_dir or Path.cwd()).resolve()
    load_dotenv(root / ".env")

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    controller_api_id_raw = os.getenv("CONTROLLER_API_ID", "").strip()
    controller_api_hash = os.getenv("CONTROLLER_API_HASH", "").strip()
    whitelist_user_ids = _parse_int_csv(os.getenv("WHITELIST_USER_IDS", ""))
    default_timezone = os.getenv("DEFAULT_TIMEZONE", "Asia/Jakarta").strip() or "Asia/Jakarta"
    python_bin = os.getenv("PYTHON_BIN", sys.executable).strip() or sys.executable

    try:
        controller_api_id = int(controller_api_id_raw) if controller_api_id_raw else 0
    except ValueError as exc:
        raise SettingsError("CONTROLLER_API_ID must be an integer") from exc

    settings = Settings(
        base_dir=root,
        bot_token=bot_token,
        controller_api_id=controller_api_id,
        controller_api_hash=controller_api_hash,
        whitelist_user_ids=whitelist_user_ids,
        default_timezone=default_timezone,
        python_bin=python_bin,
        tasks_dir=_resolve_dir(root, os.getenv("TASKS_DIR"), "tasks"),
        sessions_dir=_resolve_dir(root, os.getenv("SESSIONS_DIR"), "sessions"),
        logs_dir=_resolve_dir(root, os.getenv("LOGS_DIR"), "logs"),
        data_dir=_resolve_dir(root, os.getenv("DATA_DIR"), "data"),
    )
    settings.ensure_directories()
    return settings

