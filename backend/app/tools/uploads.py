"""Receipt images. Stored in PostgreSQL and readable only by their owner."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Upload
from app.tools.common import ToolError

MAX_BYTES = 2 * 1024 * 1024
MAX_FILES = 3  # in one message


def _image_type(content: bytes) -> str | None:
    """Read from the file itself. The name and type a browser sends cannot be trusted."""
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def save_upload(db: Session, employee_id: int, content: bytes) -> str:
    """Check and store one image. Returns its id. The caller commits."""
    if len(content) > MAX_BYTES:
        raise ToolError("Images can be up to 2 MB.")
    mime = _image_type(content)
    if mime is None:
        raise ToolError("Only PNG, JPEG and WebP images can be uploaded.")
    upload = Upload(employee_id=employee_id, mime=mime, bytes=content)
    db.add(upload)
    db.flush()
    return upload.id


def check_owner(db: Session, employee_id: int, upload_ids: list[str]) -> None:
    """Refuse images that do not exist or that somebody else uploaded."""
    wanted = set(upload_ids)
    found = db.scalar(select(func.count()).select_from(Upload).where(
        Upload.id.in_(wanted), Upload.employee_id == employee_id
    ))
    if found != len(wanted):
        raise ToolError("That receipt was not found.")
