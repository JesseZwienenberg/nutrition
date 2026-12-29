"""Garmin's Personal API: the key, the token, four endpoints and what the app
reads from their answers. No database, no UI.

From Garmin's own client (github.com/garmin/connect-personal-api-python,
which needs Python 3.12; this is the same calls with ``requests``) and its
Swagger page (developer.garmin.com/gc-developer-program/personal/swagger-docs),
read on 20 December 2026:

- The key (made in Garmin Connect on the web, valid for at most a year) is
  only ever sent to the token endpoint, as ``Authorization: ApiKey <key>``.
  The answer's text is a JWT, good for 24 hours; every other call sends
  ``Authorization: Bearer <token>``. There is no refresh token.
- 401: "Authentication is missing or invalid". 403: "not authorized". Rate
  limits exist, without numbers: slow down when told (429).
- Daily summaries take a range of at most a year, sleep summaries at most 31
  days; for HRV and the activity search no maximum is given. ``sync`` asks
  ``CHUNK_DAYS`` at a time everywhere.

Only fields the Swagger examples show are read into columns (``day_row``,
``workout_row``, ``sleep_row``, ``hrv_row``); the whole record is kept beside
them. Where the example and the real answer may differ, the parser takes
neither on trust: a value of another type than expected becomes None, and the
raw record still has it.

Real answers from Jesse's Venu 4 (19 and 20 December 2026,
tests/garmin_samples.json) differ from the examples in these ways:
``movement`` is an object, not text; sleep's start and end are epoch
milliseconds; a day without sleep is a record with every field null,
``calendarDate`` too (skipped); HRV has no ``baseline`` or ``weeklyAvg`` in
the first weeks; an activity on its own has no ``parentId`` at all. A
workout's ``calories`` include ``bmrCalories`` (the resting burn during it:
73 of the swim's 441), and the day's ``burnedActive`` (354 that day) was
less than the swim alone: so never add a workout to the day, nor treat all
of its calories as extra.
"""
from __future__ import annotations

import base64
import json
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone

import requests

BASE_URL = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
KEY_ENV = "GARMIN_PERSONAL_API_KEY"
TIMEOUT_SECONDS = 20.0
# A token with less than this left is replaced (Garmin's client does the same).
TOKEN_SPARE_SECONDS = 60 * 60
CHUNK_DAYS = 28            # days per request; sleep summaries allow 31
ACTIVITIES_PER_PAGE = 99   # the search's own default


class GarminError(Exception):
    """A call that did not work. ``kind``: "key" (Garmin refused the key),
    "refused" (it refused the token), "busy" (rate limit), "down" (no
    answer, or a server error), "answer" (an answer the app cannot read)."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def api_key() -> str:
    """The key from the environment, "" when there is none."""
    return (os.environ.get(KEY_ENV) or "").strip()


def connected() -> bool:
    return bool(api_key())


# --- the token ------------------------------------------------------------------
# Kept in memory only: it is a credential, and it is cheap to ask again after
# a restart. ``for``: the key it was made with.
_token = {"for": "", "value": "", "expires_at": 0.0}
_token_lock = threading.Lock()


def _jwt_expiry(token: str) -> float:
    """The ``exp`` claim (seconds since 1970) of a JWT, read without
    checking its signature: Garmin checks it, the app only needs the time."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        raise GarminError("answer", "Garmin's token endpoint did not return a token "
                                    "the app can read.") from None


