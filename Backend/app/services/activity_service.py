"""The activity log: who did what and when, in plain words.

Entries come in two shapes. Most keep JSON details; those about exams keep a
sentence such as "Created exam 'Algebra' (id=5)".

A deleted account leaves its entries behind, and SQLite gives its number to
the next person who signs up. So an entry only counts as someone's if their
account already existed when it was written."""
import json
import re
from datetime import datetime

from sqlalchemy import String, and_, cast, exists, literal, or_
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.department import Department
from app.models.exam import Exam
from app.models.institution import Institution
from app.models.user import User

GROUPS = {
    "signins": ["login", "oauth_login", "login_failed", "2fa_failed", "logout", "session_revoked", "all_sessions_revoked"],
    "accounts": ["signup", "email_verified", "forgot_password", "password_reset", "2fa_enabled", "2fa_disabled",
                 "account_deleted", "admin_update_user", "admin_invite", "admin_reset_link"],
    "exams": ["exam_created", "exam_updated", "exam_questions_updated", "exam_cancelled", "exam_rescheduled",
              "exam_results_release", "exam_answer_review", "exam_time_extended", "exam_ended_early",
              "exam_active", "exam_completed", "admin_exam_rules_updated"],
    "institutions": ["admin_institution_created", "admin_institution_updated", "admin_department_created",
                     "admin_department_updated", "admin_batch_renamed"],
}
AUTOMATIC = ("exam_active", "exam_completed")  # written by the clock, under the teacher's number
HIDDEN = ("token_refresh",)  # the browser does this by itself every few minutes

PLAIN = {
    "logout": "Signed out",
    "2fa_failed": "Entered a wrong sign-in code",
    "session_revoked": "Signed out one of their devices",
    "all_sessions_revoked": "Signed out all their other devices",
    "email_verified": "Confirmed their email",
    "forgot_password": "Asked for a password reset link",
    "password_reset": "Set a new password",
    "2fa_enabled": "Turned on sign-in codes",
    "2fa_disabled": "Turned off sign-in codes",
    "account_deleted": "Deleted their account",
}
ANNOUNCED = {"announcement_posted": "Posted", "announcement_edited": "Edited",
             "announcement_taken_down": "Took down", "announcement_put_back": "Put back"}
GROUPS["announcements"] = list(ANNOUNCED)
RULES = {
    "camera_required": lambda v: f"camera {'on' if v else 'off'}",
    "microphone_required": lambda v: f"microphone {'on' if v else 'off'}",
    "fullscreen_required": lambda v: f"fullscreen {'on' if v else 'off'}",
    "tab_switch_limit": lambda v: f"tab switch limit {v}" if v else "no tab switch limit",
    "pass_percent": lambda v: f"pass mark {v}%",
}
RELEASE = {"immediate": "shown as soon as a student submits", "hidden": "hidden", "published": "published"}
REVIEW = {"none": "their score only", "answers": "their own answers and marks", "full": "the correct answers too"}

_QUOTED = re.compile(r"exam '(.*)' \(id=\d+\)(?:: (.*))?", re.I | re.S)
_NUMBERED = re.compile(r"exam (\d+)(?:: \+(\d+) min for (?:everyone|student (\d+)))?")


def _existed(row, entry: AuditLog) -> bool:
    return bool(row) and (row.created_at is None or row.created_at <= entry.created_at)


def _about(user_id):
    """Entries in which an admin did something to this person. Their number
    always comes first in the details."""
    return and_(AuditLog.action.startswith("admin_"),
                AuditLog.details.like(literal('{"target_user_id": ') + cast(user_id, String) + ",%"))


def _acted(user_id):
    return and_(AuditLog.user_id == user_id, AuditLog.action.notin_([*AUTOMATIC, "account_deleted"]))


