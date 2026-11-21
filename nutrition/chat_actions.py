"""What the assistant may *propose* to change. It never changes anything.

One tool, ``propose_log``: the model names foods and amounts for a day. That
call writes nothing. ``check`` validates it and turns it into a proposal the
chat panel shows as a card; only the user's tap on "Add" writes, through
``NutritionDB.add_entries``. So a mistake by the model costs one tap on
"Cancel", never a wrong entry.

Kept apart from ``assistant.py`` on purpose: that file is the read-only
look-ups, and a test fails if a write ever appears in it.
"""
from __future__ import annotations

from datetime import date, timedelta

from .db import NutritionDB, today_iso, variation_label

MAX_ITEMS = 12
MAX_GRAMS = 10_000.0
MAX_DAYS_BACK = 366

PROPOSE_LOG = {
    "name": "propose_log",
    "description": (
        "Propose foods to add to the food log. This saves NOTHING: the user is "
        "shown the list and adds it himself with one tap, or cancels. Call it "
        "when he asks you to log, add or plan food. Use food ids from "
        "search_foods; never invent an id. If he gave no amount, use the food's "
        "portion_g when it has one, otherwise ask him. One call holds everything "
        "for one day."),
    "input_schema": {
        "type": "object",
        "properties": {
            "day": {"type": "string",
                    "description": "ISO date (YYYY-MM-DD), 'today' or 'yesterday'. "
                                   "Default: today."},
            "planned": {"type": "boolean",
                        "description": "true to add them as planned (not eaten yet)."},
            "items": {
                "type": "array", "minItems": 1, "maxItems": MAX_ITEMS,
                "items": {"type": "object",
                          "properties": {"food_id": {"type": "integer"},
                                         "grams": {"type": "number"}},
                          "required": ["food_id", "grams"]}},
        },
        "required": ["items"],
    },
}


def check(db: NutritionDB, arguments: dict) -> dict:
    """``{"proposal": {...}}`` for a call that can be shown to the user, or
    ``{"error": ...}`` with what is wrong, for the model to correct. The
    proposal: ``{"day", "planned", "items": [{"food_id", "name", "grams",
    "energy_kcal"}], "energy_kcal"}``. Reads only."""
    value = arguments.get("day")
    if value in (None, "", "today"):
        day = today_iso()
    elif value == "yesterday":
        day = (date.today() - timedelta(days=1)).isoformat()
    else:
        try:
            day = date.fromisoformat(str(value)).isoformat()
        except ValueError:
            return {"error": "day must be an ISO date like 2026-11-18, 'today' "
                             "or 'yesterday'"}
    span = (date.today() - date.fromisoformat(day)).days
    if not -MAX_DAYS_BACK <= span <= MAX_DAYS_BACK:
        return {"error": "that day is more than a year away"}
    items = arguments.get("items")
    if not isinstance(items, list) or not items:
        return {"error": "items must be a list with at least one food"}
    if len(items) > MAX_ITEMS:
        return {"error": f"at most {MAX_ITEMS} foods per proposal"}
    wanted: list[tuple[int, float]] = []
    for item in items:
        try:
            wanted.append((int(item["food_id"]), float(item["grams"])))
        except (KeyError, TypeError, ValueError):
            return {"error": "every item needs a food_id (integer) and grams (number)"}
    foods = db.get_foods([fid for fid, _ in wanted])
    out = []
    for food_id, grams in wanted:
        food = foods.get(food_id)
        if food is None or food.get("archived"):
            return {"error": f"there is no food with id {food_id} in the library; "
                             "look it up with search_foods"}
        if not 0 < grams <= MAX_GRAMS:
            return {"error": f"grams for {variation_label(food)} must be above 0 "
                             f"and at most {MAX_GRAMS:.0f}"}
        out.append({"food_id": food_id, "name": variation_label(food),
                    "grams": round(grams, 1),
                    "energy_kcal": round((food.get("energy_kcal") or 0) * grams / 100)})
    return {"proposal": {"day": day, "planned": bool(arguments.get("planned")),
                         "items": out,
                         "energy_kcal": sum(i["energy_kcal"] for i in out)}}


def apply(db: NutritionDB, proposal: dict) -> list[int]:
    """Write a proposal the user accepted. Returns the new entry ids."""
    return db.add_entries(proposal["day"],
                          [(i["food_id"], i["grams"]) for i in proposal["items"]],
                          planned=proposal["planned"])
