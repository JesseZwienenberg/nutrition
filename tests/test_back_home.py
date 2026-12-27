"""The back gesture on a phone (theme.BACK_HOME_SCRIPT): on a page with no page
of the app before it, back goes Home instead of closing the app. Before the
first tap through a CloseWatcher, which the page keeps reachable (nudge: focus
through a hidden frame and back, and a title changed for a moment), from the
first tap on through Home put into the history under the page. Each such page
keeps a log in localStorage, shown under Settings > Diagnostics (backlog.py).
The script runs with node against a fake browser; skipped where node is not
installed."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from nicegui.testing import User

from nutrition import backlog
from nutrition.core import idle, theme

NODE = shutil.which("node")
CODE = re.search(r"<script>(.*)</script>", theme.BACK_HOME_SCRIPT, re.S).group(1)
needs_node = pytest.mark.skipif(not NODE, reason="node is not installed")
CHROME = ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/143.0.0.0 Mobile Safari/537.36")
ZW = chr(0x200B)   # zero-width space: the title poke

# A fake browser around the script. ``s.steps`` is what happens after the
# script ran: "ready" (DOMContentLoaded), "body" (the body arrives, then
# DOMContentLoaded: the script ran in the head before it), "load", "wait:<ms>"
# (the clock moves on and timers run), "back" (the gesture: the newest live
# CloseWatcher gets it, if any), "tap" / "tap-without-activation" (a
# pointerup), "esc" (an Escape keydown), "popstate:<json>", "hide" / "show"
# (visibilitychange), "pagehide". It prints what happened.
FAKE = r"""
const s = SETUP;
const out = [], titles = [], watchers = [], timers = [];
let now = 1765700000000, active = false;
Date.now = () => now;
globalThis.setTimeout = (fn, ms) => { const t = {at: now + (ms || 0), fn}; timers.push(t); return t; };
globalThis.clearTimeout = (t) => { const i = timers.indexOf(t); if (i >= 0) timers.splice(i, 1); };
function wait(ms) {
  const end = now + ms;
  for (;;) {
    timers.sort((a, b) => a.at - b.at);
    if (!timers.length || timers[0].at > end) break;
    const t = timers.shift(); now = t.at; t.fn();
  }
  now = end;
}
const listeners = {};
const on = (where) => (t, f) => { (listeners[where + t] = listeners[where + t] || []).push(f); };
const off = (where) => (t, f) => {
  listeners[where + t] = (listeners[where + t] || []).filter((g) => g !== f);
};
const fire = (where, t, e) => (listeners[where + t] || []).slice().forEach((f) => f(e || {type: t}));
function makeDoc(kind) {
  const d = {kind, children: [], hidden: false};
  d.createElement = (tag) => ({
    tagName: tag.toUpperCase(), style: {}, tabIndex: 0, attrs: {}, parent: null,
    setAttribute(k, v) { this.attrs[k] = v; },
    focus(options) {
      if (!this.parent || this.tabIndex !== -1 || !(options && options.preventScroll)) return;
      d.activeElement = this;
      out.push(['focus', kind]);
    },
  });
  d.body = d.createElement('body');
  d.body.parent = d;
  d.body.appendChild = (el) => {
    el.parent = d.body; d.children.push(el);
    if (el.tagName === 'IFRAME') el.contentDocument = makeDoc('frame');
  };
  d.body.removeChild = (el) => {
    el.parent = null; d.children.splice(d.children.indexOf(el), 1);
    if (d.activeElement === el) d.activeElement = d.body;
  };
  d.documentElement = {};
  d.activeElement = d.body;
  return d;
}
const doc = makeDoc('page');
const body0 = doc.body;
if (!s.body) { doc.body = null; doc.activeElement = null; }
if (s.focusedElement) doc.activeElement = Object.assign(doc.createElement('textarea'), {parent: body0});
let title = 'Nutrition';
Object.defineProperty(doc, 'title', {
  get: () => title, set: (v) => { if (v !== title) { title = v; titles.push(v); } },
});
doc.hasFocus = () => s.hasFocus;
doc.addEventListener = on('document ');
globalThis.document = doc;
globalThis.window = globalThis;
globalThis.addEventListener = on('');
globalThis.removeEventListener = off('');
const store = {};
if (s.log !== null) store['ph-back-log'] = s.log;
globalThis.localStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
};
const origin = 'https://nutrition.example';
globalThis.location = {
  pathname: s.path, search: s.search, hash: '',
  replace: (url) => out.push(['replace', url]),
  reload: () => out.push(['reload']),
};
globalThis.history = {
  length: s.historyLength,
  replaceState: (state, _, url) => out.push(['replaceState', state, url]),
  pushState: (state, _, url) => out.push(['pushState', state, url]),
};
if (s.navigationApi) {
  const entries = s.before.concat([s.path]).map((p, i) => ({index: i, url: origin + p}));
  globalThis.navigation = {entries: () => entries, currentEntry: entries[entries.length - 1],
                           canGoBack: entries.length > 1};
}
globalThis.matchMedia = (q) => ({matches: (q === '(pointer: coarse)' && s.touch)
                                         || (q === '(display-mode: standalone)' && s.standalone)});
