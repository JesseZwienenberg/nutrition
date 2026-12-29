"""Food against training, from his own days. Pure: no database, no UI.

Three questions, each answered by setting two groups of his own days side by
side (``nightafter.compare``) and, where it is the point, a slope:

- **Eating back.** Does he eat more on a day he trains, and the day after?
  Training days against rest days on what he ate, and how many calories he
  ate per 100 kcal the watch counted as active, that day and the next.
- **Moving less afterwards.** On rest days: the steps and active calories
  after a training day against those after another rest day. Only rest
  days are compared, because a session brings its own steps.
- **Fuel before a session.** For the sessions he rated (workoutrating.py): how he felt when his last bite was within ``FED_HOURS``
  before the start against a longer gap, and per ``CARB_STEP`` g of carbs in
  the ``FUEL_HOURS`` before it.

Rules shared with the rest of the app: a training day has a workout that
counts as training (``nightafter.is_training``: no walks, no "other"), a rest
day has no workout at all, and a day with only a walk is neither. Nothing
before the first workout the watch recorded. Food only from fully logged days, a bite only
when it has a time (and that is when he *started* eating), and never today:
it is not over. The watch's active calories are its own estimate.

One person, few days: nothing under ``experiments.MIN_DAYS`` on each side, a
difference only when its 95% interval leaves zero out, a link and not a cause.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .activities import first_day
from .foodsleep import Slope, _slopes, eaten_moment
from .nightafter import compare, is_training

FED_HOURS = 3.0           # a last bite this close before the start is "fed"
FUEL_HOURS = 4.0          # carbs eaten this long before the start count as fuel
MAX_FAST_HOURS = 16.0     # a longer gap is a day he logged no meal before of
CARB_STEP = 25.0          # grams per step of the carbs slope
EATING = [("energy_kcal", "Calories that day", "kcal"),
          ("next_kcal", "Calories the day after", "kcal"),
          ("carbs_g", "Carbs that day", "g"), ("protein_g", "Protein that day", "g")]
MOVING = [("steps", "Steps", ""), ("active_kcal", "Active calories", "kcal")]
FELT = [("rating", "How you felt (1 to 5)", "")]


def _next(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def kinds(watch_days: list[dict], workouts: list[dict], today: str) -> dict[str, str]:
    """ "training" or "rest" per day the watch was worn, from the first workout
    up to yesterday; a day with only a walk or an "other" is left out.
    ``workouts``: every one, because the first says where the rest days begin."""
    first = first_day(workouts)
    if not first:
        return {}
    with_any = {w["day"] for w in workouts}
    trained = {w["day"] for w in workouts if is_training(w)}
    out = {}
    for row in watch_days:
        day = row["day"]
        if day < first or day >= today:
            continue
        if day in trained:
            out[day] = "training"
        elif day not in with_any:
            out[day] = "rest"
    return out


def eating_back(watch_days: list[dict], kind: dict[str, str],
                totals: dict[str, dict], today: str) -> dict:
    """``training`` and ``rest``: how many fully logged days of each;
    ``compared``: training days against rest days on ``EATING``;
    ``same_day`` and ``next_day``: calories eaten per 100 kcal the watch
    counted as active, as ``Slope`` (None in ``per`` when there are too few
    days): 35 means he ate back about 35%."""
    active = {r["day"]: r.get("active_kcal") for r in watch_days}
    rows = []
    for day, what in kind.items():
        if day not in totals:
            continue
        after = _next(day)
        rows.append({**totals[day], "kind": what, "active": active.get(day),
                     "next_kcal": (totals[after]["energy_kcal"]
                                   if after in totals and after < today else None)})
    training = [r for r in rows if r["kind"] == "training"]
    rest = [r for r in rows if r["kind"] == "rest"]
    same = _slopes(rows, "active", [("energy_kcal", "That day", "kcal")], step=100.0)
    following = _slopes(rows, "active", [("next_kcal", "The day after", "kcal")],
                        step=100.0)
    return {"training": len(training), "rest": len(rest),
            "compared": compare(training, rest, EATING),
            "same_day": same[0] if same else None,
            "next_day": following[0] if following else None}


def moving_after(watch_days: list[dict], kind: dict[str, str]) -> dict:
    """Rest days by the day before them: ``after_training`` and
    ``after_rest`` (how many), and ``compared`` on ``MOVING``."""
    by_day = {r["day"]: r for r in watch_days}
    after_training, after_rest = [], []
    for day, what in kind.items():
        following = _next(day)
        if kind.get(following) != "rest" or following not in by_day:
            continue
        (after_training if what == "training" else after_rest).append(by_day[following])
    return {"after_training": len(after_training), "after_rest": len(after_rest),
            "compared": compare(after_training, after_rest, MOVING)}


def _start(workout: dict) -> datetime | None:
    try:
        return datetime.strptime((workout.get("start_local") or "")[:19],
                                 "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def sessions(workouts: list[dict], entries: list[dict]) -> list[dict]:
    """Each rated workout with the food before it: ``rating``, ``fast_h``
    (hours from his last bite to the start) and ``carbs_before`` (grams in
    the ``FUEL_HOURS`` before the start). Only a session with a timed bite on
    its day (or the day before, for a morning session) at most
    ``MAX_FAST_HOURS`` earlier."""
    by_day: dict[str, list[dict]] = {}
    for entry in entries:
        by_day.setdefault(entry["day"], []).append(entry)
    out = []
    for workout in workouts:
        start = _start(workout)
        if workout.get("rating") is None or start is None:
            continue
        before = (date.fromisoformat(workout["day"]) - timedelta(days=1)).isoformat()
        bites = [(eaten_moment(e["day"], e["eaten_at"]), e.get("carbs_g") or 0.0)
                 for e in by_day.get(workout["day"], []) + by_day.get(before, [])]
        bites = [(when, carbs) for when, carbs in bites if when <= start]
        if not bites:
            continue
        fast = (start - max(when for when, _ in bites)).total_seconds() / 3600
        if fast > MAX_FAST_HOURS:
            continue
        carbs = sum(c for when, c in bites
                    if (start - when).total_seconds() / 3600 <= FUEL_HOURS)
        out.append({"activity_id": workout["activity_id"],
                    "rating": float(workout["rating"]), "fast_h": fast,
                    "carbs_before": carbs})
    return out


def fuel(rows: list[dict]) -> dict:
    """``sessions`` rows as findings: ``fed`` and ``fasted`` (how many),
    ``compared`` (fed against a longer gap, on how he felt) and
    ``per_carbs``: the change in how he felt per ``CARB_STEP`` g of carbs
    before the start."""
    fed = [r for r in rows if r["fast_h"] <= FED_HOURS]
    fasted = [r for r in rows if r["fast_h"] > FED_HOURS]
    slopes: list[Slope] = _slopes(rows, "carbs_before", FELT, step=CARB_STEP)
    return {"fed": len(fed), "fasted": len(fasted),
            "compared": compare(fed, fasted, FELT),
            "per_carbs": slopes[0] if slopes else None}
