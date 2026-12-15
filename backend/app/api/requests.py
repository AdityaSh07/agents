"""The employee's own requests and balances."""
from fastapi import APIRouter

from app.auth.deps import CurrentUser, DbSession
from app.tools import leave

router = APIRouter(prefix="/api", tags=["requests"])

LIMIT = 100


@router.get("/requests")
def my_requests(db: DbSession, user: CurrentUser) -> list[dict]:
    """Leave requests and claims together, newest first."""
    return leave.get_my_requests(db, user.id, LIMIT).data


@router.get("/balances")
def my_balances(db: DbSession, user: CurrentUser) -> list[dict]:
    """Empty until the leave policy has been loaded."""
    return leave.get_leave_balance(db, user.id).data or []
