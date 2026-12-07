"""The read-only tool layer for a future assistant (nutrition/assistant.py)."""
from __future__ import annotations

import inspect
import json

import pytest

from nutrition import assistant
from tests.scenario import day


def test_every_tool_is_described_and_its_schema_matches_the_function():
    assert {t["name"] for t in assistant.TOOLS} == set(assistant._FUNCTIONS)
    for tool in assistant.TOOLS:
        fn = assistant._FUNCTIONS[tool["name"]]
        params = [p for p in inspect.signature(fn).parameters if p != "db"]
        assert sorted(tool["input_schema"]["properties"]) == sorted(params)
        assert tool["description"]
    json.dumps(assistant.TOOLS)                       # plain data, ready to send


def test_day_summary_matches_the_day(seeded):
    db, ids = seeded
    logged = db.daily_totals_range(day(30), day(1))[-1]["day"]
    out = assistant.call(db, "day_summary", {"day": logged})
    assert out["totals"]["energy_kcal"] == pytest.approx(
        db.totals_for_day(logged)["energy_kcal"], abs=0.06)
    assert len(out["entries"]) == len(db.entries_for_day(logged))
    assert sum(e["energy_kcal"] for e in out["entries"]) == pytest.approx(
        out["totals"]["energy_kcal"], abs=0.1 * len(out["entries"]))
    assert out["not_fully_logged"] is False
    json.dumps(out)
    empty = assistant.call(db, "day_summary", {"day": "2031-01-01"})
    assert empty["entries"] == [] and empty["grade"] is None


def test_period_summary_and_daily_values_agree(seeded):
    db, _ = seeded
    period = assistant.call(db, "period_summary", {"start": day(30), "end": day(1)})
    values = assistant.call(db, "daily_values", {
        "nutrient": "protein_g", "start": day(30), "end": day(1)})["values"]
    assert period["logged_days"] == len(values) > 0
    assert period["average_per_day"]["protein_g"] == pytest.approx(
        sum(values.values()) / len(values), abs=0.1)
    partial = next(iter(values))
    db.set_day_partial(partial, True)                 # left out, like everywhere
    again = assistant.call(db, "period_summary", {"start": day(30), "end": day(1)})
    assert again["logged_days"] == period["logged_days"] - 1
    assert assistant.call(db, "period_summary",
                          {"start": "2031-01-01", "end": "2031-01-05"})["logged_days"] == 0


def test_top_contributors_add_up_and_split_meals(seeded):
    db, ids = seeded
    out = assistant.call(db, "top_contributors", {
        "nutrient": "protein_g", "start": day(30), "end": day(0), "limit": 50})
    assert out["foods"] == sorted(out["foods"], key=lambda f: -f["amount"])
    assert sum(f["amount"] for f in out["foods"]) == pytest.approx(
        out["total"], abs=0.1 * len(out["foods"]) + 0.1)
    assert ids["meal_wrap"] not in {f["food_id"] for f in out["foods"]}
    assert len(assistant.call(db, "top_contributors", {
        "nutrient": "protein_g", "start": day(30), "limit": 1})["foods"]) == 1


def test_search_goals_nutrients_and_weight(seeded):
    db, ids = seeded
    found = assistant.call(db, "search_foods", {"query": "chick"})
    assert ids["chicken"] in {f["food_id"] for f in found["foods"]}
    assert found["foods"][0]["per_100g"]["protein_g"] > 0
    # The portion comes from the food's serving size (propose_log relies on it
    # when no amount was given), so it is never empty for a food that has one.
    wrap = assistant.call(db, "search_foods", {"query": "tortilla wrap"})["foods"]
    assert {f["food_id"]: f["portion_g"] for f in wrap}[ids["wrap"]] == 60
    assert {"key", "label", "unit", "aim"} <= set(
        assistant.call(db, "list_nutrients")["nutrients"][0])
    goals = assistant.call(db, "get_goals")
    assert goals["grade_formula"] in ("classic", "v2")
    assert all(g["unhealthy_low"] <= g["unhealthy_high"] for g in goals["goals"])
    db.set_weight(day(2), 80.26)
    assert assistant.call(db, "weight_log", {"start": day(5)})["weigh_ins"] == [
        {"day": day(2), "kg": 80.3}]


