"""Database plumbing that is not app-specific.

``Database`` is a thin wrapper around a SQLAlchemy engine: SQL goes in as text
with ``?`` placeholders, rows come out as plain dicts. It works the same on
SQLite (the local default) and Postgres; which one is decided by the URL.

The schema is owned by Alembic (``nutrition/migrations``). ``upgrade(engine)``
brings any database to the latest revision and runs once at startup.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Iterator

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Connection, Engine

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
# The schema the app created by itself before Alembic was introduced.
BASELINE_REVISION = "0001"


def normalize_url(url: str) -> str:
    """Accept the ``postgres://`` / ``postgresql://`` URLs that hosts hand out."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


def make_engine(url: str) -> Engine:
    url = normalize_url(url)
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.close()

        return engine
    # pool_pre_ping: hosted Postgres (e.g. Neon) drops idle connections.
    return create_engine(url, pool_pre_ping=True)


@lru_cache(maxsize=None)
def _named(sql: str) -> tuple[str, int]:
    """``... WHERE a = ? AND b = ?`` -> ``... WHERE a = :p0 AND b = :p1``."""
    parts = sql.split("?")
    out = [parts[0]]
    for i, part in enumerate(parts[1:]):
        out.append(f":p{i}")
        out.append(part)
    return "".join(out), len(parts) - 1


def _bind(sql: str, params: Iterable[Any]):
    params = tuple(params)
    named, count = _named(sql)
    if count != len(params):
        raise ValueError(f"SQL expects {count} parameters, got {len(params)}: {sql}")
    # Flags are stored as 0/1 integers; Postgres refuses a bool for those.
    values = {f"p{i}": (int(v) if isinstance(v, bool) else v) for i, v in enumerate(params)}
    return text(named), values


class Database:
    def __init__(self, url: str):
        self.url = normalize_url(url)
        self.engine = make_engine(self.url)
        self.dialect = self.engine.dialect.name          # "sqlite" or "postgresql"
        self._local = threading.local()

    # -- connections ---------------------------------------------------------
    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        """Group several statements into one transaction (one round trip to
        commit, and all-or-nothing). Calls made inside the block, including
        nested ``transaction()`` blocks, join it."""
        current = getattr(self._local, "conn", None)
        if current is not None:
            yield current
            return
        with self.engine.begin() as conn:
            self._local.conn = conn
            try:
                yield conn
            finally:
                self._local.conn = None

    # -- statements ----------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> None:
        stmt, values = _bind(sql, params)
        with self.transaction() as conn:
            conn.execute(stmt, values)

    def insert(self, sql: str, params: Iterable[Any] = ()) -> int:
        """Run an INSERT into a table with an ``id`` column; return the new id."""
        with self.transaction() as conn:
            if self.dialect == "sqlite":
                stmt, values = _bind(sql, params)
                return conn.execute(stmt, values).lastrowid
            stmt, values = _bind(sql + " RETURNING id", params)
            return conn.execute(stmt, values).scalar_one()

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        stmt, values = _bind(sql, params)
        with self.transaction() as conn:
            return [dict(r) for r in conn.execute(stmt, values).mappings()]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def dispose(self) -> None:
        self.engine.dispose()


# --- migrations --------------------------------------------------------------
def alembic_config(engine: Engine | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    if engine is not None:
        cfg.attributes["engine"] = engine
    return cfg


def upgrade(engine: Engine) -> None:
    """Migrate to the latest revision.

    A database from before Alembic (tables but no ``alembic_version``) is first
    brought up to the baseline schema the old in-app upgrades produced, then
    stamped as the baseline instead of being re-created, so no data is touched.
    """
    cfg = alembic_config(engine)
    tables = set(inspect(engine).get_table_names())
    if "alembic_version" not in tables and "foods" in tables:
        from nutrition import legacy
        legacy.bring_up_to_baseline(engine)
        command.stamp(cfg, BASELINE_REVISION)
    command.upgrade(cfg, "head")
