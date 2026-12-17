"""The chat's microphone: his words come into the question box while he speaks,
and it keeps listening until it has heard nothing new for VOICE_QUIET_SECONDS,
or until it is tapped again. Runs the page script with node, a fake speech
recognition and a fake clock; skipped where node is not installed."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from nutrition.pages.ask import (AFTER_NOG, VOICE_FIRST_WORD_SECONDS, VOICE_QUIET_SECONDS,
                                 _VOICE_JS, _after)

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")

# A fake browser: one microphone, a question box, a speech recognition that the
# test drives by hand, and setTimeout on a clock that only moves with tick().
# The box is as on the real page: its id is on the textarea itself. (It was on
# something around it here, so no test saw that the words never showed.) The app
# only knows what an input event told it: ``app``.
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
let app = '';
const listeners = new Set(), view = { scrollTop: 0, scrollHeight: 300 };
const box = Object.assign(el(), { tagName: 'TEXTAREA', value: '', placeholder: 'Ask…',
  dataset: {}, closest: () => view, addEventListener: (what, fn) => listeners.add(fn),
  dispatchEvent: (e) => { app = box.value; listeners.forEach((fn) => fn(e)); } });
const type = (text) => { box.value = text; box.dispatchEvent(new Event('input')); };
const elements = { 1: el(), 2: el(), 3: box };
globalThis.getHtmlElement = (id) => elements[id];
globalThis.requestAnimationFrame = (fn) => fn();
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
                             "after_nog": json.dumps(AFTER_NOG),
                             "quiet_ms": VOICE_QUIET_SECONDS * 1000,
                             "first_ms": VOICE_FIRST_WORD_SECONDS * 1000}
              + steps
              + "\nconsole.log(JSON.stringify({sent, errors, sessions: sessions.length,"
                " listening: last() ? last().running : false, box: box.value, app,"
                " placeholder: box.placeholder, seen: globalThis.seen}));")
    out = subprocess.run([NODE, "-e", script], capture_output=True, encoding="utf-8",
                         check=True)
    return json.loads(out.stdout)


def _said(text: str, before: str = "") -> list[dict]:
    """What the app is told when he has stopped: his words, and what the box
    held before them."""
    return [{"text": text, "before": before}]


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
    assert result["sent"] == _said("ik heb een appel gegeten")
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
    assert result["sent"] == _said("ik heb een appel en een banaan gegeten")


def test_tapping_the_microphone_stops_and_sends_at_once():
    result = _run("""
window.phVoice();
last().say('hoeveel eiwit vandaag');
tick(500);
window.phVoice();
""")
    assert result["sent"] == _said("hoeveel eiwit vandaag")
    assert result["listening"] is False


def test_before_the_first_word_it_waits_eight_seconds():
    assert VOICE_FIRST_WORD_SECONDS == 8
    result = _run("""
window.phVoice();
tick(7000);
last().say('hoeveel eiwit vandaag');
tick(4000);
""")
    assert result["sent"] == _said("hoeveel eiwit vandaag")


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
    assert result["sent"] == _said("ik heb een appel gegeten")


def test_results_that_follow_each_other_are_joined():
    result = _run("""
window.phVoice();
last().say('hoeveel eiwit');
last().say('zat er in mijn ontbijt');
tick(4000);
""")
    assert result["sent"] == _said("hoeveel eiwit zat er in mijn ontbijt")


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
    assert result["sent"] == _said("hoeveel eiwit")
    assert result["listening"] is False


def test_a_repeated_final_result_is_not_doubled():
    result = _run("""
window.phVoice();
last().say('ik heb');
last().say('ik heb een appel');
tick(4000);
""")
    assert result["sent"] == _said("ik heb een appel")


def test_an_error_stops_listening_instead_of_starting_again():
    result = _run("""
