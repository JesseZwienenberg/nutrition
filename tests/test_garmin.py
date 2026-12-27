"""The Garmin sync: the key and its token, the four endpoints, what is read
from their answers, the tables, when it runs, and what Settings and Today
show. Garmin is never called: ``Garmin`` below answers in its place, with
records shaped like the examples on Garmin's Swagger page, and
``garmin_samples.json`` holds real answers from Jesse's Venu 4 (19 and 20
December 2026, through Garmin's gc-personal tool): the same shapes, without
his name, ids or profile photos, and with the health numbers changed by a few
percent, because the repo is public.
"""
from __future__ import annotations

import asyncio
import base64
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import requests
from alembic import command
from nicegui.testing import User

from nutrition import clock, garmin, garmin_sync, schema, settings
from nutrition import ui as app_ui
from nutrition.core import db as core_db

KEY = "the-secret-key"
TODAY = date(2026, 12, 20)
# what this machine is ahead of UTC: a stamp the app writes in UTC is read
# back as local time (pages/settings._when), so a test that pins one clock
# has to pin the other to match, wherever it runs
_OFFSET = datetime.now().astimezone().utcoffset() or timedelta(0)


def jwt(expires_in: float = 24 * 3600) -> str:
    import time
    claims = base64.urlsafe_b64encode(json.dumps(
        {"exp": time.time() + expires_in}).encode()).decode().rstrip("=")
    return f"header.{claims}.signature"


# --- records as the Swagger examples show them (trimmed to a few fields more
# --- than the app reads, so "raw keeps the rest" can be checked) ---------------
def summary(day: str, **over) -> dict:
    return {"uuid": "123e4567-e89b-12d3-a456-426655440000", "calendarDate": day,
            "source": "garmin", "includesWellnessData": True,
            "movement": {"steps": {"goal": 10000, "value": 5000, "distanceInMeters": 3810.0},
                         "floorsAscended": {"goal": 10, "value": 5}},
            "calories": {"burnedResting": 1000, "burnedActive": 500, "burnedTotal": 1500},
            "heartRate": {"minValue": 60, "maxValue": 180, "restingValue": 52},
            "stress": {"avgLevel": 50}, **over}


def activity(activity_id: int, start: str, type_key: str = "running", **over) -> dict:
    return {"activityId": activity_id, "activityName": "Utrecht Running",
            "startTimeLocal": start, "startTimeGMT": start,
            "activityType": {"typeId": 1, "typeKey": type_key, "parentTypeId": 17},
            "isParent": False, "parentId": 0, "distance": 8000.0,
            "duration": 2400.931884765625, "elapsedDuration": 2404.966064453125,
            "calories": 512.0, "bmrCalories": 60.0, "averageHR": 148.0, "maxHR": 171.0,
            "hrTimeInZone_3": 793.001, **over}


def night(day: str) -> dict:
    return {"id": 1, "calendarDate": day, "sleepTimeSeconds": 27000, "napTimeSeconds": 0,
            "sleepStartTimestampGMT": "2026-12-19T22:40:00.000Z",
            "sleepEndTimestampGMT": "2026-12-20T06:30:00.000Z",
            "deepSleepSeconds": 5400, "lightSleepSeconds": 15000, "remSleepSeconds": 6600,
            "awakeSleepSeconds": 1200, "avgHeartRate": 51,
            "sleepScores": {"overall": {"value": 81, "qualifierKey": "GOOD"}}}


def hrv(day: str) -> dict:
    return {"calendarDate": day, "weeklyAvg": 61, "lastNightAvg": 58,
            "lastNight5MinHigh": 92,
            "baseline": {"lowUpper": 48, "balancedLow": 52, "balancedUpper": 70},
            "status": "BALANCED", "feedbackPhrase": "HRV_BALANCED_2"}


class Garmin:
    """Stands in for requests: answers the token endpoint and the four data
    endpoints for the days asked, and remembers every call."""

    def __init__(self, monkeypatch, *, workouts=None):
        self.calls: list[dict] = []
        self.tokens = 0
        self.token_status = 200
        self.fail: dict[str, int] = {}            # path fragment -> status, once
        self.workouts = workouts if workouts is not None else {}
        monkeypatch.setattr(requests.sessions.Session, "request",
                            lambda session, method, url, **kw: self._request(method, url, **kw))

    def paths(self, fragment: str) -> list[dict]:
        return [c for c in self.calls if fragment in c["url"]]

    def _request(self, method, url, **kwargs):
        call = {"method": method, "url": url, "headers": dict(kwargs.get("headers") or {}),
                "params": dict(kwargs.get("params") or {}), "timeout": kwargs.get("timeout")}
        self.calls.append(call)
        for fragment, status in list(self.fail.items()):
            if fragment in url:
                del self.fail[fragment]
                return self._answer(status, text="nope")
        if url.endswith(garmin.TOKEN_PATH):
            if self.token_status != 200:
                return self._answer(self.token_status, text='{"message": "invalid credentials"}')
            self.tokens += 1
            return self._answer(200, text=jwt())
        if "/hrv-service/hrv/daily/" in url:
            start, end = url.rsplit("/", 2)[1:]
        else:
            start, end = call["params"]["startDate"], call["params"]["endDate"]
        days = [(date.fromisoformat(start) + timedelta(days=n)).isoformat()
                for n in range((date.fromisoformat(end) - date.fromisoformat(start)).days + 1)]
        if "dailysummaries" in url:
            return self._answer(200, {"data": [summary(d) for d in days]})
        if "search/activities" in url:
            found = [a for d in days for a in self.workouts.get(d, [])]
            first = call["params"]["start"]
            return self._answer(200, found[first:first + call["params"]["limit"]])
        if "dailySleepSummariesByDate" in url:
            return self._answer(200, [night(d) for d in days])
        if "/hrv-service/" in url:
            return self._answer(200, {"hrvSummaries": [hrv(d) for d in days], "userProfilePk": 1})
        raise AssertionError(f"not an endpoint the app should call: {url}")

    @staticmethod
    def _answer(status: int, payload=None, text: str | None = None):
        response = requests.Response()
        response.status_code = status
        body = "" if status == 204 else text if text is not None else json.dumps(payload)
        response._content = body.encode()
        return response


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """No key, no token and no memory of an earlier sync; it is 20 December,
    08:00."""
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    garmin.forget_token()
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": 0.0})
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 20, 8, 0))


