from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.rate_limiter import limiter
from app.database import get_db
from app.models.user import User
from app.routes.live import _naive
from app.schemas.auth import AdminUserUpdate, ResetLinkRequest
from app.schemas.institution import BatchRename
from app.schemas.invite import InviteRequest
from app.services import activity_service, institution_service, invite_service
from app.services.auth_service import AuthService

router = APIRouter(prefix="/admin", tags=["Admin"])


def _require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


@router.get("/users")
def list_users(
    q: str | None = Query(None, max_length=100),
    role: str | None = None,
    status: Literal["active", "waiting", "unconfirmed", "deactivated"] | None = None,
    institution_id: int | None = Query(None, description="0 finds people without one"),
    department_id: int | None = Query(None, description="0 finds people without one"),
    batch: str | None = Query(None, max_length=255, description="- finds people without one"),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    return AuthService.admin_list_users(db, q=q, role=role, status_filter=status, institution_id=institution_id, department_id=department_id, batch=batch, skip=skip, limit=limit)


@router.get("/activity")
def activity(
    q: str | None = Query(None, max_length=100),
    group: Literal["signins", "accounts", "exams", "institutions", "announcements"] | None = None,
    user_id: int | None = Query(None, description="What this person did, and what admins did to them"),
    start: datetime | None = None,
    end: datetime | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    """Who did what and when, newest first."""
    return activity_service.search(db, q, group, user_id, _naive(start), _naive(end), skip, limit)


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    body: AdminUserUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    return AuthService.admin_update_user(db, admin, user_id, body.model_dump(exclude_unset=True))


@router.post("/users/{user_id}/reset-link")
@limiter.limit("20/minute")
def send_reset_link(
    user_id: int,
    body: ResetLinkRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    return AuthService.admin_reset_link(db, admin, user_id, by_email=body.by_email)


# Adding and editing are in routes/institutions.py and routes/departments.py.
@router.get("/institutions")
def list_institutions(db: Session = Depends(get_db), admin: User = Depends(_require_admin)):
    return institution_service.overview(db)


@router.get("/institutions/{institution_id}")
def get_institution(institution_id: int, db: Session = Depends(get_db), admin: User = Depends(_require_admin)):
    return institution_service.detail(db, institution_id)


@router.post("/institutions/{institution_id}/batches/rename")
def rename_batch(
    institution_id: int,
    body: BatchRename,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    return institution_service.rename_batch(db, admin, institution_id, body.name, body.new_name.strip())


@router.post("/invites/check")
@limiter.limit("20/minute")
def check_invite_file(
    request: Request,
    file: UploadFile = File(...),
    role: Literal["student", "teacher"] = Form("student"),
    institution_id: int | None = Form(None),
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    """What each row of the file would do. Creates nothing."""
    try:
        # One byte over the limit is enough to know it is too large.
        return invite_service.check_file(db, file.file.read(invite_service.MAX_FILE_BYTES + 1), role, institution_id)
    except invite_service.InviteFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/invites")
@limiter.limit("120/minute")
def send_invites(
    body: InviteRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    return invite_service.invite(db, admin, body.people, by_email=body.by_email)
