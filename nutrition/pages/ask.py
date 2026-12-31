"""Ask: the assistant, as a panel that opens on top of whatever page you are
on. A round button (bottom left on a phone, bottom right on a wide screen) is
on every page; the panel can be put away and brought back, and the
conversation stays while you move between pages in the same tab.

The conversation loop is ``chat.py``; this only shows it. A simple message
("nog een banaan") is answered by ``chat_simple.py``, without AI, when it can
be. ``install`` is called for every page by the page wrapper in ``main.py``.

The conversation is kept in the server's memory for this browser tab
(``app.storage.tab``), and for a day in the database as well
(``chat_history``, ``db.save_conversation``), without its photos: the
history button in the panel's header opens one of those again. The one with an
answer he has not seen is remembered there too (``unread_conversation``), so
the dot and that conversation are there in a new tab as well.
"""
from __future__ import annotations

import asyncio
import functools
import json
import uuid
from datetime import date, datetime, timedelta, timezone

from nicegui import Client, app, background_tasks, run, ui

from nutrition.core import theme, timing

from .. import (chat, chat_actions, chat_history, chat_photos, chat_simple, clock, labels,
                photopick, settings, voice)
from ..db import NutritionDB, today_iso, variation_label
from ..shops import SHOPS
from ..ui import fmt, food_thumb
from .library import _food_form, _meal_dialog

SUGGESTIONS = [
    "Why was last Friday graded so low?",
    "What should I eat tonight to reach my protein?",
    "How did last week compare with the week before?",
    "Which food gives me the most protein per euro?",
]


# Questions about what the page shows, offered first on that page.
PAGE_SUGGESTIONS = {
    "today": ["How is this day going so far?"],
    "food": ["How much of this food did I eat in the last 30 days?"],
    "trends": ["What stands out in this period?"],
    "week": ["What should I change next week?"],
    "experiments": ["How did my last experiment go?"],
    "weight": ["How much energy do I use per day?"],
    "patterns": ["When do I eat most of my calories?"],
    "plan": ["Plan the rest of this day for me"],
}
SHOWN_SUGGESTIONS = 4


def suggestions(path: str) -> list[str]:
    """The questions offered in an empty chat: the page's own first."""
    parts = [p for p in (path or "/").split("/") if p]
    own = PAGE_SUGGESTIONS.get(parts[0] if parts else "", [])
    return (own + [q for q in SUGGESTIONS if q not in own])[:SHOWN_SUGGESTIONS]


def where(detail: str) -> None:
    """Let the chat know what this page shows besides its address (a food's
    name, the range picked on Trends), so "this food" or "this period" means
    it. Call it while the page is built, or again when that changes."""
    _here(ui.context.client)["detail"] = detail


def _here(client) -> dict:
    """``{"path", "detail"}``: the page this client is, for the chat."""
    return client.__dict__.setdefault("_ph_where", {"path": "", "detail": ""})


# Talking to the chat: the browser's own speech recognition (Chrome has it, on
# the phone and on the PC; it sends the sound to Google to be written out).
# One question at a time: it keeps listening until nothing new has been heard
# for VOICE_QUIET_SECONDS (VOICE_FIRST_WORD_SECONDS before the first word), or
# the microphone is tapped again. What it hears goes into the question box
# while he speaks, after anything already there; when it stops ("ph_voice_text")
# the words are tidied there (voice.py: misheard words, punctuation). It is
# never sent by itself: he reads it back first and taps Send. Typing in the
# box or sending it while the microphone still listens stops it (phVoiceOff),
# and the box stays as he has it. The browser ends a session by itself after a
# short pause (on phones especially); then a new one starts straight away and
# its words are added to what was heard before. Dutch or English, a switch
# beside the microphone, remembered per device. Where the browser has no
# speech recognition, both buttons stay hidden.
VOICE_LANGS = {"nl-NL": "NL", "en-US": "EN"}
VOICE_QUIET_SECONDS = 4
VOICE_FIRST_WORD_SECONDS = 8      # before the first word it waits longer
# "Log banaan" is often heard as "nog banaan": the two sound nearly the same, and
# "nog" is the commoner word. As his first word "nog" is always "log" (Jesse, 18
# December: also "nog een banaan" and "nog 2 bananen").
_VOICE_JS = """
(() => {
  const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
  const mic = getHtmlElement(%(mic)d), lang = getHtmlElement(%(lang)d);
  if (!mic || !lang) return;
  if (!Rec) return;
  // Shows both buttons (theme: .ph-voice). On <html>, because a redraw of the
  // panel would put the buttons' own style back.
  document.documentElement.classList.add('ph-voice-ok');
  const KEY = 'ph-voice-lang', QUIET_MS = %(quiet_ms)d, FIRST_MS = %(first_ms)d;
  const STUCK_MS = 3000;      // Chrome said nothing after stop(): abort
  const chosen = () => { try { return localStorage.getItem(KEY) || 'nl-NL'; }
                         catch (e) { return 'nl-NL'; } };
  const label = lang.querySelector('.block') || lang;
  const showLang = () => { label.textContent = chosen().startsWith('nl') ? 'NL' : 'EN';
                           lang.setAttribute('aria-label', chosen().startsWith('nl')
                             ? 'Speaking Dutch: switch to English'
                             : 'Speaking English: switch to Dutch'); };
  showLang();
  // The question box. Its id is on the textarea itself (NiceGUI), not on
  // something around it.
  const field = () => { const e = getHtmlElement(%(box)d);
                        return e && (e.tagName === 'TEXTAREA' ? e : e.querySelector('textarea')); };
  // rec: the running session. done: what earlier sessions of this question
  // heard; now: what the running one has heard so far. stopping: the tap or
  // the silence said stop, so an ending session is not followed by a new one.
  let rec = null, done = '', now = '', stopping = false, failed = false, quiet = null;
  // before: what the box held when his first word came in (null until then);
  // shown: what the box holds as far as this script knows.
  let before = null, shown = null;
  const join = (a, b) => (a && b) ? a + ' ' + b : (a || b);
  // Everything one session heard, in order (as in the unforget app). Chrome on
  // Android repeats the whole utterance so far in every result ("ik", "ik heb",
  // "ik heb een appel"), sometimes with earlier words corrected: a result that
  // holds at least half of the previous one's words replaces it. Other results
  // follow each other and are joined. A browser that says which result may still
  // change (isFinal false: Chrome on a computer) changes that one in place and
  // repeats nothing, so there "en een appel" never replaces "een banaan".
  const words = (s) => s.toLowerCase().replace(/[^\\p{L}\\p{N}\\s]/gu, '')
                        .split(/\\s+/).filter(Boolean);
  const revises = (part, next) => {
    const left = words(next), a = words(part);
    const shared = a.filter((w) => { const i = left.indexOf(w);
                                     if (i < 0) return false; left.splice(i, 1); return true; });
    return shared.length * 2 >= a.length;
  };
  let repeats = true;         // until a result says that it may still change
  const sessionText = (results) => {
    let said = '', current = '';
    if (Array.from(results).some((r) => r && !r.isFinal)) repeats = false;
    for (let i = 0; i < results.length; i++) {
      const part = ((results[i] && results[i][0] && results[i][0].transcript) || '').trim();
      if (!part) continue;
      if (current && !(repeats && revises(current, part))) said = join(said, current);
      current = part;
    }
    return join(said, current);
  };
  const heard = () => join(done, now);
  // What he said: that, but with "log" for a "nog" as his first word, where a
  // sentence starts: with nothing in front of it, or a finished sentence.
  const spoken = () => {
    const text = heard().trim();
    const starts = /(^|[.!?\\n])\\s*$/.test(before || '');
    if (!starts || !/^nog(?![\\p{L}\\p{N}])/iu.test(text)) return text;
    return (text[0] === 'N' ? 'L' : 'l') + text.slice(1);
  };
  // His words in the box while he speaks, after what was there (as ask._after),
  // with an input event, as typing gives: so the app has them too, and Send sends
  // what he sees. The box grows with them up to a point; then it keeps the newest
  // words in sight (two frames on: it gets its new height in the first).
  const after = (a, b) => !b ? a : !a.trim() ? b : a + (/\\s$/.test(a) ? '' : ' ') + b;
  const show = () => {
    const f = field();
    if (!f) return;
    if (before === null) before = f.value;
    shown = after(before, spoken());
    if (f.value === shown) return;
    f.value = shown;
    f.dispatchEvent(new Event('input', {bubbles: true}));
    const view = f.closest('.q-field') || f;
    requestAnimationFrame(() => requestAnimationFrame(() => { view.scrollTop = view.scrollHeight; }));
  };
  const listening = (on) => {
    mic.classList.toggle('ph-listening', on);      // red, pulsing (theme)
    mic.setAttribute('aria-label', on ? 'Stop listening' : 'Ask by voice');
    const f = field();
    if (f) { if (on) { f.dataset.placeholder = f.placeholder; f.placeholder = 'Listening…'; }
             else if (f.dataset.placeholder !== undefined) f.placeholder = f.dataset.placeholder; }
  };
  const stop = () => {
    if (stopping) return;
    stopping = true; clearTimeout(quiet);
    const r = rec;
    if (!r) return;
    try { r.stop(); } catch (e) {}
    // If Chrome never says it has stopped, don't leave the microphone listening.
    setTimeout(() => {
      if (rec !== r) return;
      try { r.abort(); } catch (e) {}
      if (rec === r) finish();
    }, STUCK_MS);
  };
  // Every new word starts the quiet time again; before the first word it is longer.
  const wait = (ms) => { clearTimeout(quiet); quiet = setTimeout(stop, ms); };
  const finish = () => {
    rec = null; clearTimeout(quiet); listening(false);
    const text = spoken(); done = ''; now = '';
    if (text) emitEvent('ph_voice_text', {text, before});
  };
  // The box is no longer for what he is saying (he types in it, or sends it):
  // stop at once and leave it as it is.
  const off = () => {
    if (!rec) return;
    const r = rec;
    rec = null; clearTimeout(quiet); listening(false);
    try { r.abort(); } catch (e) {}
  };
  window.phVoiceOff = off;
  // (Its own words give an input event too, but then the box holds ``shown``.)
  const typed = () => { const f = field(); if (f && f.value !== shown) off(); };
  // What he said before is tidied in the box by now, while he is speaking again
  // already: his new words go on after the tidied ones.
  window.phVoiceTidied = (was, is) => { if (rec && before === was) { before = is; show(); } };
  const begin = () => {
    const r = new Rec();
    r.lang = chosen(); r.interimResults = true; r.continuous = true;
    r.maxAlternatives = 1;
    r.onresult = (ev) => {
      if (r !== rec) return;
      now = sessionText(ev.results);
      show();
      wait(QUIET_MS);
    };
    r.onerror = (ev) => {
      if (ev.error === 'no-speech' || ev.error === 'aborted') return;
      failed = true;
      emitEvent('ph_voice_error', {error: ev.error});
    };
    r.onend = () => {
      if (r !== rec) return;
      done = heard(); now = '';
      if (!stopping && !failed && begin()) return;
      finish();
    };
    rec = r;
    try { r.start(); return true; } catch (e) { rec = null; return false; }
  };
  window.phVoiceLang = () => {
    if (rec) return;
    try { localStorage.setItem(KEY, chosen().startsWith('nl') ? 'en-US' : 'nl-NL'); }
    catch (e) {}
    showLang();
  };
  window.phVoice = () => {
    if (rec) { stop(); return; }
    const f = field();
    done = ''; now = ''; stopping = false; failed = false;
    before = null; shown = f && f.value;
    if (f) f.addEventListener('input', typed);      // the same one: added once
    listening(true);
    if (begin()) wait(FIRST_MS); else listening(false);
  };
})();
"""
# The question box's Enter: send (and no new line) only where there is a
# real keyboard, i.e. not on a touch screen; never while a word is still
# being composed (autocorrect, accents).
# A touch screen is "pointer: coarse". Not "hover: none" as well: Samsung
# phones say their touch screen can hover (like a touchpad), so with that in
# the test Enter kept sending on his phone.
_ENTER_SENDS = """(e) => {
  if (e.isComposing || matchMedia('(pointer: coarse)').matches) return;
  e.preventDefault();
  if (window.phVoiceOff) window.phVoiceOff();
  emit();
}"""
# Sending stops the microphone, in the browser and before the app hears of the
# tap: what it hears after that must not come back into the emptied box.
_TAP_SENDS = "() => { if (window.phVoiceOff) window.phVoiceOff(); emit(); }"

