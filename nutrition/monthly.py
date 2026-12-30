"""The month in review: what the app works out about one month and the month
before it, for the strong model to write a review from (cards.py, kind
"month"), and the check of that review's numbers.

The app does the sums: Claude gets finished numbers and never adds up entries.
A difference between the two months comes with its 95% interval (Welch, as
the Experiments page) and ``clear``: whether that interval leaves out zero.
Days are not independent, so the interval is a guide to the noise, not proof.

Only fully logged days count, except where the facts say otherwise.
"""
from __future__ import annotations

import calendar
import re
import statistics
from datetime import date, timedelta

from . import activities, body, clock, day_notes, daytypes, experiments, levers, mealtimes
from . import planner, settings, trainingfood
from . import sleep as sleep_sums
from .db import NutritionDB
from .nutrients import BY_KEY, DISPLAY_NUTRIENTS, DRINKING_DAY_MIN_G, STANDARD_GLASS_G

MIN_DAYS = 10             # fully logged days in the month, or there is no review
MIN_BEFORE = 7            # ...and in the month before, or there is no comparison
TOP_FOODS = 12
CAME_AND_WENT = 8
HEAVIEST = 3
NOTES = 40                # day notes passed on, each cut at NOTE_CHARS
NOTE_CHARS = 200
BANDS = ("too_low", "low", "in_range", "high", "too_high")
_WEEKEND = (5, 6)         # Saturday, Sunday


# --- months -------------------------------------------------------------------------
def span(month: str) -> tuple[str, str]:
    """ "2026-11" -> ("2026-11-01", "2026-11-30")."""
    year, number = int(month[:4]), int(month[5:7])
    return f"{month}-01", f"{month}-{calendar.monthrange(year, number)[1]:02d}"


def previous(month: str) -> str:
    first = date.fromisoformat(span(month)[0])
    return (first - timedelta(days=1)).isoformat()[:7]


def label(month: str) -> str:
    """ "2026-11" -> "November 2026"."""
    return f"{calendar.month_name[int(month[5:7])]} {month[:4]}"


def is_month(text: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text or ""))


def over(month: str, today: date | None = None) -> bool:
    """Has the month ended? Only then is it reviewed."""
    return month < (today or clock.today()).isoformat()[:7]


def months(db: NutritionDB, today: date | None = None) -> list[str]:
    """The months that have ended and have something logged, newest first."""
    return [m for m in db.logged_months() if over(m, today)]


# --- the sums -----------------------------------------------------------------------
def _r(value, digits: int = 1):
    if value is None:
        return None
    return round(value) if digits == 0 else round(value, digits)


def _digits(key: str) -> int:
    return 0 if BY_KEY[key].unit in ("kcal", "mg") else 1


def band(value: float, goal: dict) -> str:
    """Which of a goal's five bands a day's amount is in (as ``ui.goal_zone``)."""
    if value < goal["unhealthy_low"]:
        return BANDS[0]
    if value < goal["healthy_low"]:
        return BANDS[1]
    if value <= goal["healthy_high"]:
        return BANDS[2]
    return BANDS[3] if value <= goal["unhealthy_high"] else BANDS[4]


def difference(before: list[float], now: list[float], digits: int = 1) -> dict | None:
    """now minus before with its 95% interval and whether it is clear; None
    with too few days on a side."""
    found = experiments.welch(before, now)
    if found is None:
        return None
    diff, low, high = found
    return {"difference": _r(diff, digits), "interval_95": [_r(low, digits), _r(high, digits)],
            "clear": bool(low > 0 or high < 0)}


