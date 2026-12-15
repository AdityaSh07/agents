"""Deterministic half of planning: check the LLM's plan, complete it, and apply the rules."""
from datetime import date
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.dates import DateRange, find_dates, resolve
from app.agent.state import DateMention, Edit, Plan
from app.clock import today
from app.db.models import ExpenseLimit, LeaveType, PolicyClause
from app.rules.rule_engine import (
    LeaveItem, RuleNote, RuleResult, show_date, show_money, show_period,
)
from app.tools import claims, leave
from app.tools.approvals import ClaimDetails, SubmitClaim
from app.tools.claims import HOME_CURRENCY

WRITES = ("submit_leave", "cancel_leave", "submit_claim")

# Tool -> (required arguments, optional arguments)
ARGUMENTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "get_leave_balance": ((), ()),
    "check_team_calendar": (("start", "end"), ()),
    "get_holidays": (("start", "end"), ()),
    "get_my_requests": ((), ()),
    "answer_policy_question": (("question",), ()),
    "submit_leave": (("leave_type", "start"), ("end", "days", "reason")),
    "cancel_leave": ((), ("request_id", "start", "end")),
    "submit_claim": (("category",), ("claimed", "expense_date", "merchant", "units", "receipt")),
}
MAX_LEAVE_DAYS = 366


# --- What the planner needs to know ---

def vocabulary(db: Session) -> str:
    """The leave types and expense categories that exist, from the loaded policy."""
    types = [f"{t.code} = {t.name}" for t in db.scalars(select(LeaveType).order_by(LeaveType.code))]
    categories = list(db.scalars(select(ExpenseLimit.category).order_by(ExpenseLimit.category)))
    return (f"Leave types: {'; '.join(types) or 'none loaded'}\n"
            f"Expense categories: {', '.join(categories) or 'none loaded'}")


def resolve_dates(mentions: list[DateMention], query: str) -> dict[str, DateRange | None]:
    """The dates the LLM listed, plus any in the query that it missed."""
    dates = {m.text: resolve(m.text, m.when, today()) for m in mentions}
    listed = " | ".join(dates).lower()
    missed = {t: d for t, d in find_dates(query, today()).items() if t not in listed}
    return dates | missed


def describe_dates(dates: dict[str, DateRange | None]) -> str:
    lines = [f"Today is {today():%A} {today()}."]
    for text, found in dates.items():
        if found is None:
            lines.append(f'"{text}" could not be resolved. Ask for the exact dates.')
        elif found.start == found.end:
            lines.append(f'"{text}" = {found.start} ({found.start:%A})')
        else:
            lines.append(f'"{text}" = {found.start} ({found.start:%A}) to {found.end} '
                         f"({found.end:%A})")
    return "\n".join(lines)


# --- Checking and completing the plan ---

def _parse(value: Any) -> date | None:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def to_requests(plan: Plan) -> list[dict[str, Any]]:
    """The plan's steps as plain data, without arguments that are empty or do not apply."""
    requests = []
    unique = len({s.id for s in plan.steps}) == len(plan.steps)
    for number, step in enumerate(plan.steps, start=1):
        required, optional = ARGUMENTS[step.tool]
        values = step.args.model_dump()
        args = {k: values[k] for k in (*required, *optional) if values[k] not in (None, "")}
        requests.append({
            "id": step.id if unique else str(number), "tool": step.tool, "args": args,
            "depends_on": step.depends_on if unique else [],  # unclear which step was meant
        })
    return requests


