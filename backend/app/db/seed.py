"""Create tables and load demo data. Wipes existing app data.

Leave types, expense limits and balances come only from the policy files in data/. Until
those exist, this loads just the demo accounts and holidays (see notes.md).

Run from backend/:  python -m app.db.seed
"""
from datetime import date, timedelta

from sqlalchemy import delete, func, inspect, select, text
from sqlalchemy.orm import Session

from app.auth.security import hash_password
from app.clock import today, utcnow
from app.db.models import (
    Base, Employee, Holiday, LeaveLedger, LeaveRequest, LeaveType, RequestStatus, Role,
)
from app.db.session import SessionLocal, engine
from app.rag.documents import load_clauses
from app.rag.policy_rules import load_rules, save_policy
from app.rules.rule_engine import working_days

DEMO_PASSWORD = "demo123"
# Created by LangGraph, and hold the text of every conversation
CHECKPOINT_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")

ANITA, HR, RAHUL, PRIYA, ARJUN, SNEHA, VIKRAM = range(1, 8)

# (id, name, email, role, manager_id). Fixed ids keep logins valid when this runs again.
EMPLOYEES = [
    (ANITA, "Anita Desai", "anita@demo", Role.MANAGER, None),
    (HR, "Meera Nair", "hr@demo", Role.HR, ANITA),
    (RAHUL, "Rahul Sharma", "rahul@demo", Role.EMPLOYEE, ANITA),
    (PRIYA, "Priya Iyer", "priya@demo", Role.EMPLOYEE, ANITA),
    (ARJUN, "Arjun Mehta", "arjun@demo", Role.EMPLOYEE, ANITA),
    (SNEHA, "Sneha Rao", "sneha@demo", Role.EMPLOYEE, ANITA),
    (VIKRAM, "Vikram Singh", "vikram@demo", Role.EMPLOYEE, ANITA),
]

# Fixed-date holidays only, so the calendar is right in any year
HOLIDAYS = [
    (1, 1, "New Year's Day"), (1, 26, "Republic Day"), (5, 1, "Labour Day"),
    (8, 15, "Independence Day"), (10, 2, "Gandhi Jayanti"), (12, 25, "Christmas Day"),
]


def seed(db: Session) -> None:
    """Replace all app data with the demo data set, in one transaction."""
    clauses = load_clauses()  # read first, so a bad policy file stops this before any delete
    rules = load_rules(clauses)

    for table in reversed(Base.metadata.sorted_tables):
        db.execute(delete(table))
    for name in CHECKPOINT_TABLES:
        if inspect(db.connection()).has_table(name):
            db.execute(text(f"DELETE FROM {name}"))
    db.expunge_all()

    password_hash = hash_password(DEMO_PASSWORD)
    for id_, name, email, role, manager_id in EMPLOYEES:
        db.add(Employee(
            id=id_, name=name, email=email, role=role, manager_id=manager_id, team_id=1,
            password_hash=password_hash,
        ))
        db.flush()  # managers must exist before their reports
    if db.get_bind().dialect.name == "postgresql":
        # Fixed ids do not move the counter that numbers new accounts. It is never moved back,
        # or the login of a deleted account could open a newer one.
        db.execute(text(
            "SELECT setval('employees_id_seq', "
            "greatest(:last, (SELECT last_value FROM employees_id_seq)))"
        ), {"last": len(EMPLOYEES)})

    year = today().year
    db.add_all(
        Holiday(date=date(y, month, day), name=name)
        for y in (year, year + 1) for month, day, name in HOLIDAYS
    )
    save_policy(db, clauses, rules)
    credit_quotas(db)
    _add_sample_leave(db)
    db.commit()


def credit_quotas(db: Session) -> None:
    """Give every employee this year's quota. Safe to repeat: only differences are added."""
    db.flush()
    reason = f"{today().year} annual quota"
    credited = {
        (employee_id, code): total
        for employee_id, code, total in db.execute(
            select(LeaveLedger.employee_id, LeaveLedger.leave_type, func.sum(LeaveLedger.delta))
            .where(LeaveLedger.reason == reason)
            .group_by(LeaveLedger.employee_id, LeaveLedger.leave_type)
        )
    }
    leave_types = list(db.scalars(select(LeaveType)))
    for employee_id in db.scalars(select(Employee.id)):
        for leave in leave_types:
            delta = leave.quota - credited.get((employee_id, leave.code), 0)
            if delta:
                db.add(LeaveLedger(
                    employee_id=employee_id, leave_type=leave.code, delta=delta, reason=reason
                ))


def _add_sample_leave(db: Session) -> None:
    """Two teammates away next week, and one request waiting for the manager."""
    leave = db.scalar(select(LeaveType).where(LeaveType.quota >= 2).order_by(LeaveType.code))
    if leave is None:
        return
    holidays = set(db.scalars(select(Holiday.date)))
    monday = today() + timedelta(days=7 - today().weekday())
    for employee_id, start, approved in (
        (PRIYA, monday, True),
        (ARJUN, monday + timedelta(2), True),
        (SNEHA, monday + timedelta(7), False),
    ):
        days = working_days(start, start + timedelta(1), holidays)
        if not days:
            continue
        first, last = days[0], days[-1]
        request = LeaveRequest(
            employee_id=employee_id, start_date=first, end_date=last, reason="Personal work",
            items=[{
                "leave_type": leave.code, "start": str(first), "end": str(last), "days": len(days)
            }],
            status=RequestStatus.APPROVED if approved else RequestStatus.PENDING,
            decided_by=ANITA if approved else None,
            decided_at=utcnow() if approved else None,
        )
        db.add(request)
        db.flush()
        if approved:
            db.add(LeaveLedger(
                employee_id=employee_id, leave_type=leave.code, delta=-len(days),
                reason=f"Leave request #{request.id}", leave_request_id=request.id,
            ))


def main() -> None:
    # Dropping first picks up model changes, which create_all alone would ignore
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        seed(session)
        leave_types = session.scalar(select(func.count()).select_from(LeaveType))
    print(f"Seeded {len(EMPLOYEES)} demo accounts. Password: {DEMO_PASSWORD}")
    if not leave_types:
        print("No policy limits loaded yet, so leave and claims are disabled. See notes.md.")


if __name__ == "__main__":
    main()
