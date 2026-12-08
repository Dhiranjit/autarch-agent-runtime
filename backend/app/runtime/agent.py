"""Core Orchestrator runtime with policy-gated tool loop and approval checkpointing."""

from collections.abc import Sequence
import json
from typing import Any
from sqlmodel.ext.asyncio.session import AsyncSession

from app.approval.manager import ApprovalManager
from app.core.llm_client import LLMClient
from app.core.models import ApprovalStatus, ProposedToolCall, TaskStatus
from app.db.models import Approval, Task
from app.events.bus import EventBus
from app.runtime.context import (
    MemoryStore,
    build_dynamic_context,
    build_static_context,
)
from app.runtime.prompts import ORCHESTRATOR_PROMPT
from app.runtime.state import (
    format_tool_message,
    load_task_checkpoint,
    record_resolved_tool_outcome,
    safe_json_loads,
    transition_task,
    update_task_plan,
)
from app.runtime.tool_runner import (
    evaluate_and_run_tool_call,
    execute_approved_tool_call,
    record_rejected_tool_call,
)
from app.tools.registry import Tool, get_tool, to_openai_tools


def _is_task_tainted(
    history: list[dict[str, Any]],
    step_results: list[dict[str, Any]],
    tools: Sequence[Tool],
) -> bool:
    """Return True if any executed tool result in this task ingested untrusted external data."""
    outcomes = [
        res
        for entry in history
        for res in entry.get("tool_results", [])
    ] + step_results
    for res in outcomes:
        tool = get_tool(tools, str(res.get("tool_name", "")))
        if tool is not None and tool.untrusted:
            return True
        output = res.get("output")
        if isinstance(output, dict) and output.get("untrusted") is True:
            return True
    return False


