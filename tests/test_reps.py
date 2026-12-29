"""Reps from RepCounter: reading an activity file (``fit``), what is in it
(``reps``), and the check in Settings. ``repcounter.fit`` is made up, not a
workout of his: written with the encoder of Garmin's own garmin-fit-sdk, with
the fields RepCounter has: a minute at 48 reps a minute with 15 seconds of
rest, raw accelerometer data in between, as his app records."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
import requests
from nicegui.testing import User

from nutrition import fit, garmin, garmin_sync, reps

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


# --- the check in Settings ----------------------------------------------------------
@pytest.fixture()
def answers(monkeypatch):
    """Garmin's answer per activity id: bytes, or a status."""
    monkeypatch.setenv(garmin.KEY_ENV, "key")
    monkeypatch.setattr(garmin, "token", lambda **_: "token")
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    files: dict[int, bytes | int] = {}

    def request(session, method, url, **kwargs):
        assert "/download-service/files/activity/" in url
        got = files[int(url.rsplit("/", 1)[1])]
        response = requests.Response()
        response.status_code = got if isinstance(got, int) else 200
        response._content = b"" if isinstance(got, int) else got
        return response
    monkeypatch.setattr(requests.sessions.Session, "request", request)
    return files


def store(db, activity_id: int, type_key: str, name: str = "Workout") -> None:
    db.save_garmin("garmin_workouts", [{
        "activity_id": activity_id, "parent_id": None, "day": "2026-12-28",
        "start_local": f"2026-12-28 1{activity_id}:00:00", "type_key": type_key,
        "name": name, "raw": json.dumps({})}])


def test_the_check_says_what_each_file_holds(db, answers):
    store(db, 1, "other")
    store(db, 2, "running")                 # never asked for
    store(db, 3, "other", "RepCounter")
    answers.update({1: 403, 3: zipped()})
    first, second = garmin_sync.check_reps(db)
    assert first.startswith("RepCounter (other), 2026-12-28 13:00: 36 reps, average 50 a "
                            "minute, 60 pace points (45 above 0).")
    assert "Garmin refused the request (HTTP 403)" in second


def test_the_check_without_a_workout_to_look_at(db, answers):
    store(db, 2, "running")
    assert "No workout of the type" in garmin_sync.check_reps(db)[0]


async def test_the_check_in_settings(db, answers, user: User):
    store(db, 3, "other", "RepCounter")
    answers[3] = zipped()
    await user.open("/settings/garmin")
    user.find(marker="reps-check").click()
    await user.should_see("36 reps, average 50 a minute")
