"""Read-only tools for a future assistant ("why was Tuesday a 3?").

There is no chat and no API key here. This is the layer a language model
would call: a handful of functions that answer questions about the log with
plain JSON-ready data, a description of each (``TOOLS``, in the JSON-schema
shape that tool-calling APIs expect), and one entry point, ``call``.

Rules this layer keeps:
- Nothing here writes. A tool that changes data does not belong in this file.
- Every tool asks the database a fixed number of questions.
- Results are small: rounded numbers, capped lists, no photos.
- Bad input never raises; ``call`` returns ``{"error": ...}`` so a model can
  correct itself.
"""
from __future__ import annotations

import statistics
from datetime import date, timedelta

from . import clock, foodsearch, planner
from .db import NutritionDB, today_iso, variation_label
from .nutrients import BY_KEY, NUTRIENT_KEYS, THRESHOLDS, goal_unit_label

MAX_RANGE_DAYS = 400
MAX_ROWS = 50
_CORE = ("energy_kcal", "protein_g", "carbs_g", "fat_g")


class ToolError(ValueError):
    """Input a tool cannot work with; the message is meant for the caller."""


def _day(value, name: str = "day") -> str:
    if value in (None, "", "today"):
        return today_iso()
    if value == "yesterday":
        return (clock.today() - timedelta(days=1)).isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ToolError(f"{name} must be an ISO date like 2026-11-18, "
                        "'today' or 'yesterday'") from None


def _range(start, end) -> tuple[str, str]:
    s, e = _day(start, "start"), _day(end, "end")
    if s > e:
        raise ToolError("start is after end")
    if (date.fromisoformat(e) - date.fromisoformat(s)).days >= MAX_RANGE_DAYS:
        raise ToolError(f"at most {MAX_RANGE_DAYS} days per question")
    return s, e


def _nutrient(key) -> str:
    if key not in BY_KEY:
        raise ToolError(f"unknown nutrient {key!r}; one of: {', '.join(NUTRIENT_KEYS)}")
    return key


def _limit(value, default: int) -> int:
    try:
        return max(1, min(MAX_ROWS, int(value if value is not None else default)))
    except (TypeError, ValueError):
        raise ToolError("limit must be a whole number") from None


def _round(value) -> float:
    return round(float(value or 0), 1)


def _nutrients(row: dict, keys=NUTRIENT_KEYS) -> dict:
    return {k: _round(row.get(k)) for k in keys}


def _grade(totals: dict, goals: dict) -> dict | None:
    grade = planner.day_grade(totals, goals)
    if grade is None:
        return None
    return {"score": round(grade.score, 1),
            "points_lost": [{"nutrient": label, "points": round(points, 1)}
                            for label, points in grade.losses]}


# --- the tools ---------------------------------------------------------------
def list_nutrients(db: NutritionDB) -> dict:
    """What is tracked, with units and which side of the goal matters."""
    return {"nutrients": [{"key": n.key, "label": n.label, "unit": n.unit,
                           "aim": {"max": "stay under", "min": "reach at least",
                                   "target": "land near"}[n.goal_dir]}
                          for n in BY_KEY.values()]}


def get_goals(db: NutritionDB) -> dict:
    """The five thresholds of every goal that is switched on. A goal can be
    set relative to the day's energy ("set_as"); its thresholds then scale
    with each day's calories, and the ones given here are for a day at
    "at_kcal"."""
    out = []
    for key, g in db.goals().items():
        if not g.get("enabled") or key not in BY_KEY:
            continue
        row = {"nutrient": key, "label": BY_KEY[key].label, "unit": BY_KEY[key].unit,
               **{k: g[k] for k in THRESHOLDS}}
        if g.get("unit", "g") != "g":
            row.update({k: _round(g[k]) for k in THRESHOLDS},
                       set_as={k: g["stored"][k] for k in THRESHOLDS},
                       set_in=goal_unit_label(key, g["unit"]), at_kcal=_round(g["at_kcal"]))
        out.append(row)
    return {"goals": out, "grade_formula": planner.formula()}


