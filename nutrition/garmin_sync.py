"""The Garmin sync: fetch what the watch recorded since the last time and
store it (``db.save_garmin``). Uses the database; no UI.

When: Cloud Run sleeps, so there is no timer. Every page asks
``may_be_due()`` (no query) and starts ``sync`` in the background when it
says yes; ``sync`` itself reads when the last try was and does nothing within
``SYNC_EVERY_SECONDS`` of it. "Sync now" in Settings passes ``force``.

What: every day from the last synced day (and ``OVERLAP_DAYS`` before it:
the last day was not over yet, and a workout reaches Garmin only when the
watch has synced with the phone) up to today, ``garmin.CHUNK_DAYS`` at a
time, oldest first. Each chunk is stored as it comes, so a failure half way
keeps what was fetched and the next sync goes on from there. The very first
sync starts at the first watch day (``set_first_day``, Settings); without
one it fetches today only.

Warnings: Garmin's API does not say when a key runs out (a year at most),
so Jesse enters that date in Settings (``set_key_expiry``) and ``notices``
warns from ``KEY_WARN_DAYS`` before it. It also says when the key was refused
or nothing has synced for ``FAILING_HOURS``; a single failed try (Garmin
down for a moment) is only on the Settings card. Home shows the notices.

The state (first day, synced through, last try, last success, the error and
its kind, the key's last day) is JSON in the ``garmin_sync`` text setting. The key is not in it: that is only
ever the environment variable (``garmin.KEY_ENV``).
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta, timezone

from . import clock, fit, garmin, reps, settings
from .db import NutritionDB

SYNC_EVERY_SECONDS = 60 * 60
OVERLAP_DAYS = 2
KEY_WARN_DAYS = 14        # warn this long before the key's last day
FAILING_HOURS = 24        # no sync for this long, with an error: say so on Home

# Whether a page should look for a workout to ask about (ui.ask_about_workout):
# yes after a start and after a sync that stored workouts, no once a look found
# none. So a page pays that query only while there may be something to ask.
_to_rate = {"maybe": True, "again_at": 0.0}
ASK_AGAIN_SECONDS = 60 * 60       # he closed the question: not on every page


def may_have_to_rate() -> bool:
    if not garmin.connected():
        return False
    if not _to_rate["maybe"] and _to_rate["again_at"] \
            and time.monotonic() >= _to_rate["again_at"]:
        _to_rate.update(maybe=True, again_at=0.0)
    return _to_rate["maybe"]


def nothing_to_rate() -> None:
    """A look found no workout to ask about: no more looks until a sync
    stores workouts."""
    _to_rate.update(maybe=False, again_at=0.0)


def rate_later() -> None:
    """He closed the question without an answer: ask again in an hour (or
    after the next sync), not on the next page."""
    _to_rate.update(maybe=False, again_at=time.monotonic() + ASK_AGAIN_SECONDS)


def rating_choices(db: NutritionDB) -> dict[str, bool]:
    """Per type of workout what he chose in Settings: ask how it went, or
    don't. Only the types he set; ``workoutrating.asked_about`` knows the rest."""
    return settings.switches(settings.get_text(db, "rating_types"))


def set_rating_choice(db: NutritionDB, type_key: str, on: bool) -> None:
    """Ask about this type of workout from now on, or stop asking. Ratings
    already given stay. Switched on, pages look again at once: there may be
    one of the last two days."""
    settings.set_text(db, "rating_types",
                      json.dumps({**rating_choices(db), type_key: bool(on)}))
    if on:
        _to_rate.update(maybe=True, again_at=0.0)


_running = threading.Lock()
_look_again = {"at": 0.0}      # time.monotonic(): no need to look before this


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _read(db: NutritionDB) -> dict:
    try:
        state = json.loads(settings.get_text(db, "garmin_sync") or "{}")
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


