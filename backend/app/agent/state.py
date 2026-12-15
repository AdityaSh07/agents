"""Shapes used by the agent: what the LLM returns, what a person decides, and graph state."""
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, ConfigDict, Field

from app.agent.tool_client import ToolClient
from app.tools.approvals import Amount

# --- Returned by the LLM. Strict mode needs every field to be required. ---


class DateMention(BaseModel):
    text: str
    when: Literal["past", "future"]


class Entities(BaseModel):
    dates: list[DateMention]
    amounts: list[float]
    leave_types: list[str]


class Understanding(BaseModel):
    is_safe: bool
    rewritten_query: str
    route: Literal["direct", "policy_question", "action"]
    tasks: list[str]
    entities: Entities


class StepArgs(BaseModel):
    """Every argument any step can take. The LLM sets the unused ones to null."""
    leave_type: str | None
    start: str | None
    end: str | None
    days: int | None
    reason: str | None
    request_id: int | None
    category: str | None
    claimed: float | None
    expense_date: str | None
    merchant: str | None
    units: int | None
    receipt: int | None
    question: str | None


class PlanStep(BaseModel):
    id: str
    tool: Literal[
        "get_leave_balance", "check_team_calendar", "get_holidays", "get_my_requests",
        "answer_policy_question", "submit_leave", "cancel_leave", "submit_claim",
    ]
    args: StepArgs
    depends_on: list[str]


class Plan(BaseModel):
    steps: list[PlanStep]
    question: str | None


class CheckResult(BaseModel):
    step_id: str
    clause_id: str
    reason: str  # asked for first, because the answer is more accurate after it
    matters: bool
    note: str


class CheckResults(BaseModel):
    results: list[CheckResult]


# --- Sent by a person from the plan card ---


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    leave_type: str | None = Field(default=None, max_length=10)
    start: date | None = None
    end: date | None = None
    days: int | None = Field(default=None, ge=1, le=366)
    reason: str | None = Field(default=None, max_length=500)
    category: str | None = Field(default=None, max_length=30)
    claimed: Amount | None = None
    expense_date: date | None = None
    merchant: str | None = Field(default=None, max_length=200)
    units: int | None = Field(default=None, ge=1, le=31)


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step_id: str
    remove: bool = False
    changes: Changes = Changes()


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    card_id: str  # the plan the person was looking at
    decision: Literal["approve", "reject", "edit"]
    edits: list[Edit] = []


# --- Graph ---


@dataclass(frozen=True)
class AgentContext:
    """Who is asking. Passed on every run and never stored in, or read from, the state."""
    employee_id: int
    conversation_id: str
    tools: ToolClient


class AgentState(TypedDict):
    """Plain JSON values only, because this is saved to the database between steps."""
    messages: Annotated[list[AnyMessage], add_messages]
    uploads: list[str]  # receipts sent in this conversation and not yet claimed
    # Everything below is reset on each message
    text: str
    understanding: dict[str, Any]
    requests: list[dict[str, Any]]  # what was asked for: the plan without automatic lookups
    steps: list[dict[str, Any]]  # the full plan
    results: dict[str, dict[str, Any]]  # step id -> tool result
    proposals: list[dict[str, Any]]  # writes after the rules were applied
    plan_card: dict[str, Any] | None
    decision: dict[str, Any] | None
    approvals: dict[str, str]  # step id -> approval id
    reply: str
    citations: list[dict[str, Any]]


def new_turn(text: str, uploads: list[str]) -> AgentState:
    return AgentState(
        messages=[HumanMessage(text)], uploads=uploads, text=text, understanding={}, requests=[],
        steps=[], results={}, proposals=[], plan_card=None, decision=None, approvals={}, reply="",
        citations=[],
    )
