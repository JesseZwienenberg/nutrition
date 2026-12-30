"""The idle-tab safeguard of the online version (nutrition/core/idle.py)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from nicegui import Client, ui
from nicegui.testing import user_simulation

from nutrition.core import idle, theme


def test_minutes_come_from_the_environment(monkeypatch):
    monkeypatch.delenv("IDLE_MINUTES", raising=False)
    assert idle.minutes_from_env() == 0
    monkeypatch.setenv("IDLE_MINUTES", " ")
    assert idle.minutes_from_env() == 0
    monkeypatch.setenv("IDLE_MINUTES", "20")
    assert idle.minutes_from_env() == 20
    monkeypatch.setenv("IDLE_MINUTES", "-3")
    assert idle.minutes_from_env() == 0
    monkeypatch.setenv("IDLE_MINUTES", "soon")
    with pytest.raises(ValueError):
        idle.minutes_from_env()


@pytest.mark.parametrize("value, expected", [
    ("/today/2026-05-01?x=1#top", "/today/2026-05-01?x=1#top"),
    ("/", "/"),
    (None, "/"),
    ("", "/"),
    ("//evil.example", "/"),
    ("https://evil.example", "/"),
    ("/\\evil.example", "/"),
    ("javascript:alert(1)", "/"),
])
def test_only_paths_on_this_site_are_followed(value, expected):
    assert idle.safe_next(value) == expected


def test_paused_page_escapes_the_way_back():
    page = idle.paused_html('/x"><script>alert(1)</script>')
    assert "<script>alert(1)" not in page
    assert 'href="/x&quot;&gt;&lt;script&gt;' in page


def test_script_uses_the_limit():
    assert "var limit = 1200000," in idle.script(20)
    assert "location.reload()" in idle.script(20)


def test_off_when_not_configured(monkeypatch):
    monkeypatch.delenv("IDLE_MINUTES", raising=False)
    before = Client.shared_head_html
    assert idle.install() is False
    assert idle.install(0) is False
    assert Client.shared_head_html == before


async def test_every_page_gets_the_script_and_paused_works():
    async with user_simulation(lambda: ui.label("hello")) as user:
        assert idle.install(20) is True
        assert idle.install(20) is True      # a second call changes nothing

        home = await user.http_client.get("/")
        assert home.status_code == 200
        assert home.text.count("var limit = 1200000,") == 1

        paused = await user.http_client.get("/paused", params={"next": "/today"})
        assert paused.status_code == 200
        assert paused.headers["cache-control"] == "no-store"
        assert 'href="/today"' in paused.text
        assert "_nicegui_ws" not in paused.text     # no live connection on this page

        sneaky = await user.http_client.get("/paused", params={"next": "//evil.example"})
        assert 'href="/"' in sneaky.text


def test_our_reconnect_sends_the_message_number():
    code = theme._CONNECTION_SCRIPT
    # The message number must be refreshed before our own connect(), or NiceGUI
    # answers the reconnect with a full page reload.
    assert code.index("next_message_id = window.nextMessageId") < code.index("s.connect()")
    assert "s.connect()" not in idle.script(20)      # one place reconnects


# -- back from the background, with node against a fake browser ---------------

NODE = shutil.which("node")
FAKE = r"""
let now = 1e12, hidden = false; const timers = [], on = {}, out = [];
Date.now = () => now;
globalThis.setTimeout = (fn, ms) => { timers.push({at: now + ms, fn}); };
globalThis.setInterval = (fn, ms) => { timers.push({at: now + ms, fn, every: ms}); };
const listen = (t, f) => (on[t] = on[t] || []).push(f);
const fire = (t) => (on[t] || []).forEach((f) => f({type: t}));
globalThis.window = {addEventListener: listen, did_handshake: true, nextMessageId: 7, socket: {
  connected: true, io: {opts: {query: {}}},
  disconnect() { this.connected = false; }, connect() { out.push('connect'); }}};
Object.defineProperty(globalThis, 'navigator', {value: {onLine: true}, configurable: true});
globalThis.location = {pathname: '/', search: '', hash: '', reload: () => out.push('reload'),
                       replace: (u) => out.push(u)};
const el = {setAttribute() {}, addEventListener() {}, querySelector: () => el, classList: {add() {}, remove() {}}};
globalThis.document = {addEventListener: listen, get hidden() { return hidden; }, createElement: () => el,
                       body: {appendChild() {}}, documentElement: el};
