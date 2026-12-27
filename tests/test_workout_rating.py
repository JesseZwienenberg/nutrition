"""How a workout went, in one tap (workoutrating.py, ui.ask_about_workout):
which workouts are asked about and for how long, what is saved, and the
question on a page."""
from __future__ import annotations

import json
from datetime import datetime

import pytest
from nicegui.testing import User

from nutrition import clock, garmin, garmin_sync, settings, workoutrating

NOW = datetime(2026, 12, 24, 20, 0)


def workout(activity_id: int, start: str, type_key: str = "running", **over) -> dict:
    return {"activity_id": activity_id, "parent_id": None, "day": start[:10],
            "start_local": start, "type_key": type_key, "name": "A workout",
            "duration_s": 2520.0, "kcal": 512.0, "avg_hr": 148.0, "max_hr": 171.0,
            "raw": json.dumps({}), **over}


@pytest.fixture()
def watch(db, monkeypatch):
    """A key, and it is 24 December, 20:00."""
    monkeypatch.setenv(garmin.KEY_ENV, "a-key")
    monkeypatch.setattr(clock, "_now", lambda: NOW)
    return db


# --- which workouts ------------------------------------------------------------------
@pytest.mark.parametrize("type_key, asked", [
    ("running", True), ("lap_swimming", True), ("strength_training", True),
    ("hiit", True), ("other", False), (None, False),
    ("paddelball", False), ("padel", False), ("Padel", False), ("walking", False), ("casual_walking", False)])
def test_every_sport_but_padel_walks_and_other(type_key, asked):
    assert workoutrating.asked_about(type_key) is asked
    assert workoutrating.asked_about(type_key, {"rowing": True}) is asked


def test_what_he_chose_wins():
    choices = {"running": False, "padel": True, "other": True}
    assert not workoutrating.asked_about("running", choices)
    assert workoutrating.asked_about("padel", choices)
    assert workoutrating.asked_about(None, choices)            # no type is "other"
    rows = [workout(1, "2026-12-24 18:00:00"), workout(2, "2026-12-24 19:00:00", "padel")]
    assert [w["activity_id"] for w in workoutrating.to_ask(rows, NOW, choices)] == [2]


def test_asked_for_two_days_oldest_first():
    rows = [workout(3, "2026-12-24 18:00:00"), workout(1, "2026-12-22 19:59:59"),
            workout(2, "2026-12-22 20:00:00"), workout(4, "2026-12-24 21:00:00"),
            workout(5, "2026-12-23 10:00:00", "padel"), workout(6, "no time")]
    assert [w["activity_id"] for w in workoutrating.to_ask(rows, NOW)] == [2, 3]
    assert workoutrating.since_day(NOW) == "2026-12-22"


def test_the_words():
    assert workoutrating.words(4) == "4 · Better than usual"
    assert workoutrating.words(None) == ""
    assert list(workoutrating.SCALE) == [1, 2, 3, 4, 5]


# --- what is stored ------------------------------------------------------------------
def test_a_rating_a_skip_and_a_second_answer(db):
    db.save_garmin("garmin_workouts", [workout(1, "2026-12-24 18:00:00"),
                                       workout(2, "2026-12-24 19:00:00")])
    assert [w["activity_id"] for w in db.unrated_workouts("2026-12-22")] == [1, 2]
    db.rate_workout(1, 4)
    db.rate_workout(2, None)                                  # skipped: asked, left empty
    assert db.unrated_workouts("2026-12-22") == []
    assert db.workout_ratings() == {1: 4, 2: None}
    db.rate_workout(1, 5)
    assert db.workout_ratings()[1] == 5
    for wrong in (0, 6, 3.5, "4"):
        with pytest.raises(ValueError):
            db.rate_workout(1, wrong)


def test_not_parts_not_removed_not_before_the_day_activities_count_from(db):
    db.save_garmin("garmin_workouts", [
        workout(1, "2026-12-21 18:00:00"), workout(2, "2026-12-23 18:00:00"),
        workout(3, "2026-12-23 18:10:00", parent_id=2),
        workout(4, "2026-12-24 09:00:00"), workout(5, "2026-12-20 09:00:00")])
    db.set_workout_removed(4)
    assert [w["activity_id"] for w in db.unrated_workouts("2026-12-21")] == [1, 2]
    settings.set_text(db, "activities_from", "2026-12-22")
    assert [w["activity_id"] for w in db.unrated_workouts("2026-12-21")] == [2]


def test_a_sync_never_touches_a_rating(db):
    db.save_garmin("garmin_workouts", [workout(1, "2026-12-24 18:00:00")])
    db.rate_workout(1, 2)
    db.save_garmin("garmin_workouts", [workout(1, "2026-12-24 18:00:00", kcal=530.0)])
    assert db.workout_ratings() == {1: 2}


def test_a_backup_holds_the_ratings():
    from nutrition import schema
    assert schema.workout_ratings in schema.COPY_ORDER


def test_the_choices_are_kept(db):
    assert garmin_sync.rating_choices(db) == {}
    garmin_sync.set_rating_choice(db, "running", False)
    garmin_sync.set_rating_choice(db, "other", True)
    garmin_sync.set_rating_choice(db, "other", False)
    assert garmin_sync.rating_choices(db) == {"running": False, "other": False}


