"""What the assistant may *propose* to change. It never changes anything.

Two tools, and neither call writes:

- ``propose_log``: the model names foods and amounts for a day. ``check``
  validates it and turns it into a proposal the chat panel shows as a card;
  only the user's tap on "Add" writes, through ``NutritionDB.add_entries``.
- ``propose_food``: the model fills in a new food (from a label the user typed,
  or an estimate it says is one). ``check_food`` validates it; the panel opens
  the ordinary food form with those values, and only the user's Save there
  writes, through ``NutritionDB.upsert_food``.

So a mistake by the model costs one tap on "Cancel", never a wrong entry or a
wrong food.

Kept apart from ``assistant.py`` on purpose: that file is the read-only
look-ups, and a test fails if a write ever appears in it.
"""
from __future__ import annotations

from datetime import date, timedelta

from . import clock
from .db import NutritionDB, _nocase, today_iso, variation_label
from .nutrients import NUTRIENT_KEYS, SODIUM_MG_PER_SALT_G

MAX_ITEMS = 12
MAX_GRAMS = 10_000.0
MAX_DAYS_BACK = 366
FOOD_VALUES = [k for k in NUTRIENT_KEYS if k != "sodium_mg"]   # sodium follows salt
PER_100G = {"type": "object",
            "description": "Nutrients per 100 g (or 100 ml). Alcohol in grams of "
                           "pure alcohol (ABV% x 0.789).",
            "properties": {k: {"type": "number"} for k in FOOD_VALUES}}

PROPOSE_LOG = {
    "name": "propose_log",
    "description": (
        "Propose foods to add to the food log. This saves NOTHING: the user is "
        "shown the list, can change the amounts, and adds it himself with one "
        "tap, or cancels. Call it when he asks you to log, add or plan food, or "
        "sends a photo of what he ate. Use food ids from search_foods; never "
        "invent an id. A food that is not in his library (a restaurant dish, "
        "say) goes in with a name and your estimated per_100g instead of a "
        "food_id: he then chooses whether it goes into his library or is logged "
        "just this once. If he gave no amount, use the food's portion_g when it "
        "has one, or your estimate from a photo, otherwise ask him. One call "
        "holds everything for one day."),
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
                          "properties": {
                              "food_id": {"type": "integer",
                                          "description": "A food in his library."},
                              "grams": {"type": "number"},
                              "name": {"type": "string",
                                       "description": "Only for a food that is not "
                                                      "in his library."},
                              "per_100g": {**PER_100G, "description": (
                                  "Only with name: your estimate per 100 g. "
                                  + PER_100G["description"])}},
                          "required": ["grams"]}},
        },
        "required": ["items"],
    },
}


def check(db: NutritionDB, arguments: dict) -> dict:
    """``{"proposal": {...}}`` for a call that can be shown to the user, or
    ``{"error": ...}`` with what is wrong, for the model to correct. The
    proposal: ``{"day", "planned", "items": [{"food_id", "name", "grams",
    "energy_kcal", "kcal_per_100"}], "energy_kcal"}``. An item for a food
    that is not in the library has ``food_id`` None and ``new``: the food's
    values as ``check_food`` gives them, always an estimate; the user decides
    what becomes of it (see ``apply``). Reads only."""
    value = arguments.get("day")
    if value in (None, "", "today"):
        day = today_iso()
    elif value == "yesterday":
        day = (clock.today() - timedelta(days=1)).isoformat()
    else:
        try:
            day = date.fromisoformat(str(value)).isoformat()
        except ValueError:
            return {"error": "day must be an ISO date like 2026-11-18, 'today' "
                             "or 'yesterday'"}
    span = (clock.today() - date.fromisoformat(day)).days
    if not -MAX_DAYS_BACK <= span <= MAX_DAYS_BACK:
        return {"error": "that day is more than a year away"}
    items = arguments.get("items")
    if not isinstance(items, list) or not items:
        return {"error": "items must be a list with at least one food"}
    if len(items) > MAX_ITEMS:
        return {"error": f"at most {MAX_ITEMS} foods per proposal"}
    wanted: list[tuple[int | dict, float]] = []
    for item in items:
        try:
            grams = float(item["grams"])
            if item.get("food_id") is not None:
                wanted.append((int(item["food_id"]), grams))
                continue
        except (KeyError, TypeError, ValueError):
            return {"error": "every item needs grams (number) and a food_id (integer) "
                             "from search_foods"}
        if not (item.get("name") and isinstance(item.get("per_100g"), dict)):
            return {"error": "every item needs a food_id from search_foods, or, for a "
                             "food that is not in his library, a name and per_100g"}
        new = check_food(db, {"name": item["name"], "estimate": True,
                              "per_100g": item["per_100g"]})
        if "error" in new:
            return {"error": f"{item['name']}: {new['error']}"}
        wanted.append((new["proposal"], grams))
    foods = db.get_foods([fid for fid, _ in wanted if not isinstance(fid, dict)])
    out = []
    for food_id, grams in wanted:
        food = food_id if isinstance(food_id, dict) else foods.get(food_id)
        if food is None or food.get("archived"):
            return {"error": f"there is no food with id {food_id} in the library; "
                             "look it up with search_foods"}
        label = food["name"] if food is food_id else variation_label(food)
        if not 0 < grams <= MAX_GRAMS:
            return {"error": f"grams for {label} must be above 0 "
                             f"and at most {MAX_GRAMS:.0f}"}
        per_100 = food.get("energy_kcal") or 0
        out.append({"food_id": None if food is food_id else food_id, "name": label,
                    "grams": round(grams, 1), "kcal_per_100": per_100,
                    "energy_kcal": round(per_100 * grams / 100),
                    **({"new": food} if food is food_id else {})})
    return {"proposal": {"day": day, "planned": bool(arguments.get("planned")),
                         "items": out,
                         "energy_kcal": sum(i["energy_kcal"] for i in out)}}


