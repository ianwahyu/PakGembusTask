from __future__ import annotations

from datetime import datetime, time, timedelta

from app.models import NextSchedule, SlotWinner, TaskRecord


def parse_daily_time(value: str) -> time:
    hours, minutes = value.split(":", maxsplit=1)
    return time(hour=int(hours), minute=int(minutes))


def validate_daily_time(value: str) -> bool:
    try:
        parsed = parse_daily_time(value)
    except (ValueError, TypeError):
        return False
    return 0 <= parsed.hour <= 23 and 0 <= parsed.minute <= 59


def _anchor_for(now: datetime, value: str) -> datetime:
    target_time = parse_daily_time(value)
    anchor = datetime.combine(now.date(), target_time, tzinfo=now.tzinfo)
    if anchor > now:
        anchor -= timedelta(days=1)
    return anchor


def _next_occurrence(after: datetime, value: str) -> datetime:
    target_time = parse_daily_time(value)
    candidate = datetime.combine(after.date(), target_time, tzinfo=after.tzinfo)
    if candidate <= after:
        candidate += timedelta(days=1)
    return candidate


def scheduled_tasks(tasks: list[TaskRecord]) -> list[TaskRecord]:
    return [task for task in tasks if task.enabled and task.available and task.schedule_enabled and task.daily_time]


def winner_for_time(tasks: list[TaskRecord], value: str) -> tuple[TaskRecord | None, list[TaskRecord]]:
    matches = [task for task in scheduled_tasks(tasks) if task.daily_time == value]
    if not matches:
        return None, []
    matches.sort(key=lambda task: (task.order_index, task.name))
    return matches[0], matches[1:]


def winner_for_now(tasks: list[TaskRecord], now: datetime) -> SlotWinner | None:
    candidates: list[tuple[datetime, int, str, TaskRecord]] = []
    for task in scheduled_tasks(tasks):
        assert task.daily_time is not None
        candidates.append((_anchor_for(now, task.daily_time), task.order_index, task.name, task))
    if not candidates:
        return None

    latest_anchor = max(candidate[0] for candidate in candidates)
    same_anchor = [candidate for candidate in candidates if candidate[0] == latest_anchor]
    same_anchor.sort(key=lambda item: (item[1], item[2]))
    return SlotWinner(task=same_anchor[0][3], anchor_at=latest_anchor)


def next_schedule(tasks: list[TaskRecord], now: datetime) -> NextSchedule | None:
    winners: list[NextSchedule] = []
    seen_times = {task.daily_time for task in scheduled_tasks(tasks)}
    for value in sorted(time_str for time_str in seen_times if time_str):
        winner, _ = winner_for_time(tasks, value)
        if winner is None:
            continue
        assert winner.daily_time is not None
        winners.append(NextSchedule(task=winner, scheduled_at=_next_occurrence(now, winner.daily_time)))
    if not winners:
        return None
    winners.sort(key=lambda item: (item.scheduled_at, item.task.order_index, item.task.name))
    return winners[0]


def schedule_lines(tasks: list[TaskRecord]) -> list[str]:
    lines: list[str] = []
    seen_times = sorted({task.daily_time for task in scheduled_tasks(tasks) if task.daily_time})
    for value in seen_times:
        winner, skipped = winner_for_time(tasks, value)
        if winner is None:
            continue
        line = f"{value} -> {winner.name}"
        if skipped:
            line = f"{line} | skipped: {', '.join(task.name for task in skipped)}"
        lines.append(line)
    return lines


def format_local_date(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")
