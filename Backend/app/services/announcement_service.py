"""Announcements: who may see one, and how admins post and change them.

Posts from before they were aimed by number carry the institution's and
department's name instead. Both ways count, and a post aimed at a place is
never shown to someone who does not belong to one."""
from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.announcement import Announcement
from app.models.department import Department
from app.models.institution import Institution
from app.models.user import User
from app.services.audit_service import AuditService
from app.services.institution_service import check_place

SHOWN = 10


def visible_to(db: Session, user: User) -> list[Announcement]:
    q = db.query(Announcement).filter(Announcement.is_active.is_(True))
    if user.role != "admin":
        q = q.filter(Announcement.audience.in_(["everyone", f"{user.role}s"]))
        for column, mine in (
            (Announcement.institution_id, user.institution_id), (Announcement.department_id, user.department_id),
            (Announcement.institution, user.college), (Announcement.department, user.branch),
        ):
            q = q.filter(or_(column.is_(None), column == mine) if mine else column.is_(None))
    return q.order_by(Announcement.created_at.desc(), Announcement.id.desc()).limit(SHOWN).all()


def _log(action: str, user: User, row: Announcement) -> None:
    AuditService.log(f"announcement_{action}", user_id=user.id, details={"id": row.id, "title": row.title})


def create(db: Session, user: User, values: dict) -> Announcement:
    if user.role != "admin":
        # A teacher speaks to their own institution only.
        if not user.institution_id:
            raise HTTPException(status_code=400, detail="Ask an admin to add you to an institution first.")
        if values["institution_id"] not in (None, user.institution_id):
            raise HTTPException(status_code=403, detail="You can only post to your own institution.")
        values = {**values, "institution_id": user.institution_id}
    check_place(db, values["institution_id"], values["department_id"], None if user.role == "admin" else user)
    row = Announcement(**values, created_by=user.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    _log("posted", user, row)
    return row


def update(db: Session, admin: User, announcement_id: int, values: dict) -> dict:
    row = db.get(Announcement, announcement_id)
    if not row:
        raise HTTPException(status_code=404, detail="Announcement not found")
    # Only the place can be emptied.
    values = {k: v for k, v in values.items() if v is not None or k in ("institution_id", "department_id")}
    values = {k: v for k, v in values.items() if v != getattr(row, k)}
    if "institution_id" in values or "department_id" in values:
        institution_id = values.get("institution_id", row.institution_id)
        if "institution_id" in values:
            values.setdefault("department_id", None)  # departments belong to one institution
        check_place(db, institution_id, values.get("department_id", row.department_id), row)
        values.update(institution=None, department=None)
    for key, value in values.items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    if "is_active" in values:
        _log("put_back" if row.is_active else "taken_down", admin, row)
    if set(values) - {"is_active"}:
        _log("edited", admin, row)
    return describe(db, [row])[0]


def describe(db: Session, rows: list[Announcement]) -> list[dict]:
    """With the names of the author and the place, for the admin page."""
    def names(model, ids):
        return dict(db.query(model.id, model.name).filter(model.id.in_(ids - {None})).all())

    authors = names(User, {r.created_by for r in rows})
    institutions = names(Institution, {r.institution_id for r in rows})
    departments = names(Department, {r.department_id for r in rows})
    return [{
        "id": r.id, "title": r.title, "content": r.content, "audience": r.audience, "is_active": r.is_active,
        "created_at": r.created_at, "author": authors.get(r.created_by),
        "institution_id": r.institution_id, "department_id": r.department_id,
        "institution": institutions.get(r.institution_id) or r.institution,
        "department": departments.get(r.department_id) or r.department,
    } for r in rows]


def list_all(db: Session, skip: int, limit: int) -> dict:
    """Those on show first, then those taken down, newest first."""
    q = db.query(Announcement)
    rows = q.order_by(Announcement.is_active.desc(), Announcement.created_at.desc(), Announcement.id.desc()).offset(skip).limit(limit).all()
    return {"total": q.count(), "announcements": describe(db, rows)}
