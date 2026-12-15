"""One-time approvals. The backend issues one when a person clicks Approve; a write uses it."""
from datetime import date, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.db.models import Approval
from app.rules.rule_engine import LeaveItem
from app.tools.common import ToolError

LIFETIME = timedelta(minutes=10)

# Always two decimals, so 3200 and 3200.00 count as the same approved amount
Amount = Annotated[
    Decimal,
    Field(gt=0, max_digits=10, decimal_places=2),
    AfterValidator(lambda v: v.quantize(Decimal("0.01"))),
]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Check(Payload):
    """A policy rule that code cannot check, for the manager to look at."""
    clause_id: str = Field(max_length=80)
    note: str = Field(max_length=300)


class SubmitLeave(Payload):
    items: list[LeaveItem] = Field(min_length=1)
    reason: str = Field(default="", max_length=500)
    checks: list[Check] = []


class CancelLeave(Payload):
    request_id: int


class ClaimDetails(Payload):
    category: str
    merchant: str = Field(default="", max_length=200)
    expense_date: date
    claimed: Amount
    units: int = Field(default=1, ge=1, le=31)  # days or nights covered by the bill
    upload_id: str | None = None


class SubmitClaim(ClaimDetails):
    eligible: Amount  # the payable amount the employee saw and approved
    checks: list[Check] = []


PAYLOADS: dict[str, type[Payload]] = {
    "submit_leave": SubmitLeave,
    "cancel_leave": CancelLeave,
    "submit_claim": SubmitClaim,
}


def issue_approval(
    db: Session, employee_id: int, action: str, payload: dict[str, Any],
    conversation_id: str | None = None,
) -> str:
    """Record that this employee approved exactly this write. The caller commits.

    Only the graph node that follows a person's approval may call this. It is not a tool.
    """
    approval = Approval(
        employee_id=employee_id, conversation_id=conversation_id, action=action,
        payload=PAYLOADS[action].model_validate(payload).model_dump(mode="json"),
        expires_at=utcnow() + LIFETIME,
    )
    db.add(approval)
    db.flush()
    return approval.id


def use_approval(db: Session, approval_id: str, employee_id: int, action: str, payload: Payload) -> Approval:
    """Check an approval and mark it used, in the same transaction as the write.

    If it was already used for this same write, `result` is set and the caller returns that
    instead of writing again. This makes a retry after a lost reply safe.
    """
    approval = db.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
    matches = (
        approval is not None
        and approval.employee_id == employee_id
        and approval.action == action
        and approval.payload == payload.model_dump(mode="json")
    )
    if not matches:
        raise ToolError("This action has not been approved.")
    if approval.used_at is not None:
        return approval
    expires_at = approval.expires_at
    if expires_at.tzinfo is None:  # SQLite drops the timezone
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if utcnow() > expires_at:
        raise ToolError("The approval has expired. Please approve the plan again.")
    approval.used_at = utcnow()
    return approval
