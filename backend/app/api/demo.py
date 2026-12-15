from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.auth.deps import DbSession
from app.config import get_settings
from app.db.models import Employee
from app.db.seed import ANITA, DEMO_PASSWORD, HR, RAHUL

router = APIRouter(prefix="/api/demo", tags=["demo"])

ONE_PER_ROLE = (RAHUL, ANITA, HR)  # in the order of the buttons


def _require_demo_mode() -> None:
    if not get_settings().demo_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


@router.get("/accounts")
def accounts(db: DbSession) -> dict:
    """One account per role for the login page. People who signed up are never listed."""
    _require_demo_mode()
    rows = db.scalars(select(Employee).where(Employee.id.in_(ONE_PER_ROLE)))
    people = sorted(rows, key=lambda e: ONE_PER_ROLE.index(e.id))
    return {
        "password": DEMO_PASSWORD,
        "accounts": [{"name": e.name, "email": e.email, "role": e.role} for e in people],
    }
