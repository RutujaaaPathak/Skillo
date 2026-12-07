"""Invite many people at once from a CSV or Excel list.

`check_file` reads the list and says what is wrong with each row; it changes
nothing. `invite` creates the accounts the admin then chose and gives each
person a link to set their own password, so no password is ever sent.
"""
import csv
import io
import secrets
import zipfile

from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.models.department import Department
from app.models.institution import Institution
from app.models.user import User
from app.schemas.invite import InvitePerson
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.email_service import EmailService

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_PEOPLE = 1000
LINK_DAYS = 7

# What schools call the columns -> what we call them
COLUMNS = {
    "name": "name", "full name": "name", "student name": "name", "teacher name": "name",
    "email": "email", "e-mail": "email", "mail": "email", "email address": "email", "email id": "email",
    "role": "role",
    "institution": "institution", "college": "institution", "school": "institution",
    "department": "department", "branch": "department",
    "roll number": "roll_number", "roll no": "roll_number", "roll": "roll_number",
    "id": "username", "student id": "username", "faculty id": "username", "staff id": "username", "username": "username",
    "phone": "phone", "mobile": "phone", "phone number": "phone",
    "year": "year", "division": "division", "batch": "batch",
}


class InviteFileError(ValueError):
    """A file that cannot be used; the message is shown to the admin."""


def _cell(value) -> str:
    # Excel keeps 17 as 17.0
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split()) if value is not None else ""


def _excel_rows(content: bytes) -> list[list[str]]:
    import openpyxl
    try:
        # A small file can unpack to a huge one.
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if sum(i.file_size for i in z.infolist()) > 25 * MAX_FILE_BYTES:
                raise InviteFileError("This file is too large.")
        book = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        rows = []
        for row in book.worksheets[0].iter_rows(values_only=True, max_col=50):
            rows.append([_cell(v) for v in row])
            if len(rows) > 2 * MAX_PEOPLE:
                break
        return rows
    except InviteFileError:
        raise
    except Exception:
        raise InviteFileError("This Excel file could not be read. Save it again as .xlsx or .csv.")


