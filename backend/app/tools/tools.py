"""Tool factory grouping domain tools, workflows, and subagent spawning."""

from typing import Literal
from pydantic import BaseModel

from app.core.llm_client import LLMClient
from app.core.models import RiskLevel
from app.events.bus import EventBus
from app.features.email_triage import build_ingest_emails_tool
from app.runtime.context import MemoryScope, MemoryStore, MemoryWriteMode
from app.runtime.subagent import build_spawn_subagent_tool
from app.tools.builtin import MockEmailProvider, TodoProvider
from app.tools.registry import Tool


class CreateTodoArgs(BaseModel):
    title: str
    description: str = ""

    model_config = {"extra": "ignore"}


class ListTodosArgs(BaseModel):
    include_completed: bool = False

    model_config = {"extra": "ignore"}


class SendEmailArgs(BaseModel):
    to: str
    subject: str
    body: str

    model_config = {"extra": "ignore"}


class WriteMemoryArgs(BaseModel):
    scope: MemoryScope
    content: str
    mode: MemoryWriteMode = "append"

    model_config = {"extra": "ignore"}


PlanStepStatus = Literal["pending", "in_progress", "done", "failed"]


class PlanStep(BaseModel):
    title: str
    status: PlanStepStatus = "pending"

    model_config = {"extra": "ignore"}


class UpdatePlanArgs(BaseModel):
    steps: list[PlanStep]

    model_config = {"extra": "ignore"}


def _update_plan(steps: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{"title": s["title"].strip(), "status": s["status"]} for s in steps]


def build_tools(
    llm_client: LLMClient,
    memory_store: MemoryStore,
    email_provider: MockEmailProvider,
    todo_provider: TodoProvider,
    event_bus: EventBus | None = None,
) -> list[Tool]:
    """Assemble all orchestrator tools from injected providers and services."""
    todo_tools = [
        Tool(
            name="todo_create",
            description=(
                "Save a cross-task to-do, commitment, or reminder item in the Todo list. "
                "Only use for legitimate, actionable items across tasks—never for in-task steps, "
                "spam, promotional, or suspicious content."
            ),
            parameters=CreateTodoArgs,
            risk_level=RiskLevel.LEVEL_2,
            func=todo_provider.create_todo,
        ),
        Tool(
            name="todo_list",
            description="Read saved items from the permanent Todo list.",
            parameters=ListTodosArgs,
            risk_level=RiskLevel.LEVEL_0,
            func=todo_provider.list_todos,
        ),
    ]

    email_tools = [
        build_ingest_emails_tool(
            llm_client=llm_client,
            email_provider=email_provider,
            event_bus=event_bus,
        ),
        Tool(
            name="email_send",
            description=(
                "Draft and propose an outbound email with complete to, subject, and body fields "
                "once the recipient and message intent are known."
            ),
            parameters=SendEmailArgs,
            risk_level=RiskLevel.LEVEL_3,
            func=email_provider.send_email,
        ),
    ]

    memory_tools = [
        Tool(
            name="memory_write",
            description=(
                "Update a markdown memory file. "
                "Use mode='append' (default) to safely add new entries without losing existing notes, "
                "or mode='replace' when pruning finished items or rewriting existing notes. "
                "Use scope='persistent' for durable user facts, preferences, contacts, and standing rules (persistent.md). "
                "Use scope='working' for temporary short-term notes and ongoing context that aren't todos (working.md)."
            ),
            parameters=WriteMemoryArgs,
            risk_level=RiskLevel.LEVEL_2,
            func=memory_store.write,
        ),
    ]

    plan_tool = Tool(
        name="update_plan",
        description=(
            "Create or replace the step-by-step execution plan for the current task. "
            "Only use for genuinely multi-step work; pass the full ordered list of steps "
            "with statuses (pending, in_progress, done, failed)."
        ),
        parameters=UpdatePlanArgs,
        risk_level=RiskLevel.LEVEL_0,
        func=_update_plan,
    )

    domains = {
        "todo": todo_tools,
        "email": email_tools,
    }
    spawn_subagent_tool = build_spawn_subagent_tool(
        domains=domains,
        llm_client=llm_client,
        event_bus=event_bus,
    )

    return [
        *todo_tools,
        *email_tools,
        *memory_tools,
        plan_tool,
        spawn_subagent_tool,
    ]