def _send(method: str, path: str, headers: dict, params: dict | None = None):
    try:
        return requests.request(method, BASE_URL + path, headers=headers,
                                params=params, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise GarminError("down", f"Garmin could not be reached ({type(exc).__name__}).") from None


def token(*, fresh: bool = False) -> str:
    """A bearer token for the key: the one in memory while it has more than
    an hour left, else a new one."""
    key = api_key()
    if not key:
        raise GarminError("key", "No Garmin key is set.")
    with _token_lock:
        if (not fresh and _token["for"] == key
                and _token["expires_at"] - time.time() > TOKEN_SPARE_SECONDS):
            return _token["value"]
        response = _send("POST", TOKEN_PATH,
                         {"Accept": "*/*", "Authorization": f"ApiKey {key}"})
        if response.status_code in (401, 403):
            raise GarminError("key", "Garmin refused the key "
                              f"(HTTP {response.status_code}): it has expired, was "
                              "deleted or was copied wrong. Make a new one in Garmin "
                              "Connect on the web (Settings, Personal API Key) and put "
                              "it in the secret.")
        _check(response)
        value = response.text.strip()
        _token.update({"for": key, "value": value, "expires_at": _jwt_expiry(value)})
        return value


def forget_token() -> None:
    with _token_lock:
        _token.update({"for": "", "value": "", "expires_at": 0.0})


def _check(response) -> None:
    code = response.status_code
    if code == 429:
        raise GarminError("busy", "Garmin says too many requests (HTTP 429). "
                                  "The next sync tries again.")
    if code in (401, 403):
        raise GarminError("refused", f"Garmin refused the request (HTTP {code}).")
    if code >= 500:
        raise GarminError("down", f"Garmin had an error of its own (HTTP {code}).")
    if not response.ok:
        raise GarminError("answer", f"Garmin answered HTTP {code}.")


def get(path: str, params: dict | None = None):
    """GET a path of the Personal API: the decoded JSON, or None for an
    answer without content (204, "no data")."""
    response = _send("GET", path, {"Accept": "application/json",
                                   "Authorization": f"Bearer {token()}"}, params)
    _check(response)
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        raise GarminError("answer", f"Garmin's answer to {path} is not JSON.") from None


# --- the endpoints -----------------------------------------------------------
def daily_summaries(start: str, end: str) -> list[dict]:
    """``GET /usersummary-service/v2/dailysummaries``: an object with the
    days under ``data``."""
    got = get("/usersummary-service/v2/dailysummaries",
              {"startDate": start, "endDate": end})
    return _dicts(got.get("data") if isinstance(got, dict) else None)


def activities(start: str, end: str) -> list[dict]:
    """``GET /activitylist-service/activities/search/activities``: every
    activity that started (local time) from ``start`` to ``end``, the parts
    of a multisport activity too (``excludeChildren=false``; they carry
    ``parentId``). Asked a page at a time until a page comes back short."""
    found: list[dict] = []
    offset = 0
    while True:
        page = _dicts(get("/activitylist-service/activities/search/activities",
                          {"start": offset, "limit": ACTIVITIES_PER_PAGE,
                           "startDate": start, "endDate": end,
                           "excludeChildren": "false"}))
        found.extend(page)
        if len(page) < ACTIVITIES_PER_PAGE:
            return found
        offset += ACTIVITIES_PER_PAGE


def sleep_summaries(start: str, end: str) -> list[dict]:
    """``GET /sleep-service/sleep/dailySleepSummariesByDate``: a list of
    nights (at most 31 days per request)."""
    return _dicts(get("/sleep-service/sleep/dailySleepSummariesByDate",
                      {"startDate": start, "endDate": end}))


def hrv_summaries(start: str, end: str) -> list[dict]:
    """``GET /hrv-service/hrv/daily/{from}/{to}``: an object with the days
    under ``hrvSummaries``; 204 when there is nothing."""
    got = get(f"/hrv-service/hrv/daily/{start}/{end}")
    return _dicts(got.get("hrvSummaries") if isinstance(got, dict) else None)


def activity_file(activity_id: int) -> bytes:
    """``GET /download-service/files/activity/{id}``: the activity file the
    watch wrote, as a ZIP (Garmin's own client, ``download_activity``). It
    holds what no summary has: every second, and the fields an app of his own
    on the watch added (``fit``, ``reps``)."""
    response = _send("GET", f"/download-service/files/activity/{int(activity_id)}",
                     {"Accept": "application/zip, application/x-zip-compressed, "
                                "application/octet-stream",
                      "Authorization": f"Bearer {token()}"})
    _check(response)
    if not response.content:
        raise GarminError("answer", "Garmin sent an empty activity file.")
    return response.content


def _dicts(value) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def chunks(start: date, end: date, days: int = CHUNK_DAYS) -> list[tuple[date, date]]:
    """``start`` to ``end`` (both included) in ranges of at most ``days``,
    oldest first."""
    out = []
    while start <= end:
        last = min(start + timedelta(days=days - 1), end)
        out.append((start, last))
        start = last + timedelta(days=1)
    return out


# --- what the app reads from a record ----------------------------------------------
def _number(value) -> float | None:
    """A number as a float; anything else (a bool, text, nothing) is None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _whole(value) -> int | None:
    number = _number(value)
    return None if number is None else int(round(number))


def _day(value) -> str | None:
    """An ISO date at the start of a text ("2026-12-20", "2026-12-20 07:15:00"),
    or None when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def _part(record: dict, key: str) -> dict:
    """A nested object of a record. The Swagger example shows ``movement`` as
    JSON inside a string; both are read."""
    value = record.get(key)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def day_row(record: dict) -> dict | None:
    """A daily summary: active and resting calories, steps, resting heart
    rate. None without a date."""
    day = _day(record.get("calendarDate"))
    if not day:
        return None
    calories = _part(record, "calories")
    return {"day": day,
            "active_kcal": _number(calories.get("burnedActive")),
            "resting_kcal": _number(calories.get("burnedResting")),
            "steps": _whole(_part(_part(record, "movement"), "steps").get("value")),
            "resting_hr": _whole(_part(record, "heartRate").get("restingValue"))}


# A day's Body Battery, in columns since migration 0026: the column and the
# field of ``bodyBattery`` it is read from. Seen in real answers from the
# Venu 4, where the highest level was once 102.
BATTERY_LEVELS = {"bb_latest": "latestValue", "bb_max": "maxValue", "bb_min": "minValue",
                  "bb_charged": "chargedValue", "bb_drained": "drainedValue"}
BATTERY_DETAILS = (*BATTERY_LEVELS, "bb_events")


def battery_details(record: dict) -> dict:
    """The Body Battery of a daily summary: its levels, and ``bb_events``, a
    JSON list of what each event (``type``: "SLEEP", "ACTIVITY") did to it:
    ``impact``, ``start`` (his own clock) and ``seconds``."""
    battery = _part(record, "bodyBattery")
    found = battery.get("activityEvents")
    events = []
    for event in found if isinstance(found, list) else []:
        impact = _whole(event.get("bodyBatteryImpact")) if isinstance(event, dict) else None
        if impact is None:
            continue
        kind, start = event.get("eventType"), event.get("eventStartTimeLocal")
        ms = _number(event.get("durationInMillis"))
        events.append({"type": kind if isinstance(kind, str) else "", "impact": impact,
                       "start": start[:19].replace("T", " ") if isinstance(start, str) else None,
                       "seconds": None if ms is None else ms / 1000})
    return {**{column: _whole(battery.get(field)) for column, field in BATTERY_LEVELS.items()},
            "bb_events": json.dumps(events, separators=(",", ":")) if events else None}


def workout_row(record: dict) -> dict | None:
    """An activity from the search: type, local start, duration (seconds on
    the timer), calories and average heart rate; ``parent_id`` for a part of
    a multisport activity. None without an id or a start."""
    activity_id = _whole(record.get("activityId"))
    start = record.get("startTimeLocal")
    day = _day(start)
    if activity_id is None or not day:
        return None
    parent = _whole(record.get("parentId"))
    name = record.get("activityName")
    type_key = _part(record, "activityType").get("typeKey")
    return {"activity_id": activity_id,
            # the example shows parentId 0 on an activity that is itself a parent
            "parent_id": parent if parent and parent != activity_id else None,
            "day": day, "start_local": start,
            "type_key": type_key if isinstance(type_key, str) else None,
            "name": name if isinstance(name, str) else None,
            "duration_s": _number(record.get("duration")),
            "kcal": _number(record.get("calories")),
            "avg_hr": _number(record.get("averageHR"))}


# More of an activity, each in a column of its own since migration 0022: the
# column and the field of Garmin's record it is read from. All numbers; all
# seen in real answers from the Venu 4 (tests/garmin_samples.json). Seconds for
# times, metres for distance, metres a second for speed.
WORKOUT_DETAILS = {
    "max_hr": "maxHR",
    "distance_m": "distance",
    "avg_speed_mps": "averageSpeed",
    "moving_s": "movingDuration",
    "elapsed_s": "elapsedDuration",
    "bmr_kcal": "bmrCalories",              # the resting burn inside ``kcal``
    "training_load": "activityTrainingLoad",
    "aerobic_te": "aerobicTrainingEffect",
    "anaerobic_te": "anaerobicTrainingEffect",
    "zone1_s": "hrTimeInZone_1",
    "zone2_s": "hrTimeInZone_2",
    "zone3_s": "hrTimeInZone_3",
    "zone4_s": "hrTimeInZone_4",
    "zone5_s": "hrTimeInZone_5",
    "swolf": "averageSwolf",                # swims only, like the two below
    "strokes": "strokes",
    "fastest_100_s": "fastestSplit_100",
}
SLEEP_DETAILS = ("start_local", "end_local", "score", "avg_hr", "awake_count")


def workout_details(record: dict) -> dict:
    """The ``WORKOUT_DETAILS`` of an activity; None for what it does not
    have (a run has no SWOLF) or what is not a number."""
    return {column: _number(record.get(field))
            for column, field in WORKOUT_DETAILS.items()}


def _local_moment(value) -> str | None:
    """Garmin's "local" epoch milliseconds as 'YYYY-MM-DD HH:MM:SS': the
    local wall clock written as if it were UTC, so it is read as UTC here."""
    number = _number(value)
    if number is None or number <= 0:
        return None
    try:
        moment = datetime.fromtimestamp(number / 1000, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def sleep_details(record: dict) -> dict:
    """More of a night (``SLEEP_DETAILS``): when it started and ended on his
    own clock, Garmin's sleep score (0 to 100), the average heart rate and
    how often he was awake."""
    return {"start_local": _local_moment(record.get("sleepStartTimestampLocal")),
            "end_local": _local_moment(record.get("sleepEndTimestampLocal")),
            "score": _whole(_part(_part(record, "sleepScores"), "overall").get("value")),
            "avg_hr": _number(record.get("avgHeartRate")),
            "awake_count": _whole(record.get("awakeCount"))}


def sleep_row(record: dict) -> dict | None:
    """A night: seconds asleep, and in deep, light and REM sleep and awake."""
    day = _day(record.get("calendarDate"))
    if not day:
        return None
    return {"day": day,
            "sleep_s": _whole(record.get("sleepTimeSeconds")),
            "deep_s": _whole(record.get("deepSleepSeconds")),
            "light_s": _whole(record.get("lightSleepSeconds")),
            "rem_s": _whole(record.get("remSleepSeconds")),
            "awake_s": _whole(record.get("awakeSleepSeconds"))}


def hrv_row(record: dict) -> dict | None:
    """A night's heart rate variability: its average and Garmin's status."""
    day = _day(record.get("calendarDate"))
    if not day:
        return None
    status = record.get("status")
    return {"day": day,
            "last_night_avg": _number(record.get("lastNightAvg")),
            "status": status if isinstance(status, str) else None}