# --- when a page looks ---------------------------------------------------------------
@pytest.mark.workout_question
def test_no_key_no_look(db, monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    assert garmin_sync.may_have_to_rate() is False


@pytest.mark.workout_question
def test_looks_stop_until_a_sync_or_an_hour(watch, monkeypatch):
    assert garmin_sync.may_have_to_rate()
    garmin_sync.nothing_to_rate()
    assert not garmin_sync.may_have_to_rate()
    garmin_sync._to_rate["maybe"] = True                      # a sync stored workouts
    garmin_sync.rate_later()
    assert not garmin_sync.may_have_to_rate()
    moment = garmin_sync.time.monotonic()
    monkeypatch.setattr(garmin_sync.time, "monotonic",
                        lambda: moment + garmin_sync.ASK_AGAIN_SECONDS + 1)
    assert garmin_sync.may_have_to_rate()


# --- the question on a page ------------------------------------------------------------
@pytest.mark.workout_question
async def test_one_tap_saves_and_then_shows_the_numbers(watch, user: User):
    watch.save_garmin("garmin_workouts", [workout(7, "2026-12-24 18:04:10")])
    await user.open("/today")
    await user.should_see("How strong did you feel?")
    await user.should_see("Running · today 18:04 · 42 min")
    await user.should_see("When in doubt: 3.")
    await user.should_not_see("max 171 bpm")                 # not before the tap
    user.find(marker="rate-4").click()
    await user.should_see("4 · Better than usual")
    for number in ("avg 148 bpm", "max 171 bpm", "512 kcal"):
        await user.should_see(number)
    assert watch.workout_ratings() == {7: 4}
    user.find(marker="rate-change").click()
    await user.should_see("How strong did you feel?")
    user.find(marker="rate-2").click()
    await user.should_see("2 · Worse than usual")
    assert watch.workout_ratings() == {7: 2}
    user.find(marker="rate-done").click()
    await user.should_not_see("2 · Worse than usual")
    await user.open("/today")                                # answered: never again
    await user.should_not_see("How strong did you feel?")


@pytest.mark.workout_question
async def test_skip_leaves_it_empty_and_the_next_one_comes(watch, user: User):
    watch.save_garmin("garmin_workouts", [
        workout(7, "2026-12-23 18:04:10", "lap_swimming"),
        workout(8, "2026-12-24 09:30:00", "strength_training")])
    await user.open("/")
    await user.should_see("Lap swimming · yesterday 18:04 · 42 min")
    user.find(marker="rate-skip").click()
    await user.should_see("Strength training · today 09:30 · 42 min")
    user.find(marker="rate-5").click()
    await user.should_see("5 · Great")
    await user.should_see("Done")
    assert watch.workout_ratings() == {7: None, 8: 5}


@pytest.mark.workout_question
async def test_no_question_about_padel_a_walk_other_or_an_old_one(watch, user: User):
    watch.save_garmin("garmin_workouts", [
        workout(1, "2026-12-24 18:00:00", "paddelball"),
        workout(2, "2026-12-24 12:00:00", "walking"),
        workout(3, "2026-12-21 18:00:00"),
        workout(4, "2026-12-24 15:00:00", "other")])
    await user.open("/today")
    await user.should_see("Add food")
    await user.should_not_see("How strong did you feel?")
    assert garmin_sync.may_have_to_rate() is False            # the next page does not look


@pytest.mark.workout_question
async def test_the_switches_in_settings(watch, user: User):
    watch.save_garmin("garmin_workouts", [workout(1, "2026-12-24 18:00:00", "other")])
    watch.rate_workout(1, 4)
    watch.save_garmin("garmin_workouts", [workout(2, "2026-12-24 19:00:00", "other"),
                                          workout(3, "2026-12-20 19:00:00", "running")])
    await user.open("/settings/garmin")
    await user.should_see("Ask how it went")
    await user.should_see("Padel")
    await user.should_not_see("Paddelball")
    on = {key: next(iter(user.find(marker=f"rating-type-{key}").elements)).value
          for key in ("paddelball", "walking", "other", "running")}
    assert on == {"paddelball": False, "walking": False, "other": False, "running": True}
    assert garmin_sync.may_have_to_rate() is False            # that look found nothing
    user.find(marker="rating-type-other").click()
    assert garmin_sync.rating_choices(watch) == {"other": True}
    await user.open("/today")                                 # looks again, and asks
    await user.should_see("Other · today 19:00 · 42 min")
    user.find(marker="rate-3").click()
    await user.should_see("3 · Normal")
    await user.open("/settings/garmin")
    user.find(marker="rating-type-other").click()
    assert garmin_sync.rating_choices(watch) == {"other": False}
    assert watch.workout_ratings() == {1: 4, 2: 3}            # given ratings stay


@pytest.mark.workout_question
async def test_later_asks_again_only_after_a_while(watch, user: User):
    watch.save_garmin("garmin_workouts", [workout(7, "2026-12-24 18:04:10")])
    await user.open("/today")
    await user.should_see("How strong did you feel?")
    garmin_sync.rate_later()                                  # what closing it does
    await user.open("/today")
    await user.should_see("Add food")
    await user.should_not_see("How strong did you feel?")
    assert watch.workout_ratings() == {}


@pytest.mark.workout_question
async def test_a_sync_that_stored_a_workout_makes_pages_look_again(watch, user: User, monkeypatch):
    import requests
    from tests.test_garmin import Garmin, activity
    garmin.forget_token()
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})   # no sync by a page
    garmin_sync.nothing_to_rate()
    Garmin(monkeypatch, workouts={"2026-12-24": [activity(77, "2026-12-24 18:04:10")]})
    assert garmin_sync.sync(watch, force=True) == "ok"
    assert garmin_sync.may_have_to_rate()
    await user.open("/today")
    await user.should_see("How strong did you feel?")


async def test_without_the_mark_no_page_asks(watch, user: User):
    watch.save_garmin("garmin_workouts", [workout(7, "2026-12-24 18:04:10")])
    await user.open("/today")
    await user.should_see("Add food")
    await user.should_not_see("How strong did you feel?")
