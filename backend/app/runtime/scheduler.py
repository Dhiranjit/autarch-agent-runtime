"""Lightweight unified background scheduler for Todo reminders and Routine tasks."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from typing import Any
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.models import TaskStatus
from app.db.database import async_session_maker
from app.db.models import Routine, Task, Todo
from app.events.bus import EventBus
from app.runtime.agent import AgentRuntime


def ensure_utc(dt: datetime) -> datetime:
    """Normalize a naive or aware datetime into aware UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def parse_iso_utc(raw: str) -> datetime:
    """Parse an ISO-8601 datetime string (accepting trailing 'Z') into aware UTC."""
    normalized = raw.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    return ensure_utc(datetime.fromisoformat(normalized))


def _parse_cron_field(field: str, min_val: int, max_val: int, is_dow: bool = False) -> set[int]:
    values: set[int] = set()
    for part in field.split(","):
        step = 1
        if "/" in part:
            base, step_str = part.split("/", 1)
            step = int(step_str)
            if step <= 0:
                raise ValueError(f"Invalid cron step in '{field}'.")
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            start_str, end_str = base.split("-", 1)
            start, end = int(start_str), int(end_str)
        else:
            start = end = int(base)

        upper = 7 if is_dow else max_val
        if start < min_val or end > upper or start > end:
            raise ValueError(f"Cron value out of range in '{field}'.")

        for val in range(start, end + 1, step):
            values.add(0 if (is_dow and val == 7) else val)
    return values


def next_cron_run(cron_expr: str, after_utc: datetime, tz_name: str = "UTC") -> datetime:
    """Compute the next UTC run time strictly after `after_utc` for a 5-field cron expression."""
    parts = cron_expr.strip().split()
    if len(parts) != 5:
        raise ValueError("Cron expression must have 5 fields: 'min hour dom month dow'.")

    minutes = _parse_cron_field(parts[0], 0, 59)
    hours = _parse_cron_field(parts[1], 0, 23)
    doms = _parse_cron_field(parts[2], 1, 31)
    months = _parse_cron_field(parts[3], 1, 12)
    dows = _parse_cron_field(parts[4], 0, 6, is_dow=True)
    dom_wildcard = parts[2] == "*"
    dow_wildcard = parts[4] == "*"

    tz = ZoneInfo(tz_name)
    candidate = ensure_utc(after_utc).astimezone(tz).replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = candidate + timedelta(days=366 * 2)

    while candidate < limit:
        if candidate.month not in months:
            if candidate.month == 12:
                candidate = candidate.replace(year=candidate.year + 1, month=1, day=1, hour=0, minute=0)
            else:
                candidate = candidate.replace(month=candidate.month + 1, day=1, hour=0, minute=0)
            continue

        cron_dow = (candidate.weekday() + 1) % 7
        dom_match = candidate.day in doms
        dow_match = cron_dow in dows
        day_match = (
            (dom_match or dow_match)
            if (not dom_wildcard and not dow_wildcard)
            else (dom_match and dow_match)
        )
        if not day_match:
            candidate = (candidate + timedelta(days=1)).replace(hour=0, minute=0)
            continue

        if candidate.hour not in hours:
            candidate = (candidate + timedelta(hours=1)).replace(minute=0)
            continue

        if candidate.minute not in minutes:
            candidate = candidate + timedelta(minutes=1)
            continue

        return candidate.astimezone(timezone.utc)

    raise ValueError(f"Could not find next run within 2 years for cron '{cron_expr}'.")


def compute_next_run(
    schedule_type: str,
    cron_expr: str | None = None,
    run_at: datetime | None = None,
    tz_name: str = "UTC",
    after_utc: datetime | None = None,
) -> datetime:
    """Validate schedule arguments and return the next UTC execution timestamp."""
    if schedule_type == "once":
        if run_at is None:
            raise ValueError("One-shot routines require 'run_at'.")
        return ensure_utc(run_at)
    if schedule_type == "cron":
        if not cron_expr:
            raise ValueError("Cron routines require 'cron_expr'.")
        return next_cron_run(cron_expr, after_utc or datetime.now(timezone.utc), tz_name)
    raise ValueError(f"Unsupported schedule_type '{schedule_type}'. Expected 'cron' or 'once'.")