function wait(ms) {
  const end = now + ms;
  for (;;) {
    timers.sort((a, b) => a.at - b.at);
    if (!timers.length || timers[0].at > end) break;
    const t = timers.shift(); now = Math.max(now, t.at); t.fn();
    if (t.every) timers.push({...t, at: now + t.every});
  }
  now = end;
}
const sleep = (ms) => { now += ms; };      // frozen: the clock moves, no timer runs
const hide = () => { hidden = true; fire('visibilitychange'); };
const show = () => { hidden = false; fire('visibilitychange'); };
"""


def _run(steps: str) -> list[str]:
    scripts = [re.search(r"<script>(.*)</script>", s, re.S).group(1)
               for s in (idle.script(20), theme._CONNECTION_SCRIPT)]
    code = FAKE + "\n".join(scripts) + f"\n{steps}\nconsole.log(JSON.stringify(out)); process.exit(0)"
    done = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
@pytest.mark.parametrize("steps, expected", [
    # asleep longer than the server keeps a page: load it again at once, no reconnect
    ("hide(); sleep(30 * 60000); show();", ["reload"]),
    # the same when a timer runs before the page hears it is shown (and not Paused)
    ("hide(); sleep(30 * 60000); wait(1); show();", ["reload"]),
    # a reload gets time to finish: the next after 12 s, then 24 s
    ("hide(); sleep(30 * 60000); show(); wait(11000);", ["reload"]),
    ("hide(); sleep(30 * 60000); show(); wait(21000);", ["reload"] * 2),
    ("hide(); sleep(30 * 60000); show(); wait(45000);", ["reload"] * 3),
    # no internet yet: wait for it
    ("navigator.onLine = false; hide(); sleep(30 * 60000); show(); wait(9000); out.push('-');"
     "navigator.onLine = true; fire('online');", ["connect", "-", "reload"]),
    # away for a moment: the page is kept
    ("hide(); sleep(10000); show(); wait(9000);", []),
    # a few minutes: reconnect; that works, so the page is kept
    ("hide(); sleep(3 * 60000); show(); window.socket.connected = true; wait(9000);", ["connect"]),
    # ... it does not work within 4 s: load it again
    ("hide(); sleep(3 * 60000); show(); wait(3500); out.push('-'); wait(1000);", ["connect", "-", "reload"]),
    # the page knows its connection is lost: a new attempt at once, and patience after a short absence
    ("window.socket.connected = false; hide(); sleep(10000); show(); wait(15000);", ["connect"]),
    # a forgotten tab still pauses
    ("wait(21 * 60000);", ["/paused?next=%2F"]),
])
def test_back_from_the_background(steps, expected):
    done = _run(steps)
    assert (done[:1] if "wait(21 * 60000)" in steps else done) == expected   # the fake page never leaves


PHONE = """
globalThis.matchMedia = window.matchMedia = () => ({matches: %s});
globalThis.caches = window.caches = {keys: async () => %s};
globalThis.fetch = (url) => { out.push('ask ' + url); return %s; };
Object.defineProperty(location, 'href', {set: (u) => out.push(u)});
const settle = () => new Promise((r) => setImmediate(r));
(async () => { hide(); sleep(30 * 60000); %s show(); await settle(); await settle();
  wait(3000); await settle(); console.log(JSON.stringify(out)); process.exit(0); })();
"""
KEPT, ANSWERS, SILENT = "['quick-shell-abc']", "Promise.resolve({})", "new Promise(() => {})"


@pytest.mark.skipif(not NODE, reason="node is not installed")
@pytest.mark.parametrize("coarse, kept, server, before, expected", [
    ("true", KEPT, ANSWERS, "", ["ask /paused", "reload"]),          # on: the page itself
    ("true", KEPT, SILENT, "", ["ask /paused", "/quick/"]),          # it has to start: Log food
    ("true", KEPT, "Promise.reject(new TypeError())", "", ["ask /paused", "/quick/"]),
    ("true", KEPT, SILENT, "navigator.onLine = false;", ["/quick/"]),
    ("true", "['quick-photos']", SILENT, "", ["reload"]),            # Log food was never kept here
    ("false", KEPT, SILENT, "", ["reload"]),                         # a computer
])
def test_a_phone_comes_back_on_log_food_while_the_server_starts(coarse, kept, server, before, expected):
    script = re.search(r"<script>(.*)</script>", idle.script(20), re.S).group(1)
    code = FAKE + PHONE % (coarse, kept, server, before)
    # the page's script first, then what happens to it
    setup, act = code.split("const settle", 1)
    done = subprocess.run([NODE, "-e", setup + script + "\nconst settle" + act],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == expected


CARD = """
const parts = {}, part = (s) => parts[s] = parts[s] || {addEventListener() {}};
document.createElement = () => ({setAttribute() {}, querySelector: part});
const kept = %s;
globalThis.localStorage = {getItem: () => kept && JSON.stringify(
  {day: new Date(now).toISOString().slice(0, 10), tips: kept})};
const card = () => out.push([parts.b.textContent, parts['.ph-offline-text'].textContent]);
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
@pytest.mark.parametrize("kept, says", [
    ('["one", "two", "three", "four", "five", "six"]', r"(one|two|three|four|five|six)"),
    ("null", "You were away for a while. One moment…"),       # Home was never open here
])
def test_loading_again_is_a_loading_screen(kept, says):
    first, *later = [x for x in _run(
        CARD % kept + "hide(); sleep(30 * 60000); show(); wait(1000); card();"
        + "wait(250); card();" * 12) if x != "reload"]
    assert first[0] == "Respawning…" and re.fullmatch(says, first[1])
    assert later == [first] * 12                              # the same tip while it loads


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_lost_connection_is_still_called_that():
    said = _run(CARD % '["a tip"]' + "window.socket.connected = false; wait(1500); card();"
                "navigator.onLine = false; wait(500); card();")
    assert said == [["Not connected", "Trying to reconnect…"],
                    ["No internet", "Waiting for your connection to come back."]]


def test_the_sleep_that_counts_follows_the_server():
    assert idle.gone_after_ms(120) == 324_000
    assert "ran > 324000;" in idle.script(20)
    assert "ran > 192000;" in idle.script(20, keep_seconds=60)


def test_paused_carries_on_when_it_is_looked_at_again():
    assert "if (!document.hidden) go();" in idle.paused_html("/")


def test_a_browser_that_left_early_is_not_logged_as_an_error():
    import logging
    from nutrition.core import asyncio_quiet

    def record(error: Exception) -> logging.LogRecord:
        try:
            raise error
        except Exception:
            import sys
            return logging.LogRecord("uvicorn.error", logging.ERROR, __file__, 1,
                                     "Exception in ASGI application\n", (), sys.exc_info())

    keep = asyncio_quiet._client_left.filter
    assert not keep(record(RuntimeError("No response returned.")))
    assert keep(record(RuntimeError("something else")))        # real errors stay
    assert keep(record(ValueError("No response returned.")))
    assert keep(logging.LogRecord("uvicorn.error", logging.INFO, __file__, 1,
                                  "started", (), None))
