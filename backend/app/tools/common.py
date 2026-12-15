from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Employee, GeneralRule


class ToolResult(BaseModel):
    """What every tool returns."""
    status: Literal["ok", "not_found", "error"]
    data: Any = None
    message: str = ""
    retryable: bool = False  # a technical failure, so trying again may work


class ToolError(Exception):
    """A refusal with a message that is safe to show the employee."""


def lock_employee(db: Session, employee_id: int) -> Employee:
    """Make an employee's writes run one at a time, so two cannot spend the same balance."""
    employee = db.scalar(select(Employee).where(Employee.id == employee_id).with_for_update())
    if employee is None:
        raise ToolError("Employee not found.")
    return employee


def approver_of(employee: Employee) -> int:
    if employee.manager_id is None:
        raise ToolError("No reporting manager is set for you, so nobody can approve this.")
    return employee.manager_id


def general_clauses(db: Session) -> dict[str, str]:
    return {r.key: r.clause_id for r in db.scalars(select(GeneralRule))}


def audit(
    db: Session, actor_id: int, action: str, entity_type: str, entity_id: int, details: dict
) -> None:
    db.add(AuditLog(
        actor_id=actor_id, action=action, entity_type=entity_type, entity_id=str(entity_id),
        details=details,
    ))
