"""The quick-log page (/quick/): what its plain JSON routes hand out.

The page itself is a static file the phone keeps (nutrition/static/quick/,
with a service worker), so it opens at once, even offline, while the server
may still be starting. It asks for its data with the two functions below,
through ``GET /api/quick/foods`` and ``GET /api/quick/today`` (main.py),
and keeps the last answer on the phone.

Each answer costs a fixed number of queries, whatever the size of the
library or the log. No UI here.
"""
from __future__ import annotations

from datetime import date

from . import clock, settings
from .db import NutritionDB, variation_label

RECENT = 18                    # tiles shown before anything is typed
MACROS = ("protein_g", "carbs_g", "fat_g")


def _photo(image_path: str | None) -> str:
    """The address of a food's photo, as ``ui.image_src`` gives it."""
    if not image_path:
        return ""
    return image_path if image_path.startswith("http") else f"/food-images/{image_path}"


def _round(value, digits: int = 2) -> float:
    return round(float(value or 0), digits)


def apply_settings(db: NutritionDB) -> dict:
    """The settings a page applies (only the day's end matters here)."""
    chosen = settings.get_all(db)
    clock.set_day_end(chosen["day_end"])
    return chosen


def foods_payload(db: NutritionDB) -> dict:
    """Everything the page needs to offer foods: every food in the library
    (each variation of a product on its own, named "Product - Variation"),
    its values per 100 g and portion, the amount you had last time, and the
    foods you logged lately, best first. Plus the two settings the page
    follows: when the day ends, and light or dark."""
    chosen = apply_settings(db)
    rows = db.foods(include_variations=True)
    last = db.last_grams_by_food()
    recent = db.recent_foods(limit=RECENT)
    foods = []
    for f in rows:
        foods.append({
            "id": f["id"],
            "name": variation_label(f),
            "kcal": _round(f["energy_kcal"], 1),
            **{k: _round(f[k]) for k in MACROS},
            "serving": _round(f["serving_grams"] or 100, 1) or 100,
            "portion": f["serving_label"] or "",
            "meal": int(f["is_meal"] or 0),
            "photo": _photo(f["image_path"]),
            "last": last.get(f["id"]),
        })
    return {
        "day_end": chosen["day_end"],
        "theme": chosen["theme"],
        "today": clock.today_iso(),
        # what you logged lately, as the add sheet offers it: the variation
        # you had last, at the amount you had then
        "recent": [{"id": f["id"], "grams": f["last_grams"]} for f in recent],
        "foods": foods,
    }


def valid_day(value: str | None) -> str:
    """``value`` when it is a date, else today."""
    try:
        return date.fromisoformat(value or "").isoformat()
    except ValueError:
        return clock.today_iso()


def today_payload(db: NutritionDB, day: str | None = None) -> dict:
    """What was eaten on ``day`` (default today): the entries, oldest first,
    with their calories, the day's totals and the calorie goal. Planned
    entries are not eaten yet and are left out, as everywhere."""
    apply_settings(db)
    day = valid_day(day)
    entries = db.entries_for_day(day)
    goal = db.goals().get("energy_kcal") or {}
    totals = {k: sum(e[k] or 0 for e in entries) for k in ("energy_kcal", *MACROS)}
    return {
        "day": day,
        "entries": [{
            "id": e["entry_id"], "food_id": e["base_id"],
            "name": (f'{e["group_name"]} - {e["name"]}' if e["group_name"]
                     else e["name"]),
            "grams": _round(e["grams"], 1), "kcal": _round(e["energy_kcal"], 1),
            "eaten_at": e["eaten_at"]} for e in entries],
        "kcal": _round(totals["energy_kcal"], 1),
        **{k: _round(totals[k], 1) for k in MACROS},
        "goal_kcal": _round(goal.get("ideal"), 0) if goal.get("enabled") else None,
    }
