"""Plan-a-day maths that needs no database (nutrition/planner.py)."""
from __future__ import annotations

import pytest

from nutrition import planner
from nutrition.nutrients import NUTRIENT_KEYS, NUTRIENTS


def _goals() -> dict:
    keys = ("unhealthy_low", "healthy_low", "ideal", "healthy_high", "unhealthy_high")
    return {n.key: {"enabled": 1, **dict(zip(keys, n.default_thresholds))}
            for n in NUTRIENTS if n.default_thresholds}


def _food(**kw) -> dict:
    return {"id": 1, "name": "Dinner", "serving_grams": 400.0,
            **{k: float(kw.get(k, 0)) for k in NUTRIENT_KEYS}}


def test_a_suggestion_is_at_most_two_portions():
    # An empty day and one balanced dinner: more of it keeps closing the
    # calorie gap, but nobody eats four dinners at once.
    dinner = _food(energy_kcal=150, protein_g=10, carbs_g=18, fat_g=4, fiber_g=3)
    found = planner.suggest({k: 0.0 for k in NUTRIENT_KEYS}, _goals(), [dinner])
    assert found is not None
    assert found.grams <= planner._MAX_SUGGESTED_PORTIONS * dinner["serving_grams"]


# ----------------------------------------------------------------- day grade

@pytest.fixture()
def v2():
    planner.set_formula("v2")
    yield
    planner.set_formula("classic")


def _ideal_day(**changes) -> dict:
    day = {k: g["ideal"] for k, g in _goals().items()}
    day.update(changes)
    return day


def test_classic_is_the_default_and_unknown_names_fall_back():
    assert planner.formula() == "classic"
    planner.set_formula("nonsense")
    assert planner.formula() == "classic"


def test_a_healthy_day_is_a_ten_in_both_formulas(v2):
    assert planner.day_grade(_ideal_day(), _goals()).score == 10.0
    planner.set_formula("classic")
    assert planner.day_grade(_ideal_day(), _goals()).score == 10.0


def test_formulas_agree_up_to_the_unhealthy_edge(v2):
    goals = _goals()
    edge = _ideal_day(saturated_g=goals["saturated_g"]["unhealthy_high"])
    new = planner.day_grade(edge, goals).score
    planner.set_formula("classic")
    assert planner.day_grade(edge, goals).score == new


def test_v2_keeps_a_bad_day_and_a_terrible_day_apart(v2):
    goals = _goals()                      # saturated fat: healthy to 20, unhealthy from 30
    bad = planner.day_grade(_ideal_day(saturated_g=100), goals).score       # 8 bands over
    terrible = planner.day_grade(_ideal_day(saturated_g=150), goals).score  # 13 bands over
    assert bad - terrible >= 0.4
    planner.set_formula("classic")
    old_bad = planner.day_grade(_ideal_day(saturated_g=100), goals).score
    old_terrible = planner.day_grade(_ideal_day(saturated_g=150), goals).score
    assert old_bad - old_terrible < 0.3          # classic: both sit at the floor
    assert bad > old_bad                         # v2 is the less harsh one past the edge


def test_losses_add_up_to_the_points_lost():
    goals = _goals()
    grade = planner.day_grade(_ideal_day(saturated_g=28, sugar_g=70), goals)
    assert [label for label, _ in grade.losses] == ["Saturated fat", "Sugar"]
    assert sum(points for _, points in grade.losses) == pytest.approx(10 - grade.score, abs=0.11)
    assert planner.day_grade(_ideal_day(), goals).losses == []


@pytest.mark.parametrize("formula", planner.FORMULAS)
def test_a_grade_tells_what_is_short_from_what_is_too_much(formula, v2):
    planner.set_formula(formula)
    goals = _goals()
    lunch = {k: v * 0.4 for k, v in _ideal_day().items()}       # 40% of everything
    grade = planner.day_grade(lunch, goals)
    assert grade.score < 8                                       # as if it were the whole day
    assert grade.short == [label for label, _ in grade.losses]   # all of it can still come in
    assert {"Calories", "Protein", "Fiber"} <= set(grade.short)
    assert grade.at_best == 10.0
    sweet = planner.day_grade(dict(lunch, sugar_g=goals["sugar_g"]["unhealthy_high"]), goals)
    assert "Sugar" in dict(sweet.losses) and "Sugar" not in sweet.short
    assert sweet.score < sweet.at_best < 9                       # eating more won't undo that


