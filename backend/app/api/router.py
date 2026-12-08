"""FastAPI routes for Orchestrator task execution, approvals, tool listing, and SSE events."""

import asyncio
from datetime import datetime
import json
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlmodel import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.core.models import ApprovalStatus, TaskStatus, UserApprovalAction
from app.db.database import async_session_maker, get_session
from app.db.models import Approval, Routine, Task, Todo
from app.deps import AppContainer, get_container
from app.runtime.agent import AgentRuntime
from app.runtime.scheduler import compute_next_run, ensure_utc, parse_iso_utc

router = APIRouter(prefix="/api")

_background_tasks: set[asyncio.Task[None]] = set()


def _iso_utc(dt: datetime | None) -> str | None:
    return ensure_utc(dt).isoformat() if dt is not None else None


def _serialize_todo(todo: Todo) -> dict:
    return {
        "id": todo.id,
        "title": todo.title,
        "description": todo.description,
        "completed": todo.completed,
        "remind_at": _iso_utc(todo.remind_at),
        "reminded_at": _iso_utc(todo.reminded_at),
        "created_at": _iso_utc(todo.created_at),
    }


def _serialize_routine(routine: Routine) -> dict:
    return {
        "id": routine.id,
        "name": routine.name,
        "prompt": routine.prompt,
        "schedule_type": routine.schedule_type,
        "cron_expr": routine.cron_expr,
        "timezone": routine.timezone,
        "enabled": routine.enabled,
        "next_run_at": _iso_utc(routine.next_run_at),
        "last_run_at": _iso_utc(routine.last_run_at),
        "created_at": _iso_utc(routine.created_at),
    }


class CreateTaskRequest(BaseModel):
    prompt: str


class ResolveApprovalRequest(BaseModel):
    action: UserApprovalAction
    resolved_by: str = "user"


class UpdateTodoRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    completed: bool | None = None
    remind_at: str | None = None
    clear_remind_at: bool = False


class CreateRoutineRequest(BaseModel):
    name: str
    prompt: str
    schedule_type: Literal["cron", "once"] = "cron"
    cron_expr: str | None = None
    run_at: str | None = None
    timezone: str | None = None
    enabled: bool = True


class UpdateRoutineRequest(BaseModel):
    name: str | None = None
    prompt: str | None = None
    schedule_type: Literal["cron", "once"] | None = None
    cron_expr: str | None = None
    run_at: str | None = None
    timezone: str | None = None
    enabled: bool | None = None


async def _process_approval_in_background(approval_id: str, runtime: AgentRuntime) -> None:
    async with async_session_maker() as session:
        await runtime.process_resolved_approval(session=session, approval_id=approval_id)


@router.post("/tasks")
async def create_task(
    request: CreateTaskRequest,
    session: AsyncSession = Depends(get_session),
    container: AppContainer = Depends(get_container),
):
    """Create a task and start the Orchestrator loop in the background."""
    prompt = request.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Task prompt must not be empty.")

    task = Task(
        source_type="user",
        status=TaskStatus.QUEUED,
        context_json=json.dumps({"prompt": prompt}),
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)

    container.scheduler.spawn_task(task.id)

    return {
        "task_id": task.id,
        "status": task.status,
    }


@router.get("/tasks")
async def list_tasks(
    session: AsyncSession = Depends(get_session),
    limit: int = Query(default=30, le=100),
):
    """List recent tasks."""
    statement = select(Task).order_by(desc(Task.created_at)).limit(limit)
    res = await session.exec(statement)
    return res.all()


@router.get("/approvals")
async def list_approvals(
    session: AsyncSession = Depends(get_session),
    task_id: str | None = Query(default=None),
    status: ApprovalStatus | None = Query(default=None),
    limit: int = Query(default=30, le=100),
):
    """List recent tool approvals, optionally filtered by task_id or status."""
    statement = select(Approval).order_by(desc(Approval.created_at)).limit(limit)
    if task_id is not None:
        statement = statement.where(Approval.task_id == task_id)
    if status is not None:
        statement = statement.where(Approval.status == status)
    res = await session.exec(statement)
    return res.all()


@router.post("/approvals/{approval_id}/resolve")
async def resolve_approval(
    approval_id: str,
    request: ResolveApprovalRequest,
    session: AsyncSession = Depends(get_session),
    container: AppContainer = Depends(get_container),
):
    """Mark a pending approval APPROVED/REJECTED and run tool execution + resume in the background."""
    try:
        approval, changed = await container.approval_manager.mark_resolved(
            session=session,
            approval_id=approval_id,
            action=request.action,
            resolved_by=request.resolved_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if changed:
        bg_task = asyncio.create_task(
            _process_approval_in_background(approval.id, container.runtime)
        )
        _background_tasks.add(bg_task)
        bg_task.add_done_callback(_background_tasks.discard)

    return {
        "approval_id": approval.id,
        "task_id": approval.task_id,
        "status": approval.status,
    }


@router.get("/tools")
async def list_tools(container: AppContainer = Depends(get_container)):
    """List registered tools and workflows available to the Orchestrator."""
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "risk_level": int(tool.risk_level),
        }
        for tool in container.tools
    ]


