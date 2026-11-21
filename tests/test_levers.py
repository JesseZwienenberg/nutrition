"""Which foods move the day grade (nutrition/levers.py)."""
from __future__ import annotations

import pytest

from nutrition import levers, planner
from nutrition.nutrients import NUTRIENT_KEYS, NUTRIENTS

KEYS = ("unhealthy_low", "healthy_low", "ideal", "healthy_high", "unhealthy_high")
GOALS = {n.key: {"enabled": 1, **dict(zip(KEYS, n.default_thresholds))}
         for n in NUTRIENTS if n.default_thresholds}
IDEAL = {k: (GOALS[k]["ideal"] if k in GOALS else 0.0) for k in NUTRIENT_KEYS}


def _row(day, name, grams, fid=1, group=None, **per100):
    return {"day": day, "grams": grams, "meal": None,
            "food": {"id": fid, "name": name, "group_name": group},
            "per100": {k: float(per100.get(k, 0)) for k in NUTRIENT_KEYS}}


def test_by_food_adds_up_per_day_and_groups_variations():
    rows = [_row("d1", "Jong", 50, fid=1, group="Kaas", saturated_g=20),
            _row("d1", "Oud", 50, fid=2, group="Kaas", saturated_g=24),
            _row("d2", "Jong", 100, fid=1, group="Kaas", saturated_g=20),
            _row("d1", "Appel", 150, fid=3, sugar_g=10)]
    foods = levers.by_food(rows)
    assert set(foods) == {"Kaas", "Appel"}
    assert foods["Kaas"]["days"]["d1"]["saturated_g"] == pytest.approx(22)
    assert foods["Kaas"]["days"]["d2"]["saturated_g"] == pytest.approx(20)
    assert foods["Appel"]["days"]["d1"]["sugar_g"] == pytest.approx(15)


def _history():
    """Ten days. Cookies (30 g saturated fat) on the first five push the day to
    50 g, far over the limit; an apple on every day changes nothing."""
    totals, rows = {}, []
    for i in range(10):
        day = f"2026-01-{i + 1:02d}"
        totals[day] = dict(IDEAL)
        rows.append(_row(day, "Appel", 150, fid=3))
        if i < 5:
            totals[day]["saturated_g"] = IDEAL["saturated_g"] + 30
            rows.append(_row(day, "Koekjes", 100, fid=7, saturated_g=30))
    return totals, levers.by_food(rows)


def test_the_lever_is_the_food_that_costs_points():
    totals, foods = _history()
    found = levers.levers(totals, foods, GOALS, min_days=5)
    assert [lever.name for lever in found] == ["Koekjes", "Appel"]
    cookies, apple = found
    assert cookies.days == 5 and apple.days == 10 and apple.gain == 0
    # exactly what the grade formula says: half the cookies on 5 of 10 days
    bad = planner.day_grade(totals["2026-01-01"], GOALS).score
    better = planner.day_grade({**totals["2026-01-01"],
                                "saturated_g": IDEAL["saturated_g"] + 15}, GOALS).score
    assert cookies.gain == pytest.approx((better - bad) * 5 / 10)
    assert levers.levers(totals, foods, GOALS, min_days=6)[0].name == "Appel"


def test_companions_compare_days_with_and_without():
    totals, foods = _history()
    grades = {d: planner.day_grade(t, GOALS).score for d, t in totals.items()}
    found = levers.companions(grades, foods, min_days=5)
    assert [c.name for c in found] == ["Koekjes"]       # the apple is on every day
    assert found[0].with_avg < found[0].without_avg == 10.0
    assert found[0].diff == pytest.approx(found[0].with_avg - 10.0)


def test_nothing_logged_gives_nothing():
    assert levers.levers({}, {}, GOALS) == []
    assert levers.companions({}, {}) == []


def test_foods_always_eaten_together_share_one_line():
    totals, foods = _history()
    foods["Melk"] = {"food_id": 9, "days": dict(foods["Koekjes"]["days"])}
    grades = {d: planner.day_grade(t, GOALS).score for d, t in totals.items()}
    found = levers.companions(grades, foods, min_days=5)
    assert [c.name for c in found] == ["Koekjes (+1 eaten with it)"]