def find_problems(
    requests: list[dict[str, Any]], dates: dict[str, DateRange | None], amounts: list[float],
    receipt_count: int,
) -> list[str]:
    """What is wrong with the LLM's plan, worded so that it can correct it.

    For anything that will be submitted, dates and amounts must come from what the employee
    said. This stops a wrong or invented value before it reaches the plan card.
    """
    problems: list[str] = []
    if not requests:
        return ["The plan has no steps and no question."]

    for request in requests:
        tool, args = request["tool"], request["args"]
        for name in ARGUMENTS[tool][0]:
            if name not in args:
                problems.append(f"{request['id']}: {tool} needs {name}.")
        given = {n: args[n] for n in ("start", "end", "expense_date") if n in args}
        parsed = {n: _parse(v) for n, v in given.items()}
        problems += [
            f"{request['id']}: {n} must be a date like 2026-01-31."
            for n, v in parsed.items() if v is None
        ]
        start, end = parsed.get("start"), parsed.get("end")
        if start and end and end < start:
            problems.append(f"{request['id']}: end is before start.")

        if tool in WRITES:
            problems += [
                f"{request['id']}: {n} {v} is not one of the listed dates. "
                + ("For a number of days from a start date, set days and leave end null. "
                   if n == "end" and tool == "submit_leave" else "")
                + "Otherwise use a listed date, or ask the employee."
                for n, v in parsed.items()
                if v and not any(d and d.start <= v <= d.end for d in dates.values())
            ]
        if tool == "submit_leave":
            listed = [d for d in dates.values() if d]
            if (
                start and end and any(d.start <= start <= d.end for d in listed)
                and any(d.start <= end <= d.end for d in listed)
                and not any(d.start <= start and end <= d.end for d in listed)
            ):  # "Monday and Wednesday" must not book Tuesday too
                problems.append(f"{request['id']}: {start} and {end} are separate dates, not one "
                                "period. Use one submit_leave for each.")
            if "end" not in args and "days" not in args:
                problems.append(f"{request['id']}: submit_leave needs end or days.")
            elif not 1 <= args.get("days", 1) <= MAX_LEAVE_DAYS:
                problems.append(f"{request['id']}: days must be between 1 and {MAX_LEAVE_DAYS}.")
        if tool == "submit_claim":
            receipt = args.get("receipt")
            if receipt is not None and not 1 <= receipt <= receipt_count:
                problems.append(f"{request['id']}: there is no receipt {receipt}.")
            if receipt is None and receipt_count and "claimed" not in args:
                problems.append(f"{request['id']}: set receipt to the number of the attached "
                                "receipt for this claim.")
            elif receipt is None and not {"claimed", "expense_date"} <= args.keys():
                problems.append(f"{request['id']}: without a receipt, claimed and expense_date are "
                                "needed. Ask the employee.")
            if "claimed" in args and args["claimed"] not in amounts:
                problems.append(f"{request['id']}: the employee did not say {args['claimed']:g}. "
                                "Use their amount, or null to read it from the receipt.")
    return problems


def _known_names(db: Session) -> dict[str, str]:
    """Other ways to write a leave type or category -> how the policy tables write it."""
    names = {}
    for t in db.scalars(select(LeaveType)):
        names |= {t.code.lower(): t.code, t.name.lower(): t.code}
    return names | {c.lower(): c for c in db.scalars(select(ExpenseLimit.category))}


def complete_plan(
    db: Session, requests: list[dict[str, Any]], uploads: list[str]
) -> list[dict[str, Any]]:
    """Add the lookups every request needs, so they never depend on the LLM remembering."""
    reads: list[dict[str, Any]] = []
    writes: list[dict[str, Any]] = []
    names = _known_names(db)

    def look_up(tool: str, **args: Any) -> None:
        if not any(r["tool"] == tool and r["args"] == args for r in reads):
            reads.append({"id": f"auto-{tool}-{len(reads)}", "tool": tool, "args": args,
                          "depends_on": []})

    for request in requests:
        step = {**request, "args": dict(request["args"])}
        args = step["args"]
        if step["tool"] not in WRITES:
            reads.append(step)
            continue
        for field in ("leave_type", "category"):
            if field in args:
                args[field] = names.get(args[field].strip().lower(), args[field])
        if step["tool"] == "submit_leave":
            days = args.pop("days", None)
            if "end" not in args:
                args["end"] = str(leave.last_day(db, date.fromisoformat(args["start"]), days))
        if "receipt" in args:
            args["upload_id"] = uploads[args.pop("receipt") - 1]
        writes.append(step)

    for step in writes:
        args = step["args"]
        if step["tool"] == "submit_leave":
            look_up("get_leave_balance")
            look_up("check_team_calendar", start=args["start"], end=args["end"])
            look_up("get_holidays", start=args["start"], end=args["end"])
        elif "upload_id" in args:
            look_up("extract_receipt", upload_id=args["upload_id"])
    return reads + writes


