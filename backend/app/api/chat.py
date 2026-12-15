"""Conversations with the agent. Replies are streamed as server-sent events."""
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.sse import EventSourceResponse
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.nodes import in_db
from app.agent.runner import create_conversation
from app.agent.runs import Run
from app.agent.state import Decision
from app.api.deps import AgentRuns
from app.auth.deps import CurrentUser, DbSession
from app.db.models import Conversation
from app.limits import CHAT, PLAN_DECISION, limiter
from app.tools.uploads import MAX_FILES, check_owner

router = APIRouter(prefix="/api", tags=["chat"])

TITLE_LENGTH = 80


class ChatRequest(BaseModel):
    # The pattern refuses NUL characters, which PostgreSQL cannot store
    message: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=4000, pattern=r"^[^\x00]*$"
    )]
    conversation_id: str | None = None  # leave out to start a new conversation
    upload_ids: list[str] = Field(default=[], max_length=MAX_FILES)


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    created_at: datetime


# Each of these starts a run before the response begins, so a refusal is a normal HTTP error.
# That is also why the rate limits are here and not on the routes.

@limiter.limit(CHAT)
async def start_message(
    request: Request, body: ChatRequest, user: CurrentUser, runs: AgentRuns
) -> tuple[str, Run]:
    def prepare(db: Session) -> str:
        check_owner(db, user.id, body.upload_ids)
        title = body.message.splitlines()[0][:TITLE_LENGTH]
        return body.conversation_id or create_conversation(db, user.id, title)

    conversation_id = await in_db(prepare)
    events = runs.agent.send(conversation_id, user.id, body.message, body.upload_ids)
    return conversation_id, await runs.start(user.id, conversation_id, events)


@limiter.limit(PLAN_DECISION)
async def start_decision(
    request: Request, conversation_id: str, decision: Decision, user: CurrentUser, runs: AgentRuns
) -> Run:
    events = runs.agent.decide(conversation_id, user.id, decision)
    return await runs.start(
        user.id, conversation_id, events, can_stop=decision.decision != "approve"
    )


@router.post("/chat", response_class=EventSourceResponse)
async def chat(
    started: Annotated[tuple[str, Run], Depends(start_message)]
) -> AsyncIterator[dict[str, Any]]:
    """Send a message. The first event gives the conversation id and the last one is `done`."""
    conversation_id, run = started
    yield {"type": "conversation", "id": conversation_id}
    async for event in run.read():
        yield event


@router.post("/chat/{conversation_id}/decision", response_class=EventSourceResponse)
async def decide(run: Annotated[Run, Depends(start_decision)]) -> AsyncIterator[dict[str, Any]]:
    """Approve, reject or edit the plan that is waiting."""
    async for event in run.read():
        yield event


@router.post("/chat/{conversation_id}/stop")
async def stop(conversation_id: str, user: CurrentUser, runs: AgentRuns) -> dict:
    """Cancel the reply being written. An approved plan is always submitted to the end."""
    return {"stopped": runs.stop(user.id, conversation_id)}


@router.get("/conversations", response_model=list[ConversationOut])
def conversations(db: DbSession, user: CurrentUser) -> list[Conversation]:
    return list(db.scalars(
        select(Conversation).where(Conversation.employee_id == user.id)
        .order_by(Conversation.created_at.desc()).limit(50)
    ))


@router.get("/conversations/{conversation_id}")
async def conversation(conversation_id: str, user: CurrentUser, runs: AgentRuns) -> dict:
    """The messages so far, and the plan that is waiting for a decision, if any."""
    messages, card = await runs.agent.history(conversation_id, user.id)
    return {
        "id": conversation_id,
        "running": runs.is_running(user.id, conversation_id),
        "messages": [
            {
                "role": "user" if isinstance(m, HumanMessage) else "assistant", "text": m.text,
                "citations": m.additional_kwargs.get("citations", []),
                "plan_card": m.additional_kwargs.get("plan_card"),
            }
            for m in messages
        ],
        "plan_card": card,
    }