class Month:
    """One month's days as loaded: what the blocks below are worked out from."""

    def __init__(self, db: NutritionDB, month: str, goals: dict, partial: set[str]):
        self.month = month
        self.start, self.end = span(month)
        rows = db.daily_totals_range(self.start, self.end, include_partial=True)
        self.with_food = [r["day"] for r in rows]
        self.partial = [d for d in self.with_food if d in partial]
        self.totals = {r["day"]: r for r in rows if r["day"] not in partial}
        self.days = sorted(self.totals)                       # fully logged
        self.grades = {}
        for day, totals in self.totals.items():
            grade = planner.day_grade(totals, goals)
            if grade is not None:
                self.grades[day] = grade.score
        whole = set(self.days)
        self.all_entries = db.entries_for_range(self.start, self.end)
        self.entries = [e for e in self.all_entries if e["day"] in whole]
        self.foods = levers.by_food(
            [x for x in db.expanded_entries(self.start, self.end) if x["day"] in whole])

    def values(self, key: str) -> list[float]:
        return [self.totals[d].get(key) or 0.0 for d in self.days]

    def kcal_by_food(self) -> dict[str, float]:
        return {name: sum(day["energy_kcal"] for day in food["days"].values())
                for name, food in self.foods.items()}


def _nutrients(m: Month, goals: dict) -> dict:
    out = {}
    for n in DISPLAY_NUTRIENTS:
        values = m.values(n.key)
        digits = _digits(n.key)
        row = {"unit": n.unit, "mean_per_day": _r(statistics.fmean(values), digits),
               "spread_sd": _r(statistics.stdev(values), digits) if len(values) > 1 else None}
        goal = goals.get(n.key)
        if goal and goal.get("enabled"):
            counts = dict.fromkeys(BANDS, 0)
            for day in m.days:
                of_the_day = planner.day_goals(goals, m.totals[day])[n.key]
                counts[band(m.totals[day].get(n.key) or 0.0, of_the_day)] += 1
            row["days_per_goal_band"] = counts
        out[n.key] = row
    return out


def _week_parts(m: Month) -> dict:
    out = {}
    for name, wanted in (("monday_to_friday", False), ("weekend", True)):
        days = [d for d in m.days if (date.fromisoformat(d).weekday() in _WEEKEND) == wanted]
        grades = [m.grades[d] for d in days if d in m.grades]
        out[name] = {
            "days": len(days),
            "mean_kcal": _r(statistics.fmean(m.totals[d]["energy_kcal"] or 0 for d in days), 0)
            if days else None,
            "mean_daily_grade": _r(statistics.fmean(grades)) if grades else None}
    return out


def _when(m: Month) -> dict | None:
    when = mealtimes.summarize(m.entries)
    if not when.enough:
        return None
    return {"days_with_times": when.days,
            "share_of_kcal_with_a_time_pct": round(100 * when.coverage),
            "median_first_bite": when.first, "median_last_bite": when.last,
            "median_eating_window_hours": _r(when.window_hours)}


def _alcohol(m: Month) -> dict:
    grams = {d: m.totals[d].get("alcohol_g") or 0.0 for d in m.days}
    drinking = {d: g for d, g in grams.items() if g >= DRINKING_DAY_MIN_G}
    heaviest = sorted(drinking.items(), key=lambda x: (-x[1], x[0]))[:HEAVIEST]
    return {"drinking_days": len(drinking),
            "glasses_in_the_month": _r(sum(grams.values()) / STANDARD_GLASS_G),
            "glasses_per_drinking_day": _r(statistics.fmean(drinking.values())
                                           / STANDARD_GLASS_G) if drinking else None,
            "heaviest_days": [{"day": d, "glasses": _r(g / STANDARD_GLASS_G)}
                              for d, g in heaviest],
            "one_glass_is_g_of_alcohol": STANDARD_GLASS_G}


def _foods(m: Month, before: Month | None) -> dict:
    kcal = m.kcal_by_food()
    total = sum(kcal.values()) or 1.0
    top = sorted(kcal.items(), key=lambda x: (-x[1], x[0]))[:TOP_FOODS]
    out = {"top_by_kcal": [{"food": name, "days_eaten": len(m.foods[name]["days"]),
                            "share_of_kcal_pct": _r(100 * amount / total)}
                           for name, amount in top]}
    if before is not None:
        earlier = before.kcal_by_food()

        def listed(source: dict, other: dict, foods: dict) -> list[dict]:
            only = sorted(((n, k) for n, k in source.items() if n not in other),
                          key=lambda x: (-x[1], x[0]))[:CAME_AND_WENT]
            return [{"food": n, "days_eaten": len(foods[n]["days"])} for n, _ in only]
        out["new_this_month"] = listed(kcal, earlier, m.foods)
        out["not_eaten_this_month"] = listed(earlier, kcal, before.foods)
    return out