@pytest.fixture()
def key(monkeypatch):
    monkeypatch.setenv(garmin.KEY_ENV, KEY)


# --- the key and the token ---------------------------------------------------------
def test_the_key_is_sent_to_the_token_endpoint_only(key, monkeypatch):
    fake = Garmin(monkeypatch)
    garmin.daily_summaries("2026-12-19", "2026-12-20")
    token_call, data_call = fake.calls
    assert token_call["method"] == "POST"
    assert token_call["url"] == garmin.BASE_URL + garmin.TOKEN_PATH
    assert token_call["headers"]["Authorization"] == f"ApiKey {KEY}"
    assert data_call["headers"]["Authorization"].startswith("Bearer header.")
    assert KEY not in json.dumps(data_call)
    assert all(c["timeout"] == garmin.TIMEOUT_SECONDS for c in fake.calls)


def test_a_token_is_used_until_its_last_hour(key, monkeypatch):
    fake = Garmin(monkeypatch)
    garmin.token()
    garmin.token()
    assert fake.tokens == 1
    monkeypatch.setitem(garmin._token, "expires_at", garmin._token["expires_at"] - 23.5 * 3600)
    garmin.token()
    assert fake.tokens == 2


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_says_so(key, monkeypatch, status):
    fake = Garmin(monkeypatch)
    fake.token_status = status
    with pytest.raises(garmin.GarminError) as problem:
        garmin.token()
    assert problem.value.kind == "key" and "refused the key" in str(problem.value)
    assert KEY not in str(problem.value)


def test_a_token_that_is_no_jwt_is_an_answer_the_app_cannot_read(key, monkeypatch):
    monkeypatch.setattr(requests.sessions.Session, "request",
                        lambda *a, **k: Garmin._answer(200, text="opaque"))
    with pytest.raises(garmin.GarminError) as problem:
        garmin.token()
    assert problem.value.kind == "answer"


@pytest.mark.parametrize("status,kind", [(429, "busy"), (401, "refused"), (403, "refused"),
                                         (500, "down"), (400, "answer")])
def test_what_went_wrong_has_a_kind(key, monkeypatch, status, kind):
    fake = Garmin(monkeypatch)
    fake.fail["dailysummaries"] = status
    with pytest.raises(garmin.GarminError) as problem:
        garmin.daily_summaries("2026-12-19", "2026-12-20")
    assert problem.value.kind == kind


def test_no_network_is_garmin_being_down(key):
    with pytest.raises(garmin.GarminError) as problem:      # conftest blocks requests
        garmin.token()
    assert problem.value.kind == "down"


def test_no_data_is_an_empty_list(key, monkeypatch):
    fake = Garmin(monkeypatch)
    fake.fail["/hrv-service/"] = 204                         # "no data", without content
    assert garmin.hrv_summaries("2026-12-19", "2026-12-20") == []


# --- the endpoints -----------------------------------------------------------------
def test_each_endpoint_is_asked_as_garmins_client_asks_it(key, monkeypatch):
    fake = Garmin(monkeypatch)
    garmin.daily_summaries("2026-12-01", "2026-12-20")
    garmin.activities("2026-12-01", "2026-12-20")
    garmin.sleep_summaries("2026-12-01", "2026-12-20")
    garmin.hrv_summaries("2026-12-01", "2026-12-20")
    days, search, sleep, hrv_call = fake.calls[1:]
    span = {"startDate": "2026-12-01", "endDate": "2026-12-20"}
    assert days["url"].endswith("/usersummary-service/v2/dailysummaries")
    assert days["params"] == span
    assert search["url"].endswith("/activitylist-service/activities/search/activities")
    assert search["params"] == {**span, "start": 0, "limit": 99, "excludeChildren": "false"}
    assert sleep["url"].endswith("/sleep-service/sleep/dailySleepSummariesByDate")
    assert sleep["params"] == span
    assert hrv_call["url"].endswith("/hrv-service/hrv/daily/2026-12-01/2026-12-20")
    assert all(c["method"] == "GET" for c in fake.calls[1:])


def test_activities_are_asked_page_after_page(key, monkeypatch):
    many = [activity(n, "2026-12-19 10:00:00") for n in range(1, 103)]
    fake = Garmin(monkeypatch, workouts={"2026-12-19": many})
    found = garmin.activities("2026-12-19", "2026-12-19")
    assert [a["activityId"] for a in found] == list(range(1, 103))
    assert [c["params"]["start"] for c in fake.paths("search/activities")] == [0, 99]


def test_ranges_of_four_weeks():
    assert garmin.chunks(date(2026, 11, 1), date(2026, 12, 20)) == [
        (date(2026, 11, 1), date(2026, 11, 28)), (date(2026, 11, 29), date(2026, 12, 20))]
    assert garmin.chunks(TODAY, TODAY) == [(TODAY, TODAY)]
    assert garmin.chunks(TODAY, TODAY - timedelta(days=1)) == []
    assert garmin.CHUNK_DAYS <= 31                  # the sleep endpoint's maximum


