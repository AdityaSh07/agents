"""Queue notifications. The worker sends them (see worker.py)."""
import threading
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Outbox

# Set when there may be something to send. Until then the worker leaves the database alone, so
# a hosted one can sleep. The tools run in another process, so they cannot set it themselves.
work = threading.Event()


def enqueue(
    db: Session, recipient_id: int, template: str, payload: dict[str, Any], key: str
) -> None:
    """Add a notification in the caller's transaction, so it exists only if the change does.

    `key` is unique, so the same event can never be queued twice.
    """
    db.add(Outbox(
        recipient_id=recipient_id, template=template, payload=payload, idempotency_key=key
    ))