def test_over_a_goal_per_1000_kcal_at_breakfast_is_not_too_much_yet():
    goals = _goals()
    goals["salt_g"] = {**goals["salt_g"], "unit": "per_1000_kcal", "stored": {
        "unhealthy_low": 0, "healthy_low": 0, "ideal": 2, "healthy_high": 3,
        "unhealthy_high": 4}}                                    # 6 g on a 2,000 kcal day
    breakfast = {k: v * 0.2 for k, v in _ideal_day().items()}    # 400 kcal
    salty = planner.day_grade(dict(breakfast, salt_g=3), goals)
    assert "Salt" in dict(salty.losses) and salty.at_best == 10.0
    assert planner.day_grade(dict(breakfast, salt_g=8), goals).at_best < 9


def test_equal_thresholds_do_not_collapse_the_grade():
    goals = _goals()
    goals["sugar_g"] = {**goals["sugar_g"], "healthy_high": 50, "unhealthy_high": 50}
    just_over = planner.day_grade(_ideal_day(sugar_g=51), goals).score
    far_over = planner.day_grade(_ideal_day(sugar_g=100), goals).score
    assert 7.5 < just_over < 9          # one band lost, not the whole scale
    assert far_over < just_over
    assert planner.day_grade(_ideal_day(sugar_g=50), goals).score == 10.0


def test_a_day_far_under_the_calorie_floor_looks_partial():
    goals = {"energy_kcal": {"enabled": 1, "unhealthy_low": 2000, "ideal": 3000}}
    assert planner.looks_partial({"energy_kcal": 1725}, goals)
    assert not planner.looks_partial({"energy_kcal": 2400}, goals)
    assert not planner.looks_partial({"energy_kcal": 0}, goals)       # nothing logged
    assert not planner.looks_partial({"energy_kcal": 900}, {})        # no goal, no guess
    off = {"energy_kcal": {"enabled": 0, "unhealthy_low": 2000}}
    assert not planner.looks_partial({"energy_kcal": 900}, off)


def test_short_of_uses_the_goals_as_given_costliest_first():
    goal = {"enabled": 1, "unhealthy_low": 50, "healthy_low": 80, "ideal": 100,
            "healthy_high": 120, "unhealthy_high": 150}
    totals = {"energy_kcal": 500, "protein_g": 52, "fiber_g": 71.5, "fat_g": 90,
              "saturated_g": 0}
    goals = {k: dict(goal) for k in totals}
    goals["protein_g"].update(unit="pct_energy", stored=dict(goal))  # not converted here
    goals["energy_kcal"]["enabled"] = 0
    short = [(n.key, missing) for n, missing in planner.short_of(totals, goals)]
    # saturated fat is under its range but too little of it costs nothing
    assert short == [("protein_g", 28), ("fiber_g", 8.5)]


def _entry(entry_id, food, grams, *, planned=0, customized=0, nutrients_customized=0):
    return {"entry_id": entry_id, "base_id": food, "grams": grams, "planned": planned,
            "customized": customized, "nutrients_customized": nutrients_customized}


def test_a_logged_day_comes_into_a_plan_whole():
    # 20 December: two beers logged as one product, each with its own values
    # and name; the plan had the first and lost the second.
    entries = [_entry(1, 7, 330, nutrients_customized=1),
               _entry(2, 7, 500, nutrients_customized=1),
               _entry(3, 5, 100), _entry(4, 5, 50, planned=1),
               _entry(5, 7, 200),                         # the same food, plain
               _entry(6, 9, 300, customized=1, planned=1)]
    items = planner.items_from_log(entries, in_plan=set())
    assert [(i["food_id"], i["grams"], i["entry_id"]) for i in items] == [
        (5, 150, None), (7, 200, None), (7, 330, 1), (7, 500, 2), (9, 300, 6)]
    assert [i["planned"] for i in items] == [False, False, False, False, True]
    assert sum(i["grams"] for i in items) == sum(e["grams"] for e in entries)


def test_a_food_already_in_the_plan_is_not_loaded_again():
    entries = [_entry(1, 7, 330, nutrients_customized=1), _entry(2, 7, 500,
               nutrients_customized=1), _entry(3, 5, 100)]
    assert planner.items_from_log(entries, in_plan={7, 5}) == []
    assert [i["entry_id"] for i in planner.items_from_log(entries, in_plan={5})] == [1, 2]


def test_what_a_day_misses_counts_each_logged_gram_once():
    beers = [{"food_id": 7, "grams": 330}, {"food_id": 7, "grams": 500}]
    assert planner.missing_from_day(beers, {7: 830}) == []           # both logged
    assert planner.missing_from_day(beers, {}) == [(beers[0], 330), (beers[1], 500)]
    # one bottle there: the first line is covered, the second not at all
    assert planner.missing_from_day(beers, {7: 330}) == [(beers[1], 500)]
    # one food on one line, as before: only what is short
    assert planner.missing_from_day([{"food_id": 5, "grams": 150}], {5: 100}) == [
        ({"food_id": 5, "grams": 150}, 50)]
    assert planner.missing_from_day([{"food_id": 5, "grams": 150}], {5: 149.995}) == []
