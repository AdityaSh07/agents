"""HR can see who is on leave, but not change anything."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.auth.deps import DbSession, require_role
from app.clock import today
from app.db.models import Employee, LeaveRequest, RequestStatus, Role

router = APIRouter(
    prefix="/api/hr", tags=["hr"], dependencies=[Depends(require_role(Role.HR))]
)

DAYS_SHOWN = timedelta(days=30)


@router.get("/leave")
def leave_overview(
    db: DbSession, start: date | None = None, end: date | None = None
) -> list[dict]:
    """Approved and pending leave for everyone. The next 30 days unless dates are given.

    The reason is left out, because it was written for the manager.
    """
    start = start or today()
    end = end or start + DAYS_SHOWN
    rows = db.execute(
        select(LeaveRequest, Employee.name)
        .join(Employee, Employee.id == LeaveRequest.employee_id)
        .where(
            LeaveRequest.status.in_((RequestStatus.APPROVED, RequestStatus.PENDING)),
            LeaveRequest.start_date <= end, LeaveRequest.end_date >= start,
        )
        .order_by(LeaveRequest.start_date, Employee.name)
    )
    return [
        {
            "id": r.id, "employee": name, "status": r.status.value,
            "start": str(r.start_date), "end": str(r.end_date), "items": r.items,
        }
        for r, name in rows
    ]
