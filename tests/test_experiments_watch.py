"""The watch in an experiment: the night after each day, before against
during (experiments.watch_rows), on the page and in the verdict's facts."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from nicegui.testing import User

from nutrition import cards, clock, experiments, garmin
from tests.test_sleep import night, nights_in

TODAY = date(2026, 12, 24)
EXPERIMENT = {"id": 1, "name": "No late snack", "start_day": "2026-12-15",
              "end_day": "2026-12-21", "note": "", "food_id": None}


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def nights(first: int, last: int, hours: float, hrv: float) -> list[dict]:
    return [night(f"2026-12-{n:02d}", "23:30", "07:00", hours + (n % 2) / 10,
                  hrv=hrv + n % 3) for n in range(first, last + 1)]


def test_the_night_after_each_day():
    # baseline 8 to 14 December: the nights filed under 9 to 15; the experiment's
    # days 15 to 21: the nights filed under 16 to 22
    rows = experiments.watch_rows(
        EXPERIMENT, nights(5, 15, 6.5, 50.0) + nights(16, 24, 7.5, 60.0), TODAY)
    assert [r.label for r in rows] == ["Sleep (hours)", "Sleep score",
                                       "Overnight HRV (ms)", "Resting heart rate (bpm)"]
    sleep, score, hrv, _ = rows
    assert (round(sleep.before, 2), round(sleep.during, 2)) == (6.56, 7.54)
    assert sleep.clear and sleep.interval[0] == pytest.approx(0.99, abs=0.01)
    assert hrv.clear and hrv.during - hrv.before == pytest.approx(10.0, abs=0.5)
    assert score.interval == (0, 0, 0) and not score.clear          # the same every night
    assert all(r.moved is None and r.unit == "" for r in rows)


def test_a_running_experiment_has_no_night_after_today():
    running = {**EXPERIMENT, "start_day": "2026-12-20", "end_day": "2027-01-02"}
    rows = experiments.watch_rows(running, nights(1, 24, 7.0, 60.0), TODAY)
    sleep = rows[0]
    # days 20 to 23 (yesterday): the nights filed under 21 to 24
    assert sleep.during == pytest.approx((7.1 + 7.0 + 7.1 + 7.0) / 4)
    assert sleep.interval is not None
    planned = {**EXPERIMENT, "start_day": "2026-12-26", "end_day": "2026-12-28"}
    assert experiments.watch_rows(planned, nights(20, 24, 7.0, 60.0), TODAY)[0].during is None


def test_no_nights_no_rows_and_few_nights_no_interval():
    assert experiments.watch_rows(EXPERIMENT, [], TODAY) == []
    rows = experiments.watch_rows(EXPERIMENT, nights(21, 22, 7.0, 60.0), TODAY)
    assert rows[0].before is None and rows[0].during is not None
    assert rows[0].interval is None
    only_hrv = experiments.watch_rows(
        EXPERIMENT, [{"day": "2026-12-18", "hrv": 61.0}], TODAY)
    assert [r.key for r in only_hrv] == ["hrv"]


def a_finished_experiment(db) -> dict:
    food = db.upsert_food({"name": "Pasta", "energy_kcal": 150.0, "carbs_g": 30.0})
    for n in range(8, 22):
        db.add_entry(f"2026-12-{n:02d}", food, 1500 + 10 * (n % 4))
    db.add_experiment("No late snack", "2026-12-15", "2026-12-21", "", None)
    return db.experiments()[0]


def test_the_verdict_gets_the_watch(db):
    exp = a_finished_experiment(db)
    assert "the_watch_the_night_after_each_day" not in cards.verdict_facts(db, TODAY, exp)
    nights_in(db, range(9, 25))
    watch = cards.verdict_facts(db, TODAY, exp)["the_watch_the_night_after_each_day"]
    assert [w["what"] for w in watch] == ["Sleep (hours)", "Sleep score",
                                          "Overnight HRV (ms)",
                                          "Resting heart rate (bpm)"]
    assert set(watch[0]) == {"what", "unit", "before", "during", "difference", "clear",
                             "moved", "interval_95"} and watch[0]["moved"] is None
    assert "the_watch_the_night_after_each_day" in cards.VERDICT_SYSTEM


async def test_the_page_shows_the_nights_under_the_report(db, user: User):
    a_finished_experiment(db)
    await user.open("/experiments")
    await user.should_see("No late snack")
    await user.should_not_see("Your watch: the night after each day")
    nights_in(db, range(9, 25))
    await user.open("/experiments")
    await user.should_see("Your watch: the night after each day")
    for label in ("Sleep (hours)", "Sleep score", "Overnight HRV (ms)",
                  "Resting heart rate (bpm)"):
        await user.should_see(label)
