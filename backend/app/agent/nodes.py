"""The agent's steps. Each takes the state, does one thing, and returns what changed."""
import asyncio
import functools
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from sqlalchemy.orm import Session

from app.agent import manager_checks as checks
from app.agent import planning, prompts
from app.agent.guard import is_blocked
from app.agent.state import (
    AgentContext, AgentState, CheckResults, Decision, Plan, Understanding,
)
from app.config import NotConfigured, get_settings
from app.db.session import SessionLocal
from app.llm import ask_structured, stream_text
from app.rag.policy_rag import answer_policy_question
from app.tools.approvals import issue_approval
from app.tools.common import ToolResult

log = logging.getLogger(__name__)
T = TypeVar("T")

HISTORY_MESSAGES = 10  # five turns

REFUSAL = ("I can't help with that. I can only work with your own leave and expenses, and every "
           "request needs your approval and then your manager's.")
NEED_DETAILS = ("I need a little more detail to do that. Please tell me the exact dates, the type "
                "of leave or expense, and the amount if it's a claim.")
UNVERIFIED = "\n\nI couldn't fully confirm this against the policy, so please check with HR."
REJECTED = "Okay, I haven't submitted anything. Tell me if you'd like to change it."
NOTHING_LEFT = "There is nothing left to submit."

TOOL_LABELS = {
    "get_leave_balance": "Checking your leave balance",
    "check_team_calendar": "Checking who is away",
    "get_holidays": "Checking company holidays",
    "get_my_requests": "Looking up your requests",
    "answer_policy_question": "Searching the policy",
    "extract_receipt": "Reading your receipt",
    "submit_leave": "Submitting your leave",
    "cancel_leave": "Cancelling your leave",
    "submit_claim": "Submitting your claim",
}


def emit(type_: str, **data: Any) -> None:
    """Send a live event to the UI."""
    get_stream_writer()({"type": type_, **data})


async def in_db(function: Callable[..., T], *args: Any) -> T:
    """Run a database function in its own transaction, on a worker thread."""
    def call() -> T:
        with SessionLocal() as db, db.begin():
            return function(db, *args)

    return await asyncio.to_thread(call)


