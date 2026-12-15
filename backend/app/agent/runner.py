"""Runs the agent for one conversation and yields events. Used by the API and the CLI.

Events: step_started, step_finished, token, citations, plan_card, action_result,
awaiting_approval, error, and always a final done. The API adds conversation and stopped.
"""
import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from typing import Any
from weakref import WeakValueDictionary

from langchain_core.messages import AIMessage, AnyMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from sqlalchemy.orm import Session

from app.agent.graph import build_graph
from app.agent.nodes import in_db
from app.agent.state import AgentContext, Decision, new_turn
from app.agent.tool_client import ToolClient
from app.config import NotConfigured
from app.db.models import Conversation
from app.llm import UNAVAILABLE

log = logging.getLogger(__name__)

RECURSION_LIMIT = 100
FAILED = "Something went wrong. Please try again."
BUSY = "The assistant is busy right now. Please try again in a minute."
NOT_SET_UP = "The assistant isn't set up yet. Please contact your administrator."
STOPPED = "This reply was stopped."
SUBMITTING = {"issue_approvals", "execute_writes"}  # steps that only run after a person approved


class ConversationNotFound(LookupError):
    """The conversation does not exist, or belongs to someone else."""


class PlanNotWaiting(RuntimeError):
    """The plan was already decided, or a newer one has replaced it."""


def create_conversation(db: Session, employee_id: int, title: str) -> str:
    conversation = Conversation(employee_id=employee_id, title=title[:200])
    db.add(conversation)
    db.flush()
    return conversation.id


class Agent:
    def __init__(self, checkpointer: BaseCheckpointSaver, tools: ToolClient) -> None:
        self._graph = build_graph(checkpointer)
        self._tools = tools
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def _lock(self, conversation_id: str) -> asyncio.Lock:
        """One run at a time per conversation, so a double click cannot approve a plan twice.

        This works because the app is one process. Several would need a database lock.
        """
        return self._locks.setdefault(conversation_id, asyncio.Lock())

    @staticmethod
    def _config(conversation_id: str) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": conversation_id}, "recursion_limit": RECURSION_LIMIT
        }

    async def _snapshot(self, conversation_id: str, employee_id: int) -> Any:
        """The saved conversation. Every public method loads it here, so all check the owner."""
        def check_owner(db: Session) -> None:
            conversation = db.get(Conversation, conversation_id)
            if conversation is None or conversation.employee_id != employee_id:
                raise ConversationNotFound(conversation_id)

        await in_db(check_owner)
        return await self._graph.aget_state(self._config(conversation_id))

    @staticmethod
    def _waiting_card(snapshot: Any) -> dict[str, Any] | None:
        """The plan that needs a click: not decided yet, or approved but cut off by a crash."""
        if snapshot.interrupts:
            return snapshot.interrupts[0].value
        return snapshot.values["plan_card"] if SUBMITTING & set(snapshot.next) else None

    async def history(
        self, conversation_id: str, employee_id: int
    ) -> tuple[list[AnyMessage], dict[str, Any] | None]:
        """Messages so far, and the plan waiting for approval if there is one."""
        snapshot = await self._snapshot(conversation_id, employee_id)
        return snapshot.values.get("messages", []), self._waiting_card(snapshot)

    async def send(
        self, conversation_id: str, employee_id: int, text: str, uploads: Sequence[str] = ()
    ) -> AsyncIterator[dict[str, Any]]:
        """Handle a new message. A plan still waiting for approval is dropped."""
        async with self._lock(conversation_id):
            snapshot = await self._snapshot(conversation_id, employee_id)
            receipts = list(dict.fromkeys([*snapshot.values.get("uploads", []), *uploads]))
            async for event in self._run(new_turn(text, receipts), conversation_id, employee_id):
                yield event

    async def decide(
        self, conversation_id: str, employee_id: int, decision: Decision
    ) -> AsyncIterator[dict[str, Any]]:
        """Continue after the employee approves, rejects or edits a plan."""
        async with self._lock(conversation_id):
            snapshot = await self._snapshot(conversation_id, employee_id)
            card = self._waiting_card(snapshot)
            if card is None or card["card_id"] != decision.card_id:
                raise PlanNotWaiting(decision.card_id)
            resume = Command(resume=decision.model_dump(mode="json"))
            if not snapshot.interrupts:
                if decision.decision != "approve":
                    raise PlanNotWaiting(decision.card_id)
                resume = None  # continue the submission, which cannot save anything twice
            async for event in self._run(resume, conversation_id, employee_id):
                yield event

    async def mark_stopped(self, conversation_id: str) -> None:
        """Close a turn that was cancelled, so the conversation is ready for the next message."""
        config = self._config(conversation_id)
        snapshot = await self._graph.aget_state(config)
        if snapshot.next and not snapshot.interrupts:
            await self._graph.aupdate_state(
                config, {"messages": [AIMessage(STOPPED)]}, as_node="update_history"
            )

    async def _run(
        self, start: Any, conversation_id: str, employee_id: int
    ) -> AsyncIterator[dict[str, Any]]:
        config = self._config(conversation_id)
        context = AgentContext(employee_id, conversation_id, self._tools)
        try:
            async for event in self._graph.astream(
                start, config, context=context, stream_mode="custom"
            ):
                yield event
            card = self._waiting_card(await self._graph.aget_state(config))
            if card:
                yield {"type": "awaiting_approval", "card_id": card["card_id"]}
        except asyncio.CancelledError:
            raise
        except NotConfigured as error:
            log.error("%s", error)
            yield {"type": "error", "message": NOT_SET_UP}
        except UNAVAILABLE as error:
            log.error("No LLM available: %s", error)
            yield {"type": "error", "message": BUSY}
        except Exception:
            log.exception("The agent failed in conversation %s", conversation_id)
            yield {"type": "error", "message": FAILED}
        yield {"type": "done"}
