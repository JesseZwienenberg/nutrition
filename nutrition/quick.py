"""The quick-log page (/quick/): what its plain JSON routes hand out.

The page itself is a static file the phone keeps (nutrition/static/quick/,
with a service worker), so it opens at once, even offline, while the server
may still be starting. It asks for its data through ``GET /api/quick/foods``
and ``GET /api/quick/today`` (main.py), and keeps the last answer on the
phone. What you log there waits in a queue on the phone until the server
takes it with ``POST /api/quick/entries`` (``save_entries``), each add once.

Each answer costs a fixed number of queries, whatever the size of the
library or the log. No UI here.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError

from . import clock, settings
from .db import NutritionDB, clean_time, variation_label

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
            "icon": f.get("icon") or "",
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


# --- logging from the page --------------------------------------------------------
MAX_GRAMS = 10_000             # as today.MAX_ENTRY_GRAMS: more is a typing slip
MAX_ITEMS = 50                 # per request; the page sends the rest after
DAYS_BACK = 30                 # a queue older than this is not logged blindly
_CLIENT_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


def _added_at(value) -> str | None:
    """When the phone added it ("2026-12-02T07:05:00.000Z"), as a
    ``created_at`` (UTC 'YYYY-MM-DD HH:MM:SS'); None when it is not a time
    or lies in the future (a phone with a wrong clock)."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    moment = moment.astimezone(timezone.utc)
    if moment > datetime.now(timezone.utc) + timedelta(minutes=5):
        return None
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _check(item, foods: dict[int, dict]) -> tuple[dict | None, str]:
    """``(the item as add_entries_once wants it, "")`` or ``(None, why not)``."""
    if not isinstance(item, dict):
        return None, "not an entry"
    try:
        food_id = int(item.get("food_id"))
        grams = round(float(item.get("grams")), 1)
    except (TypeError, ValueError):
        return None, "no food or amount"
    if not 0 < grams <= MAX_GRAMS:
        return None, "the amount must be above 0 g and at most 10 kg"
    food = foods.get(food_id)
    if not food or food["archived"]:
        return None, "this food is no longer in your library"
    try:
        day = date.fromisoformat(str(item.get("day")))
    except ValueError:
        return None, "no day"
    today = clock.today()
    if not today - timedelta(days=DAYS_BACK) <= day <= today + timedelta(days=1):
        return None, f"{day.isoformat()} is too far from today to log from here"
    try:
        eaten_at = clean_time(item.get("eaten_at"))
    except ValueError:
        eaten_at = None
    return {"client_id": item["client_id"], "day": day.isoformat(), "food_id": food_id,
            "grams": grams, "eaten_at": eaten_at,
            "created_at": _added_at(item.get("added_at"))}, ""


def save_entries(db: NutritionDB, items: list, day: str | None = None) -> dict:
    """Log what the page queued: ``{"results": [{"client_id", "saved": True,
    "entry_id"} or {"client_id", "saved": False, "reason"}], "today":
    today_payload(day)}``. An item sent before (its ``client_id`` is in the
    log) counts as saved and is not logged again. Only the first
    ``MAX_ITEMS`` are handled; the page sends the rest next time.

    One transaction, so the answer is all or nothing. When the same add
    arrives twice at once (the phone tried again while the first request was
    still on its way), the unique index stops the second; that request then
    runs once more and finds it logged."""
    items = [i for i in (items if isinstance(items, list) else [])[:MAX_ITEMS]
             if isinstance(i, dict) and _CLIENT_ID.fullmatch(str(i.get("client_id", "")))]
    for attempt in range(2):
        try:
            with db.db.transaction():
                return _save(db, items, day)
        except IntegrityError:
            if attempt:
                raise
    raise AssertionError("unreachable")


def _save(db: NutritionDB, items: list[dict], day: str | None) -> dict:
    apply_settings(db)
    ids = []
    for item in items:
        try:
            ids.append(int(item.get("food_id")))
        except (TypeError, ValueError):
            pass
    foods = db.get_foods(ids)
    results, good = [], []
    for item in items:
        checked, why = _check(item, foods)
        if checked:
            good.append(checked)
        else:
            results.append({"client_id": item["client_id"], "saved": False, "reason": why})
    logged = db.add_entries_once(good)
    results += [{"client_id": g["client_id"], "saved": True,
                 "entry_id": logged[g["client_id"]]} for g in good]
    return {"results": results, "today": today_payload(db, day)}
