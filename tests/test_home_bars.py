"""The health and stamina bars at the top of Home (pages/home_bars.py) and
the sums behind stamina (stamina.py), which is Garmin's Body Battery."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from nicegui.testing import User

from nutrition import clock, garmin, planner, stamina
from tests.scenario import day
from tests.test_round_trips import counting

SAMPLES = json.loads((Path(__file__).parent / "garmin_samples.json").read_text("utf-8"))
SWIM = {"start_local": "2026-12-20 09:42:48", "type_key": "lap_swimming"}


def _name(workout: dict) -> str:
    return workout["type_key"]


def _sample(n: int) -> dict:
    record = SAMPLES["daily"]["data"][n]
    return {"day": record["calendarDate"], **garmin.battery_details(record)}


def _battery_row(when: str, latest=62, highest=80, up=40, down=42, events=()) -> dict:
    return {"day": when, "bb_latest": latest, "bb_max": highest, "bb_min": 20,
            "bb_charged": up, "bb_drained": down,
            "bb_events": json.dumps(list(events)) if events else None, "raw": "{}"}


# --- reading it -----------------------------------------------------------------
def test_a_real_days_body_battery():
    row = _sample(1)
    assert {k: row[k] for k in garmin.BATTERY_LEVELS} == {
        "bb_latest": 62, "bb_max": 102, "bb_min": 62, "bb_charged": 40, "bb_drained": 42}
    assert stamina.events(row) == [
        {"type": "SLEEP", "impact": 39, "start": "2026-12-19 23:48:58", "seconds": 27028.2},
        {"type": "ACTIVITY", "impact": -10, "start": "2026-12-20 09:42:48", "seconds": 2953.2}]
    assert stamina.events(_sample(0)) == []


def test_what_is_not_there_or_odd_is_none():
    nothing = {k: None for k in garmin.BATTERY_DETAILS}
    for record in ({}, {"bodyBattery": None}, {"bodyBattery": {"latestValue": "62"}},
                   {"bodyBattery": {"activityEvents": [None, {"eventType": "SLEEP"}]}}):
        assert garmin.battery_details(record) == nothing


# --- the rows add up --------------------------------------------------------------
def test_the_parts_of_a_real_day_add_up():
    row = _sample(1)
    assert stamina.start_level(row) == 64 == _sample(0)["bb_latest"]    # the evening before
    parts = stamina.parts(row, [SWIM], _name)
    assert [(p.label, p.points) for p in parts] == [
        ("Sleep", 39), ("lap_swimming", -10), ("Rest of the day", -31)]
    assert 64 + sum(p.points for p in parts) == 62


def test_an_activity_the_app_does_not_have_and_a_day_without_a_start():
    row = _sample(1)
    assert stamina.parts(row, [], _name)[1].label == "Activity"
    unknown = {**row, "bb_charged": None}
    assert stamina.start_level(unknown) is None
    assert [p.label for p in stamina.parts(unknown, [], _name)] == ["Sleep", "Activity"]


def test_the_week_keeps_a_day_without_a_number_and_stays_on_the_scale():
    week = stamina.week([_sample(1)], date(2026, 12, 21))
    assert len(week) == 7
    assert week[-2] == (date(2026, 12, 20), 100, 62)            # 102 is shown as 100
    assert week[-1] == (date(2026, 12, 21), None, None)


# --- on Home ----------------------------------------------------------------------
async def test_a_tap_on_health_shows_what_cost_points(seeded, user: User):
    db, _ = seeded
    totals = db.totals_for_day(day(0))
    grade = planner.day_grade(totals, planner.day_goals(db.goals(), totals))
    await user.open("/")
    await user.should_not_see(marker="health-week")
    user.find(marker="bar-health").click()
    await user.should_see(marker="health-week")
    detail, = user.find(marker="bar-health-detail").elements
    texts = [e.text for e in detail.descendants() if hasattr(e, "text")]
    for label, points in grade.losses:
        assert label in texts
        assert f"−{points * 10:.0f}" in texts
    assert f"{grade.score * 10:.0f}" in texts           # today in the last seven days
    user.find(marker="bar-health").click()
    await user.should_not_see(marker="health-week")


async def test_no_stamina_bar_without_body_battery(seeded, user: User):
    await user.open("/")
    await user.should_see(marker="bar-health")
    await user.should_not_see(marker="bar-stamina")


async def test_stamina_and_what_is_behind_it(seeded, user: User):
    db, _ = seeded
    today = clock.calendar_today().isoformat()
    db.save_garmin("garmin_days", [_battery_row(today, events=[
        {"type": "SLEEP", "impact": 39, "start": f"{today} 00:10:00", "seconds": 27720},
        {"type": "ACTIVITY", "impact": -10, "start": f"{today} 09:00:00", "seconds": 2280}])])
    db.save_garmin("garmin_workouts", [{
        "activity_id": 1, "day": today, "start_local": f"{today} 09:00:00",
        "type_key": "running", "duration_s": 2280, "kcal": 400, "raw": "{}"}])
    await user.open("/")
    shown, = user.find(marker="home-stamina").elements
    assert shown.text == "62"
    user.find(marker="bar-stamina").click()
    await user.should_see(marker="stamina-week")
    detail, = user.find(marker="bar-stamina-detail").elements
    texts = [e.text for e in detail.descendants() if hasattr(e, "text")]
    for text in ("At midnight", "64", "Sleep", "7 h 42", "+39", "Running", "38 min", "−10",
                 "Rest of the day", "−31"):
        assert text in texts, text


async def test_before_todays_first_sync_yesterdays_level_is_not_shown_as_todays(
        seeded, user: User):
    db, _ = seeded
    before = (clock.calendar_today() - timedelta(days=1)).isoformat()
    db.save_garmin("garmin_days", [_battery_row(before)])
    await user.open("/")
    await user.should_see(marker="stamina-unknown")
    user.find(marker="bar-stamina").click()
    await user.should_see("Nothing from the watch yet today.")


async def test_the_bars_cost_home_one_query(seeded, user: User, monkeypatch):
    from nutrition.pages import home_bars
    await user.open("/")                    # the settings are cached from here on
    with counting() as with_bars:
        await user.open("/")
    monkeypatch.setattr(home_bars, "render", lambda *a: None)
    with counting() as without:
        await user.open("/")
    assert with_bars["statements"] - without["statements"] == 1