window.phVoice();
last().say('ik heb');
last().onerror({error: 'network'});
last().end();
""")
    assert result["errors"] == [{"error": "network"}]
    assert result["sessions"] == 1
    assert result["sent"] == _said("ik heb")


# --- reading along ---------------------------------------------------------------------
def test_his_words_are_in_the_box_while_he_speaks():
    """Jesse: "Dat terwijl je aan het praten bent, de woorden al in het tekstvak
    komen." And the app knows them too, so he can tap Send at any moment."""
    result = _run("""
window.phVoice();
globalThis.seen = [[box.placeholder, box.value]];
for (const words of ['ik', 'ik heb', 'ik heb een apple', 'ik heb een appel gegeten']) {
  last().say(words); seen.push([app, box.value]);
}
if (view.scrollTop !== 300) throw new Error('the newest words are not in sight');
""")
    assert result["seen"] == [["Listening…", ""], ["ik", "ik"], ["ik heb", "ik heb"],
                              ["ik heb een apple", "ik heb een apple"],
                              ["ik heb een appel gegeten", "ik heb een appel gegeten"]]
    assert result["sent"] == [] and result["listening"] is True


def test_the_words_stay_when_the_browser_ends_a_session_and_when_it_stops():
    result = _run("""
window.phVoice();
last().say('ik heb een appel');
last().end();                    // the browser stopped by itself: a new session
globalThis.seen = [box.value];
last().say('en een banaan'); seen.push(box.value);
tick(4000); seen.push(box.value);
""")
    assert result["seen"] == ["ik heb een appel", "ik heb een appel en een banaan",
                              "ik heb een appel en een banaan"]
    assert result["placeholder"] == "Ask…"                 # no longer "Listening…"


@pytest.mark.parametrize("before", ["", "Gisteren een banaan", "Gisteren een banaan ",
                                    "Lunch:\n", "  "])
def test_they_come_after_what_is_in_the_box(before):
    result = _run(f"""
box.value = {json.dumps(before)};
window.phVoice();
last().say('en een');
last().say('en een appel');
tick(4000);
""")
    assert result["box"] == result["app"] == _after(before, "en een appel")
    assert result["sent"] == _said("en een appel", before)


def test_on_a_computer_a_next_sentence_never_replaces_the_one_before():
    """Chrome there changes the result he is speaking in place, and says so: half
    the words of "een banaan" in "en een appel" is no correction of it."""
    result = _run("""
window.phVoice();
last().say('een banaan');
globalThis.seen = [];
for (const words of [' en', ' en een', ' en een appel']) {
  last().results.length = 1;
  last().say(words, false); seen.push(box.value);
}
last().results[1].isFinal = true;
tick(4000);
""")
    assert result["seen"] == ["een banaan en", "een banaan en een", "een banaan en een appel"]
    assert result["sent"] == _said("een banaan en een appel")


# --- "log banaan", heard as "nog banaan" --------------------------------------------------
@pytest.mark.parametrize("heard, meant", [
    ("nog banaan", "log banaan"),                     # Jesse, 17 December
    ("Nog kwark", "Log kwark"),
    ("nog kwart", "log kwart"),                       # kwark: voice.py puts that right
    ("nog gisteren 2 boterhammen", "log gisteren 2 boterhammen"),
    ("nog liga evergreen en een appel", "log liga evergreen en een appel"),
    ("log banaan", "log banaan"),
    # what he may well say himself stays
    *[(words, words) for words in (
        "nog een banaan", "nog één banaan", "Nog 2 bananen", "nog 150 gram kwark",
        "nog twee bananen", "nog 'n banaan", "nog wat kwark", "nog zo'n reep",
        "nog geen banaan gegeten", "nog trek, wat past er nog", "nog ideeën voor vanavond",
        "nog", "noga", "ik heb nog banaan gegeten", "banaan en nog kwark")],
])
def test_nog_is_log_where_a_sentence_starts(heard, meant):
    result = _run(f"""
window.phVoice();
last().say({json.dumps(heard)});
tick(4000);
""")
    assert result["box"] == result["app"] == meant
    assert result["sent"] == _said(meant)


