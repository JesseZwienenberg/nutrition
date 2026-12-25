"""Automatic backups: once a week a complete copy of the database (what
"Download backup" gives) goes to a private bucket in Jesse's own Google Cloud
Storage. Uses the database (only to read, and to keep its own state); no UI.

Why there: the data exists only in the Neon database. The bucket is another
company's storage, in his own Google Cloud project, so losing one leaves the
other. Never GitHub: the repository is public.

When: Cloud Run sleeps, so there is no timer. Every page asks ``may_be_due()``
(no query) and starts ``run`` in the background when it says yes; ``run``
reads when the last one was and does nothing within ``EVERY_DAYS`` of it. A
week in which the app is never opened has nothing new to copy.

How safe it is:

- Every backup is a new file (``ifGenerationMatch=0``: an existing one is
  never overwritten), and nothing here deletes. The bucket gives the app only
  the right to add and to read, so even a mistake here cannot take one away.
- The copy is checked before it goes (``PRAGMA integrity_check``) and after
  (size and MD5, as the storage reports them, against the file sent).
- ``run`` first looks whether the bucket answers, so a bucket that is not
  there yet costs one small request and no copy.

The bucket's name is in ``NUTRITION_BACKUP_BUCKET`` (set by the deploy
workflow; not set on his PC, where nothing here runs). Signing in is the
Cloud Run service account's own token from the metadata server: no key to
keep. README.md, "Backups", has the one-time setup.

The state (first try, last try, last success, that file, the error and its
kind) is JSON in the ``auto_backup`` text setting.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import requests

from . import backup, clock, settings
from .db import NutritionDB

BUCKET_ENV = "NUTRITION_BACKUP_BUCKET"
EVERY_DAYS = 7
RETRY_HOURS = 6           # after a try that failed (or died half way)
WARN_DAYS = 14            # no backup for this long: say so on Home
SETUP_WARN_DAYS = 3       # never one yet, this long after the first try
LOOK_SECONDS = 60         # (connect, read) limits per request below
UPLOAD_SECONDS = 300

TOKEN_URL = ("http://metadata.google.internal/computeMetadata/v1/instance/"
             "service-accounts/default/token")
STORAGE = "https://storage.googleapis.com"

_running = threading.Lock()
_look_again = {"at": 0.0}      # time.monotonic(): no need to look before this


class BackupError(Exception):
    """Why a backup did not happen, in words for Jesse. ``kind``: "setup"
    (the bucket is not there or refuses the app) or "other"."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind


