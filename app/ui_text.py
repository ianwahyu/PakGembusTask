from __future__ import annotations

from collections.abc import Iterable

EMOJI = {
    "dashboard": "🏠",
    "task": "⚙️",
    "schedule": "🗓️",
    "log": "📜",
    "user": "👤",
    "session": "📦",
    "run": "🚀",
    "stop": "⏹️",
    "refresh": "🔄",
    "advanced": "🛠️",
    "success": "✅",
    "warning": "⚠️",
    "error": "🔴",
    "info": "ℹ️",
    "running": "🟢",
    "pending": "🟡",
    "idle": "⚪",
    "paused": "⏸️",
}

_ESCAPE_CHARS = "\\`*_[]()"


def escape_md(value: object | None) -> str:
    text = str(value or "-")
    for char in _ESCAPE_CHARS:
        text = text.replace(char, f"\\{char}")
    return text


def code(value: object | None) -> str:
    text = str(value or "-").replace("`", "'")
    return f"`{text}`"


def bold(value: object | None) -> str:
    return f"**{escape_md(value)}**"


def italic(value: object | None) -> str:
    return f"_{escape_md(value)}_"


def screen_title(icon: str, title: str) -> str:
    return f"{icon} {bold(title)}"


def section(title: str, icon: str | None = None) -> str:
    if icon:
        return f"{icon} {bold(title)}"
    return bold(title)


def kv(label: str, value: object | None, *, code_style: bool = False) -> str:
    rendered = code(value) if code_style else escape_md(value)
    return f"**{escape_md(label)}:** {rendered}"


def status_line(kind: str, text: str) -> str:
    icon = EMOJI.get(kind, EMOJI["info"])
    return f"{icon} {bold(text)}"


def hint(text: str) -> str:
    return f"_{text}_"


def bullet(text: str, *, icon: str = "•") -> str:
    return f"{icon} {text}"


def notice(kind: str, title: str, details: Iterable[str] | None = None, *, hint_text: str | None = None) -> str:
    lines = [f"{EMOJI.get(kind, EMOJI['info'])} {bold(title)}"]
    if details:
        lines.extend(item for item in details if item)
    if hint_text:
        lines.extend(["", hint(hint_text)])
    return join_lines(lines)


def join_lines(lines: Iterable[str | None]) -> str:
    rendered = [line for line in lines if line is not None]
    return "\n".join(rendered)
