import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON, CheckConstraint, Date, DateTime, Enum, ForeignKey, Index, LargeBinary,
    Numeric, String, Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.clock import utcnow

JsonType = JSON().with_variant(JSONB(), "postgresql")
Money = Numeric(10, 2)


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class Role(enum.StrEnum):
    EMPLOYEE = "employee"
    MANAGER = "manager"
    HR = "hr"


class RequestStatus(enum.StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class OutboxStatus(enum.StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    SKIPPED = "SKIPPED"  # no email key configured; in-app notification only
    FAILED = "FAILED"


def enum_column(cls: type[enum.StrEnum], name: str) -> Enum:
    """Stored as text with a CHECK constraint, which is easier to migrate than a PG enum."""
    return Enum(
        cls, name=name, native_enum=False, create_constraint=True, length=20,
        values_callable=lambda e: [m.value for m in e],
    )


def new_uuid() -> str:
    return str(uuid.uuid4())


# --- People ---

class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(enum_column(Role, "employee_role"))
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), index=True)
    team_id: Mapped[int] = mapped_column(index=True)

    manager: Mapped["Employee | None"] = relationship(remote_side=[id])


# --- Policy data (enforced by the rule engine) ---

class LeaveType(Base):
    __tablename__ = "leave_types"

    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    quota: Mapped[int]
    max_consecutive: Mapped[int | None]  # None = no limit
    min_notice_days: Mapped[int]
    notice_in_working_days: Mapped[bool] = mapped_column(default=False)
    # Leave already taken can be applied for this many working days after returning.
    # None = it cannot.
    apply_within_days: Mapped[int | None]
    clause_id: Mapped[str] = mapped_column(String(80))
    # Clause behind each limit, when it differs: {"min_notice_days": "LEAVE-4.1"}
    field_clauses: Mapped[dict[str, str]] = mapped_column(JsonType, default=dict)
    # Type that covers the days this one cannot (CL -> EL)
    fallback_code: Mapped[str | None] = mapped_column(ForeignKey("leave_types.code"))


class ExpenseLimit(Base):
    __tablename__ = "expense_limits"

    category: Mapped[str] = mapped_column(String(30), primary_key=True)
    limit: Mapped[Decimal] = mapped_column(Money)
    per: Mapped[str] = mapped_column(String(20))
    receipt_required_above: Mapped[Decimal] = mapped_column(Money)
    max_age_days: Mapped[int | None]  # None = no deadline
    clause_id: Mapped[str] = mapped_column(String(80))
    field_clauses: Mapped[dict[str, str]] = mapped_column(JsonType, default=dict)


class GeneralRule(Base):
    """Clause behind a rule that belongs to no single leave type or category."""
    __tablename__ = "general_rules"

    key: Mapped[str] = mapped_column(String(30), primary_key=True)
    clause_id: Mapped[str] = mapped_column(String(80))


class ManagerCheck(Base):
    """A policy rule that the rule engine cannot check, so the manager is asked to."""
    __tablename__ = "manager_checks"

    id: Mapped[int] = mapped_column(primary_key=True)
    applies_to: Mapped[str] = mapped_column(String(10))  # leave or claim
    # Leave types or categories it is about. Empty = all of them.
    codes: Mapped[list[str]] = mapped_column(JsonType, default=list)
    clause_id: Mapped[str] = mapped_column(String(80))


class Holiday(Base):
    __tablename__ = "holidays"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))


class PolicyClause(Base):
    __tablename__ = "policy_clauses"

    clause_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    doc: Mapped[str] = mapped_column(String(255))  # file name
    page: Mapped[int]
    text: Mapped[str] = mapped_column(Text)


# --- Leave and claims ---

class LeaveRequest(Base):
    """While PENDING, its days count as a hold against the balance."""
    __tablename__ = "leave_requests"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_leave_dates"),
        Index("ix_leave_employee_status", "employee_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    # [{"leave_type": "CL", "start": "...", "end": "...", "days": 3}]
    items: Mapped[list[dict[str, Any]]] = mapped_column(JsonType)
    reason: Mapped[str] = mapped_column(Text, default="")
    # For the manager to check by hand: [{"clause_id": "LEAVE-5.1", "note": "..."}]
    checks: Mapped[list[dict[str, str]]] = mapped_column(JsonType, default=list)
    status: Mapped[RequestStatus] = mapped_column(
        enum_column(RequestStatus, "leave_status"), default=RequestStatus.PENDING
    )
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    employee: Mapped[Employee] = relationship(foreign_keys=[employee_id])


class LeaveLedger(Base):
    """Append-only. Balance = SUM(delta). Never update or delete rows in app code."""
    __tablename__ = "leave_ledger"
    __table_args__ = (
        CheckConstraint("delta <> 0", name="ck_ledger_delta"),
        Index("ix_ledger_employee_type", "employee_id", "leave_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    leave_type: Mapped[str] = mapped_column(ForeignKey("leave_types.code"))
    delta: Mapped[int]
    reason: Mapped[str] = mapped_column(String(200))
    leave_request_id: Mapped[int | None] = mapped_column(ForeignKey("leave_requests.id"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Upload(Base):
    __tablename__ = "uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    mime: Mapped[str] = mapped_column(String(50))
    bytes: Mapped[bytes] = mapped_column(LargeBinary)
    # What the vision model read. Claims use this, never a total passed on by the LLM.
    extracted: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint("claimed_amount > 0", name="ck_claim_amount"),
        Index("ix_claim_employee_status", "employee_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    category: Mapped[str] = mapped_column(ForeignKey("expense_limits.category"))
    merchant: Mapped[str] = mapped_column(String(200), default="")
    expense_date: Mapped[date] = mapped_column(Date)
    units: Mapped[int] = mapped_column(default=1)  # days or nights the bill covers
    claimed_amount: Mapped[Decimal] = mapped_column(Money)
    eligible_amount: Mapped[Decimal] = mapped_column(Money)  # within policy
    flagged_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))  # over policy
    upload_id: Mapped[str | None] = mapped_column(ForeignKey("uploads.id"))
    notes: Mapped[list[str]] = mapped_column(JsonType, default=list)  # shown to the approver
    checks: Mapped[list[dict[str, str]]] = mapped_column(JsonType, default=list)  # as for leave
    status: Mapped[RequestStatus] = mapped_column(
        enum_column(RequestStatus, "claim_status"), default=RequestStatus.PENDING
    )
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    employee: Mapped[Employee] = relationship(foreign_keys=[employee_id])


# --- Agent ---

class Conversation(Base):
    """The id doubles as the LangGraph thread_id."""
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="New chat")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Approval(Base):
    """One-time permission for one write, bound to an employee and the exact payload."""
    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    conversation_id: Mapped[str | None] = mapped_column(ForeignKey("conversations.id"))
    action: Mapped[str] = mapped_column(String(50))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    result: Mapped[dict[str, Any] | None] = mapped_column(JsonType)  # returned on a retry
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


# --- Notifications and audit ---

class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Outbox(Base):
    """Written in the same transaction as the change it announces; sent by a worker."""
    __tablename__ = "outbox"
    __table_args__ = (Index("ix_outbox_due", "status", "next_attempt_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    recipient_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    template: Mapped[str] = mapped_column(String(50))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    status: Mapped[OutboxStatus] = mapped_column(
        enum_column(OutboxStatus, "outbox_status"), default=OutboxStatus.PENDING
    )
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    action: Mapped[str] = mapped_column(String(50))
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str] = mapped_column(String(50))
    details: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