def once(food: dict) -> dict:
    """The food data for a new food logged just this once: kept out of the
    library, and marked as the estimate it is."""
    return {k: v for k, v in food.items()
            if k not in ("price", "price_grams", "serving_label")} | {
        "is_custom": 1, "is_estimate": 1}


def apply(db: NutritionDB, proposal: dict) -> list[int]:
    """Write a proposal the user accepted, with the amounts as he left them.
    Returns the new entry ids. A new food must have been decided on first:
    saved into the library (it then has a ``food_id``) or ``choice`` "once"."""
    rows = []
    for item in proposal["items"]:
        if item.get("food_id"):
            rows.append((item["food_id"], item["grams"]))
        elif item.get("choice") == "once":
            rows.append((once({**item["new"], "name": item["name"],
                               "serving_grams": item["grams"]}), item["grams"]))
        else:
            raise ValueError(f"{item['name']}: library or just this once?")
    return db.add_entries(proposal["day"], rows, planned=proposal["planned"])


# --- a new food ----------------------------------------------------------------
MAX_NAME = 120
MAX_KCAL = 900.0           # per 100 g: pure fat is about 900
MAX_SODIUM_MG = 40_000.0   # per 100 g: pure salt is about 39,300

PROPOSE_FOOD = {
    "name": "propose_food",
    "description": (
        "Propose a new food for his library. This saves NOTHING: he sees the "
        "values in the food form, checks or corrects them, and saves it himself. "
        "Call it when he asks you to add or create a food or product. Values are "
        "per 100 g (per 100 ml for a drink). When he gives a label, use exactly "
        "its numbers, converted to per 100 g if the label is per portion, and "
        "set estimate to false. Only when he has no label and asks you to "
        "estimate, give typical values for that kind of food and set estimate "
        "to true. First check with search_foods that it is not in his library "
        "already. Leave out what you do not know rather than guessing: it "
        "becomes 0 and he can fill it in."),
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "As it should be in the "
                     "library, in the language he uses for it (mostly Dutch)."},
            "brand": {"type": "string"},
            "estimate": {"type": "boolean",
                         "description": "true when the values are your estimate, "
                                        "false when they come from a label he gave."},
            "per_100g": PER_100G,
            "serving_grams": {"type": "number",
                              "description": "One portion in grams, if known."},
            "serving_label": {"type": "string",
                              "description": "What one portion is called: slice, "
                                             "bar, glass…"},
            "price": {"type": "number", "description": "Price paid in euros, if he "
                      "said; with price_grams."},
            "price_grams": {"type": "number",
                            "description": "How many grams that price is for."},
        },
        "required": ["name", "estimate", "per_100g"],
    },
}


