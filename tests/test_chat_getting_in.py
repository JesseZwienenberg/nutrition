"""Getting it into the chat (13 December): the box on Today, the shortcuts on
the home screen, and "Change with the chat" on a logged line, which swaps the
entry for what it really was. Scripted client: no network, no key."""
from __future__ import annotations

import re

from nutrition import chat, chat_actions
from nutrition.pages import ask
from tests.test_chat import SOON, Scripted, instructions, response, text, use


def _logged(db, ids, grams=150.0) -> int:
    return db.add_entries(SOON, [(ids["chicken"], grams)])[0]


# --- instead of what was logged ------------------------------------------------------
def test_a_card_can_come_instead_of_a_logged_entry(seeded):
    db, ids = seeded
    old = _logged(db, ids)
    card = chat_actions.check(db, {"day": SOON, "replaces": [old], "items": [
        {"food_id": ids["banana"], "grams": 120}]})["proposal"]
    assert card["replaces"] == [{"entry_id": old, "day": SOON, "name": "Chicken breast",
                                 "grams": 150}]
    note = chat_actions.card_note({"proposal": card})
    assert f"instead of Chicken breast 150 g (entry_id {old})" in note
    new = chat_actions.apply(db, card)
    rows = db.entries_for_day(SOON)
    assert [r["entry_id"] for r in rows] == new and rows[0]["food_id"] == ids["banana"]
    for wrong, word in (([999999], "no entry with id"), (["x"], "entry_ids")):
        assert word in chat_actions.check(db, {"replaces": wrong, "items": [
            {"food_id": ids["banana"], "grams": 120}]})["error"]
    plain = chat_actions.check(db, {"items": [{"food_id": ids["banana"], "grams": 1}]})
    assert "replaces" not in plain["proposal"]


def test_with_several_days_what_is_replaced_stays_on_the_first_card(seeded):
    db, ids = seeded
    first, second = chat_actions.by_day({"replaces": [5], "items": [
        {"food_id": ids["banana"], "grams": 120},
        {"food_id": ids["chicken"], "grams": 100, "day": "yesterday"}]})
    assert first["replaces"] == [5] and "replaces" not in second


async def test_the_chat_is_told_how_to_swap_and_to_use_an_entry_id_it_is_given(seeded):
    db, ids = seeded
    old = _logged(db, ids)
    client = Scripted(response(use("propose_log", {"day": SOON, "replaces": [old], "items": [
        {"food_id": ids["banana"], "grams": 120}]}), stop="tool_use"))
    reply = await chat.ask(db, [], ask.change_text(
        {"entry_id": old, "name": "Chicken breast", "group_name": None, "grams": 150.0},
        SOON) + "dat was een banaan", client=client)
    assert reply.proposal["replaces"][0]["entry_id"] == old and len(client.sent) == 1
    rules = instructions(client.sent[0])
    assert "replaces holding its entry_id" in rules
    assert "names an entry_id, use it as it is" in rules


def test_what_change_with_the_chat_puts_in_the_box():
    row = {"entry_id": 12, "name": "Franse Magere", "group_name": "Kwark", "grams": 250.0}
    assert ask.change_text(row, "2026-12-13") == (
        "Wijzig Kwark - Franse Magere (250 g, 2026-12-13, entry_id 12): ")


# --- from the day ---------------------------------------------------------------------
async def test_the_box_on_today_sends_to_the_chat_and_undo_puts_back_what_was_replaced(
        seeded, user, monkeypatch):
    db, ids = seeded
    old = _logged(db, ids)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    sent = []

    def scripted():
        client = Scripted(response(use("propose_log", {
            "day": SOON, "replaces": [old],
            "items": [{"food_id": ids["banana"], "grams": 120}]}), stop="tool_use"))
        sent.append(client)
        return client
    monkeypatch.setattr(chat, "_client", scripted)
    await user.open(f"/today/{SOON}")
    user.find(marker="today-ask").type("De kip was eigenlijk een banaan")
    user.find(marker="today-ask-send").click()
    await user.should_see(f"Add to {SOON}", retries=20)          # the chat opened itself
    await user.should_see("Instead of Chicken breast, 150 g")
    assert "De kip was eigenlijk een banaan" in str(sent[0].sent[0]["messages"][-1])
    assert f"the log of the day {SOON}" in instructions(sent[0].sent[0])   # it knows the day
    user.find(marker="ask-add").click()
    await user.should_see("Added 1 line from the chat", retries=20)
    assert [r["food_id"] for r in db.entries_for_day(SOON)] == [ids["banana"]]
    user.find(marker="undo").click()
    await user.should_not_see(marker="just-added")
    rows = db.entries_for_day(SOON)
    assert [(r["food_id"], r["grams"]) for r in rows] == [(ids["chicken"], 150)]