@router.get("/todos")
async def list_todos(
    session: AsyncSession = Depends(get_session),
    limit: int = Query(default=50, le=200),
):
    """List permanent user todos ordered newest first."""
    statement = select(Todo).order_by(desc(Todo.created_at)).limit(limit)
    res = await session.exec(statement)
    return [_serialize_todo(t) for t in res.all()]


@router.patch("/todos/{todo_id}")
async def update_todo(
    todo_id: str,
    request: UpdateTodoRequest,
    session: AsyncSession = Depends(get_session),
):
    """Update a todo's title, description, completion state, or reminder timestamp."""
    todo = await session.get(Todo, todo_id)
    if todo is None:
        raise HTTPException(status_code=404, detail="Todo not found.")
    if request.title is not None:
        todo.title = request.title
    if request.description is not None:
        todo.description = request.description
    if request.completed is not None:
        todo.completed = request.completed
    if request.clear_remind_at:
        todo.remind_at = None
        todo.reminded_at = None
    elif request.remind_at is not None:
        todo.remind_at = parse_iso_utc(request.remind_at)
        todo.reminded_at = None
    session.add(todo)
    await session.commit()
    await session.refresh(todo)
    return _serialize_todo(todo)


@router.delete("/todos/{todo_id}")
async def delete_todo(
    todo_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Delete a todo item."""
    todo = await session.get(Todo, todo_id)
    if todo is None:
        raise HTTPException(status_code=404, detail="Todo not found.")
    await session.delete(todo)
    await session.commit()
    return {"deleted": True, "id": todo_id}


@router.get("/routines")
async def list_routines(
    session: AsyncSession = Depends(get_session),
    limit: int = Query(default=50, le=200),
):
    """List scheduled routines ordered newest first."""
    statement = select(Routine).order_by(desc(Routine.created_at)).limit(limit)
    res = await session.exec(statement)
    return [_serialize_routine(r) for r in res.all()]


@router.post("/routines")
async def create_routine(
    request: CreateRoutineRequest,
    session: AsyncSession = Depends(get_session),
    container: AppContainer = Depends(get_container),
):
    """Create a scheduled routine."""
    tz = request.timezone or container.default_timezone
    parsed_run_at = parse_iso_utc(request.run_at) if request.run_at else None
    next_run = compute_next_run(
        schedule_type=request.schedule_type,
        cron_expr=request.cron_expr,
        run_at=parsed_run_at,
        tz_name=tz,
    )
    routine = Routine(
        name=request.name.strip(),
        prompt=request.prompt.strip(),
        schedule_type=request.schedule_type,
        cron_expr=request.cron_expr if request.schedule_type == "cron" else None,
        timezone=tz,
        enabled=request.enabled,
        next_run_at=next_run if request.enabled else None,
    )
    session.add(routine)
    await session.commit()
    await session.refresh(routine)
    return _serialize_routine(routine)


@router.patch("/routines/{routine_id}")
async def update_routine(
    routine_id: str,
    request: UpdateRoutineRequest,
    session: AsyncSession = Depends(get_session),
):
    """Update a routine's fields or toggle enabled state."""
    routine = await session.get(Routine, routine_id)
    if routine is None:
        raise HTTPException(status_code=404, detail="Routine not found.")

    if request.name is not None:
        routine.name = request.name.strip()
    if request.prompt is not None:
        routine.prompt = request.prompt.strip()
    if request.schedule_type is not None:
        routine.schedule_type = request.schedule_type
    if request.cron_expr is not None:
        routine.cron_expr = request.cron_expr
    if request.timezone is not None:
        routine.timezone = request.timezone
    if request.enabled is not None:
        routine.enabled = request.enabled

    schedule_changed = any(
        val is not None
        for val in (request.schedule_type, request.cron_expr, request.run_at, request.timezone)
    )
    if not routine.enabled:
        routine.next_run_at = None
    elif schedule_changed or routine.next_run_at is None:
        parsed_run_at = parse_iso_utc(request.run_at) if request.run_at else routine.next_run_at
        routine.next_run_at = compute_next_run(
            schedule_type=routine.schedule_type,
            cron_expr=routine.cron_expr,
            run_at=parsed_run_at,
            tz_name=routine.timezone,
        )

    session.add(routine)
    await session.commit()
    await session.refresh(routine)
    return _serialize_routine(routine)


@router.delete("/routines/{routine_id}")
async def delete_routine(
    routine_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Delete a scheduled routine."""
    routine = await session.get(Routine, routine_id)
    if routine is None:
        raise HTTPException(status_code=404, detail="Routine not found.")
    await session.delete(routine)
    await session.commit()
    return {"deleted": True, "id": routine_id}


@router.get("/events")
async def events_stream(container: AppContainer = Depends(get_container)):
    """SSE endpoint for live real-time agent steps, workflow steps, approvals, and tool calls."""
    return EventSourceResponse(container.event_bus.subscribe())