Object.defineProperty(globalThis, 'navigator', {
  value: {userAgent: s.ua, userActivation: {get isActive() { return active; }}},
  configurable: true, writable: true,
});
if (s.closeWatcher) globalThis.CloseWatcher = class {
  constructor() { this.live = true; watchers.push(this); out.push(['watcher']); }
  destroy() { this.live = false; out.push(['destroy']); }
};
CODE
for (const step of s.steps) {
  if (step === 'ready') fire('document ', 'DOMContentLoaded');
  else if (step === 'body') {
    doc.body = body0; doc.activeElement = body0;
    fire('document ', 'DOMContentLoaded');
  } else if (step === 'load') fire('', 'load');
  else if (step.startsWith('wait:')) wait(Number(step.slice(5)));
  else if (step === 'back') {
    const w = watchers.filter((x) => x.live).pop();
    if (w) { w.live = false; w.onclose(); } else out.push(['back leaves the app']);
  } else if (step.startsWith('tap')) {
    active = step === 'tap';
    fire('', 'pointerup', {type: 'pointerup'});
  } else if (step === 'esc') {
    active = true;
    fire('', 'keydown', {type: 'keydown', key: 'Escape'});
  } else if (step.startsWith('popstate:')) {
    fire('', 'popstate', {state: JSON.parse(step.slice(9))});
  } else if (step === 'hide' || step === 'show') {
    doc.hidden = step === 'hide';
    fire('document ', 'visibilitychange');
  } else if (step === 'pagehide') fire('', 'pagehide');
}
console.log(JSON.stringify({out, titles, title, left: doc.children.length,
                            active: doc.activeElement === body0 ? 'body' : 'other',
                            log: store['ph-back-log'] || null}));
