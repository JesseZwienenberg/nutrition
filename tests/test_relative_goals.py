"""Goals relative to energy (review I3): a goal per 1,000 kcal or as a share of
energy scales with each day's calories. Goals per day ("g") must behave
exactly as before, in both grade formulas."""
from __future__ import annotations

from datetime import date

import pytest
from nicegui.testing import User

from nutrition import experiments, planner, review
from nutrition.nutrients import NUTRIENT_KEYS, NUTRIENTS, goal_scale, goal_units
from nutrition.trends import stats
from nutrition.trends.data import TrendData
from tests.scenario import day

KEYS = ("unhealthy_low", "healthy_low", "ideal", "healthy_high", "unhealthy_high")


def _goals() -> dict:
    return {n.key: {"enabled": 1, "unit": "g", **dict(zip(KEYS, n.default_thresholds))}
            for n in NUTRIENTS if n.default_thresholds}


def _relative(goals: dict, key: str, unit: str, values: tuple) -> dict:
    """``goals`` with ``key`` set in ``unit``, the way db.goals hands it out."""
    out = dict(goals)
    out[key] = {**goals[key], "unit": unit, "stored": dict(zip(KEYS, values))}
    return planner.goals_for(out, 2000.0)          # as at a 2,000 kcal reference


def _day(kcal: float, **values) -> dict:
    out = {k: 0.0 for k in NUTRIENT_KEYS}
    out.update(energy_kcal=kcal, protein_g=150, carbs_g=250, fat_g=70, fiber_g=30,
               salt_g=4, sugar_g=20)
    out.update(values)
    return out


@pytest.fixture(params=["classic", "v2"])
def formula(request):
    planner.set_formula(request.param)
    yield request.param
    planner.set_formula("classic")


# --- the conversion ---------------------------------------------------------------
def test_units_and_their_scale():
    assert goal_units("energy_kcal") == ("g",)
    assert "pct_energy" in goal_units("saturated_g")
    assert goal_units("fiber_g") == ("g", "per_1000_kcal")      # fibre carries no kcal
    assert goal_scale("fiber_g", "per_1000_kcal", 3500) == 3.5
    assert goal_scale("saturated_g", "pct_energy", 3600) == pytest.approx(4.0)  # 9 kcal/g
    assert goal_scale("protein_g", "pct_energy", 2000) == pytest.approx(5.0)    # 4 kcal/g
    assert goal_scale("fiber_g", "pct_energy", 3000) == 1.0      # not allowed: as grams


def test_goals_in_grams_come_back_untouched():
    goals = _goals()
    assert planner.goals_for(goals, 4000) is goals
    assert planner.day_goals(goals, _day(4000)) is goals


def test_a_relative_goal_follows_the_days_calories():
    goals = _relative(_goals(), "saturated_g", "pct_energy", (0, 0, 8, 10, 13))
    at_2000 = planner.goals_for(goals, 2000)["saturated_g"]
    at_4000 = planner.goals_for(goals, 4000)["saturated_g"]
    assert at_2000["healthy_high"] == pytest.approx(10 * 2000 / 100 / 9)
    assert at_4000["healthy_high"] == pytest.approx(2 * at_2000["healthy_high"])
    assert at_4000["target"] == at_4000["ideal"]
    # converting an already converted set starts from the stored numbers again
    again = planner.goals_for(planner.goals_for(goals, 4000), 2000)["saturated_g"]
    assert again["healthy_high"] == pytest.approx(at_2000["healthy_high"])


