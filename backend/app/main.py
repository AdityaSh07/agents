"""The API. Starting it also starts the MCP tools and the notification worker.

Run from backend/:  uvicorn app.main:app
"""
import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy import inspect, text
from sqlalchemy.exc import DataError

from app.agent.checkpointer import open_checkpointer
from app.agent.runner import Agent, ConversationNotFound, PlanNotWaiting
from app.agent.runs import Busy, Runs
from app.agent.tool_client import ToolClient
from app.api import chat, demo, hr, manager, notifications, requests, uploads
from app.auth import routes as auth_routes
from app.auth.deps import DbSession
from app.config import PROJECT_ROOT, NotConfigured
from app.db.models import Base
from app.db.session import engine
from app.llm import configure_tracing
from app.notifications.worker import run_worker
from app.tools.common import ToolError

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("app").setLevel(logging.INFO)

MAX_BODY = 1024 * 1024  # uploads have their own limit
FRONTEND = PROJECT_ROOT / "frontend" / "dist"


def check_tables() -> None:
    if set(Base.metadata.tables) - set(inspect(engine).get_table_names()):
        raise NotConfigured(
            "The database has no tables yet, or they are out of date. "
            "Run this from backend/ and start again:  python -m app.db.seed"
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    check_tables()
    configure_tracing()
    tools = ToolClient()
    with open_checkpointer() as checkpointer:
        await tools.start()
        runs = app.state.runs = Runs(Agent(checkpointer, tools))
        worker = asyncio.create_task(run_worker())
        try:
            yield
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            await runs.stop_all()
            await tools.stop()


app = FastAPI(title="PolicyPilot", lifespan=lifespan, max_body_size=MAX_BODY)

for module in (auth_routes, chat, uploads, requests, notifications, manager, hr, demo):
    app.include_router(module.router)


# --- Refusals that can come from several routes ---

def refuse(code: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, code)


@app.exception_handler(ConversationNotFound)
async def not_found(request: Request, error: ConversationNotFound) -> JSONResponse:
    return refuse(status.HTTP_404_NOT_FOUND, "Conversation not found")


@app.exception_handler(PlanNotWaiting)
async def not_waiting(request: Request, error: PlanNotWaiting) -> JSONResponse:
    return refuse(status.HTTP_409_CONFLICT, "This plan was already decided or replaced.")


@app.exception_handler(Busy)
async def busy(request: Request, error: Busy) -> JSONResponse:
    return refuse(status.HTTP_409_CONFLICT, "I'm still working on your last message.")


@app.exception_handler(ToolError)
async def refused(request: Request, error: ToolError) -> JSONResponse:
    return refuse(status.HTTP_400_BAD_REQUEST, str(error))


@app.exception_handler(RateLimitExceeded)
async def too_often(request: Request, error: RateLimitExceeded) -> JSONResponse:
    seconds = error.limit.limit.get_expiry()
    wait = {60: "a minute", 3600: "an hour", 86400: "a day"}.get(seconds, f"{seconds} seconds")
    return refuse(
        status.HTTP_429_TOO_MANY_REQUESTS, f"That was too many times. Please try again in {wait}."
    )


@app.exception_handler(DataError)
async def not_storable(request: Request, error: DataError) -> JSONResponse:
    """Values PostgreSQL has no room for, such as a NUL character or a huge id."""
    return refuse(status.HTTP_400_BAD_REQUEST, "Some of these details are not valid.")


@app.get("/api/health", tags=["health"])
def health(db: DbSession) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


# --- The UI, after every API route ---

@app.api_route("/api/{path:path}", methods=["GET", "POST"], include_in_schema=False)
def unknown_api(path: str) -> None:
    """A wrong API address must stay an error, not become a web page."""
    raise HTTPException(status.HTTP_404_NOT_FOUND)


if FRONTEND.is_dir():  # built with: npm run build, in frontend/
    app.frontend("/", directory=FRONTEND, fallback="index.html")