def _moves_the_grade(months_: list[Month], goals: dict) -> dict | None:
    """Over the months together: a food must be eaten on ``levers.MIN_DAYS``
    days to be judged, and one month rarely has that."""
    totals, grades, foods = {}, {}, {}
    for m in months_:
        totals.update(m.totals)
        grades.update(m.grades)
        for name, food in m.foods.items():
            entry = foods.setdefault(name, {"food_id": food["food_id"], "days": {}})
            entry["days"].update(food["days"])
    found = [x for x in levers.levers(totals, foods, goals) if x.gain >= 0.05][:3]
    company = levers.companions(grades, foods)
    best = [c for c in company if c.diff > 0][:3]
    worst = [c for c in reversed(company) if c.diff < 0][:3]
    if not found and not best and not worst:
        return None
    return {"over": f"{months_[0].start} to {months_[-1].end}",
            "half_as_much": [{"food": x.name, "average_grade_gain": _r(x.gain, 2),
                              "days_eaten": x.days} for x in found],
            "with_and_without": [{"food": c.name, "grade_with": _r(c.with_avg),
                                  "grade_without": _r(c.without_avg),
                                  "days_eaten": c.days} for c in best + worst],
            "how_to_read": "half_as_much: his average grade had he eaten half as much "
                           "of that food every time. with_and_without: mean daily grade "
                           "on days with the food against days without; company, not cause."}


def _weight(db: NutritionDB, m: Month) -> dict | None:
    lead = (date.fromisoformat(m.start) - timedelta(days=body.WINDOW_DAYS)).isoformat()
    weights = db.weights(start=lead, end=m.end)
    inside = [w for w in weights if w["day"] >= m.start]
    if not inside:
        return None
    trend = [t for t in body.trend(weights) if t["day"] >= m.start]
    out = {"weigh_ins": len(inside),
           "trend_kg_at_first_weigh_in": _r(trend[0]["trend_kg"]),
           "trend_kg_at_last_weigh_in": _r(trend[-1]["trend_kg"]),
           "first_weigh_in": trend[0]["day"], "last_weigh_in": trend[-1]["day"]}
    window_start = (date.fromisoformat(m.end) - timedelta(days=body.WINDOW_DAYS - 1)).isoformat()
    window = [w for w in weights if w["day"] >= window_start]
    intake = {r["day"]: r["energy_kcal"] or 0.0
              for r in db.daily_totals_range(window_start, m.end)}
    estimate = body.energy_estimate(window, intake)
    if estimate["ok"]:
        out["energy_use_estimate"] = {
            "over": f"{window[0]['day']} to {window[-1]['day']}",
            "kcal_per_day": _r(estimate["expenditure"], 0),
            "interval_95": [_r(estimate["low"], 0), _r(estimate["high"], 0)],
            "logged_kcal_per_day": _r(estimate["intake"], 0),
            "weight_change_kg_per_week": _r(estimate["kg_per_week"], 2),
            "weight_change_interval_95": [_r(estimate["kg_low"], 2),
                                          _r(estimate["kg_high"], 2)],
            "how_to_read": "Energy use is logged intake minus what the weight trend "
                           "says he stored or lost; it takes the log as exact."}
    return out


def _experiments(db: NutritionDB, m: Month) -> list[dict]:
    out = []
    for e in db.experiments():
        if e["end_day"] < m.start or e["start_day"] > m.end:
            continue
        row = db.db.query_one(
            "SELECT text FROM ai_cards WHERE kind = 'verdict' AND day = ? "
            "AND status = 'done'", (f'{e["end_day"]}/{e["id"]}',))
        out.append({"name": e["name"], "note": e.get("note") or "",
                    "first_day": e["start_day"], "last_day": e["end_day"],
                    "verdict_written_then": row["text"] if row else None})
    return out


