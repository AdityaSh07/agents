"""The limits the rule engine enforces, and the rules it leaves to the manager: data/rules.json,
taken from the policy documents.

An LLM may draft the file (extract_rules.py), but a person confirms it. Every number carries
a quote from the clause it came from, and loading fails if the documents no longer say it.
"""
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Literal

from langchain_core.documents import Document
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.db.models import ExpenseLimit, GeneralRule, LeaveType, ManagerCheck, PolicyClause
from app.rag.documents import PolicyError, normalise

RULES_FILE = Path(__file__).resolve().parents[2] / "data" / "rules.json"
DRAFT_FILE = RULES_FILE.with_name("rules.draft.json")

Period = Literal["day", "night", "trip", "claim", "month", "year"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Strict):
    field: str  # which number this supports, e.g. "quota"
    clause_id: str
    quote: str  # copied word for word from the clause


class LeaveTypeEntry(Strict):
    code: str
    name: str
    quota: int | None
    max_consecutive: int | None
    min_notice_days: int | None
    notice_in_working_days: bool
    apply_within_days: int | None
    fallback_code: str | None
    sources: list[Source]


class ExpenseEntry(Strict):
    category: str
    limit: float | None
    per: Period | None
    receipt_required_above: float | None
    max_age_days: int | None
    sources: list[Source]


class GeneralEntry(Strict):
    key: Literal["working_days", "overlap", "receipt_total"]  # keys used by rule_engine
    clause_id: str
    quote: str


class ManagerCheckEntry(Strict):
    """A rule the engine cannot check. It is shown to the manager instead."""
    applies_to: Literal["leave", "claim"]
    codes: list[str]  # leave types or categories it is about; empty = all of them
    clause_id: str
    quote: str


class Limits(Strict):
    leave_types: list[LeaveTypeEntry]
    expense_limits: list[ExpenseEntry]
    general_rules: list[GeneralEntry]


class ManagerChecks(Strict):
    manager_checks: list[ManagerCheckEntry]


class PolicyRules(Limits):
    """What rules.json holds. The two parts are drafted separately."""
    manager_checks: list[ManagerCheckEntry] = []


# None is allowed for the other fields, and means "no limit" or "no deadline"
REQUIRED = {
    LeaveTypeEntry: ("quota", "min_notice_days"),
    ExpenseEntry: ("limit", "per", "receipt_required_above"),
}
NUMERIC = {
    LeaveTypeEntry: ("quota", "max_consecutive", "min_notice_days", "apply_within_days"),
    ExpenseEntry: ("limit", "receipt_required_above", "max_age_days"),
}
NUMBER_WORDS = dict(enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty".split()
)) | {30: "thirty", 60: "sixty", 90: "ninety"}


def _states_number(quote: str, value: float) -> bool:
    numbers = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", quote)}
    word = NUMBER_WORDS.get(int(value)) if value == int(value) else None
    return value in numbers or bool(word and re.search(rf"\b{word}\b", quote, re.IGNORECASE))


def _quote_problem(label: str, clause_id: str, quote: str, texts: dict[str, str]) -> list[str]:
    if clause_id not in texts:
        return [f"{label} cites {clause_id}, which does not exist"]
    if not quote.strip() or normalise(quote) not in texts[clause_id]:
        return [f"{label}: its quote is not in {clause_id}"]
    return []


def _entry_problems(
    entry: LeaveTypeEntry | ExpenseEntry, name: str, texts: dict[str, str]
) -> list[str]:
    problems = [
        f"{name}: {field} is missing"
        for field in REQUIRED[type(entry)] if getattr(entry, field) is None
    ]
    if not entry.sources:
        problems.append(f"{name}: no source clause")
    for source in entry.sources:
        problems += _quote_problem(
            f"{name}: {source.field}", source.clause_id, source.quote, texts
        )

    quotes = {s.field: s.quote for s in entry.sources}
    for field in NUMERIC[type(entry)]:
        value = getattr(entry, field)
        if value is None or value == 0:  # zero is usually stated in words ("no notice")
            continue
        if value < 0:
            problems.append(f"{name}: {field} is negative")
        elif field not in quotes:
            problems.append(f"{name}: {field} is {value:g}, but has no source")
        elif not _states_number(quotes[field], value):
            problems.append(f"{name}: {field} is {value:g}, but its quote does not say so")
    return problems