def shown_as(label: str) -> Callable:
    """Report a node's start and finish on the UI timeline."""
    def decorate(node: Callable[..., Awaitable[dict]]) -> Callable[..., Awaitable[dict]]:
        @functools.wraps(node)
        async def run(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
            name, started, ok = node.__name__, time.monotonic(), False
            emit("step_started", step=name, label=label)
            try:
                result = await node(state, runtime)
                ok = True
                return result
            finally:
                emit("step_finished", step=name, ok=ok,
                     ms=int((time.monotonic() - started) * 1000))
        return run
    return decorate


def say(text: str) -> dict:
    """A reply written by code rather than an LLM."""
    emit("token", text=text)
    return {"reply": text}


def tagged(**sections: str) -> str:
    return "\n\n".join(f"<{name}>\n{text}\n</{name}>" for name, text in sections.items())


def history(state: AgentState) -> str:
    """Earlier turns, without the message being handled now."""
    lines = [
        f"{'Employee' if isinstance(m, HumanMessage) else 'PolicyPilot'}: {m.text}"
        for m in state["messages"][-HISTORY_MESSAGES - 1:-1]
    ]
    return "\n".join(lines) or "(none)"


# --- Understanding the message ---

async def regex_guard(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    blocked = is_blocked(state["text"])
    if blocked:
        log.warning("Blocked a message from employee %s", runtime.context.employee_id)
    return {"understanding": {"is_safe": not blocked}}


@shown_as("Understanding your request")
async def understand(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    result = await ask_structured("quick", Understanding, prompts.UNDERSTAND, tagged(
        earlier_messages=history(state), latest_message=state["text"],
        attachments=f"{len(state['uploads'])} receipt image(s)",
    ))
    return {"understanding": result.model_dump()}


async def refuse(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    return say(REFUSAL)


async def _stream(system: str, user: str) -> dict:
    parts: list[str] = []
    async for text in stream_text("quick", system, user):
        emit("token", text=text)
        parts.append(text)
    return {"reply": "".join(parts)}


@shown_as("Writing a reply")
async def generate_direct(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    return await _stream(
        prompts.DIRECT, tagged(earlier_messages=history(state), latest_message=state["text"])
    )


async def _cite(clause_ids: list[str], verified: bool) -> list[dict]:
    clauses = await in_db(planning.look_up_clauses, clause_ids)
    emit("citations", clauses=clauses, verified=verified)
    return clauses


@shown_as("Searching the policy")
async def policy_rag(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    answer = await answer_policy_question(state["understanding"]["rewritten_query"])
    citations = await _cite(answer.cited_clause_ids, answer.verified)
    note = UNVERIFIED if answer.status == "unverified" else ""
    return {**say(answer.answer + note), "citations": citations}


# --- Planning and looking things up ---

@shown_as("Planning the steps")
async def planner(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Ask for a plan, check it, and give the LLM one chance to fix what is wrong."""
    understanding = Understanding.model_validate(state["understanding"])
    entities = understanding.entities
    dates = planning.resolve_dates(entities.dates, understanding.rewritten_query)
    uploads = state["uploads"]
    sections = {
        "request": understanding.rewritten_query,
        "tasks": "\n".join(f"- {t}" for t in understanding.tasks),
        "dates": planning.describe_dates(dates),
        "policy": await in_db(planning.vocabulary),
        "receipts": "\n".join(f"Receipt {n}" for n in range(1, len(uploads) + 1)) or "(none)",
    }
    problems: list[str] = []
    for attempt in range(2):
        if problems:
            sections["problems_with_your_last_plan"] = "\n".join(f"- {p}" for p in problems)
        plan = await ask_structured("think", Plan, prompts.PLANNER, tagged(**sections))
        if plan.question:
            return say(plan.question)
        requests = planning.to_requests(plan)
        problems = planning.find_problems(requests, dates, entities.amounts, len(uploads))
        if attempt == 0 and len(requests) < len(understanding.tasks):
            # Only asked once, because one step can also cover two tasks
            problems.append("There are more tasks than steps. Check that no task was left out.")
        if not problems:
            break
        log.info("Plan rejected: %s", problems)
    else:
        return say(NEED_DETAILS)

    steps = await in_db(planning.complete_plan, requests, uploads)
    limit = get_settings().agent_max_steps
    if len(steps) > limit:
        return say(f"That needs {len(steps)} steps, and I can do {limit} at a time. Please send it "
                   "as two or more messages.")
    return {"requests": requests, "steps": steps}


async def _run_tool(
    name: str, args: dict[str, Any], context: AgentContext, approval_id: str | None = None
) -> ToolResult:
    """Run one tool, trying again once after a technical failure."""
    started = time.monotonic()
    emit("step_started", step=name, label=TOOL_LABELS[name])

    async def attempt() -> ToolResult:
        if name != "answer_policy_question":
            return await context.tools.call(
                name, args, employee_id=context.employee_id, approval_id=approval_id
            )
        try:
            answer = await answer_policy_question(args["question"])
        except NotConfigured:
            raise
        except Exception:
            log.exception("The policy search failed")
            return ToolResult(status="error", message="The policy search is not available right "
                                                      "now.", retryable=True)
        return ToolResult(status="ok", data={"question": args["question"], **answer.model_dump()})

    result = await attempt()
    if result.status == "error" and result.retryable:
        result = await attempt()
    emit("step_finished", step=name, ok=result.status == "ok", data=result.data,
         message=result.message, ms=int((time.monotonic() - started) * 1000))
    return result


async def executor(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Run every lookup, with independent ones at the same time."""
    waiting = {s["id"]: s for s in state["steps"] if s["tool"] not in planning.WRITES}
    results: dict[str, dict] = {}
    while waiting:
        ready = [s for s in waiting.values() if not waiting.keys() & set(s["depends_on"])]
        ready = ready or list(waiting.values())  # steps that wait on each other: just run them
        done = await asyncio.gather(
            *(_run_tool(s["tool"], s["args"], runtime.context) for s in ready)
        )
        for step, result in zip(ready, done):
            results[step["id"]] = result.model_dump(mode="json")
            del waiting[step["id"]]
    return {"results": results}


@shown_as("Writing a reply")
async def respond(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Answer from the lookups, when nothing needs to be submitted."""
    found = [{"step": s["tool"], **state["results"][s["id"]]} for s in state["steps"]]
    answers = [f["data"] for f in found if f["step"] == "answer_policy_question" and f["data"]]
    citations = []
    if answers:
        ids = [i for a in answers for i in a["cited_clause_ids"]]
        citations = await _cite(list(dict.fromkeys(ids)), all(a["verified"] for a in answers))
    reply = await _stream(prompts.RESPOND, tagged(
        question=state["understanding"]["rewritten_query"],
        results=json.dumps(found, ensure_ascii=False),
    ))
    return {**reply, "citations": citations}


# --- Rules, approval and submitting ---

@shown_as("Checking the company rules")
async def rule_engine(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    proposals = await in_db(
        planning.build_proposals, runtime.context.employee_id, state["steps"], state["results"]
    )
    return {"proposals": proposals}


@shown_as("Checking the rest of the handbook")
async def manager_checks(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Pick the rules that code cannot check, so the manager can check them."""
    away = [
        row for s in state["steps"] if s["tool"] == "check_team_calendar"
        for row in state["results"].get(s["id"], {}).get("data") or []
    ]
    requests = await in_db(
        checks.gather, runtime.context.employee_id, state["proposals"], away
    )
    if not requests:
        return {}
    try:
        answer = await ask_structured(
            "quick", CheckResults, prompts.MANAGER_CHECKS, checks.describe(requests)
        )
    except NotConfigured:
        raise
    except Exception:
        log.exception("The manager checks failed, so every matching rule is shown")
        answer = None
    return {"proposals": checks.add_checks(state["proposals"], requests, answer)}


async def plan_card(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Everything the employee needs to decide, built from data and never by an LLM."""
    proposals = state["proposals"]
    found: dict[str, list[Any]] = {}
    problems = []
    for step in state["steps"]:
        result = state["results"].get(step["id"])
        if result and result["status"] == "error":
            problems.append(result["message"])
        elif result and result["data"]:
            found.setdefault(step["tool"], []).append(result["data"])

    def merged(tool: str) -> list[dict]:
        """Rows from one or more lookups of the same kind, without repeats."""
        rows = [row for data in found.get(tool, []) for row in data]
        return [row for n, row in enumerate(rows) if row not in rows[:n]]

    answers = found.get("answer_policy_question", [])
    clause_ids = [i for p in proposals for i in p["clause_ids"]]
    clause_ids += [c["clause_id"] for p in proposals for c in p["checks"]]
    clause_ids += [i for a in answers for i in a["cited_clause_ids"]]
    clauses = await in_db(planning.look_up_clauses, list(dict.fromkeys(clause_ids)))
    can_approve = any(p["ok"] for p in proposals)
    card = {
        "card_id": uuid.uuid4().hex,
        "can_approve": can_approve,
        "items": [{k: v for k, v in p.items() if k != "payload"} for p in proposals],
        "balances": merged("get_leave_balance"),
        "team_away": merged("check_team_calendar"),
        "holidays": merged("get_holidays"),
        "answers": answers,
        "problems": list(dict.fromkeys(problems)),
        "clauses": clauses,
    }
    emit("plan_card", card=card)
    text = "\n\n".join(
        [planning.describe_proposal(p) for p in proposals] + [a["answer"] for a in answers]
    )
    if not can_approve:
        return {**say(f"I can't submit this yet.\n\n{text}"), "plan_card": card,
                "citations": clauses}
    # Saved in the history now, so "make it 3 days" makes sense even if this is never approved
    # The card is kept with the message so the page can show it again later
    return {"plan_card": card, "citations": clauses,
            "messages": [AIMessage(f"Proposed plan, not submitted yet:\n\n{text}",
                                   additional_kwargs={"plan_card": card})]}


async def approval(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Pause until the employee decides. This can take days and survives a restart.

    The node runs again from the top when it resumes, so nothing may come before interrupt().
    """
    return {"decision": interrupt(state["plan_card"])}


async def apply_edits(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Change the plan as the employee asked. It then goes through the rules again."""
    edits = Decision.model_validate(state["decision"]).edits
    requests = planning.apply_edits(state["requests"], edits)
    if not any(r["tool"] in planning.WRITES for r in requests):
        return {**say(NOTHING_LEFT), "requests": [], "steps": []}
    steps = await in_db(planning.complete_plan, requests, state["uploads"])
    return {"requests": requests, "steps": steps}


async def reject(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    return say(REJECTED)


async def issue_approvals(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Turn the click into one approval for each write.

    This is a separate step so that the ids are saved before anything is written. If the
    server stops halfway, the same ids are used again and nothing is submitted twice.
    """
    context = runtime.context

    def issue(db: Session) -> dict[str, str]:
        return {
            p["step_id"]: issue_approval(
                db, context.employee_id, p["action"], p["payload"], context.conversation_id
            )
            for p in state["proposals"] if p["ok"]
        }

    return {"approvals": await in_db(issue)}


async def execute_writes(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    """Submit what was approved, one at a time because later items depend on earlier ones."""
    lines, outcomes, used = [], [], set()
    for proposal in state["proposals"]:
        if not proposal["ok"]:  # said here too, so nobody thinks the whole plan was sent
            why = " ".join(v["message"] for v in proposal["violations"])
            lines.append(f"- {proposal['title']}. Not submitted: {why}")
            continue
        result = await _run_tool(
            proposal["action"], proposal["payload"], runtime.context,
            state["approvals"][proposal["step_id"]],
        )
        ok = result.status == "ok"
        outcomes.append({"step_id": proposal["step_id"], "action": proposal["action"], "ok": ok,
                         "data": result.data, "message": result.message})
        lines.append(f"- {proposal['title']}. {result.message}" if ok
                     else f"- {proposal['title']}. Not submitted: {result.message}")
        if ok:
            used.add(proposal["payload"].get("upload_id"))
    emit("action_result", outcomes=outcomes)
    return {**say("\n".join(lines)), "uploads": [u for u in state["uploads"] if u not in used]}


async def update_history(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    extra = {"citations": state["citations"]}
    if state["plan_card"] and not state["plan_card"]["can_approve"]:
        extra["plan_card"] = state["plan_card"]  # this reply is the plan that was refused
    return {"messages": [AIMessage(state["reply"], additional_kwargs=extra)]}