def _log(m: Month) -> dict:
    calendar_days = (date.fromisoformat(m.end) - date.fromisoformat(m.start)).days + 1
    kcal = sum(e["energy_kcal"] or 0 for e in m.all_entries) or 1.0
    timed = sum(1 for e in m.all_entries if e.get("eaten_at"))
    estimated = sum(e["energy_kcal"] or 0 for e in m.all_entries if e.get("is_estimate"))
    return {"days_in_the_month": calendar_days, "days_with_food": len(m.with_food),
            "fully_logged_days": len(m.days), "days_not_fully_logged": len(m.partial),
            "entries": len(m.all_entries),
            "entries_with_a_time_pct": round(100 * timed / len(m.all_entries))
            if m.all_entries else None,
            "kcal_from_estimated_foods_pct": round(100 * estimated / kcal)}


def _block(db: NutritionDB, m: Month, goals: dict, before: Month | None) -> dict:
    grades = [m.grades[d] for d in m.days if d in m.grades]
    out = {"month": label(m.month), "first_day": m.start, "last_day": m.end,
           "the_log": _log(m),
           "mean_daily_grade": _r(statistics.fmean(grades)) if grades else None,
           "nutrients": _nutrients(m, goals),
           "weekdays_and_weekend": _week_parts(m),
           "alcohol": _alcohol(m),
           "foods": _foods(m, before)}
    if (when := _when(m)) is not None:
        out["when_he_eats"] = when
    kinds = daytypes.compare(m.totals, daytypes.by_day(db, m.start, m.end), goals,
                             ["energy_kcal", "protein_g"], order=daytypes.kinds(db))
    if any(k.kind != daytypes.UNLABELLED for k in kinds):
        out["kinds_of_day"] = [
            {"kind": k.kind, "days": k.days, "mean_kcal": _r(k.means["energy_kcal"], 0),
             "mean_protein_g": _r(k.means["protein_g"], 0),
             "mean_daily_grade": _r(k.daily_grade)} for k in kinds]
    if (weight := _weight(db, m)) is not None:
        out["weight"] = weight
    if found := _experiments(db, m):
        out["experiments"] = found
    notes = day_notes.notes_between(db, m.start, m.end, limit=NOTES)
    if notes:
        out["day_notes"] = [{"day": n["day"], "note": (n["note"] or "")[:NOTE_CHARS]}
                            for n in reversed(notes)]
    return out


# --- the watch ----------------------------------------------------------------------
MIN_NIGHTS = 3            # nights (or days) of the watch in a month to compare it


class Watch:
    """Everything the watch recorded, loaded once (three queries, no raw
    records) for the blocks of both months."""

    def __init__(self, db: NutritionDB, today: date):
        self.nights = db.nights()
        self.days = db.watch_days()
        self.workouts = db.all_workouts()
        self.firsts = activities.first_days(self.workouts)       # per sport
        self.today = today.isoformat()
        first = [rows[0]["day"] for rows in (self.nights, self.days) if rows]
        self.first_day = min(first) if first else None

    def of(self, rows: list[dict], m: "Month") -> list[dict]:
        return [r for r in rows if m.start <= r["day"] <= m.end]

    def values(self, m: "Month", key: str) -> list[float]:
        rows = self.days if key in ("steps", "active_kcal") else self.nights
        return [float(r[key]) for r in self.of(rows, m) if r.get(key) is not None]


def _mean(values: list[float], digits: int = 1):
    return _r(statistics.fmean(values), digits) if values else None


