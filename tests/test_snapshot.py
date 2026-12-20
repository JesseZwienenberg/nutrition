"""Golden snapshot of every read query in the data layer.

The scenario is built, every query method is called, and each result must
match ``tests/golden/snapshot.json``. That file was generated from the
original SQLite-only code, so it pins down behaviour across the move to
SQLAlchemy and across databases (SQLite and Postgres must give the same answer).

To keep the file small it holds a fingerprint (hash) per query rather than the
full result. When a query fails here, the message shows what it returns *now*;
to see what it returned before, run the same call on the previous commit.

Only regenerate it when behaviour is *meant* to change:
    set UPDATE_GOLDEN=1 && pytest tests/test_snapshot.py     (Windows)
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date, timedelta
from pathlib import Path

from nutrition.trends.data import TrendData
from tests.scenario import day

GOLDEN = Path(__file__).parent / "golden" / "snapshot.json"
VOLATILE = {"created_at"}          # wall-clock timestamps


def normalise(value, days):
    """JSON-friendly and stable: dates become T-<n>, floats are rounded, and
    flags are 0/1 whether the database returned a bool or an int."""
    if isinstance(value, dict):                  # keys can be dates too
        return {days.get(str(k), str(k)): normalise(v, days)
                for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
                if k not in VOLATILE}
    if isinstance(value, (set, frozenset)):
        return sorted(normalise(v, days) for v in value)
    if isinstance(value, (list, tuple)):
        return [normalise(v, days) for v in value]
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, str):
        return days.get(value, value)
    return value


def collect(db, ids) -> dict:
    e = ids["entries"]
    start, end = day(30), day(0)
    out: dict = {}
    out["goals"] = db.goals()
    foods = db.foods()                   # full rows are covered by get_food below
    out["foods_keys"] = sorted(foods[0])
    out["foods"] = [(f["id"], f["name"], f["group_name"], f["variant_count"], f["is_meal"],
                     f["is_estimate"], f["stale"], f["standalone"], f["serving_grams"],
                     f["price"], f["energy_kcal"]) for f in foods]
    out["foods_archived"] = [f["name"] for f in db.foods(include_archived=True)]
    for only in ("product", "meal", "estimate"):
        out[f"foods_{only}"] = [f["name"] for f in db.foods(only=only)]
    out["foods_variations"] = [(f["name"], f["group_name"], f["variant_count"])
                               for f in db.foods(include_variations=True)]
    out["get_food"] = {k: db.get_food(ids[k]) for k in
                       ("chicken", "wit", "meal_wrap", "meal_porridge", "custom", "lettuce")}
    out["get_food_missing"] = db.get_food(99999)
    out["product"] = db.get_product(ids["beer"])
    out["product_variations"] = [f["name"] for f in db.product_variations(ids["beer"])]
    out["meal_components"] = {k: db.meal_components(ids[k]) for k in ("meal_wrap", "meal_porridge")}
    out["meal_portion_breakdown"] = db.meal_portion_breakdown(ids["meal_porridge"])
    out["meal_component_pairs"] = db.meal_component_pairs()
    for n in range(9):
        if n in (1, 3, 4):               # full rows; entries_range covers every day
            out[f"entries_day_{n}"] = db.entries_for_day(day(n))
        out[f"totals_day_{n}"] = db.totals_for_day(day(n))
    out["entries_day_0_planned"] = db.entries_for_day(day(0), include_planned=True)
    out["entries_day_1_planned"] = db.entries_for_day(day(1), include_planned=True)
    # Newest day first, then the order logged. The scenario logs a whole day in
    # one second, where that order is undefined, so pin it by entry id here.
    rng = db.entries_for_range(start, end)
    out["entries_range_days"] = [r["day"] for r in rng]
    out["entries_range_keys"] = sorted(rng[0]) if rng else []
    out["entries_range"] = sorted(
        (r["day"], r["entry_id"], r["name"], r["group_name"], r["grams"], r["energy_kcal"],
         r["alcohol_g"], r["is_meal"], r["is_estimate"], r["is_custom"], r["customized"],
         r["nutrients_customized"]) for r in rng)
    out["entry_components"] = db.entry_components(e["d4_wrap_custom"])
    out["entry_components_none"] = db.entry_components(e["d7_wrap"])
    out["entry_nutrients"] = db.entry_nutrients(e["d4_wit"])
    out["entry_nutrients_none"] = db.entry_nutrients(e["d3_oats"])
    out["recent_log_days"] = db.recent_log_days(day(1), 4)
    out["first_log_day"] = db.first_log_day()
    out["daily_totals_range"] = db.daily_totals_range(start, end)
    out["daily_cost_range"] = db.daily_cost_range(start, end)
    out["product_cost_breakdown"] = db.product_cost_breakdown(start, end)
    out["popular_foods"] = [(f["name"], f["group_name"], f["log_count"])
                            for f in db.popular_foods(limit=4)]
    out["popular_foods_full_row"] = db.popular_foods(limit=1)
    out["food_consumption_grams"] = {k: db.food_consumption_grams(ids[k], start, end)
                                     for k in ("chicken", "oats", "lettuce", "meal_wrap")}
    out["food_log_stats"] = {k: db.food_log_stats(ids[k])
                             for k in ("chicken", "lettuce", "banana", "archived")}
    out["log_summary"] = db.log_summary(start, end)
    out["log_summary_narrow"] = db.log_summary(day(3), day(2))
    out["logging_streak"] = db.logging_streak()
    out["alcohol_streaks"] = db.alcohol_streaks(start, end)
    out["drinking_evenings"] = db.drinking_evenings()
    out["consumption_counts"] = db.consumption_counts(start, end)
    out["expanded_entries"] = [
        {"food": x["food"]["name"], "day": x["day"], "meal": x["meal"] and x["meal"]["name"],
         "grams": x["grams"], "kcal_per100": x["per100"]["energy_kcal"]}
        for x in db.expanded_entries(start, end)]
    out["product_nutrient_breakdown"] = db.product_nutrient_breakdown(start, end, "protein_g")
    out["expand_to_products"] = db.expand_to_products([
        {"food_id": ids["meal_wrap"], "grams": 240},
        {"food_id": ids["meal_wrap"], "grams": 260, "entry_id": e["d4_wrap_custom"]},
        {"food_id": ids["wit"], "grams": 330}])
    out["saved_plans"] = db.saved_plans()
    out["saved_plan"] = db.get_saved_plan(ids["plan_a"])
    items = db.saved_plan_items(ids["plan_a"])
    out["saved_plan_items"] = items
    out["saved_plan_item_components"] = [db.saved_plan_item_components(i["item_id"]) for i in items]
    out["saved_plan_item_nutrients"] = [db.saved_plan_item_nutrients(i["item_id"]) for i in items]
    out["saved_plan_top_kcal"] = db.saved_plan_top_kcal(ids["plan_a"], limit=2)

    td = TrendData.load(db)
    out["trends"] = {
        "first_day": td.first_day, "last_day": td.last_day, "grades": td.grades,
        "cost": td.cost, "cost_known": td.cost_known, "cost_est": td.cost_est,
        "unpriced_foods": td.unpriced_foods, "price_per_kcal": td.price_per_kcal,
        "kcal_series": td.series("energy_kcal", day(8), day(1)),
        "logged_days": td.logged_days(day(8), day(1)),
    }
    return out


def snapshot(db, ids) -> dict:
    today = date.today()
    days = {(today - timedelta(days=n)).isoformat(): f"T-{n}" for n in range(0, 400)}
    return json.loads(json.dumps(normalise(collect(db, ids), days)))


def _numbers_as_floats(value):
    """0 and 0.0 are the same answer (an empty SUM is 0 on SQLite, 0.0 on Postgres)."""
    if isinstance(value, dict):
        return {k: _numbers_as_floats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_numbers_as_floats(v) for v in value]
    return float(value) if isinstance(value, int) else value


def fingerprint(value) -> str:
    text = json.dumps(_numbers_as_floats(value), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def test_queries_match_the_golden_snapshot(seeded):
    db, ids = seeded
    got = snapshot(db, ids)
    prints = {k: fingerprint(v) for k, v in got.items()}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(prints, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert sorted(prints) == sorted(want)
    for key in want:
        assert prints[key] == want[key], (
            f"query result changed: {key} now returns {json.dumps(got[key])[:2000]}")


def test_snapshot_survives_a_restart(seeded, reopen):
    db, ids = seeded
    assert snapshot(reopen(), ids) == snapshot(db, ids)
