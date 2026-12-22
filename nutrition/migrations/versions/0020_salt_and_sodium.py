"""Salt and sodium as one value (1 g salt = 400 mg sodium) in what is already
saved. No tables change; this fixes values once.

- Only one of the two filled in: the other is worked out from it.
- Both, and apart by no more than rounding: sodium becomes salt x 400.
- Both, and further apart: left alone. Jesse settles those himself on the
  Foods page (``db.salt_to_check``).
- One entry's or plan item's own nutrients: sodium follows salt, because salt
  was the only box he could type in there (sodium kept the food's old value).
- Meals made with a food that changed: their salt and sodium are the sum of
  their ingredients again.

What every changed row had is kept in ``settings`` under ``KEPT``, and a
downgrade puts it back.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-22
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

KEPT = "salt_sodium_before_0020"
MG = 400                                  # frozen: sodium (mg) in 1 g of salt
IDS = {"foods": "id", "log_entry_nutrients": "entry_id",
       "saved_plan_item_nutrients": "item_id"}


def _one_value(salt: float, sodium: float) -> tuple[float, float]:
    return (salt, salt * MG) if salt > 0 else (sodium / MG, sodium)


def _far_apart(salt: float, sodium: float) -> bool:
    return (salt > 0 and sodium > 0 and abs(sodium - salt * MG)
            > max(10.0, 0.05 * max(salt * MG, sodium)))


def _write(conn, table: str, rows: list[dict]) -> None:
    if rows:
        conn.execute(sa.text(f"UPDATE {table} SET salt_g = :salt, sodium_mg = :sodium "
                             f"WHERE {IDS[table]} = :id"), rows)


def upgrade() -> None:
    conn = op.get_bind()

    def read(sql: str) -> list[dict]:
        return [dict(r) for r in conn.execute(sa.text(sql)).mappings()]

    foods = {r["id"]: r for r in read("SELECT id, is_meal, salt_g, sodium_mg FROM foods")}
    kept: dict[str, list] = {}

    def change(table: str, row: dict, new: tuple[float, float], out: list) -> None:
        old = (row["salt_g"], row["sodium_mg"])
        if any(abs(a - b) > 1e-9 * max(1.0, abs(a)) for a, b in zip(old, new)):
            kept.setdefault(table, []).append([row["id"], *old])
            out.append({"id": row["id"], "salt": new[0], "sodium": new[1]})

    # the overrides first: they are read against the foods as they were
    for table, items in (("log_entry_nutrients", "log_entries"),
                         ("saved_plan_item_nutrients", "saved_plan_items")):
        out: list[dict] = []
        for r in read(f"SELECT n.{IDS[table]} AS id, i.food_id, n.salt_g, n.sodium_mg "
                      f"FROM {table} n JOIN {items} i ON i.id = n.{IDS[table]}"):
            emptied = r["salt_g"] <= 0 and foods[r["food_id"]]["salt_g"] > 0
            change(table, r, (0.0, 0.0) if emptied
                   else _one_value(r["salt_g"], r["sodium_mg"]), out)
        _write(conn, table, out)

    out = []
    for f in foods.values():
        if not f["is_meal"] and not _far_apart(f["salt_g"], f["sodium_mg"]):
            change("foods", f, _one_value(f["salt_g"], f["sodium_mg"]), out)
    changed = {r["id"]: r for r in out}

    recipes: dict[int, list[dict]] = {}
    for c in read("SELECT meal_id, food_id, grams FROM meal_components ORDER BY id"):
        recipes.setdefault(c["meal_id"], []).append(c)
    for meal_id, parts in recipes.items():
        grams = sum(p["grams"] for p in parts)
        if not foods[meal_id]["is_meal"] or grams <= 0 or not any(
                p["food_id"] in changed for p in parts):
            continue
        salt = sodium = 0.0
        for p in parts:
            new = changed.get(p["food_id"])
            food = foods[p["food_id"]]
            salt += (new["salt"] if new else food["salt_g"]) * p["grams"] / grams
            sodium += (new["sodium"] if new else food["sodium_mg"]) * p["grams"] / grams
        change("foods", foods[meal_id], (salt, sodium), out)
    _write(conn, "foods", out)

    if kept:
        conn.execute(sa.text("DELETE FROM settings WHERE key = :k"), {"k": KEPT})
        conn.execute(sa.text("INSERT INTO settings(key, value) VALUES(:k, :v)"),
                     {"k": KEPT, "v": json.dumps(kept)})


def downgrade() -> None:
    conn = op.get_bind()
    value = conn.execute(sa.text("SELECT value FROM settings WHERE key = :k"),
                         {"k": KEPT}).scalar()
    for table, rows in json.loads(value or "{}").items():
        _write(conn, table, [{"id": i, "salt": s, "sodium": n} for i, s, n in rows])
    conn.execute(sa.text("DELETE FROM settings WHERE key = :k"), {"k": KEPT})
