from __future__ import annotations

import asyncio
import json
import logging
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime

from telethon import Button, TelegramClient, events
from telethon.errors.rpcerrorlist import MessageNotModifiedError

from app.config import SettingsError, load_settings
from app.database import Database
from app.discovery import task_log_filename
from app.logging_utils import setup_logging, tail_file
from app.models import TaskRecord
from app.runtime import TaskRuntimeManager
from app.schedule_logic import format_local_date, next_schedule, schedule_lines, validate_daily_time, winner_for_now
from app.ui_text import EMOJI, bold, code, escape_md, hint, join_lines, kv, notice, screen_title, section, status_line

PAGE_SIZE = 6
EVENT_PAGE_SIZE = 8
SEPARATOR = "\u2501" * 20
MARKDOWN_PARSE_MODE = "md"


@dataclass(slots=True)
class PromptState:
    kind: str
    target_id: int | None
    return_view: str
    extra: str | None = None


class ControllerApp:
    def __init__(self) -> None:
        self.settings = load_settings()
        self.settings.validate_runtime()
        self.logger = setup_logging(self.settings.controller_log_path)
        self.database = Database(self.settings.db_path)
        self.database.initialize()
        self.database.bootstrap_allowed_users(self.settings.whitelist_user_ids)
        self.runtime = TaskRuntimeManager(self.settings, self.database)
        self.runtime.set_notifier(self.notify_admins)
        self.client = TelegramClient(
            str(self.settings.controller_session_path),
            self.settings.controller_api_id,
            self.settings.controller_api_hash,
        )
        self.prompts: dict[int, PromptState] = {}
        self._register_handlers()

    def _register_handlers(self) -> None:
        @self.client.on(events.NewMessage(incoming=True))
        async def on_message(event: events.NewMessage.Event) -> None:
            await self.handle_message(event)

        @self.client.on(events.CallbackQuery())
        async def on_callback(event: events.CallbackQuery.Event) -> None:
            await self.handle_callback(event)

    async def start(self) -> None:
        await self.client.start(bot_token=self.settings.bot_token)
        await self.runtime.start()
        me = await self.client.get_me()
        self.logger.info("Controller bot ready: @%s", getattr(me, "username", "unknown"))

    async def stop(self) -> None:
        await self.runtime.shutdown()
        await self.client.disconnect()
        self.database.close()

    async def run_forever(self) -> None:
        await self.start()
        try:
            await self.client.run_until_disconnected()
        finally:
            await self.stop()

    async def notify_admins(self, message: str) -> None:
        for user_id in self.database.list_allowed_users():
            with suppress(Exception):
                await self.client.send_message(user_id, message, parse_mode=MARKDOWN_PARSE_MODE)

    async def handle_message(self, event: events.NewMessage.Event) -> None:
        text = (event.raw_text or "").strip()
        if not text:
            return

        if not await self._authorize_event(event):
            return

        if text.startswith("/cancel"):
            self.prompts.pop(event.sender_id, None)
            await self._reply(event, notice("info", "Prompt dibatalkan"))
            return

        if await self._handle_prompt(event, text):
            return

        if text.startswith("/start") or text.startswith("/status"):
            await self._show_dashboard(event)
            return

        if text.startswith("/refresh"):
            await self._refresh_runtime()
            await self._reply(
                event,
                notice("refresh", "Folder berhasil di-refresh", [kv("Status", "task & session diperbarui")]),
            )
            await self._show_dashboard(event)
            return

        if text.startswith("/stop"):
            await self.runtime.stop_active_task(reason=f"manual stop by {event.sender_id}")
            await self._reply(event, notice("stop", "Task aktif dihentikan"))
            await self._show_dashboard(event)
            return

        if text.startswith("/pause"):
            await self.runtime.pause_scheduler()
            await self._reply(event, notice("paused", "Scheduler di-pause"))
            await self._show_dashboard(event)
            return

        if text.startswith("/resume"):
            await self.runtime.resume_scheduler()
            await self._reply(event, notice("success", "Scheduler di-resume"))
            await self._show_dashboard(event)
            return

        if text.startswith("/run "):
            task_name = text.split(maxsplit=1)[1].strip()
            task = self.database.get_task_by_name(task_name)
            if task is None:
                await self._reply(
                    event,
                    notice("warning", "Task tidak ditemukan", [kv("Task", task_name, code_style=True)]),
                )
                return
            try:
                await self.runtime.run_task_now(task.id)
            except ValueError as exc:
                await self._reply(event, notice("warning", "Task gagal dijalankan", [escape_md(str(exc))]))
                return
            await self._reply(
                event,
                notice("run", "Task dijalankan", [kv("Task", task.name, code_style=True)]),
            )
            await self._show_dashboard(event)
            return

        await self._reply(
            event,
            notice(
                "warning",
                "Command tidak dikenal",
                [escape_md("Gunakan /start, /status, /refresh, /run <task>, /stop, /pause, /resume, atau /cancel.")],
            ),
        )

    async def handle_callback(self, event: events.CallbackQuery.Event) -> None:
        if not await self._authorize_event(event):
            return

        data = event.data.decode("utf-8")
        if data == "noop":
            await event.answer()
            return

        if data == "nav:home":
            await self._show_dashboard(event)
            return
        if data == "nav:help":
            await self._show_help(event)
            return
        if data.startswith("help:page:"):
            await self._show_help_page(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data == "act:refresh":
            await self._refresh_runtime()
            await self._show_dashboard(event, notice="Folder task/session berhasil di-refresh.")
            return
        if data == "sched:pause":
            await self.runtime.pause_scheduler()
            await self._show_dashboard(event, notice="Scheduler di-pause.")
            return
        if data == "sched:resume":
            await self.runtime.resume_scheduler()
            await self._show_dashboard(event, notice="Scheduler di-resume.")
            return
        if data == "nav:quickrun":
            await self._show_quick_run(event)
            return
        if data.startswith("nav:tasks:"):
            await self._show_tasks_page(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data.startswith("nav:sched:"):
            await self._show_schedule_page(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data.startswith("nav:schedadv:"):
            await self._show_schedule_order_page(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data.startswith("nav:sess:"):
            await self._show_sessions_page(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data == "nav:logs":
            await self._show_logs_page(event)
            return
        if data.startswith("nav:users:"):
            await self._show_users_page(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data.startswith("task:view:"):
            await self._show_task_detail(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data == "task:new_command":
            self.prompts[event.sender_id] = PromptState(kind="task_create_name", target_id=None, return_view="tasks")
            await event.answer("Kirim nama task command baru.", alert=True)
            return
        if data.startswith("task:toggle:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            task = self.database.get_task(task_id)
            if task is not None:
                self.database.update_task(task.id, enabled=not task.enabled)
                await self._refresh_runtime()
                await self.runtime.reconcile_schedule()
            await self._show_task_detail(event, task_id, notice="Status task diperbarui.")
            return
        if data.startswith("task:auto:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            task = self.database.get_task(task_id)
            if task is not None:
                self.database.update_task(task.id, auto_restart=not task.auto_restart)
            await self._show_task_detail(event, task_id, notice="Auto-restart diperbarui.")
            return
        if data.startswith("task:schedule_toggle:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            task = self.database.get_task(task_id)
            if task is not None:
                self.database.update_task(task.id, schedule_enabled=not task.schedule_enabled)
                await self._refresh_runtime()
                await self.runtime.reconcile_schedule()
            await self._show_task_detail(event, task_id, notice="Status schedule task diperbarui.")
            return
        if data.startswith("sched:toggle:"):
            _, _, task_id_raw, page_raw = data.split(":")
            task_id = int(task_id_raw)
            page = int(page_raw)
            task = self.database.get_task(task_id)
            if task is not None:
                self.database.update_task(task.id, schedule_enabled=not task.schedule_enabled)
                await self._refresh_runtime()
                await self.runtime.reconcile_schedule()
            await self._show_schedule_page(event, page, notice="Status schedule task diperbarui.")
            return
        if data.startswith("task:time:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            self.prompts[event.sender_id] = PromptState(kind="task_time", target_id=task_id, return_view=f"task:{task_id}")
            await event.answer("Kirim HH:MM atau 'off' untuk menghapus jadwal.", alert=True)
            return
        if data.startswith("sched:time:"):
            _, _, task_id_raw, page_raw = data.split(":")
            task_id = int(task_id_raw)
            page = int(page_raw)
            self.prompts[event.sender_id] = PromptState(kind="task_time", target_id=task_id, return_view=f"schedule:{page}")
            await event.answer("Kirim HH:MM atau 'off' untuk menghapus jadwal.", alert=True)
            return
        if data.startswith("task:runner:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            self.prompts[event.sender_id] = PromptState(kind="task_runner", target_id=task_id, return_view=f"task:{task_id}")
            await event.answer("Kirim runner (contoh: bash, node, python3) atau 'auto' / 'off'.", alert=True)
            return
        if data.startswith("task:run:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            try:
                await self.runtime.run_task_now(task_id)
                await self._show_task_detail(event, task_id, notice="Task dijalankan sekarang.")
            except ValueError as exc:
                await self._show_task_detail(event, task_id, notice=str(exc))
            return
        if data == "task:confirm_stop_active":
            runtime = self.runtime.runtime_state()
            if runtime.active_task_id is not None:
                await self._show_stop_confirm(event, runtime.active_task_id)
            else:
                await self._show_dashboard(event, notice="Tidak ada task aktif.")
            return
        if data.startswith("task:stop:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            await self._show_stop_confirm(event, task_id)
            return
        if data.startswith("task:do_stop:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            await self.runtime.stop_active_task(reason=f"manual stop by {event.sender_id}")
            await self._show_task_detail(event, task_id, notice="Task aktif dihentikan.")
            return
        if data.startswith("task:move:"):
            _, _, _, task_id_raw, direction = data.split(":")
            self.database.move_task(int(task_id_raw), direction)
            await self._refresh_runtime()
            await self.runtime.reconcile_schedule()
            await self._show_task_detail(event, int(task_id_raw), notice="Urutan task diperbarui.")
            return
        if data.startswith("schedadv:move:"):
            _, _, task_id_raw, direction, page_raw = data.split(":")
            self.database.move_task(int(task_id_raw), direction)
            await self._refresh_runtime()
            await self.runtime.reconcile_schedule()
            await self._show_schedule_order_page(event, int(page_raw), notice="Urutan task diperbarui.")
            return
        if data.startswith("task:sess:"):
            _, _, _, task_id_raw, page_raw = data.split(":")
            await self._show_session_picker(event, int(task_id_raw), int(page_raw))
            return
        if data.startswith("task:setsess:"):
            _, _, _, task_id_raw, session_id_raw = data.split(":")
            self.database.update_task(int(task_id_raw), session_profile_id=int(session_id_raw))
            await self._show_task_detail(event, int(task_id_raw), notice="Session profile di-assign.")
            return
        if data.startswith("task:clearsess:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            self.database.update_task(task_id, session_profile_id=None)
            await self._show_task_detail(event, task_id, notice="Session profile dilepas.")
            return
        if data.startswith("task:config:"):
            await self._show_task_config(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data.startswith("task:edit_command:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            self.prompts[event.sender_id] = PromptState(kind="task_edit_command", target_id=task_id, return_view=f"task:{task_id}")
            await event.answer("Kirim executable utama baru untuk task command ini.", alert=True)
            return
        if data.startswith("task:edit_args:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            self.prompts[event.sender_id] = PromptState(kind="task_edit_args", target_id=task_id, return_view=f"task:{task_id}")
            await event.answer("Kirim argumen dipisah dengan | atau 'none' untuk kosong.", alert=True)
            return
        if data.startswith("task:edit_workdir:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            self.prompts[event.sender_id] = PromptState(kind="task_edit_workdir", target_id=task_id, return_view=f"task:{task_id}")
            await event.answer("Kirim working directory baru atau 'default' untuk root project.", alert=True)
            return
        if data.startswith("task:config_add:"):
            task_id = int(data.rsplit(":", maxsplit=1)[1])
            self.prompts[event.sender_id] = PromptState(
                kind="config_add_key", target_id=task_id, return_view=f"config:{task_id}"
            )
            await event.answer("Kirim key config baru (contoh: TARGET_SPOT).", alert=True)
            return
        if data.startswith("task:config_edit:"):
            parts = data.split(":")
            task_id = int(parts[3])
            key = ":".join(parts[4:])
            self.prompts[event.sender_id] = PromptState(
                kind="config_edit_value", target_id=task_id, return_view=f"config:{task_id}", extra=key
            )
            await event.answer(f"Kirim value baru untuk {key}.", alert=True)
            return
        if data.startswith("task:config_del:"):
            parts = data.split(":")
            task_id = int(parts[3])
            key = ":".join(parts[4:])
            self.database.delete_task_config(task_id, key)
            await self._show_task_config(event, task_id, notice=f"Config '{key}' dihapus.")
            return
        if data.startswith("sess:view:"):
            await self._show_session_detail(event, int(data.rsplit(":", maxsplit=1)[1]))
            return
        if data.startswith("sess:cred:"):
            session_id = int(data.rsplit(":", maxsplit=1)[1])
            self.prompts[event.sender_id] = PromptState(kind="session_creds", target_id=session_id, return_view=f"sess:{session_id}")
            await event.answer("Kirim 'api_id api_hash' atau 'clear'.", alert=True)
            return
        if data.startswith("sess:toggle:"):
            session_id = int(data.rsplit(":", maxsplit=1)[1])
            profile = self.database.get_session_profile(session_id)
            if profile is not None:
                self.database.update_session_profile(session_id, active=not profile.active)
            await self._show_session_detail(event, session_id, notice="Status session diperbarui.")
            return
        if data == "user:add":
            self.prompts[event.sender_id] = PromptState(kind="user_add", target_id=None, return_view="users")
            await event.answer("Kirim Telegram user ID yang ingin ditambahkan.", alert=True)
            return
        if data.startswith("user:del:"):
            user_id = int(data.rsplit(":", maxsplit=1)[1])
            current = self.database.list_allowed_users()
            if len(current) <= 1 and user_id in current:
                await self._show_users_page(event, 0, notice="Tidak bisa menghapus user terakhir.")
                return
            self.database.remove_allowed_user(user_id)
            await self._show_users_page(event, 0, notice="User dihapus dari whitelist.")
            return
        if data == "log:controller":
            await self._show_text_blob(
                event,
                title="Controller log",
                body=tail_file(self.runtime.controller_log_path(), 50),
                back_view="logs",
            )
            return
        if data.startswith("log:task:"):
            parts = data.split(":")
            task_id = int(parts[2])
            lines = int(parts[3]) if len(parts) > 3 else 50
            task = self.database.get_task(task_id)
            if task is None:
                await self._show_logs_page(event, notice="Task tidak ditemukan.")
                return
            body = tail_file(self.runtime.task_log_path(task), lines)
            await self._show_log_blob(event, title=f"Task log: {task.name}", body=body, task_id=task.id, lines=lines)
            return
        if data.startswith("log:events:"):
            parts = data.split(":")
            level = parts[2] if len(parts) > 2 else ""
            page = int(parts[3]) if len(parts) > 3 else 0
            await self._show_events_page(event, level=level, page=page)
            return

        await event.answer("Aksi tidak dikenali.", alert=True)

    async def _authorize_event(self, event: events.common.EventCommon) -> bool:
        user_id = getattr(event, "sender_id", None)
        if user_id is None:
            return False
        if user_id in self.database.list_allowed_users():
            return True

        message = f"Unauthorized access attempt by user_id={user_id}"
        self.database.add_event(level="WARNING", kind="unauthorized_access", message=message)
        await self.notify_admins(
            notice(
                "warning",
                "Akses tidak diizinkan",
                [kv("User ID", user_id, code_style=True)],
            )
        )
        if isinstance(event, events.CallbackQuery.Event):
            await event.answer("Anda tidak diizinkan memakai bot ini.", alert=True)
        else:
            await self._reply(event, notice("warning", "Anda tidak diizinkan memakai bot ini"))
        return False

    async def _handle_prompt(self, event: events.NewMessage.Event, text: str) -> bool:
        state = self.prompts.get(event.sender_id)
        if state is None:
            return False

        try:
            if state.kind == "task_time":
                task_id = state.target_id
                assert task_id is not None
                normalized = text.lower()
                if normalized in {"off", "none", "clear"}:
                    self.database.update_task(task_id, daily_time=None)
                else:
                    if not validate_daily_time(text):
                        raise ValueError("Format harus HH:MM atau 'off'.")
                    self.database.update_task(task_id, daily_time=text)
                await self._refresh_runtime()
                await self.runtime.reconcile_schedule()
                self.prompts.pop(event.sender_id, None)
                await self._reply(event, notice("success", "Jadwal task diperbarui"))
                await self._open_view(event, state.return_view)
                return True

            if state.kind == "task_runner":
                task_id = state.target_id
                assert task_id is not None
                normalized = text.strip().lower()
                if normalized in {"off", "auto", "clear", "none"}:
                    self.database.update_task(task_id, runner=None)
                else:
                    runner_value = text.strip()
                    if not runner_value:
                        raise ValueError("Runner tidak boleh kosong.")
                    self.database.update_task(task_id, runner=runner_value)
                self.prompts.pop(event.sender_id, None)
                await self._reply(event, notice("success", "Runner task diperbarui"))
                await self._open_view(event, state.return_view)
                return True

            if state.kind == "task_create_name":
                name = text.strip()
                if not name:
                    raise ValueError("Nama task tidak boleh kosong.")
                payload = json.dumps({"name": name}, ensure_ascii=True)
                self.prompts[event.sender_id] = PromptState(
                    kind="task_create_command", target_id=None, return_view="tasks", extra=payload
                )
                await self._reply(
                    event,
                    notice(
                        "task",
                        "Langkah 2: executable utama",
                        [escape_md("Contoh: python atau C:\\Tools\\myjob.exe")],
                        hint_text="Kirim nama executable atau path lengkap.",
                    ),
                )
                return True

            if state.kind == "task_create_command":
                executable = text.strip()
                if not executable:
                    raise ValueError("Executable tidak boleh kosong.")
                payload = json.loads(state.extra or "{}")
                payload["entry_command"] = executable
                self.prompts[event.sender_id] = PromptState(
                    kind="task_create_args",
                    target_id=None,
                    return_view="tasks",
                    extra=json.dumps(payload, ensure_ascii=True),
                )
                await self._reply(
                    event,
                    notice(
                        "task",
                        "Langkah 3: argumen task",
                        [escape_md("Pisahkan argumen dengan | atau kirim none jika kosong.")],
                        hint_text="Contoh: `-m | http.server | 8080`",
                    ),
                )
                return True

            if state.kind == "task_create_args":
                payload = json.loads(state.extra or "{}")
                payload["entry_args_json"] = self._args_input_to_json(text)
                self.prompts[event.sender_id] = PromptState(
                    kind="task_create_workdir",
                    target_id=None,
                    return_view="tasks",
                    extra=json.dumps(payload, ensure_ascii=True),
                )
                await self._reply(
                    event,
                    notice(
                        "task",
                        "Langkah 4: working directory",
                        [escape_md("Kirim path folder kerja atau default untuk root project.")],
                        hint_text="Contoh: `tasks` atau `default`",
                    ),
                )
                return True

            if state.kind == "task_create_workdir":
                payload = json.loads(state.extra or "{}")
                working_dir = self._normalize_workdir_input(text)
                task_id = self.database.create_command_task(
                    name=str(payload["name"]),
                    entry_command=str(payload["entry_command"]),
                    entry_args_json=payload.get("entry_args_json"),
                    working_dir=working_dir,
                )
                self.prompts.pop(event.sender_id, None)
                await self._reply(
                    event,
                    notice("success", "Task command berhasil dibuat", [kv("Task", payload["name"], code_style=True)]),
                )
                await self._show_task_detail(event, task_id)
                return True

            if state.kind == "task_edit_command":
                task_id = state.target_id
                assert task_id is not None
                value = text.strip()
                if not value:
                    raise ValueError("Executable tidak boleh kosong.")
                self.database.update_task(task_id, entry_command=value)
                self.prompts.pop(event.sender_id, None)
                await self._reply(event, notice("success", "Executable task command diperbarui"))
                await self._open_view(event, state.return_view)
                return True

            if state.kind == "task_edit_args":
                task_id = state.target_id
                assert task_id is not None
                self.database.update_task(task_id, entry_args_json=self._args_input_to_json(text))
                self.prompts.pop(event.sender_id, None)
                await self._reply(event, notice("success", "Argumen task command diperbarui"))
                await self._open_view(event, state.return_view)
                return True

            if state.kind == "task_edit_workdir":
                task_id = state.target_id
                assert task_id is not None
                self.database.update_task(task_id, working_dir=self._normalize_workdir_input(text))
                self.prompts.pop(event.sender_id, None)
                await self._reply(event, notice("success", "Working directory task command diperbarui"))
                await self._open_view(event, state.return_view)
                return True

            if state.kind == "session_creds":
                session_id = state.target_id
                assert session_id is not None
                normalized = text.lower()
                if normalized == "clear":
                    self.database.update_session_profile(session_id, api_id=None, api_hash=None)
                else:
                    parts = text.split(maxsplit=1)
                    if len(parts) != 2:
                        raise ValueError("Format harus: <api_id> <api_hash> atau 'clear'.")
                    self.database.update_session_profile(session_id, api_id=int(parts[0]), api_hash=parts[1].strip())
                self.prompts.pop(event.sender_id, None)
                await self._reply(event, notice("success", "Credential session diperbarui"))
                await self._open_view(event, state.return_view)
                return True

            if state.kind == "user_add":
                user_id = int(text)
                self.database.add_allowed_user(user_id)
                self.prompts.pop(event.sender_id, None)
                await self._reply(
                    event,
                    notice("success", "User ditambahkan ke whitelist", [kv("User ID", user_id, code_style=True)]),
                )
                await self._open_view(event, state.return_view)
                return True

            if state.kind == "config_add_key":
                task_id = state.target_id
                assert task_id is not None
                key = text.strip().upper()
                self.prompts[event.sender_id] = PromptState(
                    kind="config_add_value", target_id=task_id, return_view=f"config:{task_id}", extra=key
                )
                await self._reply(
                    event,
                    notice(
                        "task",
                        "Value config baru",
                        [kv("Key", key, code_style=True)],
                        hint_text="Kirim value apa adanya.",
                    ),
                )
                return True

            if state.kind == "config_add_value":
                task_id = state.target_id
                assert task_id is not None
                key = state.extra
                assert key is not None
                self.database.set_task_config(task_id, key, text.strip())
                self.prompts.pop(event.sender_id, None)
                await self._reply(
                    event,
                    notice("success", "Config ditambahkan", [kv("Key", key, code_style=True)]),
                )
                await self._open_view(event, state.return_view)
                return True

            if state.kind == "config_edit_value":
                task_id = state.target_id
                assert task_id is not None
                key = state.extra
                assert key is not None
                self.database.set_task_config(task_id, key, text.strip())
                self.prompts.pop(event.sender_id, None)
                await self._reply(
                    event,
                    notice("success", "Config diperbarui", [kv("Key", key, code_style=True)]),
                )
                await self._open_view(event, state.return_view)
                return True

        except ValueError as exc:
            await self._reply(event, notice("warning", "Input tidak valid", [escape_md(str(exc))]))
            return True

        return False

    async def _refresh_runtime(self) -> None:
        await self.runtime.refresh_catalogs()
        await self.runtime.reconcile_schedule()

    def _format_uptime(self, started_at_raw: str | None) -> str:
        if not started_at_raw:
            return "-"
        with suppress(Exception):
            started = datetime.fromisoformat(started_at_raw)
            if started.tzinfo is None:
                from datetime import timezone
                started = started.replace(tzinfo=timezone.utc)
            delta = datetime.now(self.settings.timezone) - started
            total_seconds = int(delta.total_seconds())
            if total_seconds < 0:
                return "-"
            if total_seconds < 60:
                return f"{total_seconds}s"
            hours, remainder = divmod(total_seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            if hours > 0:
                return f"{hours}j {minutes}m"
            return f"{minutes}m {seconds}s"
        return "-"

    async def _show_dashboard(self, event, notice: str | None = None) -> None:
        runtime = self.runtime.runtime_state()
        tasks = self.database.list_tasks()
        sessions = self.database.list_session_profiles()
        now = datetime.now(self.settings.timezone)
        current_slot = winner_for_now(tasks, now)
        upcoming = next_schedule(tasks, now)

        if runtime.status == "running":
            status_icon = status_line("running", "RUNNING")
        elif runtime.status == "restart_pending":
            status_icon = status_line("pending", "RESTARTING")
        else:
            idle_kind = "paused" if runtime.scheduler_status == "paused" else "idle"
            status_icon = status_line(idle_kind, (runtime.status or "idle").upper())

        task_label = "-"
        if runtime.active_task_name:
            pid_str = f" (PID {runtime.pid})" if runtime.pid else ""
            task_label = f"{runtime.active_task_name}{pid_str}"

        uptime = self._format_uptime(runtime.started_at)

        session_name = "-"
        if runtime.active_task_id:
            active_task = self.database.get_task(runtime.active_task_id)
            if active_task and active_task.session_profile_name:
                session_name = active_task.session_profile_name

        lines = [
            screen_title(EMOJI["dashboard"], "Pak Gembus Controller"),
            hint(f"{escape_md(now.strftime('%d %b %Y %H:%M'))} WIB • remote control harian Anda"),
            "",
            status_icon,
            kv("Scheduler", runtime.scheduler_status.upper(), code_style=True),
            kv("Task aktif", task_label, code_style=True),
            kv("Uptime", uptime, code_style=True),
            kv("Session", session_name, code_style=True),
            kv("Restarts", runtime.restart_count, code_style=True),
            "",
            section("Ringkasan Hari Ini", EMOJI["schedule"]),
            kv(
                "Next",
                f"{upcoming.task.name} @ {upcoming.scheduled_at.strftime('%H:%M')}" if upcoming else "-",
                code_style=True,
            ),
            kv("Slot aktif", current_slot.task.name if current_slot else "-", code_style=True),
            "",
            section("Ringkasan Sistem", EMOJI["info"]),
            kv("Tasks", len(tasks), code_style=True),
            kv("Sessions", len(sessions), code_style=True),
            kv("Last error", runtime.last_error or "-", code_style=True),
        ]
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = [
            [Button.inline("\u25b6 Run", b"nav:quickrun"), Button.inline("\u23f9 Stop", b"task:confirm_stop_active"), Button.inline("\U0001f504 Refresh", b"act:refresh")],
            [Button.inline("Pause Scheduler", b"sched:pause") if runtime.scheduler_status == "active" else Button.inline("Resume Scheduler", b"sched:resume")],
            [Button.inline("Tasks", b"nav:tasks:0"), Button.inline("Schedule", b"nav:sched:0")],
            [Button.inline("Sessions", b"nav:sess:0"), Button.inline("Logs", b"nav:logs"), Button.inline("Users", b"nav:users:0")],
            [Button.inline("Help / Tutorial", b"nav:help")],
        ]
        await self._render(event, "\n".join(lines), buttons)

    async def _show_quick_run(self, event) -> None:
        tasks = self.database.list_tasks()
        available = [t for t in tasks if t.available and t.enabled]
        lines = [
            screen_title(EMOJI["run"], "Quick Run"),
            hint("Pilih task yang ingin dijalankan sekarang."),
            "",
        ]
        if not available:
            lines.append(notice("warning", "Belum ada task yang siap dijalankan."))
        else:
            for task in available[:PAGE_SIZE]:
                lines.append(f"• {code(task.name)}")

        buttons = [[Button.inline(t.name[:45], f"task:run:{t.id}".encode())] for t in available]
        buttons.append([Button.inline("Back", b"nav:home")])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_help(self, event) -> None:
        lines = [
            screen_title(EMOJI["info"], "Panduan & Tutorial"),
            hint("Pilih topik yang ingin Anda baca cepat dari Telegram mobile."),
            "",
            f"1. {bold('Quick Start')} — workflow dasar",
            f"2. {bold('Task & Schedule')} — jadwal dan prioritas",
            f"3. {bold('Session & Credentials')} — setup koneksi Telegram",
            f"4. {bold('Task Config')} — parameter task tanpa edit kode",
            f"5. {bold('Logs & Monitoring')} — log dan event",
            f"6. {bold('Buat Script Baru')} — aturan dan template",
            f"7. {bold('Command Cheat Sheet')} — command cepat",
        ]
        buttons = [
            [Button.inline("1. Quick Start", b"help:page:1")],
            [Button.inline("2. Task & Schedule", b"help:page:2")],
            [Button.inline("3. Session & Credentials", b"help:page:3")],
            [Button.inline("4. Task Config", b"help:page:4")],
            [Button.inline("5. Logs & Monitoring", b"help:page:5")],
            [Button.inline("6. Buat Script Baru", b"help:page:6")],
            [Button.inline("7. Command Cheat Sheet", b"help:page:7")],
            [Button.inline("Back", b"nav:home")],
        ]
        await self._render(event, "\n".join(lines), buttons)

    async def _show_help_page(self, event, page: int) -> None:
        pages = self._get_help_pages()
        if page < 1 or page > len(pages):
            await self._show_help(event)
            return
        title, content, extra_buttons = pages[page - 1]
        lines = [screen_title(EMOJI["info"], title), ""] + content

        buttons = []
        if page > 1:
            buttons.append([Button.inline("< Prev", f"help:page:{page - 1}".encode())])
        if extra_buttons:
            buttons.extend(extra_buttons)
        if page < len(pages):
            if page > 1:
                buttons[-1].append(Button.inline("Next >", f"help:page:{page + 1}".encode()))
            else:
                buttons.append([Button.inline("Next >", f"help:page:{page + 1}".encode())])
        buttons.append([Button.inline("Menu Tutorial", b"nav:help"), Button.inline("Dashboard", b"nav:home")])
        await self._render(event, "\n".join(lines), buttons)

    @staticmethod
    def _get_help_pages() -> list[tuple[str, list[str], list[list[object]]]]:
        S = "\u2501" * 20
        return [
            (
                "1. Quick Start",
                [
                    "Workflow dari nol sampai task berjalan:",
                    "",
                    "STEP 1: Siapkan file",
                    "  - Taruh script .py ke folder tasks/",
                    "  - Taruh .session ke folder sessions/",
                    "",
                    "STEP 2: Refresh",
                    "  - Tekan tombol Refresh di dashboard",
                    "  - Bot otomatis mendeteksi file baru",
                    "",
                    "STEP 3: Setup Session",
                    "  - Buka Sessions > pilih session",
                    "  - Tekan Set Creds",
                    "  - Kirim: api_id api_hash",
                    "  - Contoh: 224069 abc123def456",
                    "",
                    "STEP 4: Setup Task",
                    "  - Buka Tasks > pilih task",
                    "  - Tekan Enable",
                    "  - Tekan Set Time > kirim jam (HH:MM)",
                    "  - Tekan Pick Session > pilih session",
                    "",
                    "STEP 5: Jalankan",
                    "  - Tekan Run Now untuk test",
                    "  - Atau tunggu schedule otomatis",
                    "",
                    "STEP 6: Monitor",
                    "  - Dashboard menampilkan status",
                    "  - Logs untuk lihat output detail",
                    "  - Bot kirim notifikasi saat event",
                ],
                [],
            ),
            (
                "2. Task & Schedule",
                [
                    "Cara kerja scheduler:",
                    "",
                    "ATURAN DASAR:",
                    "  - Hanya 1 task aktif pada satu waktu",
                    "  - Task berjalan sampai digantikan",
                    "  - Setiap task punya 1 jam mulai harian",
                    "  - Task bisa berupa script Python, bash,",
                    "    atau executable lainnya",
                    "",
                    "SET JADWAL:",
                    "  - Buka task > Set Time",
                    "  - Kirim format HH:MM (contoh: 08:00)",
                    "  - Kirim 'off' untuk hapus jadwal",
                    "",
                    "SET RUNNER:",
                    "  - Buka task > Set Runner",
                    "  - Kirim: bash, node, python3, dll",
                    "  - Kirim 'auto' untuk auto-detect",
                    "  - Kirim 'off' untuk jalankan langsung",
                    "  - Default: auto-detect dari extension",
                    "",
                    "PRIORITAS (ORDER):",
                    "  - Jika 2 task di jam yang sama,",
                    "    order_index kecil menang",
                    "  - Move Up/Down untuk ubah urutan",
                    "  - Task kalah ditandai 'skipped'",
                    "",
                    "AUTO-RESTART:",
                    "  - Jika task crash, bot auto restart",
                    "  - Delay: 10s > 30s > 60s > 300s",
                    "  - Tekan Auto Restart untuk toggle",
                    "",
                    "MANUAL RUN:",
                    "  - Run Now: langsung jalan",
                    "  - Quick Run: pilih dari dashboard",
                    "  - /run nama_task: via command",
                    "",
                    "STOP:",
                    "  - Tekan Stop di dashboard/task detail",
                    "  - Ada konfirmasi sebelum stop",
                    "  - /stop: via command",
                    "",
                    "SCHEDULER GLOBAL:",
                    "  - Pause Scheduler: stop takeover jadwal",
                    "  - Resume Scheduler: takeover aktif lagi",
                    "  - /pause dan /resume juga tersedia",
                ],
                [],
            ),
            (
                "3. Session & Credentials",
                [
                    "Session = file .session Telegram",
                    "Credentials = API key untuk akses TG",
                    "",
                    "CARA SETUP:",
                    "  1. Taruh .session ke folder sessions/",
                    "  2. Tekan Refresh di dashboard",
                    "  3. Buka Sessions > pilih session",
                    "  4. Tekan Set Creds",
                    "  5. Kirim: api_id api_hash",
                    "     Contoh: 224069 abc123def",
                    "  6. Untuk hapus creds: kirim 'clear'",
                    "",
                    "STATUS SESSION:",
                    "  ON/OFF  = session aktif atau tidak",
                    "  OK/MISSING = file ada atau hilang",
                    "  ready/missing creds = credential",
                    "",
                    "ASSIGN KE TASK:",
                    "  Buka Tasks > pilih task >",
                    "  Pick Session > pilih session",
                    "",
                    "SATU SESSION PER TASK:",
                    "  Setiap task hanya pakai 1 session.",
                    "  Session yang sama bisa dipakai",
                    "  banyak task (tapi tidak bersamaan).",
                    "",
                    "API KEY:",
                    "  Dari my.telegram.org",
                    "  API ID = angka",
                    "  API Hash = string panjang",
                ],
                [],
            ),
            (
                "4. Task Config",
                [
                    "Config = parameter task dari bot",
                    "Tanpa perlu edit kode script!",
                    "",
                    "CARA KERJA:",
                    "  1. Buka Tasks > pilih task > Config",
                    "  2. Tekan + Tambah Config",
                    "  3. Bot minta KEY (contoh: TARGET_SPOT)",
                    "  4. Bot minta VALUE (contoh: GuaEmas)",
                    "  5. Config tersimpan di database",
                    "",
                    "SAAT TASK DILAKSANAKAN:",
                    "  Bot kirim env var ke subprocess:",
                    "  TASK_CONFIG_TARGET_SPOT=GuaEmas",
                    "",
                    "DI SCRIPT:",
                    f"  {S}",
                    "  Script baca config dari env var:",
                    "",
                    "  value = os.getenv(",
                    "    'TASK_CONFIG_TARGET_SPOT',",
                    "    'GuaEmas'  # default)",
                    f"  {S}",
                    "",
                    "OPERASI:",
                    "  Edit = ubah value config",
                    "  Del = hapus config",
                    "  + Tambah = tambah config baru",
                    "",
                    "CONTOH CONFIG UMUM:",
                    "  TARGET_SPOT = GuaEmas",
                    "  ELEVASIO = 20",
                    "  ATTACK_TOLERANCE = 100",
                    "  PET_NAME = cat",
                ],
                [],
            ),
            (
                "5. Logs & Monitoring",
                [
                    "3 jenis log:",
                    "",
                    "CONTROLLER LOG:",
                    "  - Log bot controller sendiri",
                    "  - Startup, shutdown, event sistem",
                    "",
                    "TASK LOG:",
                    "  - Output print() dari task script",
                    "  - Otomatis masuk logs/tasks/*.log",
                    "  - Bisa pilih 30/50/100 lines",
                    "  - Bisa lihat log semua task",
                    "",
                    "EVENTS:",
                    "  - Riwayat event di database",
                    "  - Filter: Semua / ERROR only",
                    "  - Pagination per 8 event",
                    "",
                    "NOTIFIKASI OTOMATIS:",
                    "  Bot kirim pesan saat:",
                    "  - Task started (jam/manual)",
                    "  - Task stopped (jam/manual)",
                    "  - Task crashed + auto-restart",
                    "  - Unauthorized access attempt",
                    "",
                    "INFO DI NOTIFIKASI:",
                    "  - Nama task + reason",
                    "  - PID + session name",
                    "  - Uptime (lama jalan)",
                    "  - Exit code (jika crash)",
                    "  - Restart attempt + delay",
                ],
                [],
            ),
            (
                "6. Buat Script Baru",
                [
                    "ATURAN WAJIB:",
                    f"  {S}",
                    "  1. async def main() sebagai entry",
                    "  2. asyncio.run(main()) di bawah",
                    "  3. Pakai GracefulStop dari task_sdk",
                    "  4. await asyncio.sleep() bukan sleep()",
                    "  5. Baca creds dari env var",
                    "  6. DILARANG: input(), time.sleep()",
                    f"  {S}",
                    "",
                    "TEMPLATE MINIMAL:",
                    "  Lihat file di examples/:",
                    "  - heartbeat_task.py (non-TG)",
                    "  - telethon_task_template.py (TG)",
                    "",
                    "ENV VAR YANG TERSEDIA:",
                    "  TG_API_ID     = API ID Telegram",
                    "  TG_API_HASH   = API Hash",
                    "  TASK_SESSION_PATH = .session path",
                    "  TASK_CONFIG_*  = custom config",
                    "  TASK_NAME      = nama task",
                    "  TASK_RUN_ID    = ID unik per run",
                    "",
                    "SETIAP SCRIPT BISA:",
                    "  - Dijalankan manual (standalone)",
                    "  - Dijalankan via controller",
                    "  - Punya fallback hardcoded values",
                    "",
                    "DETAIL LENGKAP:",
                    "  Baca docs/TASK_SCRIPT_GUIDE.md",
                ],
                [],
            ),
            (
                "7. Command Cheat Sheet",
                [
                    "TEXT COMMAND:",
                    f"  {S}",
                    "  /start       = Buka dashboard",
                    "  /status      = Buka dashboard",
                    "  /stop        = Stop task aktif",
                    "  /run <nama>  = Jalankan task",
                    "  /refresh     = Scan folder ulang",
                    "  /pause       = Pause scheduler",
                    "  /resume      = Resume scheduler",
                    "  /cancel      = Batalkan prompt",
                    f"  {S}",
                    "",
                    "PROMPT INPUT:",
                    f"  {S}",
                    "  Set Time     = HH:MM atau 'off'",
                    "  Set Creds    = api_id api_hash",
                    "                 atau 'clear'",
                    "  Add User     = Telegram user ID",
                    "  Add Config   = KEY lalu VALUE",
                    f"  {S}",
                    "",
                    "QUICK ACTIONS (Dashboard):",
                    "  Run    = Pilih & jalankan task",
                    "  Stop   = Stop task aktif",
                    "  Refresh = Scan folder ulang",
                    "",
                    "NAVIGASI:",
                    "  Tasks    = Daftar semua task",
                    "  Schedule = Timeline harian",
                    "  Sessions = Daftar .session",
                    "  Logs     = Log & events viewer",
                    "  Users    = Whitelist management",
                    "  Help     = Tutorial ini",
                ],
                [],
            ),
        ]

    async def _show_stop_confirm(self, event, task_id: int) -> None:
        runtime = self.runtime.runtime_state()
        if runtime.active_task_id is None:
            await self._show_task_detail(event, task_id, notice="Tidak ada task aktif.")
            return

        task = self.database.get_task(task_id)
        task_name = task.name if task else runtime.active_task_name or "?"
        uptime = self._format_uptime(runtime.started_at)

        lines = [
            screen_title(EMOJI["stop"], "Konfirmasi Stop"),
            escape_md(f"Hentikan task {task_name}?"),
            kv("Uptime", uptime, code_style=True),
        ]

        buttons = [
            [Button.inline("Ya, Stop", f"task:do_stop:{task_id}".encode()), Button.inline("Batal", f"task:view:{task_id}".encode())],
        ]
        await self._render(event, "\n".join(lines), buttons)

    async def _show_tasks_page(self, event, page: int, notice: str | None = None) -> None:
        tasks = self.database.list_tasks()
        chunk, page, total_pages = self._paginate(tasks, page)
        lines = [
            screen_title(EMOJI["task"], "Daftar Task"),
            hint("Buka task untuk kontrol lengkap atau buat task command baru."),
            "",
        ]
        for task in chunk:
            enabled = "ON" if task.enabled else "OFF"
            available = "OK" if task.available else "MISSING"
            schedule = task.daily_time or "-"
            schedule_state = "SCHED" if task.schedule_enabled else "MANUAL"
            runner = task.runner or "auto"
            task_type = "CMD" if task.task_type == "command" else "FILE"
            source = task.entry_command if task.task_type == "command" else runner
            lines.append(
                f"{code(task.name)} • {escape_md(task_type)} • {escape_md(enabled)}/{escape_md(available)} • "
                f"{escape_md(schedule_state)} • {code(schedule)} • {code(source or '-')}"
            )
        if not chunk:
            lines.append(notice("warning", "Belum ada task di folder `tasks/`."))
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = [[Button.inline(self._short_task_label(task), f"task:view:{task.id}".encode())] for task in chunk]
        buttons.extend(self._pager_buttons("nav:tasks", page, total_pages))
        buttons.append([Button.inline("+ New Command Task", b"task:new_command")])
        buttons.append([Button.inline("Back", b"nav:home")])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_task_detail(self, event, task_id: int, notice: str | None = None) -> None:
        task = self.database.get_task(task_id)
        if task is None:
            await self._show_tasks_page(event, 0, notice="Task tidak ditemukan.")
            return

        runtime = self.runtime.runtime_state()
        active_marker = "ya" if runtime.active_task_id == task.id else "tidak"
        uptime = self._format_uptime(runtime.started_at) if runtime.active_task_id == task.id else "-"

        configs = self.database.list_task_configs(task.id)

        lines = [screen_title(EMOJI["task"], "Task Detail"), ""]
        lines.append(kv("Nama", task.name, code_style=True))
        lines.append(kv("Tipe", "command" if task.task_type == "command" else "discovered_file", code_style=True))
        if task.task_type == "command":
            lines.append(kv("Command", task.entry_command or "-", code_style=True))
            lines.append(kv("Args", self._format_args_json(task.entry_args_json), code_style=True))
            lines.append(kv("Working dir", task.working_dir or str(self.settings.base_dir), code_style=True))
        else:
            lines.append(kv("Path", task.relative_path, code_style=True))
        lines.append(kv("Enabled", "ya" if task.enabled else "tidak", code_style=True))
        lines.append(kv("Available", "ya" if task.available else "tidak", code_style=True))
        lines.append(kv("Jadwal harian", task.daily_time or "-", code_style=True))
        lines.append(kv("Schedule aktif", "ya" if task.schedule_enabled else "tidak", code_style=True))
        if task.task_type == "discovered_file":
            lines.append(kv("Runner", task.runner or "auto", code_style=True))
        lines.append(kv("Order index", task.order_index, code_style=True))
        lines.append(kv("Session profile", task.session_profile_name or "-", code_style=True))
        lines.append(kv("Auto restart", "ya" if task.auto_restart else "tidak", code_style=True))
        lines.append(kv("Sedang aktif", active_marker, code_style=True))
        if runtime.active_task_id == task.id:
            lines.append(kv("Uptime", uptime, code_style=True))
        lines.extend(["", section("Riwayat", EMOJI["info"])])
        lines.append(kv("Last run", self._format_maybe_dt(task.last_run_at), code_style=True))
        lines.append(kv("Last exit code", task.last_exit_code if task.last_exit_code is not None else "-", code_style=True))
        lines.append(kv("Total restarts", task.total_restarts or 0, code_style=True))
        if configs:
            lines.extend(["", section("Config", EMOJI["task"])])
            for cfg in configs:
                lines.append(kv(cfg.key, cfg.value, code_style=True))
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = [
            [
                Button.inline("Disable" if task.enabled else "Enable", f"task:toggle:{task.id}".encode()),
                Button.inline("Auto Restart", f"task:auto:{task.id}".encode()),
            ],
            [
                Button.inline("Set Time", f"task:time:{task.id}".encode()),
                Button.inline("Schedule ON/OFF", f"task:schedule_toggle:{task.id}".encode()),
                Button.inline("Pick Session", f"task:sess:{task.id}:0".encode()),
            ],
            [
                Button.inline("Config", f"task:config:{task.id}".encode()),
                Button.inline("Run Now", f"task:run:{task.id}".encode()),
            ],
            [
                Button.inline("Stop Active", f"task:stop:{task.id}".encode()),
                Button.inline("Task Log", f"log:task:{task.id}:50".encode()),
            ],
            [
                Button.inline("Move Up", f"task:move:{task.id}:up".encode()),
                Button.inline("Move Down", f"task:move:{task.id}:down".encode()),
            ],
            [Button.inline("Back", b"nav:tasks:0"), Button.inline("Help", b"help:page:2")],
        ]
        if task.task_type == "command":
            buttons.insert(
                2,
                [
                    Button.inline("Set Command", f"task:edit_command:{task.id}".encode()),
                    Button.inline("Set Args", f"task:edit_args:{task.id}".encode()),
                    Button.inline("Set Workdir", f"task:edit_workdir:{task.id}".encode()),
                ],
            )
        else:
            buttons[1].append(Button.inline("Set Runner", f"task:runner:{task.id}".encode()))
        await self._render(event, "\n".join(lines), buttons)

    async def _show_task_config(self, event, task_id: int, notice: str | None = None) -> None:
        task = self.database.get_task(task_id)
        if task is None:
            await self._show_tasks_page(event, 0, notice="Task tidak ditemukan.")
            return

        configs = self.database.list_task_configs(task.id)
        lines = [screen_title(EMOJI["task"], "Task Config"), kv("Task", task.name, code_style=True), ""]
        if configs:
            for cfg in configs:
                lines.append(kv(cfg.key, cfg.value, code_style=True))
        else:
            lines.append(notice("info", "Belum ada config untuk task ini."))
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = []
        for cfg in configs:
            buttons.append([Button.inline(f"Edit {cfg.key}", f"task:config_edit:{task_id}:{cfg.key}".encode())])
            buttons.append([Button.inline(f"Del {cfg.key}", f"task:config_del:{task_id}:{cfg.key}".encode())])
        buttons.append([Button.inline("+ Tambah Config", f"task:config_add:{task_id}".encode())])
        buttons.append([Button.inline("Back", f"task:view:{task_id}".encode()), Button.inline("Help", b"help:page:4")])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_schedule_page(self, event, page: int, notice: str | None = None) -> None:
        tasks = self.database.list_tasks()
        scheduled = [
            task
            for task in tasks
            if task.daily_time
        ]
        scheduled.sort(key=lambda item: (item.daily_time or "", item.order_index, item.name))
        chunk, page, total_pages = self._paginate(scheduled, page)

        now = datetime.now(self.settings.timezone)
        runtime = self.runtime.runtime_state()
        current_slot = winner_for_now(tasks, now)
        upcoming = next_schedule(tasks, now)

        lines = [
            screen_title(EMOJI["schedule"], "Schedule Hari Ini"),
            hint(f"{escape_md(now.strftime('%d %b %Y'))} • ubah jadwal dalam beberapa tap"),
            "",
            kv("Scheduler", runtime.scheduler_status.upper(), code_style=True),
            kv("Current", current_slot.task.name if current_slot else "-", code_style=True),
            kv(
                "Next",
                f"{upcoming.task.name} @ {upcoming.scheduled_at.strftime('%H:%M')}" if upcoming else "-",
                code_style=True,
            ),
            "",
            section("Aksi Cepat", EMOJI["schedule"]),
            escape_md("Tap task untuk ubah jadwal dengan cepat:"),
            "",
        ]

        if chunk:
            now_time_str = now.strftime("%H:%M")
            for task in chunk:
                icon = self._schedule_icon(task, runtime=runtime, current_slot=current_slot, now_time_str=now_time_str)
                status = self._schedule_status_label(task, runtime=runtime)
                lines.append(f"{icon} {code(task.daily_time or '--:--')} {code(task.name)} [{escape_md(status)}]")
        else:
            lines.append(notice("warning", "Belum ada task yang punya jadwal."))

        all_lines = schedule_lines(tasks)
        skipped_lines = [line for line in all_lines if "skipped:" in line]
        if skipped_lines:
            lines.append("")
            lines.append(section("Bentrok Prioritas", EMOJI["warning"]))
            for line in skipped_lines[:3]:
                time_part = line.split("->")[0].strip() if "->" in line else ""
                skipped_part = line.split("skipped:")[1].strip()
                lines.append(f"⚠️ {code(time_part)} {escape_md(skipped_part)}")
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = []
        for task in chunk:
            buttons.append(
                [
                    Button.inline("Open", f"task:view:{task.id}".encode()),
                    Button.inline("Set Time", f"sched:time:{task.id}:{page}".encode()),
                    Button.inline("OFF" if task.schedule_enabled else "ON", f"sched:toggle:{task.id}:{page}".encode()),
                ]
            )
        buttons.extend(self._pager_buttons("nav:sched", page, total_pages))
        buttons.append(
            [
                Button.inline("Pause Scheduler", b"sched:pause")
                if runtime.scheduler_status == "active"
                else Button.inline("Resume Scheduler", b"sched:resume"),
                Button.inline("Advanced Order", f"nav:schedadv:{page}".encode()),
            ]
        )
        buttons.append([Button.inline("Back", b"nav:home")])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_schedule_order_page(self, event, page: int, notice: str | None = None) -> None:
        tasks = [task for task in self.database.list_tasks() if task.daily_time]
        tasks.sort(key=lambda item: (item.order_index, item.daily_time or "", item.name))
        chunk, page, total_pages = self._paginate(tasks, page)

        lines = [
            screen_title(EMOJI["advanced"], "Advanced Order"),
            hint("Halaman ini khusus untuk mengubah prioritas bentrok schedule."),
            "",
        ]
        if chunk:
            for task in chunk:
                lines.append(f"[{code(task.order_index)}] {code(task.daily_time or '--:--')} {code(task.name)} ({escape_md('ON' if task.schedule_enabled else 'OFF')})")
        else:
            lines.append(notice("warning", "Belum ada task yang punya jadwal."))
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = []
        for task in chunk:
            buttons.append(
                [
                    Button.inline(f"{task.daily_time or '--:--'} {task.name}"[:36], f"task:view:{task.id}".encode()),
                    Button.inline("Up", f"schedadv:move:{task.id}:up:{page}".encode()),
                    Button.inline("Down", f"schedadv:move:{task.id}:down:{page}".encode()),
                ]
            )
        buttons.extend(self._pager_buttons("nav:schedadv", page, total_pages))
        buttons.append([Button.inline("Back to Schedule", f"nav:sched:{page}".encode())])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_sessions_page(self, event, page: int, notice: str | None = None) -> None:
        sessions = self.database.list_session_profiles()
        chunk, page, total_pages = self._paginate(sessions, page)
        lines = [screen_title(EMOJI["session"], "Sessions"), ""]
        for profile in chunk:
            cred = "ready" if profile.api_id and profile.api_hash else "missing creds"
            lines.append(f"{code(profile.name)} • {escape_md('ON' if profile.active else 'OFF')} • {escape_md('OK' if profile.available else 'MISSING')} • {escape_md(cred)}")
        if not chunk:
            lines.append(notice("warning", "Belum ada file `.session` di folder sessions/."))
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = [[Button.inline(profile.name[:45], f"sess:view:{profile.id}".encode())] for profile in chunk]
        buttons.extend(self._pager_buttons("nav:sess", page, total_pages))
        buttons.append([Button.inline("Back", b"nav:home")])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_session_detail(self, event, session_id: int, notice: str | None = None) -> None:
        profile = self.database.get_session_profile(session_id)
        if profile is None:
            await self._show_sessions_page(event, 0, notice="Session profile tidak ditemukan.")
            return

        lines = [screen_title(EMOJI["session"], "Session Detail"), ""]
        lines.append(kv("Nama", profile.name, code_style=True))
        lines.append(kv("Path", profile.relative_path, code_style=True))
        lines.append(kv("Active", "ya" if profile.active else "tidak", code_style=True))
        lines.append(kv("Available", "ya" if profile.available else "tidak", code_style=True))
        lines.append(kv("API ID", profile.api_id or "-", code_style=True))
        lines.append(kv("API Hash", "configured" if profile.api_hash else "-", code_style=True))
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = [
            [
                Button.inline("Set Creds", f"sess:cred:{profile.id}".encode()),
                Button.inline("Toggle Active", f"sess:toggle:{profile.id}".encode()),
            ],
            [Button.inline("Back", b"nav:sess:0")],
        ]
        await self._render(event, "\n".join(lines), buttons)

    async def _show_session_picker(self, event, task_id: int, page: int) -> None:
        task = self.database.get_task(task_id)
        if task is None:
            await self._show_tasks_page(event, 0, notice="Task tidak ditemukan.")
            return

        sessions = self.database.list_session_profiles()
        chunk, page, total_pages = self._paginate(sessions, page)
        lines = [screen_title(EMOJI["session"], "Pilih Session"), kv("Task", task.name, code_style=True), ""]
        for profile in chunk:
            lines.append(f"{code(profile.name)} • {escape_md('ON' if profile.active else 'OFF')} • {escape_md('OK' if profile.available else 'MISSING')}")

        buttons = [[Button.inline(profile.name[:45], f"task:setsess:{task.id}:{profile.id}".encode())] for profile in chunk]
        buttons.append([Button.inline("Clear Session", f"task:clearsess:{task.id}".encode())])
        buttons.extend(self._pager_buttons_for_picker(task.id, page, total_pages))
        buttons.append([Button.inline("Back", f"task:view:{task.id}".encode())])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_users_page(self, event, page: int, notice: str | None = None) -> None:
        users = self.database.list_allowed_users()
        chunk, page, total_pages = self._paginate(users, page)
        lines = [screen_title(EMOJI["user"], "Users"), ""]
        for user_id in chunk:
            lines.append(code(user_id))
        if not chunk:
            lines.append(notice("warning", "Whitelist kosong."))
        if notice:
            lines.extend(["", self._info_notice(notice)])

        buttons = [[Button.inline(f"Remove {user_id}", f"user:del:{user_id}".encode())] for user_id in chunk]
        buttons.append([Button.inline("Add User", b"user:add")])
        buttons.extend(self._pager_buttons("nav:users", page, total_pages))
        buttons.append([Button.inline("Back", b"nav:home")])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_logs_page(self, event, notice: str | None = None) -> None:
        lines = [
            screen_title(EMOJI["log"], "Logs & Monitoring"),
            hint("Pilih log atau event yang ingin dilihat."),
            "",
        ]
        if notice:
            lines.extend([self._info_notice(notice), ""])

        buttons = [[Button.inline("Controller Log", b"log:controller")]]

        runtime = self.runtime.runtime_state()
        if runtime.active_task_id is not None:
            active_task = self.database.get_task(runtime.active_task_id)
            if active_task:
                buttons.append([Button.inline(f"Active: {active_task.name}", f"log:task:{runtime.active_task_id}:50".encode())])

        buttons.append([Button.inline("Events (semua)", b"log:events::0")])
        buttons.append([Button.inline("Events (ERROR)", b"log:events:ERROR:0")])

        for task in self.database.list_tasks():
            log_name = task.name
            buttons.append([Button.inline(log_name[:45], f"log:task:{task.id}:50".encode())])

        buttons.append([Button.inline("Back", b"nav:home"), Button.inline("Help", b"help:page:5")])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_events_page(self, event, *, level: str = "", page: int = 0) -> None:
        level_filter = level if level else None
        total = self.database.count_events(level_filter)
        total_pages = max((total - 1) // EVENT_PAGE_SIZE + 1, 1)
        page = max(0, min(page, total_pages - 1))
        offset = page * EVENT_PAGE_SIZE
        records = self.database.list_events(limit=EVENT_PAGE_SIZE, level=level_filter, offset=offset)

        title = f"Events ({level_filter or 'semua'})"
        lines = [screen_title(EMOJI["log"], title), ""]
        for record in records:
            short_time = record.created_at[5:16] if len(record.created_at) >= 16 else record.created_at
            msg_preview = record.message[:80]
            lines.append(f"{code(record.id)} {code(short_time)} {escape_md(record.level)} {escape_md(record.kind)}")
            lines.append(f"  {escape_md(msg_preview)}")
        if not records:
            lines.append(notice("info", "Tidak ada events."))
        lines.extend(["", kv("Halaman", f"{page + 1}/{total_pages} ({total} total)", code_style=True)])

        buttons = []
        if level_filter:
            buttons.append([Button.inline("Semua Level", b"log:events::0")])
        else:
            buttons.append([Button.inline("ERROR Only", b"log:events:ERROR:0")])

        if total_pages > 1:
            prev_page = max(page - 1, 0)
            next_page = min(page + 1, total_pages - 1)
            level_prefix = level_filter or ""
            buttons.append([
                Button.inline("Prev", f"log:events:{level_prefix}:{prev_page}".encode()),
                Button.inline(f"{page + 1}/{total_pages}", b"noop"),
                Button.inline("Next", f"log:events:{level_prefix}:{next_page}".encode()),
            ])
        buttons.append([Button.inline("Back", b"nav:logs")])
        await self._render(event, "\n".join(lines), buttons)

    async def _show_log_blob(self, event, *, title: str, body: str, task_id: int, lines: int) -> None:
        log_lines = [screen_title(EMOJI["log"], title), "", escape_md(body or "(kosong)")]

        other_lines = [30, 50, 100]
        line_buttons = []
        for n in other_lines:
            if n != lines:
                line_buttons.append(Button.inline(f"{n} lines", f"log:task:{task_id}:{n}".encode()))
        if line_buttons:
            line_buttons_row = line_buttons[:3]
        else:
            line_buttons_row = []

        buttons = [line_buttons_row, [Button.inline("Back", b"nav:logs")]] if line_buttons_row else [[Button.inline("Back", b"nav:logs")]]
        await self._render(event, "\n".join(log_lines), buttons)

    async def _show_text_blob(self, event, *, title: str, body: str, back_view: str) -> None:
        lines = [screen_title(EMOJI["info"], title), "", escape_md(body or "(kosong)")]
        buttons = [[Button.inline("Back", self._view_to_back_button(back_view))]]
        await self._render(event, "\n".join(lines), buttons)

    async def _open_view(self, event, view: str) -> None:
        if view == "home":
            await self._show_dashboard(event)
            return
        if view.startswith("schedule:"):
            await self._show_schedule_page(event, int(view.split(":", maxsplit=1)[1]))
            return
        if view == "users":
            await self._show_users_page(event, 0)
            return
        if view == "logs":
            await self._show_logs_page(event)
            return
        if view.startswith("task:"):
            await self._show_task_detail(event, int(view.split(":", maxsplit=1)[1]))
            return
        if view.startswith("sess:"):
            await self._show_session_detail(event, int(view.split(":", maxsplit=1)[1]))
            return
        if view.startswith("config:"):
            await self._show_task_config(event, int(view.split(":", maxsplit=1)[1]))
            return
        await self._show_dashboard(event)

    async def _render(self, event, text: str, buttons) -> None:
        if isinstance(event, events.CallbackQuery.Event):
            await event.answer()
            with suppress(MessageNotModifiedError):
                await event.edit(text, buttons=buttons, parse_mode=MARKDOWN_PARSE_MODE)
            return
        await event.reply(text, buttons=buttons, parse_mode=MARKDOWN_PARSE_MODE)

    async def _reply(self, event, text: str) -> None:
        await event.reply(text, parse_mode=MARKDOWN_PARSE_MODE)

    def _info_notice(self, text: str) -> str:
        if text.startswith(tuple(EMOJI.values())):
            return text
        return notice("info", "Info", [escape_md(text)])

    def _paginate(self, items: list, page: int) -> tuple[list, int, int]:
        total_pages = max((len(items) - 1) // PAGE_SIZE + 1, 1)
        page = max(0, min(page, total_pages - 1))
        start = page * PAGE_SIZE
        end = start + PAGE_SIZE
        return items[start:end], page, total_pages

    def _pager_buttons(self, prefix: str, page: int, total_pages: int):
        if total_pages <= 1:
            return []
        prev_page = max(page - 1, 0)
        next_page = min(page + 1, total_pages - 1)
        return [
            [
                Button.inline("Prev", f"{prefix}:{prev_page}".encode()),
                Button.inline(f"{page + 1}/{total_pages}", b"noop"),
                Button.inline("Next", f"{prefix}:{next_page}".encode()),
            ]
        ]

    def _pager_buttons_for_picker(self, task_id: int, page: int, total_pages: int):
        if total_pages <= 1:
            return []
        prev_page = max(page - 1, 0)
        next_page = min(page + 1, total_pages - 1)
        return [
            [
                Button.inline("Prev", f"task:sess:{task_id}:{prev_page}".encode()),
                Button.inline(f"{page + 1}/{total_pages}", b"noop"),
                Button.inline("Next", f"task:sess:{task_id}:{next_page}".encode()),
            ]
        ]

    def _view_to_back_button(self, view: str) -> bytes:
        if view == "logs":
            return b"nav:logs"
        if view.startswith("schedule:"):
            return f"nav:sched:{view.split(':', maxsplit=1)[1]}".encode()
        if view.startswith("task:"):
            return f"task:view:{view.split(':', maxsplit=1)[1]}".encode()
        if view.startswith("sess:"):
            return f"sess:view:{view.split(':', maxsplit=1)[1]}".encode()
        if view == "users":
            return b"nav:users:0"
        return b"nav:home"

    def _schedule_icon(
        self,
        task: TaskRecord,
        *,
        runtime,
        current_slot,
        now_time_str: str,
    ) -> str:
        if runtime.active_task_id == task.id:
            return "\u2705"
        if not task.schedule_enabled:
            return "\u23f8"
        if not task.enabled or not task.available:
            return "\u26a0"
        if current_slot and current_slot.task.id == task.id:
            return "\u25b6"
        if (task.daily_time or "99:99") <= now_time_str:
            return "\u23f3"
        return "\U0001f319"

    @staticmethod
    def _schedule_status_label(task: TaskRecord, *, runtime) -> str:
        if runtime.active_task_id == task.id:
            return "RUNNING"
        if not task.enabled:
            return "DISABLED"
        if not task.available:
            return "MISSING"
        if not task.schedule_enabled:
            return "PAUSED"
        return "READY"

    def _short_task_label(self, task: TaskRecord) -> str:
        status = "ON" if task.enabled else "OFF"
        schedule = task.daily_time or "--:--"
        task_type = "CMD" if task.task_type == "command" else "FILE"
        return f"{task_type} {status} {schedule} {task.name}"[:50]

    @staticmethod
    def _args_input_to_json(raw: str) -> str:
        value = raw.strip()
        if not value or value.lower() in {"none", "off", "clear", "empty"}:
            return "[]"
        parts = [part.strip() for part in value.split("|")]
        args = [part for part in parts if part]
        return json.dumps(args, ensure_ascii=True)

    def _normalize_workdir_input(self, raw: str) -> str | None:
        value = raw.strip()
        if not value or value.lower() in {"default", "root", "none", "clear"}:
            return None
        return value

    @staticmethod
    def _format_args_json(raw: str | None) -> str:
        if not raw:
            return "[]"
        with suppress(Exception):
            decoded = json.loads(raw)
            if isinstance(decoded, list):
                return " | ".join(str(item) for item in decoded) if decoded else "[]"
        return raw

    def _format_maybe_dt(self, raw: str | None) -> str:
        if not raw:
            return "-"
        with suppress(ValueError):
            return format_local_date(datetime.fromisoformat(raw).astimezone(self.settings.timezone))
        with suppress(ValueError):
            return format_local_date(datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(self.settings.timezone))
        return raw


def run() -> int:
    try:
        app = ControllerApp()
    except SettingsError as exc:
        print(f"Configuration error: {exc}")
        return 2

    try:
        asyncio.run(app.run_forever())
    except KeyboardInterrupt:
        logging.getLogger("controller").info("Keyboard interrupt received, shutting down.")
        return 130
    return 0
