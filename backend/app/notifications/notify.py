"""Notifications in the app. Nothing is emailed."""
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Notification
from app.notifications.templates import render


def notify(db: Session, recipient_id: int, template: str, payload: dict[str, Any]) -> None:
    """Add a notification in the caller's transaction, so it exists only if the change does."""
    title, text = render(template, payload)
    db.add(Notification(employee_id=recipient_id, title=title[:200], body=text))
