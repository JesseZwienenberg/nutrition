"""Food against training (trainingfood.py): which day is what, eating back,
a rest day after training, fuel before a session, the query and the page."""
from __future__ import annotations

import json
from datetime import datetime

import pytest
from nicegui.testing import User

from nutrition import clock, garmin, trainingfood
from tests.test_activities import stored, workout


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def watch_day(day: str, active: float | None = 400.0, steps: int | None = 8000) -> dict:
    return {"day": day, "active_kcal": active, "resting_kcal": 1900.0, "steps": steps,
            "resting_hr": 52}


def total(day: str, kcal: float) -> dict:
    return {"day": day, "energy_kcal": kcal, "carbs_g": kcal / 10, "protein_g": 120.0}


def d(n: int) -> str:
    return f"2026-12-{n:02d}"


def test_training_rest_and_neither():
    days = [watch_day(d(n)) for n in range(18, 25)]
    workouts = [workout(1, f"{d(19)} 18:00:00", "padel"),
                workout(2, f"{d(20)} 12:00:00", "walking"),
                workout(3, f"{d(22)} 12:00:00", "walking"),
                workout(4, f"{d(22)} 18:00:00", "running"),
                workout(5, f"{d(24)} 08:00:00", "running")]           # today
    assert trainingfood.kinds(days, workouts, d(19), d(24)) == {
        d(19): "training", d(21): "rest", d(22): "training", d(23): "rest"}


def test_eating_back():
    days = [watch_day(d(n), 200.0 + (400.0 if n % 2 else 0)) for n in range(10, 22)]
    kind = {d(n): "training" if n % 2 else "rest" for n in range(10, 22)}
    # he eats back half of what the watch counts as active, that same day
    totals = {d(n): total(d(n), 2500 + 0.5 * days[n - 10]["active_kcal"])
              for n in range(10, 22)}
    del totals[d(13)]                                           # not fully logged
    back = trainingfood.eating_back(days, kind, totals, d(22))
    assert (back["training"], back["rest"]) == (5, 6)
    kcal, following = back["compared"][0], back["compared"][1]
    assert kcal.key == "energy_kcal" and kcal.difference[0] == pytest.approx(200.0)
    assert kcal.clear
    assert following.key == "next_kcal" and following.difference[0] < 0
    assert back["same_day"].per[0] == pytest.approx(50.0)       # 50 kcal per 100
    assert back["next_day"].points == 9                         # no day after a gap
    few = trainingfood.eating_back(days[:3], {d(10): "rest", d(11): "training"},
                                   totals, d(22))
    assert few["same_day"].per is None and not few["compared"][0].enough
    assert trainingfood.eating_back([], {}, {}, d(22))["same_day"] is None


def test_today_is_never_the_day_after():
    days = [watch_day(d(22)), watch_day(d(23))]
    totals = {d(22): total(d(22), 2500), d(23): total(d(23), 2700),
              d(24): total(d(24), 900)}
    back = trainingfood.eating_back(days, {d(22): "rest", d(23): "training"}, totals, d(24))
    assert back["next_day"].points == 1                         # only the 22nd has one


def test_only_rest_days_are_compared_for_moving():
    kind = {d(10): "training", d(11): "rest", d(12): "rest", d(13): "training",
            d(14): "training", d(15): "rest", d(16): "rest", d(17): "rest"}
    days = [watch_day(d(n), steps=6000 if n in (11, 15) else 9000) for n in range(10, 18)]
    moved = trainingfood.moving_after(days, kind)
    assert (moved["after_training"], moved["after_rest"]) == (2, 3)
    steps = moved["compared"][0]
    assert (steps.mean_after, steps.mean_against) == (6000, 9000)
    assert not steps.enough                                     # two is too few


def bite(day: str, at: str, carbs: float) -> dict:
    return {"day": day, "eaten_at": at, "energy_kcal": carbs * 6, "carbs_g": carbs,
            "protein_g": 10.0}


