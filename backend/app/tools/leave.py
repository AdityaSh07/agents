"""Leave: balances, calendar, planning, submitting and cancelling."""
from collections import Counter
from collections.abc import Sequence
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clock import today
from app.db.models import (
    Claim, Employee, Holiday, LeaveLedger, LeaveRequest, LeaveType, RequestStatus,
)
from app.notifications.outbox import enqueue
from app.rules.rule_engine import (
    LeaveItem, LeaveResult, LeaveTypeRule, RuleNote, available, is_working_day, split_leave,
)
from app.tools.approvals import CancelLeave, SubmitLeave, use_approval
from app.tools.common import (
    ToolError, ToolResult, approver_of, audit, general_clauses, lock_employee,
)

LIVE = (RequestStatus.PENDING, RequestStatus.APPROVED)


def ledger_totals(db: Session, employee_id: int) -> dict[str, int]:
    rows = db.execute(
        select(LeaveLedger.leave_type, func.sum(LeaveLedger.delta))
        .where(LeaveLedger.employee_id == employee_id)
        .group_by(LeaveLedger.leave_type)
    )
    return {code: int(total) for code, total in rows}


def _live_items(
    db: Session, employee_id: int, statuses: tuple[RequestStatus, ...]
) -> list[LeaveItem]:
    requests = db.scalars(select(LeaveRequest).where(
        LeaveRequest.employee_id == employee_id, LeaveRequest.status.in_(statuses)
    ))
    return [LeaveItem.model_validate(item) for r in requests for item in r.items]


def _pending(db: Session, employee_id: int) -> Counter[str]:
    held: Counter[str] = Counter()
    for item in _live_items(db, employee_id, (RequestStatus.PENDING,)):
        held[item.leave_type] += item.days
    return held


# --- Read tools ---

def get_leave_balance(db: Session, employee_id: int) -> ToolResult:
    leave_types = list(db.scalars(select(LeaveType).order_by(LeaveType.code)))
    if not leave_types:
        return ToolResult(status="not_found", message="No leave policy has been loaded yet.")
    ledger, pending = ledger_totals(db, employee_id), _pending(db, employee_id)
    free = available(ledger, pending)
    return ToolResult(status="ok", data=[
        {
            "leave_type": t.code, "name": t.name, "available": free.get(t.code, 0),
            "pending": pending.get(t.code, 0), "quota": t.quota,
        }
        for t in leave_types
    ])


def check_team_calendar(db: Session, employee_id: int, start: date, end: date) -> ToolResult:
    """Teammates on approved leave. Leave type and reason are private, so they are left out."""
    me = db.get(Employee, employee_id)
    if me is None:
        return ToolResult(status="error", message="Employee not found.")
    rows = db.execute(
        select(Employee.name, LeaveRequest.start_date, LeaveRequest.end_date)
        .join(Employee, Employee.id == LeaveRequest.employee_id)
        .where(
            Employee.team_id == me.team_id, Employee.id != employee_id,
            LeaveRequest.status == RequestStatus.APPROVED,
            LeaveRequest.start_date <= end, LeaveRequest.end_date >= start,
        )
        .order_by(LeaveRequest.start_date)
    )
    return ToolResult(status="ok", data=[
        {"name": name, "start": str(first), "end": str(last)} for name, first, last in rows
    ])


def get_holidays(db: Session, start: date, end: date) -> ToolResult:
    rows = db.scalars(
        select(Holiday).where(Holiday.date.between(start, end)).order_by(Holiday.date)
    )
    return ToolResult(status="ok", data=[{"date": str(h.date), "name": h.name} for h in rows])


def get_my_requests(db: Session, employee_id: int, limit: int) -> ToolResult:
    """Leave requests and claims together, newest first."""
    leave = db.scalars(
        select(LeaveRequest).where(LeaveRequest.employee_id == employee_id)
        .order_by(LeaveRequest.created_at.desc()).limit(limit)
    )
    claims = db.scalars(
        select(Claim).where(Claim.employee_id == employee_id)
        .order_by(Claim.created_at.desc()).limit(limit)
    )
    rows = [
        {
            "kind": "leave", "id": r.id, "status": r.status.value, "items": r.items,
            "start": str(r.start_date), "end": str(r.end_date), "reason": r.reason,
            "decision_note": r.decision_note, "created_at": r.created_at.isoformat(),
        }
        for r in leave
    ] + [
        {
            "kind": "claim", "id": c.id, "status": c.status.value, "category": c.category,
            "merchant": c.merchant, "expense_date": str(c.expense_date),
            "claimed": str(c.claimed_amount), "eligible": str(c.eligible_amount),
            "flagged": str(c.flagged_amount), "decision_note": c.decision_note,
            "created_at": c.created_at.isoformat(),
        }
        for c in claims
    ]
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return ToolResult(status="ok", data=rows[:limit])


# --- Planning (no writes) ---