# The panel stays above the phone's keyboard. The keyboard only shrinks the
# visible part of the page (the visual viewport), not the page itself, so the
# panel, fixed to the bottom, would sit under it. The browser scrolls a box
# into view when he taps it himself, but not when a page opens the chat with
# the box focused ("Change with the chat", the shortcut): then the box was
# hidden (14 December). So the panel follows what is visible: --ph-kb is how
# much the keyboard covers, --ph-vvh how much is left (core/theme.py). Left
# alone while the page is pinch-zoomed.
_KEYBOARD_JS = """(() => {
  const vv = window.visualViewport;
  if (!vv || window.phKeyboard) return;
  window.phKeyboard = true;
  const root = document.documentElement.style;
  const place = () => {
    const zoomed = vv.scale > 1.01;
    const covered = zoomed ? 0 : Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
    root.setProperty('--ph-kb', Math.round(covered) + 'px');
    root.setProperty('--ph-vvh', Math.round(zoomed ? window.innerHeight : vv.height) + 'px');
  };
  vv.addEventListener('resize', place);
  vv.addEventListener('scroll', place);
  place();
})()"""

# A photo for the chat from another place on the page (the box on Today):
# one of the chat's own pickers is opened in the browser, within his tap (the
# phone only opens a picker for a tap), then the server opens the chat. The
# chat's script makes window.phChatPhoto once it is there: true for the
# camera, false for the gallery.
_PICK_PHOTO_JS = ("window.phChatPhoto = (camera) => "
                  "runMethod(camera ? %(camera)s : %(gallery)s, 'pickFiles', [])")
PHOTO_FROM_PAGE = "() => { if (window.phChatPhoto) window.phChatPhoto(true); emit(); }"
GALLERY_FROM_PAGE = "() => { if (window.phChatPhoto) window.phChatPhoto(false); emit(); }"

_VOICE_ERRORS = {
    "not-allowed": "The microphone is blocked. Allow it for this site in the "
                   "browser (the icon left of the address), then try again.",
    "service-not-allowed": "The browser doesn't allow speech recognition here.",
    "audio-capture": "No microphone was found.",
    "network": "Speech recognition needs a connection (the browser sends the "
               "sound to Google to write it out).",
    "language-not-supported": "This browser can't recognise that language.",
}


def _after(before: str, words: str) -> str:
    """What the microphone heard, added to what the question box holds: his
    own text stays exactly as it was, with a space in between when needed."""
    if not before.strip():
        return words
    return before + ("" if before[-1].isspace() else " ") + words


CARD_PHOTOS = 3        # new foods on one card that get a photo looked up


def _his_photo(proposal: dict) -> dict | None:
    """The photo of his for the whole (as one product): one he sent for the
    whole itself, else one of a part."""
    return proposal.get("photo") or next(
        (i["photo"] for i in proposal["items"] if i.get("photo")), None)


def _whole_photo(proposal: dict) -> str | None:
    """What to show as the photo of the whole (as one product)."""
    if proposal.get("no_photo"):
        return None
    if _his_photo(proposal):
        return _small(_his_photo(proposal))
    return (proposal.get("web_photo") or {}).get("thumb")


async def _image_for(item: dict) -> str:
    """The ``image_path`` for a new food from a chat card: the photo sent in
    the chat, else the one found online (Claude's crop), else the product's
    photo URL from the shop or Open Food Facts, else the picture it had the
    last time he logged it (``same_as``), else none."""
    if item.get("photo"):
        return labels.as_upload(item["photo"])
    if item.get("web_photo"):
        box = tuple(item["web_box"]) if item.get("web_box") else None
        try:
            return await run.io_bound(photopick.prepare, item["web_photo"], box)
        except (ValueError, OSError):
            return item["web_photo"].get("full", "")
    # nothing new: the picture it had when he logged the same thing before
    return item.get("image") or item.get("image_path") or ""


def _values_page(item: dict) -> str:
    """The web page a new food's values were read on ("read by Claude"),
    whose own photo of the product is a candidate for its picture; "" for
    values from anywhere else."""
    return str(item.get("source") or "") if item.get("values_from") == "web" else ""


def _shop_photo(item: dict) -> str:
    """The shop's own photo of a new food on a card, from its range or its
    product page (``shop``): its picture, also when he sent a photo of it, so
    no photo is looked up for it."""
    return chat_photos.shop_photo(item)


def _variation_switch(food: dict, marker: str) -> None:
    """The chat saw that a new food on a card is another kind of one of his
    products: saved into his library, it becomes a variation of it, unless
    he switches that off. Next to a food of its own (``variation_of_food``)
    a new product will hold both, under the name in the box."""
    alone = food.get("variation_of_food")
    switch = ui.switch(
        "As a variation of " + str(food.get("variation_food" if alone else
                                            "variation_product", "")),
        value=food.get("as_variation", True),
        on_change=lambda e: food.update(as_variation=bool(e.value))).props(
        "dense color=primary").classes("text-xs").mark(marker)
    if alone:
        ui.input("Product for both", value=food.get("variation_product", ""),
                 on_change=lambda e: food.update(variation_product=e.value or "")).props(
            "dense outlined").classes("w-full").style("margin-top:4px").mark(
            f"{marker}-product").bind_visibility_from(switch, "value")


def _offers_variation(food: dict) -> bool:
    return bool(food.get("variation_of") or food.get("variation_of_food"))


def _joined(db: NutritionDB, food: dict, food_id: int) -> None:
    """After the form's Save: a new food that was offered next to a food of
    its own becomes one product with it (``db.join_product``; nothing about
    that food changes but the product it is in), unless he switched it off.
    When that can't be done it stays a food of its own, and he is told."""
    other = food.get("variation_of_food")
    if not other or not food.get("as_variation", True):
        return
    try:
        db.join_product(food_id, other, str(food.get("variation_product") or "").strip()
                        or food.get("variation_food", ""))
    except ValueError as problem:
        ui.notify(f"Saved as a food of its own: {problem}", type="warning")


def _as_variation(db: NutritionDB, food: dict) -> tuple[int | None, str]:
    """``(product id, title)`` for the food form that saves a new food from
    a card: the product it was offered as a variation of, unless he switched
    that off or the product is gone meanwhile; else ``(None, ...)``."""
    group_id = food.get("variation_of")
    if group_id and food.get("as_variation", True):
        product = db.get_product(group_id)
        if product and not product["archived"]:
            return group_id, f'New variation of {product["name"]}'
    if food.get("variation_of_food") and food.get("as_variation", True):
        return None, f'New variation of {food.get("variation_food", "")}'
    return None, "Check the new food"

# One tap on a card for a smaller or a larger portion than the chat took.
SIZES = (("Small", 0.7), ("Normal", 1.0), ("Large", 1.4))
ESTIMATE_WAIT = 90        # seconds Add waits for an estimate that is on its way
UPLOAD_WAIT = 60          # seconds Send waits for photos that are on their way


def _size(base: float, factor: float) -> float:
    """``base`` grams times ``factor``, rounded to 5 g (to 1 g when small)."""
    grams = base * factor
    return float(base if factor == 1 else round(grams / 5) * 5 if grams >= 30
                 else max(1, round(grams)))


def _photos_after_add(db: NutritionDB, proposal: dict, entry_ids: list[int]) -> None:
    """A photo for each new food that was added before one was found (he
    tapped Add quickly): looked up in the background and given to the food
    if it still has none. Not for one he took the photo off."""
    try:
        foods = {e: row["food_id"] for e, row in db.entries_by_id(entry_ids).items()}
        if proposal.get("as_one"):
            lacking = [] if (proposal.get("image_path") or proposal.get("no_photo")) \
                else entry_ids[:1]
        else:
            lacking = [entry for entry, item in zip(entry_ids, proposal["items"])
                       if item.get("choice") == "once" and not item.get("image_path")
                       and not item.get("no_photo")]
        pages = ({} if proposal.get("as_one") else
                 {e: _values_page(i) for e, i in zip(entry_ids, proposal["items"])})
        for entry in lacking:
            if entry in foods:
                background_tasks.create(
                    photopick.auto_photo(db, foods[entry], once=True,
                                         page=pages.get(entry, "")),
                    name=f"photo for food {foods[entry]}")
    except Exception as problem:      # a photo is a nicety: never in the way of Add
        print(f"chat: no photo after Add: {problem}")


async def open_with(text: str = "", send: bool = False, focus: bool = True,
                    new: bool = False) -> bool:
    """From a page: open the chat with ``text`` in its box, or sent at once.
    ``focus``: put the cursor in the box (not while a photo is being picked:
    the keyboard would come up over the camera). ``new``: in a new
    conversation, as "New conversation" does (the one before stays under
    Earlier conversations). False when this page has no chat (no panel was
    installed)."""
    hand_over = getattr(ui.context.client, "ph_ask", None)
    if hand_over is None:
        return False
    await hand_over(text, send, focus, new)
    return True


def change_text(row: dict, day: str) -> str:
    """What goes into the chat's box for "Change with the chat" on a logged
    line: which entry, for him to finish with what it really was."""
    name = (f'{row["group_name"]} - {row["name"]}' if row.get("group_name")
            else row["name"])
    return (f'Wijzig {name} ({fmt(row["grams"], "g")} g, {day}, '
            f'entry_id {row["entry_id"]}): ')


def leave_just_added(day: str, ids: list[int], **added) -> None:
    """For the day page that opens next (``take_just_added``): the lines to
    go to. ``how``: how the Undo says they came, when not from the chat."""
    _store()["just_added"] = {"day": day, "ids": ids, **added}


def take_just_added() -> dict | None:
    """What a chat card just added, changed or gave a photo (``{"day",
    "ids"}``), once: the day page goes to those lines, lit up. ``was`` is only
    there after Add (what the new lines came instead of, if anything), and
    then the page shows an Undo too. None when there is nothing."""
    try:
        return _store().pop("just_added", None)
    except Exception:                 # no tab store yet (not connected)
        return None


def _small(photo: dict) -> str:
    """A photo of his as the panel shows it (its small copy)."""
    return photo.get("thumb") or f'data:{photo["mime"]};base64,{photo["data"]}'


def _lookup_text(name: str, arguments: dict) -> str:
    inside = ", ".join(str(v) for v in arguments.values())
    return f"{name.replace('_', ' ')}" + (f" ({inside})" if inside else "")


_CHANGE_ICONS = {"amount": "edit", "move": "event", "remove": "delete_outline",
                 "eaten": "check_circle"}


def _day_name(day: str) -> str:
    """'today', 'yesterday', or 'Mon 1 Dec'."""
    ago = (clock.today() - date.fromisoformat(day)).days
    if ago == 0:
        return "today"
    if ago == 1:
        return "yesterday"
    if ago == -1:
        return "tomorrow"
    d = date.fromisoformat(day)
    return f"{d:%a} {d.day} {d:%b}"


def _change_text(c: dict) -> str:
    """One proposed change as he will read it."""
    what = f'{c["name"]}, {fmt(c["grams"], "g")} g'
    when = _day_name(c["day"])
    if c["action"] == "amount":
        return (f'{c["name"]} ({when}): {fmt(c["grams"], "g")} g → '
                f'{fmt(c["grams_after"], "g")} g, {c["kcal"]} → {c["kcal_after"]} kcal')
    if c["action"] == "move":
        return f'{what}: {when} → {_day_name(c["day_after"])}'
    if c["action"] == "eaten":
        return f'{what} ({when}): planned → eaten'
    return f'Take out {what} ({when}), {c["kcal"]} kcal'


def _money(dollars: float) -> str:
    return f"${dollars:.2f}" if dollars >= 0.005 or dollars == 0 else "under $0.01"


