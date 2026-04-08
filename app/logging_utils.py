from __future__ import annotations

import logging
from collections import deque
from pathlib import Path


def setup_logging(log_path: Path) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    return logging.getLogger("controller")


def tail_file(path: Path, lines: int = 20) -> str:
    if not path.exists():
        return "Belum ada log."

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        buffer = deque(handle, maxlen=max(lines, 1))
    return "".join(buffer).strip() or "Belum ada log."

