"""Loaded before any test imports the app. The app's own database (which the
audit log opens by itself) becomes a throwaway file, and nothing is emailed or
sent to an AI service, so a test run never touches real data.

To run the tests on PostgreSQL, set TEST_DATABASE_URL. They delete every table
in that database, so its name must end in _test."""
import os
import tempfile

_folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_folder.name, "app.db").replace("\\", "/")
for _name in ("SMTP_HOST", "SMTP_USER", "OPENAI_API_KEY", "GROQ_API_KEY"):
    os.environ[_name] = ""

_other = os.environ.get("TEST_DATABASE_URL")
if _other and not _other.split("?")[0].endswith("_test"):
    raise SystemExit("TEST_DATABASE_URL must name a database ending in _test: the tests delete everything in it.")

import app.models  # noqa: E402,F401
from app.database import Base, engine  # noqa: E402

Base.metadata.create_all(bind=engine)


def pytest_unconfigure():
    engine.dispose()
    _folder.cleanup()