def _csv_rows(content: bytes) -> list[list[str]]:
    for encoding in ("utf-8-sig", "cp1252"):  # Excel on Windows often saves the second
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise InviteFileError("This file could not be read. Save it as a CSV (UTF-8) or Excel file.")
    if "\x00" in text:
        raise InviteFileError("This is not a CSV or Excel (.xlsx) file.")
    first = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = max(",;\t", key=first.count)
    try:
        return [[_cell(v) for v in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
    except csv.Error:
        raise InviteFileError("This CSV file could not be read. Check it for unfinished quotes.")


def read_rows(content: bytes) -> list[tuple[int, dict]]:
    """(row number as the spreadsheet shows it, {our column: text}) for each person."""
    if len(content) > MAX_FILE_BYTES:
        raise InviteFileError("This file is too large. The limit is 2 MB.")
    table = _excel_rows(content) if content[:4] == b"PK\x03\x04" else _csv_rows(content)
    start = next((i for i, row in enumerate(table) if any(row)), None)
    if start is None:
        raise InviteFileError("This file is empty.")
    header = [COLUMNS.get(" ".join(h.lower().replace("_", " ").replace(".", " ").split())) for h in table[start]]
    if "name" not in header or "email" not in header:
        raise InviteFileError("The first row must have column titles, with at least Name and Email.")
    people = []
    for number, row in enumerate(table[start + 1:], start=start + 2):
        values = {}
        for key, value in zip(header, row):
            if key and value:
                values.setdefault(key, value)
        if values:
            people.append((number, values))
    if not people:
        raise InviteFileError("There are no people below the column titles.")
    if len(people) > MAX_PEOPLE:
        raise InviteFileError(f"This file has too many people. The limit is {MAX_PEOPLE} at a time.")
    return people


def _taken(db: Session, column, values: set[str]) -> set[str]:
    values = list(values)
    found: set[str] = set()
    for i in range(0, len(values), 500):
        found |= {v for (v,) in db.query(func.lower(column)).filter(func.lower(column).in_(values[i:i + 500]))}
    return found


def _department(departments: list[Department], text: str) -> Department | None:
    wanted = text.casefold()
    by_name = [d for d in departments if d.name.casefold() == wanted]
    by_code = [d for d in departments if d.code.casefold() == wanted]
    matches = by_name or by_code
    return matches[0] if len(matches) == 1 else None


def check_file(db: Session, content: bytes, role: str, institution_id: int | None) -> dict:
    rows = read_rows(content)
    institutions = db.query(Institution).filter(Institution.is_active.is_(True)).all()
    chosen = next((i for i in institutions if i.id == institution_id), None)
    departments: dict[int, list[Department]] = {}
    for d in db.query(Department).filter(Department.is_active.is_(True)):
        departments.setdefault(d.institution_id, []).append(d)
    used_emails = _taken(db, User.email, {v["email"].lower() for _, v in rows if v.get("email")})
    used_ids = _taken(db, User.username, {v["username"].lower() for _, v in rows if v.get("username")})

    seen: dict[str, int] = {}
    seen_ids: dict[str, int] = {}
    people = []
    for number, values in rows:
        problems = []
        place = chosen
        if values.get("institution"):
            wanted = values["institution"].casefold()
            place = next((i for i in institutions if wanted in (i.name.casefold(), i.code.casefold())), None)
            if not place:
                problems.append(f"There is no institution called {values['institution']}")
        elif not place and institutions:
            problems.append("No institution")

        department_id, branch = None, values.get("department")
        if branch and place:
            known = departments.get(place.id, [])
            match = _department(known, branch)
            if match:
                department_id, branch = match.id, match.name
            elif known:
                problems.append(f"{place.name} has no single department called {branch}")

        person = {
            "name": values.get("name", ""),
            "email": values.get("email", "").lower(),
            "role": values.get("role", role).lower(),
            "institution_id": place.id if place else None,
            "department_id": department_id,
            "branch": branch,
            **{k: values.get(k) for k in ("roll_number", "username", "phone", "year", "division", "batch")},
        }
        try:
            InvitePerson(**person)
        except ValidationError as exc:
            problems += [_problem(e) for e in exc.errors()]

        email, username = person["email"], (person["username"] or "").lower()
        exists = email in used_emails
        if email and email in seen:
            problems.append(f"Same email as row {seen[email]}")
        elif not exists and username and username in used_ids:
            problems.append(f"Someone already has the ID {person['username']}")
        elif not exists and username and username in seen_ids:
            problems.append(f"Same ID as row {seen_ids[username]}")
        seen.setdefault(email, number)
        if username:
            seen_ids.setdefault(username, number)
        people.append({
            "row": number,
            "person": person,
            "institution": place.name if place else None,
            # An existing account is left alone, so its other problems do not matter.
            "exists": exists,
            "problems": [] if exists else problems,
        })
    return {"people": people, "email_ready": bool(settings.SMTP_HOST and settings.SMTP_USER)}


def _problem(error: dict) -> str:
    what = {
        "name": "name", "email": "email", "role": "role", "phone": "phone number", "username": "ID",
        "roll_number": "roll number", "branch": "department",
    }.get(str(error["loc"][0]), str(error["loc"][0]))
    if error["type"] == "string_too_short":
        return f"No {what}"
    if error["type"] == "string_too_long":
        return f"The {what} is too long"
    if what == "role":
        return "The role must be student or teacher"
    return f"No {what}" if error.get("input") == "" else f"The {what} is not valid"


def invite(db: Session, admin: User, people: list[InvitePerson], by_email: bool) -> list[dict]:
    """One result per person. `link` is only there when the admin has to pass it on."""
    results = []
    failures = 0
    for p in people:
        result = {"email": p.email, "name": p.name, "role": p.role, "created": False, "emailed": False, "link": None, "problem": None}
        results.append(result)
        email = p.email.lower()
        if db.query(User.id).filter(func.lower(User.email) == email).first():
            result["problem"] = "Already has an account"
            continue
        place = db.get(Institution, p.institution_id) if p.institution_id else None
        department = db.get(Department, p.department_id) if p.department_id else None
        if (p.institution_id and not (place and place.is_active)) or (
            p.department_id and not (department and department.is_active and department.institution_id == p.institution_id)
        ):
            result["problem"] = "The institution or department was removed or deactivated. Check the file again."
            continue
        user = User(
            name=p.name, email=email, role=p.role, username=p.username,
            # Nobody knows this one; the link replaces it.
            hashed_password=hash_password(secrets.token_urlsafe(32)),
            institution_id=p.institution_id, college=place.name if place else None,
            department_id=p.department_id, branch=department.name if department else p.branch,
            roll_number=p.roll_number, phone=p.phone, year=p.year, division=p.division, batch=p.batch,
        )
        try:
            db.add(user)
            db.commit()
        except IntegrityError:
            db.rollback()
            result["problem"] = "The email or ID was just taken by someone else"
            continue
        result["created"] = True
        token = AuthService._create_reset_token(db, user, hours=24 * LINK_DAYS)
        link = EmailService.invite_link(token, user.role)
        # When the email server is down, do not wait for it for every person.
        if by_email and failures < 2:
            try:
                EmailService.send_invite(user.email, user.name, link, LINK_DAYS)
                result["emailed"] = True
                failures = 0
            except Exception:
                failures += 1
        if not result["emailed"]:
            result["link"] = link
            if by_email:
                result["problem"] = "The email could not be sent"
        AuditService.log("admin_invite", user_id=admin.id, details={"target_user_id": user.id, "role": user.role, "emailed": result["emailed"]})
    return results
