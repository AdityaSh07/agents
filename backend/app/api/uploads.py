"""Receipt images."""
from fastapi import APIRouter, HTTPException, Request, Response, UploadFile, status

from app.auth.deps import CurrentUser, DbSession
from app.db.models import Upload
from app.limits import UPLOAD, limiter
from app.tools.uploads import MAX_BYTES, MAX_FILES, save_upload

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

FORM_OVERHEAD = 10_000  # file names and separators


def image_response(upload: Upload) -> Response:
    return Response(upload.bytes, media_type=upload.mime, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.post(
    "", status_code=status.HTTP_201_CREATED, form_limits={"max_files": MAX_FILES},
    max_body_size=MAX_FILES * MAX_BYTES + FORM_OVERHEAD,
)
@limiter.limit(UPLOAD)
def upload(request: Request, files: list[UploadFile], db: DbSession, user: CurrentUser) -> dict:
    """Store up to 3 images, 2 MB each. Send the ids with the next chat message."""
    ids = [save_upload(db, user.id, f.file.read(MAX_BYTES + 1)) for f in files]
    db.commit()
    return {"ids": ids}


@router.get("/{upload_id}")
def show(upload_id: str, db: DbSession, user: CurrentUser) -> Response:
    """An image, for the person who uploaded it."""
    found = db.get(Upload, upload_id)
    if found is None or found.employee_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Receipt not found")
    return image_response(found)