# --- the grade --------------------------------------------------------------------
def test_a_relative_goal_grades_like_grams_at_that_days_kcal(formula):
    """The same day graded with "10% of kcal" and with the grams that comes to
    on that day gives the same grade."""
    stored = (0, 0, 8, 10, 13)
    relative = _relative(_goals(), "saturated_g", "pct_energy", stored)
    for kcal, satfat in ((2000, 30), (4000, 30), (4700, 60), (1200, 5)):
        today = _day(kcal, saturated_g=satfat)
        grams = _goals()
        grams["saturated_g"].update(
            {k: v * kcal / 100 / 9 for k, v in zip(KEYS, stored)})
        assert planner.day_grade(today, relative).score == planner.day_grade(today, grams).score
        assert planner.total_penalty(today, relative) == pytest.approx(
            planner.total_penalty(today, grams))


def test_a_big_day_is_not_over_its_limit_by_size_alone(formula):
    """The case from the review: 4,700 kcal with saturated fat at a steady
    10% of energy. In grams (20 g limit) it is far over; as a share it is fine."""
    big = _day(4700, saturated_g=4700 * 0.10 / 9, carbs_g=4700 * .5 / 4,
               fat_g=4700 * .3 / 9, protein_g=4700 * .2 / 4)
    grams = planner.nutrient_penalties(big, _goals())
    relative = planner.nutrient_penalties(
        big, _relative(_goals(), "saturated_g", "pct_energy", (0, 0, 8, 10, 13)))
    assert dict(grams)["saturated_g"] > 1          # past the unhealthy edge
    assert dict(relative)["saturated_g"] == 0      # inside the healthy band


# --- stored and read back -----------------------------------------------------------
def test_a_goal_is_saved_in_its_unit_and_read_in_grams(db):
    db.set_goal("energy_kcal", unhealthy_low=2000, healthy_low=2800, ideal=3500,
                healthy_high=4200, unhealthy_high=5000, enabled=True)
    db.set_goal("saturated_g", unhealthy_low=0, healthy_low=0, ideal=8,
                healthy_high=10, unhealthy_high=13, enabled=True, unit="pct_energy")
    g = db.goals()["saturated_g"]
    assert g["unit"] == "pct_energy" and g["at_kcal"] == 3500
    assert g["stored"]["healthy_high"] == 10
    assert g["healthy_high"] == pytest.approx(10 * 3500 / 100 / 9)   # at the calorie goal
    assert db.goals()["energy_kcal"]["unit"] == "g"
    with pytest.raises(ValueError):
        db.set_goal("fiber_g", unhealthy_low=0, healthy_low=0, ideal=0, healthy_high=0,
                    unhealthy_high=0, enabled=True, unit="pct_energy")


def test_without_a_calorie_goal_the_reference_is_2000(db):
    db.set_goal("fiber_g", unhealthy_low=4, healthy_low=10, ideal=14, healthy_high=20,
                unhealthy_high=30, enabled=True, unit="per_1000_kcal")
    g = db.goals()["fiber_g"]
    assert g["at_kcal"] == 2000 and g["ideal"] == pytest.approx(28)


# --- where a single day is judged -------------------------------------------------
def _sat_fat_relative(db) -> None:
    db.set_goal("saturated_g", unhealthy_low=0, healthy_low=0, ideal=8,
                healthy_high=10, unhealthy_high=13, enabled=True, unit="pct_energy")


def test_trends_judge_each_day_at_its_own_calories(seeded):
    db, _ = seeded
    _sat_fat_relative(db)
    td = TrendData.load(db)
    for d in list(td.totals)[:5]:
        kcal = td.totals[d]["energy_kcal"] or 0
        assert td.goal_on("saturated_g", d)["healthy_high"] == pytest.approx(
            10 * kcal / 100 / 9)
    assert td.goal_on("energy_kcal", day(1)) is td.goals["energy_kcal"]


def test_the_weekly_review_uses_each_days_calories(seeded):
    db, _ = seeded
    _sat_fat_relative(db)
    goals = db.goals()
    start, end = review.week_of(date.today())
    first = review.week_before(start)[0]
    totals = {r["day"]: r for r in db.daily_totals_range(first, day(0))}
    built = review.build(totals, goals, start, end)
    sat = next(w for w in built.nutrients if w.key == "saturated_g")
    for d, status in sat.days.items():
        expected = planner.day_goals(goals, totals[d])["saturated_g"]
        assert status == stats.goal_status(totals[d]["saturated_g"] or 0, expected)[0]


