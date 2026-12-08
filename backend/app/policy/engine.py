"""Deterministic Policy Engine enforcing safety invariants."""

from app.core.models import PolicyAction, PolicyDecision, ProposedToolCall, RiskLevel
from app.tools.registry import Tool

TAINT_ESCALATED_TOOLS = {"todo_create", "memory_write"}
TODO_CONTENT_FIELDS = ("title", "description", "remind_at")


def _requires_taint_approval(tool_call: ProposedToolCall, tool: Tool) -> bool:
    if tool.name in TAINT_ESCALATED_TOOLS:
        return True
    if tool.name == "todo_update":
        return any(tool_call.args.get(field) is not None for field in TODO_CONTENT_FIELDS)
    return False


def evaluate_policy(
    tool_call: ProposedToolCall,
    tool: Tool | None,
    tainted: bool = False,
) -> PolicyDecision:
    """Evaluate a proposed tool call against the tool risk matrix and untrusted-input taint."""
    if tool is None:
        return PolicyDecision(
            tool_call_id=tool_call.id,
            tool_name=tool_call.tool_name,
            action=PolicyAction.DENY,
            reason=f"Unregistered tool '{tool_call.tool_name}' denied by default.",
        )

    risk_level = tool.risk_level

    if tainted and risk_level == RiskLevel.LEVEL_2 and _requires_taint_approval(tool_call, tool):
        return PolicyDecision(
            tool_call_id=tool_call.id,
            tool_name=tool_call.tool_name,
            action=PolicyAction.REQUIRE_APPROVAL,
            reason=f"Tool '{tool.name}' requires user approval after ingesting untrusted content.",
        )

    # Level 0, 1, 2: Internal reads, staging, and mutations are auto-approved
    if risk_level in (RiskLevel.LEVEL_0, RiskLevel.LEVEL_1, RiskLevel.LEVEL_2):
        return PolicyDecision(
            tool_call_id=tool_call.id,
            tool_name=tool_call.tool_name,
            action=PolicyAction.ALLOW,
            reason=f"Risk level {risk_level.name} is auto-approved.",
        )

    # Level 3, 4: External side-effects and payments require human approval
    if risk_level in (RiskLevel.LEVEL_3, RiskLevel.LEVEL_4):
        return PolicyDecision(
            tool_call_id=tool_call.id,
            tool_name=tool_call.tool_name,
            action=PolicyAction.REQUIRE_APPROVAL,
            reason=f"Risk level {risk_level.name} requires user approval.",
        )

    # Deny-by-default for unknown risk levels
    return PolicyDecision(
        tool_call_id=tool_call.id,
        tool_name=tool_call.tool_name,
        action=PolicyAction.DENY,
        reason="Unknown risk level denied by default.",
    )
