"""Agent runs that are going on now.

A run is a task of its own and the browser only reads its events. Stopping, or closing the page,
cancels it. The exception is a run that submits an approved plan: that one always finishes, so
the employee is never left with half of it.
"""
import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

from app.agent.runner import Agent

log = logging.getLogger(__name__)

Event = dict[str, Any]
Key = tuple[int, str]  # employee and conversation, so nobody can reach another person's run


class Busy(RuntimeError):
    """The last message in this conversation is still being handled."""


class Run:
    def __init__(self, can_stop: bool) -> None:
        self.can_stop = can_stop
        self.task: asyncio.Task | None = None
        self.queue: asyncio.Queue[Event | Exception | None] = asyncio.Queue()  # None = the end
        self._first: Event | Exception | None = None

    async def wait_for_first(self) -> None:
        """Raise here if the run was refused, while a normal HTTP error can still be sent."""
        self._first = await self.queue.get()
        if isinstance(self._first, Exception):
            raise self._first

    async def read(self) -> AsyncIterator[Event]:
        """The events for the browser. Closing this means the browser is gone."""
        item = self._first
        try:
            while item is not None:
                if isinstance(item, Exception):
                    raise item
                yield item
                item = await self.queue.get()
        finally:
            self.stop()

    def stop(self) -> bool:
        if not self.can_stop or self.task is None or self.task.done():
            return False
        return self.task.cancel()


class Runs:
    """Start once when the app starts."""

    def __init__(self, agent: Agent) -> None:
        self.agent = agent
        self._runs: dict[Key, Run] = {}

    def is_running(self, employee_id: int, conversation_id: str) -> bool:
        return (employee_id, conversation_id) in self._runs

    async def start(
        self, employee_id: int, conversation_id: str, events: AsyncIterator[Event],
        can_stop: bool = True,
    ) -> Run:
        key = (employee_id, conversation_id)
        if key in self._runs:
            raise Busy(conversation_id)
        run = self._runs[key] = Run(can_stop)
        run.task = asyncio.create_task(self._collect(key, run, events))
        await run.wait_for_first()
        return run

    async def _collect(self, key: Key, run: Run, events: AsyncIterator[Event]) -> None:
        try:
            async for event in events:
                run.queue.put_nowait(event)
        except asyncio.CancelledError:
            await self.agent.mark_stopped(key[1])
            run.queue.put_nowait({"type": "stopped"})
            run.queue.put_nowait({"type": "done"})
        except Exception as error:
            run.queue.put_nowait(error)
        finally:
            del self._runs[key]
            run.queue.put_nowait(None)

    def stop(self, employee_id: int, conversation_id: str) -> bool:
        """Returns False if nothing was running, or if an approved plan is being submitted."""
        run = self._runs.get((employee_id, conversation_id))
        return run is not None and run.stop()

    async def stop_all(self) -> None:
        """Stop what can be stopped and wait for the rest."""
        runs = list(self._runs.values())
        for run in runs:
            run.stop()
        await asyncio.gather(*(r.task for r in runs if r.task), return_exceptions=True)