def test_bad_input_is_an_error_not_an_exception(seeded):
    db, _ = seeded
    for name, args in [
            ("delete_everything", {}),
            ("day_summary", {"day": "last tuesday"}),
            ("day_summary", {"date": day(1)}),
            ("daily_values", {}),
            ("daily_values", {"nutrient": "vibes"}),
            ("period_summary", {"start": day(1), "end": day(5)}),
            ("period_summary", {"start": "2020-01-01", "end": day(0)}),
            ("top_contributors", {"nutrient": "protein_g", "limit": "many"})]:
        assert "error" in assistant.call(db, name, args), (name, args)


def test_the_tools_do_not_write(seeded):
    db, _ = seeded
    source = inspect.getsource(assistant)
    for verb in ("INSERT", "UPDATE ", "DELETE", "db.set_", "db.add_", "db.delete_",
                 "upsert", "db.execute"):
        assert verb not in source, verb


def test_weekday_averages_group_the_daily_values(seeded):
    from datetime import date
    db, _ = seeded
    out = assistant.call(db, "weekday_averages", {
        "nutrient": "energy_kcal", "start": day(30), "end": day(1)})
    values = assistant.call(db, "daily_values", {
        "nutrient": "energy_kcal", "start": day(30), "end": day(1)})["values"]
    assert out["days"] == len(values) == sum(w["days"] for w in out["weekdays"])
    assert [w["weekday"] for w in out["weekdays"]][0] == "Monday" and len(out["weekdays"]) == 7
    assert out["overall_mean"] == pytest.approx(sum(values.values()) / len(values), abs=0.06)
    for i, w in enumerate(out["weekdays"]):
        mine = [v for d, v in values.items() if date.fromisoformat(d).weekday() == i]
        if mine:
            assert w["mean"] == pytest.approx(sum(mine) / len(mine), abs=0.06)
        else:
            assert w["mean"] is None and w["median"] is None and w["days"] == 0
    assert "error" in assistant.call(db, "weekday_averages", {})


# --- the planner, habits, money, experiments and energy use (look-ups added later)
def _history(db, ids, days: int = 30) -> None:
    """Fully logged days with a different mix every day (as in test_cards)."""
    for n in range(1, days + 1):
        db.add_entry(day(n), ids["chicken"], 100 + 20 * (n % 4))
        db.add_entry(day(n), ids["oats"], 40 + 10 * (n % 3))
        if n % 2:
            db.add_entry(day(n), ids["milk"], 250)


def test_suggestions_are_the_planners_and_count_planned_food(seeded):
    from nutrition import planner
    db, ids = seeded
    out = assistant.call(db, "suggest_additions", {"limit": 3})
    json.dumps(out)
    assert out["day"] == day(0) and out["counted"] == "eaten and planned"
    rows = db.entries_for_day(day(0), include_planned=True)
    totals = assistant._summed(rows)
    goals = db.goals()
    planned = {r["base_id"] for r in rows if r["planned"]}
    expected = planner.best_additions(totals, goals,
                                      assistant._planner_foods(db, planned), n=3)
    assert [s["food_id"] for s in out["suggestions"]] == [s.food["id"] for s in expected]
    assert out["grade_now"] == round(planner.day_grade(totals, goals).score, 1)
    for s in out["suggestions"]:
        assert s["food_id"] not in planned                  # planned food is not offered again
        assert s["food_id"] != ids["estimate"]              # never an estimate
        assert s["grade_with_it"] >= out["grade_now"]
        assert s["helps"]
    for key in db.goals():
        db.set_goal(key, **{k: v for k, v in db.goals()[key].items()
                            if k in ("unhealthy_low", "healthy_low", "ideal",
                                     "healthy_high", "unhealthy_high")}, enabled=False)
    off = assistant.call(db, "suggest_additions", {})
    assert off["suggestions"] == [] and "goals" in off["why"]


