"""Copy everything from a SQLite file into an empty PostgreSQL database.

Usage (from the Backend folder):
  1. Stop Skillo.
  2. In .env, set DATABASE_URL to the PostgreSQL address.
  3. python copy_to_postgres.py skillo.db

The SQLite file is only read, so it stays as your backup. If anything goes
wrong, nothing is copied. Uploaded files stay in their folder and are not moved.
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy import Engine, create_engine, func, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError

import app.models  # noqa: F401  (registers every table)
from app import migrations
from app.database import Base, engine

ROWS_AT_ONCE = 1000


def copy(source: Path, target: Engine) -> tuple[dict[str, int], dict[str, int]]:
    """Returns the rows copied, and the rows left behind because Skillo no
    longer uses their table. Raises ValueError with a reason a person can act on."""
    if not source.is_file():
        raise ValueError(f"There is no file called {source}.")
    tables = Base.metadata.sorted_tables
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        # Work on a snapshot, so an older file can be brought up to date first.
        snapshot = Path(folder) / "snapshot.db"
        original = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
        duplicate = sqlite3.connect(snapshot)
        original.backup(duplicate)
        original.close()
        duplicate.close()

        old = create_engine(f"sqlite:///{snapshot.as_posix()}")
        try:
            if not inspect(old).has_table("users"):
                raise ValueError(f"{source} is not a Skillo database.")
            Base.metadata.create_all(old)
            migrations.run(old)

            copied = {}
            with old.connect() as read, target.begin() as write:
                Base.metadata.create_all(write)
                for table in tables:
                    if write.execute(select(table).limit(1)).first():
                        raise ValueError(f"The new database already has data in {table.name}. Use an empty one.")
                for table in tables:
                    # In order of id, because a row can point to an earlier one in its own table.
                    rows = read.execute(select(table).order_by(*table.primary_key)).mappings()
                    copied[table.name] = 0
                    for part in rows.partitions(ROWS_AT_ONCE):
                        write.execute(table.insert(), [dict(row) for row in part])
                        copied[table.name] += len(part)
                    if write.scalar(select(func.count()).select_from(table)) != copied[table.name]:
                        raise ValueError(f"Not every row of {table.name} arrived.")
                    if write.dialect.name == "postgresql" and "id" in table.c and copied[table.name]:
                        # The next new row must not reuse a copied id.
                        write.execute(text(
                            f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), (SELECT MAX(id) FROM {table.name}))"
                        ))
                left = {
                    name: read.scalar(text(f'SELECT COUNT(*) FROM "{name}"'))
                    for name in inspect(read).get_table_names() if name not in Base.metadata.tables
                }
        finally:
            old.dispose()
    return copied, {name: count for name, count in left.items() if count}


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python copy_to_postgres.py skillo.db")
        return 2
    if engine.dialect.name != "postgresql":
        print("DATABASE_URL in .env is not a PostgreSQL address yet. Change it first.")
        return 1
    try:
        copied, left = copy(Path(sys.argv[1]), engine)
    except (ValueError, sqlite3.Error) as exc:
        print(f"Nothing was copied. {exc}")
        return 1
    except SQLAlchemyError as exc:
        # The database's own reason, without the rows (they hold personal data).
        print(f"Nothing was copied. {getattr(exc, 'orig', None) or type(exc).__name__}")
        return 1
    for name, count in copied.items():
        if count:
            print(f"{count:>7}  {name}")
    print(f"Copied {sum(copied.values())} rows. {sys.argv[1]} is unchanged.")
    for name, count in left.items():
        print(f"Left behind: {count} rows in {name}, a table this version of Skillo does not use.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
