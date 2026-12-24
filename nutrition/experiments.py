"""Experiments: did a change you tried make a difference?

An experiment is a name and a period. It is compared with the baseline: the
same number of days right before it. Or, as a coin flip (``flip``), the app
says per day whether it is a day with the change, and those days are compared
with the days as usual in the same weeks: a training block, a holiday or the
season is then on both sides and cannot pass for the effect. For every nutrient with a goal, and for
the day grade, the report gives the mean per fully logged day before and
during, the difference, and a 95% interval for that difference (Welch's
t-interval for two samples with unequal variances).

Days are not independent draws (weekends, leftovers), so the interval is a
guide to how noisy the comparison is, not a significance test.

Pure: ``report`` gets the experiment, the day totals and the goals.
"""
from __future__ import annotations

import hashlib
import math
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import clock, planner
from .body import t95
from .nutrients import DISPLAY_NUTRIENTS

MIN_DAYS = 3              # per side, before an interval is given


def baseline(start_day: str, end_day: str) -> tuple[str, str]:
    """The same number of days, ending the day before the experiment starts."""
    start, end = date.fromisoformat(start_day), date.fromisoformat(end_day)
    length = (end - start).days + 1
    return ((start - timedelta(days=length)).isoformat(),
            (start - timedelta(days=1)).isoformat())


COIN_FLIP = "coin_flip"


def is_flip(experiment: dict) -> bool:
    return experiment.get("design") == COIN_FLIP


def flip(seed: int, start_day: str, day: str) -> bool:
    """Whether ``day`` is a day *with the change* in a coin-flip experiment.

    The days go in pairs from the first day on; a coin (a hash of the seed
    and the pair's number, so it is the same on every machine and for ever)
    says which of the two gets the change. So half the days are "on", never
    more than two of a kind in a row, and a long experiment cannot end up
    with its "on" days all at the start. A last day without a partner gets
    its own coin."""
    index = (date.fromisoformat(day) - date.fromisoformat(start_day)).days
    pair, place = divmod(index, 2)
    coin = hashlib.sha256(f"{seed}:{pair}".encode()).digest()[0] % 2
    return place == coin


def on_days(experiment: dict) -> dict[str, bool]:
    """Every day of a coin-flip experiment -> with the change (True) or as
    usual; ``{}`` for an experiment of the other kind."""
    if not is_flip(experiment):
        return {}
    start = date.fromisoformat(experiment["start_day"])
    length = (date.fromisoformat(experiment["end_day"]) - start).days + 1
    days = [(start + timedelta(days=i)).isoformat() for i in range(length)]
    return {d: flip(experiment["seed"] or 0, experiment["start_day"], d) for d in days}


def food_family(food: dict, foods: dict[int, dict]) -> list[int]:
    """The ids an experiment that follows ``food`` counts: every variation
    of its product, or the food alone. ``foods``: id -> food row."""
    return [f["id"] for f in foods.values()
            if food["group_id"] and f["group_id"] == food["group_id"]] or [food["id"]]


def welch(before: list[float], during: list[float]) -> tuple[float, float, float] | None:
    """``(difference, low, high)``: mean(during) - mean(before) with its 95%
    interval, or None with fewer than ``MIN_DAYS`` values on a side."""
    if len(before) < MIN_DAYS or len(during) < MIN_DAYS:
        return None
    diff = statistics.fmean(during) - statistics.fmean(before)
    va = statistics.variance(before) / len(before)
    vb = statistics.variance(during) / len(during)
    if va + vb == 0:
        return diff, diff, diff
    df = (va + vb) ** 2 / (va ** 2 / (len(before) - 1) + vb ** 2 / (len(during) - 1))
    margin = t95(max(1, math.floor(df))) * math.sqrt(va + vb)
    return diff, diff - margin, diff + margin


@dataclass
class Row:
    key: str
    label: str
    unit: str
    before: float | None
    during: float | None
    interval: tuple[float, float, float] | None      # welch(before, during)
    moved: str | None        # "closer" | "further" | "same" to the healthy range

    @property
    def clear(self) -> bool:
        """The interval of the difference does not include zero."""
        return self.interval is not None and (
            self.interval[1] > 0 or self.interval[2] < 0)


@dataclass
class Report:
    start: str
    end: str
    baseline_start: str
    baseline_end: str
    length: int                         # days the experiment runs
    day_number: int                     # 0 before it starts, capped at length
    state: str                          # "planned" | "running" | "finished"
    days_before: int                    # fully logged days on each side
    days_during: int
    design: str = "before_after"        # or "coin_flip": "before" is the days as
    #                                     usual and "during" the days with the change
    grade_before: float | None = None   # grade of the average intake
    grade_during: float | None = None
    daily: Row | None = None            # the daily grades, before against during
    rows: list[Row] = field(default_factory=list)
    food: Row | None = None             # grams per day of the followed food


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def _day_before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


# What the watch adds to a report: (key of a night, label, scale).
WATCH = [("sleep_s", "Sleep (hours)", 1 / 3600), ("score", "Sleep score", 1),
         ("hrv", "Overnight HRV (ms)", 1), ("resting_hr", "Resting heart rate (bpm)", 1)]


