"""The Activities page: the sums per sport (activities.py), the sports side
by side, the sessions that stand out, the one query behind it and the page."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest
from nicegui.testing import User

from nutrition import activities, clock, garmin, ui as ui_
from nutrition.pages import activities as page

TODAY = date(2026, 12, 24)


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def workout(activity_id: int, start: str, type_key: str | None = "running",
            minutes: float = 40, **over) -> dict:
    row = {c: None for c in garmin.WORKOUT_DETAILS}
    row.update({"activity_id": activity_id, "parent_id": None, "day": start[:10],
                "start_local": start, "type_key": type_key, "name": "A workout",
                "duration_s": minutes * 60, "kcal": 500.0, "avg_hr": 150.0,
                "rating": None})
    row.update(over)
    return row


def stored(row: dict) -> dict:
    return {**{k: v for k, v in row.items() if k != "rating"}, "raw": json.dumps({})}


# --- the sums (pure) -------------------------------------------------------------------
def test_the_first_days_and_over_how_many_days():
    rows = [workout(1, "2026-12-19 10:00:00"), workout(2, "2026-12-22 10:00:00", "padel"),
            workout(3, "2026-12-24 10:00:00"),
            workout(4, "2026-12-23 10:00:00", "other", name="RepCounter")]
    assert activities.first_day(rows) == "2026-12-19" and activities.first_day([]) == ""
    assert activities.first_days(rows) == {"running": "2026-12-19", "padel": "2026-12-22",
                                           "repcounter": "2026-12-23"}
    assert [w["activity_id"] for w in activities.in_range(rows, "2026-12-23")] == [3, 4]
    assert activities.in_range(rows, "") == rows
    # days before the first never thin out "a week"
    assert activities.span_days("2026-12-19", "", TODAY) == 6
    assert activities.span_days("2026-12-19", "2026-11-25", TODAY) == 6
    assert activities.span_days("2026-12-19", "2026-12-23", TODAY) == 2
    assert activities.span_days("", "2026-12-23", TODAY) == 0
    assert activities.range_start(30, TODAY) == "2026-11-25"
    assert activities.range_start(None, TODAY) == ""


def test_a_sport_in_numbers():
    rows = [workout(1, "2026-12-20 10:00:00", minutes=60, avg_hr=120.0, kcal=600.0,
                    bmr_kcal=100.0, training_load=40.0, rating=4),
            workout(2, "2026-12-23 10:00:00", minutes=20, avg_hr=160.0, kcal=300.0,
                    bmr_kcal=40.0, training_load=80.0)]
    s = activities.summary(rows, 28, TODAY)
    assert s["sessions"] == 2 and s["per_week"] == pytest.approx(0.5)
    assert s["seconds"] == 4800 and s["avg_seconds"] == 2400
    assert s["avg_hr"] == pytest.approx(130.0)          # of an average minute, not 140
    assert s["avg_kcal"] == 450.0
    assert s["active_per_min"] == pytest.approx(760 / 80)     # without the resting burn
    assert s["avg_load"] == 60.0
    assert (s["avg_rating"], s["rated"]) == (4.0, 1)          # the one he answered
    assert (s["last"], s["days_since"]) == ("2026-12-23", 1)


def test_nothing_per_week_before_a_week_and_none_for_what_is_not_known():
    s = activities.summary([workout(1, "2026-12-24 10:00:00", avg_hr=None, kcal=None)],
                           6, TODAY)
    assert s["per_week"] is None
    assert (s["avg_hr"], s["avg_kcal"], s["active_per_min"], s["avg_load"],
            s["avg_rating"]) == (None,) * 5
    assert s["rated"] == 0 and s["days_since"] == 0
    assert activities.summary([], 0, TODAY)["sessions"] == 0
    # calories without a resting burn are not "all active"
    assert activities.active_kcal({"kcal": 400.0, "bmr_kcal": None}) is None


def test_per_sport_the_one_done_most_first():
    rows = [workout(1, "2026-12-20 10:00:00", "padel", 90),
            workout(2, "2026-12-21 10:00:00", "running"),
            workout(3, "2026-12-22 10:00:00", "running"),
            workout(4, "2026-12-23 10:00:00", None, 30)]
    sports = activities.per_sport(rows, activities.first_days(rows), "", TODAY)
    assert [(s["type_key"], s["sessions"], s["days"]) for s in sports] == [
        ("running", 2, 4), ("padel", 1, 5), ("other", 1, 2)]


def test_every_sport_counts_from_its_own_first_session():
    every = [workout(1, "2026-11-01 10:00:00"), workout(2, "2026-12-20 10:00:00"),
             workout(3, "2026-12-11 10:00:00", "padel"),
             workout(4, "2026-12-18 10:00:00", "padel"),
             workout(5, "2026-12-22 10:00:00", "cycling")]
    firsts = activities.first_days(every)

    def a_week(start: str) -> dict:
        found = activities.per_sport(activities.in_range(every, start), firsts, start, TODAY)
        return {s["type_key"]: (s["days"], s["per_week"]) for s in found}

    assert a_week("") == {"running": (54, pytest.approx(2 / (54 / 7))),
                          "padel": (14, 1.0), "cycling": (3, None)}
    # a range: from its start, or from the sport's first session inside it
    assert a_week("2026-11-25") == {"running": (30, pytest.approx(7 / 30)),
                                    "padel": (14, 1.0), "cycling": (3, None)}


def test_garmins_paddelball_is_called_padel():
    assert activities.sport_name("paddelball") == "padel"
    assert ui_.workout_name({"type_key": "paddelball"}) == "Padel"
    assert activities.sport_name("strength_training") == "strength training"
    assert ui_.workout_name({"type_key": None, "name": "Evening"}) == "Evening"


def test_side_by_side_only_the_sports_that_have_the_number():
    sports = [{"type_key": "padel", "avg_hr": 130.0, "avg_load": None},
              {"type_key": "running", "avg_hr": 156.0, "avg_load": 80.0},
              {"type_key": "yoga", "avg_hr": None, "avg_load": None}]
    hr = activities.compared(sports, "avg_hr")
    assert [(s["type_key"], round(s["share"], 3)) for s in hr] == [
        ("running", 1.0), ("padel", 0.833)]
    assert [s["type_key"] for s in activities.compared(sports, "avg_load")] == ["running"]
    assert {key for key, _, _ in activities.MEASURES} <= set(
        activities.summary([], 0, TODAY))


def test_the_sessions_that_stand_out():
    rows = [workout(1, "2026-12-19 10:00:00", minutes=90, max_hr=160.0,
                    training_load=50.0, rating=4, zone4_s=600.0, zone5_s=None),
            workout(2, "2026-12-20 10:00:00", minutes=30, max_hr=188.0,
                    training_load=95.0, rating=5, zone4_s=300.0, zone5_s=120.0),
            workout(3, "2026-12-21 10:00:00", minutes=45, max_hr=170.0,
                    training_load=70.0, rating=3, zone4_s=0.0, zone5_s=0.0),
            workout(4, "2026-12-22 10:00:00", minutes=50, max_hr=None,
                    training_load=None, rating=4),
            workout(5, "2026-12-23 10:00:00", minutes=10, max_hr=150.0,
                    training_load=10.0, rating=None)]
    found = activities.records(rows)
    ids = {kind: [w["activity_id"] for w in rows] for kind, rows in found.items()}
    assert ids == {"strongest": [2, 4, 1],            # 5 first, then the latest 4
                   "hardest": [2, 3, 1], "longest": [1, 4, 3],
                   "highest_hr": [2, 3, 1], "high_zone": [1, 2]}
    assert activities.records([workout(9, "2026-12-23 10:00:00", duration_s=None)]) == {}


def test_what_only_some_sports_have():
    swims = [workout(1, "2026-12-20 09:00:00", "lap_swimming", fastest_100_s=107.2,
                     swolf=40.7),
             workout(2, "2026-12-22 09:00:00", "lap_swimming", fastest_100_s=104.9,
                     swolf=39.3)]
    assert activities.extras("lap_swimming", swims) == [
        ("Fastest 100 m", "1:45"), ("SWOLF", "40")]
    runs = [workout(3, "2026-12-21 18:00:00", minutes=42, distance_m=8000.0),
            workout(4, "2026-12-23 18:00:00", minutes=33, distance_m=6100.0),
            workout(5, "2026-12-24 18:00:00", minutes=30, distance_m=0.0)]   # a treadmill
    assert activities.extras("running", runs) == [
        ("Distance", "14.1 km"), ("Pace", "5:19 /km")]
    assert activities.extras("padel", runs) == []
    assert activities.extras("running", [workout(6, "2026-12-24 18:00:00")]) == []
    assert activities.clock_time(3725) == "1:02:05"


# --- the query ---------------------------------------------------------------------------
def test_every_whole_workout_with_its_details_and_rating(db):
    db.save_garmin("garmin_workouts", [
        stored(workout(1, "2026-12-20 10:00:00", max_hr=171.0, training_load=88.0)),
        stored(workout(2, "2026-12-21 10:00:00", "multi_sport")),
        stored(workout(3, "2026-12-21 10:05:00", parent_id=2)),
        stored(workout(4, "2026-12-22 10:00:00")),
        stored(workout(5, "2026-12-19 10:00:00", "padel"))])
    db.set_workout_removed(4)
    db.rate_workout(1, 4)
    db.rate_workout(2, None)
    rows = db.all_workouts()
    assert [w["activity_id"] for w in rows] == [5, 1, 2]             # oldest first
    first = rows[1]
    assert (first["max_hr"], first["training_load"], first["rating"]) == (171.0, 88.0, 4)
    assert rows[2]["rating"] is None and rows[0]["rating"] is None
    assert "raw" not in first and set(garmin.WORKOUT_DETAILS) <= set(first)


# --- the page ----------------------------------------------------------------------------
def a_week(db) -> None:
    db.save_garmin("garmin_workouts", [
        stored(workout(1, "2026-12-19 09:42:00", "lap_swimming", 50, kcal=472.0,
                       avg_hr=125.0, max_hr=154.0, training_load=41.0, bmr_kcal=78.0,
                       fastest_100_s=107.2, swolf=40.7)),
        stored(workout(2, "2026-12-22 20:04:00", "paddelball", 90, kcal=811.0, avg_hr=131.0,
                       max_hr=181.0, training_load=96.0, bmr_kcal=150.0)),
        stored(workout(3, "2026-12-23 18:04:00", "running", 42, kcal=512.0,
                       avg_hr=148.0, max_hr=171.0, training_load=88.0, bmr_kcal=60.0,
                       distance_m=8000.0)),
        stored(workout(4, "2026-12-24 07:04:00", "running", 33, kcal=401.0,
                       avg_hr=152.0, max_hr=178.0, training_load=71.0, bmr_kcal=50.0,
                       distance_m=6100.0))])
    db.rate_workout(3, 4)


async def test_the_page_without_a_watch(db, user: User):
    await user.open("/activities")
    await user.should_see("Garmin not connected")
    await user.should_not_see("Per sport")


async def test_the_page_with_a_week_of_sport(db, user: User):
    a_week(db)
    await user.open("/activities")
    await user.should_see("Over 6 days, from your first recorded workout. How often "
                          "a week shows after 7 days.")
    for text in ("Per sport", "Side by side", "Sessions that stand out", "Every session",
                 "Lap swimming", "Padel", "Running",
                 "Distance 14.1 km · Pace 5:19 /km · felt 4.0 of 5 (1 time asked)",
                 "Fastest 100 m 1:47 · SWOLF 41 · one session: its own numbers, "
                 "not an average yet",
                 "Felt: 4 · Better than usual", "felt 4 of 5", "load 96", "181 bpm"):
        await user.should_see(text)
    sports = activities.per_sport(db.all_workouts(), activities.first_days(db.all_workouts()),
                                  "", clock.today())
    run, day = sports[0], "2026-12-20"
    assert run["type_key"] == "running" and run["per_week"] is None      # too early
    run = {**run, "first": day}
    assert page.often(run, "", TODAY) == ("2", "times", "since Sun 20 Dec")
    known = {**run, "per_week": 1.5}
    assert page.often(known, "", TODAY) == ("1.5", "a week", "2 times since Sun 20 Dec")
    assert page.often(known, "2026-12-22", TODAY)[2] == "2 times in all"
    assert page.often({**run, "per_week": 0.02}, "", TODAY)[0] == "<0.1"
    assert page.often({**run, "first": "2026-12-24"}, "", TODAY)[2] == "since today"


async def test_how_often_a_week_comes_first_and_the_total_beside_it(
        db, user: User, monkeypatch):
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 29, 20, 0))
    a_week(db)                                               # 4 sessions in 11 days
    await user.open("/activities")
    for text in ("Sessions a week", "2.5", "2.0", "0.9", "0.6",
                 "2 times since Wed 23 Dec", "1 time since Sat 19 Dec",
                 "How many times a week on average, counted from the first session of "
                 "that sport, and how many times in all.",
                 "Over 11 days, from your first recorded workout. That is short for an "
                 "average: how often a week can still change a lot."):
        await user.should_see(text)
    user.find(marker="range-30").click()                     # still the watch's 11 days
    await user.should_see("Over 11 days, from your first recorded workout.")


async def test_side_by_side_follows_the_measure(db, user: User):
    a_week(db)
    await user.open("/activities")
    await user.should_see("How many times in this period.")
    user.find(marker="measure-active_per_min").click()
    await user.should_see("Calories a minute without the resting burn")
    await user.should_see("10.7")                            # running: 803 kcal in 75 min
    await user.should_see("7.9")                             # swimming: 394 in 50


async def test_a_sport_that_is_new_is_named_and_not_averaged(db, user: User, monkeypatch):
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 29, 20, 0))
    a_week(db)
    db.save_garmin("garmin_workouts", [stored(workout(9, "2026-12-28 10:00:00", "cycling"))])
    await user.open("/activities")
    await user.should_see("Less than a week old, so not here yet: Cycling (1 time).")
    await user.should_see("since yesterday")
    user.find(marker="measure-avg_seconds").click()
    await user.should_not_see(marker="too-new")


async def test_a_range_and_a_removed_session(db, user: User):
    a_week(db)
    db.save_garmin("garmin_workouts", [stored(workout(
        9, "2026-10-01 10:00:00", "cycling", 120, max_hr=140.0))])
    await user.open("/activities")
    await user.should_see("Cycling")
    user.find(marker="range-30").click()
    await user.should_see("Over 30 days.")
    await user.should_not_see("Cycling")
    db.set_workout_removed(2)
    await user.open("/activities")
    await user.should_not_see("Padel")


def test_the_page_asks_twice_however_many_sessions(db):
    """One query for every workout, nothing per sport."""
    a_week(db)
    asked = []
    real = db.db.query
    db.db.query = lambda sql, *a, **k: asked.append(sql) or real(sql, *a, **k)
    try:
        db.all_workouts()
    finally:
        db.db.query = real
    assert len(asked) == 1


# --- records and splits ----------------------------------------------------------------
def test_a_record_is_within_its_sport_and_beats_three_before_it():
    runs = [workout(n, f"2026-12-{n:02d} 10:00:00", minutes=m, training_load=load)
            for n, m, load in ((1, 40, 90.0), (2, 30, 50.0), (3, 45, 60.0), (4, 50, 80.0))]
    padel = workout(9, "2026-12-09 10:00:00", "paddelball", 120, training_load=200.0)
    assert activities.best_of_sport(runs[:3]) == {}                  # two before it
    # the hardest is his first run: no record, there was nothing to beat
    assert activities.best_of_sport(runs + [padel]) == {4: ["longest"]}
    fifth = workout(5, "2026-12-05 10:00:00", minutes=50, training_load=95.0)
    assert activities.best_of_sport(runs + [fifth]) == {4: ["longest"], 5: ["hardest"]}
    sixth = workout(6, "2026-12-06 10:00:00", minutes=60, training_load=99.0)
    assert activities.best_of_sport(runs + [fifth, sixth]) == {6: ["longest", "hardest"]}
    unknown = workout(7, "2026-12-07 10:00:00", minutes=10)          # no training load
    assert activities.best_of_sport([unknown] * 5) == {}


def _swims(*seconds) -> list[dict]:
    return [workout(n, f"2026-12-{n:02d} 10:00:00", "lap_swimming", 50, fastest_100_s=s)
            for n, s in enumerate(seconds, start=1)]


def test_a_swim_against_the_best_before_it():
    swims = _swims(110.0, 107.4, None, 112.0, 104.0)
    assert activities.splits(swims) == {1: None, 2: -3, 4: 5, 5: -3}
    assert [activities.split_text(g) for g in (-3, 5, 0, -64)] == [
        "−0:03", "+0:05", "±0:00", "−1:04"]
    assert activities.best_of_sport(swims)[5] == ["fastest 100 m"]
    assert activities.splits([workout(1, "2026-12-01 10:00:00")]) == {}


async def test_the_page_tags_a_record_and_shows_the_split(db, user: User, monkeypatch):
    swims = _swims(110.0, 108.0, 112.0, 104.0)
    db.save_garmin("garmin_workouts", [stored(s) for s in swims])
    await user.open("/activities")
    await user.should_see("Record: fastest 100 m")                   # 20 days ago
    await user.should_see("−0:04")
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 5, 20, 0))
    await user.open("/activities")
    await user.should_see("New record: fastest 100 m")
    db.set_workout_removed(4)
    await user.open("/activities")
    await user.should_not_see(marker="record-tag")
