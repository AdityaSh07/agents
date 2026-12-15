"""Draft data/rules.json from the policy documents, for a person to check.

Run from backend/:  python -m app.rag.extract_rules
Nothing takes effect until the draft is reviewed and renamed to rules.json.
"""
import asyncio
import re
import sys

from langchain_core.documents import Document

from app.config import NotConfigured
from app.llm import UNAVAILABLE, ask_structured
from app.rag.documents import PolicyError, load_clauses
from app.rag.policy_rules import (
    DRAFT_FILE, Limits, ManagerChecks, PolicyRules, find_problems,
)
from app.rag.prompts import EXTRACT_CHECKS, EXTRACT_RULES, as_context

AMOUNT = re.compile(r"(?:Rs\.?|INR|₹)\s*\d")


def _unused_amounts(rules: PolicyRules, clauses: list[Document]) -> list[str]:
    """Clauses that state an amount the draft does not use, because a limit may be missing."""
    used = {s.clause_id for e in (*rules.leave_types, *rules.expense_limits) for s in e.sources}
    return [f"{c.id} ({c.metadata['title']})" for c in clauses
            if c.id not in used and AMOUNT.search(c.page_content)]


def _describe(rules: PolicyRules) -> str:
    lines: list[str] = []
    for leave in rules.leave_types:
        unit = "working" if leave.notice_in_working_days else "calendar"
        lines.append(
            f"\n{leave.code} ({leave.name}): {leave.quota} days a year, max in a row "
            f"{leave.max_consecutive}, notice {leave.min_notice_days} {unit} days, can be applied "
            f"for up to {leave.apply_within_days} working days after returning, extra days go to "
            f"{leave.fallback_code}"
        )
        lines += [f'    {s.field}: {s.clause_id} "{s.quote}"' for s in leave.sources]
    for expense in rules.expense_limits:
        lines.append(
            f"\n{expense.category}: {expense.limit} per {expense.per}, receipt needed above "
            f"{expense.receipt_required_above}, claim within {expense.max_age_days} days"
        )
        lines += [f'    {s.field}: {s.clause_id} "{s.quote}"' for s in expense.sources]
    lines.append("\nGeneral rules:")
    lines += [f'    {g.key}: {g.clause_id} "{g.quote}"' for g in rules.general_rules]
    lines.append("\nRules the app cannot check, so the manager is asked to:")
    lines += [
        f'    {c.applies_to} ({", ".join(c.codes) or "all"}): {c.clause_id} "{c.quote}"'
        for c in rules.manager_checks
    ]
    return "\n".join(lines)


async def draft(clauses: list[Document]) -> PolicyRules:
    """The limits first, then the rules that do not fit any of them."""
    context = as_context(clauses)
    limits = await ask_structured("deep", Limits, EXTRACT_RULES, context)
    names = (
        f"Leave types: {', '.join(e.code for e in limits.leave_types)}\n"
        f"Expense categories: {', '.join(e.category for e in limits.expense_limits)}"
    )
    checks = await ask_structured(
        "deep", ManagerChecks, EXTRACT_CHECKS, f"{context}\n\n<names>\n{names}\n</names>"
    )
    return PolicyRules(**limits.model_dump(), **checks.model_dump())


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        clauses = load_clauses()
        if not clauses:
            sys.exit("There are no policy documents in data/policies yet. See notes.md.")
        rules = asyncio.run(draft(clauses))
    except (PolicyError, NotConfigured) as error:
        sys.exit(str(error))
    except UNAVAILABLE as error:
        sys.exit(f"The limits could not be drafted. Try again in a minute. ({error})")
    DRAFT_FILE.write_text(rules.model_dump_json(indent=2), encoding="utf-8")

    print(_describe(rules))
    if problems := find_problems(rules, clauses):
        print("\nFix these in the draft or the documents:")
        print("\n".join(f"  - {p}" for p in problems))
    if unused := _unused_amounts(rules, clauses):
        print("\nThese clauses state an amount that the draft does not use. Is a limit missing?")
        print("\n".join(f"  - {u}" for u in unused))
    print(f"\nDraft saved to {DRAFT_FILE}")
    print("None means not stated: no limit, no deadline, no fallback, or only in advance.")
    print("Check every line, rename the file to rules.json, then run: python -m app.rag.ingest")


if __name__ == "__main__":
    main()
