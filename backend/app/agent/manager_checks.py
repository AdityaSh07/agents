"""Policy rules that code cannot check, picked out for the manager.

Which rules exist comes from rules.json, confirmed by a person. For each request the LLM says
which of them matter. Any rule it does not mention is shown too, so nothing is dropped quietly.
"""
import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import extract, select
from sqlalchemy.orm import Session

from app.agent.state import CheckResults
from app.clock import today
from app.db.models import Claim, LeaveRequest, ManagerCheck, PolicyClause, RequestStatus

LIVE = (RequestStatus.PENDING, RequestStatus.APPROVED)
WEEK = timedelta(7)
NOTE_LENGTH = 300
DEFAULT_NOTE = "Please check this rule."


def _codes(proposal: dict[str, Any]) -> set[str]:
    if proposal["action"] == "submit_leave":
        return {i["leave_type"] for i in proposal["details"]["items"]}
    return {proposal["details"]["category"]}


def _other_leave(db: Session, employee_id: int, details: dict[str, Any]) -> list[dict[str, Any]]:
    """Leave within a week of this request, for rules about combining leave."""
    start, end = date.fromisoformat(details["start"]), date.fromisoformat(details["end"])
    rows = db.scalars(select(LeaveRequest).where(
        LeaveRequest.employee_id == employee_id, LeaveRequest.status.in_(LIVE),
        LeaveRequest.start_date <= end + WEEK, LeaveRequest.end_date >= start - WEEK,
    ))
    return [item for r in rows for item in r.items]


def _other_claims(db: Session, employee_id: int, day: date) -> list[dict[str, Any]]:
    """Claims for expenses in the same month, because some limits are monthly."""
    rows = db.scalars(select(Claim).where(
        Claim.employee_id == employee_id, Claim.status.in_(LIVE),
        extract("year", Claim.expense_date) == day.year,
        extract("month", Claim.expense_date) == day.month,
    ))
    return [
        {"category": c.category, "date": str(c.expense_date), "amount": str(c.claimed_amount),
         "has_receipt": c.upload_id is not None}
        for c in rows
    ]


def _facts(proposal: dict[str, Any]) -> dict[str, Any]:
    """The request without the employee's own wording, which could try to steer the LLM."""
    details = proposal["details"]
    if proposal["action"] == "submit_leave":
        return {"leave": details["items"]}
    return {
        "category": details["category"], "merchant": details["merchant"],
        "date": details["expense_date"], "amount": details["claimed"], "units": details["units"],
        "has_receipt": details["upload_id"] is not None,
    }


def gather(
    db: Session, employee_id: int, proposals: list[dict[str, Any]], away: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Each request that could be submitted, with the rules that might matter for it."""
    rules = db.execute(
        select(ManagerCheck, PolicyClause)
        .join(PolicyClause, PolicyClause.clause_id == ManagerCheck.clause_id)
        .order_by(ManagerCheck.id)
    ).all()
    submits = [p for p in proposals if p["ok"] and p["action"] != "cancel_leave"]
    requests = []
    for proposal in submits:
        is_leave = proposal["action"] == "submit_leave"
        kind, codes = "leave" if is_leave else "claim", _codes(proposal)
        matching = {
            clause.clause_id: clause.text for check, clause in rules
            if check.applies_to == kind and (not check.codes or codes & set(check.codes))
        }
        if not matching:
            continue
        others = [_facts(p) for p in submits if p is not proposal]
        facts = {"today": str(today()), "request": _facts(proposal), "same_message": others}
        if is_leave:
            facts["other_leave"] = _other_leave(db, employee_id, proposal["details"])
            facts["teammates_away"] = away
        else:
            day = date.fromisoformat(proposal["details"]["expense_date"])
            facts["other_claims_that_month"] = _other_claims(db, employee_id, day)
        requests.append({"step_id": proposal["step_id"], "facts": facts, "rules": matching})
    return requests


def describe(requests: list[dict[str, Any]]) -> str:
    return f"<requests>\n{json.dumps(requests, ensure_ascii=False)}\n</requests>"


def add_checks(
    proposals: list[dict[str, Any]], requests: list[dict[str, Any]], answer: CheckResults | None
) -> list[dict[str, Any]]:
    """Put the checks on each proposal, and in what the employee approves and the manager gets."""
    found = {(r.step_id, r.clause_id): r for r in answer.results} if answer else {}
    by_step = {}
    for request in requests:
        step_id, checks = request["step_id"], []
        for clause_id in request["rules"]:
            result = found.get((step_id, clause_id))
            if result is None or result.matters:
                note = result.note.strip()[:NOTE_LENGTH] if result else ""
                checks.append({"clause_id": clause_id, "note": note or DEFAULT_NOTE})
        by_step[step_id] = checks
    return [
        p | {"checks": by_step[p["step_id"]],
             "payload": p["payload"] | {"checks": by_step[p["step_id"]]}}
        if p["step_id"] in by_step else p
        for p in proposals
    ]