def apply_edits(requests: list[dict[str, Any]], edits: list[Edit]) -> list[dict[str, Any]]:
    """Change the requests the way the employee did on the plan card."""
    by_id = {e.step_id: e for e in edits}
    result = []
    for request in requests:
        edit = by_id.get(request["id"])
        if edit is None:
            result.append(request)
            continue
        if edit.remove:
            continue
        changes = edit.changes.model_dump(mode="json", exclude_none=True)
        allowed = {name for group in ARGUMENTS[request["tool"]] for name in group}
        args = request["args"] | {k: v for k, v in changes.items() if k in allowed}
        if "days" in changes and "end" not in changes:
            args.pop("end", None)  # the new length replaces the old end date
        elif "end" in changes:
            args.pop("days", None)
        result.append({**request, "args": args})
    return result


# --- Applying the rules ---

def _proposal(
    step: dict[str, Any], title: str, outcome: RuleResult, payload: dict[str, Any] | None,
    details: dict[str, Any],
) -> dict[str, Any]:
    return {
        "step_id": step["id"], "action": step["tool"], "title": title,
        "ok": outcome.ok and payload is not None, "payload": payload, "details": details,
        "adjustments": [n.model_dump() for n in outcome.adjustments],
        "violations": [n.model_dump() for n in outcome.violations],
        "clause_ids": outcome.clause_ids,
        "checks": [],  # filled in afterwards, see manager_checks.py
    }


def _blocked(step: dict[str, Any], title: str, message: str) -> dict[str, Any]:
    outcome = RuleResult(violations=[RuleNote(message=message)])
    return _proposal(step, title, outcome, None, step["args"])


def _propose_leave(
    db: Session, employee_id: int, step: dict[str, Any], planned: list[LeaveItem]
) -> dict[str, Any]:
    args = step["args"]
    start, end = date.fromisoformat(args["start"]), date.fromisoformat(args["end"])
    if end < start:
        return _blocked(step, "Leave", "The end date is before the start date.")
    result = leave.plan_leave(db, employee_id, args["leave_type"], start, end, planned)
    items = [i.model_dump(mode="json") for i in result.items]
    split = " + ".join(f"{i.days} {i.leave_type}" for i in result.items)
    if result.ok:
        planned.extend(result.items)
    reason = args.get("reason", "")[:500]
    return _proposal(
        step, f"Leave: {split or args['leave_type']}", result,
        {"items": items, "reason": reason} if result.ok else None,
        {"requested_type": args["leave_type"], "start": args["start"], "end": args["end"],
         "total_days": result.total_days, "items": items, "reason": reason},
    )