def search_foods(db: NutritionDB, query: str = "", limit=None) -> dict:
    """Foods in the library whose name contains every word of ``query``."""
    foods = db.foods(include_variations=True)
    matches, total = foodsearch.rank(foods, query, limit=_limit(limit, 10))
    return {"matches_in_total": total, "foods": [
        {"food_id": f["id"], "name": variation_label(f),
         "kind": "meal" if f["is_meal"] else "food",
         # The column is serving_grams: one portion, what the + button adds.
         "portion_g": (_round(f["serving_grams"]) if f.get("serving_grams")
                       else None),
         "per_100g": _nutrients(f)} for f in matches]}


def day_summary(db: NutritionDB, day=None) -> dict:
    """One day: totals, grade with where the points went, and every entry."""
    d = _day(day)
    totals = db.totals_for_day(d)
    rows = db.entries_for_day(d, include_planned=True)
    actual = [r for r in rows if not r["planned"]]
    return {"day": d, "is_today": d == today_iso(),
            "not_fully_logged": db.is_day_partial(d),
            "kind_of_day": db.day_kind(d),      # his own label, or null
            "totals": _nutrients(totals),
            "grade": _grade(totals, db.goals()) if actual else None,
            "entries": [{"food_id": r["food_id"], "name": variation_label(r),
                         "grams": _round(r["grams"]),
                         "eaten_at": r.get("eaten_at"),   # "HH:MM" or null (unknown)
                         **_nutrients(r, _CORE)}
                        for r in actual],
            "planned": [{"food_id": r["food_id"], "name": variation_label(r),
                         "grams": _round(r["grams"])} for r in rows if r["planned"]]}


def period_summary(db: NutritionDB, start=None, end=None) -> dict:
    """Averages per fully logged day over a range, the grade of each day, and
    the best and worst day."""
    s, e = _range(start, end)
    rows = db.daily_totals_range(s, e)
    if not rows:
        return {"start": s, "end": e, "logged_days": 0}
    goals = db.goals()
    grades = {}
    for r in rows:
        g = planner.day_grade(r, goals)
        if g is not None:
            grades[r["day"]] = round(g.score, 1)
    n = len(rows)
    out = {"start": s, "end": e, "logged_days": n,
           "average_per_day": {k: _round(sum(r[k] or 0 for r in rows) / n)
                               for k in NUTRIENT_KEYS},
           "grades": grades}
    if grades:
        out["average_grade"] = round(sum(grades.values()) / len(grades), 1)
        out["best_day"] = max(grades, key=grades.get)
        out["worst_day"] = min(grades, key=grades.get)
    return out


def daily_values(db: NutritionDB, nutrient: str, start=None, end=None) -> dict:
    """One nutrient, day by day (fully logged days only)."""
    key = _nutrient(nutrient)
    s, e = _range(start, end)
    return {"nutrient": key, "unit": BY_KEY[key].unit,
            "values": {r["day"]: _round(r[key])
                       for r in db.daily_totals_range(s, e)}}


_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
             "Sunday")


def weekday_averages(db: NutritionDB, nutrient: str, start=None, end=None) -> dict:
    """One nutrient per day of the week: mean, median and number of fully
    logged days for each weekday in a range, plus the overall mean. Use this
    for any "which weekdays" question instead of averaging daily values
    yourself."""
    key = _nutrient(nutrient)
    s, e = _range(start, end)
    groups: dict[int, list[float]] = {i: [] for i in range(7)}
    for r in db.daily_totals_range(s, e):
        groups[date.fromisoformat(r["day"]).weekday()].append(r[key] or 0.0)
    everything = [v for values in groups.values() for v in values]
    return {"nutrient": key, "unit": BY_KEY[key].unit, "start": s, "end": e,
            "days": len(everything),
            "overall_mean": _round(sum(everything) / len(everything)) if everything else None,
            "weekdays": [{"weekday": _WEEKDAYS[i], "days": len(values),
                          "mean": _round(sum(values) / len(values)) if values else None,
                          "median": _round(statistics.median(values)) if values else None}
                         for i, values in groups.items()]}