# --- what is read from a record ----------------------------------------------------
def test_a_daily_summary():
    assert garmin.day_row(summary("2026-12-20")) == {
        "day": "2026-12-20", "active_kcal": 500.0, "resting_kcal": 1000.0,
        "steps": 5000, "resting_hr": 52}


def test_movement_as_text_in_a_string_is_read_too():
    # the Swagger example shows it as JSON inside a string (and that example is
    # itself not valid JSON: then there are no steps, and nothing breaks)
    as_text = summary("2026-12-20", movement=json.dumps({"steps": {"value": 7001}}))
    assert garmin.day_row(as_text)["steps"] == 7001
    theirs = summary("2026-12-20", movement='{"steps":{"goal":10000,"value",5000}}')
    assert garmin.day_row(theirs)["steps"] is None


def test_what_is_missing_is_none_never_a_guess():
    assert garmin.day_row({"calendarDate": "2026-12-20"}) == {
        "day": "2026-12-20", "active_kcal": None, "resting_kcal": None,
        "steps": None, "resting_hr": None}
    assert garmin.day_row({"calories": {"burnedActive": 500}}) is None       # no date
    assert garmin.day_row(summary("2026-12-20", calories={"burnedActive": "500"})
                          )["active_kcal"] is None
    assert garmin.workout_row({"activityName": "no id"}) is None
    assert garmin.workout_row({"activityId": 5}) is None                      # no start
    assert garmin.sleep_row({"calendarDate": "not a date"}) is None
    assert garmin.hrv_row({"calendarDate": "2026-12-20"}) == {
        "day": "2026-12-20", "last_night_avg": None, "status": None}


def test_a_workout():
    assert garmin.workout_row(activity(77, "2026-12-19 18:04:10")) == {
        "activity_id": 77, "parent_id": None, "day": "2026-12-19",
        "start_local": "2026-12-19 18:04:10", "type_key": "running",
        "name": "Utrecht Running", "duration_s": 2400.931884765625, "kcal": 512.0,
        "avg_hr": 148.0}
    part = garmin.workout_row(activity(78, "2026-12-19 18:10:00", parentId=77))
    assert part["parent_id"] == 77


def test_a_night_and_its_hrv():
    assert garmin.sleep_row(night("2026-12-20")) == {
        "day": "2026-12-20", "sleep_s": 27000, "deep_s": 5400, "light_s": 15000,
        "rem_s": 6600, "awake_s": 1200}
    assert garmin.hrv_row(hrv("2026-12-20")) == {
        "day": "2026-12-20", "last_night_avg": 58.0, "status": "BALANCED"}


# --- the tables ---------------------------------------------------------------------
def _row(parse, record) -> dict:
    return {**parse(record), "raw": json.dumps(record)}


def test_a_second_fetch_replaces_the_record(db):
    db.save_garmin("garmin_days", [_row(garmin.day_row, summary("2026-12-20"))])
    later = summary("2026-12-20", calories={"burnedActive": 900, "burnedResting": 1700})
    db.save_garmin("garmin_days", [_row(garmin.day_row, later)])
    rows = db.db.query("SELECT * FROM garmin_days")
    assert len(rows) == 1 and rows[0]["active_kcal"] == 900
    assert json.loads(rows[0]["raw"]) == later         # the whole record, to read more later
    assert rows[0]["fetched_at"]


def test_a_session_with_parts_is_one_workout(db):
    session = activity(10, "2026-12-19 23:20:00", "multi_sport", isParent=True,
                       activityName="HYROX", calories=900.0, duration=4800.0)
    run_part = activity(11, "2026-12-19 23:20:00", "running", parentId=10, calories=300.0)
    gym_part = activity(12, "2026-12-20 00:05:00", "strength_training", parentId=10,
                        calories=250.0)            # after midnight: still its part
    padel = activity(13, "2026-12-19 10:00:00", "padel")
    orphan = activity(14, "2026-12-19 12:00:00", "running", parentId=999)
    db.save_garmin("garmin_workouts", [_row(garmin.workout_row, a)
                                       for a in (gym_part, session, padel, run_part, orphan)])
    day = db.garmin_workouts("2026-12-19")
    assert [w["activity_id"] for w in day] == [13, 14, 10]
    assert [p["activity_id"] for p in day[2]["parts"]] == [11, 12]
    assert day[2]["kcal"] == 900.0                  # the session's own, never a sum
    assert "raw" not in day[0]
    assert db.garmin_workouts("2026-12-20") == []   # the part is not a workout of its own
    assert db.garmin_stored()["workouts"] == 3      # parts are not counted


def test_a_removed_workout_is_gone_with_its_parts_and_can_come_back(db):
    session = activity(10, "2026-12-19 18:00:00", "multi_sport", isParent=True)
    part = activity(11, "2026-12-19 18:00:00", "running", parentId=10)
    padel = activity(13, "2026-12-19 10:00:00", "padel")
    db.save_garmin("garmin_workouts", [_row(garmin.workout_row, a)
                                       for a in (session, part, padel)])

    def shown() -> list[int]:
        day = [w["activity_id"] for w in db.garmin_workouts("2026-12-19")]
        span = db.garmin_range("2026-12-18", "2026-12-20")["workouts"]
        assert [w["activity_id"] for w in span] == day
        assert db.garmin_stored()["workouts"] == len(day)
        return day

    assert shown() == [13, 10]
    db.set_workout_removed(10)
    assert shown() == [13]                          # its part does not stand on its own
    db.set_workout_removed(10, False)
    assert shown() == [13, 10]
    assert [p["activity_id"] for p in db.garmin_workouts("2026-12-19")[1]["parts"]] == [11]