def test_he_reads_log_while_he_speaks():
    """He may tap Send at any moment, so not only once it has stopped."""
    result = _run("""
window.phVoice();
globalThis.seen = [];
for (const words of ['nog', 'nog banaan', 'nog banaan en nog', 'nog banaan en nog een appel']) {
  last().say(words); seen.push(box.value);
}
last().end();                    // the browser stopped by itself: a new session
last().say('nog kwark'); seen.push(app);
""")
    assert result["seen"] == ["nog", "log banaan", "log banaan en nog",
                              "log banaan en nog een appel",
                              "log banaan en nog een appel nog kwark"]


@pytest.mark.parametrize("before, word", [
    ("Log een appel.", "log"), ("Wat at ik gisteren? ", "log"), ("Lunch\n", "log"),
    ("Gisteren een appel en", "nog"), ("Wijzig Banaan (120 g, entry_id 7): ", "nog")])
def test_after_what_is_in_the_box_only_where_that_is_a_whole_sentence(before, word):
    result = _run(f"""
box.value = {json.dumps(before)};
window.phVoice();
last().say('nog banaan');
tick(4000);
""")
    assert result["box"] == _after(before, f"{word} banaan")
    assert result["sent"] == _said(f"{word} banaan", before)


# --- the box stays his -------------------------------------------------------------------
def test_typing_while_it_listens_stops_it_and_leaves_his_text():
    result = _run("""
window.phVoice();
last().say('ik heb kwart');
const session = last();
type('ik heb kwark');            // a word put right by hand
session.running = true;          // what was still on its way
session.say('ik heb kwart gegeten');
session.end();
tick(8000);
""")
    assert result["box"] == result["app"] == "ik heb kwark"
    assert result["sent"] == [] and result["sessions"] == 1
    assert result["placeholder"] == "Ask…"


def test_sending_while_it_listens_stops_it_and_the_box_stays_empty():
    result = _run("""
window.phVoice();
last().say('hoeveel eiwit');
const session = last();
window.phVoiceOff();             // the tap on Send (_TAP_SENDS, _ENTER_SENDS)
globalThis.seen = [app, session.running];
box.value = '';                  // the app has sent it
session.running = true;
session.say('hoeveel eiwit vandaag');
session.end();
tick(8000);
""")
    assert result["seen"] == ["hoeveel eiwit", False]
    assert result["box"] == "" and result["sent"] == [] and result["sessions"] == 1


def test_speaking_again_before_the_first_part_is_tidied_keeps_both():
    """The first part is tidied by the app a second or so after he stopped. By
    then he may be adding to it already."""
    result = _run("""
window.phVoice();
last().say('ik heb een banaan');
window.phVoice();                                             // tap: stop
window.phVoice();                                             // and on again
last().say('en een');
box.value = 'Ik heb een banaan.';                             // from the app, too late
window.phVoiceTidied('ik heb een banaan', 'Ik heb een banaan.');
globalThis.seen = [box.value];
last().say('en een appel'); seen.push(box.value);
window.phVoiceTidied('something else', 'Something else.');    // not about this box
seen.push(box.value);
tick(4000);
""")
    assert result["seen"] == ["Ik heb een banaan. en een", "Ik heb een banaan. en een appel",
                              "Ik heb een banaan. en een appel"]
    assert result["sent"] == [*_said("ik heb een banaan"),
                              *_said("en een appel", "Ik heb een banaan.")]


def test_his_first_word_comes_after_what_is_in_the_box_by_then():
    """Tapped again right after Send, or before the tidied words are in: the box
    still changes after the tap."""
    result = _run("""
box.value = 'hoeveel eiwit vandaag';
window.phVoice();
box.value = '';                  // sent
last().say('en gisteren');
tick(4000);
""")
    assert result["box"] == "en gisteren" and result["sent"] == _said("en gisteren")


def test_without_a_box_the_app_still_gets_what_he_said():
    result = _run("""
elements[3] = null;
window.phVoice();
last().say('hoeveel eiwit');
tick(4000);
""")
    assert result["sent"] == [{"text": "hoeveel eiwit", "before": None}]