"""


def _run(path: str = "/today", *steps: str, touch: bool = True, before: list | None = None,
         close_watcher: bool = True, navigation_api: bool = True,
         history_length: int | None = None, body: bool = True,
         focused_element: bool = False, has_focus: bool = False, search: str = "",
         standalone: bool = True, ua: str = CHROME, log: str | None = None) -> dict:
    """Load a page with the script, do ``steps``, return what happened."""
    before = before or []
    setup = {"path": path, "search": search, "touch": touch, "before": before,
             "closeWatcher": close_watcher, "navigationApi": navigation_api,
             "historyLength": history_length or len(before) + 1, "body": body,
             "focusedElement": focused_element, "hasFocus": has_focus,
             "standalone": standalone, "ua": ua, "log": log, "steps": list(steps)}
    script = FAKE.replace("SETUP", json.dumps(setup)).replace("CODE", CODE)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def _actions(result: dict) -> list:
    """What the page did, without its focus moves."""
    return [a for a in result["out"] if a[0] != "focus"]


def _records(result: dict) -> list[dict]:
    return json.loads(result["log"]) if result["log"] else []


def _notes(result: dict) -> list[str]:
    records = _records(result)
    return [what for _, what in records[-1]["ev"]] if records else []


HOME_UNDERNEATH = [["destroy"], ["replaceState", {"phHome": 1}, "/"],
                   ["pushState", None, "/today"]]


@needs_node
@pytest.mark.parametrize("path", ["/today", "/weight", "/food/12", "/paused"])
def test_back_before_any_tap_goes_home_through_the_close_watcher(path):
    result = _run(path, "ready", "back")
    assert _actions(result) == [["watcher"], ["replace", "/"]]
    assert _notes(result)[-1] == "back reached the page: to Home"


@needs_node
def test_the_nudge_moves_focus_into_a_hidden_frame_and_back():
    # Chrome notes the focused frame twice and flips the page's close-watcher
    # status off and on; the title changes for a moment so it re-checks
    result = _run("/today", "ready", "wait:100")
    assert [a for a in result["out"] if a[0] == "focus"] == [["focus", "frame"],
                                                             ["focus", "page"]]
    assert result["left"] == 0 and result["active"] == "body"
    assert result["titles"] == ["Nutrition" + ZW, "Nutrition"]
    assert _notes(result) == ["waiting for back", "page ready: focus no -> no"]


@needs_node
def test_it_nudges_when_ready_loaded_after_1_3_and_6_seconds_and_when_shown():
    result = _run("/today", "ready", "load", "wait:7000", "hide", "show", "wait:100",
                  has_focus=True)
    assert [n.split(":")[0] for n in _notes(result)] == [
        "waiting for back", "page ready", "page loaded", "after 1 s", "after 3 s",
        "after 6 s", "hidden", "shown again", "shown again"]
    assert _notes(result)[1] == "page ready: focus yes -> yes"
    assert sum(a == ["focus", "frame"] for a in result["out"]) == 6
    assert result["title"] == "Nutrition"      # pokes close together leave no mark


@needs_node
def test_without_a_body_yet_it_waits_for_one():
    # the script is in the head
    assert _run("/today", body=False)["out"] == [["watcher"]]
    assert [a[1] for a in _run("/today", "body", body=False)["out"] if a[0] == "focus"] == [
        "frame", "page"]


@needs_node
def test_focus_somewhere_else_stays_there():
    result = _run("/today", "ready", "wait:100", focused_element=True)
    assert [a for a in result["out"] if a[0] == "focus"] == []
    assert result["titles"] == ["Nutrition" + ZW, "Nutrition"]
    assert _notes(result)[-1] == "page ready: focus no, left on a textarea"


@needs_node
def test_the_first_tap_puts_home_under_the_page_and_ends_the_nudges():
    result = _run("/today", "tap", "wait:7000")
    assert _actions(result) == [["watcher"]] + HOME_UNDERNEATH
    assert [a for a in result["out"] if a[0] == "focus"] == []
    assert _notes(result) == ["waiting for back",
                              "tapped: Home is now under this page in the history"]


@needs_node
def test_after_that_back_is_the_history_and_lands_on_home():
    # popstate to the entry under the page: its address is / already, so reload
    result = _run("/today", "tap", "back", 'popstate:{"phHome": 1}', "hide")
    assert _actions(result) == ([["watcher"]] + HOME_UNDERNEATH
                                + [["back leaves the app"], ["reload"]])
    # (the fake has no history, so "back leaves the app" here only means that no
    # CloseWatcher took it: the browser's own back goes to the entry)
    assert _notes(result)[-1] == "back: to Home through the history"   # no "hidden"


@needs_node
def test_only_the_first_tap_counts():
    assert _actions(_run("/today", "tap", "tap")) == [["watcher"]] + HOME_UNDERNEATH


@needs_node
def test_a_pointerup_without_activation_is_not_a_tap():
    # Chrome would skip an entry added then; wait for a real one
    assert _actions(_run("/today", "tap-without-activation")) == [["watcher"]]
    assert _actions(_run("/today", "tap-without-activation", "tap")) == (
        [["watcher"]] + HOME_UNDERNEATH)


@needs_node
def test_esc_is_not_a_tap():
    # on a computer-like keyboard it is the close request itself
    assert _actions(_run("/today", "esc", "back")) == [["watcher"], ["replace", "/"]]


@needs_node
def test_another_popstate_is_left_alone():
    assert _actions(_run("/today", "tap", "popstate:null")) == [["watcher"]] + HOME_UNDERNEATH


@needs_node
def test_home_is_left_alone_and_logged():
    result = _run("/", "ready", "tap", "back")
    assert result["out"] == [["back leaves the app"]]
    assert _notes(result) == ["Home: back closes the app here"]


@needs_node
def test_a_page_with_a_page_before_it_keeps_the_usual_back_and_no_log():
    # also the page itself again, once Home is under it
    result = _run("/library", "ready", "tap", "back", before=["/"], log=None)
    assert result["out"] == [["back leaves the app"]]
    assert result["log"] is None


@needs_node
def test_the_google_sign_in_before_the_page_is_no_page_before():
    # Chrome's back skips the sign-in's redirects; so this is still a first page
    result = _run("/today", "back", before=["/_gcp_gatekeeper/authenticate"])
    assert _actions(result) == [["watcher"], ["replace", "/"]]
    assert _records(result)[-1]["history"] == "2, before it: /_gcp_gatekeeper/authenticate"
    assert _run("/today", "back", before=["/_gcp_gatekeeper/authenticate", "/"])["out"] == [
        ["back leaves the app"]]


@needs_node
def test_a_computer_is_left_alone():
    # there Esc would reach the CloseWatcher, and Esc closes dialogs
    result = _run("/today", "ready", "tap", "back", touch=False)
    assert result["out"] == [["back leaves the app"]]
    assert result["log"] is None


@needs_node
def test_without_close_watchers_the_tap_still_puts_home_underneath():
    result = _run("/today", "ready", "tap", close_watcher=False)
    assert result["out"] == HOME_UNDERNEATH[1:]
    assert _notes(result)[0] == ("no CloseWatcher in this browser: back goes Home "
                                 "only after a tap")


@needs_node
def test_without_the_navigation_api_the_history_length_decides():
    assert _actions(_run("/today", navigation_api=False, history_length=1)) == [["watcher"]]
    assert _run("/today", "tap", navigation_api=False, history_length=3)["out"] == []


@needs_node
def test_the_log_says_where_and_how_and_keeps_the_last_8():
    old = [{"id": f"old{i}", "at": "13 Dec", "page": "/", "ev": []} for i in range(8)]
    result = _run("/today", "ready", "pagehide", "hide", search="?ask=1",
                  log=json.dumps(old))
    records = _records(result)
    assert [r["id"] for r in records[:7]] == [f"old{i}" for i in range(1, 8)]
    new = records[-1]
    assert (new["page"], new["how"], new["history"]) == ("/today?ask=1", "app, Chrome 143", "1")
    # one record, kept up to date; nothing about hiding once the page was left
    assert [what for _, what in new["ev"]] == [
        "waiting for back", "page ready: focus no -> no", "page left"]
    assert _run("/today", standalone=False, ua="SamsungBrowser/28.0 Chrome/130")[
        "log"].count("browser, Samsung") == 1


@needs_node
def test_a_page_left_open_keeps_30_lines_at_most():
    # every switch away and back adds two; the quick page's queue shares the
    # storage, so the log must stay small
    result = _run("/today", "tap", *["hide", "show"] * 60)
    lines = [what for _, what in _records(result)[-1]["ev"]]
    assert len(lines) == 31
    assert lines[-1] == "later lines not kept"
    assert lines[:2] == ["waiting for back",
                         "tapped: Home is now under this page in the history"]


@needs_node
def test_the_whole_log_stays_under_16000_characters():
    big = [{"id": f"old{i}", "at": "13 Dec", "page": "/today",
            "ev": [[n, "hidden: the app closed or went to the background"]
                   for n in range(200)]} for i in range(8)]
    result = _run("/today", "ready", log=json.dumps(big))
    assert len(result["log"]) <= 16000
    records = _records(result)
    assert records[-1]["page"] == "/today" and records[-1]["ev"][0][1] == "waiting for back"
    assert [r["id"] for r in records[:-1]] == [f"old{i}" for i in range(8 - len(records) + 1, 8)]


@needs_node
def test_a_long_address_is_cut():
    record = _records(_run("/today", search="?ask=" + "x" * 500))[-1]
    assert len(record["page"]) == 120 and record["page"].endswith("...")


@needs_node
def test_a_broken_log_is_started_again():
    assert len(_records(_run("/today", log="{not json"))) == 1


@needs_node
def test_settings_can_read_the_log():
    text = backlog.as_text(_run("/today", "ready", "wait:1500", "back")["log"])
    assert text.splitlines()[1:] == [
        "  history: 1",
        "  0.0 s  waiting for back",
        "  0.0 s  page ready: focus no -> no",
        "  1.0 s  after 1 s: focus no -> no",
        "  1.5 s  back reached the page: to Home"]
    assert " · /today · app, Chrome 143" in text.splitlines()[0]


def test_the_log_as_text():
    assert backlog.as_text(None) == ""
    assert backlog.as_text("") == ""
    assert backlog.as_text("{not json") == ""
    assert backlog.as_text('{"a": 1}') == ""
    raw = json.dumps([
        {"at": "13 Dec, 09:00:00", "page": "/today", "how": "app, Chrome 143",
         "history": "1", "ev": [[12, "waiting for back"], [2350, "hidden"], "junk"]},
        {"at": "14 Dec, 10:00:00", "page": "/", "ev": [[5, "Home"]]},
        "junk"])
    assert backlog.as_text(raw) == (
        "14 Dec, 10:00:00 · /\n"
        "  0.0 s  Home\n\n"
        "13 Dec, 09:00:00 · /today · app, Chrome 143\n"
        "  history: 1\n"
        "  0.0 s  waiting for back\n"
        "  2.4 s  hidden")


def test_the_script_writes_where_settings_reads():
    assert f"'{backlog.LOG_KEY}'" in theme.BACK_HOME_SCRIPT


async def test_every_page_and_the_idle_page_have_it(db, user: User):
    await user.open("/settings")
    for url in ("/", "/today", "/library", "/settings"):
        page = (await user.http_client.get(url)).text
        assert page.count(theme.BACK_HOME_SCRIPT) == 1, url
    assert idle.paused_html("/today").count(theme.BACK_HOME_SCRIPT) == 1


async def test_settings_shows_and_copies_the_log(db, user: User):
    raw = json.dumps([{"at": "14 Dec, 16:30:00", "page": "/today", "how": "app, Chrome 143",
                       "history": "1", "ev": [[20, "waiting for back"],
                                              [2400, "hidden: the app closed"]]}])
    answers = {"log": raw}
    user.javascript_rules[re.compile(r".*localStorage\.getItem\('ph-back-log'\)")] = (
        lambda _: answers["log"])
    await user.open("/settings/diagnostics")
    await user.should_not_see(marker="copy-back-log")
    user.find(marker="show-back-log").click()
    await user.should_see("2.4 s  hidden: the app closed")
    await user.should_see(marker="copy-back-log")
    answers["log"] = None
    user.find(marker="show-back-log").click()
    await user.should_see("Nothing yet. Open the app on your phone and press back.")
    await user.should_not_see(marker="copy-back-log")