def test_experiments_compare_each_period_at_its_mean_calories():
    goals = _relative(_goals(), "saturated_g", "pct_energy", (0, 0, 8, 10, 13))
    exp = {"start_day": day(7), "end_day": day(1)}
    # Before: 2,500 kcal with 25 g (9% of kcal). During: 4,000 kcal with 40 g (9%).
    totals = {}
    for n in range(8, 15):
        totals[day(n)] = _day(2500, saturated_g=25)
    for n in range(1, 8):
        totals[day(n)] = _day(4000, saturated_g=40)
    row = next(r for r in experiments.report(exp, totals, goals).rows
               if r.key == "saturated_g")
    assert row.moved == "same"
    in_grams = next(r for r in experiments.report(exp, totals, _goals()).rows
                    if r.key == "saturated_g")
    assert in_grams.moved == "further"               # 40 g is further past a 20 g limit


# --- the Goals page ---------------------------------------------------------------
async def test_switching_a_goals_unit_keeps_its_meaning(db, user: User):
    db.set_goal("energy_kcal", unhealthy_low=2000, healthy_low=2800, ideal=3600,
                healthy_high=4200, unhealthy_high=5000, enabled=True)
    db.set_goal("saturated_g", unhealthy_low=0, healthy_low=0, ideal=30,
                healthy_high=40, unhealthy_high=52, enabled=True)
    await user.open("/goals")
    box = next(iter(user.find(marker="goal-unit-saturated_g").elements))
    box.value = "pct_energy"
    g = db.goals()["saturated_g"]
    assert g["unit"] == "pct_energy"
    assert g["stored"]["healthy_high"] == pytest.approx(10.0)      # 40 g of 3,600 kcal
    assert g["healthy_high"] == pytest.approx(40.0)                # same grams there
    await user.should_see(marker="goal-grams-saturated_g")
    box.value = "g"
    assert db.goals()["saturated_g"]["healthy_high"] == pytest.approx(40.0)


async def test_calories_have_no_unit_choice(db, user: User):
    await user.open("/goals")
    await user.should_not_see(marker="goal-unit-energy_kcal")
    await user.should_see(marker="goal-unit-fiber_g")


def test_range_stops_place_the_five_thresholds_on_the_bar():
    from nutrition.pages.goals import range_stops
    v = dict(unhealthy_low=40, healthy_low=80, ideal=120, healthy_high=180,
             unhealthy_high=220)
    stops = range_stops(v)
    assert stops == sorted(stops) and 0 < stops[0] and stops[-1] < 100
    assert stops[0] == round(100 - stops[-1], 1)          # the same piece beyond each end
    assert range_stops({**v, "healthy_low": 130}) is None  # not in order: no bar
    assert range_stops(dict.fromkeys(v, 0)) is None
    # a limit that starts at zero (sugar) still has a bar
    assert range_stops(dict(unhealthy_low=0, healthy_low=0, ideal=20, healthy_high=40,
                            unhealthy_high=60)) is not None


async def test_goals_show_a_bar_and_five_named_boxes_per_nutrient(seeded, user: User):
    await user.open("/goals")
    for key in ("energy_kcal", "protein_g", "fiber_g"):
        await user.should_see(marker=f"goal-bar-{key}")
        for threshold in ("unhealthy_low", "healthy_low", "ideal", "healthy_high",
                          "unhealthy_high"):
            box, = user.find(marker=f"goal-{key}-{threshold}").elements
            assert threshold.replace("_", " ") in box.props["aria-label"]
    bar, = user.find(marker="goal-bar-protein_g").elements
    assert "linear-gradient" in bar.style["background"]