def top_contributors(db: NutritionDB, nutrient: str, start=None, end=None,
                     limit=None) -> dict:
    """Which foods supplied the most of a nutrient in a range, meals split
    into their ingredients."""
    key = _nutrient(nutrient)
    s, e = _range(start, end)
    amounts = db.product_nutrient_breakdown(s, e, key)
    total = sum(amounts.values())
    top = sorted(amounts.items(), key=lambda kv: (-kv[1], kv[0]))[:_limit(limit, 10)]
    foods = db.get_foods([fid for fid, _ in top])
    return {"nutrient": key, "unit": BY_KEY[key].unit, "start": s, "end": e,
            "total": _round(total),
            "foods": [{"food_id": fid,
                       "name": variation_label(foods[fid]) if fid in foods else "?",
                       "amount": _round(amount),
                       "share_pct": round(100 * amount / total) if total else 0}
                      for fid, amount in top if amount > 0]}


def weight_log(db: NutritionDB, start=None, end=None) -> dict:
    """Weigh-ins in a range, oldest first."""
    s, e = _range(start, end)
    return {"weigh_ins": [{"day": w["day"], "kg": round(w["weight_kg"], 1)}
                          for w in db.weights(s, e)][-MAX_ROWS:]}


# --- descriptions, in the shape tool-calling APIs take -------------------------
_DAY = {"type": "string",
        "description": "ISO date (YYYY-MM-DD), 'today' or 'yesterday'. "
                       "Default: today."}
_NUTRIENT = {"type": "string", "enum": list(NUTRIENT_KEYS)}
_LIMIT = {"type": "integer", "minimum": 1, "maximum": MAX_ROWS}


def _tool(fn, properties: dict, required: tuple = ()) -> dict:
    return {"name": fn.__name__, "description": " ".join(fn.__doc__.split()),
            "input_schema": {"type": "object", "properties": properties,
                             "required": list(required)}}


_FUNCTIONS = {f.__name__: f for f in (
    list_nutrients, get_goals, search_foods, day_summary, period_summary,
    daily_values, weekday_averages, top_contributors, weight_log)}

TOOLS = [
    _tool(list_nutrients, {}),
    _tool(get_goals, {}),
    _tool(search_foods, {"query": {"type": "string"}, "limit": _LIMIT}),
    _tool(day_summary, {"day": _DAY}),
    _tool(period_summary, {"start": _DAY, "end": _DAY}),
    _tool(daily_values, {"nutrient": _NUTRIENT, "start": _DAY, "end": _DAY},
          ("nutrient",)),
    _tool(weekday_averages, {"nutrient": _NUTRIENT, "start": _DAY, "end": _DAY},
          ("nutrient",)),
    _tool(top_contributors, {"nutrient": _NUTRIENT, "start": _DAY, "end": _DAY,
                             "limit": _LIMIT}, ("nutrient",)),
    _tool(weight_log, {"start": _DAY, "end": _DAY}),
]


def call(db: NutritionDB, name: str, arguments: dict | None = None) -> dict:
    """Run one tool by name. Never raises for bad input: unknown tools,
    unknown arguments and bad values come back as ``{"error": ...}``."""
    fn = _FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"unknown tool {name!r}; one of: {', '.join(_FUNCTIONS)}"}
    arguments = dict(arguments or {})
    allowed = next(t for t in TOOLS if t["name"] == name)["input_schema"]
    unknown = set(arguments) - set(allowed["properties"])
    if unknown:
        return {"error": f"unknown argument(s) for {name}: {', '.join(sorted(unknown))}"}
    missing = [k for k in allowed["required"] if k not in arguments]
    if missing:
        return {"error": f"{name} needs: {', '.join(missing)}"}
    try:
        return fn(db, **arguments)
    except ToolError as problem:
        return {"error": str(problem)}
