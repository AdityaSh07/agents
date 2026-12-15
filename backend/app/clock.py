from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app.config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def today() -> date:
    """Today in the company's timezone. Leave rules depend on this, not on server time."""
    return datetime.now(ZoneInfo(get_settings().app_timezone)).date()
