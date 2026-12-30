"""The chat's look-ups into the watch (assistant.sleep_nights, workouts,
movement_days, watch_patterns) and the findings behind the last one."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from nutrition import assistant, chat, clock, findings, garmin
from tests.test_activities import stored, workout
from tests.test_nightafter import a_fortnight
from tests.test_sleep import nights_in
from tests.test_trainingfood import a_logged_fortnight


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def test_no_watch_says_so_and_never_raises(db):
    for name in ("sleep_nights", "workouts", "movement_days", "watch_patterns"):
        answer = assistant.call(db, name, {})
        assert "why" in answer and "error" not in answer, name
        json.dumps(answer)
    assert "error" in assistant.call(db, "sleep_nights", {"start": "soon"})
    assert "error" in assistant.call(db, "workouts", {"start": "2026-12-24",
                                                      "end": "2026-12-01"})
    assert "error" in assistant.call(db, "watch_patterns", {"sport": "padel"})


def test_his_nights(db):
    nights_in(db, range(1, 25))
    answer = assistant.call(db, "sleep_nights", {})
    assert (answer["start"], answer["end"]) == ("2026-12-11", "2026-12-24")
    assert len(answer["nights"]) == 14
    assert answer["nights"][-1] == {
        "woke_up_on": "2026-12-24", "hours": 7.0, "sleep_score": 75,
        "fell_asleep_at": "00:10", "woke_up_at": "07:00", "deep_hours": 1.0,
        "rem_hours": 1.5, "times_awake": 2, "overnight_hrv_ms": 60,
        "resting_heart_rate": 50}
    assert answer["averages"]["nights_with_a_sleep_time"] == 14
    assert answer["averages"]["usually_awake_at"] == "07:00"
    one = assistant.call(db, "sleep_nights", {"start": "2026-12-05", "end": "2026-12-05"})
    assert [n["woke_up_on"] for n in one["nights"]] == ["2026-12-05"]
    json.dumps(answer)


def test_his_workouts_and_how_they_went(db):
    db.save_garmin("garmin_workouts", [
        stored(workout(1, "2026-12-20 09:42:00", "lap_swimming", 50, max_hr=154.0,
                       training_load=41.0)),
        stored(workout(2, "2026-12-22 20:04:00", "paddelball", 90)),
        stored(workout(3, "2026-12-23 18:04:00", "running", 42)),
        stored(workout(4, "2026-11-01 18:04:00", "running", 42))])
    db.rate_workout(3, 4)
    answer = assistant.call(db, "workouts", {})
    assert [s["sport"] for s in answer["sessions"]] == ["lap swimming", "padel", "running"]
    swim, _, run = answer["sessions"]
    assert swim == {"day": "2026-12-20", "started_at": "09:42", "sport": "lap swimming",
                    "counts_as_workout": True, "minutes": 50, "average_heart_rate": 150, "highest_heart_rate": 154,
                    "kcal": 500, "training_load": 41, "how_he_felt_1_to_5": None}
    assert run["how_he_felt_1_to_5"] == 4
    # every sport from its own first session, or from the start of the period
    assert [(s["sport"], s["counted_from"], s["over_days"], s["sessions_per_week"])
            for s in answer["per_sport"]] == [
        ("padel", "2026-12-22", 3, None), ("lap swimming", "2026-12-20", 5, None),
        ("running", "2026-12-11", 14, 0.5)]
    assert answer["per_sport"][2]["mean_how_he_felt"] == 4.0


def test_burned_next_to_eaten(db):
    a_logged_fortnight(db)
    db.set_day_partial("2026-12-22", True)
    answer = assistant.call(db, "movement_days", {"start": "2026-12-20",
                                                  "end": "2026-12-23"})
    assert [d["day"] for d in answer["days"]] == [
        "2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"]
    first = answer["days"][0]
    assert (first["steps"], first["active_kcal"], first["burned_kcal"]) == (
        12000, 700, 2600)
    assert first["eaten_kcal"] == 2700                       # 1,800 g of the pasta
    assert answer["days"][2]["eaten_kcal"] is None           # not fully logged
    assert answer["mean_steps"] == 9511


def test_the_patterns_are_the_pages_own(db):
    a_fortnight(db)                                          # padel before every third night
    answer = assistant.call(db, "watch_patterns", {})
    padel = answer["the_night_after_a_sport"][0]
    assert padel["sport"] == "padel"
    assert padel["compared"] == ("nights after a day with padel against nights after "
                                 "a rest day")
    score = next(m for m in padel["measures"] if m["measure"] == "Sleep score")
    assert score == {"measure": "Sleep score", "mean": 71, "of": 5,
                     "mean_compared_with": 80, "compared_with_of": 8,
                     "difference": -9, "interval_95": [-9, -9], "clear": True}
    sleep = next(m for m in padel["measures"] if m["measure"] == "Sleep (minutes)")
    assert sleep["difference"] == -30                        # half an hour less
    late = answer["training_close_to_bed"]["measures"][0]
    assert late["too_early"] is True and "difference" not in late
    json.dumps(answer)
    found = findings.clear(answer)
    assert {f["about"] for f in found} == {"the_night_after_a_sport"}
    assert all(f["clear"] and "compared" in f for f in found)
    assert findings.clear({}) == []
    assert findings.watch(db, date(2026, 12, 24))["counted_from"] == "2026-12-11"


def test_food_against_training_is_in_it(db):
    a_logged_fortnight(db)
    answer = assistant.call(db, "watch_patterns", {})
    assert answer["eating_back"]["compared"] == "training days against rest days"
    assert answer["eating_back"]["slopes"][0]["per"].startswith("kcal eaten that day")
    assert "fuel_before_a_session" in answer and "a_rest_day_after_training" in answer


def test_the_chat_is_told_about_the_watch():
    text = chat._instructions() if callable(getattr(chat, "_instructions", None)) \
        else str(chat._instructions)
    for name in ("sleep_nights", "workouts", "movement_days", "watch_patterns"):
        assert name in text
