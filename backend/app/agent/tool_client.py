"""The agent's only way to reach the tools. Adds identity, and hides it from the LLM."""
import asyncio
import copy
import logging
import os
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel

from app.config import get_settings
from app.tools.common import ToolResult

log = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
INJECTED = ("employee_id", "approval_id")
CALL_TIMEOUT = timedelta(seconds=45)  # longer than the vision model's own timeout
START_TIMEOUT = 60
UNAVAILABLE = "That service is not available right now. Please try again."


class ToolSpec(BaseModel):
    """A tool as the LLM sees it: no employee_id and no approval_id."""
    name: str
    description: str
    parameters: dict[str, Any]
    is_write: bool


def _spec(tool: Any) -> ToolSpec:
    schema = copy.deepcopy(tool.inputSchema)
    for name in INJECTED:
        schema.get("properties", {}).pop(name, None)
    schema["required"] = [r for r in schema.get("required", []) if r not in INJECTED]
    return ToolSpec(
        name=tool.name, description=tool.description or "", parameters=schema,
        is_write=not (tool.annotations and tool.annotations.readOnlyHint),
    )


class ToolClient:
    """Start once when the app starts. Safe to use from many requests at the same time."""

    def __init__(self, use_mcp: bool | None = None) -> None:
        self.use_mcp = get_settings().use_mcp if use_mcp is None else use_mcp
        self.specs: dict[str, ToolSpec] = {}
        self._accepts: dict[str, set[str]] = {}
        self._session: ClientSession | None = None
        self._owner: asyncio.Task | None = None
        self._closing = asyncio.Event()
        self._start_lock = asyncio.Lock()

    async def start(self) -> None:
        if self.use_mcp:
            await self._connect()
            tools = (await self._session.list_tools()).tools
        else:
            from mcp_server.server import mcp  # only imported when it runs in this process
            tools = await mcp.list_tools()
        self.specs = {t.name: _spec(t) for t in tools}
        self._accepts = {t.name: set(t.inputSchema.get("properties", {})) for t in tools}

    async def stop(self) -> None:
        self._closing.set()
        if self._owner:
            await asyncio.gather(self._owner, return_exceptions=True)
        self._session = self._owner = None

    async def _connect(self) -> None:
        """Start the server if it is not running, including after a crash."""
        async with self._start_lock:
            if self._session is not None:
                return
            if self._owner:
                self._closing.set()
                await asyncio.gather(self._owner, return_exceptions=True)
            self._closing = asyncio.Event()
            ready: asyncio.Future[ClientSession] = asyncio.get_running_loop().create_future()
            self._owner = asyncio.create_task(self._hold_session(ready, self._closing))
            self._session = await asyncio.wait_for(ready, START_TIMEOUT)

    async def _hold_session(self, ready: asyncio.Future, closing: asyncio.Event) -> None:
        """Open and close the connection in one task, which the MCP SDK requires."""
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "mcp_server.server"], cwd=BACKEND_DIR,
            env=dict(os.environ),
        )
        try:
            async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                ready.set_result(session)
                await closing.wait()
        except Exception as error:
            if not ready.done():
                ready.set_exception(error)
            else:
                log.warning("The MCP connection closed with an error: %r", error)

    async def call(
        self, name: str, args: dict[str, Any], *, employee_id: int, approval_id: str | None = None
    ) -> ToolResult:
        """Run a tool as `employee_id`, which must come from the login session."""
        spec = self.specs.get(name)
        if spec is None:
            return ToolResult(status="error", message=f"There is no tool called '{name}'.")
        if spec.is_write and not approval_id:
            return ToolResult(status="error", message="This action has not been approved.")

        if forged := [k for k in INJECTED if k in args]:
            log.warning("Dropped %s supplied by the LLM for %s", forged, name)
        identity = {"employee_id": employee_id, "approval_id": approval_id}
        arguments = {k: v for k, v in args.items() if k not in INJECTED}
        arguments |= {k: v for k, v in identity.items() if k in self._accepts[name]}
        try:
            return await self._send(name, arguments)
        except Exception:
            log.exception("Tool %s failed", name)
            return ToolResult(status="error", message=UNAVAILABLE, retryable=True)

    async def _send(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        if not self.use_mcp:
            from mcp.server.fastmcp.exceptions import ToolError as BadArguments
            from mcp_server.server import mcp
            try:
                _, structured = await mcp.call_tool(name, arguments)
            except BadArguments as error:
                return _bad_arguments(name, str(error))
            return ToolResult.model_validate(structured)

        await self._connect()
        session = self._session
        try:
            reply = await session.call_tool(name, arguments, read_timeout_seconds=CALL_TIMEOUT)
        except Exception:
            if self._session is session:
                self._session = None  # reconnect on the next call
            raise
        if reply.isError:
            return _bad_arguments(name, " ".join(getattr(c, "text", "") for c in reply.content))
        return ToolResult.model_validate(reply.structuredContent)


def _bad_arguments(name: str, detail: str) -> ToolResult:
    """The server rejected the arguments, so the planner needs to see why."""
    log.info("Invalid arguments for %s: %s", name, detail)
    return ToolResult(status="error", message=f"Invalid details for {name}: {detail[:500]}")
