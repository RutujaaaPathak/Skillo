import asyncio
import sqlite3
from contextlib import asynccontextmanager

import anyio
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.sql.functions import GenericFunction
from sqlalchemy.types import String

from app.core.config import settings

# Requests that use the database at the same time; the others wait their turn.
MAX_REQUESTS = 20

# Some hosts hand out postgres:// addresses, which SQLAlchemy does not accept.
engine = create_engine(
    settings.DATABASE_URL.replace("postgres://", "postgresql://", 1),
    echo=settings.DATABASE_ECHO,
    pool_pre_ping=True,  # reconnect after the database server restarts
    pool_size=MAX_REQUESTS,  # 10 more are allowed on top, for the audit log and the exam clock
)


# SQLite ignores foreign keys (and ON DELETE CASCADE) unless asked, so
# deleting a row used to leave orphans behind that broke other pages.
# Registered on every engine, so test databases behave the same way.
@event.listens_for(Engine, "connect")
def _prepare_connection(dbapi_connection, _record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    else:
        # Times are stored without a timezone, and PostgreSQL converts them to the
        # connection's own timezone first. Skillo's times are all UTC.
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET TIME ZONE 0")
        dbapi_connection.commit()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


class week_label(GenericFunction):
    """The week of a time as "2026-07". Weeks start on Monday, and the days
    before the year's first Monday are week 00."""
    type = String()
    inherit_cache = True


@compiles(week_label, "sqlite")
def _week_label_sqlite(element, compiler, **kw):
    return f"strftime('%Y-%W', {compiler.process(element.clauses, **kw)})"


@compiles(week_label, "postgresql")
def _week_label_postgresql(element, compiler, **kw):
    at = compiler.process(element.clauses, **kw)
    week = f"(extract(doy from {at})::int + 7 - extract(isodow from {at})::int) / 7"
    return f"(to_char({at}, 'YYYY-') || lpad(({week})::text, 2, '0'))"


_turns = asyncio.Semaphore(MAX_REQUESTS)


async def get_db():
    # Wait here, before taking a connection or a thread. When a whole class opened
    # the paper together, waiting requests used up every thread, the ones holding a
    # connection could not finish, and the server stood still.
    async with _turns:
        db = SessionLocal()
        try:
            yield db
        finally:
            with anyio.CancelScope(shield=True):
                await run_in_threadpool(db.close)


# For code that is not a request, or must not hold a connection for all of one.
db_session = asynccontextmanager(get_db)
