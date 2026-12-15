"""In-app notifications."""
from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from app.auth.deps import CurrentUser, DbSession
from app.clock import utcnow
from app.db.models import Notification

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

LIMIT = 50


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    body: str
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    unread: int
    items: list[NotificationOut]


@router.get("", response_model=NotificationList)
def notifications(db: DbSession, user: CurrentUser) -> dict:
    """The newest ones first, with the number that are unread."""
    mine = Notification.employee_id == user.id
    unread = db.scalar(
        select(func.count()).select_from(Notification).where(mine, Notification.read_at.is_(None))
    )
    items = db.scalars(select(Notification).where(mine).order_by(Notification.id.desc()).limit(LIMIT))
    return {"unread": unread, "items": list(items)}


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, db: DbSession, user: CurrentUser) -> Notification:
    found = db.get(Notification, notification_id)
    if found is None or found.employee_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    found.read_at = found.read_at or utcnow()
    db.commit()
    return found
