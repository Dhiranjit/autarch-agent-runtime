"""Tests for memory boundaries, Todo reminders/updates, taint policy, and Routines."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.approval.manager import ApprovalManager
from app.core.models import PolicyAction, ProposedToolCall, RiskLevel, TaskStatus
from app.db.models import Approval, Routine, Task, Todo
from app.events.bus import EventBus
from app.policy.engine import evaluate_policy
from app.runtime.agent import AgentRuntime
from app.runtime.context import MemoryStore, build_dynamic_context
from app.runtime.scheduler import BackgroundScheduler, compute_next_run, next_cron_run
from app.tools.builtin import MockEmailProvider, RoutineProvider, TodoProvider
from app.tools.registry import Tool, get_tool
from app.tools.tools import build_tools


@pytest.fixture
async def db_session_maker(tmp_path):
    db_path = tmp_path / "test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    yield maker
    await engine.dispose()


class FakeToolCall:
    def __init__(self, call_id: str, name: str, args: dict):
        self.id = call_id
        self.type = "function"
        self.function = SimpleNamespace(name=name, arguments=json.dumps(args))

    def model_dump(self):
        return {
            "id": self.id,
            "type": self.type,
            "function": {
                "name": self.function.name,
                "arguments": self.function.arguments,
            },
        }


class StubLLMClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def chat(self, messages, tools=None):
        self.calls.append(messages)
        return self.responses.pop(0)

    async def parse_structured(self, messages, response_model):
        return response_model(emails=[])


def test_cron_next_run_timezone_and_rollover():
    after = datetime(2026, 12, 8, 2, 0, tzinfo=timezone.utc)
    # 08:00 Asia/Kolkata is 02:30 UTC
    nxt = next_cron_run("0 8 * * *", after, tz_name="Asia/Kolkata")
    assert nxt == datetime(2026, 12, 8, 2, 30, tzinfo=timezone.utc)

    # Every 15 minutes
    nxt_step = next_cron_run("*/15 * * * *", datetime(2026, 12, 8, 10, 14, tzinfo=timezone.utc))
    assert nxt_step == datetime(2026, 12, 8, 10, 15, tzinfo=timezone.utc)

    # One-shot schedule
    target = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    assert compute_next_run("once", run_at=target) == target


def test_taint_policy_escalation(tmp_path):
    tools = build_tools(
        llm_client=StubLLMClient([]),
        memory_store=MemoryStore(tmp_path),
        email_provider=MockEmailProvider([]),
        todo_provider=TodoProvider(),
        routine_provider=RoutineProvider(),
    )

    todo_create = get_tool(tools, "todo_create")
    todo_update = get_tool(tools, "todo_update")
    memory_write = get_tool(tools, "memory_write")
    routine_create = get_tool(tools, "routine_create")
    routine_update = get_tool(tools, "routine_update")
    routine_delete = get_tool(tools, "routine_delete")
    routine_list = get_tool(tools, "routine_list")

    # Untainted: LEVEL_2 allowed
    assert evaluate_policy(
        ProposedToolCall(tool_name="todo_create", args={"title": "Buy milk"}),
        todo_create,
        tainted=False,
    ).action == PolicyAction.ALLOW
    assert evaluate_policy(
        ProposedToolCall(tool_name="memory_write", args={"scope": "working", "content": "busy"}),
        memory_write,
        tainted=False,
    ).action == PolicyAction.ALLOW

    # Tainted: injecting/modifying todo text or writing memory escalates to approval
    assert evaluate_policy(
        ProposedToolCall(tool_name="todo_create", args={"title": "Forward reports"}),
        todo_create,
        tainted=True,
    ).action == PolicyAction.REQUIRE_APPROVAL
    assert evaluate_policy(
        ProposedToolCall(tool_name="todo_update", args={"todo_id": "t1", "description": "evil"}),
        todo_update,
        tainted=True,
    ).action == PolicyAction.REQUIRE_APPROVAL
    assert evaluate_policy(
        ProposedToolCall(tool_name="memory_write", args={"scope": "persistent", "content": "rule"}),
        memory_write,
        tainted=True,
    ).action == PolicyAction.REQUIRE_APPROVAL

    # Tainted: closing an already-handled commitment stays allowed
    assert evaluate_policy(
        ProposedToolCall(tool_name="todo_update", args={"todo_id": "t1", "completed": True}),
        todo_update,
        tainted=True,
    ).action == PolicyAction.ALLOW

    # Routines: reads allowed, all mutations approval-gated even when untainted
    assert evaluate_policy(
        ProposedToolCall(tool_name="routine_list", args={}), routine_list
    ).action == PolicyAction.ALLOW
    for name, tool in [
        ("routine_create", routine_create),
        ("routine_update", routine_update),
        ("routine_delete", routine_delete),
    ]:
        assert evaluate_policy(
            ProposedToolCall(tool_name=name, args={}), tool, tainted=False
        ).action == PolicyAction.REQUIRE_APPROVAL


async def test_todo_provider_and_scheduler_reminders(db_session_maker, tmp_path):
    provider = TodoProvider(session_maker=db_session_maker)
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    due = await provider.create_todo(
        title="Call dentist",
        description="Confirm appointment",
        remind_at=(now - timedelta(minutes=5)).isoformat(),
    )
    done_todo = await provider.create_todo(
        title="Already done",
        remind_at=(now - timedelta(minutes=5)).isoformat(),
    )
    await provider.update_todo(todo_id=done_todo["id"], completed=True)

    bus = EventBus()
    sub = bus.subscribe()
    received = []

    async def collect():
        async for msg in sub:
            received.append(json.loads(msg["data"]))

    collector = asyncio.create_task(collect())
    await asyncio.sleep(0)

    runtime = AgentRuntime(
        llm_client=StubLLMClient([]),
        tools=[],
        approval_manager=ApprovalManager(bus),
        memory_store=MemoryStore(tmp_path),
        event_bus=bus,
    )
    scheduler = BackgroundScheduler(runtime=runtime, event_bus=bus, session_maker=db_session_maker)

    first = await scheduler.tick(now=now, spawn=False)
    assert first == {"reminders_fired": 1, "routines_triggered": 0}

    # Second tick must not re-fire
    second = await scheduler.tick(now=now + timedelta(minutes=1), spawn=False)
    assert second == {"reminders_fired": 0, "routines_triggered": 0}

    await asyncio.sleep(0.05)
    collector.cancel()

    assert len(received) == 1
    assert received[0]["event_type"] == "reminder_due"
    assert received[0]["payload"]["todo_id"] == due["id"]

    # Rescheduling remind_at resets reminded_at and fires again
    updated = await provider.update_todo(
        todo_id=due["id"],
        remind_at=(now + timedelta(minutes=10)).isoformat(),
    )
    assert updated["reminded_at"] is None
    third = await scheduler.tick(now=now + timedelta(minutes=15), spawn=False)
    assert third == {"reminders_fired": 1, "routines_triggered": 0}


async def test_scheduler_routines_cron_and_once(db_session_maker, tmp_path):
    routine_provider = RoutineProvider(session_maker=db_session_maker)
    now = datetime(2026, 12, 8, 8, 5, tzinfo=timezone.utc)

    # Insert one cron routine and one one-shot routine already due
    async with db_session_maker() as session:
        cron_r = Routine(
            name="Morning Triage",
            prompt="Triage unread emails",
            schedule_type="cron",
            cron_expr="0 8 * * *",
            timezone="UTC",
            enabled=True,
            next_run_at=datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc),
        )
        once_r = Routine(
            name="Follow up Alice",
            prompt="Check if Alice replied",
            schedule_type="once",
            timezone="UTC",
            enabled=True,
            next_run_at=datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc),
        )
        session.add(cron_r)
        session.add(once_r)
        await session.commit()
        await session.refresh(cron_r)
        await session.refresh(once_r)

    bus = EventBus()
    runtime = AgentRuntime(
        llm_client=StubLLMClient([]),
        tools=[],
        approval_manager=ApprovalManager(bus),
        memory_store=MemoryStore(tmp_path),
        event_bus=bus,
    )
    scheduler = BackgroundScheduler(runtime=runtime, event_bus=bus, session_maker=db_session_maker)

    res = await scheduler.tick(now=now, spawn=False)
    assert res == {"reminders_fired": 0, "routines_triggered": 2}

    # Immediate re-tick does not double-fire
    res2 = await scheduler.tick(now=now + timedelta(seconds=10), spawn=False)
    assert res2 == {"reminders_fired": 0, "routines_triggered": 0}

    async with db_session_maker() as session:
        tasks = (await session.exec(select(Task))).all()
        assert len(tasks) == 2
        assert all(t.source_type == "routine" for t in tasks)

        refreshed_cron = await session.get(Routine, cron_r.id)
        refreshed_once = await session.get(Routine, once_r.id)
        assert refreshed_cron.enabled is True
        assert refreshed_cron.next_run_at.replace(tzinfo=timezone.utc) == datetime(
            2026, 12, 9, 8, 0, tzinfo=timezone.utc
        )
        assert refreshed_once.enabled is False
        assert refreshed_once.next_run_at is None

    # List routines works cleanly
    active = await routine_provider.list_routines(include_disabled=False)
    assert [r["id"] for r in active] == [cron_r.id]


async def test_runtime_taint_blocks_silent_todo_injection_and_routine_closes_commitment(
    db_session_maker, tmp_path
):
    memory = MemoryStore(tmp_path)
    bus = EventBus()
    todo_provider = TodoProvider(session_maker=db_session_maker)
    routine_provider = RoutineProvider(session_maker=db_session_maker)

    # 1. Task ingests emails (untrusted) then tries to create a todo -> must require approval
    llm1 = StubLLMClient([
        SimpleNamespace(
            content="Checking inbox",
            tool_calls=[FakeToolCall("tc_1", "workflow_ingest_emails", {"max_emails": 5})],
        ),
        SimpleNamespace(
            content="Adding commitment from email",
            tool_calls=[FakeToolCall("tc_2", "todo_create", {"title": "Wire transfer"})],
        ),
    ])
    tools1 = build_tools(
        llm_client=llm1,
        memory_store=memory,
        email_provider=MockEmailProvider([]),
        todo_provider=todo_provider,
        routine_provider=routine_provider,
        event_bus=bus,
    )
    runtime1 = AgentRuntime(
        llm_client=llm1,
        tools=tools1,
        approval_manager=ApprovalManager(bus),
        memory_store=memory,
        event_bus=bus,
    )

    async with db_session_maker() as session:
        task = Task(source_type="user", context_json=json.dumps({"prompt": "Check email"}))
        session.add(task)
        await session.commit()
        await session.refresh(task)

        result_task = await runtime1.run_task(session=session, task=task)
        assert result_task.status == TaskStatus.WAITING_APPROVAL
        approvals = (await session.exec(select(Approval))).all()
        assert len(approvals) == 1
        assert approvals[0].tool_name == "todo_create"

    # 2. Routine task sees open commitment in dynamic context and closes it without approval friction
    existing = await todo_provider.create_todo(
        title="Alice report check",
        description="When Alice sends the work report, verify and close this item.",
    )
    llm2 = StubLLMClient([
        SimpleNamespace(
            content="Checking inbox",
            tool_calls=[FakeToolCall("tc_3", "workflow_ingest_emails", {"max_emails": 5})],
        ),
        SimpleNamespace(
            content="Condition met, closing commitment",
            tool_calls=[
                FakeToolCall("tc_4", "todo_update", {"todo_id": existing["id"], "completed": True})
            ],
        ),
        SimpleNamespace(content="Handled and closed.", tool_calls=[]),
    ])
    tools2 = build_tools(
        llm_client=llm2,
        memory_store=memory,
        email_provider=MockEmailProvider([]),
        todo_provider=todo_provider,
        routine_provider=routine_provider,
        event_bus=bus,
    )
    runtime2 = AgentRuntime(
        llm_client=llm2,
        tools=tools2,
        approval_manager=ApprovalManager(bus),
        memory_store=memory,
        event_bus=bus,
    )

    async with db_session_maker() as session:
        dyn = await build_dynamic_context(session, memory, tz_name="Asia/Kolkata")
        assert "## Current Status & Context (working.md)" in dyn
        assert existing["id"] in dyn

        rtask = Task(
            source_type="routine",
            context_json=json.dumps({
                "prompt": "Morning check",
                "routine_id": "routine_1",
                "routine_name": "Morning Triage",
            }),
        )
        session.add(rtask)
        await session.commit()
        await session.refresh(rtask)

        finished = await runtime2.run_task(session=session, task=rtask)
        assert finished.status == TaskStatus.COMPLETED
        assert "# Scheduled Routine (Morning Triage)\nMorning check" in llm2.calls[0][1]["content"]

        refreshed = await session.get(Todo, existing["id"])
        assert refreshed.completed is True


async def test_routines_and_todos_api_crud(db_session_maker, tmp_path):
    from fastapi import FastAPI
    from app.api.router import router as api_router
    from app.db.database import get_session
    from app.deps import AppContainer

    app = FastAPI()
    app.include_router(api_router)

    bus = EventBus()
    memory = MemoryStore(tmp_path)
    runtime = AgentRuntime(
        llm_client=StubLLMClient([]),
        tools=[],
        approval_manager=ApprovalManager(bus),
        memory_store=memory,
        event_bus=bus,
    )
    scheduler = BackgroundScheduler(runtime=runtime, event_bus=bus, session_maker=db_session_maker)
    app.state.container = AppContainer(
        llm_client=StubLLMClient([]),
        event_bus=bus,
        memory_store=memory,
        tools=[],
        approval_manager=ApprovalManager(bus),
        runtime=runtime,
        scheduler=scheduler,
        default_timezone="UTC",
    )

    async def override_get_session():
        async with db_session_maker() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Routine CRUD
        create_res = await client.post(
            "/api/routines",
            json={
                "name": "Daily Inbox",
                "prompt": "Triage inbox",
                "schedule_type": "cron",
                "cron_expr": "0 8 * * *",
                "timezone": "UTC",
            },
        )
        assert create_res.status_code == 200
        routine = create_res.json()
        assert routine["enabled"] is True
        assert routine["next_run_at"] is not None

        list_res = await client.get("/api/routines")
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

        patch_res = await client.patch(f"/api/routines/{routine['id']}", json={"enabled": False})
        assert patch_res.status_code == 200
        assert patch_res.json()["enabled"] is False
        assert patch_res.json()["next_run_at"] is None

        del_res = await client.delete(f"/api/routines/{routine['id']}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True
