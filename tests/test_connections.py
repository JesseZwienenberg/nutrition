"""How statements reach the database (nutrition/core/db.py): one round trip
for a statement on its own, one transaction for a group, and a connection
that is only tested after it sat idle."""
from __future__ import annotations

import pytest
from sqlalchemy import event

from nutrition.core import db as core_db


def test_a_statement_on_its_own_is_saved_and_a_transaction_still_rolls_back(db):
    database = db.db
    database.execute("INSERT INTO settings(key, value) VALUES(?, ?)", ("alone", "1"))
    assert database.query_one("SELECT value FROM settings WHERE key = ?",
                              ("alone",)) == {"value": "1"}
    with pytest.raises(RuntimeError):
        with database.transaction():
            database.execute("INSERT INTO settings(key, value) VALUES(?, ?)", ("a", "1"))
            database.execute("UPDATE settings SET value = ? WHERE key = ?", ("2", "alone"))
            # statements inside the block see each other ...
            assert database.query_one("SELECT value FROM settings WHERE key = ?",
                                      ("alone",)) == {"value": "2"}
            raise RuntimeError("halfway")
    # ... and none of them survive when it fails
    assert database.query("SELECT key, value FROM settings ORDER BY key") == [
        {"key": "alone", "value": "1"}]


def test_on_postgres_a_lone_statement_sends_no_begin_or_commit(db):
    database = db.db
    if database.dialect != "postgresql":
        pytest.skip("only Postgres has a network to save round trips on")
    with database._connection() as conn:
        assert conn.connection.dbapi_connection.autocommit is True
    with database.transaction() as conn:
        assert conn.connection.dbapi_connection.autocommit is False
        with database._connection() as inner:          # joins the open transaction
            assert inner is conn


def test_a_connection_is_only_tested_after_idling_and_a_dead_one_is_replaced(
        db, monkeypatch):
    database = db.db
    if database.dialect != "postgresql":
        pytest.skip("SQLite connections do not go stale")
    engine = database._autocommit
    pings = []
    real_ping = engine.dialect.do_ping
    monkeypatch.setattr(engine.dialect, "do_ping",
                        lambda c: (pings.append(1), real_ping(c))[1])
    database.query("SELECT 1 AS x")
    database.query("SELECT 1 AS x")
    assert pings == []                                  # just used: not tested again

    def age(dbapi_connection, record, proxy):           # pretend it sat idle
        record.info["last_used"] -= core_db.PING_AFTER_IDLE_SECONDS + 1
    event.listen(engine, "checkout", age, insert=True)
    try:
        assert database.query("SELECT 1 AS x") == [{"x": 1}]
        assert len(pings) == 1                          # idle: tested first
        # the server drops it (what Neon does to idle connections)
        mine = database.query_one("SELECT pg_backend_pid() AS pid")["pid"]
        with database.engine.connect() as other:
            from sqlalchemy import text
            other.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": mine})
        # the next use notices and quietly gets a new connection
        assert database.query("SELECT 1 AS x") == [{"x": 1}]
        assert database.query_one("SELECT pg_backend_pid() AS pid")["pid"] != mine
    finally:
        event.remove(engine, "checkout", age)