def watch_rows(experiment: dict, nights: list[dict],
               today: date | None = None) -> list[Row]:
    """The watch's nights before against during, as rows for the report: the
    night *after* each day of the baseline against the night after each day
    of the experiment (a night is filed under the day he woke up, so the
    night after day D is D + 1's). Today has no night after it yet. A
    measure no night on either side has is left out; ``moved`` is always
    None: the app has no healthy range for sleep or heart rate and does not
    judge them. ``nights``: ``db.nights()``."""
    today = today or clock.today()
    start, end = experiment["start_day"], experiment["end_day"]
    b_start, b_end = baseline(start, end)
    last = min(end, (today - timedelta(days=1)).isoformat())

    def after(day: str) -> str:
        return (date.fromisoformat(day) + timedelta(days=1)).isoformat()

    if is_flip(experiment):               # the night after a day as usual / with it
        on = on_days(experiment)
        inside = [n for n in nights if last >= start
                  and after(start) <= n["day"] <= after(last)]
        before = [n for n in inside if not on[_day_before(n["day"])]]
        during = [n for n in inside if on[_day_before(n["day"])]]
    else:
        before = [n for n in nights if after(b_start) <= n["day"] <= after(b_end)]
        during = [n for n in nights if after(start) <= n["day"] <= after(last)
                  and n["day"] <= today.isoformat()] if last >= start else []
    out = []
    for key, label, scale in WATCH:
        a = [n[key] * scale for n in before if n.get(key) is not None]
        b = [n[key] * scale for n in during if n.get(key) is not None]
        if a or b:
            out.append(Row(key, label, "", _mean(a), _mean(b), welch(a, b), None))
    return out


def _outside(value: float | None, goal: dict) -> float | None:
    if value is None:
        return None
    return max(0.0, goal["healthy_low"] - value, value - goal["healthy_high"])


def report(experiment: dict, totals: dict[str, dict], goals: dict,
           today: date | None = None,
           food_grams: dict[str, float] | None = None) -> Report:
    """``totals``: day -> totals of a fully logged day, covering the baseline
    and the experiment. ``food_grams``: day -> grams of the followed food
    (missing days count as 0). Days after today, and today itself (it is
    still being eaten), are left out.

    A coin-flip experiment (``is_flip``) has no baseline: its days as usual
    are "before" and its days with the change "during", both from inside
    the experiment, so whatever else went on in those weeks is on both sides."""
    today = today or clock.today()
    start, end = experiment["start_day"], experiment["end_day"]
    b_start, b_end = baseline(start, end)
    yesterday = (today - timedelta(days=1)).isoformat()
    last = min(end, yesterday)
    if is_flip(experiment):
        on = on_days(experiment)
        inside = {d: t for d, t in totals.items() if start <= d <= last}
        before = {d: t for d, t in inside.items() if not on[d]}
        during = {d: t for d, t in inside.items() if on[d]}
    else:
        before = {d: t for d, t in totals.items() if b_start <= d <= b_end}
        during = {d: t for d, t in totals.items() if start <= d <= last}
    length = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    number = (today - date.fromisoformat(start)).days + 1
    out = Report(
        start=start, end=end, baseline_start=b_start, baseline_end=b_end,
        length=length, day_number=max(0, min(length, number)),
        state=("planned" if today.isoformat() < start else
               "finished" if today.isoformat() > end else "running"),
        days_before=len(before), days_during=len(during),
        design=COIN_FLIP if is_flip(experiment) else "before_after")

    def whole(days: dict[str, dict]) -> float | None:
        if not days:
            return None
        keys = {k for t in days.values() for k in t if k != "day"}
        average = {k: sum(t.get(k) or 0 for t in days.values()) / len(days)
                   for k in keys}
        grade = planner.day_grade(average, goals)
        return None if grade is None else grade.score

    out.grade_before, out.grade_during = whole(before), whole(during)

    def grades(days: dict[str, dict]) -> list[float]:
        return [g.score for t in days.values()
                if (g := planner.day_grade(t, goals)) is not None]

    g_before, g_during = grades(before), grades(during)
    if g_before or g_during:
        mb, md = _mean(g_before), _mean(g_during)
        out.daily = Row("grade", "Daily grade", "", mb, md, welch(g_before, g_during),
                        None if mb is None or md is None else
                        "closer" if md > mb + 0.05 else
                        "further" if md < mb - 0.05 else "same")

    # A goal relative to energy: each period's mean judged at its mean calories.
    goals_before = planner.goals_for(goals, _mean(
        [t.get("energy_kcal") or 0.0 for t in before.values()]) or 0.0)
    goals_during = planner.goals_for(goals, _mean(
        [t.get("energy_kcal") or 0.0 for t in during.values()]) or 0.0)
    for n in DISPLAY_NUTRIENTS:
        goal = goals.get(n.key)
        if not goal or not goal.get("enabled"):
            continue
        a = [t.get(n.key) or 0.0 for t in before.values()]
        b = [t.get(n.key) or 0.0 for t in during.values()]
        ma, mb = _mean(a), _mean(b)
        moved = None
        if ma is not None and mb is not None:
            slack = 0.02 * (goals_during[n.key].get("ideal") or 0)
            ga = _outside(ma, goals_before[n.key])
            gb = _outside(mb, goals_during[n.key])
            moved = ("closer" if gb < ga - slack else
                     "further" if gb > ga + slack else "same")
        out.rows.append(Row(n.key, n.label, n.unit, ma, mb, welch(a, b), moved))

    if food_grams is not None:
        a = [food_grams.get(d, 0.0) for d in before]
        b = [food_grams.get(d, 0.0) for d in during]
        out.food = Row("food", "", "g", _mean(a), _mean(b), welch(a, b), None)
    return out
