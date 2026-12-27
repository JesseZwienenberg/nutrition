"""The weekly backup to his Google storage (autobackup.py): when it runs, what
it sends, what it does when something is wrong, Settings and Home."""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
import requests
from nicegui.testing import User

from nutrition import autobackup, clock, settings

NOW = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
BUCKET = "his-backups"


class Storage:
    """Google's metadata server and Cloud Storage, as far as the app asks them."""

    def __init__(self, monkeypatch):
        self.files: dict[str, bytes] = {}
        self.asked: list[tuple[str, str]] = []
        self.status = {"token": 200, "look": 200, "send": 200}
        self.spoil = False
        monkeypatch.setattr(requests, "request", self.request)

    def request(self, method, url, timeout=None, headers=None, params=None, data=None):
        assert timeout, "every request has a time limit"
        reply = requests.Response()
        if url == autobackup.TOKEN_URL:
            what, body = "token", {"access_token": "a-token"}
            assert headers["Metadata-Flavor"] == "Google"
        else:
            assert headers["Authorization"] == "Bearer a-token"
            assert f"/b/{BUCKET}/o" in url
            if method == "GET":
                what, body = "look", {}
            else:
                what, sent = "send", data.read()
                assert params["ifGenerationMatch"] == 0        # never over another one
                assert params["name"] not in self.files
                if self.status["send"] == 200:
                    self.files[params["name"]] = sent
                body = {"name": params["name"], "size": str(len(sent)),
                        "md5Hash": "x" if self.spoil else base64.b64encode(
                            hashlib.md5(sent).digest()).decode()}
        self.asked.append((method, what))
        reply.status_code = self.status[what]
        reply._content = json.dumps(body).encode()
        return reply


@pytest.fixture()
def moment(monkeypatch):
    now = {"at": NOW}
    monkeypatch.setattr(autobackup, "_utc_now", lambda: now["at"])
    monkeypatch.setattr(clock, "_now", lambda: now["at"].replace(tzinfo=None))
    monkeypatch.setattr(autobackup, "_look_again", {"at": 0.0})
    return now


@pytest.fixture()
def storage(monkeypatch, moment):
    monkeypatch.setenv(autobackup.BUCKET_ENV, BUCKET)
    return Storage(monkeypatch)


def test_nothing_without_a_bucket(db, monkeypatch, moment):
    monkeypatch.delenv(autobackup.BUCKET_ENV, raising=False)
    assert not autobackup.may_be_due()
    assert autobackup.run(db, force=True) == "off"
    assert autobackup.notices(db) == [] and not autobackup.status(db)["on"]


def test_a_backup_is_a_whole_database(seeded, storage, tmp_path):
    db, _ids = seeded
    assert autobackup.run(db) == "ok"
    (name, content), = storage.files.items()
    assert name == "healthbar-2026-12-25-090000.db"
    (tmp_path / "it.db").write_bytes(content)
    copy = sqlite3.connect(tmp_path / "it.db")
    logged = db.db.query_one("SELECT COUNT(*) AS n FROM log_entries")["n"]
    assert logged and copy.execute("SELECT COUNT(*) FROM log_entries").fetchone()[0] == logged
    copy.close()
    status = autobackup.status(db)
    assert (status["last_ok"], status["file"], status["error"]) == (
        "2026-12-25 09:00:00", name, "")
    assert status["entries"] == logged and status["bytes"] == len(content)


def test_once_a_week_and_every_time_a_new_file(db, storage, moment):
    assert autobackup.run(db) == "ok"
    moment["at"] = NOW + timedelta(days=6, hours=23)
    assert autobackup.run(db) == "not due" and len(storage.files) == 1
    assert autobackup.run(db, force=True) == "ok" and len(storage.files) == 2
    moment["at"] += timedelta(days=7)
    assert autobackup.run(db) == "ok" and len(storage.files) == 3
    assert {method for method, _ in storage.asked} == {"GET", "POST"}      # no DELETE


def test_a_page_asks_nothing_and_not_every_page_starts_one(db, storage):
    assert autobackup.may_be_due()
    assert not autobackup.may_be_due()              # another page, a moment later


@pytest.mark.parametrize("status, words", [
    (404, "does not exist yet"), (403, "does not let the app in")])
