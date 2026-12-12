"""The back gesture on a phone (theme.BACK_HOME_SCRIPT): on a page with no page
of the app before it, back goes Home instead of closing the app. The script
runs with node against a fake browser; skipped where node is not installed."""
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


def _open(path: str = "/today", *, touch: bool = True, page_before: bool = False,
          close_watcher: bool = True, navigation_api: bool = True,
          history_length: int | None = None) -> dict:
    """Load a page with the script, then do the back gesture: it goes to the
    newest CloseWatcher, if the script made one. Returns how many it made and
    where the page went (``replaced``: location.replace)."""
    setup = {"path": path, "touch": touch, "pageBefore": page_before,
             "closeWatcher": close_watcher, "navigationApi": navigation_api,
             "historyLength": history_length or (2 if page_before else 1)}
    script = f"""
const s = {json.dumps(setup)};
const watchers = [];
let replaced = null;
globalThis.window = globalThis;
globalThis.location = {{pathname: s.path, replace: (url) => {{ replaced = url; }}}};
globalThis.history = {{length: s.historyLength}};
globalThis.matchMedia = (q) => ({{matches: s.touch && q === '(pointer: coarse)'}});
if (s.navigationApi) globalThis.navigation = {{canGoBack: s.pageBefore}};
if (s.closeWatcher) globalThis.CloseWatcher = class {{ constructor() {{ watchers.push(this); }} }};
{CODE}
if (watchers.length) watchers[watchers.length - 1].onclose();
console.log(JSON.stringify({{watchers: watchers.length, replaced}}));
"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


NOTHING = {"watchers": 0, "replaced": None}


@needs_node
@pytest.mark.parametrize("path", ["/today", "/weight", "/food/12", "/paused"])
def test_back_on_the_first_page_goes_home(path):
    assert _open(path) == {"watchers": 1, "replaced": "/"}


@needs_node
def test_back_on_home_still_closes_the_app():
    assert _open("/") == NOTHING


@needs_node
def test_a_page_with_a_page_before_it_keeps_the_usual_back():
    assert _open("/library", page_before=True) == NOTHING


@needs_node
def test_a_computer_is_left_alone():
    # there Esc would trigger it too, and Esc closes dialogs
    assert _open("/today", touch=False) == NOTHING


@needs_node
def test_a_browser_without_close_watchers_is_left_alone():
    assert _open("/today", close_watcher=False) == NOTHING


@needs_node
def test_without_the_navigation_api_the_history_length_decides():
    assert _open("/today", navigation_api=False, history_length=1) == {
        "watchers": 1, "replaced": "/"}
    assert _open("/today", navigation_api=False, history_length=3) == NOTHING


async def test_every_page_and_the_idle_page_have_it(db, user: User):
    await user.open("/settings")
    for url in ("/", "/today", "/library", "/settings"):
        page = (await user.http_client.get(url)).text
        assert page.count(theme.BACK_HOME_SCRIPT) == 1, url
    assert idle.paused_html("/today").count(theme.BACK_HOME_SCRIPT) == 1
