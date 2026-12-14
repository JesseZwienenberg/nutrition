"""The chat panel stays above the phone's keyboard: the page script that
tells the stylesheet how much the keyboard covers. Runs it with node and a
fake visual viewport; skipped where node is not installed."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from nutrition.core import theme
from nutrition.pages.ask import _KEYBOARD_JS

NODE = shutil.which("node")


def _screen(steps: list[dict], viewport: bool = True) -> list[dict]:
    """Run the script on a 800 px high screen, then change the visible part
    as each step says; returns the two variables after the start and each step."""
    script = f"""
const props = {{}}, handlers = {{}}, seen = [];
const vv = {{height: 800, offsetTop: 0, scale: 1,
  addEventListener: (what, fn) => {{ (handlers[what] = handlers[what] || []).push(fn); }}}};
globalThis.window = {{innerHeight: 800, visualViewport: {json.dumps(viewport)} ? vv : undefined}};
globalThis.document = {{documentElement: {{style: {{setProperty: (k, v) => {{ props[k] = v; }}}}}}}};
const look = () => seen.push({{kb: props['--ph-kb'], vvh: props['--ph-vvh']}});
({_KEYBOARD_JS});
look();
({_KEYBOARD_JS});            // a second run adds no second set of listeners
for (const step of {json.dumps(steps)}) {{
  Object.assign(vv, step);
  for (const fn of handlers.resize || []) fn();
  look();
}}
console.log(JSON.stringify({{seen, listeners: (handlers.resize || []).length}}));
"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    got = json.loads(out.stdout)
    assert got["listeners"] == (1 if viewport else 0)
    return got["seen"]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_panel_moves_up_with_the_keyboard_and_back_down():
    assert _screen([{"height": 450}, {"height": 450, "offsetTop": 100}, {"height": 800}]) == [
        {"kb": "0px", "vvh": "800px"},          # no keyboard
        {"kb": "350px", "vvh": "450px"},        # the keyboard covers 350 px
        {"kb": "250px", "vvh": "450px"},        # the browser also scrolled the page
        {"kb": "0px", "vvh": "800px"}]          # the keyboard is gone


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_pinch_zoom_is_not_taken_for_a_keyboard():
    assert _screen([{"height": 400, "scale": 2}])[-1] == {"kb": "0px", "vvh": "800px"}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_without_a_visual_viewport_nothing_happens():
    assert _screen([], viewport=False) == [{}]          # nothing was set


def test_the_panel_follows_what_the_script_measures():
    assert "bottom:var(--ph-kb, 0px)" in theme._CSS
    assert "calc(var(--ph-vvh, 100dvh) - 8px)" in theme._CSS
    assert "bottom:calc(24px + var(--ph-kb, 0px))" in theme._CSS     # wider screens too