def _write(db: NutritionDB, state: dict) -> None:
    settings.set_text(db, "garmin_sync", json.dumps(state))


def _seconds_since(stamp: str | None) -> float | None:
    try:
        then = datetime.strptime(stamp or "", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (_utc_now() - then).total_seconds()


def _wait(state: dict) -> float:
    """Seconds until the next sync is due; 0 when it is."""
    since = _seconds_since(state.get("last_try"))
    if since is None or since < 0:
        return 0.0
    return max(0.0, SYNC_EVERY_SECONDS - since)


def may_be_due() -> bool:
    """Whether a page should start ``sync`` in the background: there is a key,
    none is running, and the last look did not say "not yet". Asks nothing of
    the database, so every page can call it."""
    if not garmin.connected() or _running.locked():
        return False
    if time.monotonic() < _look_again["at"]:
        return False
    _look_again["at"] = time.monotonic() + 60      # other pages: wait for this look
    return True


def first_day(db: NutritionDB) -> str:
    return _read(db).get("first_day") or ""


def set_first_day(db: NutritionDB, day: str) -> str:
    """Save the first day the watch was worn (an ISO date, not in the
    future; ``ValueError`` otherwise). The next sync fetches again from that
    day on: what is stored already is replaced by the same records."""
    try:
        chosen = date.fromisoformat((day or "").strip())
    except ValueError:
        raise ValueError("That is not a date.") from None
    if chosen > clock.calendar_today():
        raise ValueError("That day is still to come.")
    state = _read(db)
    state["first_day"] = chosen.isoformat()
    state.pop("through", None)
    state.pop("last_try", None)            # due at once
    _write(db, state)
    _look_again["at"] = 0.0
    return state["first_day"]


def count_from(db: NutritionDB) -> str:
    """The first day whose activities count (an ISO date; "" when all do):
    before it the watch was new, so what it recorded were tests and what it
    did not record is not known, which is not the same as a rest day. For
    everything that counts or averages workouts; lists show them all. Other
    than ``first_day`` it changes nothing about what is fetched, and sleep,
    HRV, heart rate, steps and calories do not follow it. A setting of its
    own, not in the sync's state: a sync that is running writes that back."""
    return settings.get_text(db, "activities_from")


def set_count_from(db: NutritionDB, day: str) -> str:
    """Save ``count_from``; "" for every activity. ``ValueError`` when it is
    not a date or still to come."""
    day = (day or "").strip()
    if day:
        try:
            chosen = date.fromisoformat(day)
        except ValueError:
            raise ValueError("That is not a date.") from None
        if chosen > clock.calendar_today():
            raise ValueError("That day is still to come.")
        day = chosen.isoformat()
    settings.set_text(db, "activities_from", day)
    return day


def set_key_expiry(db: NutritionDB, day: str) -> str:
    """Save the key's last day (an ISO date; "" for not known). ``ValueError``
    when it is not a date. A day that has gone by is kept: then the key has
    run out, and ``notices`` says so."""
    day = (day or "").strip()
    state = _read(db)
    if not day:
        state.pop("key_expires", None)
    else:
        try:
            state["key_expires"] = date.fromisoformat(day).isoformat()
        except ValueError:
            raise ValueError("That is not a date.") from None
    _write(db, state)
    return state.get("key_expires", "")


def _nice(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def key_notice(expires: str, today: date) -> str:
    """What to say about the key's last day: "" while it is more than
    ``KEY_WARN_DAYS`` off, not known or not a date."""
    try:
        last = date.fromisoformat(expires or "")
    except ValueError:
        return ""
    left = (last - today).days
    if left > KEY_WARN_DAYS:
        return ""
    how = ("Make a new one in Garmin Connect on the web (Settings, Personal API "
           "Key) and put it in the secret.")
    if left < 0:
        return f"Your Garmin key ran out on {_nice(last)}. {how}"
    when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
    return f"Your Garmin key runs out {when}, on {_nice(last)}. {how}"


def _notices(state: dict, today: date) -> list[str]:
    out = []
    error = state.get("error") or ""
    if error and state.get("error_kind") == "key":
        out.append("The watch is not syncing. " + error)
    elif error:
        since = _seconds_since(state.get("last_ok"))
        if since is None or since >= FAILING_HOURS * 3600:
            ago = ("yet" if since is None else
                   f"for {int(since // 86400)} days" if since >= 2 * 86400 else "for a day")
            out.append(f"The watch has not synced {ago}. {error}")
    about_key = key_notice(state.get("key_expires") or "", today)
    if about_key and not (error and state.get("error_kind") == "key"):
        out.append(about_key)
    return out


def notices(db: NutritionDB) -> list[str]:
    """What Jesse should know without opening Settings (Home shows it): the
    key is about to run out or has, Garmin refused it, or nothing has synced
    for a day. Empty without a key, and then without a query; one query
    otherwise."""
    if not garmin.connected():
        return []
    return _notices(_read(db), clock.calendar_today())


def _start(state: dict, today: date) -> date:
    first = state.get("first_day")
    through = state.get("through")
    try:
        start = (date.fromisoformat(through) - timedelta(days=OVERLAP_DAYS)
                 if through else date.fromisoformat(first) if first else today)
        if first:
            start = max(start, date.fromisoformat(first))
    except ValueError:
        start = today
    return min(start, today)


def _fetch(start: str, end: str) -> dict[str, list[dict]]:
    """One range from all four endpoints, as rows per table. Records the
    app cannot place (no date, no id) are left out."""
    def rows(records: list[dict], parse, details=None) -> list[dict]:
        out = []
        for record in records:
            row = parse(record)
            if row is not None:
                more = details(record) if details else {}
                out.append({**row, **more,
                            "raw": json.dumps(record, separators=(",", ":"))})
        return out
    return {"garmin_days": rows(garmin.daily_summaries(start, end), garmin.day_row,
                                garmin.battery_details),
            "garmin_workouts": rows(garmin.activities(start, end), garmin.workout_row,
                                    garmin.workout_details),
            "garmin_sleep": rows(garmin.sleep_summaries(start, end), garmin.sleep_row,
                                 garmin.sleep_details),
            "garmin_hrv": rows(garmin.hrv_summaries(start, end), garmin.hrv_row)}


def _fetch_again_if_refused(start: str, end: str) -> dict[str, list[dict]]:
    """A token can stop working before its time (the key was replaced):
    once, ask a new one and try again."""
    try:
        return _fetch(start, end)
    except garmin.GarminError as problem:
        if problem.kind != "refused":
            raise
        garmin.forget_token()
        return _fetch(start, end)


def sync(db: NutritionDB, *, force: bool = False) -> str:
    """Fetch and store what is new. Returns what happened: "not connected",
    "running" (another sync is), "not due", "ok" or "failed" (the reason is
    in ``status``). Never raises; blocks while it fetches, so call it from a
    thread (``ui.garmin_in_background``, the Settings card)."""
    if not garmin.connected():
        return "not connected"
    if not _running.acquire(blocking=False):
        return "running"
    try:
        state = _read(db)
        if not force and _wait(state) > 0:
            _look_again["at"] = time.monotonic() + _wait(state)
            return "not due"
        # before the first request: a sync that dies is not tried again at once
        state["last_try"] = _stamp(_utc_now())
        _write(db, state)
        _look_again["at"] = time.monotonic() + SYNC_EVERY_SECONDS
        today = clock.calendar_today()
        try:
            for first, last in garmin.chunks(_start(state, today), today):
                found = _fetch_again_if_refused(first.isoformat(), last.isoformat())
                for table, rows in found.items():
                    db.save_garmin(table, rows)
                if found["garmin_workouts"]:
                    _to_rate["maybe"] = True
                state["through"] = last.isoformat()
                _write(db, state)
            state["last_ok"] = _stamp(_utc_now())
            state["error"] = state["error_kind"] = ""
        except garmin.GarminError as problem:
            state["error"], state["error_kind"] = str(problem), problem.kind
        except Exception as problem:  # noqa: BLE001 - a sync must never break a page
            print(f"[nutrition] garmin sync failed: {problem!r}")
            state["error"] = f"The sync stopped on an error of the app ({type(problem).__name__})."
            state["error_kind"] = "app"
        _write(db, state)
        return "failed" if state["error"] else "ok"
    finally:
        _running.release()


CHECK_FILES = 3           # activity files the check below asks for


def _may_have_reps(workout: dict) -> bool:
    """RepCounter records a "generic" sport, which Garmin calls "other"."""
    return (workout["type_key"] or "other") == "other" \
        or "repcounter" in (workout["name"] or "").lower().replace(" ", "")


def check_reps(db: NutritionDB) -> list[str]:
    """Do the reps RepCounter saves on the watch come through Garmin's API?
    Asks for the files of the latest ``CHECK_FILES`` workouts that may be
    from it and says per workout what is in them. Stores nothing, never
    raises; blocks while it fetches."""
    found = [w for w in db.all_workouts() if _may_have_reps(w)][-CHECK_FILES:]
    if not found:
        return ["No workout of the type \"other\" is stored yet. Save one with "
                "RepCounter, let the watch sync, tap Sync now and try again."]
    return [f"{w['name'] or 'No name'} ({w['type_key'] or 'no type'}), "
            f"{(w['start_local'] or w['day'])[:16]}: {_reps_in(w['activity_id'])}"
            for w in reversed(found)]


def _reps_in(activity_id: int) -> str:
    try:
        packed = garmin.activity_file(activity_id)
        file = fit.read(fit.unzip(packed))
    except (garmin.GarminError, fit.FitError) as problem:
        return str(problem)
    except Exception as problem:  # noqa: BLE001 - a check must never break a page
        print(f"[nutrition] rep check failed: {problem!r}")
        return f"The check stopped on an error of the app ({type(problem).__name__})."
    size = f"File of {len(packed) / 1000:,.0f} kB."
    got = reps.of_file(file)
    if got is None:
        named = ", ".join(file.custom)
        return f"no reps. {size} " + (f"Custom fields named in it: {named}." if named
                                      else "No custom fields in it.")
    moving = sum(1 for _, pace in got.pace if pace)
    return (f"{'no total' if got.total is None else got.total} reps, average "
            f"{'not there' if got.average is None else got.average} a minute, "
            f"{len(got.pace)} pace points ({moving} above 0). {size}")


def _brief(state: dict) -> dict:
    return {"connected": garmin.connected(),
            "key_notice": key_notice(state.get("key_expires") or "",
                                     clock.calendar_today()),
            "last_ok": state.get("last_ok") or "",
            "error": state.get("error") or ""}


def brief(db: NutritionDB) -> dict:
    """For Garmin's row in the list of Settings, in one query: ``connected``,
    ``last_ok``, ``error`` and ``key_notice``, as in ``status``."""
    return _brief(_read(db))


def status(db: NutritionDB) -> dict:
    """For the Settings card: ``connected`` (a key is set), ``first_day``,
    ``count_from``,
    ``key_expires`` (the key's last day, "" when not entered) and
    ``key_notice`` (what to say about it, "" while it is far off),
    ``last_ok`` and ``last_try`` (UTC, "" when never), ``error`` ("" when the
    last sync worked) and what is stored (``db.garmin_stored``)."""
    state = _read(db)
    return {**_brief(state),
            "first_day": state.get("first_day") or "",
            "count_from": count_from(db),
            "key_expires": state.get("key_expires") or "",
            "last_try": state.get("last_try") or "",
            **db.garmin_stored()}