def test_a_sync_does_not_bring_a_removed_workout_back(db, key, monkeypatch):
    Garmin(monkeypatch, workouts={"2026-12-20": [activity(1, "2026-12-20 07:00:00"),
                                                 activity(2, "2026-12-20 09:00:00")]})
    assert garmin_sync.sync(db, force=True) == "ok"
    db.set_workout_removed(1)
    assert garmin_sync.sync(db, force=True) == "ok"
    assert [w["activity_id"] for w in db.garmin_workouts("2026-12-20")] == [2]


def test_nothing_stored(db):
    assert db.garmin_stored() == {"days": 0, "first": None, "last": None,
                                  "workouts": 0, "nights": 0, "hrv": 0}
    assert db.garmin_workouts("2026-12-20") == []


def test_a_backup_holds_the_watchs_records():
    for table in (schema.garmin_days, schema.garmin_workouts, schema.garmin_sleep,
                  schema.garmin_hrv):
        assert table in schema.COPY_ORDER


# --- the sync -----------------------------------------------------------------------
def test_without_a_key_nothing_happens(db, monkeypatch):
    fake = Garmin(monkeypatch)
    assert not garmin_sync.may_be_due()
    assert garmin_sync.sync(db) == "not connected"
    assert garmin_sync.sync(db, force=True) == "not connected"
    assert fake.calls == []
    assert garmin_sync.status(db)["connected"] is False


def test_the_first_sync_fetches_every_day_since_the_first_watch_day(db, key, monkeypatch):
    fake = Garmin(monkeypatch, workouts={"2026-12-19": [activity(77, "2026-12-19 18:04:10")]})
    garmin_sync.set_first_day(db, "2026-11-11")              # 40 days: two ranges
    assert garmin_sync.sync(db) == "ok"
    spans = [(c["params"]["startDate"], c["params"]["endDate"])
             for c in fake.paths("dailysummaries")]
    assert spans == [("2026-11-11", "2026-12-08"), ("2026-12-09", "2026-12-20")]
    assert len(fake.calls) == 1 + 2 * 4                      # a token, four endpoints a range
    status = garmin_sync.status(db)
    assert (status["days"], status["first"], status["last"]) == (40, "2026-11-11", "2026-12-20")
    assert (status["workouts"], status["nights"], status["hrv"]) == (1, 40, 40)
    assert status["error"] == "" and status["last_ok"] and status["connected"]
    assert db.garmin_workouts("2026-12-19")[0]["type_key"] == "running"
    raw = db.db.query_one("SELECT raw FROM garmin_sleep WHERE day = ?", ("2026-12-20",))
    assert json.loads(raw["raw"])["sleepScores"]["overall"]["value"] == 81