def search(db: Session, q: str | None, group: str | None, user_id: int | None,
           start: datetime | None, end: datetime | None, skip: int, limit: int) -> dict:
    query = db.query(AuditLog).filter(AuditLog.action.notin_(HIDDEN))
    existed = or_(User.created_at.is_(None), User.created_at <= AuditLog.created_at)
    involved = or_(_acted(User.id), _about(User.id))
    for word in (q or "").split():
        # The details are JSON, where letters like é are written as é.
        texts = {word, json.dumps(word)[1:-1]}
        named = or_(User.name.icontains(word, autoescape=True), User.email.icontains(word, autoescape=True))
        query = query.filter(or_(
            *(AuditLog.details.icontains(t, autoescape=True) for t in texts),
            exists().where(named, existed, involved).correlate(AuditLog),
        ))
    if group:
        query = query.filter(AuditLog.action.in_(GROUPS[group]))
    if user_id is not None:
        person = db.get(User, user_id)
        names = [n for n in (person.email, person.username) if n] if person else []
        query = query.filter(or_(
            exists().where(User.id == user_id, existed, involved).correlate(AuditLog),
            and_(AuditLog.action == "login_failed", AuditLog.details.in_([json.dumps({"identifier": n}) for n in names])),
        ))
    if start:
        query = query.filter(AuditLog.created_at >= start)
    if end:
        query = query.filter(AuditLog.created_at < end)
    total = query.count()
    entries = query.order_by(AuditLog.id.desc()).offset(skip).limit(limit).all()
    return {"total": total, "entries": _Page(db, entries).lines()}


