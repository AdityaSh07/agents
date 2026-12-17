"""The manager's side: what is waiting, and the decision. Only people use this, never the agent."""
from collections import Counter
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.orm import Session

from app.api.uploads import image_response
from app.auth.deps import DbSession, require_role
from app.clock import utcnow
from app.db.models import (
    Claim, Employee, LeaveLedger, LeaveRequest, PolicyClause, RequestStatus, Role, Upload,
)
from app.limits import MANAGER_DECISION, limiter
from app.notifications.notify import notify
from app.tools import leave
from app.tools.common import audit, lock_employee

router = APIRouter(prefix="/api/manager", tags=["manager"])

Manager = Annotated[Employee, Depends(require_role(Role.MANAGER))]
Kind = Literal["leave", "claim"]  # both are numbered from 1, so the id alone is not enough
MODELS = {"leave": LeaveRequest, "claim": Claim}


class DecisionNote(BaseModel):
    note: str = Field(default="", max_length=500)  # shown to the employee


def _in_team_of(manager: Employee) -> ColumnElement[bool]:
    """Every manager of a team can decide, but never on their own requests."""
    return and_(Employee.team_id == manager.team_id, Employee.id != manager.id)


# --- What is waiting ---

def _pending(db: Session, model: type, manager: Employee) -> list[Any]:
    return list(db.scalars(
        select(model).join(Employee, Employee.id == model.employee_id)
        .where(_in_team_of(manager), model.status == RequestStatus.PENDING)
    ))


def _leave_details(db: Session, request: LeaveRequest) -> dict[str, Any]:
    away = leave.check_team_calendar(
        db, request.employee_id, request.start_date, request.end_date
    )
    return {
        "start": str(request.start_date), "end": str(request.end_date), "items": request.items,
        "reason": request.reason, "team_away": away.data,
        "holidays": leave.get_holidays(db, request.start_date, request.end_date).data,
        "balances": leave.get_leave_balance(db, request.employee_id).data,
    }


def _claim_details(claim: Claim) -> dict[str, Any]:
    return {
        "category": claim.category, "merchant": claim.merchant,
        "expense_date": str(claim.expense_date), "units": claim.units,
        "claimed": str(claim.claimed_amount), "eligible": str(claim.eligible_amount),
        "flagged": str(claim.flagged_amount), "notes": claim.notes,
        "has_receipt": claim.upload_id is not None,
    }


@router.get("/inbox")
def inbox(db: DbSession, manager: Manager) -> list[dict]:
    """Requests from the manager's own team that need a decision, oldest first."""
    found = [(kind, r) for kind, model in MODELS.items() for r in _pending(db, model, manager)]
    clause_ids = {c["clause_id"] for _, r in found for c in r.checks}
    clauses = {
        c.clause_id: {"title": c.title, "text": c.text}
        for c in db.scalars(select(PolicyClause).where(PolicyClause.clause_id.in_(clause_ids)))
    }
    return [
        {
            "kind": kind, "id": r.id, "created_at": r.created_at,
            "employee": {"id": r.employee.id, "name": r.employee.name},
            # Policy rules the app could not check by itself, with their full text
            "checks": [c | clauses.get(c["clause_id"], {}) for c in r.checks],
            **(_leave_details(db, r) if kind == "leave" else _claim_details(r)),
        }
        for kind, r in sorted(found, key=lambda pair: pair[1].created_at)
    ]


@router.get("/claims/{claim_id}/receipt")
def receipt(claim_id: int, db: DbSession, manager: Manager) -> Response:
    """The receipt on a claim from the manager's own team."""
    found = db.scalar(
        select(Upload).join(Claim, Claim.upload_id == Upload.id)
        .join(Employee, Employee.id == Claim.employee_id)
        .where(Claim.id == claim_id, _in_team_of(manager))
    )
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Receipt not found")
    return image_response(found)


# --- The decision ---

def _take_days(db: Session, employee: Employee, request: LeaveRequest) -> None:
    """Approved leave leaves the balance for good. Until now it was only held."""
    days: Counter[str] = Counter()
    for item in request.items:
        days[item["leave_type"]] += item["days"]
    totals = leave.ledger_totals(db, employee.id)
    for code, count in days.items():
        if totals.get(code, 0) < count:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{employee.name} no longer has {count} {code} left."
            )
        db.add(LeaveLedger(
            employee_id=employee.id, leave_type=code, delta=-count,
            reason=f"Leave request #{request.id}", leave_request_id=request.id,
        ))


def _notify(
    db: Session, kind: Kind, request: Any, employee: Employee, manager: Employee, note: str
) -> None:
    outcome = request.status.value.lower()
    if kind == "leave":
        details = {"request_id": request.id, "items": request.items}
    else:
        details = {"claim_id": request.id, **_claim_details(request)}
    notify(db, employee.id, f"{kind}_{outcome}", {"manager": manager.name, "note": note, **details})
    if kind == "leave" and outcome == "approved":
        hr = db.scalars(select(Employee.id).where(
            Employee.role == Role.HR, Employee.id != employee.id
        ))
        for hr_id in hr:
            notify(db, hr_id, "leave_fyi", {"employee": employee.name, **details})


def _decide(
    db: Session, manager: Employee, kind: Kind, request_id: int, new_status: RequestStatus,
    note: str,
) -> dict:
    model = MODELS[kind]
    employee_id = db.scalar(
        select(model.employee_id).join(Employee, Employee.id == model.employee_id)
        .where(model.id == request_id, _in_team_of(manager))
    )
    if employee_id is None:  # the same answer for another team's request
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found")
    # Locked in the same order as when employees submit, so the two cannot block each other
    employee = lock_employee(db, employee_id)
    request = db.scalar(select(model).where(model.id == request_id).with_for_update())
    if request.status != RequestStatus.PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"This request is already {request.status.value.lower()}."
        )
    request.status = new_status
    request.decided_by, request.decided_at = manager.id, utcnow()
    request.decision_note = note or None
    if kind == "leave" and new_status == RequestStatus.APPROVED:
        _take_days(db, employee, request)
    _notify(db, kind, request, employee, manager, note)
    outcome = new_status.value.lower()
    audit(db, manager.id, f"{kind}_{outcome}", "leave_request" if kind == "leave" else "claim",
          request.id, {"note": note})
    db.commit()
    return {"kind": kind, "id": request.id, "status": new_status.value}


@router.post("/requests/{kind}/{request_id}/approve")
@limiter.limit(MANAGER_DECISION)
def approve(
    request: Request, kind: Kind, request_id: int, db: DbSession, manager: Manager,
    body: DecisionNote = DecisionNote(),
) -> dict:
    return _decide(db, manager, kind, request_id, RequestStatus.APPROVED, body.note)


@router.post("/requests/{kind}/{request_id}/reject")
@limiter.limit(MANAGER_DECISION)
def reject(
    request: Request, kind: Kind, request_id: int, db: DbSession, manager: Manager,
    body: DecisionNote = DecisionNote(),
) -> dict:
    return _decide(db, manager, kind, request_id, RequestStatus.REJECTED, body.note)
