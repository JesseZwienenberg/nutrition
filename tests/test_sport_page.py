"""One sport in depth: what a session's pace tells (``reps.closer``), the
numbers per sport (``sportstats``) and the page /activities/<sport>. RepCounter
is a sport of its own, also with sessions whose file holds no reps."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
from nicegui.testing import User

from nutrition import activities, clock, garmin, reps, sevendays, sportstats
from nutrition import ui as ui_
from nutrition.db import NutritionDB

TODAY = date(2026, 12, 29)


@pytest.fixture(autouse=True)
def it_is_29_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 29, 20, 0))


def workout(activity_id: int, day: str, type_key: str = "running", minutes: float = 40,
            **over) -> dict:
    return {**{c: None for c in garmin.WORKOUT_DETAILS}, "activity_id": activity_id,
            "parent_id": None, "day": day, "start_local": f"{day} 10:00:00",
            "type_key": type_key, "name": "A workout", "duration_s": minutes * 60,
            "kcal": 500.0, "avg_hr": 150.0, "rating": None, **over}


def counter(activity_id: int, day: str, **over) -> dict:
    return workout(activity_id, day, "other", **{"name": "RepCounter", **over})


def store(db: NutritionDB, *rows: dict) -> None:
    db.save_garmin("garmin_workouts", [
        {**{k: v for k, v in row.items() if k not in ("rating", "reps")},
         "raw": json.dumps({})} for row in rows])


def measure(sport: str, key: str) -> sportstats.Measure:
    return next(m for m in sportstats.of_sport(sport) if m.key == key)


# --- a session's pace, closer --------------------------------------------------------
def test_sets_rests_and_the_best_minute():
    # 60 s at 60, 10 s rest, 30 s at 40, a 3 s hitch, 30 s at 40, 7 s rest at the end
    pace = [[0, 60], [60, 0], [70, 40], [100, 0], [103, 40], [133, 0], [139, 0]]
    got = reps.closer(100, pace)
    assert got["moving_s"] == 120
    assert got["moving_share"] == pytest.approx(100 * 120 / 140)
    assert got["sets"] == 2                              # 3 seconds is no rest
    assert got["longest_set_s"] == 63
    assert got["best_minute"] == 60
    assert got["biggest_set"] == pytest.approx(60)       # 60 of the 100 by the pace
    assert got["second_half"] == pytest.approx(100 * 40 / 60)
    assert got["parts"] == [60] * 5 + [40] * 5


def test_what_cannot_be_said_is_none():
    assert set(reps.closer(None, []).values()) == {None}
    assert set(reps.closer(0, [[0, 0], [50, 0]]).values()) == {None}
    short = reps.closer(None, [[0, 50], [30, 50]])
    assert (short["moving_s"], short["sets"]) == (31, 1)
    assert (short["best_minute"], short["second_half"], short["parts"],
            short["biggest_set"]) == (None,) * 4


def test_the_stored_line_gives_back_every_second():
    line = [(0, 0), (1, 48), (2, 48), (3, 50), (4, 0), (5, 0)]
    assert reps.by_second(reps.shortened(line)) == [v for _, v in line]
    assert len(reps.by_second([[0, 40], [10 ** 7, 40]])) == reps.LONGEST_S


# --- the numbers -----------------------------------------------------------------------
def test_repcounter_is_a_sport_of_its_own():
    row = counter(1, "2026-12-28")
    assert activities.sport_of(row) == "repcounter"
    assert ui_.workout_name(row) == ui_.workout_name({"type_key": "repcounter"}) == "RepCounter"
    other = workout(2, "2026-12-28", "other")
    assert activities.sport_of(other) == "other" and ui_.workout_name(other) == "Other"
    week = sevendays.per_sport([row, other], ["2026-12-28"])
    assert [ui_.workout_name(r) for r in week] == ["Other"]        # it is no workout


def test_an_average_leaves_out_the_sessions_without_reps():
    rows = sportstats.with_reps(
        [counter(1, "2026-12-22"), counter(2, "2026-12-24", reps=0),
         counter(3, "2026-12-26", reps=900, rep_pace=45.0),
         counter(4, "2026-12-28", reps=1100, rep_pace=50.0)],
        {3: [[0, 45], [599, 45]], 4: [[0, 50], [1799, 50]]})
    found = {s.measure.key: s for s in sportstats.summaries("repcounter", rows)}
    assert (found["reps"].sessions, found["reps"].average) == (2, 1000)
    assert found["rep_pace"].average == pytest.approx(48.75)      # 30 min against 10
    assert found["reps"].low[0]["activity_id"] == 3
    assert found["duration"].sessions == 4
    latest, before, count = sportstats.shape(rows)
    assert (latest, before, count) == ([50] * 10, [45] * 10, 1)


def test_each_sport_has_its_own_numbers():
    keys = lambda sport: [m.key for m in sportstats.of_sport(sport)]     # noqa: E731
    assert keys("trail_running")[:2] == ["distance", "pace"]
    assert keys("lap_swimming")[:3] == ["distance", "pace_100", "fastest_100"]
    assert keys("cycling")[:2] == ["distance", "speed"]
    assert keys("paddelball")[0] == "duration"
    swim = workout(1, "2026-12-20", "lap_swimming", 50, distance_m=1600.0, moving_s=1728.0,
                   strokes=704.0, avg_hr=128.0)
    text = lambda key: sportstats.show(measure("lap_swimming", key),     # noqa: E731
                                       measure("lap_swimming", key).value(swim))
    assert (text("distance"), text("pace_100"), text("strokes_100"), text("per_beat")) == (
        "1,600", "1:48", "44", "0.25")
    assert text("swolf") == "–"
    assert sportstats.show(measure("repcounter", "sets"), 6) == "6"
    assert sportstats.show(measure("repcounter", "sets"), 5.88) == "5.9"


def test_the_average_pace_is_the_one_on_activities():
    runs = [workout(1, "2026-12-21", minutes=42, distance_m=8000.0),
            workout(2, "2026-12-23", minutes=33, distance_m=6100.0)]
    pace = measure("running", "pace")
    text = sportstats.show(pace, sportstats.average(pace, sportstats.points(pace, runs)))
    assert ("Pace", f"{text} /km") in activities.extras("running", runs)


def test_a_change_is_only_called_one_when_it_is_clear():
    load = measure("running", "load")

    def said(values, step=4):
        rows = [workout(n, (date(2026, 11, 1) + timedelta(days=step * n)).isoformat(),
                        training_load=float(v)) for n, v in enumerate(values)]
        return sportstats.change(load, sportstats.points(load, rows))
    assert said([50]) == ""
    assert said([50, 60, 70, 80, 90]).startswith("Too early")
    assert said([50, 60, 70, 80, 90, 100], step=1).startswith("Too early")   # six days
    assert said([50, 90, 60, 80, 55, 85]) == "No clear rise or fall over these sessions."
    assert said([50, 58, 70, 81, 90, 99]).startswith("Up by about 18 a week (95% interval +")
    assert said([99, 90, 81, 70, 58, 50]).startswith("Down by about 18 a week (95% interval −")


def test_per_week_counts_a_week_without_a_session():
    rows = [counter(1, "2026-12-08", reps=500), counter(2, "2026-12-13", reps=400),
            counter(3, "2026-12-22")]
    key, _, _, value = sportstats.volumes("repcounter", rows)[0]
    assert key == "reps"
    assert sportstats.per_week(rows, value, TODAY) == [
        ("2026-12-07", 900), ("2026-12-14", 0), ("2026-12-21", 0), ("2026-12-28", 0)]
    assert sportstats.per_week([], value, TODAY) == []
    assert [v[0] for v in sportstats.volumes("paddelball", rows)] == ["time", "sessions"]


def test_the_zones():
    rows = [workout(1, "2026-12-22", zone1_s=60.0, zone2_s=180.0),
            workout(2, "2026-12-23", zone2_s=160.0)]
    assert sportstats.zones(rows)[:2] == [("Zone 1", 60.0, 0.15), ("Zone 2", 340.0, 0.85)]
    assert sportstats.zones([workout(3, "2026-12-23")]) == []


# --- the page ----------------------------------------------------------------------------
def some_sessions(db: NutritionDB) -> None:
    store(db, counter(1, "2026-12-22", minutes=15), counter(2, "2026-12-24", minutes=15),
          counter(3, "2026-12-26", minutes=10), counter(4, "2026-12-28", minutes=30),
          workout(5, "2026-12-27", minutes=42, distance_m=8000.0))
    db.save_reps(1, None, None, None, [])                    # its file holds none
    db.save_reps(3, 450, 45.0, 46, [[0, 45], [599, 45]])
    db.save_reps(4, 1500, 50.0, 51, [[0, 50], [1799, 50]])


async def test_the_page_of_repcounter(db, user: User):
    some_sessions(db)
    await user.open("/activities/repcounter")
    for text in ("RepCounter", "1,950", "Reps in all", "975", "48.8",
                 "Over 4 sessions. 2 of them have reps. In 1 session the watch's file "
                 "holds none, so they only count for time, heart rate and calories. "
                 "For 1 session the next sync asks again.",
                 "Pace through a session", "Per week", "In numbers",
                 "No reps in the watch's file", "Reps not in yet: the next sync asks again",
                 "1,500 reps · 50.0 a minute · best minute 50 reps · time moving 30:00"):
        await user.should_see(text)
    await user.should_not_see("8.0 km")
    user.find(marker="sport-session-4").click()
    await user.should_see(marker="session-numbers")
    await user.should_see(marker="rep-chart")
    await user.should_see("avg 975")


async def test_the_page_of_a_run_and_the_way_there(db, user: User):
    some_sessions(db)
    await user.open("/activities")
    await user.should_see("Reps 1,950 · Average 975 a session")
    user.find(marker="open-running").click()
    await user.should_see("Every number of this sport, over all your sessions")
    await user.should_see("5:15")
    await user.should_not_see("Over time")                   # one session is no line
    await user.should_not_see("Reps in all")


async def test_a_sport_he_never_did(db, user: User):
    some_sessions(db)
    await user.open("/activities/repcounter")
    await user.should_see("10:00 · 10 min · avg 150 bpm")
    await user.open("/activities/sailing")
    await user.should_see("No Sailing sessions from your watch.")


def test_the_paces_in_one_query(db):
    some_sessions(db)
    assert db.rep_paces() == {3: [[0, 45], [599, 45]], 4: [[0, 50], [1799, 50]]}


def test_the_tiles_in_groups_with_the_highest_first():
    run = [workout(1, "2026-12-20", minutes=30, distance_m=6000.0),
           workout(2, "2026-12-22", minutes=30, distance_m=5000.0)]
    found = sportstats.summaries("running", run)
    named = sportstats.groups("running", found)
    assert [title for title, _ in named] == ["On the way", "The session", "Heart and effort"]
    assert sum(len(rows) for _, rows in named) == len(found)          # each in one group
    by_key = {s.measure.key: s for s in found}
    assert [(word, w["activity_id"]) for word, w, _ in sportstats.ends(by_key["distance"])] == [
        ("Longest", 1), ("Shortest", 2)]
    assert [word for word, *_ in sportstats.ends(by_key["pace"])] == ["Fastest", "Slowest"]
    assert sportstats.ends(by_key["duration"]) == []                  # both 30 minutes
