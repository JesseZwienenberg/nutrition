"""Food against sleep (foodsleep.py): the evening before a night, a late last
bite, the day after a short night, what is left out, the query and the page."""
from __future__ import annotations

from datetime import datetime

import pytest
from nicegui.testing import User

from nutrition import clock, foodsleep, garmin
from tests.test_sleep import night, nights_in


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def bite(day: str, at: str, kcal: float = 400.0) -> dict:
    return {"day": day, "eaten_at": at, "energy_kcal": kcal, "carbs_g": 40.0,
            "protein_g": 20.0}


def test_the_evening_before_a_night():
    nights = [night("2026-12-11", "23:30", "07:00"),
              night("2026-12-12", "00:30", "07:30"),
              night("2026-12-13", "23:00", "07:00"),          # a drink that evening
              night("2026-12-14", "23:00", "07:00"),          # nothing logged with a time
              night("2026-12-15", "23:00", "07:00", start_local=None),
              night("2026-12-16", "23:00", "07:00")]          # only breakfast logged
    entries = [bite("2026-12-10", "08:00"), bite("2026-12-10", "19:00", 700),
               bite("2026-12-10", "22:15", 150),
               bite("2026-12-11", "18:30", 800), bite("2026-12-11", "23:50", 90),
               bite("2026-12-12", "21:00"), bite("2026-12-14", "21:00"),
               bite("2026-12-15", "08:00")]
    rows = foodsleep.evenings(nights, entries, {"2026-12-12": 2.0, "2026-12-10": 0.2})
    assert [(r["day"], round(r["gap_h"], 2), r["late_kcal"]) for r in rows] == [
        ("2026-12-11", 1.25, 150.0),                 # 22:15, asleep 23:30
        ("2026-12-12", 0.67, 90.0)]                  # 23:50, asleep 00:30
    # a bite after he fell asleep is not the last bite before it
    late = foodsleep.evenings([night("2026-12-11", "22:00", "06:00")],
                              [bite("2026-12-10", "19:00"), bite("2026-12-10", "22:30")],
                              {})
    assert round(late[0]["gap_h"], 2) == 3.0 and late[0]["late_kcal"] == 0


def test_a_bite_after_midnight_is_on_the_next_morning(monkeypatch):
    monkeypatch.setattr(clock, "_day_end", 4 * 60, raising=False)
    monkeypatch.setattr(clock, "day_hours", lambda hhmm: (
        int(hhmm[:2]) + int(hhmm[3:]) / 60 + (24 if hhmm < "04:00" else 0)))
    assert foodsleep.eaten_moment("2026-12-10", "00:30") == datetime(2026, 12, 11, 0, 30)
    rows = foodsleep.evenings([night("2026-12-11", "01:00", "08:00")],
                              [bite("2026-12-10", "00:30", 300)], {})
    assert round(rows[0]["gap_h"], 2) == 0.5 and rows[0]["late_kcal"] == 300


def evening(gap: float, hrv: float, late_kcal: float = 0.0, **over) -> dict:
    return {"gap_h": gap, "late_kcal": late_kcal, "sleep_s": 25200, "score": 75,
            "avg_hr": 55.0, "hrv": hrv, "resting_hr": 52, **over}


def test_late_against_early_and_the_slope():
    rows = ([evening(0.5 + i / 10, 48.0 + i, 300.0 + 20 * i) for i in range(5)]
            + [evening(3.0 + i / 2, 60.0 + i) for i in range(5)])
    found = foodsleep.late_dinners(rows)
    assert (found["late"], found["early"]) == (5, 5)
    hrv = next(c for c in found["compared"] if c.key == "hrv")
    assert hrv.clear and hrv.difference[0] == pytest.approx(-12.0)
    per_hour = next(s for s in found["per_hour"] if s.key == "hrv")
    assert per_hour.clear and per_hour.per[0] > 0            # earlier is higher
    assert foodsleep.slope_text(per_hour, "Per hour").startswith("Per hour: +3.")
    flat = next(s for s in found["per_hour"] if s.key == "score")
    assert flat.per[0] == 0 and not flat.clear
    assert foodsleep.slope_text(flat, "Per hour") == (
        "Per hour: 0.0 (0.0 to 0.0): too small to tell.")
    few = foodsleep.late_dinners(rows[:3])
    assert not few["compared"][0].enough and few["per_hour"][0].per is None
    assert foodsleep.slope_text(few["per_hour"][0], "Per hour") == ""


