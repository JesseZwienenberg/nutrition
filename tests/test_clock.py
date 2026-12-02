"""When a day ends (nutrition/clock.py, the "day ends at" setting): after
midnight but before the day's end it is still the day before, everywhere."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from nutrition import cards, clock, mealtimes, settings
from nutrition.db import today_iso

NIGHT = datetime(2026, 12, 3, 0, 30)      # Thursday 00:30


@pytest.fixture()
def at(monkeypatch):
    def set_now(moment: datetime) -> None:
        monkeypatch.setattr(clock, "_now", lambda: moment)
    return set_now


def test_before_the_day_ends_it_is_still_the_day_before(at):
    at(NIGHT)
    assert clock.today() == date(2026, 12, 3)            # midnight, as it always was
    clock.set_day_end("04:00")
    assert clock.today() == date(2026, 12, 2) and today_iso() == "2026-12-02"
    at(datetime(2026, 12, 3, 4, 0))
    assert clock.today() == date(2026, 12, 3)
    clock.set_day_end("nonsense")
    assert clock.day_end_hours() == 0


def test_a_time_after_midnight_comes_after_the_evening():
    assert clock.day_hours("00:30") == 0.5
    clock.set_day_end("04:00")
    assert clock.day_hours("00:30") == 24.5 and clock.day_hours("03:59") > 27
    assert clock.day_hours("04:00") == 4 and clock.day_hours("23:00") == 23


def test_a_late_snack_is_the_days_last_entry_not_its_first():
    entries = [{"day": "2026-12-02", "eaten_at": "19:00", "energy_kcal": 800},
               {"day": "2026-12-02", "eaten_at": "00:30", "energy_kcal": 200}]
    clock.set_day_end("04:00")
    found = mealtimes.summarize(entries)
    assert (found.first, found.last, found.window_hours) == ("19:00", "00:30", 5.5)
    assert found.by_hour[0] == 200 and found.by_hour[19] == 800
    assert found.by_part["Late"] == 200


def test_the_evening_and_the_grade_run_on_after_midnight(monkeypatch, at):
    from nutrition import db as db_module
    from nutrition.pages import today as today_page
    at(NIGHT)
    monkeypatch.setattr(db_module, "_clock", lambda: "00:30")
    monkeypatch.setattr(today_page, "_clock", lambda: "00:30")
    assert not cards.evening_ready()                    # midnight: a new morning
    assert today_page._unfinished(today_iso())
    clock.set_day_end("04:00")
    assert cards.evening_ready()                         # still that evening
    assert not today_page._unfinished(today_iso())       # past 20:00 of that day


def test_an_entry_after_midnight_goes_to_the_day_before(db, at):
    at(NIGHT)
    clock.set_day_end("04:00")
    food = db.upsert_food({"name": "Toast", "energy_kcal": 260})
    db.add_entry(today_iso(), food, 60)
    assert [r["name"] for r in db.entries_for_day("2026-12-02")] == ["Toast"]
    assert db.entries_for_day("2026-12-03") == []


async def test_the_setting_is_applied_on_every_page(seeded, user, at):
    db, _ = seeded
    at(NIGHT)
    settings.set_value(db, "day_end", "04:00")
    assert clock.day_end_hours() == 0                    # nothing applied it yet
    await user.open("/")                                 # Home's title is the date
    await user.should_see("Wednesday 2 Dec")
    assert clock.day_end_hours() == 4


async def test_settings_change_when_the_day_ends(seeded, user):
    db, _ = seeded
    await user.open("/settings")
    await user.should_see("When your day ends")
    box = next(iter(user.find(marker="setting-day_end").elements))
    box.value = "03:00"
    await user.should_see("Saved")
    assert settings.get(db, "day_end") == "03:00" and clock.day_end_hours() == 3