class _Page:
    """Turns one page of entries into sentences, with few database reads."""

    def __init__(self, db: Session, entries: list[AuditLog]):
        self.entries = [(e, self._details(e)) for e in entries]
        data = [(e, d) for e, d in self.entries if isinstance(d, dict)]
        numbered = [m for _, d in self.entries if isinstance(d, str) and (m := _NUMBERED.match(d))]

        def ids(key, prefix=""):
            return {d.get(key) for e, d in data if e.action.startswith(prefix)}

        def load(model, wanted):
            return {r.id: r for r in db.query(model).filter(model.id.in_(wanted - {None}))}

        self.exams = load(Exam, {int(m[1]) for m in numbered})
        self.users = load(User, {e.user_id for e in entries} | ids("target_user_id") | {int(m[3]) for m in numbered if m[3]})
        self.departments = load(Department, ids("department_id") | ids("id", "admin_department_"))
        self.institutions = load(Institution, ids("institution_id") | ids("id", "admin_institution_")
                                 | {d.institution_id for d in self.departments.values()})

    @staticmethod
    def _details(entry: AuditLog) -> dict | str:
        if (entry.details or "{").startswith("{"):
            try:
                return json.loads(entry.details or "{}")
            except ValueError:
                pass
        return entry.details

    def lines(self) -> list[dict]:
        return [self._line(e, d) for e, d in self.entries]

    def _line(self, e: AuditLog, d) -> dict:
        user = self.users.get(e.user_id)
        if e.action in AUTOMATIC:
            user, who = None, "Skillo"
        # A deleted account is gone, so whoever has its number now is someone else.
        elif e.action != "account_deleted" and _existed(user, e):
            who = user.name
        else:
            user, who = None, "Deleted account" if e.user_id else "Not signed in"
        line = {"id": e.id, "at": e.created_at, "who": who, "role": user.role if user else None,
                "user_id": user.id if user else None, "ip_address": e.ip_address, "from_time": None, "to_time": None}
        try:
            return {**line, **self._words(e, d)}
        except (KeyError, TypeError, ValueError, AttributeError):  # not written the way we know
            return {**line, "text": e.action.replace("_", " ").capitalize()}

    def _person(self, e: AuditLog, user_id: int) -> str:
        user = self.users.get(user_id)
        return user.name if _existed(user, e) else "a deleted account"

    @staticmethod
    def _named(rows: dict, row_id: int) -> str:
        return rows[row_id].name if row_id in rows else "one that no longer exists"

    def _words(self, e: AuditLog, d) -> dict:
        kind = e.action
        if kind.startswith("exam_"):
            return self._exam(e, d)
        if kind == "login":
            text = "Signed in with a sign-in code" if d.get("method") == "2fa" else "Signed in"
        elif kind == "oauth_login":
            text = f"Signed in with {(d.get('provider') or 'another service').capitalize()}"
        elif kind == "login_failed":
            # Without an @ it may be a password typed in the wrong box.
            text = "Failed to sign in" + (f" as {d['identifier']}" if "@" in d["identifier"] else "")
        elif kind == "signup":
            text = f"Signed up as a {d['role']}"
        elif kind == "admin_invite":
            text = f"Invited {self._person(e, d['target_user_id'])} as a {d['role']}{'' if d['emailed'] else ', without an email'}"
        elif kind == "admin_reset_link":
            whom = self._person(e, d["target_user_id"])
            text = f"Emailed a password reset link to {whom}" if d["by_email"] else f"Made a password reset link to copy for {whom}"
        elif kind == "admin_update_user":
            text = f"Changed {self._person(e, d['target_user_id'])}: {', '.join(self._changes(d)) or 'nothing'}"
        elif kind == "admin_batch_renamed":
            n = d["students"]
            text = (f"Renamed batch {d['from']} to {d['to']} at {self._named(self.institutions, d['institution_id'])}"
                    f" ({n} student{'' if n == 1 else 's'})")
        elif kind == "admin_exam_rules_updated":
            text = f"Changed the rules for new exams: {', '.join(RULES[k](v) for k, v in d.items())}"
        elif kind.startswith("announcement_"):
            text = f"{ANNOUNCED[kind]} announcement '{d['title']}'"
        elif kind.startswith(("admin_institution_", "admin_department_")):
            text = self._place(kind, d)
        else:
            text = PLAIN[kind]
        return {"text": text}

    def _changes(self, d: dict) -> list[str]:
        words = []
        for key, yes, no in (("is_approved", "approved", "no longer approved"), ("is_active", "activated", "deactivated"),
                             ("is_verified", "email confirmed", "email no longer confirmed")):
            if key in d:
                words.append(yes if d[key] else no)
        if "role" in d:
            words.append(f"role set to {d['role']}")
        for key, rows in (("institution_id", self.institutions), ("department_id", self.departments)):
            if key in d:
                words.append(f"{key[:-3]} {f'set to {self._named(rows, d[key])}' if d[key] else 'removed'}")
        if "batch" in d:
            words.append(f"batch set to {d['batch']}" if d["batch"] else "batch removed")
        return words

    def _place(self, kind: str, d: dict) -> str:
        what = "institution" if "institution" in kind else "department"
        rows = self.institutions if what == "institution" else self.departments
        name = f"{what} {d.get('name') or self._named(rows, d['id'])}"
        if what == "department" and d["id"] in rows:
            name += f" at {self._named(self.institutions, rows[d['id']].institution_id)}"
        if kind.endswith("created"):
            return f"Added {name}"
        if set(d) == {"id", "is_active"}:
            return f"{'Activated' if d['is_active'] else 'Deactivated'} {name}"
        return f"Edited {name}"

    def _exam(self, e: AuditLog, d: str) -> dict:
        kind = e.action
        if kind in ("exam_time_extended", "exam_ended_early"):
            exam_id, minutes, student_id = _NUMBERED.match(d).groups()
            row = self.exams.get(int(exam_id))
            exam = f"exam '{row.title}'" if _existed(row, e) else "a deleted exam"
            if kind == "exam_ended_early":
                return {"text": f"Ended {exam} early"}
            return {"text": f"Gave {self._person(e, int(student_id)) if student_id else 'everyone'} {minutes} more min in {exam}"}

        title, rest = _QUOTED.search(d).groups()
        exam = f"exam '{title}'"
        if kind == "exam_rescheduled":
            old, new, reason = re.match(r"old_start=(\S+), new_start=(\S+), reason=(.*)", rest, re.S).groups()
            return {"text": f"Moved {exam}: {reason}", "from_time": datetime.fromisoformat(old), "to_time": datetime.fromisoformat(new)}
        if kind == "exam_updated":
            text = f"Edited {exam}: {rest.replace('_', ' ')}"
        elif kind == "exam_questions_updated":
            text = f"Changed the questions of {exam}, which now has {int(d.split()[1])}"
        elif kind == "exam_cancelled":
            text = f"Cancelled {exam}: {rest}"
        elif kind == "exam_results_release":
            text = f"Results of {exam} are now {RELEASE[rest.split()[-1]]}"
        elif kind == "exam_answer_review":
            text = f"Students now see {REVIEW[rest.split()[-1]]} after {exam}"
        else:
            text = f"{ {'exam_created': 'Created', 'exam_active': 'Opened', 'exam_completed': 'Closed'}[kind] } {exam}"
        return {"text": text}