def test_the_day_after_a_short_night():
    totals = {f"2026-12-{d}": {"day": f"2026-12-{d}", "energy_kcal": 2400.0 + 100 * d,
                               "carbs_g": 250.0, "sugar_g": 80.0, "fat_g": 70.0}
              for d in range(11, 17)}
    nights = [night("2026-12-11", "23:00", "05:00", 5.5),
              night("2026-12-12", "23:00", "07:00", 7.5),
              night("2026-12-13", "23:00", "07:00", 6.0),
              night("2026-12-14", "23:00", "07:00", 8.0, sleep_s=None),
              night("2026-12-16", "23:00", "07:00", 7.0),      # today: not over
              night("2026-12-17", "23:00", "07:00", 7.0)]      # no log
    rows = foodsleep.days_after(nights, totals, "2026-12-16")
    assert [(r["day"], r["sleep_h"]) for r in rows] == [
        ("2026-12-11", 5.5), ("2026-12-12", 7.5), ("2026-12-13", 6.0)]
    found = foodsleep.short_nights(rows)
    assert (found["short"], found["longer"]) == (2, 1)
    assert [c.key for c in found["compared"]] == ["energy_kcal", "carbs_g", "sugar_g",
                                                  "fat_g"]
    assert not found["compared"][0].enough


# --- the query and the page ---------------------------------------------------------
def test_only_bites_with_a_time_on_fully_logged_days(db):
    day = "2026-12-23"
    food = db.upsert_food({"name": "Pasta", "energy_kcal": 150.0, "carbs_g": 30.0,
                           "protein_g": 5.0})
    db.set_entry_time(db.add_entry(day, food, 200), "18:30")
    db.add_entry(day, food, 100)                         # another day's log: no time
    db.add_entry(day, food, 50, planned=True)
    rows = db.timed_entries(day, day)
    assert rows == [{"day": day, "eaten_at": "18:30", "energy_kcal": 300.0,
                     "carbs_g": 60.0, "protein_g": 10.0}]
    assert db.timed_entries("2026-12-24", "2026-12-25") == []
    db.set_day_partial(day, True)
    assert db.timed_entries(day, day) == []


def a_logged_fortnight(db) -> None:
    nights_in(db, range(10, 25))
    food = db.upsert_food({"name": "Pasta", "energy_kcal": 150.0, "carbs_g": 30.0})
    for n in range(9, 24):
        day = f"2026-12-{n:02d}"
        db.set_entry_time(db.add_entry(day, food, 400), "19:00")
        if n % 2 == 0:                      # a late snack on even evenings
            db.set_entry_time(db.add_entry(day, food, 100), "23:00")


async def test_the_sleep_page_sets_food_against_the_night(db, user: User):
    a_logged_fortnight(db)
    await user.open("/sleep")
    await user.should_see("Food and sleep")
    await user.should_see("A late last bite")
    await user.should_see("7 nights after eating within 2 hours of falling asleep, "
                          "8 after an earlier last bite.")
    await user.should_see("The day after a short night")
    await user.should_see("0 days after a night under 6 h 30, 14 after a longer one.")
    await user.should_see("Too early to tell: 0 days after a short night and 14 days "
                          "after a longer one so far, and it takes at least 3 of each.")


async def test_no_section_without_food(db, user: User):
    nights_in(db, range(20, 25))
    await user.open("/sleep")
    await user.should_see("Nights")
    await user.should_not_see("Food and sleep")
