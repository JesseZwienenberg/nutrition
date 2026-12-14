"""The back gesture on a phone (theme.BACK_HOME_SCRIPT): on a page with no page
of the app before it, back goes Home instead of closing the app. Before the
first tap through a CloseWatcher (for which the page takes focus), from the
first tap on through Home put into the history under the page. The script runs with node against a fake
browser; skipped where node is not installed."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest
from nicegui.testing import User

from nutrition.core import idle, theme

NODE = shutil.which("node")
CODE = re.search(r"<script>(.*)</script>", theme.BACK_HOME_SCRIPT, re.S).group(1)
needs_node = pytest.mark.skipif(not NODE, reason="node is not installed")

# A fake browser around the script. ``s.steps`` is what happens after the page
# loaded: "back" (the gesture: the newest CloseWatcher gets it, if one is
# active), "tap" / "tap-without-activation" (a pointerup), "esc" (an Escape
# keydown), "popstate:<json>", "body" (the page's body arrives, for a script
# that ran in the head before it) and "load".
FAKE = """
const s = SETUP;
const log = [];
const listeners = {};
const watchers = [];
let active = false;
globalThis.window = globalThis;
globalThis.addEventListener = (t, f) => { (listeners[t] = listeners[t] || []).push(f); };
globalThis.removeEventListener = (t, f) => {
  listeners[t] = (listeners[t] || []).filter((g) => g !== f);
};
const fire = (t, e) => (listeners[t] || []).slice().forEach((f) => f(e || {type: t}));
globalThis.location = {
  pathname: s.path, search: '', hash: '',
  replace: (url) => log.push(['replace', url]),
  reload: () => log.push(['reload']),
};
globalThis.history = {
  length: s.historyLength,
  replaceState: (state, _, url) => log.push(['replaceState', state, url]),
  pushState: (state, _, url) => log.push(['pushState', state, url]),
};
globalThis.matchMedia = (q) => ({matches: s.touch && q === '(pointer: coarse)'});
// the page's own focus: an element made for it, focused and taken out again
const body0 = {
  appendChild: (el) => { el.inPage = true; },
  removeChild: (el) => { el.inPage = false; if (doc.activeElement === el) doc.activeElement = body; },
};
const body = s.body ? body0 : null;
const doc = globalThis.document = {
  body: body, documentElement: {}, activeElement: s.focusedElement ? {} : body,
  createElement: (tag) => ({tag: tag, style: {}, focus(options) {
    if (!this.inPage || this.tabIndex !== -1 || !options.preventScroll) return;
    doc.activeElement = this;
    log.push(['focus']);
  }}),
  addEventListener: (t, f) => { (listeners['document ' + t] = listeners['document ' + t] || []).push(f); },
};
Object.defineProperty(globalThis, 'navigator', {
  value: {userActivation: {get isActive() { return active; }}},
  configurable: true, writable: true,
});
if (s.navigationApi) globalThis.navigation = {canGoBack: s.pageBefore};
if (s.closeWatcher) globalThis.CloseWatcher = class {
  constructor() { this.live = true; watchers.push(this); log.push(['watcher']); }
  destroy() { this.live = false; log.push(['destroy']); }
};
CODE
for (const step of s.steps) {
  if (step === 'back') {
    const w = watchers.filter((x) => x.live).pop();
    if (w) { w.live = false; w.onclose(); } else log.push(['back leaves the app']);
  } else if (step.startsWith('tap')) {
    active = step === 'tap';
    fire('pointerup', {type: 'pointerup'});
  } else if (step === 'esc') {
    active = true;
    fire('keydown', {type: 'keydown', key: 'Escape'});
  } else if (step === 'body') {
    doc.body = doc.activeElement = body0;
    fire('document DOMContentLoaded');
  } else if (step === 'load') {
    fire('load'); fire('pageshow');
  } else if (step.startsWith('popstate:')) {
    fire('popstate', {state: JSON.parse(step.slice(9))});
  }
}
console.log(JSON.stringify(log));
"""


def _run(path: str = "/today", *steps: str, touch: bool = True, page_before: bool = False,
         close_watcher: bool = True, navigation_api: bool = True,
         history_length: int | None = None, body: bool = True,
         focused_element: bool = False) -> list:
    """Load a page with the script, do ``steps``, return what happened."""
    setup = {"path": path, "touch": touch, "pageBefore": page_before,
             "closeWatcher": close_watcher, "navigationApi": navigation_api,
             "historyLength": history_length or (2 if page_before else 1),
             "body": body, "focusedElement": focused_element, "steps": list(steps)}
    script = FAKE.replace("SETUP", json.dumps(setup)).replace("CODE", CODE)
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


SET_UP = [["watcher"], ["focus"]]
HOME_UNDERNEATH = [["destroy"], ["replaceState", {"phHome": 1}, "/"],
                   ["pushState", None, "/today"]]


@needs_node
@pytest.mark.parametrize("path", ["/today", "/weight", "/food/12", "/paused"])
def test_back_before_any_tap_goes_home_through_the_close_watcher(path):
    assert _run(path, "back") == SET_UP + [["replace", "/"]]


@needs_node
def test_the_page_takes_focus_once_so_that_chrome_hands_it_back():
    # Chrome gives back to the close watcher of the focused frame only, and a
    # page that was just opened is not that until something in it has focus
    assert _run("/today", "load", "back") == SET_UP + [["replace", "/"]]
    # the script is in the head: no body yet, so as soon as there is one
    assert _run("/today", body=False) == [["watcher"]]
    assert _run("/today", "body", "load", body=False) == SET_UP
    # something has focus already (an autofocus): leave it there
    assert _run("/today", "load", focused_element=True) == [["watcher"]]
    # and not once the tap has put Home in the history
    assert _run("/today", "tap", "body", body=False) == [["watcher"]] + HOME_UNDERNEATH


@needs_node
def test_the_first_tap_puts_home_under_the_page():
    assert _run("/today", "tap") == SET_UP + HOME_UNDERNEATH


@needs_node
def test_after_that_back_is_the_history_and_lands_on_home():
    # popstate to the entry under the page: its address is / already, so reload
    assert _run("/today", "tap", "back", 'popstate:{"phHome": 1}') == (
        SET_UP + HOME_UNDERNEATH + [["back leaves the app"], ["reload"]])
    # (the fake has no history, so "back leaves the app" here only means that no
    # CloseWatcher took it: the browser's own back goes to the entry)


@needs_node
def test_only_the_first_tap_counts():
    assert _run("/today", "tap", "tap") == SET_UP + HOME_UNDERNEATH


@needs_node
def test_a_pointerup_without_activation_is_not_a_tap():
    # Chrome would skip an entry added then; wait for a real one
    assert _run("/today", "tap-without-activation") == SET_UP
    assert _run("/today", "tap-without-activation", "tap") == SET_UP + HOME_UNDERNEATH


@needs_node
def test_esc_is_not_a_tap():
    # on a computer-like keyboard it is the close request itself
    assert _run("/today", "esc", "back") == SET_UP + [["replace", "/"]]


@needs_node
def test_another_popstate_is_left_alone():
    assert _run("/today", "tap", "popstate:null") == SET_UP + HOME_UNDERNEATH


@needs_node
def test_home_is_left_alone():
    assert _run("/", "tap", "back") == [["back leaves the app"]]


@needs_node
def test_a_page_with_a_page_before_it_keeps_the_usual_back():
    # also the page itself again, once Home is under it
    assert _run("/library", "tap", "back", page_before=True) == [["back leaves the app"]]


@needs_node
def test_a_computer_is_left_alone():
    # there Esc would reach the CloseWatcher, and Esc closes dialogs
    assert _run("/today", "tap", "back", touch=False) == [["back leaves the app"]]


@needs_node
def test_without_close_watchers_the_tap_still_puts_home_underneath():
    assert _run("/today", "tap", close_watcher=False) == HOME_UNDERNEATH[1:]


@needs_node
def test_without_the_navigation_api_the_history_length_decides():
    assert _run("/today", navigation_api=False, history_length=1) == SET_UP
    assert _run("/today", "tap", navigation_api=False, history_length=3) == []


async def test_every_page_and_the_idle_page_have_it(db, user: User):
    await user.open("/settings")
    for url in ("/", "/today", "/library", "/settings"):
        page = (await user.http_client.get(url)).text
        assert page.count(theme.BACK_HOME_SCRIPT) == 1, url
    assert idle.paused_html("/today").count(theme.BACK_HOME_SCRIPT) == 1
