"""The chat's question box: Enter sends on a computer, is a new line on a phone.
Runs the key handler with node; skipped where node is not installed."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from nutrition.pages.ask import _ENTER_SENDS

NODE = shutil.which("node")


def _press(touch: bool, composing: bool = False) -> dict:
    script = f"""
let sent = 0, prevented = false;
const matchMedia = (q) => ({{matches: {json.dumps(touch)}}});
const emit = () => {{ sent += 1; }};
const handler = {_ENTER_SENDS};
handler({{isComposing: {json.dumps(composing)}, preventDefault: () => {{ prevented = true; }}}});
console.log(JSON.stringify({{sent, prevented}}));
"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_enter_sends_on_a_computer():
    assert _press(touch=False) == {"sent": 1, "prevented": True}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_enter_is_a_new_line_on_a_phone():
    assert _press(touch=True) == {"sent": 0, "prevented": False}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_enter_while_composing_a_word_does_not_send():
    assert _press(touch=False, composing=True) == {"sent": 0, "prevented": False}
