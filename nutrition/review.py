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
    days: dict[str, str] = field(default_factory=dict)
    #   day -> "ok" | "under" | "short" | "over" | "limit" (stats.goal_status)
    moved: str | None = None     # "closer" | "further" | "same": the average
    #   against the healthy range, compared with the week before


@dataclass
class Review:
    start: str
    end: str
    days: int                    # fully logged days this week
    days_before: int
    grade: float | None          # mean of the daily grades
    grade_before: float | None
    whole: float | None = None   # grade of the week's average intake
    whole_before: float | None = None
    median: float | None = None  # median of the daily grades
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
    def whole_grade(days: dict[str, dict]) -> float | None:
        if not days:
            return None
        average = {k: sum(t.get(k) or 0 for t in days.values()) / len(days)
                   for k in BY_KEY}
        grade = planner.day_grade(average, goals)
        return None if grade is None else grade.score

    review.whole, review.whole_before = whole_grade(this), whole_grade(prev)
    scores = sorted(g.score for g in graded.values())
    if scores:
        mid = len(scores) // 2
        review.median = (scores[mid] if len(scores) % 2
                         else (scores[mid - 1] + scores[mid]) / 2)

    def outside(value: float | None, goal: dict) -> float | None:
        """How far a value is from the healthy range (0 inside it)."""
        if value is None:
            return None
        return max(0.0, goal["healthy_low"] - value, value - goal["healthy_high"])

    # A goal relative to energy is judged at each day's own calories, and a
    # week's mean at that week's mean calories. Goals per day are unchanged.
    on_day = {d: planner.day_goals(goals, t) for d, t in {**prev, **this}.items()}
    week_goals = planner.goals_for(
        goals, _mean([t.get("energy_kcal") or 0 for t in this.values()]) or 0)
    prev_goals = planner.goals_for(
        goals, _mean([t.get("energy_kcal") or 0 for t in prev.values()]) or 0)
    for key, goal in goals.items():
        # sodium repeats salt and alcohol has its own page (DISPLAY_NUTRIENTS)
        if key not in shown or not goal.get("enabled"):
            continue
        n = shown[key]
        now = _mean([t.get(key) or 0 for t in this.values()])
        before = _mean([t.get(key) or 0 for t in prev.values()])
        gap, gap_before = outside(now, week_goals[key]), outside(before, prev_goals[key])
        moved = None
        if gap is not None and gap_before is not None:
            # a change under 2% of the ideal is no change
            slack = 0.02 * (week_goals[key].get("ideal") or 0)
            moved = ("closer" if gap < gap_before - slack else
                     "further" if gap > gap_before + slack else "same")
        review.nutrients.append(NutrientWeek(
            days={d: stats.goal_status(t.get(key) or 0, on_day[d][key])[0]
                  for d, t in this.items()}, moved=moved,
            key=key, label=n.label, unit=n.unit, now=now, before=before,
            in_range=sum(1 for d, t in this.items()
                         if stats.in_band(t.get(key) or 0, on_day[d][key])),
            in_range_before=sum(1 for d, t in prev.items()
                                if stats.in_band(t.get(key) or 0, on_day[d][key])),
            status=stats.goal_status(now, week_goals[key])))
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