def find_problems(rules: PolicyRules, clauses: list[Document]) -> list[str]:
    """Everything that stops these rules being loaded, in words a person can act on."""
    texts = {c.id: normalise(c.page_content) for c in clauses}
    codes = [e.code for e in rules.leave_types]
    categories = [e.category for e in rules.expense_limits]

    problems = [f"'{n}' is listed twice" for n in sorted({n for n in codes if codes.count(n) > 1})]
    problems += [
        f"'{n}' is listed twice"
        for n in sorted({n for n in categories if categories.count(n) > 1})
    ]
    for leave in rules.leave_types:
        problems += _entry_problems(leave, leave.code, texts)
        if leave.fallback_code and (
            leave.fallback_code not in codes or leave.fallback_code == leave.code
        ):
            problems.append(f"{leave.code}: '{leave.fallback_code}' is not another leave type")
    for expense in rules.expense_limits:
        problems += _entry_problems(expense, expense.category, texts)
    for general in rules.general_rules:
        problems += _quote_problem(general.key, general.clause_id, general.quote, texts)
    for check in rules.manager_checks:
        label = f"manager check {check.clause_id}"
        problems += _quote_problem(label, check.clause_id, check.quote, texts)
        known = codes if check.applies_to == "leave" else categories
        problems += [f"{label}: '{c}' is not in this file" for c in check.codes if c not in known]
    return problems


def load_rules(clauses: list[Document], path: Path | None = None) -> PolicyRules | None:
    """The confirmed rules, or None if there is no rules.json yet."""
    path = path or RULES_FILE
    if not path.exists():
        return None
    try:
        rules = PolicyRules.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, ValidationError) as error:
        raise PolicyError(f"{path.name} is not valid: {error}") from error
    if problems := find_problems(rules, clauses):
        raise PolicyError(f"{path.name} does not match the documents:\n- " + "\n- ".join(problems))
    return rules


def save_policy(db: Session, clauses: list[Document], rules: PolicyRules | None) -> None:
    """Write clauses and limits to the database. The caller commits.

    Leave types and categories missing from the new rules stay in the table, because past
    requests refer to them. Removing one needs a re-seed.
    """
    for table in (PolicyClause, GeneralRule, ManagerCheck):
        db.execute(delete(table))
    db.add_all(PolicyClause(**c.metadata, text=c.page_content) for c in clauses)
    if rules is None:
        return

    for leave in rules.leave_types:
        db.merge(LeaveType(
            code=leave.code, name=leave.name, quota=leave.quota,
            max_consecutive=leave.max_consecutive, min_notice_days=leave.min_notice_days,
            notice_in_working_days=leave.notice_in_working_days,
            apply_within_days=leave.apply_within_days,
            fallback_code=None, clause_id=leave.sources[0].clause_id,
            field_clauses={s.field: s.clause_id for s in leave.sources},
        ))
    db.flush()  # every type must exist before one can be another's fallback
    for leave in rules.leave_types:
        db.get(LeaveType, leave.code).fallback_code = leave.fallback_code
    for expense in rules.expense_limits:
        db.merge(ExpenseLimit(
            category=expense.category, limit=Decimal(str(expense.limit)), per=expense.per,
            receipt_required_above=Decimal(str(expense.receipt_required_above)),
            max_age_days=expense.max_age_days, clause_id=expense.sources[0].clause_id,
            field_clauses={s.field: s.clause_id for s in expense.sources},
        ))
    general = {g.key: g.clause_id for g in rules.general_rules}
    db.add_all(GeneralRule(key=key, clause_id=clause_id) for key, clause_id in general.items())
    db.add_all(
        ManagerCheck(applies_to=c.applies_to, codes=c.codes, clause_id=c.clause_id)
        for c in rules.manager_checks
    )
    db.flush()