def last_day(db: Session, start: date, days: int) -> date:
    """The date on which `days` working days of leave from `start` end.

    A single day is always that day, even a holiday. The rules then say no leave is needed,
    where moving on would book a day nobody asked for.
    """
    if days == 1:
        return start
    holidays = set(db.scalars(select(Holiday.date)))
    day = start
    while True:
        days -= is_working_day(day, holidays)
        if days <= 0:
            return day
        day += timedelta(1)


def plan_leave(
    db: Session, employee_id: int, leave_type: str, start: date, end: date,
    planned: Sequence[LeaveItem] = (),
) -> LeaveResult:
    """Apply the rules to live data. Used for the plan card and again just before saving.

    `planned` is leave from earlier in the same plan, which is not saved yet but must count.
    """
    leave_types = {t.code: LeaveTypeRule.model_validate(t) for t in db.scalars(select(LeaveType))}
    if not leave_types:
        return LeaveResult(violations=[RuleNote(message="No leave policy has been loaded yet.")])
    holidays = set(db.scalars(select(Holiday.date)))
    pending = _pending(db, employee_id) + Counter()
    for item in planned:
        pending[item.leave_type] += item.days
    booked: dict[date, str] = {}
    for item in [*_live_items(db, employee_id, LIVE), *planned]:
        for offset in range((item.end - item.start).days + 1):
            booked[item.start + timedelta(offset)] = item.leave_type
    return split_leave(
        leave_type, start, end,
        leave_types=leave_types,
        balances=available(ledger_totals(db, employee_id), pending),
        holidays=holidays, today=today(), booked=booked, clauses=general_clauses(db),
    )


def find_pending(
    db: Session, employee_id: int, request_id: int | None, start: date | None, end: date | None
) -> list[LeaveRequest]:
    """The employee's pending leave matching a number or dates, or all of it if neither."""
    query = select(LeaveRequest).where(
        LeaveRequest.employee_id == employee_id, LeaveRequest.status == RequestStatus.PENDING
    ).order_by(LeaveRequest.start_date)
    if request_id is not None:
        query = query.where(LeaveRequest.id == request_id)
    elif start is not None:
        query = query.where(
            LeaveRequest.start_date <= (end or start), LeaveRequest.end_date >= start
        )
    return list(db.scalars(query))


# --- Write tools. Each runs in one transaction; the caller commits or rolls back. ---

def submit_leave(
    db: Session, employee_id: int, approval_id: str, payload: SubmitLeave
) -> ToolResult:
    employee = lock_employee(db, employee_id)
    approval = use_approval(db, approval_id, employee_id, "submit_leave", payload)
    if approval.result is not None:
        return ToolResult(status="ok", data=approval.result, message="Already submitted.")

    # The balance or calendar may have changed since the plan was shown
    items = payload.items
    plan = plan_leave(db, employee_id, items[0].leave_type, items[0].start, items[-1].end)
    if not plan.ok:
        raise ToolError(" ".join(v.message for v in plan.violations))
    if plan.items != items:
        raise ToolError("Your balance or calendar has changed since this plan was made. "
                        "Please ask for a new plan.")

    request = LeaveRequest(
        employee_id=employee_id, start_date=items[0].start, end_date=items[-1].end,
        items=[i.model_dump(mode="json") for i in items], reason=payload.reason,
        checks=[c.model_dump() for c in payload.checks],
    )
    db.add(request)
    db.flush()
    details = {"request_id": request.id, "items": request.items}
    enqueue(
        db, approver_of(employee), "leave_submitted",
        {"employee": employee.name, "reason": payload.reason, "checks": request.checks, **details},
        key=f"leave:{request.id}:submitted",
    )
    audit(db, employee_id, "leave_submitted", "leave_request", request.id,
          {"items": request.items, "approval_id": approval_id})
    approval.result = {**details, "status": request.status.value}
    return ToolResult(status="ok", data=approval.result, message="Sent to your manager.")


def cancel_leave(
    db: Session, employee_id: int, approval_id: str, payload: CancelLeave
) -> ToolResult:
    employee = lock_employee(db, employee_id)
    approval = use_approval(db, approval_id, employee_id, "cancel_leave", payload)
    if approval.result is not None:
        return ToolResult(status="ok", data=approval.result, message="Already cancelled.")

    request = db.scalar(select(LeaveRequest).where(
        LeaveRequest.id == payload.request_id, LeaveRequest.employee_id == employee_id
    ).with_for_update())
    if request is None:
        return ToolResult(status="not_found", message="You have no leave request with that number.")
    if request.status != RequestStatus.PENDING:
        raise ToolError(f"Only pending requests can be cancelled. This one is "
                        f"{request.status.value.lower()}.")
    request.status = RequestStatus.CANCELLED  # this also releases the hold on the balance
    enqueue(
        db, approver_of(employee), "leave_cancelled",
        {"employee": employee.name, "request_id": request.id, "items": request.items},
        key=f"leave:{request.id}:cancelled",
    )
    audit(db, employee_id, "leave_cancelled", "leave_request", request.id,
          {"approval_id": approval_id})
    approval.result = {"request_id": request.id, "status": request.status.value}
    return ToolResult(status="ok", data=approval.result, message="Leave request cancelled.")
