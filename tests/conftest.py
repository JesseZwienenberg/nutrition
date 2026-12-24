"""Shared fixtures.

Every test gets its own throw-away data folder; the real ``data/`` is never
touched. The test files only use the fixtures below (``data_dir``, ``db``,
``reopen``, ``seeded``), so they don't care how the database is opened.
"""
from __future__ import annotations

import functools
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Must be set before `nutrition.core.config` is imported anywhere.
os.environ["NUTRITION_DATA"] = tempfile.mkdtemp(prefix="nutrition-tests-")
os.environ.pop("DATABASE_URL", None)

from nutrition.core import config  # noqa: E402


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    """Entries logged "today" get the time of day; pin it, so results (and the
    snapshot fingerprints) do not depend on when the tests run."""
    from nutrition import db as db_module
    monkeypatch.setattr(db_module, "_clock", lambda: "12:00")


@pytest.fixture(autouse=True)
def day_ends_at_midnight(monkeypatch):
    """The "day ends at" setting is one value for the process (clock.py), and
    every page sets it from the settings: put it back after each test."""
    from nutrition import clock
    monkeypatch.setattr(clock, "_day_end_hours", 0)


@pytest.fixture(autouse=True)
def patient_pages(monkeypatch):
    """A page gets 3 seconds to show (or lose) something, not NiceGUI's 0.3 (0.15):
    on a busy CI runner what the app does in the background came just too late, and
    a test failed with nothing wrong (21 December: the month review, a cropped
    photo). A check goes on as soon as it holds, so only a real failure is slower.
    A test's own ``retries=`` still counts."""
    from nicegui.testing import User

    monkeypatch.setitem(User.should_see.__kwdefaults__, "retries", 30)       # x 0.1 s
    monkeypatch.setitem(User.should_not_see.__kwdefaults__, "retries", 60)   # x 0.05 s


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test may reach the internet; ones that need a response mock it."""
    import requests

    def blocked(self, method, url, *args, **kwargs):
        raise requests.ConnectionError(f"network disabled in tests: {url}")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)


@pytest.fixture(autouse=True)
def no_kept_list(monkeypatch):
    """The supermarkets' list is kept for the process (shops.py): none yet."""
    from nutrition import shops
    monkeypatch.setattr(shops, "_kept", {"until": 0.0, "shops": {}})


@pytest.fixture(autouse=True)
def no_photo_search(request, monkeypatch):
    """Looking for a food's photo online asks Fast for search terms, which
    would use a test's scripted client (or the real API): stubbed to the name
    itself, and the web's photo sites to none. A test marked ``photo_search``
    gets the real ones (with its own mocks)."""
    from nutrition import importer, photopick
    photopick._terms_cache.clear()          # remembered terms: per test, not across
    if "photo_search" in request.keywords:
        return

    async def terms(db, name, client=None):
        return [name] if name else []
    monkeypatch.setattr(photopick, "search_terms", terms)
    monkeypatch.setattr(importer, "web_photos",
                        lambda query, limit=6: {"photos": [], "error": None})


@pytest.fixture(autouse=True)
def no_workout_question(request, monkeypatch):
    """Whether a page looks for a workout to ask about is remembered for the
    process (garmin_sync._to_rate), and the question would open over every
    page of a test that has a key and a workout: off. A test marked
    ``workout_question`` gets it, as after a start."""
    from nutrition import garmin_sync
    monkeypatch.setattr(garmin_sync, "_to_rate", {"maybe": True, "again_at": 0.0})
    if "workout_question" not in request.keywords:
        monkeypatch.setattr(garmin_sync, "may_have_to_rate", lambda: False)


@pytest.fixture(autouse=True)
def no_browser_copies(request, monkeypatch):
    """The browser fetching photos that are still web addresses by itself
    (the food form, and every page in the background: ui.keep_web_photos)
    would wait for a browser the tests don't have: off, and its memory
    fresh. A test marked ``web_photos`` gets it (answering the fetch with
    ``user.javascript_rules``)."""
    from nutrition import ui
    monkeypatch.setattr(ui, "_web_photos", {"on": "web_photos" in request.keywords,
                                            "done": None, "running": False,
                                            "failed": set()})


@functools.cache
def _postgres_url() -> str | None:
    """TEST_POSTGRES_URL: an empty scratch database to also run every test on.

    With pytest-xdist (``-n auto``) each worker wipes a database of its own,
    made next to it at its first test: nutrition_test_gw0, nutrition_test_gw1, …"""
    url = os.environ.get("TEST_POSTGRES_URL") or None
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if not url or not worker:
        return url
    from sqlalchemy import text
    from sqlalchemy.engine import make_url

    from nutrition.core.db import make_engine
    base = make_url(url)
    name = f"{base.database}_{worker}"
    engine = make_engine(url, autocommit=True)
    with engine.connect() as conn:
        if not conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :name"),
                            {"name": name}).scalar():
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine.dispose()
    return base.set(database=name).render_as_string(hide_password=False)


# TEST_BACKEND=postgres runs only the Postgres half: the tests that open a
# database, on Postgres alone (CI runs it next to a SQLite job, which runs
# everything else). Unset: SQLite, and Postgres too when TEST_POSTGRES_URL is set.
ONLY = os.environ.get("TEST_BACKEND", "")
if ONLY == "postgres":
    if not os.environ.get("TEST_POSTGRES_URL"):
        raise RuntimeError("TEST_BACKEND=postgres needs TEST_POSTGRES_URL")
    BACKENDS = ["postgres"]
elif ONLY in ("", "sqlite"):
    BACKENDS = ["sqlite"] + (["postgres"] if os.environ.get("TEST_POSTGRES_URL")
                             and ONLY != "sqlite" else [])
else:
    raise RuntimeError(f"TEST_BACKEND is sqlite or postgres, not {ONLY!r}")
_opened: list = []


def pytest_collection_modifyitems(config, items):
    """With TEST_BACKEND=postgres, a test that opens no database is the
    SQLite job's: leave it out here."""
    if ONLY != "postgres":
        return
    opens = [("data_dir" in getattr(item, "fixturenames", ()), item) for item in items]
    keep = [item for yes, item in opens if yes]
    gone = [item for yes, item in opens if not yes]
    if gone:
        config.hook.pytest_deselected(items=gone)
        items[:] = keep


@pytest.fixture(params=BACKENDS)
def data_dir(request, tmp_path, monkeypatch) -> Path:
    """Point the app at an empty data folder and an empty database.

    Runs each test on SQLite, and on Postgres too when TEST_POSTGRES_URL is set
    (that database is wiped before every test)."""
    images = tmp_path / "food_images"
    images.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "IMAGES_DIR", images)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.delenv("NUTRITION_PHOTOS", raising=False)
    if request.param == "postgres":
        from sqlalchemy import text

        from nutrition.core.db import make_engine
        engine = make_engine(_postgres_url())
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
        engine.dispose()
        monkeypatch.setenv("DATABASE_URL", _postgres_url())
    else:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    yield tmp_path
    while _opened:
        _opened.pop().db.dispose()


def _open():
    from nutrition.db import NutritionDB
    _opened.append(NutritionDB())
    return _opened[-1]


@pytest.fixture()
def db(data_dir):
    return _open()


@pytest.fixture()
def reopen(data_dir):
    """Open the same database again, as a restart of the app would."""
    return _open


@pytest.fixture()
def seeded(db):
    """A database holding the scenario from tests/scenario.py."""
    from tests import scenario
    return db, scenario.build(db)
