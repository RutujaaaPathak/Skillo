"""Reset one user's password in the database that .env points to.

Usage:  python reset_passwords.py someone@example.com

The new password is asked for at the prompt, never passed on the command
line or stored in this file.
"""
import getpass
import sys

from sqlalchemy import func, update

import app.models  # noqa: F401  (registers every table)
from app.core.security import hash_password
from app.database import engine
from app.models.user import User

MIN_LENGTH = 8


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python reset_passwords.py <email>")
        return 2
    email = sys.argv[1].strip().lower()

    password = getpass.getpass(f"New password for {email}: ")
    if len(password) < MIN_LENGTH:
        print(f"Password must be at least {MIN_LENGTH} characters.")
        return 1
    if password != getpass.getpass("Repeat it: "):
        print("Passwords do not match.")
        return 1

    with engine.begin() as conn:
        result = conn.execute(
            update(User.__table__).where(func.lower(User.__table__.c.email) == email).values(hashed_password=hash_password(password))
        )
    if result.rowcount == 0:
        print(f"No user with email {email}.")
        return 1
    print(f"Password updated for {email}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
