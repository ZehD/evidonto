"""Schema creation and migrations for the workspace database.

The schema version is kept in the ``meta`` table. A new database is created from
``schema.sql`` at the current version; an older one is upgraded one step at a time by the
functions registered in :data:`MIGRATIONS`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from importlib import resources

from evidonto.errors import StoreError
from evidonto.log import get_logger

log = get_logger(__name__)

SCHEMA_VERSION = 1

#: ``MIGRATIONS[n]`` upgrades a database from version ``n - 1`` to version ``n``.
MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {}


def migration(
    version: int,
) -> Callable[[Callable[[sqlite3.Connection], None]], Callable[[sqlite3.Connection], None]]:
    def register(
        func: Callable[[sqlite3.Connection], None],
    ) -> Callable[[sqlite3.Connection], None]:
        if version in MIGRATIONS:
            raise ValueError(f"migration {version} registered twice")
        MIGRATIONS[version] = func
        return func

    return register


def schema_sql() -> str:
    return resources.files("evidonto.store").joinpath("schema.sql").read_text(encoding="utf-8")


def current_version(conn: sqlite3.Connection) -> int | None:
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    except sqlite3.OperationalError:
        return None
    return int(row[0]) if row else None


def ensure_schema(conn: sqlite3.Connection) -> int:
    """Create or upgrade the schema; return the version in force afterwards."""
    version = current_version(conn)
    if version is None:
        conn.executescript(schema_sql())
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
        log.debug("created database schema v%s", SCHEMA_VERSION)
        return SCHEMA_VERSION
    if version > SCHEMA_VERSION:
        raise StoreError(
            f"the workspace database uses schema v{version}, newer than this evidonto "
            f"(v{SCHEMA_VERSION}); upgrade evidonto"
        )
    while version < SCHEMA_VERSION:
        step = version + 1
        func = MIGRATIONS.get(step)
        if func is None:
            raise StoreError(f"no migration registered for schema v{step}")
        log.info("migrating workspace database to schema v%s", step)
        with conn:
            func(conn)
            conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(step),))
        version = step
    return version