def test_the_food_before_a_rated_session():
    workouts = [workout(1, f"{d(20)} 18:00:00", rating=4),
                workout(2, f"{d(21)} 07:00:00", rating=2),          # before breakfast
                workout(3, f"{d(22)} 18:00:00", rating=None),       # not rated
                workout(4, f"{d(23)} 18:00:00", rating=5)]          # nothing logged
    entries = [bite(d(20), "08:00", 60), bite(d(20), "13:00", 90),
               bite(d(20), "16:30", 40), bite(d(20), "20:00", 100),
               bite(d(21), "08:30", 70), bite(d(22), "17:00", 50)]
    rows = trainingfood.sessions(workouts, entries)
    assert [(r["activity_id"], r["fast_h"], r["carbs_before"]) for r in rows] == [
        (1, 1.5, 40.0),                          # 16:30; lunch was 5 hours before
        (2, 11.0, 0.0)]                          # last bite 20:00 the evening before
    found = trainingfood.fuel(rows)
    assert (found["fed"], found["fasted"]) == (1, 1)
    assert found["compared"][0].mean_after == 4.0 and not found["compared"][0].enough
    assert found["per_carbs"].per is None


def test_more_carbs_feeling_stronger_is_found():
    rows = [{"rating": 2.0 + (i % 3 == 0) * 0.5 + i * 0.3, "fast_h": 1.0 + i % 2 * 4,
             "carbs_before": 10.0 + 20 * i} for i in range(8)]
    slope = trainingfood.fuel(rows)["per_carbs"]
    assert slope.clear and slope.per[0] == pytest.approx(0.36, abs=0.05)


# --- the query and the page ---------------------------------------------------------
def a_logged_fortnight(db) -> None:
    raw = {"raw": json.dumps({})}
    food = db.upsert_food({"name": "Pasta", "energy_kcal": 150.0, "carbs_g": 30.0,
                           "protein_g": 5.0})
    sport, days = [], []
    for n in range(8, 24):
        training = n % 2 == 0
        days.append({"day": d(n), "active_kcal": 700.0 if training else 250.0,
                     "resting_kcal": 1900.0, "steps": 12000 if training else 7000 + n,
                     "resting_hr": 52, **raw})
        if training:
            sport.append(stored(workout(n, f"{d(n)} 18:00:00", "running")))
        db.set_entry_time(db.add_entry(d(n), food, 1800 if training else 1500 + n),
                          "16:00" if n % 4 == 0 else "12:00")
    db.save_garmin("garmin_days", days)
    db.save_garmin("garmin_workouts", sport)
    for n in range(8, 24, 2):
        db.rate_workout(n, 4 if n % 4 == 0 else 3)


def test_every_day_of_the_watch_in_one_query(db):
    a_logged_fortnight(db)
    days = db.watch_days()
    assert len(days) == 16 and days[0] == {
        "day": d(8), "active_kcal": 700.0, "resting_kcal": 1900.0, "steps": 12000,
        "resting_hr": 52}


async def test_the_page_sets_food_against_training(db, user: User):
    a_logged_fortnight(db)
    db.set_day_partial(d(10), True)
    await user.open("/activities")
    await user.should_see("Food and training")
    await user.should_see("7 training days and 8 rest days that you logged in full.")
    await user.should_see("Calories that day")
    await user.should_see("That day you ate")
    await user.should_see("A rest day after training")
    await user.should_see("Too early to tell: 8 rest days after training and 0 after "
                          "a rest day so far, and it takes at least 3 of each.")
    await user.should_see("Fuel before a session")
    await user.should_see("4 rated sessions with your last bite within 3 hours before "
                          "the start, 3 with a longer gap.")
    await user.should_see("1.0 higher with a bite shortly before than with a longer "
                          "gap (95% interval +1.0 to +1.0).")


async def test_no_section_without_days_of_the_watch(db, user: User):
    db.save_garmin("garmin_workouts", [stored(workout(1, f"{d(23)} 18:00:00"))])
    await user.open("/activities")
    await user.should_see("Every session")
    await user.should_not_see("Food and training")
