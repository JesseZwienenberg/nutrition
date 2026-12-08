"""Timing logs: where the app spends its time, to find out why a tap is slow.

Switched with the "Timing logs" setting (Settings -> Diagnostics, key
``timing_logs``). The page wrapper in ``main.py`` applies it on every page,
like the grade formula. When it is off, every hook here returns at once.

What it writes, one line each (online: Cloud Run's logs; locally: the console),
all starting with ``timing``:

- a page built on the server, with its time and number of queries
- the chat panel opened: on the server (redrawing the conversation) and in the
  browser (from the tap until the panel shows, network included)
- how long a page took in the browser before it was ready (connected)
- a database query slower than ``SLOW_QUERY_MS``
- every new database connection and how long it took (a reconnect or a Neon
  wake-up shows up here), and a slow or failed check of an idle connection
- the server being busy (its event loop blocked) for more than ``STALL_MS``,
  with what it was doing at that moment, and then how long it lasted in total.
  Everything waits while the loop is blocked: every tap of every page.

To remove it for good: delete this file, its calls (``grep -rn timing``) and
the setting.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from typing import Iterator

log = logging.getLogger("nutrition.timing")
if not log.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("timing %(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False

SLOW_QUERY_MS = 200
SLOW_PING_MS = 200
STALL_MS = 1000
_BEAT_SECONDS = 0.2

_enabled = False
_queries = 0          # queries run while on; ``timed`` reports how many it saw


def set_enabled(on: bool) -> None:
    global _enabled
    _enabled = bool(on)


def enabled() -> bool:
    return _enabled


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


@contextmanager
def timed(what: str) -> Iterator[None]:
    """Log how long the block took and how many queries it ran."""
    if not _enabled:
        yield
        return
    start, queries = time.perf_counter(), _queries
    try:
        yield
    finally:
        log.info("%s: %d ms, %d queries", what, _ms(start), _queries - queries)


def browser(what: str, ms, path: str = "") -> None:
    """A time measured in the browser (see ``BROWSER_JS``)."""
    if not _enabled:
        return
    try:
        ms = int(ms)
    except (TypeError, ValueError):
        return
    log.info("%s: %d ms%s", what[:80], ms, f" ({path[:80]})" if path else "")


# Run in the page once it is connected. It reports how long the page took to
# be ready, and when the chat button is tapped, how long until the panel shows.
# %(launcher)s and %(panel)s are element ids.
BROWSER_JS = """
(() => {
  emitEvent('ph_timing', {what: 'page ready in browser',
                          ms: Math.round(performance.now()), path: location.pathname});
  const button = getHtmlElement(%(launcher)s);
  if (!button || button.dataset.phTimed) return;
  button.dataset.phTimed = '1';
  button.addEventListener('click', () => {
    const start = performance.now();
    const shown = () => {
      const panel = getHtmlElement(%(panel)s);
      return panel && getComputedStyle(panel).display !== 'none'
        && panel.getClientRects().length > 0;
    };
    const watch = new MutationObserver(() => {
      if (!shown()) return;
      watch.disconnect();
      emitEvent('ph_timing', {what: 'chat opened in browser',
                              ms: Math.round(performance.now() - start)});
    });
    watch.observe(document.body, {subtree: true, childList: true, attributes: true});
    setTimeout(() => watch.disconnect(), 60000);
  }, {capture: true});
})();
"""


# --- the database ---------------------------------------------------------------

def install_db(engine) -> None:  # noqa: ANN001
    """Time queries and new connections on ``engine``."""
    from sqlalchemy import event

    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        if _enabled:
            conn.info.setdefault("timing", []).append(time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        global _queries
        started = conn.info.get("timing")
        if not started:
            return
        start = started.pop()
        _queries += 1
        ms = _ms(start)
        if ms >= SLOW_QUERY_MS:
            log.info("slow query: %d ms: %s", ms, " ".join(statement.split())[:160])

    @event.listens_for(engine, "do_connect")
    def _connecting(dialect, record, cargs, cparams):  # noqa: ANN001
        if _enabled:
            record.info["timing_connect"] = time.perf_counter()

    @event.listens_for(engine, "connect")
    def _connected(dbapi_connection, record):  # noqa: ANN001
        start = record.info.pop("timing_connect", None)
        if start is not None:
            log.info("new database connection: %d ms", _ms(start))


def ping(start: float, alive: bool) -> None:
    """After checking a connection that sat idle (``core/db._ping_when_idle``)."""
    if not _enabled:
        return
    ms = _ms(start)
    if not alive:
        log.info("idle database connection was dead (found out in %d ms); "
                 "making a new one", ms)
    elif ms >= SLOW_PING_MS:
        log.info("slow check of an idle database connection: %d ms", ms)


# --- the event loop ---------------------------------------------------------------

_watchdog_started = False


async def start_watchdog() -> None:
    """Notice when the server's event loop is blocked. A small task notes the
    time every 0.2 s; a thread of its own checks that note, and when it is
    more than ``STALL_MS`` old it logs what the loop is running."""
    global _watchdog_started
    if _watchdog_started:
        return
    _watchdog_started = True
    loop_thread = threading.get_ident()
    beat = {"at": time.monotonic()}

    async def heartbeat() -> None:
        while True:
            beat["at"] = time.monotonic()
            await asyncio.sleep(_BEAT_SECONDS)

    task = asyncio.get_running_loop().create_task(heartbeat(), name="timing heartbeat")
    beat["task"] = task           # keep a reference, or the task can be collected

    def watch() -> None:
        stalled_since = None
        while not task.done():          # the loop stopped (a test, a shutdown)
            time.sleep(_BEAT_SECONDS)
            last = beat["at"]
            if stalled_since is not None:
                if last != stalled_since:
                    log.info("server was busy for %d ms in total",
                             round((last - stalled_since - _BEAT_SECONDS) * 1000))
                    stalled_since = None
                continue
            late = (time.monotonic() - last - _BEAT_SECONDS) * 1000
            if _enabled and late >= STALL_MS:
                stalled_since = last
                frame = sys._current_frames().get(loop_thread)
                stack = "".join(traceback.format_stack(frame)[-12:]) if frame else "?"
                log.info("server busy for %d ms so far; it is running:\n%s",
                         round(late), stack.rstrip())

    threading.Thread(target=watch, name="timing watchdog", daemon=True).start()
