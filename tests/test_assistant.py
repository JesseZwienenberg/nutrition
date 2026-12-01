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
