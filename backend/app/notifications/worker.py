"""Sends queued notifications: always in the app, and by email when Resend is set up.

Every email goes to EMAIL_TO, the project owner. No address from the database is ever used.

Runs in the background for as long as the API does.
"""
import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select

from app.clock import utcnow
from app.config import get_settings
from app.db.models import Employee, Notification, Outbox, OutboxStatus
from app.db.session import SessionLocal
from app.notifications.outbox import work
from app.notifications.templates import EMAIL_FOOTER, render

log = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"
POLL_SECONDS = 2
SEND_TIMEOUT = 10
MAX_ATTEMPTS = 5
FIRST_WAIT = timedelta(seconds=30)  # four times longer after each failure
NOT_IN_NAMES = str.maketrans("", "", '"<>()[]@:;,.\\')


@dataclass(frozen=True)
class Email:
    outbox_id: int
    attempt: int
    key: str
    sender: str  # the name shown, not the address
    subject: str
    text: str


def _can_email() -> bool:
    settings = get_settings()
    return bool(settings.resend_api_key and settings.email_sender and settings.email_to)


def _sender_name(payload: dict[str, Any]) -> str:
    """Whose action it was. People type their own name, so it must not look like an address."""
    name = payload.get("manager") or payload["employee"]
    return f"{name.translate(NOT_IN_NAMES).strip()} via PolicyPilot demo".strip()


def _take_next() -> tuple[bool, Email | None]:
    """Take the next notification that is due. Returns whether there was one, and its email.

    The in-app notification is saved here, with the first attempt, so it appears exactly once.
    The next attempt is scheduled before sending, so a crash while sending means a retry.
    """
    with SessionLocal() as db, db.begin():
        row = db.scalar(
            select(Outbox)
            .where(Outbox.status == OutboxStatus.PENDING, Outbox.next_attempt_at <= utcnow())
            .order_by(Outbox.next_attempt_at, Outbox.id).limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False, None
        try:
            title, text = render(row.template, row.payload)
        except Exception as error:
            # Waiting would not help, and it would hold up everything behind it
            log.exception("Notification %s could not be written", row.id)
            row.status, row.last_error = OutboxStatus.FAILED, repr(error)
            return True, None

        if row.attempts == 0:
            db.add(Notification(employee_id=row.recipient_id, title=title[:200], body=text))
        row.attempts += 1
        row.next_attempt_at = utcnow() + FIRST_WAIT * 4 ** (row.attempts - 1)
        recipient = db.get(Employee, row.recipient_id)
        if not _can_email():
            row.status = OutboxStatus.SKIPPED
            return True, None
        # The time is in the key because ids start from 1 again when the database is recreated
        key = f"{row.idempotency_key}:{row.created_at.timestamp()}"
        return True, Email(
            row.id, row.attempts, key, _sender_name(row.payload), f"[Demo] {title}",
            f"For {recipient.name}\n\n{text}\n\n--\n{EMAIL_FOOTER}",
        )


async def _send(client: httpx.AsyncClient, email: Email) -> tuple[OutboxStatus, str | None]:
    """Send one email. Returns its new status, and what went wrong if anything did."""
    settings = get_settings()
    try:
        reply = await client.post(
            RESEND_URL,
            headers={
                "Authorization": f"Bearer {settings.resend_api_key}",
                "Idempotency-Key": email.key,  # a retry of an email that did go out is ignored
            },
            json={
                "from": f"{email.sender} <{settings.email_sender}>",
                "to": [settings.email_to],
                "subject": email.subject, "text": email.text,
            },
        )
    except httpx.HTTPError as error:
        problem, final = repr(error), False
    else:
        if reply.is_success:
            return OutboxStatus.SENT, None
        problem = f"{reply.status_code}: {reply.text[:500]}"
        final = reply.status_code in (400, 422)  # the message itself was refused
    log.warning("Email for notification %s failed: %s", email.outbox_id, problem)
    if final or email.attempt >= MAX_ATTEMPTS:
        return OutboxStatus.FAILED, problem
    return OutboxStatus.PENDING, problem


def _save_result(outbox_id: int, status: OutboxStatus, problem: str | None) -> None:
    with SessionLocal() as db, db.begin():
        row = db.get(Outbox, outbox_id)
        if row is not None:  # loading the demo data again may have removed it
            row.status, row.last_error = status, problem


async def send_next(client: httpx.AsyncClient) -> bool:
    """Handle one notification. Returns False when nothing is due."""
    found, email = await asyncio.to_thread(_take_next)
    if email:
        status, problem = await _send(client, email)
        await asyncio.to_thread(_save_result, email.outbox_id, status, problem)
    return found


def _more_to_come() -> bool:
    """Whether something is waiting for its next try."""
    with SessionLocal() as db:
        waiting = select(Outbox.id).where(Outbox.status == OutboxStatus.PENDING).limit(1)
        return db.scalar(waiting) is not None


async def run_worker() -> None:
    """Keep sending until cancelled. Asks the database only while there may be something to send."""
    work.set()  # something may be left from before a restart
    async with httpx.AsyncClient(timeout=SEND_TIMEOUT) as client:
        while True:
            if work.is_set():
                work.clear()  # before sending, so anything added meanwhile is not missed
                try:
                    while await send_next(client):
                        pass
                    if await asyncio.to_thread(_more_to_come):
                        work.set()
                except Exception:
                    log.exception("The notification worker failed and will try again")
                    work.set()
            await asyncio.sleep(POLL_SECONDS)