def _watch(w: Watch, m: Month) -> dict | None:
    """What the watch recorded in a month: how much of the month it covers,
    sleep (a night is filed under the day he woke up), overnight HRV, resting
    heart rate, movement and training. None when it recorded nothing then.
    Before his first workout a day without one is not known to be a rest
    day."""
    nights, days = w.of(w.nights, m), w.of(w.days, m)
    workouts = activities.counted(w.of(w.workouts, m))
    if not nights and not days and not workouts:
        return None
    out: dict = {"covers": {
        "nights": len([n for n in nights if n.get("sleep_s")]),
        "days": len([d for d in days if d.get("steps") is not None]),
        "the_watch_first_recorded_on": w.first_day}}
    s = sleep_sums.summary(nights)
    if s["nights"]:
        hours = [n["sleep_s"] / 3600 for n in nights if n.get("sleep_s")]
        out["sleep"] = {
            "mean_hours": _r(statistics.fmean(hours)),
            "shortest_hours": _r(min(hours)), "longest_hours": _r(max(hours)),
            "mean_sleep_score": _r(s["avg_score"], 0),
            "usually_asleep_at": (sleep_sums.clock_time(s["asleep"])
                                  if s["asleep"] is not None else None),
            "usually_awake_at": (sleep_sums.clock_time(s["awake"])
                                 if s["awake"] is not None else None),
            "falls_asleep_within_minutes_of_that_on_two_nights_in_three":
                _r(s["asleep_spread_min"], 0)}
    if (hrv := _mean(w.values(m, "hrv"), 0)) is not None:
        out["mean_overnight_hrv_ms"] = hrv
    if (resting := _mean(w.values(m, "resting_hr"), 0)) is not None:
        out["mean_resting_heart_rate"] = resting
    if days:
        out["movement"] = {"mean_steps": _mean(w.values(m, "steps"), 0),
                           "mean_active_kcal": _mean(w.values(m, "active_kcal"), 0)}
    kind = trainingfood.kinds(days, w.workouts, w.today)
    training = {"counted_from": activities.first_day(w.workouts) or None,
                "sessions": len(workouts),
                "hours": _r(sum(x.get("duration_s") or 0 for x in workouts) / 3600),
                "training_days": sum(1 for k in kind.values() if k == "training"),
                "rest_days": sum(1 for k in kind.values() if k == "rest"),
                "per_sport": []}
    by_sport: dict[str, list[dict]] = {}
    for x in workouts:
        by_sport.setdefault(activities.sport_of(x), []).append(x)
    for sport, rows in sorted(by_sport.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        rated = [x["rating"] for x in rows if x.get("rating") is not None]
        timed = [x for x in rows if x.get("avg_hr") is not None and x.get("duration_s")]
        seconds = sum(x["duration_s"] for x in timed)
        training["per_sport"].append({
            "sport": activities.sport_name(sport), "first_session_ever": w.firsts[sport],
            "sessions": len(rows),
            "hours": _r(sum(x.get("duration_s") or 0 for x in rows) / 3600),
            "mean_heart_rate": (_r(sum(x["avg_hr"] * x["duration_s"] for x in timed)
                                   / seconds, 0) if seconds else None),
            "how_he_felt_1_to_5": _mean([float(r) for r in rated]),
            "sessions_he_rated": len(rated)})
    if workouts or kind:
        out["training"] = training
    return out


WATCH_CHANGES = [("sleep_hours", "sleep_s", 1 / 3600, 1), ("sleep_score", "score", 1, 0),
                 ("overnight_hrv_ms", "hrv", 1, 0),
                 ("resting_heart_rate", "resting_hr", 1, 0), ("steps", "steps", 1, 0)]


def _watch_changes(w: Watch, before: Month, now: Month) -> dict:
    """This month minus the month before for the watch's numbers; a number
    with fewer than ``MIN_NIGHTS`` nights (or days) in either month is left out."""
    out = {}
    for name, key, scale, digits in WATCH_CHANGES:
        a = [v * scale for v in w.values(before, key)]
        b = [v * scale for v in w.values(now, key)]
        if min(len(a), len(b)) >= MIN_NIGHTS and (found := difference(a, b, digits)):
            out[name] = found
    return out


def _goals(goals: dict) -> dict:
    out = {}
    for key, g in goals.items():
        if not g.get("enabled") or key not in BY_KEY:
            continue
        out[key] = {"unit": BY_KEY[key].unit,
                    **{name: _r(g[name], _digits(key)) for name in
                       ("unhealthy_low", "healthy_low", "ideal", "healthy_high",
                        "unhealthy_high")}}
        if g.get("unit", "g") != "g":
            out[key]["set_relative_to_calories"] = g["unit"]
    return out


def facts(db: NutritionDB, today: date, subject: dict) -> dict:
    """Everything the review of ``subject["month"]`` ("YYYY-MM") is written
    from. ``enough`` is False (with ``why``) for a month that has not ended or
    has fewer than ``MIN_DAYS`` fully logged days."""
    month = subject["month"]
    if not is_month(month) or not over(month, today):
        return {"enough": False, "why": "The month has not ended yet."}
    goals = db.goals()
    partial = db.partial_days()
    now = Month(db, month, goals, partial)
    if len(now.days) < MIN_DAYS:
        return {"enough": False, "why": f"Needs {MIN_DAYS} fully logged days in "
                                        f"{label(month)}; there are {len(now.days)}."}
    before = Month(db, previous(month), goals, partial)
    compared = len(before.days) >= MIN_BEFORE
    out: dict = {"enough": True, "written_on": today.isoformat(),
                 "units": "Per fully logged day unless said otherwise. The daily "
                          "grade runs from 1 to 10.",
                 "this_month": _block(db, now, goals, before if compared else None)}
    if compared:
        out["the_month_before"] = _block(db, before, goals, None)
        changes = {"how_to_read": "this month minus the month before; clear is true "
                                  "when the 95% interval leaves out zero",
                   "daily_grade": difference(
                       [before.grades[d] for d in before.days if d in before.grades],
                       [now.grades[d] for d in now.days if d in now.grades])}
        for n in DISPLAY_NUTRIENTS:
            changes[n.key] = difference(before.values(n.key), now.values(n.key),
                                        _digits(n.key))
        changes["alcohol_g"] = difference(before.values("alcohol_g"),
                                          now.values("alcohol_g"))
        out["change_from_the_month_before"] = changes
    else:
        out["the_month_before"] = (f"Not compared: {label(previous(month))} has "
                                   f"{len(before.days)} fully logged days.")
    watch = Watch(db, today)
    if (recorded := _watch(watch, now)) is not None:
        out["this_month"]["the_watch"] = recorded
        if compared and (earlier := _watch(watch, before)) is not None:
            out["the_month_before"]["the_watch"] = earlier
            if (moved := _watch_changes(watch, before, now)):
                out["change_from_the_month_before"]["the_watch"] = moved
    if (moves := _moves_the_grade([before, now] if compared else [now], goals)):
        out["what_moves_the_grade"] = moves
    out["his_goals"] = _goals(goals)
    if (about := settings.about_me(db)):
        out["about_him_in_his_words"] = about
    last = db.db.query_one("SELECT text FROM ai_cards WHERE kind = 'month' AND day = ? "
                           "AND status = 'done'", (previous(month),))
    if last and last["text"]:
        out["last_months_review"] = last["text"]
    return out


# --- every number in the review is one of the facts ---------------------------------
_NUMBER = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?")
ALWAYS = {95.0}           # "the 95% interval"


def _fact_numbers(value, found: set[float]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        found.add(abs(float(value)))
    elif isinstance(value, str):
        for text in re.findall(r"\d+(?:[.,]\d+)?", value):
            found.add(float(text.replace(",", ".")))
    elif isinstance(value, dict):
        for item in value.values():
            _fact_numbers(item, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _fact_numbers(item, found)


def unknown_numbers(text: str, facts_: dict) -> list[str]:
    """The numbers written in ``text`` that are none of the facts, as written
    and each once. A fact may be rounded: to the decimals written, and a
    number of 100 or more also to tens (1,000 or more: to hundreds). A minus
    sign is not looked at ("fell by 2.4" for -2.4). With hundreds of facts a
    small whole number nearly always fits one, so this catches made-up
    decimals and large numbers, not a wrong small count."""
    known: set[float] = set(ALWAYS)
    _fact_numbers(facts_, known)
    out: list[str] = []
    for written in _NUMBER.findall(text or ""):
        value = float(written.replace(",", ""))
        decimals = len(written.split(".")[1]) if "." in written else 0

        def fits(fact: float) -> bool:
            if abs(round(fact, decimals) - value) < 1e-9:
                return True
            if decimals == 0 and fact >= 100 and abs(round(fact, -1) - value) < 1e-9:
                return True
            return decimals == 0 and fact >= 1000 and abs(round(fact, -2) - value) < 1e-9
        if not any(fits(fact) for fact in known) and written not in out:
            out.append(written)
    return out
