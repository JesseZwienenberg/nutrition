"""RepCounter counts reps; it is no workout (Jesse, 30 December). It keeps its
card, its page and its place in the lists, but is in no count of workouts."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest
from nicegui.testing import User

from nutrition import activities, assistant, clock, daytypes, garmin, health, sevendays

TODAY = date(2026, 12, 29)


@pytest.fixture(autouse=True)
def it_is_29_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 29, 20, 0))


def row(activity_id: int, day: str, name: str = "RepCounter", type_key: str = "other",
        minutes: float = 30) -> dict:
    return {**{c: None for c in garmin.WORKOUT_DETAILS}, "activity_id": activity_id,
            "parent_id": None, "day": day, "start_local": f"{day} 10:00:00",
            "type_key": type_key, "name": name, "duration_s": minutes * 60,
            "kcal": 100.0, "avg_hr": 120.0}


ROWS = [row(1, "2026-12-22"), row(2, "2026-12-24", "Running", "running", 60),
        row(3, "2026-12-27"), row(4, "2026-12-29")]


def store(db, rows: list[dict] = ROWS) -> None:
    db.save_garmin("garmin_workouts", [{**r, "raw": json.dumps({})} for r in rows])


def test_the_sums_leave_it_out():
    line = health.activities_line(ROWS, TODAY, lambda w: w["name"])
    assert (line.value, line.unit) == ("1", "workout")
    assert line.detail == "Last 7 days, 1 h 00 · last: Running, 5 days ago"
    only = health.activities_line(ROWS[:1], TODAY, lambda w: w["name"])
    assert (only.value, only.detail) == (None, "No workout yet")
    assert activities.first_day(ROWS) == "2026-12-24"
    assert activities.first_day(ROWS[:1]) == ""
    week = [r["day"] for r in ROWS]
    assert [s["type_key"] for s in sevendays.per_sport(ROWS, week)] == ["running"]
    assert sum(sevendays.training_seconds(ROWS, week).values()) == 3600


def test_the_database_and_the_labels_leave_it_out(db):
    store(db)
    db.save_garmin("garmin_days", [
        {"day": f"2026-12-{d}", "steps": 5000, "raw": "{}"} for d in range(22, 30)])
    assert db.first_workout_day() == "2026-12-24"
    assert db.worn_days("2026-12-20")[0] == "2026-12-24"
    assert db.workout_types_by_day("2026-12-20", "2026-12-29") == {"2026-12-24": ["running"]}
    daytypes.set_counts(db, "other", True)          # "Other" on is not RepCounter on
    labels = daytypes.from_watch(db, "2026-12-20", "2026-12-29")
    assert labels["2026-12-24"] == "Training" and labels["2026-12-27"] == "Rest"
    assert "2026-12-22" not in labels
    assert len(db.all_workouts()) == 4              # still there for its own numbers


def test_the_chat_is_told(db):
    store(db)
    got = assistant.workouts(db, "2026-12-20", "2026-12-29")
    assert [s["counts_as_workout"] for s in got["sessions"]] == [False, True, False, False]
    assert {s["sport"]: s["counts_as_workout"] for s in got["per_sport"]} == {
        "RepCounter": False, "running": True}


async def test_the_activities_page_keeps_it_apart(db, user: User):
    store(db)
    await user.open("/activities")
    await user.should_see("Not counted as a workout")
    await user.should_see(marker="sport-repcounter")
    await user.should_see(marker="session-3")
    await user.should_see("Over 6 days, from your first recorded workout")
    await user.should_not_see(marker="bar-repcounter")


async def test_pages_with_only_repcounter(db, user: User):
    store(db, ROWS[3:])
    await user.open("/activities")
    await user.should_see("No workouts in this period.")
    await user.should_see(marker="sport-repcounter")
    await user.open("/today")
    await user.should_see(marker="workout-4")
    await user.should_see("Activities")
    await user.open("/body")
    await user.should_see("No workouts in the last 14 days.")
    await user.open("/health")
    await user.should_see("No workout yet")
