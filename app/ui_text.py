from __future__ import annotations

from collections.abc import Iterable

EMOJI = {
    "dashboard": "\U0001f3e0",
    "task": "\u2699\ufe0f",
    "schedule": "\U0001f5d3\ufe0f",
    "log": "\U0001f4dc",
    "user": "\U0001f464",
    "session": "\U0001f4e6",
    "run": "\U0001f680",
    "stop": "\u23f9\ufe0f",
    "refresh": "\U0001f504",
    "advanced": "\U0001f6e0\ufe0f",
    "success": "\u2705",
    "warning": "\u26a0\ufe0f",
    "error": "\U0001f534",
    "info": "\u2139\ufe0f",
    "running": "\U0001f7e2",
    "pending": "\U0001f7e1",
    "idle": "\u26aa",
    "paused": "\u23f8\ufe0f",
    "back": "\u2b05\ufe0f",
    "next": "\u25b6\ufe0f",
    "config": "\U0001f527",
    "delete": "\U0001f5d1\ufe0f",
    "edit": "\u270f\ufe0f",
    "add": "\u2795",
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


def divider(width: int = 18) -> str:
    return "\u2501" * width


def kv(label: str, value: object | None, *, code_style: bool = False) -> str:
    rendered = code(value) if code_style else escape_md(value)
    return f"**{escape_md(label)}:** {rendered}"


def status_line(kind: str, text: str) -> str:
    icon = EMOJI.get(kind, EMOJI["info"])
    return f"{icon} {bold(text)}"


def badge(text: object | None, kind: str = "info") -> str:
    icon = EMOJI.get(kind, EMOJI["info"])
    return f"{icon} {code(text)}"


def hint(text: str) -> str:
    return f"_{text}_"


def bullet(text: str, *, icon: str = "\u2022") -> str:
    return f"{icon} {text}"


def btn(icon: str, label: str) -> str:
    return f"{EMOJI.get(icon, icon)} {label}"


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
