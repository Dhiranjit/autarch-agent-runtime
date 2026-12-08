"""Isolated Subagent runner with scoped tools and ephemeral working memory."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import json
from typing import Any
from pydantic import BaseModel, Field

from app.core.llm_client import LLMClient
from app.core.models import PolicyAction, ProposedToolCall, RiskLevel
from app.events.bus import EventBus
from app.policy.engine import evaluate_policy
from app.runtime.prompts import SUBAGENT_PROMPT
from app.tools.registry import Tool, execute_tool, get_tool, to_openai_tools


class SpawnSubagentArgs(BaseModel):
    domain: str = Field(
        description="Domain whose read-only tools should be granted to the subagent."
    )
    instruction: str = Field(
        description="Clear task instruction for the subagent, including how to format the returned data."
    )
    context: str = Field(
        default="",
        description=(
            "Relevant supporting context for the subagent. The subagent is isolated and cannot see "
            "conversation history, persistent memory, working notes, or todos—include any relevant "
            "user facts, contacts, standing rules, or background details needed for the instruction."
        ),
    )

    model_config = {"extra": "ignore"}


class SubagentRunner:
    """Runs a specialized subagent in an isolated context window with scoped tools."""

    def __init__(
        self,
        llm_client: LLMClient,
        tools: Sequence[Tool] | None = None,
        name: str = "subagent",
        system_prompt: str = SUBAGENT_PROMPT,
        max_steps: int = 8,
        event_bus: EventBus | None = None,
    ) -> None:
        self.name = name
        self.system_prompt = system_prompt
        self.max_steps = max_steps
        self.llm = llm_client
        self.tools: list[Tool] = list(tools or [])
        self.event_bus = event_bus

    async def run(
        self,
        instruction: str,
        context: str = "",
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute an isolated while-tool-calls loop and return only the final summary."""
        openai_tools = to_openai_tools(self.tools) or None
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        parts = [f"Current Time: {now}", f"Instruction: {instruction}"]
        if context:
            parts.append(f"Context:\n{context}")
        user_content = "\n\n".join(parts)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_content},
        ]

        for step in range(1, self.max_steps + 1):
            if self.event_bus is not None:
                await self.event_bus.publish(
                    "subagent_step",
                    {
                        "task_id": task_id,
                        "subagent": self.name,
                        "step": step,
                        "phase": "thinking",
                    },
                )

            assistant_msg = await self.llm.chat(messages=messages, tools=openai_tools)
            tool_calls = [tc for tc in (assistant_msg.tool_calls or []) if tc.type == "function"]

            assistant_entry: dict[str, Any] = {
                "role": "assistant",
                "content": assistant_msg.content,
            }
            if tool_calls:
                assistant_entry["tool_calls"] = [tc.model_dump() for tc in tool_calls]
            messages.append(assistant_entry)

            if not tool_calls:
                return {
                    "subagent": self.name,
                    "status": "completed",
                    "output": assistant_msg.content or "",
                    "steps_taken": step,
                }

            for tc in tool_calls:
                tool_name = tc.function.name
                parsed_args = json.loads(tc.function.arguments or "{}")

                decision = evaluate_policy(
                    ProposedToolCall(id=tc.id, tool_name=tool_name, args=parsed_args),
                    get_tool(self.tools, tool_name),
                )
                if decision.action != PolicyAction.ALLOW:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps({
                            "success": False,
                            "output": (
                                f"Subagent '{self.name}' is not permitted to execute "
                                f"'{tool_name}' ({decision.action.value}: {decision.reason})."
                            ),
                        }),
                    })
                    continue

                tool_res = await execute_tool(
                    self.tools,
                    tool_name=tool_name,
                    args=parsed_args,
                    tool_call_id=tc.id,
                )
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps({
                        "success": tool_res.success,
                        "output": tool_res.output,
                    }),
                })

        return {
            "subagent": self.name,
            "status": "max_steps_exceeded",
            "output": f"Subagent '{self.name}' exceeded max_steps ({self.max_steps}).",
            "steps_taken": self.max_steps,
        }


def build_spawn_subagent_tool(
    domains: Mapping[str, Sequence[Tool]],
    llm_client: LLMClient,
    event_bus: EventBus | None = None,
    max_risk_level: RiskLevel = RiskLevel.LEVEL_0,
    max_steps: int = 8,
    system_prompt: str = SUBAGENT_PROMPT,
) -> Tool:
    """Create the `spawn_subagent` tool backed by domain-scoped, risk-filtered tools."""
    available_domains = ", ".join(domains.keys())

    async def _spawn_subagent(
        domain: str,
        instruction: str,
        context: str = "",
    ) -> dict[str, Any]:
        if domain not in domains:
            return {
                "subagent": f"{domain}_subagent",
                "status": "error",
                "output": f"Unknown domain '{domain}'. Available domains: {available_domains}.",
                "steps_taken": 0,
            }

        scoped_tools = [t for t in domains[domain] if t.risk_level <= max_risk_level]
        runner = SubagentRunner(
            llm_client=llm_client,
            tools=scoped_tools,
            name=f"{domain}_subagent",
            system_prompt=system_prompt,
            max_steps=max_steps,
            event_bus=event_bus,
        )
        result = await runner.run(instruction=instruction, context=context)
        if any(t.untrusted for t in scoped_tools):
            result["untrusted"] = True
        return result

    return Tool(
        name="spawn_subagent",
        description=(
            "Spawn an isolated read-only subagent to gather, inspect, or summarize information "
            f"for a specific tool domain and return a concise result. Available domains: {available_domains}."
        ),
        parameters=SpawnSubagentArgs,
        risk_level=RiskLevel.LEVEL_0,
        func=_spawn_subagent,
    )