def _number(value, what: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number") from None
    if number != number or number < 0:          # NaN or negative
        raise ValueError(f"{what} must be 0 or more")
    return number


def check_food(db: NutritionDB, arguments: dict, *, for_form: bool = False) -> dict:
    """``{"proposal": {...}}`` for a new food that can be shown to the user,
    or ``{"error": ...}`` for the model to correct. The proposal holds what
    the food form needs: ``name``, ``brand``, ``is_estimate`` (0/1),
    ``serving_grams``, ``serving_label``, ``price``, ``price_grams`` and
    every nutrient key per 100 g (sodium worked out from salt, or the other
    way round). Only impossible values are refused; the form itself warns
    about values that merely look odd. Reads only.

    ``for_form``: values read into a food form that is already open (a photo
    of a label, see ``labels.py``). The name may then be missing and may be
    one already in the library: the form holds the name, and may be editing
    that very food."""
    name = str(arguments.get("name") or "").strip()
    if not name and not for_form:
        return {"error": "the food needs a name"}
    if len(name) > MAX_NAME:
        return {"error": f"the name is longer than {MAX_NAME} characters"}
    estimate = arguments.get("estimate")
    if not isinstance(estimate, bool):
        return {"error": "say with estimate (true or false) whether the values are "
                         "your estimate or come from a label he gave"}
    given = arguments.get("per_100g")
    if not isinstance(given, dict) or not given:
        return {"error": "per_100g must hold the nutrients per 100 g"}
    unknown = sorted(set(given) - set(NUTRIENT_KEYS))
    if unknown:
        return {"error": f"unknown nutrients {unknown}; use {FOOD_VALUES}"}
    values: dict[str, float] = {}
    try:
        for key in NUTRIENT_KEYS:
            values[key] = _number(given.get(key, 0) or 0, key)
        serving = _number(arguments.get("serving_grams") or 100, "serving_grams")
        price = _number(arguments.get("price") or 0, "price")
        price_grams = _number(arguments.get("price_grams") or 0, "price_grams")
    except ValueError as problem:
        return {"error": str(problem)}
    if values["sodium_mg"] and not values["salt_g"]:
        values["salt_g"] = values["sodium_mg"] / SODIUM_MG_PER_SALT_G
    elif values["salt_g"] and not values["sodium_mg"]:
        values["sodium_mg"] = values["salt_g"] * SODIUM_MG_PER_SALT_G
    grams = [k for k in NUTRIENT_KEYS if k not in ("energy_kcal", "sodium_mg")]
    too_much = [k for k in grams if values[k] > 100]
    if too_much:
        return {"error": f"{too_much[0]} is more than 100 g per 100 g"}
    if values["energy_kcal"] > MAX_KCAL:
        return {"error": f"energy_kcal is more than {MAX_KCAL:.0f} per 100 g"}
    if values["sodium_mg"] > MAX_SODIUM_MG:
        return {"error": "sodium_mg is more than pure salt has"}
    parts = sum(values[k] for k in ("protein_g", "carbs_g", "fat_g", "fiber_g",
                                    "alcohol_g"))
    if parts > 102:
        return {"error": f"protein, carbs, fat, fibre and alcohol add up to {parts:g} g "
                         "per 100 g; values must be per 100 g"}
    if values["sugar_g"] > values["carbs_g"] + 0.5:
        return {"error": "sugar_g is more than carbs_g (sugar is part of the carbs)"}
    if values["saturated_g"] > values["fat_g"] + 0.5:
        return {"error": "saturated_g is more than fat_g (it is part of the fat)"}
    if not 0 < serving <= MAX_GRAMS:
        return {"error": f"serving_grams must be above 0 and at most {MAX_GRAMS:.0f}"}
    if price and not price_grams:
        return {"error": "give price_grams with the price: how many grams it is for"}
    brand = str(arguments.get("brand") or "").strip()[:MAX_NAME]
    same = [] if for_form else [
        f for f in db.foods(include_variations=True)
        if _nocase(name) in (_nocase(f["name"]), _nocase(variation_label(f)))
        and _nocase(brand) == _nocase(f["brand"] or "")]
    if same:
        return {"error": f"there is already a food called {variation_label(same[0])!r} "
                         f"(id {same[0]['id']}) in his library; use that one, or "
                         "propose a different name"}
    return {"proposal": {
        "name": name, "brand": brand, "is_estimate": int(estimate),
        "serving_grams": round(serving, 1),
        "serving_label": str(arguments.get("serving_label") or "").strip()[:40],
        "price": round(price, 2), "price_grams": round(price_grams, 1) if price else 0,
        **{k: round(v, 3) for k, v in values.items()}}}