def _when(utc: str) -> tuple[str, str]:
    """("Today", "14:05") or ("Yesterday", "21:40"): a kept conversation's last
    change (stored in UTC) in local time. None is older: they are kept a day."""
    try:
        at = datetime.strptime(utc[:19], "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc).astimezone()
    except (TypeError, ValueError):
        return "Earlier", ""
    today = datetime.now().astimezone().date()
    return "Today" if at.date() == today else "Yesterday", at.strftime("%H:%M")


# The switch for the strongest model, off and on (both palettes).
_STRONGEST = "border-radius:999px;padding:2px 10px;flex:0 0 auto;"
_STRONGEST_OFF = (f"{_STRONGEST}background:transparent;color:{theme.MUTED};"
                  f"border:1px solid {theme.LINE}")
_STRONGEST_ON = (f"{_STRONGEST}background:{theme.PRIMARY};color:{theme.ON_PRIMARY};"
                 f"border:1px solid {theme.PRIMARY}")
# What an answer's Markdown may hold. "cuddled-lists": a list right under a line
# of text, as Claude writes them, is a list too and not one run-on paragraph.
ANSWER_MARKDOWN = ["fenced-code-blocks", "tables", "cuddled-lists"]
LAUNCHER_LABEL = "Ask the assistant"
UNREAD_LABEL = "Ask the assistant: a new answer is ready"
BUSY_LABEL = "Ask the assistant: an answer is on its way"


# The cards whose values this server is estimating now (``estimate_id``): one
# that still waits and is not in here would wait for ever (``pick_up``).
_AT_WORK: set[str] = set()

# Says "ph_ask_seen" when the page is on the screen: now, or once it is again.
_SEEN_JS = """
(() => {
  const say = () => {
    if (document.visibilityState !== 'visible') return;
    document.removeEventListener('visibilitychange', window.phAskSeen);
    window.phAskSeen = null;
    emitEvent('ph_ask_seen', {});
  };
  if (window.phAskSeen) document.removeEventListener('visibilitychange', window.phAskSeen);
  window.phAskSeen = say;
  document.addEventListener('visibilitychange', say);
  say();
})();
"""


def unread_conversation(db: NutritionDB) -> str:
    """The kept conversation with an answer he has not seen, or "". In the
    database and not only in the tab's store: a phone that put the app away
    can open it as a new tab later, and the server may have started again
    (29 December: he came back to an empty chat and no dot). Older than
    conversations are kept is no longer unread."""
    try:
        kept = json.loads(settings.get_text(db, "chat_unread") or "{}")
        at = datetime.fromisoformat(kept["at"])
        if datetime.now(timezone.utc) - at < timedelta(hours=db.CHAT_KEEP_HOURS):
            return str(kept["id"])
    except (ValueError, KeyError, TypeError):
        pass
    return ""


def set_unread(db: NutritionDB, conversation_id: str) -> None:
    """This conversation has an answer he has not seen; "" for none."""
    settings.set_text(db, "chat_unread", json.dumps(
        {"id": conversation_id, "at": datetime.now(timezone.utc).isoformat()})
        if conversation_id else "")


def _store() -> dict:
    """This tab's conversation: ``{"open": bool, "busy": bool, "messages":
    [{"role", "text", "lookups", "cost", "error"}]}``, ``"unread"`` while
    an answer that came with the chat put away is still unseen, and
    ``"estimating"``: how many answers' cards are still getting their values."""
    return app.storage.tab.setdefault("ask", {"open": False, "busy": False,
                                              "messages": []})


def _history(messages: list[dict]) -> list[dict]:
    """What is sent along as the earlier conversation: questions and real
    answers, in pairs (a question whose answer failed is left out)."""
    out: list[dict] = []
    for m in messages:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["text"]})
        elif m.get("error"):
            if out and out[-1]["role"] == "user":
                out.pop()
        else:
            note = chat_actions.card_note(m)
            words = "\n\n".join(part for part in (m["text"], note) if part)
            if out and out[-1]["role"] == "assistant":
                # a further card of the same answer (one per day): one turn
                out[-1]["content"] += "\n\n" + words
            else:
                out.append({"role": "assistant", "content": words})
    if out and out[-1]["role"] == "user":       # still waiting for its answer
        out.pop()
    return out


def added_so_far(messages: list[dict]) -> list[dict]:
    """What the cards of this conversation put in his log: ``[{"day",
    "food_id", "name"}]``, for ``chat.ask`` to keep off the next card."""
    return [{"day": m["proposal"]["day"], "food_id": item.get("food_id"),
             "name": item["name"]}
            for m in messages
            if m.get("proposal") and m.get("proposal_state") == "added"
            for item in m["proposal"]["items"]]


