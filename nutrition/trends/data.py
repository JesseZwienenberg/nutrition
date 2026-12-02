"""TrendData: every day's totals, grade and cost across all of history,
loaded once per page so changing the selected range only re-slices in
memory instead of re-querying."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .. import clock, planner
from ..db import NutritionDB


def iso_days(start: str, end: str) -> list[str]:
    """Every ISO date from ``start`` to ``end`` inclusive (empty if end <
    start)."""
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    return [(s + timedelta(days=i)).isoformat()
            for i in range((e - s).days + 1)]


def shift_days(iso_day: str, n: int) -> str:
    return (date.fromisoformat(iso_day) + timedelta(days=n)).isoformat()


@dataclass
class TrendData:
    first_day: str | None
    last_day: str                          # yesterday: today is still in
                                           # progress, so never a fair
                                           # comparison against full days
    goals: dict[str, dict]
    totals: dict[str, dict] = field(default_factory=dict)  # logged days only
    grades: dict[str, float] = field(default_factory=dict)
    grade_reasons: dict[str, list[str]] = field(default_factory=dict)
    # Cost per day = what the priced foods cost (cost_known) plus an
    # estimate for the unpriced ones (cost_est): their kcal at your
    # all-time average price per kcal of priced food (price_per_kcal). A
    # missing price is unknown, not free — counting it as €0 would make
    # days heavy on custom foods look cheap. Only Trends uses the estimate;
    # the foods themselves still show no price.
    cost: dict[str, float] = field(default_factory=dict)
    cost_known: dict[str, float] = field(default_factory=dict)
    cost_est: dict[str, float] = field(default_factory=dict)
    unpriced_foods: dict[str, set[int]] = field(default_factory=dict)
    price_per_kcal: float | None = None

    @classmethod
    def load(cls, db: NutritionDB) -> "TrendData":
        last = (clock.today() - timedelta(days=1)).isoformat()
        first = db.first_log_day()
        if first is not None and first > last:
            first = None                   # only today logged so far
        td = cls(first_day=first, last_day=last, goals=db.goals())
        if first is None:
            return td
        for r in db.daily_totals_range(first, last):
            td.totals[r["day"]] = r
            g = planner.day_grade(r, td.goals)
            if g is not None:
                td.grades[r["day"]] = g.score
                td.grade_reasons[r["day"]] = g.reasons
        rows = db.daily_cost_range(first, last)
        # Ratio of sums, so a big priced day weighs more than a snack.
        priced_kcal = sum(r["priced_kcal"] for r in rows)
        if priced_kcal > 0:
            td.price_per_kcal = sum(r["cost"] for r in rows) / priced_kcal
        rate = td.price_per_kcal or 0.0
        for r in rows:
            d = r["day"]
            if d not in td.totals:         # marked "not fully logged"
                continue
            td.cost_known[d] = r["cost"]
            td.cost_est[d] = r["unpriced_kcal"] * rate
            td.cost[d] = td.cost_known[d] + td.cost_est[d]
            td.unpriced_foods[d] = r["unpriced_foods"]
        return td

    @property
    def empty(self) -> bool:
        return not self.totals

    def all_days(self) -> list[str]:
        return iso_days(self.first_day, self.last_day) if self.first_day else []

    def clamp(self, start: str, end: str) -> tuple[str, str]:
        """``start``/``end`` pulled inside the known history."""
        if not self.first_day:
            return start, end
        return max(start, self.first_day), min(end, self.last_day)

    def logged(self, day: str) -> bool:
        return day in self.totals

    def goal_on(self, key: str, day: str) -> dict | None:
        """The goal for ``key`` as it applies to ``day``: a goal relative to
        energy at that day's own calories (``planner.goals_for``); any other
        goal, or a day without totals, as it is in ``goals``."""
        goal = self.goals.get(key)
        if not goal or goal.get("unit", "g") == "g" or day not in self.totals:
            return goal
        return self.goal_at(key, self.totals[day].get("energy_kcal") or 0.0)

    def goal_at(self, key: str, kcal: float | None) -> dict | None:
        """The goal for ``key`` on a day of ``kcal`` (e.g. a period's mean);
        with no calories to go by, as it is in ``goals``."""
        goal = self.goals.get(key)
        if not goal or goal.get("unit", "g") == "g" or kcal is None:
            return goal
        return planner.goals_for({key: goal}, kcal)[key]

    def value(self, key: str, day: str) -> float | None:
        """One day's value for a nutrient key, ``"grade"`` or ``"cost"`` —
        None when the day wasn't logged (a gap, never a zero), or has no
        grade/price to show."""
        if key == "grade":
            return self.grades.get(day)
        if key == "cost":
            # Known spend plus the estimate for unpriced food; None when
            # nothing could be priced or estimated (no priced food at all
            # in history yet).
            c = self.cost.get(day)
            return c if c else None
        row = self.totals.get(day)
        return None if row is None else (row.get(key) or 0.0)

    def series(self, key: str, start: str, end: str) -> list[float | None]:
        return [self.value(key, d) for d in iso_days(start, end)]

    def logged_days(self, start: str, end: str) -> list[str]:
        return [d for d in iso_days(start, end) if d in self.totals]