def test_without_a_first_watch_day_only_today(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    assert garmin_sync.sync(db) == "ok"
    assert fake.paths("dailysummaries")[0]["params"] == {
        "startDate": "2026-12-20", "endDate": "2026-12-20"}


def test_at_most_once_an_hour_unless_asked(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    garmin_sync.set_first_day(db, "2026-12-10")
    assert garmin_sync.may_be_due()
    assert garmin_sync.sync(db) == "ok"
    calls = len(fake.calls)
    assert not garmin_sync.may_be_due()                      # no query needed to know
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": 0.0})   # as after a restart
    assert garmin_sync.sync(db) == "not due"
    assert len(fake.calls) == calls
    assert not garmin_sync.may_be_due()

    # "Sync now": from the last synced day, and two days before it
    assert garmin_sync.sync(db, force=True) == "ok"
    assert fake.paths("dailysummaries")[-1]["params"] == {
        "startDate": "2026-12-18", "endDate": "2026-12-20"}
    assert garmin_sync.status(db)["days"] == 11              # replaced, not doubled

    # an hour later it is due by itself
    later = garmin_sync._utc_now() + timedelta(minutes=61)
    monkeypatch.setattr(garmin_sync, "_utc_now", lambda: later)
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": 0.0})
    assert garmin_sync.sync(db) == "ok"


def test_the_next_day_goes_on_from_the_last(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    garmin_sync.set_first_day(db, "2026-12-19")
    garmin_sync.sync(db)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 23, 9, 0))
    garmin_sync.sync(db, force=True)
    assert fake.paths("dailysummaries")[-1]["params"] == {
        "startDate": "2026-12-19", "endDate": "2026-12-23"}  # never before the first day
    assert garmin_sync.status(db)["last"] == "2026-12-23"


def test_a_refused_key_is_remembered_and_nothing_breaks(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    fake.token_status = 401
    assert garmin_sync.sync(db) == "failed"
    status = garmin_sync.status(db)
    assert "refused the key" in status["error"] and status["last_ok"] == ""
    assert status["last_try"]
    assert garmin_sync.sync(db) == "not due"                 # not hammered: next hour
    fake.token_status = 200
    assert garmin_sync.sync(db, force=True) == "ok"
    assert garmin_sync.status(db)["error"] == ""


def test_a_token_that_stopped_working_is_replaced_once(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    fake.fail["dailysummaries"] = 401
    assert garmin_sync.sync(db) == "ok"
    assert fake.tokens == 2

    fake.fail["dailysummaries"] = 403
    monkeypatch.setattr(garmin, "forget_token",
                        lambda: fake.fail.__setitem__("dailysummaries", 403))
    assert garmin_sync.sync(db, force=True) == "failed"
    assert "refused the request" in garmin_sync.status(db)["error"]


def test_a_failure_half_way_keeps_what_came(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    garmin_sync.set_first_day(db, "2026-11-11")
    original = fake._request
    seen = {"n": 0}

    def second_range_fails(session, method, url, **kwargs):
        if "dailySleepSummariesByDate" in url:
            seen["n"] += 1
            if seen["n"] == 2:
                fake.fail["dailySleepSummariesByDate"] = 429
        return original(method, url, **kwargs)
    monkeypatch.setattr(requests.sessions.Session, "request", second_range_fails)
    assert garmin_sync.sync(db) == "failed"
    status = garmin_sync.status(db)
    assert "too many requests" in status["error"]
    assert (status["days"], status["last"]) == (28, "2026-12-08")
    assert garmin_sync.sync(db, force=True) == "ok"
    assert fake.paths("dailysummaries")[-1]["params"]["startDate"] == "2026-12-06"
    assert garmin_sync.status(db)["days"] == 40


def test_an_error_of_the_app_itself_is_caught(db, key, monkeypatch):
    Garmin(monkeypatch)
    monkeypatch.setattr(garmin, "day_row", lambda record: 1 / 0)
    assert garmin_sync.sync(db) == "failed"
    assert "ZeroDivisionError" in garmin_sync.status(db)["error"]


def test_the_first_watch_day_must_be_a_day_that_has_been(db):
    with pytest.raises(ValueError):
        garmin_sync.set_first_day(db, "soon")
    with pytest.raises(ValueError):
        garmin_sync.set_first_day(db, "2026-12-21")
    assert garmin_sync.set_first_day(db, " 2026-12-01 ") == "2026-12-01"
    assert garmin_sync.first_day(db) == "2026-12-01"


def test_the_day_activities_count_from(db, key, monkeypatch):
    assert garmin_sync.count_from(db) == ""
    for wrong in ("soon", "2026-12-21"):                     # today is the 20th
        with pytest.raises(ValueError):
            garmin_sync.set_count_from(db, wrong)
    assert garmin_sync.set_count_from(db, " 2026-12-19 ") == "2026-12-19"
    Garmin(monkeypatch)
    assert garmin_sync.sync(db, force=True) == "ok"          # a sync leaves it alone
    assert garmin_sync.status(db)["count_from"] == "2026-12-19"
    garmin_sync.set_count_from(db, "")
    assert garmin_sync.count_from(db) == ""


def test_an_earlier_first_day_fetches_from_there(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    garmin_sync.set_first_day(db, "2026-12-15")
    garmin_sync.sync(db)
    garmin_sync.set_first_day(db, "2026-12-05")
    assert garmin_sync.sync(db) == "ok"                      # due at once
    assert fake.paths("dailysummaries")[-1]["params"]["startDate"] == "2026-12-05"
    assert garmin_sync.status(db)["first"] == "2026-12-05"


def test_the_key_and_the_token_are_never_stored(db, key, monkeypatch):
    Garmin(monkeypatch, workouts={"2026-12-20": [activity(1, "2026-12-20 07:00:00")]})
    garmin_sync.sync(db)
    held = json.dumps([db.db.query(f"SELECT * FROM {t.name}") for t in schema.COPY_ORDER
                       if t.name.startswith("garmin_") or t.name == "settings"])
    assert "garmin_sync" in held and KEY not in held and "header." not in held


# --- on the page --------------------------------------------------------------------
def test_words_for_a_workout():
    workout = garmin.workout_row(activity(1, "2026-12-19 18:04:10", "strength_training"))
    assert app_ui.workout_name(workout) == "Strength training"
    assert app_ui.workout_line(workout) == "18:04 · 40 min · avg 148 bpm"
    assert app_ui.workout_name({"type_key": None, "name": "Avondrondje"}) == "Avondrondje"
    assert app_ui.workout_name({}) == "Workout"
    assert app_ui.workout_duration(3900) == "1 h 05"
    assert app_ui.workout_duration(None) == ""
    assert app_ui.workout_line({"start_local": "2026-12-19 18:04:10"}) == "18:04"


async def test_settings_without_a_key(db, user: User):
    await user.open("/settings/garmin")
    await user.should_see("Garmin not connected")
    await user.should_not_see("Sync now")


async def test_sync_now_in_settings(db, key, monkeypatch, user: User):
    """Both clocks are pinned, the app's and the one the sync stamps itself
    with. The card says which day was stored and whether the sync was today,
    and both of those are read off the real time of day: written on 20
    December, this test started failing at midnight on the 21st."""
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 20, 12, 0))
    monkeypatch.setattr(garmin_sync, "_utc_now",
                        lambda: datetime(2026, 12, 20, 12, 0) - _OFFSET)
    Garmin(monkeypatch)
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})   # not by itself
    await user.open("/settings/garmin")
    await user.should_see("Not synced yet.")
    await user.should_see("Nothing stored yet.")
    await user.should_see("only today is fetched")
    user.find(marker="garmin-sync-now").click()
    await user.should_see("Last sync: today")
    await user.should_see("1 day stored (20 Dec 2026), 0 workouts.")


async def test_settings_shows_why_a_sync_failed(db, key, monkeypatch, user: User):
    fake = Garmin(monkeypatch)
    fake.token_status = 401
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    garmin_sync.sync(db)
    await user.open("/settings/garmin")
    await user.should_see("Garmin refused the key (HTTP 401)")
    await user.should_see("Not synced yet.")


async def test_the_first_watch_day_is_saved_and_fetched(db, key, monkeypatch, user: User):
    Garmin(monkeypatch)
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    await user.open("/settings/garmin")
    user.find(marker="garmin-first-day").type("2026-12-21")
    user.find(marker="garmin-first-save").click()
    await user.should_see("That day is still to come.")
    user.find(marker="garmin-first-day").clear().type("2026-12-11")
    user.find(marker="garmin-first-save").click()
    await user.should_see("10 days stored (11 Dec 2026 to 20 Dec 2026), 0 workouts.")


async def test_count_activities_from_in_settings(db, key, monkeypatch, user: User):
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    await user.open("/settings/garmin")
    user.find(marker="garmin-count-from").type("2026-12-21")
    user.find(marker="garmin-count-save").click()
    await user.should_see("That day is still to come.")
    user.find(marker="garmin-count-from").clear().type("2026-12-18")
    user.find(marker="garmin-count-save").click()
    await user.should_see("Saved")
    assert garmin_sync.count_from(db) == "2026-12-18"


async def test_opening_the_app_syncs_in_the_background(db, key, monkeypatch, user: User):
    Garmin(monkeypatch)
    await user.open("/")
    for _ in range(100):
        if garmin_sync.status(db)["last_ok"]:
            break
        await asyncio.sleep(0.05)
    assert garmin_sync.status(db)["days"] == 1


async def test_the_list_of_settings_says_when_it_last_synced(db, key, monkeypatch, user: User):
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 20, 12, 0))
    monkeypatch.setattr(garmin_sync, "_utc_now",
                        lambda: datetime(2026, 12, 20, 7, 46) - _OFFSET)
    fake = Garmin(monkeypatch)
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    await user.open("/settings")
    await user.should_see("Not synced yet")
    garmin_sync.sync(db)
    await user.open("/settings")
    await user.should_see("Last sync: today 07:46")
    await user.should_not_see(marker="settings-garmin-wrong")
    fake.token_status = 401
    garmin.forget_token()
    garmin_sync.sync(db, force=True)
    await user.open("/settings")
    await user.should_see("Last sync: today 07:46")
    await user.should_see("The last try failed.")


