"""Institutions, their departments and batches, as the admin manages them.

Deactivating one only takes it off the lists people choose from. Whoever
already belongs to it keeps their account, exams and results.

A batch is not a record of its own: it is the batch name written on each
student, so the list is whatever names are in use.
"""
from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.department import Department
from app.models.institution import Institution
from app.models.user import User
from app.services.audit_service import AuditService

NO_BATCH = "-"  # what a filter sends to find students without a batch

without_batch = or_(User.batch.is_(None), func.trim(User.batch).in_(["", NO_BATCH]))


def get_institution(db: Session, institution_id: int) -> Institution:
    inst = db.get(Institution, institution_id)
    if not inst:
        raise HTTPException(status_code=404, detail="Institution not found")
    return inst


def get_department(db: Session, department_id: int) -> Department:
    dept = db.get(Department, department_id)
    if not dept:
        raise HTTPException(status_code=404, detail="Department not found")
    return dept


def check_place(db: Session, institution_id: int | None, department_id: int | None, user: User | None = None) -> None:
    """Refuse a new choice that does not exist, is deactivated or does not fit.

    What `user` already has is accepted, so a deactivated institution does not
    stop its people from saving their profile.
    """
    moved = not user or institution_id != user.institution_id
    if institution_id is not None and moved:
        if not get_institution(db, institution_id).is_active:
            raise HTTPException(status_code=400, detail="That institution cannot be chosen. Pick another one.")
    if department_id is not None and (moved or department_id != user.department_id):
        dept = get_department(db, department_id)
        if not dept.is_active or dept.institution_id != institution_id:
            raise HTTPException(status_code=400, detail="That department cannot be chosen. Pick another one.")


def _people(db: Session, column, *where) -> dict[int, dict[str, int]]:
    counts: dict[int, dict[str, int]] = {}
    for key, role, n in db.query(column, User.role, func.count()).filter(column.isnot(None), *where).group_by(column, User.role):
        counts.setdefault(key, {})[role] = n
    return counts


def _place(row: Institution | Department, people: dict) -> dict:
    mine = people.get(row.id, {})
    return {
        "id": row.id, "name": row.name, "code": row.code, "is_active": row.is_active,
        "students": mine.get("student", 0), "teachers": mine.get("teacher", 0),
    }


def overview(db: Session) -> list[dict]:
    people = _people(db, User.institution_id)
    departments = dict(
        db.query(Department.institution_id, func.count()).filter(Department.is_active.is_(True)).group_by(Department.institution_id).all()
    )
    return [
        {**_place(i, people), "city": i.city, "departments": departments.get(i.id, 0)}
        for i in db.query(Institution).order_by(func.lower(Institution.name))
    ]


def detail(db: Session, institution_id: int) -> dict:
    inst = get_institution(db, institution_id)
    here = User.institution_id == inst.id
    students = db.query(User).filter(here, User.role == "student")
    departments = db.query(Department).filter(Department.institution_id == inst.id).order_by(func.lower(Department.name)).all()
    in_department = _people(db, User.department_id, here)
    batches = students.filter(~without_batch).with_entities(User.batch, func.count()).group_by(User.batch).order_by(User.batch.desc()).all()
    return {
        **_place(inst, _people(db, User.institution_id, here)),
        "address": inst.address, "city": inst.city, "state": inst.state, "country": inst.country,
        "departments": [_place(d, in_department) for d in departments],
        "batches": [{"name": name, "students": n} for name, n in batches],
        "without_batch": students.filter(without_batch).count(),
    }


def _refuse_taken(db: Session, model, values: dict, row=None, *where) -> None:
    """Invite files find a place by its name or code, so each must mean one place."""
    for key in ("name", "code"):
        value = values.get(key)
        if value is None or (row and value.casefold() == getattr(row, key).casefold()):
            continue
        # Compared here, because SQLite only lowers plain English letters.
        for other_id, other in db.query(model.id, getattr(model, key)).filter(*where):
            if other.casefold() == value.casefold() and not (row and other_id == row.id):
                raise HTTPException(status_code=409, detail=f"Another {model.__name__.lower()} already has the {key} {other}.")


def _save(db: Session, admin: User, row, values: dict, action: str):
    for key, value in values.items():
        setattr(row, key, value)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="That code was just taken. Choose another one.")
    db.refresh(row)
    AuditService.log(action, user_id=admin.id, details={"id": row.id, **values})
    return row


def _changes(values: dict) -> dict:
    # Only the address parts can be emptied.
    return {k: v for k, v in values.items() if v is not None or k not in ("name", "code", "is_active")}


def create_institution(db: Session, admin: User, values: dict) -> Institution:
    _refuse_taken(db, Institution, values)
    return _save(db, admin, Institution(), values, "admin_institution_created")


def update_institution(db: Session, admin: User, institution_id: int, values: dict) -> Institution:
    inst = get_institution(db, institution_id)
    values = _changes(values)
    _refuse_taken(db, Institution, values, inst)
    if values.get("name", inst.name) != inst.name:
        # People carry a copy of the name.
        db.query(User).filter(User.institution_id == inst.id, User.college == inst.name).update(
            {User.college: values["name"]}, synchronize_session=False)
    return _save(db, admin, inst, values, "admin_institution_updated")


def create_department(db: Session, admin: User, values: dict) -> Department:
    inst = get_institution(db, values["institution_id"])
    _refuse_taken(db, Department, values, None, Department.institution_id == inst.id)
    return _save(db, admin, Department(), values, "admin_department_created")


def update_department(db: Session, admin: User, department_id: int, values: dict) -> Department:
    dept = get_department(db, department_id)
    values = _changes(values)
    _refuse_taken(db, Department, values, dept, Department.institution_id == dept.institution_id)
    if values.get("name", dept.name) != dept.name:
        # Teachers pick students for an exam by this copy.
        db.query(User).filter(User.department_id == dept.id, User.branch == dept.name).update(
            {User.branch: values["name"]}, synchronize_session=False)
    return _save(db, admin, dept, values, "admin_department_updated")


def rename_batch(db: Session, admin: User, institution_id: int, name: str, new_name: str) -> dict:
    """Also joins two batches, when the new name is already in use."""
    inst = get_institution(db, institution_id)
    if new_name == NO_BATCH:
        raise HTTPException(status_code=400, detail="Choose another name.")
    moved = db.query(User).filter(
        User.institution_id == inst.id, User.role == "student", User.batch == name,
    ).update({User.batch: new_name}, synchronize_session=False)
    if not moved:
        raise HTTPException(status_code=404, detail="No students are in that batch any more.")
    db.commit()
    AuditService.log("admin_batch_renamed", user_id=admin.id, details={"institution_id": inst.id, "from": name, "to": new_name, "students": moved})
    return {"students": moved}