def bucket() -> str:
    return os.environ.get(BUCKET_ENV, "").strip()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _age(stamp: str | None) -> timedelta | None:
    try:
        then = datetime.strptime(stamp or "", "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc)
    except ValueError:
        return None
    return _utc_now() - then


def _read(db: NutritionDB) -> dict:
    try:
        state = json.loads(settings.get_text(db, "auto_backup") or "{}")
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


def _write(db: NutritionDB, state: dict) -> None:
    settings.set_text(db, "auto_backup", json.dumps(state))


def _wait(state: dict) -> float:
    """Seconds until the next backup is due; 0 when it is."""
    waits = [0.0]
    for stamp, pause in ((state.get("last_ok"), timedelta(days=EVERY_DAYS)),
                         (state.get("last_try"), timedelta(hours=RETRY_HOURS))):
        age = _age(stamp)
        if age is not None and age >= timedelta(0):
            waits.append((pause - age).total_seconds())
    return max(waits)


def may_be_due() -> bool:
    """Whether a page should start ``run`` in the background. Asks nothing of
    the database, so every page can call it."""
    if not bucket() or _running.locked() or time.monotonic() < _look_again["at"]:
        return False
    _look_again["at"] = time.monotonic() + 10 * 60    # other pages: wait for this look
    return True


# --- the storage -------------------------------------------------------------------
def _ask(method: str, url: str, what: str, *, timeout, **kwargs) -> requests.Response:
    try:
        return requests.request(method, url, timeout=timeout, **kwargs)
    except requests.RequestException as problem:
        raise BackupError(f"{what} did not answer ({type(problem).__name__}).") from None


def _token() -> str:
    reply = _ask("GET", TOKEN_URL, "Google's sign-in for the app", timeout=(3, 10),
                 headers={"Metadata-Flavor": "Google"})
    try:
        token = reply.json()["access_token"]
    except (ValueError, KeyError, TypeError):
        token = ""
    if not reply.ok or not token:
        raise BackupError(f"Google gave the app no sign-in (HTTP {reply.status_code}).")
    return token


def _problem(status: int) -> BackupError:
    if status == 404:
        return BackupError(f"The storage bucket {bucket()} does not exist yet.", "setup")
    if status in (401, 403):
        return BackupError(f"The storage bucket {bucket()} does not let the app in.",
                           "setup")
    return BackupError(f"Google's storage refused the backup (HTTP {status}).")


def _look(token: str) -> None:
    """Whether the bucket is there and lets the app in: before any copying."""
    reply = _ask("GET", f"{STORAGE}/storage/v1/b/{quote(bucket(), safe='')}/o",
                 "Google's storage", timeout=(5, LOOK_SECONDS),
                 params={"maxResults": 1, "fields": "items(name)"},
                 headers={"Authorization": f"Bearer {token}"})
    if not reply.ok:
        raise _problem(reply.status_code)


def _md5(path: Path) -> str:
    digest = hashlib.md5()         # what the storage reports; not for secrecy
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return base64.b64encode(digest.digest()).decode()


def _send(token: str, path: Path) -> None:
    """Add the file to the bucket under its own name and check that what
    arrived is what was sent."""
    with path.open("rb") as f:
        reply = _ask("POST", f"{STORAGE}/upload/storage/v1/b/{quote(bucket(), safe='')}/o",
                     "Google's storage", timeout=(10, UPLOAD_SECONDS), data=f,
                     params={"uploadType": "media", "name": path.name,
                             "ifGenerationMatch": 0, "fields": "name,size,md5Hash"},
                     headers={"Authorization": f"Bearer {token}",
                              "Content-Type": "application/octet-stream"})
    if not reply.ok:
        raise _problem(reply.status_code)
    try:
        arrived = reply.json()
    except ValueError:
        arrived = {}
    if (str(arrived.get("size")) != str(path.stat().st_size)
            or arrived.get("md5Hash") != _md5(path)):
        raise BackupError("The copy in the storage is not the same as the one sent.")


def _check(path: Path) -> None:
    copy = sqlite3.connect(path)
    try:
        answer = copy.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError:
        answer = None
    finally:
        copy.close()
    if not answer or answer[0] != "ok":
        raise BackupError("The copy that was made is not a sound database.")


# --- one backup ----------------------------------------------------------------------
def _make(db: NutritionDB) -> dict:
    token = _token()
    _look(token)
    folder = Path(tempfile.mkdtemp(prefix="nutrition-autobackup-"))
    try:
        path = folder / f"healthbar-{clock.now():%Y-%m-%d-%H%M%S}.db"
        summary = backup.export_file(db.db, path)
        _check(path)
        _send(token, path)
        return {"file": path.name, "bytes": path.stat().st_size,
                "entries": summary["after"].get("log_entries", 0),
                "photos": summary["photos_after"]}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run(db: NutritionDB, *, force: bool = False) -> str:
    """Make a backup when one is due (or with ``force``). Returns what
    happened: "off" (no bucket set), "running", "not due", "ok" or "failed"
    (the reason is in ``status``). Never raises; it takes a while, so call it
    from a thread (``ui.backup_in_background``, the Settings card)."""
    if not bucket():
        return "off"
    if not _running.acquire(blocking=False):
        return "running"
    try:
        state = _read(db)
        if not force and (wait := _wait(state)) > 0:
            _look_again["at"] = time.monotonic() + min(wait, 24 * 3600)
            return "not due"
        # before the first request: one that dies half way is not tried again at once
        state["last_try"] = _stamp(_utc_now())
        state.setdefault("first_try", state["last_try"])
        _write(db, state)
        try:
            state.update(_make(db))
            state["last_ok"] = _stamp(_utc_now())
            state["error"] = state["error_kind"] = ""
        except BackupError as problem:
            state["error"], state["error_kind"] = str(problem), problem.kind
        except Exception as problem:  # noqa: BLE001 - a backup must never break a page
            print(f"[nutrition] automatic backup failed: {problem!r}")
            state["error"] = ("The backup stopped on an error of the app "
                              f"({type(problem).__name__}).")
            state["error_kind"] = "app"
        _write(db, state)
        _look_again["at"] = time.monotonic() + RETRY_HOURS * 3600
        return "failed" if state["error"] else "ok"
    except Exception as problem:  # noqa: BLE001 - the database itself did not answer
        print(f"[nutrition] automatic backup could not start: {problem!r}")
        return "failed"
    finally:
        _running.release()


def status(db: NutritionDB) -> dict:
    """For the Settings card: ``on`` (a bucket is set), ``bucket``, ``running``,
    ``last_ok`` and ``last_try`` (UTC, "" when never), ``file``, ``bytes``,
    ``entries``, ``photos`` (of the last one) and ``error`` with its kind."""
    state = _read(db) if bucket() else {}
    return {"on": bool(bucket()), "bucket": bucket(), "running": _running.locked(),
            **{k: state.get(k) or "" for k in ("last_ok", "last_try", "file", "error",
                                               "error_kind")},
            **{k: state.get(k) or 0 for k in ("bytes", "entries", "photos")}}


def _notices(state: dict) -> list[str]:
    error = state.get("error") or ""
    since = _age(state.get("last_ok"))
    if since is not None:
        if since < timedelta(days=WARN_DAYS) or not error:
            return []
        return [f"No automatic backup for {since.days} days. {error}"]
    trying = _age(state.get("first_try"))
    if error and trying is not None and trying >= timedelta(days=SETUP_WARN_DAYS):
        return [f"There is no automatic backup yet. {error}"]
    return []


def notices(db: NutritionDB) -> list[str]:
    """What Home should say: no backup has worked for ``WARN_DAYS``, or none
    ever did. Empty without a bucket, and then without a query; else one."""
    return _notices(_read(db)) if bucket() else []