@pytest.mark.parametrize("url", ["/settings", "/settings/garmin"])
async def test_a_sync_in_the_background_shows_on_settings(db, key, monkeypatch, user: User, url):
    """Opening Settings starts the sync that is due: the time on the page is
    that one's, not the one before."""
    Garmin(monkeypatch)
    await user.open(url)
    await user.should_see("Last sync: ")


async def test_today_shows_the_days_workouts(db, user: User):
    session = activity(10, "2026-12-20 07:20:00", "multi_sport", isParent=True, calories=900.0)
    part = activity(11, "2026-12-20 07:20:00", "running", parentId=10, calories=300.0)
    db.save_garmin("garmin_workouts", [_row(garmin.workout_row, a) for a in (session, part)])
    await user.open("/today/2026-12-20")
    await user.should_see("Workouts")
    await user.should_see("Multi sport")
    await user.should_see("900 kcal")
    await user.should_see("Running")
    await user.should_see("300 kcal")
    await user.open("/today/2026-12-19")
    await user.should_not_see("Workouts")


async def test_remove_a_workout_on_today_and_undo(db, user: User):
    db.save_garmin("garmin_workouts", [
        _row(garmin.workout_row, activity(10, "2026-12-20 07:20:00", "padel")),
        _row(garmin.workout_row, activity(11, "2026-12-20 09:20:00", "running"))])
    await user.open("/today/2026-12-20")
    user.find(marker="remove-workout-10").click()
    await user.should_see("Removed Padel")
    await user.should_not_see(marker="workout-10")
    await user.should_see(marker="workout-11")
    user.find(marker="undo").click()
    await user.should_see(marker="workout-10")


# --- real answers (garmin_samples.json) ----------------------------------------------
SAMPLES = json.loads((Path(__file__).parent / "garmin_samples.json").read_text("utf-8"))


def answer_with_samples(monkeypatch) -> list[str]:
    """Garmin answering every request with the real answers; returns the URLs asked."""
    asked: list[str] = []

    def request(session, method, url, **kwargs):
        asked.append(url)
        if url.endswith(garmin.TOKEN_PATH):
            return Garmin._answer(200, text=jwt())
        for fragment, name in (("dailysummaries", "daily"), ("search/activities", "activities"),
                               ("dailySleepSummariesByDate", "sleep"), ("/hrv-service/", "hrv")):
            if fragment in url:
                return Garmin._answer(200, SAMPLES[name])
        raise AssertionError(url)
    monkeypatch.setattr(requests.sessions.Session, "request", request)
    return asked


def test_real_answers_are_read():
    days = [garmin.day_row(r) for r in SAMPLES["daily"]["data"]]
    assert days[1] == {"day": "2026-12-20", "active_kcal": 379.0, "resting_kcal": 1258.0,
                       "steps": 1894, "resting_hr": 52}        # movement is an object here
    swim, cardio = (garmin.workout_row(r) for r in SAMPLES["activities"])
    assert swim == {"activity_id": 25000000001, "parent_id": None, "day": "2026-12-20",
                    "start_local": "2026-12-20 09:42:48", "type_key": "lap_swimming",
                    "name": "Pool Swim", "duration_s": 2977.626, "kcal": 471.87,
                    "avg_hr": 125.19}                          # no parentId on its own
    assert (cardio["day"], cardio["type_key"]) == ("2026-12-19", "indoor_cardio")
    # a day before the watch: a record with every field null, calendarDate too
    empty, last_night = SAMPLES["sleep"]
    assert garmin.sleep_row(empty) is None
    assert garmin.sleep_row(last_night) == {"day": "2026-12-20", "sleep_s": 22021,
                                            "deep_s": 5457, "light_s": 13610,
                                            "rem_s": 2953, "awake_s": 5008}
    # the first weeks: no baseline and no weekly average yet
    assert garmin.hrv_row(SAMPLES["hrv"]["hrvSummaries"][0]) == {
        "day": "2026-12-20", "last_night_avg": 79.0, "status": "NONE"}


