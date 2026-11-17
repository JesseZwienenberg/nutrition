"""Alembic owns the schema: a fresh database must match ``schema.py``, and a
database from before migrations must be adopted with its data intact."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from nutrition import schema
from nutrition.core import config
from nutrition.core import db as core_db

LEGACY_SCHEMA = (Path(__file__).parent / "fixtures" / "legacy_schema.sql").read_text(encoding="utf-8")


def schema_diff(engine) -> list:
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        return compare_metadata(ctx, schema.metadata)


def head() -> str:
    return ScriptDirectory.from_config(core_db.alembic_config()).get_current_head()


def version(engine) -> str:
    with engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def test_fresh_database_matches_the_schema(db):
    assert schema_diff(db.db.engine) == []
    assert version(db.db.engine) == head()


def test_upgrade_is_idempotent(db):
    core_db.upgrade(db.db.engine)
    core_db.upgrade(db.db.engine)
    assert schema_diff(db.db.engine) == []


def test_downgrade_and_back(db):
    cfg = core_db.alembic_config(db.db.engine)
    command.downgrade(cfg, "base")
    assert set(inspect(db.db.engine).get_table_names()) <= {"alembic_version"}
    command.upgrade(cfg, "head")
    assert schema_diff(db.db.engine) == []


def test_foreign_keys_are_enforced(db):
    """Deleting a food removes its log entries on both databases."""
    fid = db.upsert_food({"name": "Temp"})
    db.add_entry("2026-01-01", fid, 100)
    db.db.execute("DELETE FROM foods WHERE id = ?", (fid,))
    assert db.entries_for_day("2026-01-01") == []


# --- databases from before Alembic (always local SQLite files) ----------------
def _legacy_file(data_dir, script: str = "") -> Path:
    path = config.db_path("nutrition")
    conn = sqlite3.connect(path)
    conn.executescript(LEGACY_SCHEMA)
    conn.executescript("""
        INSERT INTO foods(name, energy_kcal, image_path) VALUES ('Legacy food', 123, 'old.jpg');
        INSERT INTO log_entries(day, food_id, grams) VALUES ('2026-01-02', 1, 250);
        INSERT INTO goals(nutrient, enabled, ideal) VALUES ('energy_kcal', 1, 1999);
    """ + script)
    conn.commit()
    conn.close()
    return path


def test_database_from_before_alembic_is_adopted_with_its_data(data_dir, reopen):
    if "postgres" in str(config.database_url()):
        return                                    # legacy files only exist as SQLite
    _legacy_file(data_dir)
    db = reopen()
    assert version(db.db.engine) == head()
    assert [f["name"] for f in db.foods()] == ["Legacy food"]            # not reseeded
    assert db.get_food(1)["image_path"] == "old.jpg"
    assert db.totals_for_day("2026-01-02")["energy_kcal"] == 123 * 2.5
    assert db.goals()["energy_kcal"]["ideal"] == 1999
    assert "food_photos" in inspect(db.db.engine).get_table_names()      # later migrations ran
    db.add_entry("2026-01-03", 1, 100)                                   # and it is writable
    assert reopen().log_summary("2026-01-01", "2026-01-31") == {"entries": 2, "days": 2}


def test_older_legacy_database_is_completed_first(data_dir, reopen):
    """A file that last ran a much older version misses later columns/tables."""
    if "postgres" in str(config.database_url()):
        return
    _legacy_file(data_dir, """
        DROP INDEX idx_foods_group;
        ALTER TABLE foods DROP COLUMN group_id;
        ALTER TABLE foods DROP COLUMN alcohol_g;
        ALTER TABLE foods DROP COLUMN stale;
        ALTER TABLE foods ADD COLUMN trans_g REAL NOT NULL DEFAULT 0;
        ALTER TABLE log_entries DROP COLUMN planned;
        ALTER TABLE log_entry_nutrients DROP COLUMN name;
        DROP TABLE products;
        DROP TABLE saved_plan_item_nutrients;
        DROP TABLE goals;
        CREATE TABLE goals (nutrient TEXT PRIMARY KEY, target REAL, direction TEXT);
        INSERT INTO goals VALUES ('energy_kcal', 2000, 'target');
    """)
    db = reopen()
    food = db.get_food(1)
    assert food["name"] == "Legacy food" and food["alcohol_g"] == 0 and food["group_id"] is None
    assert "trans_g" not in food
    assert db.goals()["energy_kcal"]["ideal"] == 2000                    # reseeded defaults
    assert db.entries_for_day("2026-01-02")[0]["planned"] == 0
    gid = db.create_product("Group", 1)                                  # products table works
    assert db.get_food(1)["group_name"] == "Group" and db.get_product(gid)
    pid = db.save_plan("p", [{"food_id": 1, "grams": 10, "nutrients": {"energy_kcal": 5}}], None)
    assert db.saved_plan_item_nutrients(db.saved_plan_items(pid)[0]["item_id"])["energy_kcal"] == 5
