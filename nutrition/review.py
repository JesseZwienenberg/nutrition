"""The weekly review: last week against the week before, in a few facts.

Pure: it gets the day totals and the goals, and returns plain data that
``pages/week.py`` lays out. A week runs Monday to Sunday; the review is about
the last week that is completely over.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from . import planner
from .nutrients import BY_KEY, DISPLAY_NUTRIENTS
from .trends import stats


def week_of(day: date) -> tuple[str, str]:
    """Monday and Sunday (ISO) of the week ``day`` is in."""
    monday = day - timedelta(days=day.weekday())
    return monday.isoformat(), (monday + timedelta(days=6)).isoformat()


def last_full_week(today: date) -> tuple[str, str]:
    """The most recent Monday-to-Sunday week that has ended."""
    return week_of(today - timedelta(days=today.weekday() + 1))


def week_before(monday: str) -> tuple[str, str]:
    return week_of(date.fromisoformat(monday) - timedelta(days=7))


@dataclass
class NutrientWeek:
    key: str
    label: str
    unit: str
    now: float | None            # average per logged day, this week
    before: float | None         # ...and the week before
    in_range: int                # days inside the healthy range, this week
    in_range_before: int
    status: tuple[str, float] | None   # stats.goal_status of this week's average


@dataclass
class Review:
    start: str
    end: str
    days: int                    # fully logged days this week
    days_before: int
    grade: float | None          # average day grade
    grade_before: float | None
    grades: dict[str, float] = field(default_factory=dict)
    best_day: str | None = None
    worst_day: str | None = None
    worst_reason: str | None = None        # the nutrient that cost most that day
    nutrients: list[NutrientWeek] = field(default_factory=list)
    went_well: NutrientWeek | None = None
    to_watch: NutrientWeek | None = None


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def build(totals: dict[str, dict], goals: dict, start: str, end: str) -> Review:
    """The review of the week ``start``..``end`` from ``totals`` (day ->
    nutrient totals, fully logged days only; it must also hold the week
    before for the comparison)."""
    prev_start, prev_end = week_before(start)
    this = {d: t for d, t in totals.items() if start <= d <= end}
    prev = {d: t for d, t in totals.items() if prev_start <= d <= prev_end}

    def grades_of(days: dict[str, dict]) -> dict[str, planner.DayGrade]:
        out = {}
        for d, t in days.items():
            g = planner.day_grade(t, goals)
            if g is not None:
                out[d] = g
        return out

    graded, graded_prev = grades_of(this), grades_of(prev)
    review = Review(start=start, end=end, days=len(this), days_before=len(prev),
                    grade=_mean([g.score for g in graded.values()]),
                    grade_before=_mean([g.score for g in graded_prev.values()]),
                    grades={d: g.score for d, g in graded.items()})
    if graded:
        # ties: the earlier day, so the answer does not depend on dict order
        review.best_day = max(sorted(graded), key=lambda d: graded[d].score)
        review.worst_day = min(sorted(graded), key=lambda d: graded[d].score)
        losses = graded[review.worst_day].losses
        review.worst_reason = losses[0][0] if losses else None

    shown = {n.key: n for n in DISPLAY_NUTRIENTS}
    for key, goal in goals.items():
        # sodium repeats salt and alcohol has its own page (DISPLAY_NUTRIENTS)
        if key not in shown or not goal.get("enabled"):
            continue
        n = shown[key]
        now = _mean([t.get(key) or 0 for t in this.values()])
        review.nutrients.append(NutrientWeek(
            key=key, label=n.label, unit=n.unit, now=now,
            before=_mean([t.get(key) or 0 for t in prev.values()]),
            in_range=sum(1 for t in this.values() if stats.in_band(t.get(key) or 0, goal)),
            in_range_before=sum(1 for t in prev.values()
                                if stats.in_band(t.get(key) or 0, goal)),
            status=stats.goal_status(now, goal)))
    # the order of nutrients.NUTRIENTS, so ties fall the same way every time
    order = list(BY_KEY)
    review.nutrients.sort(key=lambda w: order.index(w.key))

    if review.days and review.nutrients:
        # Went well: most days gained inside the range against last week; if
        # nothing improved (or there is no last week), the steadiest nutrient.
        if prev:
            gained = max(review.nutrients,
                         key=lambda w: w.in_range - w.in_range_before)
            if gained.in_range - gained.in_range_before > 0:
                review.went_well = gained
        if review.went_well is None:
            steady = max(review.nutrients, key=lambda w: w.in_range)
            if steady.in_range > 0:
                review.went_well = steady
        worst = min(review.nutrients, key=lambda w: w.in_range)
        if worst.in_range < review.days and worst is not review.went_well:
            review.to_watch = worst
    return review
