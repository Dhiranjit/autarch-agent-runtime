"""Policy-gated tool execution and audit logging for the Orchestrator runtime."""

from collections.abc import Sequence
import json
from typing import Any
from sqlmodel.ext.asyncio.session import AsyncSession

from app.approval.manager import ApprovalManager
from app.core.models import PolicyAction, ProposedToolCall, UserApprovalAction
from app.db.models import Approval, AuditLog, Task
from app.policy.engine import evaluate_policy
from app.runtime.state import safe_json_loads
from app.tools.registry import Tool, execute_tool, get_tool


def _log_tool_audit(
    session: AsyncSession,
    task_id: str,
    event_type: str,
    tool_name: str,
    risk_level: int | None,
    policy_decision: str | None,
    actor: str,
    payload: dict[str, Any],
    approval_id: str | None = None,
) -> None:
    session.add(
        AuditLog(
            task_id=task_id,
            approval_id=approval_id,
            event_type=event_type,
            tool_name=tool_name,
            risk_level=risk_level,
            policy_decision=policy_decision,
            actor=actor,
            payload_json=json.dumps(payload),
        )
    )


async def _execute_and_audit(
    session: AsyncSession,
    task_id: str,
    tools: Sequence[Tool],
    tool_call: ProposedToolCall,
    actor: str,
    policy_decision: str | None,
    status: str,
    approval_id: str | None = None,
) -> dict[str, Any]:
    tool = get_tool(tools, tool_call.tool_name)
    risk_level = int(tool.risk_level) if tool else None
    tool_res = await execute_tool(
        tools,
        tool_call.tool_name,
        tool_call.args,
        tool_call_id=tool_call.id,
    )
    _log_tool_audit(
        session=session,
        task_id=task_id,
        approval_id=approval_id,
        event_type="tool_executed" if tool_res.success else "tool_failed",
        tool_name=tool_call.tool_name,
        risk_level=risk_level,
        policy_decision=policy_decision,
        actor=actor,
        payload={
            "tool_call_id": tool_call.id,
            "args": tool_call.args,
            "output": tool_res.output,
            "success": tool_res.success,
        },
    )
    await session.commit()
    return {
        "tool_call_id": tool_call.id,
        "tool_name": tool_call.tool_name,
        "args": tool_call.args,
        "success": tool_res.success,
        "output": tool_res.output,
        "status": status,
    }


async def evaluate_and_run_tool_call(
    session: AsyncSession,
    task: Task,
    tool_call: ProposedToolCall,
    tools: Sequence[Tool],
    approval_manager: ApprovalManager,
    tainted: bool = False,
) -> dict[str, Any]:
    """Evaluate a proposed tool call against policy; execute, deny, or request approval."""
    tool = get_tool(tools, tool_call.tool_name)
    decision = evaluate_policy(tool_call, tool, tainted=tainted)
    risk_level = int(tool.risk_level) if tool else None

    if decision.action == PolicyAction.ALLOW:
        return await _execute_and_audit(
            session=session,
            task_id=task.id,
            tools=tools,
            tool_call=tool_call,
            actor="policy_auto",
            policy_decision=PolicyAction.ALLOW,
            status="ALLOW",
        )

    if decision.action == PolicyAction.REQUIRE_APPROVAL:
        approval = await approval_manager.request_approval(
            session=session,
            task_id=task.id,
            tool_call=tool_call,
            risk_level=risk_level,
        )
        return {
            "tool_call_id": tool_call.id,
            "approval_id": approval.id,
            "tool_name": tool_call.tool_name,
            "args": tool_call.args,
            "success": False,
            "output": f"Waiting for user approval (approval_id={approval.id}).",
            "status": "REQUIRE_APPROVAL",
        }

    _log_tool_audit(
        session=session,
        task_id=task.id,
        event_type="tool_denied",
        tool_name=tool_call.tool_name,
        risk_level=risk_level,
        policy_decision=PolicyAction.DENY,
        actor="policy_auto",
        payload={
            "tool_call_id": tool_call.id,
            "args": tool_call.args,
            "reason": decision.reason,
        },
    )
    await session.commit()
    return {
        "tool_call_id": tool_call.id,
        "tool_name": tool_call.tool_name,
        "args": tool_call.args,
        "success": False,
        "output": decision.reason,
        "status": "DENY",
        "reason": decision.reason,
    }


async def execute_approved_tool_call(
    session: AsyncSession,
    approval: Approval,
    tools: Sequence[Tool],
) -> dict[str, Any]:
    """Execute a tool call that was explicitly approved by the user."""
    args = safe_json_loads(approval.proposed_args_json)
    return await _execute_and_audit(
        session=session,
        task_id=approval.task_id,
        tools=tools,
        tool_call=ProposedToolCall(
            id=approval.tool_call_id,
            tool_name=approval.tool_name,
            args=args,
        ),
        actor="user_approved",
        policy_decision="APPROVED",
        status="APPROVED",
        approval_id=approval.id,
    )


async def record_rejected_tool_call(
    session: AsyncSession,
    approval: Approval,
    tools: Sequence[Tool],
) -> dict[str, Any]:
    """Audit and build the tool outcome for a user-rejected approval."""
    args = safe_json_loads(approval.proposed_args_json)
    tool = get_tool(tools, approval.tool_name)
    risk_level = int(tool.risk_level) if tool else None

    _log_tool_audit(
        session=session,
        task_id=approval.task_id,
        approval_id=approval.id,
        event_type="approval_resolved",
        tool_name=approval.tool_name,
        risk_level=risk_level,
        policy_decision="REJECTED",
        actor="user_rejected",
        payload={"action": UserApprovalAction.REJECT},
    )
    await session.commit()
    return {
        "tool_call_id": approval.tool_call_id,
        "tool_name": approval.tool_name,
        "args": args,
        "success": False,
        "output": f"User rejected execution of tool '{approval.tool_name}'.",
        "status": "REJECTED",
    }
