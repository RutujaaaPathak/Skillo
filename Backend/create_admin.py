"""Create an administrator, or set a new password for an existing one.

Usage (from the Backend folder):  python create_admin.py

It asks for the details and never shows or stores the password. There is no
web page for this on purpose: only someone with access to the server can run it.
"""
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pydantic import ValidationError
from sqlalchemy import inspect

import app.models  # noqa: F401  (registers every table)
from app.core.security import hash_password
from app.database import SessionLocal, engine
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.schemas.auth import UserCreate
from app.services.audit_service import AuditService


def save_admin(db, name: str, email: str, password: str) -> str:
    """Returns what happened. Raises ValueError with a reason a person can act on."""
    try:
        # The same email and password rules as sign-up.
        data = UserCreate(name=name, email=email, password=password)
    except ValidationError as exc:
        raise ValueError("; ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors()))
    user = db.query(User).filter(User.email == data.email).first()
    if user and user.role != "admin":
        raise ValueError(f"That email already belongs to a {user.role}. Use a different one.")
    created = user is None
    if created:
        user = User(name=data.name, email=data.email, role="admin")
        db.add(user)
    user.hashed_password = hash_password(data.password)
    user.is_active = True
    user.is_verified = True
    db.flush()
    if not created:
        db.query(RefreshToken).filter(RefreshToken.user_id == user.id).update({RefreshToken.is_revoked: True})
    db.commit()
    AuditService.log("admin_created" if created else "admin_password_set", user_id=user.id, details={"via": "create_admin.py"})
    return "Administrator created." if created else "New password set for the administrator."


def main() -> int:
    tables = inspect(engine)
    if not tables.has_table("users") or "is_approved" not in {c["name"] for c in tables.get_columns("users")}:
        print("The database is not ready. Start the Skillo server once, then run this again.")
        return 1
    email = input("Admin email: ").strip()
    name = input("Full name: ").strip() or "Administrator"
    password = getpass.getpass("Password (hidden while you type): ")
    if password != getpass.getpass("Same password again: "):
        print("The passwords do not match. Nothing was changed.")
        return 1
    db = SessionLocal()
    try:
        print(save_admin(db, name, email, password), "Sign in with the Admin tab.")
    except ValueError as exc:
        print(f"{exc}\nNothing was changed.")
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
