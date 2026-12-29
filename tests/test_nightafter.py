"""The night after a sport (nightafter.py): which night goes with which day,
the groups, what is left out, the sentences, the query and the page."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
from nicegui.testing import User

from nutrition import clock, garmin, nightafter
from tests.test_activities import stored, workout


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def night(day: str, hours: float = 7.5, **over) -> dict:
    evening = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    return {"day": day, "sleep_s": int(hours * 3600), "score": 75, "hrv": 60.0,
            "resting_hr": 52, "start_local": f"{evening} 23:30:00",
            "end_local": f"{day} 07:00:00", **over}


def days(found: list[dict]) -> list[str]:
    return [n["day"][8:] for n in found]


def test_a_night_goes_with_the_day_before_it():
    nights = [night(f"2026-12-{d}") for d in range(10, 17)]
    workouts = [workout(1, "2026-12-09 18:00:00", "padel"),          # night of the 10th
                workout(2, "2026-12-10 08:00:00", "running"),        # the 11th
                workout(3, "2026-12-10 20:30:00", "padel", 90),      # the 11th too, late
                workout(4, "2026-12-12 12:00:00", "walking"),        # the 13th: neither
                workout(5, "2026-12-14 21:00:00", None)]             # "other": no training
    groups = nightafter.split(nights, workouts, {"2026-12-15": 3.0, "2026-12-11": 0.2})
    assert days(groups["rest"]) == ["12", "14"]             # a trace of alcohol is none
    assert {k: days(v) for k, v in groups["sports"].items()} == {
        "padel": ["10", "11"], "running": ["11"]}
    assert days(groups["late"]) == ["11"]                   # ended 22:00, asleep 23:30
    assert days(groups["early"]) == ["10"]                  # ended 18:40
    assert groups["with_a_drink"] == 1                      # the 16th
    since = nightafter.split(nights, workouts[1:], {})
    assert days(since["rest"]) == ["12", "14", "16"]        # none before the first workout
    assert nightafter.split(nights, [], {})["rest"] == []


def test_hours_before_bed():
    asleep = night("2026-12-11")
    late = workout(1, "2026-12-10 20:30:00", minutes=90, elapsed_s=5700.0)   # with pauses
    assert nightafter.hours_before_bed(asleep, [late]) == pytest.approx(85 / 60)
    morning = workout(2, "2026-12-10 08:00:00")
    assert nightafter.hours_before_bed(asleep, [morning, late]) == pytest.approx(85 / 60)
    assert nightafter.hours_before_bed(asleep, [morning]) == pytest.approx(14 + 50 / 60)
    assert nightafter.hours_before_bed(asleep, []) is None
    assert nightafter.hours_before_bed({**asleep, "start_local": None}, [late]) is None
    past_bed = workout(3, "2026-12-10 23:20:00")
    assert nightafter.hours_before_bed(asleep, [past_bed]) is None


def test_too_early_too_small_and_a_real_difference():
    rest = [night(f"2026-12-0{d}", 7.0 + d / 10, hrv=60.0 + d, score=None)
            for d in range(1, 6)]
    after = [night(f"2026-12-1{d}", 7.1 + d / 10, hrv=40.0 + d, score=None)
             for d in range(1, 6)]
    sleep, hrv, resting = nightafter.compare(after, rest)   # no night has a score
    assert (sleep.key, hrv.key, resting.key) == ("sleep_s", "hrv", "resting_hr")
    assert hrv.clear and hrv.difference[0] == pytest.approx(-20.0)
    assert nightafter.verdict(hrv, "after padel", "after a rest day") == (
        "20 ms lower after padel than after a rest day (95% interval −22 to −18 ms).")
    assert sleep.enough and not sleep.clear
    assert nightafter.verdict(sleep, "after padel", "after a rest day") == (
        "No clear difference: +6 min on average (95% interval −8 min to +20 min).")
    few = nightafter.compare(after[:2], rest)[0]
    assert not few.enough and few.mean_after == pytest.approx((7.2 + 7.3) / 2 * 3600, abs=1)
    assert nightafter.verdict(few, "after padel", "after a rest day") == (
        "Too early to tell: 2 nights after padel and 5 nights after a rest day so "
        "far, and it takes at least 3 of each.")
    assert nightafter.compare([], []) == []
    assert nightafter.amount("sleep_s", 27000) == "7 h 30"
    assert nightafter.amount("sleep_s", -5400, True) == "−1 h 30"


# --- the query and the page ----------------------------------------------------------
def a_fortnight(db) -> None:
    sleep, hrv, days_, sport = [], [], [], []
    for n in range(10, 25):
        day = f"2026-12-{n}"
        padel = n % 3 == 0                                  # padel the evening before
        if padel:
            sport.append(stored(workout(n, f"2026-12-{n - 1} 20:30:00", "paddelball", 90)))
        raw = {"raw": json.dumps({})}
        sleep.append({"day": day, "sleep_s": 27000 - (1800 if padel else 0) + n * 10,
                      "deep_s": 1, "light_s": 1, "rem_s": 1, "awake_s": 1,
                      "start_local": f"2026-12-{n - 1:02d} 23:30:00",
                      "end_local": f"{day} 07:00:00", "score": 80 - (9 if padel else 0),
                      "avg_hr": 55.0, "awake_count": 2, **raw})
        hrv.append({"day": day, "last_night_avg": (48.0 if padel else 62.0) + n % 2,
                    "status": "BALANCED", **raw})
        days_.append({"day": day, "active_kcal": 300.0, "resting_kcal": 1900.0,
                      "steps": 8000, "resting_hr": 56 if padel else 51, **raw})
    db.save_garmin("garmin_sleep", sleep)
    db.save_garmin("garmin_hrv", hrv)
    db.save_garmin("garmin_days", days_)
    db.save_garmin("garmin_workouts", sport)


def test_every_night_in_one_query(db):
    a_fortnight(db)
    db.save_garmin("garmin_hrv", [{"day": "2026-12-25", "last_night_avg": 50.0,
                                   "status": None, "raw": "{}"}])    # no sleep record
    nights = db.nights()
    assert len(nights) == 16 and nights[0] == {
        "day": "2026-12-10", "sleep_s": 27100, "deep_s": 1, "light_s": 1, "rem_s": 1,
        "awake_s": 1, "score": 80, "start_local": "2026-12-09 23:30:00",
        "end_local": "2026-12-10 07:00:00", "avg_hr": 55.0, "awake_count": 2,
        "hrv": 62.0, "resting_hr": 51}
    assert (nights[-1]["sleep_s"], nights[-1]["hrv"]) == (None, 50.0)


async def test_the_page_says_what_padel_does_to_the_night(db, user: User):
    a_fortnight(db)
    await user.open("/activities")
    await user.should_see("The night after")
    await user.should_see("5 nights after padel, 8 after a rest day. The number is "
                          "the average after padel.")
    await user.should_see("9 lower after padel than after a rest day "
                          "(95% interval −9 to −9).")                  # the sleep score
    await user.should_see("Training close to bed")
    await user.should_see("Too early to tell: 5 nights after late training and "
                          "0 nights after earlier training so far, and it takes at "
                          "least 3 of each.")
    await user.should_see("Nights after an evening with a drink are left out.")


async def test_too_early_is_said_and_days_before_the_first_workout_are_left_out(db, user: User):
    a_fortnight(db)
    for w in [w for w in db.all_workouts() if w["day"] < "2026-12-20"]:
        db.set_workout_removed(w["activity_id"])
    await user.open("/activities")
    await user.should_see("2 nights after padel, 2 after a rest day. The number is "
                          "the average after padel.")
    await user.should_see("Too early to tell: 2 nights after padel and 2 nights "
                          "after a rest day so far, and it takes at least 3 of each.")


async def test_no_section_without_a_night(db, user: User):
    db.save_garmin("garmin_workouts", [stored(workout(1, "2026-12-23 18:00:00"))])
    await user.open("/activities")
    await user.should_see("Every session")
    await user.should_not_see("The night after")
