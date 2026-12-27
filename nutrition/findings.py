"""What the app has worked out about the watch next to the food, in one
place and as plain data: for the chat's look-up (assistant.watch_patterns)
and for the Pattern of the day (cards.py). Uses the database (seven queries);
no UI.

Each group is the same comparison a page shows, from the same code:
``nightafter`` (Activities: the night after a sport, training close to bed),
``foodsleep`` (Sleep: a late last bite, the day after a short night) and
``trainingfood`` (Activities: eating back, a rest day after training, fuel
before a session). A measure says "too_early" until both sides have
``experiments.MIN_DAYS``, and "clear" only when its 95% interval leaves zero
out. Links in one person's days, never causes.
"""
from __future__ import annotations

from datetime import date, timedelta

from . import activities, foodsleep, garmin_sync, nightafter, trainingfood
from .db import NutritionDB
from .nutrients import STANDARD_GLASS_G


def _number(key: str, value: float | None):
    """A measure's number for a reader: sleep in minutes, a rating with a
    decimal, the rest whole."""
    if value is None:
        return None
    if key == "sleep_s":
        return round(value / 60)
    return round(value, 1) if key in nightafter.ONE_DECIMAL else round(value)


def _name(c: nightafter.Compared) -> str:
    if c.key == "sleep_s":
        return "Sleep (minutes)"
    return c.label + (f" ({c.unit})" if c.unit else "")


def measure(c: nightafter.Compared) -> dict:
    """One compared measure: the two averages and how many each is of, then
    either ``too_early`` or the difference (first minus second) with its 95%
    interval and ``clear``."""
    out = {"measure": _name(c), "mean": _number(c.key, c.mean_after),
           "of": c.after, "mean_compared_with": _number(c.key, c.mean_against),
           "compared_with_of": c.against}
    if not c.enough:
        return {**out, "too_early": True}
    diff, low, high = c.difference
    return {**out, "difference": _number(c.key, diff),
            "interval_95": [_number(c.key, low), _number(c.key, high)],
            "clear": c.clear}


def _group(what: str, against: str, rows: list[nightafter.Compared],
           **more) -> dict | None:
    if not rows:
        return None
    return {"compared": f"{what} against {against}", **more,
            "measures": [measure(c) for c in rows]}


def _slope(s: foodsleep.Slope | None, per: str) -> dict | None:
    if s is None or s.per is None:
        return None
    b, low, high = s.per
    return {"per": per, "change": round(b, 1), "interval_95": [round(low, 1),
                                                                round(high, 1)],
            "clear": s.clear, "of": s.points}


def watch(db: NutritionDB, today: date) -> dict:
    """Every comparison of the watch with his days that has anything to
    compare, by name; ``{}`` when the watch recorded nothing. ``counted_from``
    is the day activities count from ("" for all)."""
    workouts_all = db.all_workouts()
    nights = db.nights()
    days = db.watch_days()
    if not nights and not days:
        return {}
    since = garmin_sync.count_from(db)
    workouts = activities.counted(workouts_all, since)
    firsts = [rows[0]["day"] for rows in (workouts_all, nights, days) if rows]
    first = (date.fromisoformat(min(firsts)) - timedelta(days=1)).isoformat()
    logged = db.daily_totals_range(first, today.isoformat(), include_partial=True)
    partial = db.partial_days()
    glasses = {r["day"]: (r["alcohol_g"] or 0.0) / STANDARD_GLASS_G for r in logged}
    totals = {r["day"]: r for r in logged if r["day"] not in partial}
    entries = db.timed_entries(first, today.isoformat())

    out: dict = {"counted_from": since}
    groups = nightafter.split(nights, workouts, glasses, since)
    after = []
    for sport, rows in sorted(groups["sports"].items(), key=lambda kv: (-len(kv[1]), kv[0])):
        found = _group(f"nights after a day with {activities.sport_name(sport)}",
                       "nights after a rest day",
                       nightafter.compare(rows, groups["rest"]))
        if found:
            after.append({"sport": activities.sport_name(sport), **found})
    if after:
        out["the_night_after_a_sport"] = after
    if (found := _group(
            f"nights after training that ended under {nightafter.LATE_HOURS:.0f} "
            "hours before he fell asleep", "nights after earlier training",
            nightafter.compare(groups["late"], groups["early"]))):
        out["training_close_to_bed"] = found

    evenings = foodsleep.evenings(nights, entries, glasses)
    if evenings:
        late = foodsleep.late_dinners(evenings)
        out["a_late_last_bite"] = _group(
            f"nights after eating within {foodsleep.LATE_HOURS:.0f} hours of falling "
            "asleep", "nights after an earlier last bite", late["compared"],
            when_a_bite_was_eaten="its start, not its end")
    after_night = foodsleep.days_after(nights, totals, today.isoformat())
    if after_night:
        short = foodsleep.short_nights(after_night)
        out["the_day_after_a_short_night"] = _group(
            f"what he ate on days after a night under {foodsleep.SHORT_HOURS} hours",
            "days after a longer night", short["compared"])

    kind = trainingfood.kinds(days, workouts, since, today.isoformat())
    back = trainingfood.eating_back(days, kind, totals, today.isoformat())
    if back["training"] or back["rest"]:
        slopes = [s for s in (
            _slope(back["same_day"], "kcal eaten that day per 100 kcal the watch "
                                     "counted as active"),
            _slope(back["next_day"], "kcal eaten the day after per 100 kcal the "
                                     "watch counted as active")) if s]
        out["eating_back"] = _group("training days", "rest days", back["compared"],
                                    **({"slopes": slopes} if slopes else {}))
    moved = trainingfood.moving_after(days, kind)
    if (found := _group("rest days after a training day",
                        "rest days after another rest day", moved["compared"])):
        out["a_rest_day_after_training"] = found
    fuel = trainingfood.fuel(trainingfood.sessions(workouts, entries))
    if (found := _group(
            f"rated sessions with his last bite within {trainingfood.FED_HOURS:.0f} "
            "hours before the start", "sessions with a longer gap", fuel["compared"])):
        out["fuel_before_a_session"] = found
    return {k: v for k, v in out.items() if v is not None}


def clear(found: dict) -> list[dict]:
    """The measures of ``watch``'s answer whose difference is clear, each
    with the name of its group and what was compared: what is worth a line
    on Home."""
    out = []
    for name, group in found.items():
        for g in (group if isinstance(group, list) else [group]):
            if not isinstance(g, dict):
                continue
            for m in g.get("measures", []):
                if m.get("clear"):
                    out.append({"about": name, "compared": g["compared"], **m})
    return out
