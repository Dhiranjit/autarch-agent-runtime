"""Markdown memory files and static/dynamic runtime context rendering for AgentRuntime."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo
from sqlmodel import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.models import ApprovalStatus
from app.db.models import Approval, Task, Todo
from app.runtime.state import safe_json_loads

MemoryScope = Literal["persistent", "working"]
MemoryWriteMode = Literal["append", "replace"]

MEMORY_FILES: dict[MemoryScope, str] = {
    "persistent": "persistent.md",
    "working": "working.md",
}


class MemoryStore:
    """Plain markdown file store for persistent and working memory."""

    def __init__(self, memory_dir: Path) -> None:
        self.memory_dir = memory_dir

    def _path(self, scope: MemoryScope) -> Path:
        return self.memory_dir / MEMORY_FILES[scope]

    def ensure_files(self) -> None:
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        for scope in MEMORY_FILES:
            path = self._path(scope)
            if not path.exists():
                path.write_text("", encoding="utf-8")

    def read(self, scope: MemoryScope) -> str:
        self.ensure_files()
        return self._path(scope).read_text(encoding="utf-8").strip()

    def write(
        self,
        scope: MemoryScope,
        content: str,
        mode: MemoryWriteMode = "append",
    ) -> dict[str, Any]:
        self.ensure_files()
        cleaned = content.strip()
        if mode == "append":
            existing = self.read(scope)
            if existing and cleaned:
                updated = f"{existing}\n{cleaned}"
            else:
                updated = existing or cleaned
        else:
            updated = cleaned

        self._path(scope).write_text(f"{updated}\n" if updated else "", encoding="utf-8")
        return {
            "scope": scope,
            "mode": mode,
            "status": "updated",
            "content": updated,
        }


def _truncate(text: str, limit: int = 160) -> str:
    single_line = " ".join(text.split())
    return single_line if len(single_line) <= limit else f"{single_line[:limit - 3]}..."


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _format_todos(todos: list[Todo]) -> str:
    if not todos:
        return "(none)"
    lines = []
    for todo in todos:
        meta = [f"`{todo.id}`"]
        if todo.remind_at is not None:
            remind_str = _ensure_utc(todo.remind_at).strftime("%Y-%m-%d %H:%M UTC")
            suffix = " reminded" if todo.reminded_at is not None else ""
            meta.append(f"remind_at: {remind_str}{suffix}")
        desc_suffix = f": {_truncate(todo.description, limit=400)}" if todo.description else ""
        lines.append(f"- [ ] {todo.title} ({', '.join(meta)}){desc_suffix}")
    return "\n".join(lines)


def _format_approvals(approvals: list[Approval]) -> str:
    if not approvals:
        return "(none)"
    return "\n".join(
        f"- `{a.tool_name}` (`{a.id}`, task `{a.task_id}`): {_truncate(a.proposed_args_json)}"
        for a in approvals
    )


def _format_tasks(tasks: list[Task]) -> str:
    if not tasks:
        return "(none)"
    lines = []
    for task in tasks:
        ctx = safe_json_loads(task.context_json)
        prompt = _truncate(str(ctx.get("prompt") or task.context_json))
        result = safe_json_loads(task.result_json)
        outcome = result.get("message") or result.get("error") or ""
        outcome_suffix = f" -> {_truncate(str(outcome))}" if outcome else ""
        lines.append(f'- [{task.status.value}] "{prompt}"{outcome_suffix}')
    return "\n".join(lines)


def build_static_context(memory_store: MemoryStore) -> str:
    """Render stable persistent memory placed once in the system message."""
    persistent = memory_store.read("persistent") or "(empty)"
    return "\n".join([
        "# Persistent Memory (persistent.md)",
        persistent,
    ])


async def build_dynamic_context(
    session: AsyncSession,
    memory_store: MemoryStore,
    current_task_id: str | None = None,
    todo_limit: int = 20,
    approval_limit: int = 10,
    recent_task_limit: int = 5,
    tz_name: str = "UTC",
) -> str:
    """Render live working memory, SQLite state, and current time."""
    working = memory_store.read("working") or "(empty)"
    now_utc = datetime.now(timezone.utc)
    now_str = now_utc.strftime("%Y-%m-%d %H:%M UTC")
    if tz_name and tz_name != "UTC":
        local_str = now_utc.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d %H:%M")
        now_str = f"{now_str} ({tz_name}: {local_str})"

    todos_res = await session.exec(
        select(Todo)
        .where(Todo.completed == False)  # noqa: E712
        .order_by(desc(Todo.created_at))
        .limit(todo_limit)
    )
    approvals_res = await session.exec(
        select(Approval)
        .where(Approval.status == ApprovalStatus.PENDING)
        .order_by(desc(Approval.created_at))
        .limit(approval_limit)
    )
    tasks_stmt = select(Task).order_by(desc(Task.created_at)).limit(recent_task_limit)
    if current_task_id is not None:
        tasks_stmt = tasks_stmt.where(Task.id != current_task_id)
    tasks_res = await session.exec(tasks_stmt)

    return "\n".join([
        "# Runtime State",
        "",
        "## Current Status & Context (working.md)",
        working,
        "",
        "## Open Todos",
        _format_todos(list(todos_res.all())),
        "",
        "## Pending Approvals",
        _format_approvals(list(approvals_res.all())),
        "",
        "## Recent Tasks",
        _format_tasks(list(tasks_res.all())),
        "",
        "## Current Time",
        now_str,
    ])
