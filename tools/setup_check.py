from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REQUIRED_ENV = [
    "BOT_TOKEN",
    "CONTROLLER_API_ID",
    "CONTROLLER_API_HASH",
    "WHITELIST_USER_IDS",
]
OPTIONAL_DIRS = ["tasks", "sessions", "logs", "data"]
DEPENDENCIES = {
    "Telethon": "telethon",
    "APScheduler": "apscheduler",
    "python-dotenv": "dotenv",
    "requests": "requests",
    "emoji": "emoji",
}


class Reporter:
    def __init__(self) -> None:
        self.errors = 0
        self.warnings = 0

    def ok(self, message: str) -> None:
        print(f"[OK] {message}")

    def warn(self, message: str) -> None:
        self.warnings += 1
        print(f"[WARN] {message}")

    def error(self, message: str) -> None:
        self.errors += 1
        print(f"[ERROR] {message}")


def parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", maxsplit=1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def check_python(reporter: Reporter) -> None:
    version = sys.version_info
    label = f"{version.major}.{version.minor}.{version.micro}"
    if version < (3, 10):
        reporter.error(f"Python {label} terdeteksi. Project butuh Python 3.10+.")
        return
    reporter.ok(f"Python {label}")


def check_dependencies(reporter: Reporter) -> None:
    missing: list[str] = []
    for label, module_name in DEPENDENCIES.items():
        if importlib.util.find_spec(module_name) is None:
            missing.append(label)
        else:
            reporter.ok(f"Dependency tersedia: {label}")

    if missing:
        reporter.error("Dependency belum lengkap: " + ", ".join(missing))
        reporter.warn("Jalankan: pip install -r requirements.txt")


def check_env(reporter: Reporter) -> None:
    env_path = ROOT / ".env"
    example_path = ROOT / ".env.example"

    if not example_path.exists():
        reporter.warn(".env.example tidak ditemukan.")
    else:
        reporter.ok(".env.example tersedia")

    if not env_path.exists():
        reporter.error(".env belum ada.")
        reporter.warn("Buat dari template: copy .env.example .env")
        reporter.warn("Linux/macOS: cp .env.example .env")
        return

    reporter.ok(".env tersedia")
    values = parse_env(env_path)

    for key in REQUIRED_ENV:
        value = values.get(key, "").strip()
        if value:
            reporter.ok(f"{key} sudah diisi")
        else:
            reporter.error(f"{key} masih kosong di .env")

    timezone = values.get("DEFAULT_TIMEZONE", "Asia/Jakarta").strip() or "Asia/Jakarta"
    reporter.ok(f"Timezone: {timezone}")


def check_directories(reporter: Reporter) -> None:
    for dirname in OPTIONAL_DIRS:
        path = ROOT / dirname
        if path.exists():
            reporter.ok(f"Folder {dirname}/ tersedia")
            continue
        path.mkdir(parents=True, exist_ok=True)
        reporter.warn(f"Folder {dirname}/ belum ada, sudah dibuat.")

    task_logs = ROOT / "logs" / "tasks"
    if task_logs.exists():
        reporter.ok("Folder logs/tasks/ tersedia")
    else:
        task_logs.mkdir(parents=True, exist_ok=True)
        reporter.warn("Folder logs/tasks/ belum ada, sudah dibuat.")


def check_project_files(reporter: Reporter) -> None:
    important_files = [
        "run_bot.py",
        "requirements.txt",
        "app/controller.py",
        "app/runtime.py",
        "app/task_sdk.py",
        "examples/contoh_telethon_task.py",
    ]
    for relative in important_files:
        path = ROOT / relative
        if path.exists():
            reporter.ok(f"File tersedia: {relative}")
        else:
            reporter.error(f"File hilang: {relative}")


def check_sessions_and_tasks(reporter: Reporter) -> None:
    sessions = sorted((ROOT / "sessions").glob("*.session"))
    if sessions:
        reporter.ok(f"Session ditemukan: {len(sessions)} file .session")
    else:
        reporter.warn("Belum ada file .session di sessions/.")
        reporter.warn("Taruh session Telethon di sessions/, lalu tekan Refresh di bot.")

    tasks = [
        path
        for path in sorted((ROOT / "tasks").glob("*.py"))
        if not path.name.startswith(".")
    ]
    if tasks:
        reporter.ok(f"Task Python ditemukan: {len(tasks)} file")
    else:
        reporter.warn("Belum ada task .py di tasks/.")
        reporter.warn("Copy contoh: copy examples\\contoh_telethon_task.py tasks\\my_task.py")


def print_next_steps(reporter: Reporter) -> None:
    print("")
    print("Ringkasan")
    print("-" * 40)
    print(f"Errors : {reporter.errors}")
    print(f"Warnings: {reporter.warnings}")
    print("")

    if reporter.errors:
        print("Langkah berikutnya:")
        print("1. Perbaiki item [ERROR] di atas.")
        print("2. Jalankan lagi: python tools/setup_check.py")
        print("3. Setelah bersih, jalankan: python run_bot.py")
        return

    print("Langkah berikutnya:")
    print("1. Jalankan controller: python run_bot.py")
    print("2. Buka bot Telegram dan kirim /start")
    print("3. Tekan Refresh, lalu setup task dari menu Tasks")


def main() -> int:
    reporter = Reporter()
    print("Pak Gembus Task Controller - Setup Check")
    print("=" * 40)
    check_python(reporter)
    check_dependencies(reporter)
    check_env(reporter)
    check_directories(reporter)
    check_project_files(reporter)
    check_sessions_and_tasks(reporter)
    print_next_steps(reporter)
    return 1 if reporter.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