def test_more_of_a_real_workout_and_night():
    swim, cardio = (garmin.workout_details(r) for r in SAMPLES["activities"])
    assert swim == {
        "max_hr": 154.08, "distance_m": 1605.0, "avg_speed_mps": 0.992,
        "moving_s": 1731.093, "elapsed_s": 2988.904, "bmr_kcal": 78.11,
        "training_load": 40.832, "aerobic_te": 2.461, "anaerobic_te": 0.321,
        "zone1_s": 679.614, "zone2_s": 1070.034, "zone3_s": 736.744,
        "zone4_s": 0.0, "zone5_s": 0.0, "swolf": 40.66, "strokes": 712.62,
        "fastest_100_s": 107.214}
    # what a kind of workout does not have is empty, never 0
    assert (cardio["swolf"], cardio["strokes"], cardio["fastest_100_s"]) == (None,) * 3
    assert (cardio["max_hr"], cardio["distance_m"]) == (107.0, 0.0)
    assert set(swim) == set(garmin.WORKOUT_DETAILS)
    empty, last_night = SAMPLES["sleep"]
    # his own clock: the watch's "local" milliseconds, an hour ahead of GMT here
    assert garmin.sleep_details(last_night) == {
        "start_local": "2026-12-19 23:48:58", "end_local": "2026-12-20 06:49:58",
        "score": 56, "avg_hr": 56.71, "awake_count": 6}
    assert set(garmin.sleep_details(empty).values()) == {None}
    assert tuple(garmin.sleep_details({})) == garmin.SLEEP_DETAILS


def test_details_of_another_type_are_empty():
    assert garmin.workout_details({"maxHR": "154", "distance": True})["max_hr"] is None
    assert garmin.workout_details({"distance": True})["distance_m"] is None
    odd = garmin.sleep_details({"sleepStartTimestampLocal": "23:48", "sleepScores": "56",
                                "sleepEndTimestampLocal": 0, "awakeCount": None})
    assert set(odd.values()) == {None}


def test_a_sync_stores_the_details(db, key, monkeypatch):
    answer_with_samples(monkeypatch)
    garmin_sync.set_first_day(db, "2026-12-19")
    assert garmin_sync.sync(db) == "ok"
    swim = db.db.query_one("SELECT max_hr, training_load, zone2_s, fastest_100_s "
                           "FROM garmin_workouts WHERE activity_id = 25000000001")
    assert swim == {"max_hr": 154.08, "training_load": 40.832, "zone2_s": 1070.034,
                    "fastest_100_s": 107.214}
    night = db.db.query_one("SELECT start_local, end_local, score, avg_hr, awake_count "
                            "FROM garmin_sleep")
    assert night == {"start_local": "2026-12-19 23:48:58",
                     "end_local": "2026-12-20 06:49:58", "score": 56, "avg_hr": 56.71,
                     "awake_count": 6}


def test_the_migration_fills_the_details_of_what_was_stored(db, key, monkeypatch):
    """0022 on a database that already holds records: the new columns come
    from ``raw``, and nothing that was there changes."""
    answer_with_samples(monkeypatch)
    garmin_sync.set_first_day(db, "2026-12-19")
    garmin_sync.sync(db)
    db.set_workout_removed(25000000002)
    db.db.execute("UPDATE garmin_sleep SET raw = ? WHERE day = ?",
                  ("not json", "2026-12-20"))            # must not stop the start
    old = ("activity_id, parent_id, day, start_local, type_key, name, duration_s, kcal, "
           "avg_hr, removed, raw, fetched_at")
    before = db.db.query(f"SELECT {old} FROM garmin_workouts ORDER BY activity_id")
    cfg = core_db.alembic_config(db.db.engine)
    command.downgrade(cfg, "0021")
    assert "max_hr" not in db.db.query_one("SELECT * FROM garmin_workouts LIMIT 1")
    command.upgrade(cfg, "0022")
    assert db.db.query(f"SELECT {old} FROM garmin_workouts ORDER BY activity_id") == before
    details = ", ".join(garmin.WORKOUT_DETAILS)
    swim, cardio = db.db.query(
        f"SELECT {details} FROM garmin_workouts ORDER BY activity_id")
    assert swim == garmin.workout_details(SAMPLES["activities"][0])
    assert cardio == garmin.workout_details(SAMPLES["activities"][1])
    night = db.db.query_one("SELECT sleep_s, score, start_local FROM garmin_sleep")
    assert night == {"sleep_s": 22021, "score": None, "start_local": None}


def test_the_migration_fills_body_battery_of_what_was_stored(db, key, monkeypatch):
    """0026 on a database that already holds days: the new columns come from
    ``raw``, and nothing that was there changes."""
    answer_with_samples(monkeypatch)
    garmin_sync.set_first_day(db, "2026-12-19")
    garmin_sync.sync(db)
    db.db.execute("INSERT INTO garmin_days(day, steps, raw, fetched_at) VALUES(?,?,?,?)",
                  ("2026-12-01", 5, "not json", "x"))         # must not stop the start
    old = "day, active_kcal, resting_kcal, steps, resting_hr, raw, fetched_at"
    battery = ", ".join(garmin.BATTERY_DETAILS)
    before = db.db.query(f"SELECT {old} FROM garmin_days ORDER BY day")
    synced = db.db.query(f"SELECT {battery} FROM garmin_days ORDER BY day")
    cfg = core_db.alembic_config(db.db.engine)
    command.downgrade(cfg, "0025")
    assert "bb_latest" not in db.db.query_one("SELECT * FROM garmin_days LIMIT 1")
    command.upgrade(cfg, "0026")
    assert db.db.query(f"SELECT {old} FROM garmin_days ORDER BY day") == before
    assert db.db.query(f"SELECT {battery} FROM garmin_days ORDER BY day") == synced
    assert synced[0]["bb_latest"] is None
    assert synced[1:] == [garmin.battery_details(r) for r in SAMPLES["daily"]["data"]]


