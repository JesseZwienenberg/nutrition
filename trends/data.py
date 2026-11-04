"""TrendData: every day's totals, grade and cost across all of history,
loaded once per page so changing the selected range only re-slices in
memory instead of re-querying."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .. import planner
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
    cost: dict[str, float] = field(default_factory=dict)
    unknown_cost: dict[str, int] = field(default_factory=dict)
    # kcal / protein of just the priced entries, for cost-per ratios
    priced_kcal: dict[str, float] = field(default_factory=dict)
    priced_protein: dict[str, float] = field(default_factory=dict)

    @classmethod
    def load(cls, db: NutritionDB) -> "TrendData":
        last = (date.today() - timedelta(days=1)).isoformat()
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
        for r in db.daily_cost_range(first, last):
            td.cost[r["day"]] = r["cost"]
            td.unknown_cost[r["day"]] = r["unknown"]
            td.priced_kcal[r["day"]] = r["priced_kcal"]
            td.priced_protein[r["day"]] = r["priced_protein"]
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

    def value(self, key: str, day: str) -> float | None:
        """One day's value for a nutrient key, ``"grade"`` or ``"cost"`` —
        None when the day wasn't logged (a gap, never a zero), or has no
        grade/price to show."""
        if key == "grade":
            return self.grades.get(day)
        if key == "cost":
            # A logged day with nothing priced is unknown, not free.
            c = self.cost.get(day)
            return c if c else None
        row = self.totals.get(day)
        return None if row is None else (row.get(key) or 0.0)

    def series(self, key: str, start: str, end: str) -> list[float | None]:
        return [self.value(key, d) for d in iso_days(start, end)]

    def logged_days(self, start: str, end: str) -> list[str]:
        return [d for d in iso_days(start, end) if d in self.totals]