class BackgroundScheduler:
    """Polls SQLite for due Todo reminders and scheduled Routines."""

    def __init__(
        self,
        runtime: AgentRuntime,
        event_bus: EventBus,
        session_maker: async_sessionmaker[AsyncSession] | None = None,
        poll_seconds: int = 15,
    ) -> None:
        self.runtime = runtime
        self.event_bus = event_bus
        self.session_maker = session_maker or async_session_maker
        self.poll_seconds = poll_seconds
        self._loop_task: asyncio.Task[None] | None = None
        self._running_tasks: set[asyncio.Task[None]] = set()

    def start(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._poll_loop())

    async def stop(self) -> None:
        if self._loop_task is not None:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
            self._loop_task = None

    def spawn_task(self, task_id: str) -> asyncio.Task[None]:
        """Run a queued Task in the background via AgentRuntime."""
        bg_task = asyncio.create_task(self._run_task(task_id))
        self._running_tasks.add(bg_task)
        bg_task.add_done_callback(self._running_tasks.discard)
        return bg_task

    async def _run_task(self, task_id: str) -> None:
        async with self.session_maker() as session:
            task = await session.get(Task, task_id)
            if task is None:
                return
            await self.runtime.run_task(session=session, task=task)

    async def _poll_loop(self) -> None:
        while True:
            await self.tick()
            await asyncio.sleep(self.poll_seconds)

    async def tick(
        self,
        now: datetime | None = None,
        spawn: bool = True,
    ) -> dict[str, int]:
        """Process all due Todo reminders and due Routines once."""
        now_utc = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
        reminder_events: list[dict[str, Any]] = []
        triggered_routines: list[tuple[dict[str, Any], str]] = []

        async with self.session_maker() as session:
            due_todos_res = await session.exec(
                select(Todo).where(
                    Todo.completed == False,  # noqa: E712
                    Todo.remind_at != None,  # noqa: E711
                    Todo.reminded_at == None,  # noqa: E711
                    Todo.remind_at <= now_utc,
                )
            )
            for todo in due_todos_res.all():
                todo.reminded_at = now_utc
                session.add(todo)
                reminder_events.append({
                    "todo_id": todo.id,
                    "title": todo.title,
                    "description": todo.description,
                    "remind_at": ensure_utc(todo.remind_at).isoformat() if todo.remind_at else None,
                    "reminded_at": now_utc.isoformat(),
                })

            due_routines_res = await session.exec(
                select(Routine).where(
                    Routine.enabled == True,  # noqa: E712
                    Routine.next_run_at != None,  # noqa: E711
                    Routine.next_run_at <= now_utc,
                )
            )
            for routine in due_routines_res.all():
                routine.last_run_at = now_utc
                if routine.schedule_type == "once":
                    routine.enabled = False
                    routine.next_run_at = None
                else:
                    routine.next_run_at = compute_next_run(
                        schedule_type="cron",
                        cron_expr=routine.cron_expr,
                        tz_name=routine.timezone,
                        after_utc=now_utc,
                    )

                task = Task(
                    source_type="routine",
                    status=TaskStatus.QUEUED,
                    context_json=json.dumps({
                        "prompt": routine.prompt,
                        "routine_id": routine.id,
                        "routine_name": routine.name,
                    }),
                )
                session.add(routine)
                session.add(task)
                triggered_routines.append(
                    (
                        {
                            "routine_id": routine.id,
                            "routine_name": routine.name,
                            "task_id": task.id,
                            "next_run_at": (
                                ensure_utc(routine.next_run_at).isoformat()
                                if routine.next_run_at
                                else None
                            ),
                        },
                        task.id,
                    )
                )

            if reminder_events or triggered_routines:
                await session.commit()

        for payload in reminder_events:
            await self.event_bus.publish("reminder_due", payload)

        for payload, task_id in triggered_routines:
            await self.event_bus.publish("routine_triggered", payload)
            if spawn:
                self.spawn_task(task_id)

        return {
            "reminders_fired": len(reminder_events),
            "routines_triggered": len(triggered_routines),
        }
