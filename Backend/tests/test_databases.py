"""What has to behave the same on SQLite and PostgreSQL. Runs on PostgreSQL
too when TEST_DATABASE_URL is set (see conftest.py)."""
import asyncio
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session, sessionmaker

from app import migrations
from app.core.config import Settings
from app.database import MAX_REQUESTS, Base, get_db, week_label
from app.main import app, data_error_handler
from app.models.user import User
from copy_to_postgres import copy


class TestDatabases(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        self.engine = create_engine(os.environ.get("TEST_DATABASE_URL") or self._file("target.db"))
        self.addCleanup(self.engine.dispose)
        Base.metadata.drop_all(self.engine)
        self.addCleanup(Base.metadata.drop_all, self.engine)

    def _file(self, name):
        return f"sqlite:///{(self.path / name).as_posix()}"

    def _old_file(self):
        """A file from before announcements had an audience, with a table nobody uses now."""
        old = create_engine(self._file("old.db"))
        Base.metadata.create_all(old)
        with Session(old) as db:
            db.add(User(id=7, name="Aïsha", email="a@x.test", hashed_password="x", role="admin",
                        last_login=datetime(2026, 3, 1, 9, 30)))
            db.commit()
        old.dispose()
        conn = sqlite3.connect(self.path / "old.db")
        conn.execute("ALTER TABLE announcements DROP COLUMN audience")
        conn.execute("CREATE TABLE forgotten (id INTEGER)")
        conn.execute("INSERT INTO forgotten VALUES (1)")
        conn.commit()
        conn.close()
        return self.path / "old.db"

    def test_old_tables_get_their_missing_columns_once(self):
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as conn:
            for column in ("last_login", "is_approved"):
                conn.execute(text(f"ALTER TABLE users DROP COLUMN {column}"))
            conn.execute(text("ALTER TABLE exams DROP COLUMN fullscreen_required"))
        migrations.run(self.engine)
        migrations.run(self.engine)
        found = inspect(self.engine)
        for table in Base.metadata.sorted_tables:
            self.assertEqual({c["name"] for c in found.get_columns(table.name)}, set(table.c.keys()), table.name)

    def test_week_label_matches_python(self):
        days = [datetime(y, 1, 1) + timedelta(days=d) for y in (2024, 2025, 2026, 2027) for d in (*range(9), 180, 363, 364)]
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add_all(User(name="x", email=f"{i}@x.test", hashed_password="x", role="student", last_login=day)
                       for i, day in enumerate(days))
            db.commit()
            rows = db.execute(select(User.last_login, week_label(User.last_login))).all()
        self.assertEqual(len(rows), len(days))
        for day, label in rows:
            self.assertEqual(label, day.strftime("%Y-%W"))

    def test_times_are_kept_in_utc(self):
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            user = User(name="x", email="x@x.test", hashed_password="x", role="student",
                        last_login=datetime(2026, 3, 1, 9, 30, tzinfo=timezone.utc))
            db.add(user)
            db.commit()
            self.assertEqual(user.last_login.replace(tzinfo=None), datetime(2026, 3, 1, 9, 30))

    def test_copy_keeps_every_row_and_new_rows_get_new_ids(self):
        source = self._old_file()
        before = source.read_bytes()
        copied, left = copy(source, self.engine)
        self.assertEqual((copied["users"], left), (1, {"forgotten": 1}))
        self.assertEqual(source.read_bytes(), before)
        with Session(self.engine) as db:
            user = db.get(User, 7)
            self.assertEqual((user.name, user.last_login), ("Aïsha", datetime(2026, 3, 1, 9, 30)))
            new = User(name="B", email="b@x.test", hashed_password="x", role="student")
            db.add(new)
            db.commit()
            self.assertEqual(new.id, 8)

    def test_every_table_is_known_without_starting_the_app(self):
        # The copy tool only moves the tables that app.models knows.
        code = "import app.models; from app.database import Base; print(*sorted(Base.metadata.tables))"
        known = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(known, sorted(Base.metadata.tables))

    def test_copy_refuses_a_database_with_data(self):
        source = self._old_file()
        copy(source, self.engine)
        with self.assertRaisesRegex(ValueError, "already has data"):
            copy(source, self.engine)
        with self.assertRaisesRegex(ValueError, "no file"):
            copy(self.path / "missing.db", self.engine)

    def test_a_whole_class_at_once_does_not_block_the_server(self):
        # 60 students opening the paper together used to stop it for minutes.
        engine = create_engine(self._file("busy.db"), pool_size=MAX_REQUESTS, max_overflow=0, pool_timeout=3)
        self.addCleanup(engine.dispose)
        site = FastAPI()

        def signed_in(db: Session = Depends(get_db)):
            db.execute(text("SELECT 1"))  # holds a connection from here on

        @site.get("/paper")
        def paper(_=Depends(signed_in), db: Session = Depends(get_db)):
            time.sleep(0.02)
            return db.execute(text("SELECT 1")).scalar()

        async def everyone():
            transport = httpx.ASGITransport(app=site, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://x") as client:
                return await asyncio.gather(*(client.get("/paper") for _ in range(150)))

        with patch("app.database.SessionLocal", sessionmaker(bind=engine)):
            codes = [r.status_code for r in asyncio.run(everyone())]
        self.assertEqual(codes, [200] * 150)

    def test_a_refused_value_is_explained(self):
        self.assertIs(app.exception_handlers[DataError], data_error_handler)

        def refuse():
            raise DataError("INSERT", {}, Exception("value too long"))

        app.add_api_route("/test-refused-value", refuse)
        self.addCleanup(app.router.routes.pop)
        response = TestClient(app).get("/test-refused-value")
        self.assertEqual(response.status_code, 422)
        self.assertIn("too long", response.json()["detail"])


class TestSiteAddress(unittest.TestCase):
    def test_cookies_and_fingerprints_follow_the_site_address(self):
        def made(**values):
            s = Settings(_env_file=None, SECRET_KEY="x" * 32, **values)
            return s.COOKIE_SECURE, s.WEBAUTHN_RP_ID

        self.assertEqual(made(), (False, "localhost"))
        self.assertEqual(made(FRONTEND_URL="https://exams.example.org"), (True, "exams.example.org"))
        self.assertEqual(made(FRONTEND_URL="https://exams.example.org", WEBAUTHN_RP_ID="example.org"), (True, "example.org"))

    def test_relay_is_on_the_site_unless_told_otherwise(self):
        def urls(**values):
            return Settings(_env_file=None, SECRET_KEY="x" * 32, **values).TURN_URLS

        self.assertEqual(urls(), [])
        site = {"FRONTEND_URL": "https://exams.example.org", "TURN_SECRET": "s"}
        self.assertEqual(urls(**site), ["turn:exams.example.org:3478", "turn:exams.example.org:3478?transport=tcp",
                                        "turns:exams.example.org:5349?transport=tcp"])
        self.assertEqual(len(urls(FRONTEND_URL="http://localhost", TURN_SECRET="s")), 2)
        self.assertEqual(urls(**site, TURN_URLS=["turn:other.org:3478"]), ["turn:other.org:3478"])


if __name__ == "__main__":
    unittest.main()