def test_plan_day_is_the_planners_best_plan(seeded):
    from nutrition import planner
    db, ids = seeded
    out = assistant.call(db, "plan_day", {"day": "2031-01-01"})   # an empty day ahead
    json.dumps(out)
    expected = planner.compute_best_plan(assistant._summed([]), db.goals(),
                                         assistant._planner_foods(db, set()),
                                         None, None, None)
    assert [p["food_id"] for p in out["plan"]] == [i.food["id"] for i in expected]
    assert out["plan"], "a day with nothing in it has room for a plan"
    assert out["already_counted"] == {"entries": 0, "planned": 0, "kcal": 0.0}
    assert out["grade_with_plan"] is not None
    for p in out["plan"]:
        assert p["portions"] is None or p["portions"] == int(p["portions"])
    # today counts what is planned: its plan never repeats a planned food
    today = assistant.call(db, "plan_day", {})
    planned = {r["base_id"] for r in db.entries_for_day(day(0), include_planned=True)
               if r["planned"]}
    assert not planned & {p["food_id"] for p in today["plan"]}
    assert today["already_counted"]["planned"] == len(planned)


def test_grade_levers_are_the_trends_section(seeded):
    from nutrition import levers
    db, ids = seeded
    _history(db, ids)
    out = assistant.call(db, "grade_levers", {})
    json.dumps(out)
    assert out["end"] == day(1) and out["start"] == day(assistant.ANALYSIS_DAYS)
    totals = {r["day"]: r for r in db.daily_totals_range(out["start"], out["end"])}
    found = levers.levers(totals, levers.by_food(
        db.expanded_entries(out["start"], out["end"])), db.goals())
    named = {x.name for x in found}
    listed = out["half_as_much_would_raise_grade"] + out["half_as_much_would_lower_grade"]
    assert listed and {x["food"] for x in listed} <= named
    assert all(x["days_eaten"] >= levers.MIN_DAYS for x in listed)
    assert all(x["average_grade_change"] > 0 for x in out["half_as_much_would_raise_grade"])
    assert out["fully_logged_days"] == len(totals)


def test_meal_times_need_enough_days_with_times(seeded):
    db, ids = seeded
    early = assistant.call(db, "meal_times", {})
    assert "why" in early and "median_first_bite" not in early
    for n in range(1, 7):
        breakfast = db.add_entry(day(n), ids["oats"], 50)
        dinner = db.add_entry(day(n), ids["chicken"], 150)
        db.set_entry_time(breakfast, "08:00")
        db.set_entry_time(dinner, "19:00")
    out = assistant.call(db, "meal_times", {})
    json.dumps(out)
    assert out["days_with_times"] == 6
    assert out["median_first_bite"] == "08:00" and out["median_last_bite"] == "19:00"
    assert out["median_eating_window_hours"] == 11
    assert set(out["kcal_per_day_by_hour"]) == {"08:00", "19:00"}


def test_kinds_of_day_and_notes(seeded):
    from nutrition import day_notes, daytypes
    db, ids = seeded
    db.set_day_kind(day(2), "Training")
    db.set_day_kind(day(7), "Training")
    out = assistant.call(db, "kinds_of_day", {"start": day(10)})
    json.dumps(out)
    training = next(k for k in out["kinds"] if k["kind"] == "Training")
    assert training["days"] == 2
    assert out["kinds"][-1]["kind"] == daytypes.UNLABELLED
    day_notes.set_note(db, day(3), "pizza with friends")
    day_notes.set_note(db, day(1), "two beers")
    day_notes.set_note(db, day(60), "long ago")
    found = assistant.call(db, "notes", {})["notes"]
    assert [n["day"] for n in found] == [day(1), day(3)]          # newest first, 30 days
    assert assistant.call(db, "day_summary", {"day": day(3)})["note"] == "pizza with friends"
    assert assistant.call(db, "day_summary", {"day": day(4)})["note"] is None