def test_a_bucket_that_is_not_there_costs_no_copy(db, storage, monkeypatch, status, words):
    storage.status["look"] = status
    monkeypatch.setattr(autobackup.backup, "export_file",
                        lambda *a: pytest.fail("copied for nothing"))
    assert autobackup.run(db) == "failed"
    state = autobackup.status(db)
    assert words in state["error"] and state["error_kind"] == "setup"
    assert storage.asked == [("GET", "token"), ("GET", "look")]


def test_a_failure_is_tried_again_after_a_while_and_keeps_the_last_good_one(
        db, storage, moment):
    assert autobackup.run(db) == "ok"
    moment["at"] = NOW + timedelta(days=8)
    storage.status["send"] = 503
    assert autobackup.run(db) == "failed"
    state = autobackup.status(db)
    assert "HTTP 503" in state["error"] and state["last_ok"] == "2026-12-25 09:00:00"
    moment["at"] += timedelta(hours=5)
    assert autobackup.run(db) == "not due"
    moment["at"] += timedelta(hours=1)
    storage.status["send"] = 200
    assert autobackup.run(db) == "ok" and autobackup.status(db)["error"] == ""


def test_a_copy_that_arrived_damaged_is_no_backup(db, storage):
    storage.spoil = True
    assert autobackup.run(db) == "failed"
    assert "not the same" in autobackup.status(db)["error"]
    assert autobackup.status(db)["last_ok"] == ""


def test_an_unsound_copy_is_not_sent(db, storage, monkeypatch):
    def broken(_db, path):
        path.write_bytes(b"not a database, but long enough to look at" * 40)
        return {"after": {}, "photos_after": 0}
    monkeypatch.setattr(autobackup.backup, "export_file", broken)
    assert autobackup.run(db) == "failed" and storage.files == {}
    assert "not a sound database" in autobackup.status(db)["error"]


def test_no_answer_and_an_error_of_the_app_never_raise(db, storage, monkeypatch, moment):
    def nothing(*_a, **_k):
        raise requests.ConnectionError("no")
    monkeypatch.setattr(requests, "request", nothing)
    assert autobackup.run(db) == "failed"
    assert "did not answer" in autobackup.status(db)["error"]
    monkeypatch.setattr(autobackup, "_make", lambda _db: 1 / 0)
    assert autobackup.run(db, force=True) == "failed"
    assert "ZeroDivisionError" in autobackup.status(db)["error"]


def test_when_home_says_something(moment):
    def said(**state):
        return autobackup._notices(state)

    def ago(days):
        return autobackup._stamp(NOW - timedelta(days=days))
    assert said() == []
    assert said(first_try=ago(1), error="No bucket.") == []             # he is setting it up
    assert said(first_try=ago(4), error="No bucket.") == [
        "There is no automatic backup yet. No bucket."]
    assert said(first_try=ago(90), last_ok=ago(9), error="Down.") == []
    assert said(first_try=ago(90), last_ok=ago(15), error="Down.") == [
        "No automatic backup for 15 days. Down."]
    assert said(first_try=ago(90), last_ok=ago(30), error="") == []     # a holiday


async def test_settings_backs_up_now(db, storage, user: User):
    await user.open("/settings/backup")
    await user.should_see("No automatic backup yet.")
    user.find(marker="auto-backup-now").click()
    await user.should_see("Backed up")
    await user.should_see("Last automatic backup: ")
    assert len(storage.files) == 1


async def test_settings_and_home_say_what_is_wrong(db, storage, moment, user: User):
    storage.status["look"] = 404
    autobackup.run(db)
    await user.open("/settings/backup")
    await user.should_see("The storage bucket his-backups does not exist yet. It has to "
                          "be made once: the steps are in README.md under Backups.")
    await user.open("/")
    await user.should_not_see(marker="backup-notice")
    moment["at"] = NOW + timedelta(days=4)
    await user.open("/")
    await user.should_see(marker="backup-notice")


async def test_nothing_of_it_on_his_pc(db, monkeypatch, user: User):
    monkeypatch.delenv(autobackup.BUCKET_ENV, raising=False)
    await user.open("/settings/backup")
    await user.should_see("Download backup")
    await user.should_not_see(marker="auto-backup-now")
    assert settings.get_text(db, "auto_backup") == ""
