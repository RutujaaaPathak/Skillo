from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_admin, require_teacher_or_admin
from app.database import get_db
from app.models.user import User
from app.schemas.announcement import AnnouncementCreate, AnnouncementResponse, AnnouncementUpdate
from app.services import announcement_service

router = APIRouter(prefix="/announcements", tags=["Announcements"])


@router.get("", response_model=list[AnnouncementResponse])
def list_announcements(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """The latest ones meant for this person."""
    return announcement_service.visible_to(db, current_user)


@router.get("/all")
def list_all_announcements(
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return announcement_service.list_all(db, skip, limit)


@router.post("", response_model=AnnouncementResponse, status_code=201)
def create_announcement(
    body: AnnouncementCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_teacher_or_admin),
):
    return announcement_service.create(db, current_user, body.model_dump())


@router.patch("/{announcement_id}")
def update_announcement(
    announcement_id: int,
    body: AnnouncementUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return announcement_service.update(db, admin, announcement_id, body.model_dump(exclude_unset=True))
