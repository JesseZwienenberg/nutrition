"""One-time upgrade of databases created before Alembic.

Before migrations existed, the app created its tables itself and patched older
files in place at every start. A database that last ran a *recent* version
already has the baseline schema; one that sat untouched for a long time may
miss later columns. This brings such a file up to the baseline (revision 0001)
so it can be stamped. It only ever applies to local SQLite files; every schema
change from here on is an Alembic migration (see CLAUDE.md).
"""
from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

# nutrient columns as they were at the baseline
_REAL0 = "REAL NOT NULL DEFAULT 0"

_FOOD_COLUMNS = {
    "image_path": "TEXT DEFAULT ''",
    "is_meal": "INTEGER DEFAULT 0",
    "verified": "INTEGER DEFAULT 0",
    "standalone": "INTEGER DEFAULT 1",
    "recipe_portions": "REAL DEFAULT 1",
    "is_estimate": "INTEGER DEFAULT 0",
    "is_custom": "INTEGER DEFAULT 0",
    "price": "REAL DEFAULT 0",
    "price_grams": "REAL DEFAULT 0",
    "stale": "INTEGER DEFAULT 0",
    "alcohol_g": _REAL0,
}


def bring_up_to_baseline(engine: Engine) -> None:
    if engine.dialect.name != "sqlite":
        return

    def columns(conn, table: str) -> set[str]:
        insp = inspect(conn)
        return {c["name"] for c in insp.get_columns(table)} if insp.has_table(table) else set()

    with engine.begin() as conn:
        # Tables added after the first release.
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        from nutrition.migrations import baseline
        existing = set(inspect(conn).get_table_names())
        ops = Operations(MigrationContext.configure(conn))
        for name, make_columns in baseline.TABLES:
            if name not in existing and name != "foods":
                ops.create_table(name, *make_columns("sqlite"))
                for index_name, cols in baseline.INDEXES.get(name, []):
                    ops.create_index(index_name, name, cols)

        foods = columns(conn, "foods")
        for name, ddl in _FOOD_COLUMNS.items():
            if name not in foods:
                conn.execute(text(f"ALTER TABLE foods ADD COLUMN {name} {ddl}"))
        if "group_id" not in foods:
            conn.execute(text("ALTER TABLE foods ADD COLUMN group_id "
                              "INTEGER REFERENCES products(id) ON DELETE SET NULL"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_foods_group ON foods(group_id)"))
        if "trans_g" in foods:
            # Trans fat was dropped as a tracked nutrient.
            conn.execute(text("ALTER TABLE foods DROP COLUMN trans_g"))
            conn.execute(text("DELETE FROM goals WHERE nutrient = 'trans_g'"))

        overrides = columns(conn, "log_entry_nutrients")
        if overrides and "alcohol_g" not in overrides:
            conn.execute(text(f"ALTER TABLE log_entry_nutrients ADD COLUMN alcohol_g {_REAL0}"))
        if overrides and "name" not in overrides:
            conn.execute(text("ALTER TABLE log_entry_nutrients ADD COLUMN name TEXT DEFAULT ''"))

        if "planned" not in columns(conn, "log_entries"):
            conn.execute(text("ALTER TABLE log_entries ADD COLUMN planned INTEGER NOT NULL DEFAULT 0"))

        # Goals moved from a single target+direction to five thresholds. One
        # can't be derived from the other, so old goals are dropped; the app
        # reseeds the defaults at startup.
        goals = columns(conn, "goals")
        if goals and "ideal" not in goals:
            conn.execute(text("DROP TABLE goals"))
            ops.create_table("goals", *dict(baseline.TABLES)["goals"]("sqlite"))