def install(db: NutritionDB) -> None:
    client = ui.context.client
    here = _here(client)
    here["path"] = client.request.url.path if client.request is not None else ""
    try:                      # over the page's own connection, for ``restore``
        unread_at_start = unread_conversation(db)
    except Exception:
        unread_at_start = ""

    launcher = ui.button(icon="forum", color=None).props(
        f'round unelevated aria-label="{LAUNCHER_LABEL}"').classes(
        "ph-chat-fab").mark("ask-open")
    with launcher:
        # An answer came while the chat was put away: a dot until he opens it
        # (18 December: he puts the chat away while it answers).
        unread_dot = ui.element("span").classes("ph-chat-dot").props(
            'aria-hidden="true"').mark("ask-unread")
        # ...and a small spinner in its place while an answer is on its way
        busy_ring = ui.element("span").classes("ph-chat-busy").props(
            'aria-hidden="true"').mark("ask-busy")
    unread_dot.set_visibility(False)
    busy_ring.set_visibility(False)
    panel = ui.element("div").classes("ph-chat").props(
        'role="dialog" aria-label="Assistant"')
    panel.set_visibility(False)

    with panel:
        with ui.row().classes("items-center w-full no-wrap").style(
                f"padding:10px 10px 8px 16px;border-bottom:1px solid {theme.LINE};"
                "gap:6px;flex:0 0 auto"):
            ui.icon("forum").style(f"color:{theme.PRIMARY};font-size:20px")
            ui.label("Ask").classes("ph-display text-xl grow")
            new_button = ui.button(icon="restart_alt").props(
                'flat round dense color=grey-7 aria-label="Start a new conversation"'
                ).mark("ask-new")
            new_button.tooltip("New conversation")
            history_button = ui.button(icon="history",
                                       on_click=lambda: show_history()).props(
                'flat round dense color=grey-7 '
                'aria-label="Open an earlier conversation"').mark("ask-history")
            history_button.tooltip("Earlier conversations (last 24 hours)")
            ui.button(icon="expand_more", on_click=lambda: put_away()).props(
                'flat round dense color=grey-7 aria-label="Put the assistant away"'
                ).mark("ask-close")
        scroller = ui.element("div").classes("ph-chat-thread")
        with scroller:
            thread = ui.column().classes("w-full gap-3")
        with ui.column().classes("w-full gap-1").style(
                f"padding:8px 12px calc(10px + env(safe-area-inset-bottom));"
                f"border-top:1px solid {theme.LINE};flex:0 0 auto"):
            attached = ui.column().classes("w-full gap-2")
            attached.set_visibility(False)
            # The pickers stay hidden; their buttons open them in the browser,
            # so the phone counts it as his tap. Two, because a phone shows only
            # one way: "capture" opens the camera at once, and without it
            # Samsung Internet opens just the gallery (15 December). From the
            # gallery he can take several photos at once (a product and its
            # label), each sent in a request of its own: Cloud Run takes at
            # most 32 MB per request.
            picker = ui.upload(auto_upload=True, multiple=True,
                               max_files=chat_photos.MAX_PHOTOS,
                               max_file_size=25_000_000).props(
                'accept="image/*"').classes("hidden").mark("ask-photo-upload")
            camera = ui.upload(auto_upload=True, max_files=1,
                               max_file_size=25_000_000).props(
                'accept="image/*" capture="environment"').classes("hidden").mark(
                "ask-camera-upload")
            with ui.row().classes("w-full items-end gap-1 no-wrap"):
                ui.button(icon="photo_camera").props(
                    'flat round dense color=primary '
                    'aria-label="Take a photo of your food"').style(
                    "flex:0 0 auto;margin-bottom:4px").on(
                    "click", js_handler=f"() => runMethod({camera.id}, 'pickFiles', [])"
                    ).mark("ask-photo")
                ui.button(icon="photo_library").props(
                    'flat round dense color=primary '
                    'aria-label="Photos from the gallery"').style(
                    "flex:0 0 auto;margin-bottom:4px").on(
                    "click", js_handler=f"() => runMethod({picker.id}, 'pickFiles', [])"
                    ).mark("ask-gallery")
                box = ui.textarea(placeholder="Ask about your food log…").props(
                    'outlined dense autogrow rows=1 aria-label="Your question"'
                    ).classes("grow").style("max-height:120px;overflow-y:auto").mark(
                    "ask-box")
                # Hidden (class ph-voice) until the script below finds speech
                # recognition. Never with display:none in their own style: every
                # redraw of the panel would put that back.
                with ui.column().classes("gap-0 items-center").style(
                        "flex:0 0 auto;margin-bottom:2px"):
                    voice_lang = ui.button("NL", color=None).props(
                        'flat dense no-caps aria-label="Speaking Dutch: switch to '
                        'English"').classes("ph-voice").style(
                        f"color:{theme.MUTED};font-size:11px;"
                        "min-height:18px;padding:0 6px;line-height:1").on(
                        "click", js_handler="() => window.phVoiceLang && "
                                            "window.phVoiceLang()").mark("ask-voice-lang")
                    mic = ui.button(icon="mic", color=None).props(
                        'flat round dense aria-label="Ask by voice"').classes(
                        "ph-voice").style(
                        f"color:{theme.PRIMARY};transition:background .2s"
                        ).on("click", js_handler="() => window.phVoice && "
                                                 "window.phVoice()").mark("ask-voice")
                send_button = ui.button(icon="send", color=None).props(
                    'unelevated round aria-label="Send"').style(
                    f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};width:42px;"
                    "height:42px;flex:0 0 auto").mark("ask-send")
            # For one message only: on until it is sent. Kept with this page, as
            # the box's text is, so it is never still on without him seeing it.
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                strongest_button = ui.button(
                    "Strongest model", icon="auto_awesome", color=None,
                    on_click=lambda: set_strongest(not strongest["on"])).props(
                    'unelevated no-caps dense size=sm aria-pressed="false"').style(
                    _STRONGEST_OFF).mark("ask-strongest")
                strongest_note = ui.label(
                    "Next message only. Slower, and often 30 cents or more.").classes("ph-muted text-xs grow").mark(
                    "ask-strongest-note")
                strongest_note.set_visibility(False)
            footer = ui.label("").classes("ph-muted").style("font-size:10.5px")

        # The earlier conversations: a page over the chat, in its own panel
        # (Jesse chose it from four designs, 22 December).
        history_page = ui.element("div").classes("ph-convs").props(
            'role="region" aria-label="Earlier conversations"').mark("ask-history-page")
        history_page.set_visibility(False)
        with history_page:
            with ui.row().classes("items-center w-full no-wrap").style(
                    f"padding:10px 16px 8px 8px;border-bottom:1px solid {theme.LINE};"
                    "gap:6px;flex:0 0 auto"):
                ui.button(icon="arrow_back", on_click=lambda: history_page.set_visibility(
                    False)).props('flat round dense color=grey-7 '
                                  'aria-label="Back to the chat"').mark("ask-history-back")
                ui.label("Earlier conversations").classes("ph-display text-xl grow")
            history_list = ui.element("div").classes("ph-convs-list")
            with ui.element("div").style(
                    "padding:12px 16px calc(14px + env(safe-area-inset-bottom));"
                    f"border-top:1px solid {theme.LINE};flex:0 0 auto"):
                ui.button("New conversation", color=None,
                          on_click=lambda: new_from_history()).props(
                    "unelevated no-caps").classes("w-full").style(
                    f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};"
                    "border-radius:14px;min-height:46px;font-weight:600").mark(
                    "ask-history-new")

    strongest = {"on": False}

    def set_strongest(on: bool) -> None:
        """The strongest model for the next message, or not."""
        strongest["on"] = on
        strongest_button.props(f'aria-pressed="{str(on).lower()}"')
        strongest_button.style(replace=_STRONGEST_ON if on else _STRONGEST_OFF)
        strongest_note.set_visibility(on)

    def to_bottom() -> None:
        ui.run_javascript(
            # after the new content is on the page (twice: Markdown arrives late)
            f"for (const ms of [40, 350]) setTimeout(() => {{ const e = "
            f"getHtmlElement({scroller.id}); if (e) e.scrollTop = e.scrollHeight; }}, ms);")

    def draw() -> None:
        """The whole thread, from the stored conversation. Runs in the panel's
        own context: the button that asked for a redraw (a suggestion, Cancel)
        is itself deleted by it."""
        with panel:
            _draw()

    def _draw() -> None:
        state = _store()
        thread.clear()
        with thread:
            if not chat.available():
                ui.label("No API key yet. The assistant needs ANTHROPIC_API_KEY: "
                         "on your PC a Windows environment variable (then "
                         "restart the app), online the nutrition-anthropic-key "
                         "secret.").classes("ph-muted text-sm").mark("ask-no-key")
            if not state["messages"]:
                ui.label("Ask anything about what you logged, tell it what you "
                         "ate, or send photos: what you eat or drink, or a product and "
                         "its label. It reads your data; anything it wants to add "
                         "you confirm first.").classes(
                    "ph-muted text-sm")
                for suggestion in suggestions(here["path"]):
                    ui.button(suggestion,
                              on_click=lambda s=suggestion: send(s)).props(
                        "outline no-caps dense color=primary").style(
                        "border-radius:999px;padding:4px 12px;text-align:left")
            # A card that got a photo of his afterwards shows again with the
            # answer to that photo, so the card to add is always the last one.
            shown_at = {m["card_from"]: n for n, m in enumerate(state["messages"])
                        if m.get("card_from") is not None}
            for n, m in enumerate(state["messages"]):
                if m["role"] == "user":
                    if m.get("photos"):
                        with ui.row().classes("w-full justify-end gap-2"):
                            for photo in m["photos"]:
                                ui.image(photo).style("border-radius:14px;" + (
                                    "width:140px" if len(m["photos"]) == 1 else
                                    "width:104px;height:104px;object-fit:cover")).props(
                                    'alt="Your photo"').mark("ask-his-photo")
                    with ui.row().classes("w-full justify-end"):
                        ui.label(m["text"]).classes("text-sm").style(
                            f"background:{theme.PRIMARY_SOFT};color:{theme.INK};"
                            "border-radius:18px 18px 4px 18px;padding:9px 13px;"
                            "max-width:88%;white-space:pre-wrap")
                    continue
                with ui.column().classes("w-full gap-0"):
                    if m.get("error"):
                        ui.label(m["text"]).classes("text-sm").style(
                            f"color:{theme.WARN}")
                    elif m["text"]:
                        ui.markdown(m["text"], extras=ANSWER_MARKDOWN).classes(
                            "text-sm ph-answer")
                    if shown_at.get(n, n) == n:
                        cards(m)
                    else:
                        ui.label("This card is further down, with your photo.").classes(
                            "ph-muted text-xs").mark("ask-card-moved")
                    if shown_at.get(m.get("card_from")) == n:
                        cards(state["messages"][m["card_from"]])
                    looked = " · ".join(_lookup_text(n, a) for n, a in m["lookups"])
                    parts = ([f"Looked up: {looked}"] if looked else []) + (
                        [_money(m["cost"])] if m["cost"] else [])
                    if m.get("strongest"):
                        parts.insert(0, chat.STRONGEST_LABEL)
                    if m.get("without_ai"):
                        parts = ["Found in your library, without AI"]
                    if parts:
                        ui.label(" — ".join(parts)).classes("ph-muted").style(
                            "font-size:10.5px;margin-top:6px")
            if state["busy"]:
                with ui.row().classes("items-center gap-2"):
                    ui.spinner(size="sm", color="primary")
                    ui.label(f"{chat.STRONGEST_LABEL} is thinking; this can take a "
                             "few minutes…" if state["messages"]
                             and state["messages"][-1].get("strongest")
                             else "Looking it up…").classes("ph-muted text-sm")
        now = chat.usage(db)
        footer.set_text(
            f"Claude ({chat.model(db)}; change in Settings) · this month "
            f"{now['questions']} question{'s' if now['questions'] != 1 else ''}, "
            + (f"{now['cards']} card{'s' if now['cards'] != 1 else ''}, "
               if now["cards"] else "")
            + (f"{now['labels']} label{'s' if now['labels'] != 1 else ''}, "
               if now["labels"] else "")
            + (f"{now['estimates']} food{'s' if now['estimates'] != 1 else ''} "
               "filled in, " if now["estimates"] else "")
            + (f"{now['photos']} photo pick{'s' if now['photos'] != 1 else ''}, "
               if now["photos"] else "")
            + (f"{now['voice']} spoken question{'s' if now['voice'] != 1 else ''} "
               "tidied, " if now["voice"] else "")
            + f"{_money(now['cost'])} of ${chat.budget():.0f}")
        send_button.set_enabled(not state["busy"])
        draw_attached()
        to_bottom()
        keep(state)

    def cards(message: dict) -> None:
        """What an answer has to tap: its cards."""
        for key, card in (("proposal", proposal_card), ("remember", remember_card),
                          ("new_food", food_card), ("changes", changes_card),
                          ("meal", meal_card), ("picture", picture_card)):
            if message.get(key):
                card(message)

    def keep(state: dict) -> None:
        """Into the database when the conversation changed since it was last
        kept: one write, none on a redraw that changed nothing."""
        if not state["messages"]:
            return
        kept = chat_history.for_keeping(state["messages"])
        if kept == state.get("kept"):
            return
        try:
            state["conversation_id"] = db.save_conversation(
                state.get("conversation_id"), chat_history.title_of(state["messages"]),
                kept)
            state["kept"] = kept
        except Exception as problem:          # keeping it must never break the chat
            print(f"chat: could not keep the conversation: {problem}")

    def show_history() -> None:
        """The conversations of the last 24 hours, over the chat in its own
        panel, a group per day; one tap opens it here."""
        state = _store()
        try:
            rows = db.recent_conversations()
        except Exception:
            rows = []
        history_list.clear()
        with history_list:
            if not rows:
                ui.label("None yet.").classes("ph-muted text-sm").style(
                    "padding:20px 16px").mark("ask-history-empty")
            group = None
            for n, row in enumerate(rows):
                day, at = _when(row["updated_at"])
                if day != group:
                    group = day
                    ui.label(day).classes("ph-conv-day")
                current = row["id"] == state.get("conversation_id")
                # not a ui.button: Quasar centres what is in one, and so did
                # every title of two lines (12 December)
                item = ui.element("button").classes(
                    "ph-conv" + (" ph-conv-open" if current else "")).props(
                    'type="button"' + (' aria-current="true"' if current else "")
                    ).on("click", lambda r=row: open_kept(r["id"])).mark(
                    f"ask-history-item ask-history-{n}")
                with item:
                    with ui.element("div").style("flex:1 1 auto;min-width:0"):
                        ui.label(row["title"]).classes("ph-clamp2").style(
                            "font-size:15px;line-height:1.35")
                        with ui.row().classes("items-center gap-2").style(
                                "margin-top:3px;font-size:12px"):
                            ui.label(at).classes("ph-num ph-muted")
                            if current:
                                ui.label("Open now").style(f"color:{theme.PRIMARY}")
                    ui.icon("chevron_right").props('aria-hidden="true"').style(
                        f"font-size:20px;flex:0 0 auto;"
                        f"color:{theme.PRIMARY if current else theme.MUTED}")
            ui.label("Kept for 24 hours, without photos.").classes(
                "ph-muted text-xs").style("padding:14px 16px 18px")
        history_page.set_visibility(True)

    def new_from_history() -> None:
        if _store()["busy"]:
            ui.notify("Still answering: start a new one when the answer is in.")
            return
        history_page.set_visibility(False)
        start_over()

    def open_kept(conversation_id: str,
                  missing: str = "That conversation is no longer kept.") -> bool:
        """Open a kept conversation here; False when it is not there any more
        (he is told so with ``missing``)."""
        state = _store()
        if state["busy"] and conversation_id != state.get("conversation_id"):
            ui.notify("Still answering: open it when the answer is in.")
            return True
        history_page.set_visibility(False)
        if conversation_id == state.get("conversation_id"):
            return True
        row = db.get_conversation(conversation_id)
        messages = chat_history.from_kept(row["messages"]) if row else []
        if not messages:
            if missing:
                ui.notify(missing)
            return False
        for message in messages:       # a copy: nobody estimates for this one
            (message.get("proposal") or {}).pop("estimate_id", None)
        state["messages"] = messages
        state["conversation_id"] = conversation_id
        state["kept"] = chat_history.for_keeping(messages)
        state.pop("last_photos", None)
        state.pop("photos", None)
        pick_up()
        draw()
        watch()
        return True

    # Photos he picked that are not here yet (one from the phone can take some
    # seconds): how many. They are made ready one at a time, because a large
    # photo takes a lot of memory while it is scaled down.
    coming = {"n": 0}
    one_by_one = asyncio.Lock()

    def draw_attached() -> None:
        """What goes along with the next message: the photos waiting for it,
        each with a cross, and how many are still on their way; below them the
        ones sent earlier, which still go along (``chat_photos.going_along``)
        until a new conversation or their cross."""
        state = _store()
        waiting, uploading = state.get("photos") or [], max(0, coming["n"])
        earlier = [p for p in chat_photos.going_along(
            state.get("last_photos") or [], waiting, state["messages"]) if p.get("earlier")]
        attached.clear()
        attached.set_visibility(bool(waiting or uploading or earlier))
        with attached:
            if waiting or uploading:
                with ui.row().classes("w-full items-center gap-3 no-wrap"):
                    for n, photo in enumerate(waiting):
                        with ui.element("div").style("position:relative;flex:0 0 auto"):
                            ui.image(_small(photo)).style(
                                "width:44px;height:44px;border-radius:10px;"
                                "object-fit:cover").props('alt="Photo to send"').mark(
                                "ask-photo-waiting")
                            ui.button(icon="close", on_click=lambda n=n: (
                                _store()["photos"].pop(n), draw_attached())).props(
                                'flat round dense size=xs color=grey-7 '
                                'aria-label="Remove the photo"').style(
                                f"position:absolute;top:-8px;right:-8px;"
                                f"background:{theme.PAPER}").mark(
                                f"ask-photo-remove ask-photo-remove-{n}")
                    if uploading:
                        ui.spinner(size="sm", color="primary").style("flex:0 0 auto")
                    ui.label(
                        ("Uploading a photo…" if uploading == 1 else
                         f"Uploading {uploading} photos…") if uploading else
                        {1: "Goes", 2: "Both go"}.get(len(waiting), "All go")
                        + " with your next message.").classes(
                        "ph-muted text-xs grow").mark("ask-photo-note")
            if earlier:
                several = len(earlier) > 1
                with ui.row().classes("w-full items-center gap-2 no-wrap"):
                    for photo in earlier:
                        ui.image(_small(photo)).style(
                            "width:28px;height:28px;border-radius:8px;flex:0 0 auto;"
                            "object-fit:cover").props('alt="Earlier photo"')
                    ui.label("Your earlier photos still go along." if several else
                             "Your earlier photo still goes along.").classes(
                        "ph-muted text-xs grow").mark("ask-earlier-note")
                    ui.button(icon="close", on_click=lambda: (
                        _store().pop("last_photos", None), draw_attached())).props(
                        'flat round dense color=grey-7 aria-label="Stop sending the earlier '
                        + ('photos"' if several else 'photo"')).mark("ask-earlier-remove")

    def on_the_way(n: int) -> None:
        """``n`` photos more on their way (picked), or less (here, or lost)."""
        coming["n"] += n
        if not panel.is_deleted:
            with panel:
                draw_attached()

    async def attach(event) -> None:
        """A photo he picked has arrived: it waits for the next message."""
        try:
            async with one_by_one:
                photo = await asyncio.to_thread(labels.for_chat, await event.file.read())
            waiting = _store().setdefault("photos", [])
            if len(waiting) >= chat_photos.MAX_PHOTOS:
                raise ValueError(f"At most {chat_photos.MAX_PHOTOS} photos go with "
                                 "one message.")
            waiting.append(photo)
        except ValueError as problem:
            ui.notify(str(problem), type="warning")
        finally:
            on_the_way(-1)

    def lost(e) -> None:
        on_the_way(-int(e.args or 0))
        ui.notify("A photo did not come through. Pick it again.", type="warning")

    def refused(e) -> None:
        """Photos the picker left out: too many at once, or too large."""
        if "max-files" in (e.args or []):
            ui.notify(f"At most {chat_photos.MAX_PHOTOS} photos at a time: the rest is "
                      "left out.", type="warning")
        elif "max-file-size" in (e.args or []):
            ui.notify("That photo is too large (at most 25 MB).", type="warning")

    async def all_here() -> bool:
        """Wait for the photos that are still on their way: they belong with
        the message he is sending. False when they don't come; a next tap on
        Send then goes without them."""
        send_button.props("loading")
        for _ in range(UPLOAD_WAIT * 10):
            if coming["n"] <= 0 or panel.is_deleted:
                break
            await asyncio.sleep(0.1)
        missing = coming["n"] > 0
        if missing:
            coming["n"] = 0
        if not panel.is_deleted:
            send_button.props(remove="loading")
            with panel:
                draw_attached()
        if missing:
            ui.notify("A photo is not coming through. Pick it again, or tap Send to go "
                      "without it.", type="warning")
        return not missing

    def proposal_card(message: dict) -> None:
        """Foods the assistant suggests logging. The amounts can be changed and
        a line left out; a food that is not in the library is put into it (in
        the food form) or logged just this once, as you choose each time.
        Nothing is saved until Add."""
        proposal = message["proposal"]
        state = message.get("proposal_state", "open")      # open | added | cancelled
        day = proposal["day"]
        when = "today" if day == today_iso() else day
        items = proposal["items"]
        is_open = state == "open"
        with ui.element("div").classes("w-full").style(
                f"border:1px solid {theme.LINE};border-radius:16px;"
                f"padding:10px 12px;margin-top:8px;background:{theme.PAPER}"):
            ui.label(("Plan for " if proposal["planned"] else "Add to ") + when
                     ).classes("text-sm").style("font-weight:600")
            for old in proposal.get("replaces") or []:
                ui.label(f'Instead of {old["name"]}, {fmt(old["grams"], "g")} g'
                         + ("" if old["day"] == day else f' on {old["day"]}')).classes(
                    "text-xs").style(f"color:{theme.NOTE}").mark("ask-replaces")
            as_one = bool(proposal.get("as_one")) and len(items) > 1
            if len(items) > 1 and is_open:
                # the whole as one product, just this once (a wrap, not its parts)
                def set_as_one(e) -> None:
                    proposal["as_one"] = bool(e.value)
                    draw()
                    if proposal["as_one"]:
                        background_tasks.create(find_whole_photo(proposal),
                                                name="photo for the whole")
                    else:                     # its parts are lines of their own now
                        background_tasks.create(find_photos(proposal),
                                                name="photos for the parts")
                ui.switch("As one product", value=as_one, on_change=set_as_one).props(
                    "dense color=primary").classes("text-sm").mark("ask-as-one")
            if as_one:
                with ui.row().classes("items-center w-full no-wrap gap-2").style(
                        "margin-top:2px"):
                    whole = _whole_photo(proposal)
                    if proposal.get("finding_photo") and is_open:
                        ui.spinner(size="sm", color="primary").props(
                            'aria-label="Finding a photo"').mark("ask-finding-whole-photo")
                    elif whole:
                        with ui.element("div").style("position:relative;flex:0 0 auto"):
                            ui.image(whole).style(
                                "width:40px;height:40px;border-radius:8px;"
                                "object-fit:cover").props('alt="Its photo"').mark(
                                "ask-whole-photo")
                            if is_open:
                                def no_photo() -> None:
                                    proposal.update(no_photo=True)
                                    proposal.pop("web_photo", None)
                                    draw()
                                ui.button(icon="close", on_click=no_photo).props(
                                    'flat round dense size=xs color=grey-7 '
                                    'aria-label="Without the photo"').style(
                                    f"position:absolute;top:-8px;right:-8px;"
                                    f"background:{theme.PAPER}").mark("ask-no-whole-photo")
                    if is_open:
                        def set_name(e) -> None:
                            proposal["together_name"] = str(e.value or "")
                        ui.input(value=proposal.get("together_name", "")).props(
                            'dense outlined aria-label="Name of the product"').classes(
                            "grow").on_value_change(set_name).mark("ask-as-one-name")
                    else:
                        ui.label(proposal.get("together_name", "")).classes(
                            "text-sm").style("font-weight:600")
                ui.label("Logged just this once, from these parts:").classes(
                    "text-xs ph-muted")
            kcal_labels: list = []

            def kcal(item: dict) -> int:
                return round((item.get("kcal_per_100") or 0) * (item["grams"] or 0) / 100)

            def waiting(item: dict) -> bool:
                """Its values are still being estimated (the card came first)."""
                return (not item.get("food_id") and not item.get("new")
                        and bool(proposal.get("estimating")))

            def recount() -> None:
                for item, label in zip(items, kcal_labels):
                    label.set_text("… kcal" if waiting(item) else f"{kcal(item)} kcal")
                total.set_text(f"{sum(kcal(i) for i in items)} kcal together"
                               + (", an estimate still to come"
                                  if any(waiting(i) for i in items) else ""))
                for item, label in range_labels:
                    span = chat_actions.kcal_range(item)
                    label.set_text(f"probably {span[0]}–{span[1]} kcal" if span else "")

            range_labels: list = []

            for index, item in enumerate(items):
                new = not item.get("food_id")
                with ui.column().classes("w-full gap-0").style(
                        f"border-top:1px solid {theme.LINE};padding:6px 0"
                        if index else "padding:6px 0"):
                    # A new food has a photo and says where its values come from,
                    # and one from his library may have his photo, for this once:
                    # on a phone its amount then gets a line of its own, instead of
                    # squeezing those words into a strip.
                    with ui.row().classes("items-center w-full gap-2"
                                          + ("" if new or item.get("photo")
                                             else " no-wrap")):
                        shown = (_small(item["photo"]) if item.get("photo") else
                                 item["web_photo"]["thumb"] if item.get("web_photo")
                                 else _shop_photo(item))
                        if new and item.get("finding_photo") and is_open and not as_one:
                            ui.spinner(size="sm", color="primary").style(
                                "flex:0 0 auto").props(
                                'aria-label="Finding a photo"').mark(
                                f"ask-finding-photo-{index}")
                        elif shown and not as_one:
                            with ui.element("div").style(
                                    "position:relative;flex:0 0 auto"):
                                ui.image(shown).style(
                                    "width:40px;height:40px;border-radius:8px;"
                                    "object-fit:cover").props('alt="Its photo"').mark(
                                    f"ask-photo-{index}")
                                if is_open:
                                    ui.button(icon="close", on_click=lambda it=item: (
                                        it.pop("photo", None), it.pop("web_photo", None),
                                        _shop_photo(it) and it.pop("image", None),
                                        it.update(no_photo=True), draw())).props(
                                        'flat round dense size=xs color=grey-7 '
                                        'aria-label="Without the photo"').style(
                                        f"position:absolute;top:-8px;right:-8px;"
                                        f"background:{theme.PAPER}").mark(
                                        f"ask-no-photo-{index}")
                        with ui.column().classes("gap-0 grow").style(
                                "min-width:0" + (";flex-basis:170px" if new or item.get("photo")
                                                 else "")):
                            ui.label(chat_actions.named(item)).classes("text-sm").style(
                                "overflow-wrap:anywhere")
                            if not new and item.get("photo") and not as_one:
                                ui.label("With your photo, just this once").classes(
                                    "text-xs ph-muted").mark(f"ask-own-photo-{index}")
                            if new and item.get("values_from"):
                                ui.label("Not in your library · " + chat_actions.source_text(
                                    item)).classes("text-xs ph-muted").style(
                                    "overflow-wrap:anywhere")
                                lacks = chat_actions.missing_text(item)
                                if lacks:     # 0 on the card: say so
                                    ui.label(lacks).classes("text-xs").style(
                                        f"color:{theme.NOTE};overflow-wrap:anywhere"
                                    ).mark(f"ask-missing-{index}")
                            elif new and waiting(item):
                                with ui.row().classes("items-center gap-1 no-wrap"):
                                    ui.spinner(size="xs", color="primary").props(
                                        'aria-label="Estimating"')
                                    ui.label("Not in your library · estimating its "
                                             "values…").classes("text-xs ph-muted").mark(
                                        f"ask-estimating-{index}")
                            elif new and not item.get("new"):
                                ui.label("Not in your library · its values could not "
                                         "be estimated: leave it out, or ask again"
                                         ).classes("text-xs").style(
                                    f"color:{theme.WARN};overflow-wrap:anywhere").mark(
                                    f"ask-no-estimate-{index}")
                            elif new:
                                by = item.get("estimated_by")
                                ui.label("Not in your library · estimated by Claude"
                                         + (f" ({by})" if by else "")).classes(
                                    "text-xs").style(f"color:{theme.NOTE}")
                                # how far off it may be, for the grams on the card
                                range_labels.append((item, ui.label().classes(
                                    "text-xs ph-muted").mark(f"ask-range-{index}")))
                        with ui.row().classes("items-center no-wrap gap-2").style(
                                "flex:0 0 auto;margin-left:auto"):
                            if is_open:
                                def set_grams(e, it=item) -> None:
                                    try:
                                        it["grams"] = float(e.value or 0)
                                    except (TypeError, ValueError):
                                        it["grams"] = 0.0
                                    recount()
                                ui.number(value=item["grams"], step=5).props(
                                    'dense outlined suffix=g aria-label="Grams"').classes(
                                    "ph-num").style("width:96px;flex:0 0 auto").on_value_change(
                                    set_grams).mark(f"ask-grams-{index}")
                            else:
                                ui.label(f'{fmt(item["grams"], "g")} g').classes(
                                    "ph-num text-xs ph-muted").style("white-space:nowrap")
                            kcal_labels.append(ui.label().classes(
                                "ph-num text-xs ph-muted").style(
                                "white-space:nowrap;min-width:58px;text-align:right"))
                            if is_open:
                                ui.button(icon="close", on_click=lambda i=index: leave_out(i)
                                          ).props('flat round dense color=grey-7 '
                                                  'aria-label="Leave this one out"').mark(
                                    f"ask-leave-{index}")
                    if is_open and (new or proposal.get("from_photo")):
                        # One tap for a smaller or larger portion than the chat
                        # took: the amount of something eaten out is a guess.
                        # And how many of them: he takes a photo of one and eats
                        # three (25 December), also of a food he has already.
                        times = chat_actions.times_of(item)
                        with ui.row().classes("gap-1 w-full items-center").style(
                                "margin-top:4px"):
                            ui.label("Portion").classes("text-xs ph-muted")
                            one = item.setdefault("base_one", item["grams"] / times)
                            for text, factor in SIZES if new else ():
                                grams = round(_size(one, factor) * times, 1)
                                on = abs((item["grams"] or 0) - grams) < 0.05
                                ui.button(text, on_click=lambda g=grams, it=item: (
                                    it.update(grams=g), draw())).props(
                                    "no-caps dense size=sm " + (
                                        "unelevated color=primary" if on
                                        else "flat color=primary")).style(
                                    "padding:0 8px;border-radius:10px").mark(
                                    f"ask-size-{text.lower()}-{index}")
                            with ui.row().classes("gap-1 no-wrap items-center").style(
                                    "margin-left:auto"):
                                for icon, by, name in (("remove", -1, "One less"),
                                                       ("add", 1, "One more")):
                                    if by == 1:
                                        ui.label(f"{times}×").classes(
                                            "ph-num text-sm").style(
                                            "min-width:28px;text-align:center").mark(
                                            f"ask-times-{index}")
                                    ui.button(icon=icon, on_click=lambda n=times + by, it=item: (
                                        chat_actions.set_times(it, n), draw())).props(
                                        f'outline round dense size=sm color=primary '
                                        f'aria-label="{name}"').mark(
                                        f"ask-{icon}-one-{index}").set_enabled(
                                        1 <= times + by <= chat_actions.MAX_TIMES)
                    if new and is_open and not as_one:
                        choice = item.get("choice")
                        if _offers_variation(item):
                            # the chat saw it is another kind of one of his products
                            _variation_switch(item, f"ask-variation-{index}")
                        with ui.row().classes("gap-2 no-wrap").style("margin-top:4px"):
                            for value, text, marker in (
                                    ("once", "Just this once", "ask-once"),
                                    ("library", "Into my library", "ask-library")):
                                on = choice == value
                                ui.button(text, icon="check" if on else None,
                                          on_click=lambda v=value, i=index: decide(i, v)
                                          ).props("no-caps dense " + (
                                              "unelevated color=primary" if on
                                              else "outline color=primary")).style(
                                    "padding:0 10px;border-radius:10px").mark(
                                    f"{marker}-{index}")
            total = ui.label().classes("ph-num text-xs").style("margin-top:2px")
            recount()

            def leave_out(index: int) -> None:
                items.pop(index)
                if not items:
                    message["proposal_state"] = "cancelled"
                draw()

            async def decide(index: int, value: str) -> None:
                item = items[index]
                if value == "once":
                    item["choice"] = "once"
                    draw()
                    return
                # Into the library: check it in the food form; only its Save
                # adds the food, and then this line logs that food.
                food = {"source": "manual", **item["new"], "name": item["name"],
                        "image_path": await _image_for(item),
                        "serving_grams": chat_actions.portion_of(item)}

                def saved(food_id: int) -> None:
                    _joined(db, item, food_id)
                    saved_food = db.get_food(food_id) or {}
                    item.update(food_id=food_id, choice="library",
                                name=variation_label(saved_food) if saved_food
                                else item["name"],
                                kcal_per_100=saved_food.get("energy_kcal",
                                                            item["kcal_per_100"]))
                    item.pop("photo", None)      # it went into the form: the food's now
                    draw()
                group_id, title = _as_variation(db, item)
                with panel, ui.dialog().props("persistent") as form:
                    _food_form(db, form, None, food, lambda: None, title,
                               kind="estimate" if food.get("is_estimate", 1)
                               else "product", group_id=group_id, on_id=saved)
                form.open()

            async def add() -> None:
                if message.get("proposal_state", "open") != "open":
                    return
                for item in items:
                    if not 0 < (item["grams"] or 0) <= chat_actions.MAX_GRAMS:
                        ui.notify(f'Check the amount of {item["name"]}: more than 0 '
                                  f"and at most {chat_actions.MAX_GRAMS:.0f} g.",
                                  type="warning")
                        return
                    if (not item.get("food_id") and item.get("choice") != "once"
                            and not proposal.get("as_one")):
                        ui.notify(f'{item["name"]} is not in your library: log it '
                                  "just this once, or put it into your library first.",
                                  type="warning")
                        return
                if proposal.get("as_one") and not str(
                        proposal.get("together_name") or "").strip():
                    ui.notify("Give the product a name.", type="warning")
                    return
                message["proposal_state"] = "adding"      # one tap, one add
                for _ in range(ESTIMATE_WAIT * 5):        # the estimate is on its way
                    if not proposal.get("estimating"):
                        break
                    await asyncio.sleep(0.2)
                missing = next((i["name"] for i in items
                                if not i.get("food_id") and not i.get("new")), None)
                if missing:
                    message["proposal_state"] = "open"
                    ui.notify(f"{missing} has no values yet: leave it out, or ask "
                              "again.", type="warning")
                    draw()
                    return
                if proposal.get("as_one"):
                    proposal["image_path"] = "" if proposal.get("no_photo") else \
                        await _image_for({"photo": _his_photo(proposal),
                                          "web_photo": proposal.get("web_photo"),
                                          "web_box": proposal.get("web_box")})
                for item in items:
                    if item.get("choice") == "once" and not proposal.get("as_one"):
                        item["image_path"] = await _image_for(item)
                    elif item.get("food_id") and item.get("photo") and (
                            not proposal.get("as_one")):
                        item["entry_photo"] = labels.as_upload(item["photo"])
                if message.get("proposal_state") != "adding":
                    return
                # what it comes instead of, as it was: for the Undo on the day
                was = [snap for snap in (db.entry_snapshot(r["entry_id"])
                                         for r in proposal.get("replaces") or []) if snap]
                new_ids = chat_actions.apply(db, proposal)
                message["proposal_state"] = "added"
                _photos_after_add(db, proposal, new_ids)
                if panel.is_deleted:
                    return
                with panel:        # this button may have been redrawn meanwhile
                    to_the_day(day, new_ids, was=was)

            def cancel() -> None:
                message["proposal_state"] = "cancelled"
                draw()

            if is_open:
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:6px"):
                    ui.button("Cancel", on_click=cancel).props(
                        "flat no-caps dense color=grey-7").mark("ask-cancel")
                    ui.button("Add", icon="check", on_click=add, color=None).props(
                        "unelevated no-caps dense").style(
                        f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:12px;"
                        "padding:2px 14px").mark("ask-add")
            else:
                ui.label("Added to your log." if state == "added"
                         else "Replaced by the newer proposal below."
                         if state == "replaced"
                         else "Cancelled, nothing was added.").classes(
                    "text-xs").style(
                    f"color:{theme.GOOD if state == 'added' else theme.MUTED};"
                    "margin-top:4px")

    def remember_card(message: dict) -> None:
        """A line the chat would remember for later conversations. Only his
        tap keeps it: it then goes into About you (Settings → Assistant),
        where he can read and change it."""
        state = message.get("remember_state", "open")       # open | saved | no
        with ui.element("div").classes("w-full").style(
                f"border:1px solid {theme.LINE};border-radius:16px;"
                f"padding:10px 12px;margin-top:8px;background:{theme.PAPER}"
                ).mark("ask-remember"):
            ui.label("Remember this?").classes("text-sm").style("font-weight:600")
            ui.label(message["remember"]).classes("text-sm").style(
                "overflow-wrap:anywhere")

            def keep_it() -> None:
                if message.get("remember_state", "open") != "open":
                    return
                if not settings.remember(db, message["remember"]):
                    ui.notify("About you is full: make room in Settings → Assistant.",
                              type="warning")
                    return
                message["remember_state"] = "saved"
                draw()

            def no() -> None:
                message["remember_state"] = "no"
                draw()

            if state == "open":
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:6px"):
                    ui.button("No", on_click=no).props(
                        "flat no-caps dense color=grey-7").mark("ask-remember-no")
                    ui.button("Remember", icon="bookmark_add", on_click=keep_it,
                              color=None).props("unelevated no-caps dense").style(
                        f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:12px;"
                        "padding:2px 14px").mark("ask-remember-yes")
            else:
                ui.label("Remembered: it is in About you (Settings → Assistant)."
                         if state == "saved" else "Not remembered.").classes(
                    "text-xs").style(
                    f"color:{theme.GOOD if state == 'saved' else theme.MUTED};"
                    "margin-top:4px")

    def changes_card(message: dict) -> None:
        """Changes to entries already logged, each spelled out as it will be.
        Nothing changes until Apply."""
        changes = message["changes"]["changes"]
        state = message.get("changes_state", "open")      # open | applied | cancelled
        with ui.element("div").classes("w-full").style(
                f"border:1px solid {theme.LINE};border-radius:16px;"
                f"padding:10px 12px;margin-top:8px;background:{theme.PAPER}"
                ).mark("ask-changes"):
            ui.label("Change in your log").classes("text-sm").style("font-weight:600")
            for c in changes:
                with ui.row().classes("w-full items-baseline gap-2 no-wrap"):
                    ui.icon(_CHANGE_ICONS[c["action"]]).style(
                        f"color:{theme.WARN if c['action'] == 'remove' else theme.PRIMARY};"
                        "font-size:16px;flex:0 0 auto;align-self:center")
                    ui.label(_change_text(c)).classes("text-sm grow").style(
                        "overflow-wrap:anywhere").mark("ask-change-line")

            def apply() -> None:
                if message.get("changes_state", "open") != "open":
                    return
                try:
                    chat_actions.apply_changes(db, message["changes"])
                except Exception as problem:      # an entry gone meanwhile, say
                    ui.notify(f"Could not change it: {problem}", type="warning")
                    return
                message["changes_state"] = "applied"
                ui.notify("Changed", type="positive")
                now_on = {c["entry_id"]: c.get("day_after") or c["day"] for c in changes}
                day = now_on[changes[0]["entry_id"]]
                to_the_day(day, [c["entry_id"] for c in changes if c["action"] != "remove"
                                 and now_on[c["entry_id"]] == day])

            def cancel() -> None:
                message["changes_state"] = "cancelled"
                draw()

            if state == "open":
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:6px"):
                    ui.button("Cancel", on_click=cancel).props(
                        "flat no-caps dense color=grey-7").mark("ask-changes-cancel")
                    ui.button("Apply", icon="check", on_click=apply, color=None).props(
                        "unelevated no-caps dense").style(
                        f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:12px;"
                        "padding:2px 14px").mark("ask-changes-apply")
            else:
                ui.label("Changed in your log." if state == "applied"
                         else "Cancelled, nothing was changed.").classes(
                    "text-xs").style(
                    f"color:{theme.GOOD if state == 'applied' else theme.MUTED};"
                    "margin-top:4px")

    def meal_card(message: dict) -> None:
        """A meal from a recipe, made of library foods. Nothing is saved until
        you save it in the meal builder, where everything can be changed."""
        meal = message["meal"]
        state = message.get("meal_state", "open")      # open | saved | cancelled
        with ui.element("div").classes("w-full").style(
                f"border:1px solid {theme.LINE};border-radius:16px;"
                f"padding:10px 12px;margin-top:8px;background:{theme.PAPER}"
                ).mark("ask-meal"):
            portions = meal["portions"]
            ui.label(f'New meal: {meal["name"]}').classes("text-sm").style(
                "font-weight:600;overflow-wrap:anywhere")
            ui.label(f'{fmt(portions, "g")} portion{"s" if portions != 1 else ""} · '
                     f'{meal["kcal_per_portion"]} kcal each').classes(
                "ph-num text-xs ph-muted")
            for item in meal["ingredients"]:
                ui.label(f'{item["name"]}, {fmt(item["grams"], "g")} g').classes(
                    "text-xs").style("overflow-wrap:anywhere")
            if meal["missing"]:
                ui.label("Not in your library yet: " + ", ".join(meal["missing"])
                         + ". Add them first, or leave them out.").classes(
                    "text-xs").style(f"color:{theme.NOTE}").mark("ask-meal-missing")

            def saved(meal_id: int) -> None:
                message["meal_state"] = "saved"
                message["meal_id"] = meal_id
                draw()

            def check() -> None:
                if message.get("meal_state", "open") != "open":
                    return
                prefill = {"name": meal["name"], "serving_label": meal["portion_name"],
                           "recipe_portions": portions,
                           "components": [{"food_id": i["food_id"], "grams": i["grams"]}
                                          for i in meal["ingredients"]]}
                with panel:
                    _meal_dialog(db, None, lambda: None, prefill=prefill, on_id=saved)

            def cancel() -> None:
                message["meal_state"] = "cancelled"
                draw()

            if state == "open":
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:6px"):
                    ui.button("Cancel", on_click=cancel).props(
                        "flat no-caps dense color=grey-7").mark("ask-meal-cancel")
                    ui.button("Check and save", icon="edit_note", on_click=check,
                              color=None).props("unelevated no-caps dense").style(
                        f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:12px;"
                        "padding:2px 14px").mark("ask-meal-check")
            elif state == "saved":
                with ui.row().classes("w-full items-center gap-2 no-wrap").style(
                        "margin-top:4px"):
                    ui.label("Saved in your library.").classes("text-xs grow").style(
                        f"color:{theme.GOOD}")
                    ui.button("Open", on_click=lambda: ui.navigate.to(
                        f'/food/{message["meal_id"]}')).props(
                        "flat no-caps dense color=primary").mark("ask-meal-open")
            else:
                ui.label("Cancelled, nothing was saved.").classes("text-xs").style(
                    f"color:{theme.MUTED};margin-top:4px")

    def food_card(message: dict) -> None:
        """A new food the assistant filled in. Nothing is saved until you
        save it in the food form, where every value can be checked first."""
        food = message["new_food"]
        state = message.get("new_food_state", "open")      # open | saved | cancelled
        estimate = bool(food["is_estimate"])
        with ui.element("div").classes("w-full").style(
                f"border:1px solid {theme.LINE};border-radius:16px;"
                f"padding:10px 12px;margin-top:8px;background:{theme.PAPER}"):
            by = food.get("estimated_by")
            ui.label(("New food: an estimate" + (f" ({by})" if by else ""))
                     if estimate else "New food").classes(
                "text-sm").style("font-weight:600")
            with ui.row().classes("items-center w-full no-wrap gap-2"):
                if message.get("photo"):          # his, for its form and its picture
                    ui.image(_small(message["photo"])).style(
                        "width:40px;height:40px;border-radius:8px;flex:0 0 auto;"
                        "object-fit:cover").props('alt="Its photo"').mark("ask-food-photo")
                elif food.get("image"):
                    # the shop's photo (its product page): it becomes the food's
                    food_thumb({"image_path": food["image"], "name": food["name"]},
                               size=40)
                ui.label(food["name"] + (f' · {food["brand"]}' if food["brand"] else "")
                         ).classes("text-sm").style("overflow-wrap:anywhere")
            if food.get("price") and food.get("price_grams"):
                shop = SHOPS.get(food.get("shop", ""))
                ui.label(f'€ {food["price"]:.2f} for {fmt(food["price_grams"], "g")} g'
                         + (f" at {shop.name}" if shop else "")).classes(
                    "ph-num text-xs ph-muted").mark("ask-food-price")
            ui.label(f'Per 100 g: {fmt(food["energy_kcal"], "kcal")} kcal · '
                     f'protein {fmt(food["protein_g"], "g")} g · '
                     f'carbs {fmt(food["carbs_g"], "g")} g · '
                     f'fat {fmt(food["fat_g"], "g")} g').classes(
                "ph-num text-xs ph-muted")
            ui.label(f'sugar {fmt(food["sugar_g"], "g")} g · '
                     f'saturated fat {fmt(food["saturated_g"], "g")} g · '
                     f'fiber {fmt(food["fiber_g"], "g")} g · '
                     f'salt {fmt(food["salt_g"], "g")} g').classes(
                "ph-num text-xs ph-muted")
            lacks = chat_actions.missing_text(food)
            if lacks and not estimate:        # 0 in the form: say so
                ui.label(lacks).classes("text-xs").style(
                    f"color:{theme.NOTE};overflow-wrap:anywhere").mark("ask-food-missing")
            if estimate:
                ui.label("Claude's estimate, not from a label. It is saved as an "
                         "estimate, so it stays out of the leaderboards and "
                         "Plan a day.").classes(
                    "text-xs").style(f"color:{theme.NOTE}")

            def saved(food_id: int) -> None:
                _joined(db, food, food_id)
                message["new_food_state"] = "saved"
                message["new_food_id"] = food_id
                group = (db.get_food(food_id) or {}).get("group_name")
                if group:
                    message["new_food_product"] = group
                draw()

            def check() -> None:
                if message.get("new_food_state", "open") != "open":
                    return
                prefill = {"source": "manual", **food,
                           "image_path": labels.as_upload(message["photo"])
                           if message.get("photo") else food.get("image", "")}
                group_id, title = _as_variation(db, food)
                with panel, ui.dialog().props("persistent") as form:
                    _food_form(db, form, None, prefill, lambda: None, title,
                               kind="estimate" if estimate else "product",
                               group_id=group_id, on_id=saved)
                form.open()

            def cancel() -> None:
                message["new_food_state"] = "cancelled"
                draw()

            if state == "open" and _offers_variation(food):
                _variation_switch(food, "ask-food-variation")
            if state == "open":
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:6px"):
                    ui.button("Cancel", on_click=cancel).props(
                        "flat no-caps dense color=grey-7").mark("ask-food-cancel")
                    ui.button("Check and save", icon="edit_note", on_click=check,
                              color=None).props("unelevated no-caps dense").style(
                        f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:12px;"
                        "padding:2px 14px").mark("ask-food-check")
            elif state == "saved":
                with ui.row().classes("w-full items-center gap-2 no-wrap").style(
                        "margin-top:4px"):
                    product = message.get("new_food_product")
                    ui.label("Saved in your library" + (
                        f", as a variation of {product}." if product else ".")).classes(
                        "text-xs grow").style(f"color:{theme.GOOD}")
                    ui.button("Open", on_click=lambda: ui.navigate.to(
                        f'/food/{message["new_food_id"]}')).props(
                        "flat no-caps dense color=primary").mark("ask-food-open")
            else:
                ui.label("Cancelled, nothing was saved.").classes("text-xs").style(
                    f"color:{theme.MUTED};margin-top:4px")

    def picture_card(message: dict) -> None:
        """His photo for a food that is in his log or library already: it
        becomes its picture only with his tap. A food he logged from his
        library: the picture of that entry, or, with the other button, of the
        food itself."""
        picture = message["picture"]
        state = message.get("picture_state", "open")      # open | saved | no
        photo = picture.get("photo")                 # not in a conversation kept
        with ui.element("div").classes("w-full").style(
                f"border:1px solid {theme.LINE};border-radius:16px;"
                f"padding:10px 12px;margin-top:8px;background:{theme.PAPER}"
                ).mark("ask-picture"):
            with ui.row().classes("items-center w-full no-wrap gap-3"):
                if photo:
                    ui.image(_small(photo)).style(
                        "width:56px;height:56px;border-radius:12px;flex:0 0 auto;"
                        "object-fit:cover").props('alt="Your photo"')
                ui.label(f'Your photo for {picture["name"]}').classes("text-sm").style(
                    "font-weight:600;overflow-wrap:anywhere")

            from_library = bool(picture.get("entry_id") and picture.get("food_id"))

            def use_it(this_entry: bool = from_library) -> None:
                if message.get("picture_state", "open") != "open":
                    return
                entry_id, food_id = picture.get("entry_id"), picture.get("food_id")
                if entry_id:
                    logged = db.entries_by_id([entry_id]).get(entry_id, {}).get("food_id")
                    food_id = logged and (food_id or logged)
                if not food_id:
                    ui.notify(f'{picture["name"]} is no longer in your log.', type="warning")
                    return
                if this_entry:
                    db.set_entry_photo(entry_id, labels.as_upload(photo))
                else:
                    db.set_food_photo(food_id, labels.as_upload(photo))
                picture["just_once"] = this_entry
                message["picture_state"] = "saved"
                if picture.get("day"):
                    to_the_day(picture["day"], [entry_id])
                else:
                    draw()

            def no() -> None:
                message["picture_state"] = "no"
                draw()

            if state == "open" and photo:
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:6px"):
                    ui.button("No", on_click=no).props(
                        "flat no-caps dense color=grey-7").mark("ask-picture-no")
                    if from_library:
                        ui.button("Always", on_click=lambda: use_it(False)).props(
                            "flat no-caps dense color=primary").mark("ask-picture-always")
                    ui.button("Just this once" if from_library else "Use this photo",
                              icon="check", on_click=lambda: use_it(), color=None).props("unelevated no-caps dense").style(
                        f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:12px;"
                        "padding:2px 14px").mark("ask-picture-use")
            else:
                ui.label("Its picture, just this once." if state == "saved"
                         and picture.get("just_once") else
                         "This is its picture now." if state == "saved"
                         else "Not used.").classes("text-xs").style(
                    f"color:{theme.GOOD if state == 'saved' else theme.MUTED};"
                    "margin-top:4px")

    def to_the_day(day: str, ids: list[int], **added) -> None:
        """Show what a card did: the chat goes away and that day's page opens
        at these lines (``take_just_added``, pages/today.py)."""
        _store()["open"] = False
        leave_just_added(day, ids, **added)
        ui.navigate.to(f"/today/{day}")

    def show_status(state: dict) -> None:
        """On the chat button: a spinner while an answer is on its way, then
        a dot while it is unseen. Takes the state, so it also works while the
        socket is away for a moment: the change goes out when it is back."""
        # a card's values still coming count as the answer still coming
        busy = bool(state.get("busy") or state.get("estimating"))
        unread = bool(state.get("unread") or state.get("unread_elsewhere"))
        busy_ring.set_visibility(busy)
        unread_dot.set_visibility(unread and not busy)
        label = BUSY_LABEL if busy else UNREAD_LABEL if unread else LAUNCHER_LABEL
        launcher.props(f'aria-label="{label}"')

    def seen() -> None:
        """The browser says the open chat is on his screen (``watch``)."""
        state = _store()
        if state["open"] and state.get("conversation_id"):
            try:
                if unread_conversation(db) == state["conversation_id"]:
                    set_unread(db, "")
            except Exception as problem:      # a dot too many never breaks the chat
                print(f"chat: could not mark it as seen: {problem}")

    def watch() -> None:
        """Ask the browser to say when the open chat is really looked at: now,
        or once the app is back on the screen. An open chat on a phone that
        put the app away shows nobody the answer."""
        ui.run_javascript(_SEEN_JS)

    def look_for_unread(state: dict, waiting: str | None = None) -> None:
        """An answer he has not seen, from another tab or from before the
        server started: the dot here too. ``waiting``: its conversation, when
        that has been looked up already."""
        try:
            waiting = unread_conversation(db) if waiting is None else waiting
        except Exception:
            waiting = ""
        state["unread_elsewhere"] = bool(
            waiting and waiting != state.get("conversation_id"))

    def open_unread(state: dict) -> None:
        """The conversation with the answer he has not seen, in this chat."""
        if state["busy"]:
            return
        try:
            waiting = unread_conversation(db)
            if waiting and waiting != state.get("conversation_id"):
                if not open_kept(waiting, missing=""):
                    set_unread(db, "")        # no longer kept
        except Exception as problem:
            print(f"chat: could not open the unread conversation: {problem}")

    def answered_elsewhere() -> None:
        """An answer came in another tab, perhaps the one the phone had before
        it opened the app anew: the dot, or the answer itself in a chat that
        is open here with nothing in it."""
        if panel.is_deleted:
            return
        told["it"] = True
        if not client.has_socket_connection:
            missed["it"] = True
            return
        with panel:
            state = _store()
            if state["open"] and not state["messages"]:
                open_unread(state)
                watch()
            elif not state["open"]:
                look_for_unread(state)
                show_status(state)
    client.ph_ask_elsewhere = answered_elsewhere

    def answered() -> None:
        """An answer came to a question asked on another page of this tab (he
        moved on while it was coming): in the panel when that is open here,
        else as the dot on the button."""
        if panel.is_deleted:
            return
        if not client.has_socket_connection:
            missed["it"] = True
            return
        with panel:
            state = _store()
            if state["open"]:
                draw()
                watch()
            show_status(state)
    client.ph_ask_answered = answered

    def show(unread: bool = True, tapped: bool = True) -> None:
        """Open the chat; with ``unread`` in the conversation that has an
        answer he has not seen, if there is one, instead of an empty chat.
        ``tapped``: he opened it himself, so he is looking."""
        state = _store()
        state["open"] = True
        if unread:
            open_unread(state)
        history_page.set_visibility(False)
        state.pop("unread", None)
        state.pop("unread_elsewhere", None)
        show_status(state)
        with timing.timed(f"chat opened on the server ({len(state['messages'])} "
                          "messages)"):
            panel.set_visibility(True)
            launcher.set_visibility(False)
            pick_up()
            draw()
        if tapped:
            seen()
        else:
            watch()

    def put_away() -> None:
        _store()["open"] = False
        history_page.set_visibility(False)
        panel.set_visibility(False)
        launcher.set_visibility(True)

    def start_over() -> None:
        state = _store()
        if state["busy"]:
            return
        seen()                                 # before it is another conversation
        state["messages"] = []
        state.pop("last_photos", None)
        state.pop("conversation_id", None)     # the next question starts a new one
        state.pop("kept", None)
        draw()

    def without_ai(question: str) -> chat.Reply | None:
        """The card for a simple message, or None: then Claude answers."""
        try:
            return chat_simple.answer(db, question, _store()["messages"], here["path"])
        except Exception as problem:            # never in the way of the chat
            print(f"chat: not read without AI: {type(problem).__name__}: {problem}")
            return None

    async def send(text: str | None = None) -> None:
        state = _store()
        tab = client.tab_id           # gone from the client once he leaves this page
        if coming["n"] > 0 and not state["busy"] and not await all_here():
            return
        question = (text if text is not None else box.value or "").strip()
        fresh = list(state.get("photos") or [])
        if fresh and not question:
            question = chat_photos.question_for(len(fresh), state["messages"])
        if not question or state["busy"]:
            return
        box.value = ""
        strong = strongest["on"]
        set_strongest(False)                      # for this one message
        state.pop("photos", None)
        photos = chat_photos.going_along(state.get("last_photos") or [], fresh,
                                         state["messages"])
        state["last_photos"] = photos             # they go along with follow-ups too
        earlier = _history(state["messages"])
        foods = chat_photos.foods_here(state["messages"])
        waiting_card = chat_simple.still_open(state["messages"], here["path"])
        # "Nog een banaan", "3 pannenkoeken gisteren": from his library, at once
        # and for free. What that does not understand goes to Claude.
        # So does a message he wants the strongest model for.
        reply = None if fresh or strong else without_ai(question)
        state["messages"].append({"role": "user", "text": question, "path": here["path"],
                                  **({"strongest": True} if strong else {}),
                                  **({"photos": [_small(p) for p in fresh]}
                                     if fresh else {})})
        if reply is None:
            state["busy"] = True
            draw()
            show_status(state)          # the spinner, should he put the chat away
            try:
                reply = await chat.ask(db, earlier, question, photos=photos, foods=foods,
                                       where=chat.where_text(here["path"], here["detail"]),
                                       added=added_so_far(state["messages"]),
                                       estimate_later=True, strongest=strong,
                                       waiting=waiting_card)
            except Exception as problem:        # chat.ask should not raise; be sure
                reply = chat.Reply(f"Something went wrong: {problem}", error=True)
        # Into the stored conversation first: if you moved to another page
        # while waiting, the answer is there when you open the panel again.
        if reply.proposal:
            # a new proposal replaces one still waiting: never two to add
            for m in state["messages"]:
                if m.get("proposal") and m.get("proposal_state", "open") == "open":
                    m["proposal_state"] = "replaced"
        # A photo of his can become the picture of a food that is not in the
        # library yet, when it shows that food: a photo of just its label does
        # not, and such a food gets one found online (find_photos), as without
        # a photo. A cross on the card leaves either out.
        # A supermarket's own product keeps the shop's photo (chat_photos.his_for).
        chat_photos.hand_out(photos, [p for p in (reply.proposal, *reply.more) if p])
        if photos and not reply.without_ai:       # its lines ask how many he had
            for card in (reply.proposal, *reply.more):
                if card:
                    card["from_photo"] = True
        his_photo = chat_photos.his_for(photos, reply.new_food or {})
        state["messages"].append({
            "role": "assistant", "text": reply.text, "error": reply.error,
            "lookups": [[n, a] for n, a in reply.lookups], "cost": reply.cost,
            "proposal": reply.proposal, "new_food": reply.new_food,
            "changes": reply.changes, "meal": reply.meal, "remember": reply.remember,
            **({"without_ai": True} if reply.without_ai else {}),
            **({"strongest": True} if strong else {}),
            # without it, the food gets a photo by itself when saved (auto_photo)
            **({"photo": his_photo} if his_photo else {})})
        answered = len(state["messages"]) - 1
        for other in reply.more:          # he named several days: a card per day
            state["messages"].append({"role": "assistant", "text": "", "error": False,
                                      "lookups": [], "cost": 0.0, "proposal": other})
        if reply.picture:                 # his photo for a food on an earlier card
            chat_photos.give(state["messages"], answered, reply.picture["name"],
                             chat_photos.numbered(photos, reply.picture["photo_number"]))
        state["busy"] = False
        if not state["open"]:
            state["unread"] = True      # put away while it answered: a dot on the button
        # The card's values may still be coming: the button keeps its
        # spinner until they are in, and the dot comes then (18 December).
        # The stored copies: the tab's store keeps its own (observable) copy.
        answers = state["messages"][answered:answered + 1 + len(reply.more)]
        waiting = False
        for message in answers:
            if reply.finish and (message.get("proposal") or {}).get("estimating"):
                waiting = True
                message["proposal"]["estimate_id"] = uuid.uuid4().hex
                _AT_WORK.add(message["proposal"]["estimate_id"])
        if waiting:
            state["estimating"] = state.get("estimating", 0) + 1

        if not reply.without_ai:          # that one was there at his tap
            keep(state)                   # also when no page is there to draw it
            try:
                set_unread(db, state.get("conversation_id") or "")
            except Exception as problem:
                print(f"chat: could not mark it as unread: {problem}")
        tell_the_tab(state, tab)
        # Their values are estimated whether or not he is still there: it used
        # to stop here when the phone had put the app away, and the card then
        # waited for values that never came (25 December).
        jobs = [fill_in(state, tab, answers, reply.finish)] if waiting else []
        if client.has_socket_connection and not panel.is_deleted:
            with panel:
                draw()
                if state["open"]:
                    watch()
            jobs += [job(message["proposal"]) for message in answers
                     for job in (find_photos, find_whole_photo) if message.get("proposal")]
        else:
            missed["it"] = True
        await asyncio.gather(*jobs)

    # Something changed while the phone had put the app away: drawn when the
    # connection is back (without one there is no tab to read it from).
    missed = {"it": False}
    told = {"it": False}          # another tab said that an answer came

    def redraw() -> None:
        if panel.is_deleted:
            return
        if not client.has_socket_connection:
            missed["it"] = True
            return
        with panel:
            draw()

    def back_again() -> None:
        if missed["it"] and not panel.is_deleted:
            missed["it"] = False
            with panel:
                state = _store()
                if state["open"]:
                    draw()
                    watch()
                else:
                    look_for_unread(state)
                show_status(state)
    client.on_connect(back_again)

    def tell_the_tab(state: dict, tab: str | None) -> None:
        """Show it on this page's button and on the other pages of the app:
        he may be on another page of this tab by now, or in a new tab."""
        if not panel.is_deleted:
            show_status(state)
        for other in list(Client.instances.values()):
            if other is client:
                continue
            same = tab is not None and other.tab_id == tab
            if tell := getattr(other, "ph_ask_answered" if same
                               else "ph_ask_elsewhere", None):
                tell()

    async def fill_in(state: dict, tab: str | None, cards: list[dict], finish) -> None:
        """The values of the new foods on ``cards`` (messages from the store),
        after the cards are up: each line as soon as its own values are in
        (``finish(card, progress=)``), then the dot. ``state["estimating"]``
        counts this one already."""
        async def one(message: dict) -> None:
            card = message.get("proposal") or {}
            if not card.get("estimating"):
                return
            try:
                _, dollars = await finish(card, progress=redraw)
            except Exception as problem:      # finish should not raise; be sure
                card.pop("estimating", None)
                card["estimate_failed"] = str(problem)
                dollars = 0.0
            finally:
                _AT_WORK.discard(card.get("estimate_id"))
            message["cost"] = (message.get("cost") or 0.0) + dollars
            redraw()

        try:
            await asyncio.gather(*(one(message) for message in cards))
        finally:
            state["estimating"] = max(0, state.get("estimating", 1) - 1)
            if not state["open"]:
                state["unread"] = True   # put away meanwhile: now the dot
            try:
                # nobody opened it yet: then what is kept gets the values too
                if unread_conversation(db) == state.get("conversation_id"):
                    keep(state)
            except Exception as problem:
                print(f"chat: could not keep the values: {problem}")
            tell_the_tab(state, tab)

    def pick_up() -> None:
        """Cards still waiting for values that nobody is estimating any more
        (the server stopped meanwhile, or a kept conversation is opened):
        estimated now, instead of waiting for ever."""
        state = _store()
        question = ""
        for message in state["messages"]:
            if message["role"] == "user":
                question = message["text"]
            card = message.get("proposal") or {}
            if (not card.get("estimating") or card.get("estimate_id") in _AT_WORK
                    or message.get("proposal_state", "open") != "open"):
                continue
            card["estimate_id"] = uuid.uuid4().hex
            _AT_WORK.add(card["estimate_id"])
            state["estimating"] = state.get("estimating", 0) + 1
            background_tasks.create(
                fill_in(state, client.tab_id, [message], functools.partial(
                    chat.fill_in_again, db, question=question,
                    photos=list(state.get("last_photos") or []))),
                name="values for a card that was left waiting")

    async def find_whole_photo(proposal: dict) -> None:
        """A photo for the whole, when it is logged as one product and there
        is no photo from the chat: found online for its name."""
        if (not proposal.get("as_one") or proposal.get("no_photo")
                or proposal.get("web_photo") or proposal.get("finding_photo")
                or _his_photo(proposal) or not chat.available()):
            return
        proposal["finding_photo"] = True
        if client.has_socket_connection and not panel.is_deleted:
            with panel:
                draw()
        try:
            found = await photopick.find(db, {"name": proposal.get("together_name", "")})
        except Exception:  # noqa: BLE001 - a photo is a nicety
            found = None
        proposal.pop("finding_photo", None)
        if found is not None and found.pick.index is not None:
            proposal["web_photo"] = found.photos[found.pick.index]
            proposal["web_box"] = list(found.pick.box) if found.pick.box else None
        if client.has_socket_connection and not panel.is_deleted:
            with panel:
                draw()

    async def find_photos(proposal: dict) -> None:
        """A photo for each new food on the card that has none (not the chat's
        own photo, which it has only when that photo shows it): found online,
        Claude's pick, cropped as Claude suggests when it is used. The cross
        on the card leaves it off. Not while the card is as one product: then
        only the whole gets a photo (find_whole_photo), and the parts get
        theirs when he switches that off (18 December)."""
        if proposal.get("as_one"):
            return
        wanted = [i for i in [i for i in proposal["items"] if not i.get("food_id")
                              and not i.get("photo") and not _shop_photo(i)  # the shop's
                              and not i.get("image_path")][:CARD_PHOTOS]   # last time's
                  # switched off a second time: not again what has one or is coming
                  if not (i.get("web_photo") or i.get("finding_photo")
                          or i.get("no_photo"))]
        if not wanted or not chat.available():
            return
        for item in wanted:
            item["finding_photo"] = True
        if not panel.is_deleted:
            with panel:
                draw()
        found = await asyncio.gather(*(photopick.find(db, {
            "name": i["name"],
            "brand": (i.get("new") or {}).get("brand") or i.get("brand", ""),
            "source": (i.get("new") or {}).get("source", ""),
            "product_id": (i.get("new") or {}).get("product_id", ""),
            "page": _values_page(i)}) for i in wanted),
            return_exceptions=True)
        for item, result in zip(wanted, found):
            item.pop("finding_photo", None)
            if isinstance(result, photopick.Found) and result.pick.index is not None:
                item["web_photo"] = result.photos[result.pick.index]
                item["web_box"] = list(result.pick.box) if result.pick.box else None
        if client.has_socket_connection and not panel.is_deleted:
            with panel:
                draw()

    async def heard(e) -> None:
        """He has stopped speaking. His words are in the question box already,
        after what it held before them (``before``): _VOICE_JS put them there
        while he spoke. He reads them back (and changes them) before he taps
        Send; they are never sent by themselves."""
        said = e.args or {}
        text = str(said.get("text") or "").strip()
        if not text:
            return
        before = said.get("before")
        if before is None:                 # the script found no box to put them in
            before = box.value or ""
        shown = _after(before, text)
        box.value = shown
        # Then the Fast model puts misheard words right and makes it a sentence
        # (voice.py), and on any trouble it stays as heard. Only the spoken
        # words are tidied, never what was there.
        tidied = _after(before, (await voice.tidy(db, text)).text)
        if box.is_deleted or tidied == shown:
            return
        if box.value == shown:             # not typed in, sent or cleared meanwhile
            box.value = tidied
        # Speaking again already? Then his new words go on after the tidied ones.
        ui.run_javascript("if (window.phVoiceTidied) window.phVoiceTidied("
                          f"{json.dumps(shown)}, {json.dumps(tidied)})")

    def voice_problem(e) -> None:
        error = str((e.args or {}).get("error") or "")
        ui.notify(_VOICE_ERRORS.get(error, f"Speech recognition stopped ({error})."),
                  type="warning", multi_line=True)

    ui.on("ph_ask_seen", seen)
    ui.on("ph_voice_text", heard)
    ui.on("ph_voice_error", voice_problem)
    for source in (picker, camera):
        source.on_upload(attach)
        source.on("added", lambda e: on_the_way(int(e.args or 0)),
                  js_handler="(files) => emit(files.length)")
        source.on("failed", lost, js_handler="(e) => emit(e.files.length)")
        source.on("rejected", refused,
                  js_handler="(files) => emit(files.map((f) => f.failedPropValidation))")
        # Emptied when all are in, so the same photo can be picked again. Not
        # sooner: a reset also stops the ones that are still uploading.
        source.on("finish", js_handler=f"() => runMethod({source.id}, 'reset', [])")
    launcher.on_click(lambda: show())
    new_button.on_click(start_over)
    send_button.on("click", lambda: send(), js_handler=_TAP_SENDS)
    # Enter sends on a computer (Shift+Enter is a new line). On a phone the
    # keyboard's return key is the only way to start a new line, and the
    # send button is right there, so there Enter is just a new line.
    box.on("keydown.enter.exact", lambda: send(), js_handler=_ENTER_SENDS)

    async def from_page(text: str = "", send_it: bool = False, focus: bool = True,
                        new: bool = False) -> None:
        """A page hands the chat something: opened, with ``text`` sent, or put
        in the box (the cursor after it) for him to finish; ``new`` in a new
        conversation. See ``open_with``."""
        # the box is for this now, not for what he may still be saying
        ui.run_javascript("if (window.phVoiceOff) window.phVoiceOff()")
        show(unread=not (new or text or send_it))
        if new and _store()["busy"]:
            # an answer is still coming: keep that conversation, and his words
            # wait in the box instead of being lost
            ui.notify("The chat is still answering; your words are in its box.")
            send_it = False
        elif new:
            start_over()
            box.value = ""
        if send_it and text.strip():
            set_strongest(False)      # sent from the page, where the switch isn't seen
            await send(text)
            return
        if text or not box.value:
            box.value = text
        if focus:
            box.run_method("focus")
    client.ph_ask = from_page

    async def restore() -> None:
        """After moving to another page: open again if it was open. Also
        wires up the microphone, once the browser is there to ask."""
        try:
            await client.connected(timeout=30)
        except TimeoutError:
            return
        ui.run_javascript(_KEYBOARD_JS)
        ui.run_javascript(_PICK_PHOTO_JS % {"camera": camera.id, "gallery": picker.id})
        ui.run_javascript(_VOICE_JS % {"mic": mic.id, "lang": voice_lang.id,
                                       "box": box.id,
                                       "quiet_ms": VOICE_QUIET_SECONDS * 1000,
                                       "first_ms": VOICE_FIRST_WORD_SECONDS * 1000})
        if timing.enabled():
            def measured(e) -> None:
                got = e.args if isinstance(e.args, dict) else {}
                timing.browser(str(got.get("what", "")), got.get("ms"),
                               str(got.get("path", "")))
            ui.on("ph_timing", measured)
            ui.run_javascript(timing.BROWSER_JS % {"launcher": launcher.id,
                                                   "panel": panel.id})
        # /today?ask=1: a shortcut on the phone's home screen opens the chat
        # at once, ready to type; ?ask=photo also asks for a photo (a browser
        # may refuse that without a tap: the camera button is right there).
        wanted = ""
        try:
            wanted = client.request.query_params.get("ask", "")
        except Exception:
            pass
        state = _store()
        if not state["open"]:
            # an answer can have come between building this page and now
            look_for_unread(state, None if told["it"] else unread_at_start)
        show_status(state)          # an answer that came while he moved between pages
        if state["open"] or wanted:
            with panel:
                # an open chat stays in its conversation, a photo starts its own
                show(unread=not state["messages"] and wanted != "photo", tapped=False)
                if wanted:
                    box.run_method("focus")
                if wanted == "photo":
                    ui.run_javascript(f"runMethod({camera.id}, 'pickFiles', [])")

    ui.timer(0, restore, once=True)
