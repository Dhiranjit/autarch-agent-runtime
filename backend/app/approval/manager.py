"""Persistent Approval Manager for recording and querying human-in-the-loop decisions."""

from datetime import datetime, timezone
import json
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.models import (
    ApprovalStatus,
    PolicyAction,
    ProposedToolCall,
    UserApprovalAction,
)
from app.db.models import Approval, AuditLog
from app.events.bus import EventBus


class ApprovalManager:
    """Manages persistent approval records without owning tool execution or task state."""

    def __init__(self, event_bus: EventBus | None = None) -> None:
        self.event_bus = event_bus

    async def request_approval(
        self,
        session: AsyncSession,
        task_id: str,
        tool_call: ProposedToolCall,
        risk_level: int | None = None,
    ) -> Approval:
        approval = Approval(
            task_id=task_id,
            tool_call_id=tool_call.id,
            tool_name=tool_call.tool_name,
            proposed_args_json=json.dumps(tool_call.args),
            status=ApprovalStatus.PENDING,
        )
        session.add(approval)
        await session.flush()

        session.add(
            AuditLog(
                task_id=task_id,
                approval_id=approval.id,
                event_type="approval_requested",
                tool_name=tool_call.tool_name,
                risk_level=risk_level,
                policy_decision=PolicyAction.REQUIRE_APPROVAL,
                actor="system",
                payload_json=json.dumps({
                    "tool_call_id": tool_call.id,
                    "args": tool_call.args,
                }),
            )
        )
        await session.commit()
        await session.refresh(approval)

        if self.event_bus is not None:
            await self.event_bus.publish(
                "approval_requested",
                {
                    "approval_id": approval.id,
                    "task_id": task_id,
                    "tool_call_id": tool_call.id,
                    "tool_name": approval.tool_name,
                    "proposed_args": tool_call.args,
                },
            )
        return approval

    async def has_pending_approvals(
        self,
        session: AsyncSession,
        task_id: str,
    ) -> bool:
        """Check whether a task still has any unresolved PENDING approvals."""
        stmt = select(Approval.id).where(
            Approval.task_id == task_id,
            Approval.status == ApprovalStatus.PENDING,
        )
        return (await session.exec(stmt)).first() is not None

    async def mark_resolved(
        self,
        session: AsyncSession,
        approval_id: str,
        action: UserApprovalAction,
        resolved_by: str = "user",
    ) -> tuple[Approval, bool]:
        """Record a user's APPROVE/REJECT decision. Returns (approval, changed)."""
        approval = await session.get(Approval, approval_id)
        if not approval:
            raise ValueError(f"Approval '{approval_id}' not found.")

        if approval.status != ApprovalStatus.PENDING:
            return approval, False

        approval.status = (
            ApprovalStatus.APPROVED
            if action == UserApprovalAction.APPROVE
            else ApprovalStatus.REJECTED
        )
        approval.resolved_by = resolved_by
        approval.resolved_at = datetime.now(timezone.utc)
        session.add(approval)
        await session.commit()
        await session.refresh(approval)

        if self.event_bus is not None:
            await self.event_bus.publish(
                "approval_resolved",
                {
                    "approval_id": approval.id,
                    "task_id": approval.task_id,
                    "tool_call_id": approval.tool_call_id,
                    "tool_name": approval.tool_name,
                    "status": approval.status.value,
                },
            )
        return approval, True
