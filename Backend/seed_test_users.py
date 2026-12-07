"""Create (or refresh) one test teacher and one test student in the local database.

Usage (from the Backend folder):  python seed_test_users.py

New random passwords are written to test_logins.local.md (git-ignored),
never printed. The test users copy the institution and department of the
existing teacher/student, so the test teacher can assign exams to the test
student. Running it again resets both passwords.
"""
import os
import secrets
import string
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core.security import hash_password
from app.database import Base, SessionLocal, engine
from app.models.user import User

ACCOUNTS = [
    ("teacher", "Test Teacher", "teacher.test@skillo.test", "testteacher"),
    ("student", "Test Student", "student.test@skillo.test", "teststudent"),
]
COPY_FIELDS = ("institution_id", "department_id", "department", "college", "branch", "year", "division", "batch")
OUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_logins.local.md")


def new_password() -> str:
    alphabet = string.ascii_letters + string.digits
    return "Sk-" + "".join(secrets.choice(alphabet) for _ in range(10)) + "#1"


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    lines = ["# Local test logins (do not commit)", "", "| Role | Email | Password |", "|---|---|---|"]
    try:
        for role, name, email, username in ACCOUNTS:
            template = db.query(User).filter(User.role == role, ~User.email.like("%@skillo.test")).first()
            user = db.query(User).filter(User.email == email).first()
            if not user:
                user = User(name=name, email=email, username=username, role=role)
                db.add(user)
            password = new_password()
            user.hashed_password = hash_password(password)
            user.is_active = True
            user.is_verified = True
            if template:
                for field in COPY_FIELDS:
                    if hasattr(template, field) and getattr(template, field) is not None:
                        setattr(user, field, getattr(template, field))
            lines.append(f"| {role} | {email} | `{password}` |")
        db.commit()
    finally:
        db.close()
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("Test users ready. Logins written to test_logins.local.md")


if __name__ == "__main__":
    main()
