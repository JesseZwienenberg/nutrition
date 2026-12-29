"""Kinds of day (nutrition/daytypes.py and the db methods behind them)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

import pytest
from nicegui.testing import User

from nutrition import assistant, clock, daytypes, garmin
from tests.test_garmin import _row, activity, summary

GOALS = {"energy_kcal": {"enabled": 1, "unhealthy_low": 1500, "healthy_low": 1900,
                         "ideal": 2200, "healthy_high": 2500, "unhealthy_high": 3000,
                         "weight": 1.0}}


def test_a_day_gets_a_label_and_loses_it_without_touching_the_other_flag(db):
    assert db.day_kinds() == {} and db.day_kind("2026-11-20") is None
    db.set_day_partial("2026-11-20", True)
    db.set_day_kind("2026-11-20", " Training ")
    db.set_day_kind("2026-11-21", "Rest")
    assert db.day_kinds() == {"2026-11-20": "Training", "2026-11-21": "Rest"}
    assert db.day_kinds(start="2026-11-21") == {"2026-11-21": "Rest"}
    assert db.is_day_partial("2026-11-20")                   # untouched
    db.set_day_partial("2026-11-20", False)
    assert db.day_kind("2026-11-20") == "Training"           # and the other way round
    db.set_day_kind("2026-11-20", None)
    db.set_day_kind("2026-11-21", None)
    assert db.day_kinds() == {}


def test_the_labels_on_offer_are_a_setting(db):
    assert daytypes.kinds(db) == daytypes.DEFAULT_KINDS
    saved = daytypes.set_kinds(db, ["  Padel  ", "padel", "", "Rest",
                                    "A very long label that goes on and on"])
    assert saved == ["Padel", "Rest", "A very long label th"]
    assert daytypes.kinds(db) == saved
    assert daytypes.set_kinds(db, []) == [] and daytypes.kinds(db) == daytypes.DEFAULT_KINDS
    assert len(daytypes.clean([str(i) for i in range(20)])) == daytypes.MAX_KINDS


def test_compare_groups_days_by_label():
    totals = {"d1": {"energy_kcal": 3000, "protein_g": 150},
              "d2": {"energy_kcal": 2600, "protein_g": 130},
              "d3": {"energy_kcal": 2200, "protein_g": 100},
              "d4": {"energy_kcal": 1800, "protein_g": 90},
              "d5": {"energy_kcal": 2000, "protein_g": 80}}
    kind_of = {"d1": "Training", "d2": "Training", "d3": "Rest", "d9": "Rest",
               "d5": "Old label"}
    rows = daytypes.compare(totals, kind_of, GOALS, ["energy_kcal", "protein_g"],
                            order=["Rest", "Training", "Party"])
    assert [(r.kind, r.days) for r in rows] == [
        ("Rest", 1), ("Training", 2), ("Old label", 1), (daytypes.UNLABELLED, 1)]
    training = rows[1]
    assert training.means == {"energy_kcal": 2800, "protein_g": 140}
    assert training.grade is not None and training.daily_grade is not None
    assert rows[0].grade == pytest.approx(10.0)              # 2,200 kcal: the ideal
    assert daytypes.compare({}, kind_of, GOALS, ["energy_kcal"]) == []
    assert daytypes.compare(totals, {}, {}, ["energy_kcal"])[0].grade is None


# --- from the watch -----------------------------------------------------------------
@pytest.fixture
def week(db, monkeypatch):
    """The watch worn from 14 to 20 December (today), except on the 17th.
    14 padel, 15 twice "other", 16 other and running, 18 a walk, 19 nothing."""
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 20, 12, 0))
    db.save_garmin("garmin_days", [_row(garmin.day_row, summary(f"2026-12-{d}"))
                                   for d in (14, 15, 16, 18, 19, 20)])
    unworn = summary("2026-12-17", movement={"steps": {"value": 0}})
    db.save_garmin("garmin_days", [_row(garmin.day_row, unworn)])
    for n, (d, kind) in enumerate([(14, "padel"), (15, "other"), (15, "other"), (16, "other"),
                                   (16, "running"), (18, "walking")]):
        workout(db, n + 1, d, kind)
    return db


def workout(db, n: int, day: int, kind: str, **over) -> None:
    db.save_garmin("garmin_workouts", [_row(garmin.workout_row, activity(
        n, f"2026-12-{day} 1{n % 10}:00:00", kind, **over))])


def labels(db) -> dict[int, str]:
    return {int(d[-2:]): k for d, k in
            daytypes.by_day(db, "2026-12-01", "2026-12-31").items()}


def test_training_and_rest_come_from_the_watch(week):
    assert labels(week) == {14: "Training", 15: "Rest", 16: "Training", 18: "Rest",
                            19: "Rest"}                # not worn on the 17th; today is not over
    assert week.day_kinds() == {}                      # nothing is stored
    assert daytypes.of_day(week, "2026-12-14") == "Training"
    assert daytypes.by_day(week, "2026-12-15", "2026-12-15") == {"2026-12-15": "Rest"}
    assert assistant.day_summary(week, "2026-12-14")["kind_of_day"] == "Training"
    workout(week, 20, 20, "padel")
    assert labels(week)[20] == "Training"              # at once, also today


def test_yesterday_is_no_rest_day_before_the_watch_has_synced_today(week):
    week.db.execute("DELETE FROM garmin_days WHERE day = ?", ("2026-12-20",))
    assert 19 not in labels(week) and labels(week)[18] == "Rest"
    workout(week, 19, 19, "padel")
    assert labels(week)[19] == "Training"


def test_his_own_label_wins(week):
    week.set_day_kind("2026-12-14", "Party")
    week.set_day_kind("2026-12-19", "Training")
    week.set_day_kind("2026-12-18", "")
    got = labels(week)
    assert (got[14], got[19]) == ("Party", "Training") and 18 not in got
    week.set_day_kind("2026-12-14", None)
    assert labels(week)[14] == "Training"


def test_which_types_count_is_his_choice(week):
    assert daytypes.counts(week, ["other", "walking", "padel", "new_sport"]) == {
        "other": False, "walking": False, "padel": True, "new_sport": True}
    daytypes.set_counts(week, "walking", True)
    daytypes.set_counts(week, "padel", False)
    got = labels(week)
    assert (got[14], got[15], got[18]) == ("Rest", "Rest", "Training")


def test_a_removed_workout_and_the_parts_of_one_do_not_count(week):
    week.set_workout_removed(1)                         # the first: the 14th is unknown now
    assert 14 not in labels(week)
    workout(week, 30, 19, "multi_sport", isParent=True)
    workout(week, 31, 19, "running", parentId=30)
    assert labels(week)[15] == "Rest" and labels(week)[19] == "Training"
    assert week.workout_types() == {"multi_sport": 1, "other": 3, "running": 1, "walking": 1}
    week.set_workout_removed(30)
    assert labels(week)[19] == "Rest"


def test_nothing_before_the_first_workout_or_off_the_list(week):
    for n in (1, 2, 3):                                 # the workouts before the 16th
        week.set_workout_removed(n)
    assert sorted(labels(week)) == [16, 18, 19]
    daytypes.set_kinds(week, ["training", "Feest"])     # his own spelling, and no Rest
    assert labels(week) == {16: "training"}


def test_without_a_watch_there_is_nothing(db):
    assert daytypes.from_watch(db, "2026-12-01", "2026-12-31") == {}


def test_a_tap_always_changes_what_the_day_shows():
    for watch in (None, "Training", "Rest"):
        for own in (None, "", "Training", "Rest", "Party"):
            shows = watch if own is None else own
            for tapped in ("Training", "Rest", "Party"):
                kept = daytypes.after_tap(tapped, own, watch)
                after = watch if kept is None else kept
                assert after == tapped if tapped != shows else after != tapped


async def test_the_label_on_today(week, user: User):
    await user.open("/today/2026-12-14")
    await user.should_see("from your watch")
    user.find(marker="kind-Party").click()
    await user.should_not_see("from your watch")
    assert week.day_kind("2026-12-14") == "Party"
    user.find(marker="kind-Party").click()              # off: the watch's again
    await user.should_see("from your watch")
    user.find(marker="kind-Training").click()           # the watch's off: none
    await user.should_not_see("from your watch")
    assert daytypes.of_day(week, "2026-12-14") is None
    user.find(marker="kind-Training").click()
    assert daytypes.of_day(week, "2026-12-14") == "Training"


async def test_removing_a_workout_changes_the_label_on_today(week, user: User):
    await user.open("/today/2026-12-16")
    user.find(marker="remove-workout-5").click()
    await user.should_see("Removed Running")
    for _ in range(100):                                # the refresh runs just after the tap
        pressed = [b.props["aria-pressed"] for b in user.find(marker="kind-Rest").elements]
        if pressed == ["true"]:
            break
        await asyncio.sleep(0.03)
    assert pressed == ["true"]


async def test_the_switches_in_settings(week, user: User):
    await user.open("/settings/days")
    await user.should_see("What counts as training")
    user.find(marker="training-type-other").click()
    assert daytypes.counts(week, ["other"]) == {"other": True}
    assert json.loads(week.db.query_one("SELECT value FROM settings WHERE key = ?",
                                        ("training_types",))["value"]) == {"other": True}
