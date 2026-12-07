import os
import re
import uuid

from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

ALLOWED_MIMES = {"image/jpeg", "image/png", "image/webp"}
EXT_TO_MIME = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}

PHOTO = r"/uploads/profile/([0-9a-f]{32}\.\w+)"


def _sniff_image_ext(content: bytes) -> str | None:
    """Identify the real image type from its first bytes. The file name and
    the browser-reported type are both under the uploader's control."""
    if content[:3] == b"\xff\xd8\xff":
        return "jpg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    return None


class UploadService:
    @staticmethod
    def validate_image(file: UploadFile) -> None:
        ext = (file.filename or "").rsplit(".", 1)[-1].lower()
        if ext not in settings.ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid file extension. Allowed: {', '.join(settings.ALLOWED_EXTENSIONS)}",
            )

        if file.content_type and file.content_type not in ALLOWED_MIMES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid file type. Allowed: {', '.join(settings.ALLOWED_EXTENSIONS)}",
            )

    @staticmethod
    def save_upload(file: UploadFile, subdir: str = "profile") -> str:
        content = file.file.read(settings.MAX_UPLOAD_SIZE + 1)
        if len(content) > settings.MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File too large. Maximum size is {settings.MAX_UPLOAD_SIZE // (1024*1024)}MB",
            )
        ext = _sniff_image_ext(content)
        if ext is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The file is not a valid JPEG, PNG or WebP image.",
            )

        # Name and extension come from the server, never from the upload.
        filename = f"{uuid.uuid4().hex}.{ext}"
        upload_path = os.path.join(settings.UPLOAD_DIR, subdir)
        os.makedirs(upload_path, exist_ok=True)
        file_path = os.path.join(upload_path, filename)

        with open(file_path, "wb") as f:
            f.write(content)

        return f"/uploads/{subdir}/{filename}"

    @staticmethod
    def delete_upload(url: str | None) -> None:
        # Only a photo that save_upload made, never another path on the server.
        found = re.fullmatch(PHOTO, url or "")
        if not found:
            return
        full_path = os.path.join(settings.UPLOAD_DIR, "profile", found[1])
        if os.path.exists(full_path):
            os.remove(full_path)