def _propose_claim(
    db: Session, employee_id: int, step: dict[str, Any], planned: list[SubmitClaim],
    receipts: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    args = step["args"]
    title = f"Expense claim: {args['category']}"
    receipt = receipts.get(args.get("upload_id", ""), {})
    read = receipt.get("data") or {}
    values = {
        "category": args["category"], "units": args.get("units", 1),
        "merchant": args.get("merchant") or read.get("merchant") or "",
        "expense_date": args.get("expense_date") or _parse(read.get("date")),
        "claimed": args.get("claimed"), "upload_id": args.get("upload_id"),
    }
    if values["claimed"] is None and read.get("currency") == HOME_CURRENCY:
        values["claimed"] = read["total"]
    if not values["claimed"] or not values["expense_date"]:
        missing = " and ".join(
            n for n, v in (("amount in rupees", values["claimed"]), ("date", values["expense_date"]))
            if not v
        )
        return _blocked(step, title, f"I couldn't read the {missing} from the receipt. "
                                     f"Please type the {missing}.")
    try:
        # Through str, so that a float such as 3200.1 keeps the digits that were typed
        claim = ClaimDetails.model_validate({**values, "claimed": str(values["claimed"])})
    except ValidationError as error:
        fields = ", ".join(sorted({str(e["loc"][0]).replace("_", " ") for e in error.errors()}))
        return _blocked(step, title, f"Please check these details: {fields}.")

    result = claims.plan_claim(db, employee_id, claim, planned)
    payload = None
    if result.ok:
        approved = SubmitClaim(**claim.model_dump(), eligible=result.eligible)
        planned.append(approved)
        payload = approved.model_dump(mode="json")
    details = claim.model_dump(mode="json") | {
        "eligible": f"{result.eligible:.2f}", "flagged": f"{result.flagged:.2f}",
    }
    return _proposal(step, title, result, payload, details)


def _propose_cancel(db: Session, employee_id: int, step: dict[str, Any]) -> dict[str, Any]:
    args = step["args"]
    found = leave.find_pending(
        db, employee_id, args.get("request_id"), _parse(args.get("start")), _parse(args.get("end"))
    )
    if not found:
        return _blocked(step, "Cancel leave", "You have no pending leave that matches. Approved "
                                              "leave has to be cancelled with your manager.")
    if len(found) > 1:
        options = "; ".join(f"#{r.id}, {r.start_date} to {r.end_date}" for r in found)
        return _blocked(step, "Cancel leave", f"Which one should I cancel? {options}")
    request = found[0]
    return _proposal(
        step, f"Cancel leave request #{request.id}", RuleResult(), {"request_id": request.id},
        {"request_id": request.id, "start": str(request.start_date), "end": str(request.end_date),
         "items": request.items, "reason": request.reason},
    )


def build_proposals(
    db: Session, employee_id: int, steps: list[dict[str, Any]], results: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Run every write through the rules. Later ones take the earlier ones into account."""
    receipts = {
        s["args"]["upload_id"]: results[s["id"]] for s in steps if s["tool"] == "extract_receipt"
    }
    planned_leave: list[LeaveItem] = []
    planned_claims: list[SubmitClaim] = []
    proposals = []
    for step in steps:
        if step["tool"] == "submit_leave":
            proposals.append(_propose_leave(db, employee_id, step, planned_leave))
        elif step["tool"] == "submit_claim":
            proposals.append(_propose_claim(db, employee_id, step, planned_claims, receipts))
        elif step["tool"] == "cancel_leave":
            proposals.append(_propose_cancel(db, employee_id, step))
    return proposals


# --- Wording. Written by code, so the numbers can never differ from the data. ---

def look_up_clauses(db: Session, clause_ids: list[str]) -> list[dict[str, Any]]:
    """Clause text for citations, in the order given."""
    rows = db.scalars(select(PolicyClause).where(PolicyClause.clause_id.in_(clause_ids)))
    found = {
        c.clause_id: {"clause_id": c.clause_id, "title": c.title, "doc": c.doc, "page": c.page,
                      "text": c.text}
        for c in rows
    }
    return [found[i] for i in clause_ids if i in found]


def describe_proposal(proposal: dict[str, Any]) -> str:
    details = proposal["details"]
    lines = [f"**{proposal['title']}**"]
    if proposal["action"] in ("submit_leave", "cancel_leave"):
        lines += [
            f"- {i['days']} {i['leave_type']}: {show_period(i['start'], i['end'])}"
            for i in details.get("items", [])
        ]
    elif "eligible" in details:
        lines.append(f"- Claimed {show_money(details['claimed'])} on "
                     f"{show_date(date.fromisoformat(details['expense_date']))}")
        if proposal["ok"]:
            lines.append(f"- Payable {show_money(details['eligible'])}, over the limit "
                         f"{show_money(details['flagged'])}")
    for note in proposal["adjustments"] + proposal["violations"]:
        source = f" ({note['clause_id']})" if note["clause_id"] else ""
        lines.append(f"- {note['message']}{source}")
    lines += [
        f"- For your manager to check: {c['note']} ({c['clause_id']})" for c in proposal["checks"]
    ]
    return "\n".join(lines)