def test_price_ranking_is_value_for_money(seeded):
    from nutrition.db import price_per_100g
    db, ids = seeded
    out = assistant.call(db, "price_ranking", {"nutrient": "protein_g"})
    json.dumps(out)
    values = [f["amount_per_euro"] for f in out["foods"]]
    assert values == sorted(values, reverse=True) and values
    chicken = next(f for f in out["foods"] if f["food_id"] == ids["chicken"])
    food = db.get_food(ids["chicken"])
    assert chicken["price_per_100g"] == round(price_per_100g(food), 2)
    assert chicken["amount_per_euro"] == pytest.approx(
        food["protein_g"] / price_per_100g(food), abs=0.06)
    assert ids["estimate"] not in {f["food_id"] for f in out["foods"]}
    assert out["foods_without_a_price"] > 0
    assert "error" in assistant.call(db, "price_ranking", {})


def test_food_costs_leave_out_days_not_fully_logged(seeded):
    db, ids = seeded
    out = assistant.call(db, "food_costs", {"start": day(10)})
    json.dumps(out)
    days = db.daily_cost_range(day(10), day(1))
    assert out["logged_days"] == len(days)
    assert out["spent_on_priced_foods"] == round(sum(d["cost"] for d in days), 2)
    assert out["spent_most_on"][0]["spent"] >= out["spent_most_on"][-1]["spent"]
    assert ids["banana"] in {f["food_id"] for f in out["eaten_most_without_a_price"]}
    db.set_day_partial(days[0]["day"], True)
    again = assistant.call(db, "food_costs", {"start": day(10)})
    assert again["logged_days"] == out["logged_days"] - 1


def test_experiments_give_the_pages_result(seeded):
    db, ids = seeded
    assert assistant.call(db, "experiments", {}) == {"experiments": []}
    _history(db, ids)
    first = db.add_experiment("More oats", day(14), day(1), "", ids["oats"])
    later = db.add_experiment("Next month", day(-5), day(-30))
    out = assistant.call(db, "experiments", {})
    json.dumps(out)
    assert {e["experiment_id"]: e["status"] for e in out["experiments"]} == {
        first: "ended", later: "not started"}
    result = out["result"]
    assert result["experiment_id"] == first and result["enough"] is True
    assert result["experiment"]["followed_food"] == "Oats"
    assert "daily_grade" in result and result["nutrients"]
    assert assistant.call(db, "experiments", {"experiment_id": first})["result"][
        "experiment_id"] == first
    assert "error" in assistant.call(db, "experiments", {"experiment_id": 999})
    assert "error" in assistant.call(db, "experiments", {"experiment_id": "x"})


def test_energy_use_is_the_weight_pages_estimate(seeded):
    from nutrition import body
    db, ids = seeded
    assert assistant.call(db, "energy_use", {})["ok"] is False
    _history(db, ids, days=40)
    for n in range(0, 36, 3):
        db.set_weight(day(n), 80 + 0.02 * n)                 # slowly losing weight
    out = assistant.call(db, "energy_use", {})
    json.dumps(out)
    assert out["ok"] is True
    weights = db.weights(day(body.WINDOW_DAYS), day(0))
    intake = {r["day"]: r["energy_kcal"]
              for r in db.daily_totals_range(day(body.WINDOW_DAYS), day(1))}
    expected = body.energy_estimate(weights, intake)
    assert out["energy_use_kcal_per_day"] == round(expected["expenditure"])
    assert out["interval_95"][0] <= out["energy_use_kcal_per_day"] <= out["interval_95"][1]
    assert out["weight_change_kg_per_week"] < 0
