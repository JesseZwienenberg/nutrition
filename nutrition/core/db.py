"""Database plumbing that is not app-specific.

``Database`` is a thin wrapper around a SQLAlchemy engine: SQL goes in as text
with ``?`` placeholders, rows come out as plain dicts. It works the same on
SQLite (the local default) and Postgres; which one is decided by the URL.

The schema is owned by Alembic (``nutrition/migrations``). ``upgrade(engine)``
brings any database to the latest revision and runs once at startup.
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Iterator

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, exc, inspect, text
from sqlalchemy.engine import Connection, Engine

from nutrition.core import timing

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


def make_engine(url: str, autocommit: bool = False) -> Engine:
    """The engine for ``url``. ``autocommit``: every statement commits by
    itself (Postgres only; used for statements outside a transaction)."""
    url = normalize_url(url)
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.close()

        timing.install_db(engine)
        return engine
    engine = (create_engine(url, isolation_level="AUTOCOMMIT", pool_size=2)
              if autocommit else create_engine(url))
    _ping_when_idle(engine)
    timing.install_db(engine)
    return engine


# Hosted Postgres (Neon) drops connections that sit idle. SQLAlchemy's
# ``pool_pre_ping`` guards against that by testing the connection before every
# use, which is one extra round trip per query. Online a round trip is about
# 10 ms and a single tap runs a dozen queries, so that alone was 120 ms a tap.
# This tests only a connection that has been unused for a while: one that was
# used a moment ago is alive.
PING_AFTER_IDLE_SECONDS = 20.0


def _ping_when_idle(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _fresh(dbapi_connection, record):  # noqa: ANN001
        record.info["last_used"] = time.monotonic()

    @event.listens_for(engine, "checkin")
    def _returned(dbapi_connection, record):  # noqa: ANN001
        record.info["last_used"] = time.monotonic()

    @event.listens_for(engine, "checkout")
    def _check(dbapi_connection, record, proxy):  # noqa: ANN001
        idle = time.monotonic() - record.info.get("last_used", 0.0)
        if idle < PING_AFTER_IDLE_SECONDS:
            return
        start = time.perf_counter()
        try:
            alive = engine.dialect.do_ping(dbapi_connection)
        except Exception as problem:  # noqa: BLE001
            timing.ping(start, alive=False)
            # the pool throws this connection away and hands out a new one
            raise exc.DisconnectionError() from problem
        timing.ping(start, alive=bool(alive))
        if not alive:
            raise exc.DisconnectionError()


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
        # For statements that run on their own (see _connection): connections
        # on which each statement commits by itself, so there is no BEGIN and
        # no COMMIT to send. On Postgres these are a second, small pool, set to
        # autocommit once when they connect: switching a pooled connection
        # back and forth costs a round trip each time. SQLite has no network,
        # so there it is the same pool with the option per use.
        self._autocommit = (
            self.engine.execution_options(isolation_level="AUTOCOMMIT")
            if self.dialect == "sqlite" else make_engine(self.url, autocommit=True))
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

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        """The connection for one statement: the open transaction when there
        is one, otherwise a connection on which the statement commits by
        itself. A single statement is all-or-nothing anyway, and without a
        BEGIN and a COMMIT around it, it is one round trip instead of three.
        (Most queries after a tap run on their own like this: a page is built
        inside ``transaction()``, the taps on it are not.)"""
        current = getattr(self._local, "conn", None)
        if current is not None:
            yield current
            return
        with self._autocommit.connect() as conn:
            yield conn

    # -- statements ----------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> None:
        stmt, values = _bind(sql, params)
        with self._connection() as conn:
            conn.execute(stmt, values)

    def insert(self, sql: str, params: Iterable[Any] = ()) -> int:
        """Run an INSERT into a table with an ``id`` column; return the new id."""
        with self._connection() as conn:
            if self.dialect == "sqlite":
                stmt, values = _bind(sql, params)
                return conn.execute(stmt, values).lastrowid
            stmt, values = _bind(sql + " RETURNING id", params)
            return conn.execute(stmt, values).scalar_one()

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        stmt, values = _bind(sql, params)
        with self._connection() as conn:
            return [dict(r) for r in conn.execute(stmt, values).mappings()]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def dispose(self) -> None:
        self.engine.dispose()
        if self._autocommit is not self.engine:
            self._autocommit.dispose()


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
