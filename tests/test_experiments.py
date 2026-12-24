"""Experiments: storage (db) and the before/during report (experiments.py)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from nutrition import experiments

GOALS = {
    "energy_kcal": {"enabled": 1, "unhealthy_low": 1500, "healthy_low": 1900,
                    "ideal": 2200, "healthy_high": 2500, "unhealthy_high": 3000},
    "sugar_g": {"enabled": 1, "unhealthy_low": 0, "healthy_low": 0, "ideal": 30,
                "healthy_high": 60, "unhealthy_high": 90},
    "fiber_g": {"enabled": 0, "unhealthy_low": 0, "healthy_low": 0, "ideal": 30,
                "healthy_high": 60, "unhealthy_high": 90},
}
START = date(2026, 11, 2)


def _d(offset: int) -> str:
    return (START + timedelta(days=offset)).isoformat()


def test_experiments_are_stored_listed_ended_and_deleted(seeded):
    db, ids = seeded
    assert db.experiments() == []
    first = db.add_experiment(" No cookies ", "2026-11-02", "2026-11-15",
                              note="", food_id=ids["chicken"])
    second = db.add_experiment("More protein", "2026-11-16", "2026-11-29", "at lunch")
    rows = db.experiments()
    assert [r["id"] for r in rows] == [second, first]              # latest start first
    assert rows[1] == {"id": first, "name": "No cookies", "start_day": "2026-11-02",
                       "end_day": "2026-11-15", "note": None, "food_id": ids["chicken"],
                       "design": "before_after", "seed": None}
    db.end_experiment(first, "2026-11-10")
    db.end_experiment(second, "2026-01-01")                        # never before the start
    ends = {r["id"]: r["end_day"] for r in db.experiments()}
    assert ends == {first: "2026-11-10", second: "2026-11-16"}
    with pytest.raises(ValueError):
        db.add_experiment("Backwards", "2026-11-10", "2026-11-01")
    with pytest.raises(ValueError):
        db.add_experiment("  ", "2026-11-10", "2026-11-11")
    db.delete_experiment(first)
    assert [r["id"] for r in db.experiments()] == [second]


def test_food_grams_by_day_adds_foods_and_counts_meals(seeded):
    from tests.scenario import day
    db, ids = seeded
    alone = db.food_grams_by_day([ids["chicken"]], day(30), day(0))
    assert alone and all(g > 0 for g in alone.values())
    both = db.food_grams_by_day([ids["chicken"], ids["lettuce"]], day(30), day(0))
    lettuce = db.food_grams_by_day([ids["lettuce"]], day(30), day(0))
    for d in set(alone) | set(lettuce):
        assert both[d] == pytest.approx(alone.get(d, 0) + lettuce.get(d, 0))
    assert db.food_grams_by_day([], day(30), day(0)) == {}


def test_baseline_is_the_same_length_right_before():
    assert experiments.baseline("2026-11-02", "2026-11-15") == ("2026-10-19", "2026-11-01")
    assert experiments.baseline("2026-11-02", "2026-11-02") == ("2026-11-01", "2026-11-01")


def test_welch_interval():
    same = experiments.welch([10, 10, 10], [7, 7, 7])
    assert same == (-3, -3, -3)
    diff, low, high = experiments.welch([10, 12, 14, 16], [20, 22, 24, 26])
    assert diff == pytest.approx(10) and low < 10 < high
    # equal variances, n=4 each: df = 6, t = 2.45, se = sqrt(2 * (20/3) / 4)
    assert high - diff == pytest.approx(2.45 * (2 * (20 / 3) / 4) ** 0.5)
    assert experiments.welch([1, 2], [1, 2, 3]) is None
    wide = experiments.welch([0, 50, 100], [10, 60, 110])
    assert wide[1] < 0 < wide[2]


def test_report_before_against_during():
    exp = {"start_day": _d(0), "end_day": _d(6)}
    totals = {_d(i - 7): {"energy_kcal": 2200, "sugar_g": 100 + i, "fiber_g": 9}
              for i in range(7)}
    totals.update({_d(i): {"energy_kcal": 2200, "sugar_g": 40 + i, "fiber_g": 9}
                   for i in range(7)})
    food = {_d(-3): 80.0, _d(-1): 40.0}
    r = experiments.report(exp, totals, GOALS, today=START + timedelta(days=20),
                           food_grams=food)
    assert (r.state, r.length, r.day_number) == ("finished", 7, 7)
    assert (r.baseline_start, r.baseline_end) == (_d(-7), _d(-1))
    assert (r.days_before, r.days_during) == (7, 7)
    assert [row.key for row in r.rows] == ["energy_kcal", "sugar_g"]     # goals that are on
    sugar = r.rows[1]
    assert (sugar.before, sugar.during) == (pytest.approx(103), pytest.approx(43))
    assert sugar.interval[0] == pytest.approx(-60) and sugar.clear
    assert sugar.moved == "closer"
    energy = r.rows[0]
    assert energy.interval == (0, 0, 0) and not energy.clear and energy.moved == "same"
    assert r.grade_during > r.grade_before and r.daily.moved == "closer"
    assert r.food.before == pytest.approx(120 / 7) and r.food.during == 0
    assert r.food.interval[0] == pytest.approx(-120 / 7)


def test_a_running_experiment_counts_only_finished_days():
    exp = {"start_day": _d(0), "end_day": _d(13)}
    totals = {_d(i): {"energy_kcal": 2000 + i} for i in range(-14, 14)}
    r = experiments.report(exp, totals, GOALS, today=START + timedelta(days=4))
    assert (r.state, r.day_number, r.days_during, r.days_before) == ("running", 5, 4, 14)
    assert r.rows[0].interval is not None and r.food is None
    early = experiments.report(exp, totals, GOALS, today=START + timedelta(days=1))
    assert early.days_during == 1 and early.rows[0].interval is None     # too few days
    planned = experiments.report(exp, totals, GOALS, today=START - timedelta(days=3))
    assert (planned.state, planned.day_number, planned.days_during) == ("planned", 0, 0)
    assert planned.grade_during is None and planned.rows[0].during is None
    empty = experiments.report(exp, {}, GOALS, today=START + timedelta(days=30))
    assert empty.daily is None and empty.grade_before is None
