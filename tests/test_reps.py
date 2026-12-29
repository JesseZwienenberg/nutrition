"""Reps from RepCounter: reading an activity file (``fit``), what is in it
(``reps``), what the sync keeps, and the line and chart on Today and
Activities. ``repcounter.fit`` is made up, not a
workout of his: written with the encoder of Garmin's own garmin-fit-sdk, with
the fields RepCounter has: a minute at 48 reps a minute with 15 seconds of
rest, raw accelerometer data in between, as his app records."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
import requests
from alembic import command
from nicegui.testing import User

from nutrition import clock, fit, garmin, garmin_sync, reps, schema
from nutrition.core import db as core_db

FILE = (Path(__file__).parent / "repcounter.fit").read_bytes()


def zipped(data: bytes = FILE, name: str = "1_ACTIVITY.fit") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        packed.writestr(name, data)
    return out.getvalue()


def test_the_reps_in_a_file():
    file = fit.read(fit.unzip(zipped()))
    assert file.custom == {"rep_pace": "reps/min", "total_reps": "reps",
                           "average_rep_pace": "reps/min"}
    got = reps.of_file(file)
    assert (got.total, got.average) == (36, 50)
    assert len(got.pace) == 60
    assert got.pace[0] == (0, 48) and got.pace[30] == (30, 0) and got.pace[59] == (59, 48)


def test_garmins_own_fields_are_read_too():
    records = [m for m in fit.read(FILE).messages if m.number == fit.RECORD]
    assert [m.fields[3] for m in records[:3]] == [100, 101, 102]      # heart rate


def test_a_file_without_reps_has_none():
    assert reps.of_file(fit.File([fit.Message(fit.RECORD, {253: 1, 3: 100})], {})) is None


@pytest.mark.parametrize("data", [b"", b"nope", b"<html>" * 50, FILE[:5000], zipped(name="a.txt")])
def test_what_is_not_a_whole_activity_file_says_so(data):
    with pytest.raises(fit.FitError):
        fit.read(fit.unzip(data))


def test_the_average_leaves_out_rests_and_pauses():
    assert reps.mean_pace([(0, 0), (1, 40), (2, 50), (3, 0), (60, 0)]) == 45.0
    assert reps.mean_pace([(0, 40), (4, 50), (5, 0)]) == 42.0          # a point per 4 seconds
    assert reps.mean_pace([(0, 40), (1, 50), (300, 40), (301, 0)]) == 40.0   # paused at 50
    assert reps.mean_pace([(0, 0), (1, 0)]) is None
    assert reps.mean_pace([]) is None


def test_the_line_is_kept_as_its_changes():
    assert reps.shortened([(0, 0), (1, 0), (2, 48), (3, 48), (4, 0), (5, 0)]) == [
        (0, 0), (2, 48), (4, 0), (5, 0)]
    assert reps.shortened([(0, 48), (1, 48), (300, 50)]) == [(0, 48), (2, 0), (300, 50)]
    assert reps.shortened([]) == []


# --- the sync -----------------------------------------------------------------------
@pytest.fixture()
def answers(monkeypatch):
    """Garmin's answers per activity id, in turn: bytes, or a status. The last
    one stays."""
    monkeypatch.setenv(garmin.KEY_ENV, "key")
    monkeypatch.setattr(garmin, "token", lambda **_: "token")
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 28, 20, 0))
    files: dict[int, list] = {}
    files["asked"] = asked = []

    def request(session, method, url, **kwargs):
        assert "/download-service/files/activity/" in url
        activity_id = int(url.rsplit("/", 1)[1])
        asked.append(activity_id)
        left = files[activity_id]
        got = left.pop(0) if len(left) > 1 else left[0]
        response = requests.Response()
        response.status_code = got if isinstance(got, int) else 200
        response._content = b"" if isinstance(got, int) else got
        return response
    monkeypatch.setattr(requests.sessions.Session, "request", request)
    return files


def store(db, activity_id: int, name: str = "RepCounter", type_key: str = "other") -> None:
    db.save_garmin("garmin_workouts", [{
        "activity_id": activity_id, "parent_id": None, "day": "2026-12-28",
        "start_local": f"2026-12-28 1{activity_id}:00:00", "type_key": type_key,
        "name": name, "duration_s": 60.0, "raw": json.dumps({})}])


def test_the_reps_of_a_workout_are_kept(db, answers):
    store(db, 1)
    store(db, 2, "Utrecht Running", "running")              # never asked for
    answers[1] = [zipped()]
    assert garmin_sync.fetch_reps(db) == 1
    kept = db.workout_reps(1)
    assert (kept["total"], kept["average"], kept["watch_average"]) == (36, 48.0, 50)
    assert kept["pace"] == [[0, 48], [25, 0], [40, 48], [59, 48]]
    rows = {w["activity_id"]: (w["reps"], w["rep_pace"], w["reps_read"])
            for w in db.garmin_workouts("2026-12-28")}
    assert rows == {1: (36, 48.0, 1), 2: (None, None, 0)}
    assert {w["activity_id"]: w["reps"] for w in db.all_workouts()} == {1: 36, 2: None}
    store(db, 1)                                            # the next sync's overlap
    assert garmin_sync.fetch_reps(db) == 0
    assert answers["asked"] == [1]
    assert db.workout_reps(1)["total"] == 36


def test_a_504_is_asked_again_at_once_and_at_the_next_sync(db, answers):
    store(db, 1)
    store(db, 2)
    answers.update({1: [504, zipped()], 2: [504, 504, zipped()]})
    assert garmin_sync.fetch_reps(db) == 1
    assert answers["asked"] == [2, 2, 1, 1]
    assert db.workout_reps(2) is None
    assert garmin_sync.fetch_reps(db) == 1
    assert db.workout_reps(2)["total"] == 36


def test_older_workouts_get_their_reps_in_the_same_sync(db, answers):
    for n in range(1, 10):
        store(db, n)
        answers[n] = [zipped()]
    assert garmin_sync.fetch_reps(db) == 9


def test_a_garmin_that_is_down_is_left_alone_after_two_files(db, answers):
    for n in range(1, 6):
        store(db, n)
        answers[n] = [504]
    assert garmin_sync.fetch_reps(db) == 0
    assert answers["asked"] == [5, 5, 4, 4]


@pytest.mark.parametrize("answer", [b"<html>", "no reps"])
def test_a_file_without_reps_is_not_asked_for_again(db, answers, monkeypatch, answer):
    store(db, 1)
    answers[1] = [zipped() if answer == "no reps" else answer]
    if answer == "no reps":
        monkeypatch.setattr(reps, "of_file", lambda file: None)
    assert garmin_sync.fetch_reps(db) == 0
    assert garmin_sync.fetch_reps(db) == 0
    assert answers["asked"] == [1]
    assert db.workout_reps(1) is None


def test_the_sync_reads_the_reps_and_survives_their_failure(db, answers, monkeypatch):
    store(db, 1)
    answers[1] = [500]
    monkeypatch.setattr(garmin_sync, "_fetch", lambda start, end: {"garmin_workouts": []})
    assert garmin_sync.sync(db, force=True) == "ok"
    answers[1] = [zipped()]
    assert garmin_sync.sync(db, force=True) == "ok"
    assert db.workout_reps(1)["total"] == 36


def test_the_table_comes_and_goes_with_its_migration(db):
    assert schema.workout_reps in schema.COPY_ORDER
    store(db, 1)
    before = db.db.query("SELECT * FROM garmin_workouts")
    cfg = core_db.alembic_config(db.db.engine)
    command.downgrade(cfg, "0026")
    command.upgrade(cfg, "0027")
    assert db.db.query("SELECT * FROM garmin_workouts") == before
    assert db.workout_reps(1) is None


# --- on the pages -------------------------------------------------------------------
@pytest.mark.parametrize("address", ["/today/2026-12-28", "/activities"])
async def test_the_reps_of_a_workout_on_a_page(db, answers, user: User, address):
    store(db, 1)
    answers[1] = [zipped()]
    garmin_sync.fetch_reps(db)
    await user.open(address)
    await user.should_see("36 reps · avg 48/min")
    user.find(marker="reps-1").click()
    await user.should_see(marker="rep-chart")
    await user.should_see("Your watch says 50")


async def test_reps_still_to_come_and_workouts_without_them(db, answers, user: User):
    store(db, 1, "Utrecht Running", "running")
    await user.open("/today/2026-12-28")
    await user.should_see("Running")
    await user.should_not_see(marker="reps-waiting")
    store(db, 2)
    await user.open("/today/2026-12-28")
    await user.should_see("Reps not in yet")
