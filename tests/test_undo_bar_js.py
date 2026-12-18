"""The undo bar's click in the browser (ui.undo_bar): a click on the message
closes it, a click on its Undo button is left to the button, because it
bubbles up to the bar as well. Runs the script with node; skipped where node
is not installed."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from nutrition.ui import _UNDO_BAR_CLICK

NODE = shutil.which("node")


def _click(on_undo_button: bool) -> dict:
    script = f"""
let sent = 0;
const bar = {{style: {{}}}};
const emit = () => {{ sent += 1; }};
const handler = {_UNDO_BAR_CLICK};
const target = {{closest: (sel) => {json.dumps(on_undo_button)} && sel === '.ph-undo-btn' ? {{}} : null}};
handler({{target, currentTarget: bar}});
console.log(JSON.stringify({{sent, display: bar.style.display || ''}}));
"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_click_on_the_message_hides_the_bar_and_tells_the_server():
    assert _click(on_undo_button=False) == {"sent": 1, "display": "none"}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_click_on_undo_is_left_to_the_button():
    assert _click(on_undo_button=True) == {"sent": 0, "display": ""}