class AgentRuntime:
    """Orchestrator runtime that executes a checkpointed while-tool-calls loop."""
    def __init__(
        self,
        llm_client: LLMClient,
        tools: Sequence[Tool],
        approval_manager: ApprovalManager,
        memory_store: MemoryStore,
        event_bus: EventBus,
        max_steps: int = 8,
        system_prompt: str = ORCHESTRATOR_PROMPT,
        timezone_name: str = "UTC",
    ) -> None:
        self.llm = llm_client
        self.tools: list[Tool] = list(tools)
        self.approval_manager = approval_manager
        self.memory_store = memory_store
        self.event_bus = event_bus
        self.max_steps = max_steps
        self.system_prompt = system_prompt
        self.timezone_name = timezone_name

    async def run_task(self, session: AsyncSession, task: Task) -> Task:
        """Execute or resume the orchestrator tool-calling loop for a task."""
        await transition_task(
            session,
            task,
            TaskStatus.EXECUTING,
            event_bus=self.event_bus,
        )

        openai_tools = to_openai_tools(self.tools) or None
        messages, history = load_task_checkpoint(task)

        dynamic_context = await build_dynamic_context(
            session=session,
            memory_store=self.memory_store,
            current_task_id=task.id,
            tz_name=self.timezone_name,
        )

        if not messages:
            static_context = build_static_context(self.memory_store)
            system_content = f"{self.system_prompt}\n\n{static_context}"
            task_input = safe_json_loads(task.context_json)
            user_content = (
                task_input["prompt"]
                if isinstance(task_input.get("prompt"), str)
                else json.dumps(task_input)
            )
            request_heading = (
                f"# Scheduled Routine ({task_input.get('routine_name', 'routine')})"
                if task.source_type == "routine"
                else "# User Request"
            )
            messages = [
                {"role": "system", "content": system_content},
                {
                    "role": "user",
                    "content": f"{dynamic_context}\n\n{request_heading}\n{user_content}",
                },
            ]
        else:
            messages.append({
                "role": "user",
                "content": f"Resuming after approval. Updated state:\n\n{dynamic_context}",
            })

        for step in range(len(history) + 1, self.max_steps + 1):
            await self.event_bus.publish(
                "agent_step",
                {"task_id": task.id, "step": step, "phase": "thinking"},
            )

            assistant_msg = await self.llm.chat(messages=messages, tools=openai_tools)
            tool_calls = [tc for tc in (assistant_msg.tool_calls or []) if tc.type == "function"]
            content = assistant_msg.content or ""

            await self.event_bus.publish(
                "agent_step",
                {
                    "task_id": task.id,
                    "step": step,
                    "phase": "thought",
                    "message": content,
                    "tool_count": len(tool_calls),
                },
            )

            assistant_entry: dict[str, Any] = {
                "role": "assistant",
                "content": assistant_msg.content,
            }
            if tool_calls:
                assistant_entry["tool_calls"] = [tc.model_dump() for tc in tool_calls]
            messages.append(assistant_entry)

            if not tool_calls:
                return await transition_task(
                    session,
                    task,
                    TaskStatus.COMPLETED,
                    result={"message": content, "steps": history},
                    messages=messages,
                    event_bus=self.event_bus,
                )

            step_results: list[dict[str, Any]] = []
            has_pending_approval = False

            for tc in tool_calls:
                tool_name = tc.function.name
                parsed_args = json.loads(tc.function.arguments or "{}")

                await self.event_bus.publish(
                    "tool_called",
                    {
                        "task_id": task.id,
                        "step": step,
                        "tool_call_id": tc.id,
                        "tool_name": tool_name,
                        "args": parsed_args,
                    },
                )

                outcome = await evaluate_and_run_tool_call(
                    session=session,
                    task=task,
                    tool_call=ProposedToolCall(
                        id=tc.id,
                        tool_name=tool_name,
                        args=parsed_args,
                    ),
                    tools=self.tools,
                    approval_manager=self.approval_manager,
                    tainted=_is_task_tainted(history, step_results, self.tools),
                )

                if outcome["status"] == "REQUIRE_APPROVAL":
                    has_pending_approval = True
                    continue

                if tool_name == "update_plan" and outcome["success"]:
                    await update_task_plan(
                        session=session,
                        task=task,
                        steps=outcome["output"],
                        event_bus=self.event_bus,
                    )

                await self.event_bus.publish(
                    "tool_result",
                    {
                        "task_id": task.id,
                        "step": step,
                        "tool_call_id": tc.id,
                        "tool_name": tool_name,
                        "success": outcome["success"],
                        "output": outcome["output"],
                        "status": outcome["status"],
                    },
                )
                messages.append(format_tool_message(outcome))
                step_results.append(outcome)

            history.append({
                "step": step,
                "thought": content,
                "tool_results": step_results,
            })

            if has_pending_approval:
                return await transition_task(
                    session,
                    task,
                    TaskStatus.WAITING_APPROVAL,
                    result={"steps": history},
                    messages=messages,
                    event_bus=self.event_bus,
                )

        return await transition_task(
            session,
            task,
            TaskStatus.FAILED,
            result={
                "error": f"Exceeded max_steps ({self.max_steps}) without completing.",
                "steps": history,
            },
            messages=messages,
            event_bus=self.event_bus,
        )

    async def process_resolved_approval(
        self,
        session: AsyncSession,
        approval_id: str,
    ) -> Task | None:
        """Execute or record a resolved approval in the background, then resume the task."""
        approval = await session.get(Approval, approval_id)
        if approval is None:
            return None

        if approval.status == ApprovalStatus.APPROVED:
            outcome = await execute_approved_tool_call(
                session=session,
                approval=approval,
                tools=self.tools,
            )
        else:
            outcome = await record_rejected_tool_call(
                session=session,
                approval=approval,
                tools=self.tools,
            )

        await record_resolved_tool_outcome(
            session=session,
            task_id=approval.task_id,
            outcome=outcome,
        )

        await self.event_bus.publish(
            "tool_result",
            {
                "task_id": approval.task_id,
                "tool_call_id": approval.tool_call_id,
                "tool_name": approval.tool_name,
                "success": outcome["success"],
                "output": outcome["output"],
                "status": outcome["status"],
            },
        )
        return await self.resume_after_approval(
            session=session,
            task_id=approval.task_id,
        )

    async def resume_after_approval(
        self,
        session: AsyncSession,
        task_id: str,
    ) -> Task | None:
        """Resume a paused WAITING_APPROVAL task once all its pending approvals are resolved."""
        task = await session.get(Task, task_id)
        if task is None:
            return None

        if await self.approval_manager.has_pending_approvals(session, task_id):
            return task

        return await self.run_task(session=session, task=task)
