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

The state (first day, synced through, last try, last success, the error) is
JSON in the ``garmin_sync`` text setting. The key is not in it: that is only
ever the environment variable (``garmin.KEY_ENV``).
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta, timezone

from . import clock, garmin, settings
from .db import NutritionDB

SYNC_EVERY_SECONDS = 60 * 60
OVERLAP_DAYS = 2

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
    def rows(records: list[dict], parse) -> list[dict]:
        out = []
        for record in records:
            row = parse(record)
            if row is not None:
                out.append({**row, "raw": json.dumps(record, separators=(",", ":"))})
        return out
    return {"garmin_days": rows(garmin.daily_summaries(start, end), garmin.day_row),
            "garmin_workouts": rows(garmin.activities(start, end), garmin.workout_row),
            "garmin_sleep": rows(garmin.sleep_summaries(start, end), garmin.sleep_row),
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
                state["through"] = last.isoformat()
                _write(db, state)
            state["last_ok"] = _stamp(_utc_now())
            state["error"] = ""
        except garmin.GarminError as problem:
            state["error"] = str(problem)
        except Exception as problem:  # noqa: BLE001 - a sync must never break a page
            print(f"[nutrition] garmin sync failed: {problem!r}")
            state["error"] = f"The sync stopped on an error of the app ({type(problem).__name__})."
        _write(db, state)
        return "failed" if state["error"] else "ok"
    finally:
        _running.release()


def status(db: NutritionDB) -> dict:
    """For the Settings card: ``connected`` (a key is set), ``first_day``,
    ``last_ok`` and ``last_try`` (UTC, "" when never), ``error`` ("" when the
    last sync worked) and what is stored (``db.garmin_stored``)."""
    state = _read(db)
    return {"connected": garmin.connected(),
            "first_day": state.get("first_day") or "",
            "last_ok": state.get("last_ok") or "",
            "last_try": state.get("last_try") or "",
            "error": state.get("error") or "",
            **db.garmin_stored()}
