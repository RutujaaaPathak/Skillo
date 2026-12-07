from fastapi import APIRouter, Depends, Request, UploadFile, File
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.rate_limiter import limiter
from app.database import get_db
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.upload_service import UploadService


router = APIRouter(prefix="/profile", tags=["Profile"])


@router.post("/photo")
@limiter.limit(settings.RATE_LIMIT_UPLOAD_PHOTO)
def upload_profile_photo(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    UploadService.validate_image(file)
    old_url = current_user.profile_photo_url
    # Without the site's address, so it still works when that changes.
    path = UploadService.save_upload(file, subdir="profile")
    UploadService.delete_upload(old_url)
    current_user.profile_photo_url = path
    db.commit()
    db.refresh(current_user)
    return {"profile_photo_url": path, "user": AuthService._build_user_dict(current_user)}


@router.delete("/photo")
def remove_profile_photo(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    UploadService.delete_upload(current_user.profile_photo_url)
    current_user.profile_photo_url = None
    db.commit()
    db.refresh(current_user)
    return {"profile_photo_url": None, "user": AuthService._build_user_dict(current_user)}