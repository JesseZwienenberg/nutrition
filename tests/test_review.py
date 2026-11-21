"""The weekly review (nutrition/review.py)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from nutrition import review

GOALS = {
    "energy_kcal": {"enabled": 1, "unhealthy_low": 1500, "healthy_low": 1900,
                    "ideal": 2200, "healthy_high": 2500, "unhealthy_high": 3000},
    "protein_g": {"enabled": 1, "unhealthy_low": 50, "healthy_low": 90, "ideal": 120,
                  "healthy_high": 180, "unhealthy_high": 250},
    "sugar_g": {"enabled": 1, "unhealthy_low": 0, "healthy_low": 0, "ideal": 30,
                "healthy_high": 60, "unhealthy_high": 90},
    "sodium_mg": {"enabled": 1, "unhealthy_low": 0, "healthy_low": 0, "ideal": 1500,
                  "healthy_high": 2300, "unhealthy_high": 3000},   # hidden: salt covers it
    "fiber_g": {"enabled": 0, "unhealthy_low": 0, "healthy_low": 0, "ideal": 30,
                "healthy_high": 60, "unhealthy_high": 90},
}
MONDAY = date(2026, 11, 9)


def _d(offset: int) -> str:
    return (MONDAY + timedelta(days=offset)).isoformat()


def _day(kcal=2200, protein=120, sugar=30) -> dict:
    return {"energy_kcal": kcal, "protein_g": protein, "sugar_g": sugar, "fiber_g": 5}


def test_weeks_run_monday_to_sunday():
    assert review.week_of(date(2026, 11, 21)) == ("2026-11-16", "2026-11-22")
    assert review.last_full_week(date(2026, 11, 21)) == ("2026-11-09", "2026-11-15")
    assert review.last_full_week(date(2026, 11, 16)) == ("2026-11-09", "2026-11-15")
    assert review.last_full_week(date(2026, 11, 15)) == ("2026-11-02", "2026-11-08")
    assert review.week_before("2026-11-09") == ("2026-11-02", "2026-11-08")


def test_a_week_against_the_week_before():
    totals = {_d(i): _day() for i in range(7)}
    totals[_d(2)] = _day(sugar=140)                       # one bad day this week
    totals.update({_d(i - 7): _day(protein=60) for i in range(5)})   # last week: low protein
    r = review.build(totals, GOALS, _d(0), _d(6))
    assert (r.days, r.days_before) == (7, 5)
    assert r.grade is not None and r.grade_before is not None
    assert r.worst_day == _d(2) and r.worst_reason == "Sugar"
    assert r.best_day == _d(0)                             # first of the tied best days
    assert [w.key for w in r.nutrients] == ["energy_kcal", "protein_g", "sugar_g"]
    protein = next(w for w in r.nutrients if w.key == "protein_g")
    assert (protein.in_range, protein.in_range_before) == (7, 0)
    assert protein.now == pytest.approx(120) and protein.before == pytest.approx(60)
    assert r.went_well is protein                          # 7 days gained
    assert r.to_watch.key == "sugar_g" and r.to_watch.in_range == 6


def test_without_a_week_before_and_with_nothing_logged():
    r = review.build({_d(i): _day(sugar=140) for i in range(3)}, GOALS, _d(0), _d(6))
    assert r.days == 3 and r.days_before == 0 and r.grade_before is None
    assert r.went_well.key == "energy_kcal"                # steadiest, no comparison
    assert r.to_watch.key == "sugar_g" and r.to_watch.status[0] == "limit"
    empty = review.build({}, GOALS, _d(0), _d(6))
    assert empty.days == 0 and empty.grade is None and empty.best_day is None
    assert empty.went_well is None and empty.to_watch is None
    assert all(w.now is None for w in empty.nutrients)


def test_a_perfect_week_has_nothing_to_watch():
    r = review.build({_d(i): _day() for i in range(7)}, GOALS, _d(0), _d(6))
    assert r.to_watch is None and r.went_well is not None
