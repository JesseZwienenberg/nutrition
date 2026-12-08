"""The chat's microphone: it keeps listening until it has heard nothing new for
VOICE_QUIET_SECONDS, or until it is tapped again. Runs the page script with
node, a fake speech recognition and a fake clock; skipped where node is not
installed."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from nutrition.pages.ask import VOICE_FIRST_WORD_SECONDS, VOICE_QUIET_SECONDS, _VOICE_JS

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")

# A fake browser: one microphone, a question box, a speech recognition that the
# test drives by hand, and setTimeout on a clock that only moves with tick().
_HARNESS = """
const sent = [], errors = [], sessions = [];
let clock = 0, timers = [];
globalThis.setTimeout = (fn, ms) => { const t = {fn, at: clock + ms}; timers.push(t); return t; };
globalThis.clearTimeout = (t) => { timers = timers.filter(x => x !== t); };
const tick = (ms) => {
  const until = clock + ms;
  for (;;) {
    const due = timers.filter(t => t.at <= until).sort((a, b) => a.at - b.at)[0];
    if (!due) break;
    timers = timers.filter(t => t !== due); clock = due.at; due.fn();
  }
  clock = until;
};
const el = () => ({ classList: { toggle() {}, add() {} }, setAttribute() {},
                    querySelector() { return null; }, textContent: '' });
const textarea = { placeholder: 'Ask…', dataset: {} };
const elements = { 1: el(), 2: el(), 3: { querySelector: () => textarea } };
globalThis.getHtmlElement = (id) => elements[id];
globalThis.document = { documentElement: el() };
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.emitEvent = (name, args) => (name === 'ph_voice_text' ? sent : errors).push(args);
class FakeRec {
  constructor() { this.results = []; this.running = false; this.stuck = false;
                  this.aborted = false; sessions.push(this); }
  start() { this.running = true; }
  stop() { if (!this.stuck) this.end(); }            // a stuck Chrome never ends
  abort() { this.aborted = true; this.stuck = false; this.end(); }
  say(text, final = true) {
    this.results.push(Object.assign([{transcript: text}], {isFinal: final}));
    this.onresult({results: this.results});
  }
  end() { if (this.running) { this.running = false; this.onend(); } }
}
globalThis.window = { webkitSpeechRecognition: FakeRec };
const last = () => sessions[sessions.length - 1];
"""


def _run(steps: str) -> dict:
    script = (_HARNESS
              + _VOICE_JS % {"mic": 1, "lang": 2, "box": 3,
                             "quiet_ms": VOICE_QUIET_SECONDS * 1000,
                             "first_ms": VOICE_FIRST_WORD_SECONDS * 1000}
              + steps
              + "\nconsole.log(JSON.stringify({sent, errors, sessions: sessions.length,"
                " listening: last() ? last().running : false}));")
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_a_pause_shorter_than_the_quiet_time_does_not_stop_it():
    result = _run("""
window.phVoice();
last().say('ik heb');
tick(3500);
last().say(' een appel gegeten');
tick(3500);
""")
    assert result["sent"] == []
    assert result["listening"] is True


def test_it_stops_and_sends_after_four_quiet_seconds():
    assert VOICE_QUIET_SECONDS == 4
    result = _run("""
window.phVoice();
last().say('ik heb een appel gegeten');
tick(3900);
const early = sent.length;
tick(200);
if (early !== 0) throw new Error('sent too early');
""")
    assert result["sent"] == [{"text": "ik heb een appel gegeten"}]
    assert result["listening"] is False


def test_when_the_browser_ends_a_session_early_it_listens_on():
    result = _run("""
window.phVoice();
last().say('ik heb een appel');
tick(1000);
last().end();                    // the browser stopped by itself after a pause
tick(1500);
last().say('en een banaan gegeten');
tick(4000);
""")
    assert result["sessions"] == 2
    assert result["sent"] == [{"text": "ik heb een appel en een banaan gegeten"}]


def test_tapping_the_microphone_stops_and_sends_at_once():
    result = _run("""
window.phVoice();
last().say('hoeveel eiwit vandaag');
tick(500);
window.phVoice();
""")
    assert result["sent"] == [{"text": "hoeveel eiwit vandaag"}]
    assert result["listening"] is False


def test_before_the_first_word_it_waits_eight_seconds():
    assert VOICE_FIRST_WORD_SECONDS == 8
    result = _run("""
window.phVoice();
tick(7000);
last().say('hoeveel eiwit vandaag');
tick(4000);
""")
    assert result["sent"] == [{"text": "hoeveel eiwit vandaag"}]


def test_saying_nothing_stops_after_eight_seconds_and_sends_nothing():
    result = _run("""
window.phVoice();
tick(7900);
if (!last().running) throw new Error('stopped too early');
tick(100);
""")
    assert result["sent"] == []
    assert result["listening"] is False


def test_android_repeating_and_correcting_earlier_words_is_not_doubled():
    result = _run("""
window.phVoice();
last().say('ik heb een');
last().say('ik heb een apple');        // the whole utterance again
last().say('ik heb een appel gegeten'); // with a word corrected
tick(4000);
""")
    assert result["sent"] == [{"text": "ik heb een appel gegeten"}]


def test_results_that_follow_each_other_are_joined():
    result = _run("""
window.phVoice();
last().say('hoeveel eiwit');
last().say('zat er in mijn ontbijt');
tick(4000);
""")
    assert result["sent"] == [{"text": "hoeveel eiwit zat er in mijn ontbijt"}]


def test_when_chrome_hangs_after_stop_it_is_aborted_after_three_seconds():
    result = _run("""
window.phVoice();
last().say('hoeveel eiwit');
last().stuck = true;
window.phVoice();                     // tap: stop, but Chrome never ends
tick(2900);
if (sent.length) throw new Error('sent too early');
tick(100);
if (!last().aborted) throw new Error('not aborted');
""")
    assert result["sent"] == [{"text": "hoeveel eiwit"}]
    assert result["listening"] is False


def test_a_repeated_final_result_is_not_doubled():
    result = _run("""
window.phVoice();
last().say('ik heb');
last().say('ik heb een appel');
tick(4000);
""")
    assert result["sent"] == [{"text": "ik heb een appel"}]


def test_an_error_stops_listening_instead_of_starting_again():
    result = _run("""
window.phVoice();
last().say('ik heb');
last().onerror({error: 'network'});
last().end();
""")
    assert result["errors"] == [{"error": "network"}]
    assert result["sessions"] == 1
    assert result["sent"] == [{"text": "ik heb"}]
