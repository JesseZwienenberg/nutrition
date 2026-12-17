"""The chat's question box: Enter sends on a computer, is a new line on a phone.
Runs the key handler with node; skipped where node is not installed. Sending
stops the microphone first, if it still listens."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from nutrition.pages.ask import _ENTER_SENDS, _TAP_SENDS

NODE = shutil.which("node")


def _press(touch, composing: bool = False) -> dict:
    script = f"""
let sent = 0, prevented = false, listening = true;
globalThis.window = {{phVoiceOff: () => {{ listening = false; }}}};
const answers = {json.dumps(touch if isinstance(touch, dict) else None)};
const matchMedia = (q) => ({{matches: answers ? Boolean(answers[q]) : {json.dumps(bool(touch))}}});
const emit = () => {{ if (listening) throw new Error('still listening'); sent += 1; }};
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


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_enter_is_a_new_line_on_a_samsung_phone_that_says_it_can_hover():
    # Samsung Internet: the touch screen is "coarse", yet "hover" is true too
    samsung = {"(pointer: coarse)": True, "(hover: none)": False,
               "(hover: none) and (pointer: coarse)": False}
    assert _press(touch=samsung) == {"sent": 0, "prevented": False}
    laptop = {"(pointer: coarse)": False, "(hover: none)": False}
    assert _press(touch=laptop) == {"sent": 1, "prevented": True}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_tap_on_send_stops_the_microphone_first():
    """Also on a page without a microphone (no speech recognition there)."""
    script = f"""
const log = [], emit = () => log.push('sent');
globalThis.window = {{phVoiceOff: () => log.push('microphone off')}};
({_TAP_SENDS})();
globalThis.window = {{}};
({_TAP_SENDS})();
console.log(JSON.stringify(log));
"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == ["microphone off", "sent", "sent"]
