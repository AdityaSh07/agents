"""MCP tools. The backend runs this over stdio, or calls `mcp` directly when USE_MCP=false.

employee_id and approval_id are added by the backend (see app/agent/tool_client.py) and are
removed from the schemas the LLM sees. There is deliberately no tool to issue an approval or
to send an email.

Inspect it from backend/:  npx @modelcontextprotocol/inspector python -m mcp_server.server
"""
import asyncio
import logging
from collections.abc import Callable
from datetime import date
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from app.db.session import SessionLocal
from app.rules.rule_engine import LeaveItem
from app.tools import claims, leave
from app.tools.approvals import Amount, CancelLeave, Check, SubmitClaim, SubmitLeave
from app.tools.common import ToolError, ToolResult

log = logging.getLogger(__name__)  # stdout carries the protocol, so log to stderr only

mcp = FastMCP("policypilot", log_level="WARNING")
READ = ToolAnnotations(readOnlyHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True)

EmployeeId = Annotated[int, Field(description="Set by the backend from the login session")]
ApprovalId = Annotated[str, Field(description="Set by the backend after a person approves")]
Start = Annotated[date, Field(description="First day, YYYY-MM-DD")]
End = Annotated[date, Field(description="Last day, YYYY-MM-DD")]
Checks = Annotated[list[Check], Field(description="Policy rules for the manager to check")]


async def _run(function: Callable[..., ToolResult], *args: object) -> ToolResult:
    """Run a tool in its own transaction on a worker thread. Any failure rolls back."""
    def call() -> ToolResult:
        with SessionLocal() as db:
            result = function(db, *args)
            if result.status == "ok":
                db.commit()
            return result

    try:
        return await asyncio.to_thread(call)
    except ToolError as error:
        return ToolResult(status="error", message=str(error))
    except Exception:
        log.exception("%s failed", function.__name__)
        return ToolResult(
            status="error", message="Something went wrong. Nothing was saved.", retryable=True
        )


@mcp.tool(annotations=READ)
async def get_leave_balance(employee_id: EmployeeId) -> ToolResult:
    """The employee's available and pending days for each leave type."""
    return await _run(leave.get_leave_balance, employee_id)


@mcp.tool(annotations=READ)
async def check_team_calendar(employee_id: EmployeeId, start: Start, end: End) -> ToolResult:
    """Teammates who are on approved leave between two dates."""
    return await _run(leave.check_team_calendar, employee_id, start, end)


@mcp.tool(annotations=READ)
async def get_holidays(start: Start, end: End) -> ToolResult:
    """Company holidays between two dates."""
    return await _run(leave.get_holidays, start, end)


@mcp.tool(annotations=READ)
async def get_my_requests(
    employee_id: EmployeeId, limit: Annotated[int, Field(ge=1, le=50)] = 10
) -> ToolResult:
    """The employee's own leave requests and expense claims with their status, newest first."""
    return await _run(leave.get_my_requests, employee_id, limit)


@mcp.tool(annotations=READ)
async def extract_receipt(employee_id: EmployeeId, upload_id: str) -> ToolResult:
    """Read the merchant, date and total from an uploaded receipt image."""
    try:
        return await claims.extract_receipt(employee_id, upload_id)
    except Exception:
        log.exception("extract_receipt failed")
        return ToolResult(status="error", message=claims.TYPE_IT_IN)


@mcp.tool(annotations=WRITE)
async def submit_leave(
    employee_id: EmployeeId, approval_id: ApprovalId, items: list[LeaveItem],
    reason: Annotated[str, Field(max_length=500)] = "", checks: Checks = [],
) -> ToolResult:
    """Submit an approved leave plan to the manager."""
    payload = SubmitLeave(items=items, reason=reason, checks=checks)
    return await _run(leave.submit_leave, employee_id, approval_id, payload)


@mcp.tool(annotations=WRITE)
async def cancel_leave(
    employee_id: EmployeeId, approval_id: ApprovalId, request_id: int
) -> ToolResult:
    """Cancel one of the employee's own pending leave requests."""
    payload = CancelLeave(request_id=request_id)
    return await _run(leave.cancel_leave, employee_id, approval_id, payload)


@mcp.tool(annotations=WRITE)
async def submit_claim(
    employee_id: EmployeeId, approval_id: ApprovalId, category: str, expense_date: date,
    claimed: Amount,
    eligible: Annotated[Amount, Field(description="Payable amount shown in the approved plan")],
    merchant: Annotated[str, Field(max_length=200)] = "",
    units: Annotated[int, Field(ge=1, le=31, description="Days or nights the bill covers")] = 1,
    upload_id: Annotated[str | None, Field(description="Receipt image, if there is one")] = None,
    checks: Checks = [],
) -> ToolResult:
    """Submit an approved expense claim to the manager."""
    payload = SubmitClaim(
        category=category, merchant=merchant, expense_date=expense_date, claimed=claimed,
        eligible=eligible, units=units, upload_id=upload_id, checks=checks,
    )
    return await _run(claims.submit_claim, employee_id, approval_id, payload)


if __name__ == "__main__":
    mcp.run("stdio")