async def test_without_a_key_there_is_no_box_on_today(seeded, user, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    await user.open(f"/today/{SOON}")
    await user.should_not_see(marker="today-ask")


async def test_change_with_the_chat_opens_it_with_the_entry_in_the_box(
        seeded, user, monkeypatch):
    db, ids = seeded
    old = _logged(db, ids)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    await user.open(f"/today/{SOON}")
    off = []
    user.javascript_rules[re.compile(r".*window\.phVoiceOff\(\)")] = off.append
    user.find(marker=f"entry-{old}").click()
    user.find(marker="entry-with-chat").click()
    await user.should_see(marker="ask-box")
    box = next(iter(user.find(marker="ask-box").elements))
    assert box.value == f"Wijzig Chicken breast (150 g, {SOON}, entry_id {old}): "
    assert len(off) == 1         # the microphone, if it still listened, leaves it alone


# --- from the home screen ----------------------------------------------------------------
async def test_a_shortcut_opens_the_chat_at_once(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    await user.open("/today?ask=1")
    await user.should_see(marker="ask-box", retries=20)
    from nutrition import main        # here: the page tests run main.py anew each time
    shortcuts = {s["name"]: s["url"] for s in main.MANIFEST["shortcuts"]}
    assert shortcuts["Tell the chat"] == "/today?ask=1"
    assert shortcuts["Photo of my plate"] == "/today?ask=photo"
    assert shortcuts["Log food"] == "/quick/"                       # still the first
    assert list(shortcuts)[0] == "Log food"


# --- a photo from the box on Today -------------------------------------------------------
async def test_the_camera_in_the_box_on_today_opens_the_chat_with_what_was_typed(
        seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    await user.open(f"/today/{SOON}")
    user.find(marker="today-ask").type("Lunch bij de bakker")
    user.find(marker="today-ask-photo").click()
    await user.should_see(marker="ask-box", retries=20)
    box = next(iter(user.find(marker="ask-box").elements))
    assert box.value == "Lunch bij de bakker"                 # moved, not sent
    assert next(iter(user.find(marker="today-ask").elements)).value == ""
    await user.should_see(marker="ask-photo")                  # where the photo arrives


def test_the_camera_opens_the_chats_picker_within_his_tap():
    import json
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node is not installed")

    def tap(handler: str, with_chat: bool) -> list:
        script = f"""
const done = [];
globalThis.runMethod = (id, name) => done.push(name + ' ' + id);
globalThis.window = {{}};
if ({json.dumps(with_chat)}) {ask._PICK_PHOTO_JS % {"camera": 7, "gallery": 8}};
const emit = () => done.push('server');
({handler})();
console.log(JSON.stringify(done));
"""
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
        return json.loads(out.stdout)
    # the picker first, while it is still his tap; then the server
    assert tap(ask.PHOTO_FROM_PAGE, True) == ["pickFiles 7", "server"]      # the camera
    assert tap(ask.GALLERY_FROM_PAGE, True) == ["pickFiles 8", "server"]    # the gallery
    assert tap(ask.PHOTO_FROM_PAGE, False) == ["server"]    # no chat script yet: no error


# --- the box on Today starts a new conversation each time -----------------------------------
def _answers(monkeypatch, *texts):
    """Each question gets the next answer; returns the clients, to see what was sent."""
    clients, queue = [], list(texts)

    def scripted():
        client = Scripted(response(text(queue.pop(0))))
        clients.append(client)
        return client
    monkeypatch.setattr(chat, "_client", scripted)
    return clients


async def _a_conversation_so_far(user):
    await user.open(f"/today/{SOON}")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Hoeveel eiwit heb ik vandaag?")
    user.find(marker="ask-send").click()
    await user.should_see("Antwoord één", retries=20)


async def test_the_box_on_today_starts_a_new_conversation(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    clients = _answers(monkeypatch, "Antwoord één", "Antwoord twee")
    await _a_conversation_so_far(user)
    user.find(marker="today-ask").type("Broodje kroket gegeten")
    user.find(marker="today-ask-send").click()
    await user.should_see("Antwoord twee", retries=20)
    await user.should_not_see("Antwoord één")
    asked = clients[1].sent[0]["messages"]
    assert len(asked) == 1 and "Broodje kroket gegeten" in str(asked[0])   # no history


async def test_the_camera_on_today_also_starts_a_new_conversation(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    _answers(monkeypatch, "Antwoord één")
    await _a_conversation_so_far(user)
    user.find(marker="ask-box").type("half getypt")
    user.find(marker="today-ask").type("Lunch")
    user.find(marker="today-ask-photo").click()
    await user.should_not_see("Antwoord één")
    assert next(iter(user.find(marker="ask-box").elements)).value == "Lunch"


async def test_while_the_chat_answers_the_words_from_today_wait_in_its_box(
        seeded, user, monkeypatch):
    import asyncio
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    go_on = asyncio.Event()
    real = chat.ask

    async def slow(*args, **kwargs):
        await go_on.wait()
        return await real(*args, **kwargs)
    monkeypatch.setattr(chat, "ask", slow)
    _answers(monkeypatch, "Antwoord één")
    await user.open(f"/today/{SOON}")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Hoeveel eiwit heb ik vandaag?")
    user.find(marker="ask-send").click()
    await asyncio.sleep(0.1)                       # the answer is on its way
    user.find(marker="today-ask").type("Broodje kroket gegeten")
    user.find(marker="today-ask-send").click()
    await user.should_see("The chat is still answering; your words are in its box.")
    assert next(iter(user.find(marker="ask-box").elements)).value == "Broodje kroket gegeten"
    go_on.set()
    await user.should_see("Antwoord één", retries=20)        # that conversation went on


async def test_the_chat_has_a_camera_and_a_gallery(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    await user.open(f"/today/{SOON}")
    user.find(marker="ask-open").click()
    camera = next(iter(user.find(marker="ask-camera-upload").elements))
    gallery = next(iter(user.find(marker="ask-photo-upload").elements))
    assert camera.props["capture"] == "environment"       # opens the camera at once
    assert "capture" not in gallery.props                  # the phone's own choice
    await user.should_see(marker="ask-gallery")
    user.find(marker="ask-close").click()
    user.find(marker="today-ask").type("Lunch")
    user.find(marker="today-ask-gallery").click()
    await user.should_see(marker="ask-box", retries=20)
    assert next(iter(user.find(marker="ask-box").elements)).value == "Lunch"