def test_a_sync_on_real_answers(db, key, monkeypatch):
    asked = answer_with_samples(monkeypatch)
    garmin_sync.set_first_day(db, "2026-12-19")
    assert garmin_sync.sync(db) == "ok"
    assert len(asked) == 5                                      # a token, four endpoints
    status = garmin_sync.status(db)
    assert (status["days"], status["workouts"], status["nights"], status["hrv"]) == (2, 2, 1, 1)
    raw = json.loads(db.db.query_one("SELECT raw FROM garmin_sleep")["raw"])
    assert raw["sleepScores"]["overall"]["value"] == 56         # kept for later
    assert [w["type_key"] for w in db.garmin_workouts("2026-12-20")] == ["lap_swimming"]


async def test_today_with_real_answers(db, key, monkeypatch, user: User):
    answer_with_samples(monkeypatch)
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    garmin_sync.set_first_day(db, "2026-12-19")
    garmin_sync.sync(db, force=True)
    await user.open("/today/2026-12-20")
    await user.should_see("Lap swimming")
    await user.should_see("09:42 · 50 min · avg 125 bpm")
    await user.should_see("472 kcal")
    await user.should_not_see("Indoor cardio")                  # that was the 19th
    await user.open("/settings/garmin")
    await user.should_see("2 days stored (19 Dec 2026 to 20 Dec 2026), 2 workouts.")


# --- warnings: the key's last day, a refused key, no sync for a day -----------------
def test_the_keys_last_day_warns_two_weeks_ahead():
    assert garmin_sync.key_notice("", TODAY) == ""
    assert garmin_sync.key_notice("not a date", TODAY) == ""
    assert garmin_sync.key_notice("2027-01-04", TODAY) == ""            # 15 days off
    soon = garmin_sync.key_notice("2027-01-03", TODAY)
    assert soon.startswith("Your Garmin key runs out in 14 days, on 3 January 2027.")
    assert "Make a new one" in soon
    assert "runs out tomorrow" in garmin_sync.key_notice("2026-12-21", TODAY)
    assert "runs out today" in garmin_sync.key_notice("2026-12-20", TODAY)
    assert garmin_sync.key_notice("2026-12-19", TODAY).startswith(
        "Your Garmin key ran out on 19 December 2026.")


def test_the_keys_last_day_is_saved(db, key):
    with pytest.raises(ValueError):
        garmin_sync.set_key_expiry(db, "next year")
    assert garmin_sync.set_key_expiry(db, " 2027-12-19 ") == "2027-12-19"
    status = garmin_sync.status(db)
    assert (status["key_expires"], status["key_notice"]) == ("2027-12-19", "")
    assert garmin_sync.notices(db) == []
    garmin_sync.set_key_expiry(db, "2026-12-25")
    assert garmin_sync.notices(db) == [garmin_sync.status(db)["key_notice"]]
    assert "in 5 days" in garmin_sync.notices(db)[0]
    assert garmin_sync.set_key_expiry(db, "") == ""                     # not known again
    assert garmin_sync.notices(db) == []


def test_no_key_no_notice_and_no_query(db, monkeypatch):
    garmin_sync.set_key_expiry(db, "2026-12-19")
    monkeypatch.setattr(settings, "get_text", lambda *a, **k: 1 / 0)
    assert garmin_sync.notices(db) == []


def test_a_refused_key_is_said_at_once(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    fake.token_status = 401
    garmin_sync.set_key_expiry(db, "2026-12-19")
    garmin_sync.sync(db)
    said = garmin_sync.notices(db)
    assert len(said) == 1                       # not the key's date as well: one thing to do
    assert said[0].startswith("The watch is not syncing. Garmin refused the key")
    fake.token_status = 200
    garmin_sync.set_key_expiry(db, "")
    garmin_sync.sync(db, force=True)
    assert garmin_sync.notices(db) == []


def test_one_failed_try_is_not_news_a_day_without_a_sync_is(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    garmin_sync.sync(db)
    fake.fail["dailysummaries"] = 500
    garmin_sync.sync(db, force=True)
    assert garmin_sync.status(db)["error"]                               # on the card
    assert garmin_sync.notices(db) == []                                 # not on Home
    later = garmin_sync._utc_now() + timedelta(hours=25)
    monkeypatch.setattr(garmin_sync, "_utc_now", lambda: later)
    assert garmin_sync.notices(db)[0].startswith("The watch has not synced for a day.")
    much_later = later + timedelta(days=3)
    monkeypatch.setattr(garmin_sync, "_utc_now", lambda: much_later)
    assert "not synced for 4 days" in garmin_sync.notices(db)[0]


def test_a_first_sync_that_fails_is_said(db, key, monkeypatch):
    fake = Garmin(monkeypatch)
    fake.fail["dailysummaries"] = 500
    garmin_sync.sync(db)
    assert garmin_sync.notices(db)[0].startswith("The watch has not synced yet.")


async def test_home_shows_what_is_wrong_with_the_watch(db, key, monkeypatch, user: User):
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    await user.open("/")
    await user.should_not_see("Open Settings")
    garmin_sync.set_key_expiry(db, "2026-12-27")
    await user.open("/")
    await user.should_see("Your Garmin key runs out in 7 days, on 27 December 2026.")
    await user.should_see("Open Settings")


async def test_the_keys_last_day_in_settings(db, key, monkeypatch, user: User):
    monkeypatch.setattr(garmin_sync, "_look_again", {"at": float("inf")})
    await user.open("/settings/garmin")
    await user.should_see("Key runs out on")
    user.find(marker="garmin-key-expiry").type("2026-12-22")
    user.find(marker="garmin-key-save").click()
    await user.should_see("Your Garmin key runs out in 2 days, on 22 December 2026.")
    assert garmin_sync.status(db)["key_expires"] == "2026-12-22"
