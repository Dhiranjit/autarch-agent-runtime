"""Task checkpoint state persistence and JSON serialization helpers."""

from datetime import datetime, timezone
import json
from typing import Any
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.models import TaskStatus
from app.db.models import Task
from app.events.bus import EventBus


def safe_json_loads(raw: str | None) -> dict[str, Any]:
    """Parse a JSON string into a dict."""
    return json.loads(raw) if raw else {}


def safe_json_loads_list(raw: str | None) -> list[dict[str, Any]]:
    """Parse a JSON string into a list of dicts."""
    return json.loads(raw) if raw else []


def load_task_checkpoint(task: Task) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load persisted messages and step history from a Task row."""
    messages = safe_json_loads_list(task.messages_json)
    history = safe_json_loads(task.result_json).get("steps", [])
    return messages, history


def format_tool_message(outcome: dict[str, Any]) -> dict[str, Any]:
    """Build the OpenAI-format tool result message appended to task history."""
    return {
        "role": "tool",
        "tool_call_id": outcome["tool_call_id"],
        "content": json.dumps({
            "success": outcome["success"],
            "status": outcome["status"],
            "output": outcome["output"],
        }),
    }


async def record_resolved_tool_outcome(
    session: AsyncSession,
    task_id: str,
    outcome: dict[str, Any],
) -> None:
    """Append a resolved approval's tool outcome onto the paused Task checkpoint."""
    task = await session.get(Task, task_id)
    if task is None:
        return

    if outcome.get("tool_call_id"):
        messages = safe_json_loads_list(task.messages_json)
        messages.append(format_tool_message(outcome))
        task.messages_json = json.dumps(messages)

    existing_result = safe_json_loads(task.result_json)
    steps = existing_result.get("steps", [])
    if steps:
        steps[-1].setdefault("tool_results", []).append(outcome)
    existing_result.setdefault("tool_results", []).append(outcome)
    task.result_json = json.dumps(existing_result)
    task.updated_at = datetime.now(timezone.utc)
    session.add(task)
    await session.commit()


async def transition_task(
    session: AsyncSession,
    task: Task,
    status: TaskStatus,
    result: dict[str, Any] | None = None,
    messages: list[dict[str, Any]] | None = None,
    event_bus: EventBus | None = None,
) -> Task:
    """Persist a task status transition (with optional result/messages checkpoint) and emit SSE."""
    task.status = status
    if result is not None:
        task.result_json = json.dumps(result)
    if messages is not None:
        task.messages_json = json.dumps(messages)
    task.updated_at = datetime.now(timezone.utc)
    session.add(task)
    await session.commit()
    await session.refresh(task)
    if event_bus is not None:
        await event_bus.publish(
            "task_updated",
            {"task_id": task.id, "status": task.status.value},
        )
    return task


async def update_task_plan(
    session: AsyncSession,
    task: Task,
    steps: list[dict[str, Any]],
    event_bus: EventBus | None = None,
) -> None:
    """Persist the current task's execution plan and emit an SSE update."""
    task.plan_json = json.dumps(steps)
    task.updated_at = datetime.now(timezone.utc)
    session.add(task)
    await session.commit()
    if event_bus is not None:
        await event_bus.publish(
            "task_plan_updated",
            {"task_id": task.id, "steps": steps},
        )
