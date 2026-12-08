"""Timing logs (nutrition/core/timing.py): off means silent, on means one line
per measurement; the watchdog notices a blocked event loop."""
from __future__ import annotations

import asyncio
import logging
import time

import pytest

from nutrition.core import timing


class _Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


@pytest.fixture()
def lines():
    handler = _Lines()
    timing.log.addHandler(handler)
    was = timing.enabled()
    yield handler.lines
    timing.log.removeHandler(handler)
    timing.set_enabled(was)


def test_off_writes_nothing(db, lines, monkeypatch):
    timing.set_enabled(False)
    monkeypatch.setattr(timing, "SLOW_QUERY_MS", 0)
    with timing.timed("page /x"):
        db.db.query("SELECT 1 AS one")
    timing.browser("chat opened in browser", 120)
    timing.ping(time.perf_counter(), alive=False)
    assert lines == []


def test_timed_counts_queries(db, lines):
    timing.set_enabled(True)
    with timing.timed("page /x"):
        db.db.query("SELECT 1 AS one")
        db.db.query("SELECT 2 AS two")
    assert len(lines) == 1
    assert lines[0].startswith("page /x: ") and lines[0].endswith(", 2 queries")


def test_slow_query_is_logged(db, lines, monkeypatch):
    timing.set_enabled(True)
    monkeypatch.setattr(timing, "SLOW_QUERY_MS", 0)
    db.db.query("SELECT 1 AS one")
    assert any(line.startswith("slow query: ") and "SELECT 1 AS one" in line
               for line in lines)


def test_browser_times(lines):
    timing.set_enabled(True)
    timing.browser("page ready in browser", 812.4, "/today")
    timing.browser("chat opened in browser", "not a number")
    assert lines == ["page ready in browser: 812 ms (/today)"]


def test_dead_connection_is_noted(lines):
    timing.set_enabled(True)
    timing.ping(time.perf_counter(), alive=True)          # fast and alive: nothing
    timing.ping(time.perf_counter(), alive=False)
    assert len(lines) == 1 and "was dead" in lines[0]


def test_watchdog_sees_a_blocked_loop(lines, monkeypatch):
    timing.set_enabled(True)
    monkeypatch.setattr(timing, "_watchdog_started", False)
    monkeypatch.setattr(timing, "STALL_MS", 300)

    def stuck_somewhere() -> None:
        time.sleep(0.8)                    # blocks the event loop

    async def run() -> None:
        await timing.start_watchdog()
        await asyncio.sleep(0.3)
        stuck_somewhere()
        await asyncio.sleep(0.6)           # the loop runs again; the end is noted

    asyncio.run(run())
    busy = [line for line in lines if line.startswith("server busy")]
    assert len(busy) == 1 and "stuck_somewhere" in busy[0]
    assert any(line.startswith("server was busy for") for line in lines)
