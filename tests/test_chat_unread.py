"""The chat button while the chat is put away (pages/ask.py: ``show_status``,
``answered``): a spinner while an answer is on its way, then a dot until he
opens it. He puts the chat away while it answers, also to look at another
page (18 December)."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone

from nutrition import chat, settings
from nutrition.db import today_iso
from nutrition.pages import ask
from tests.test_chat import Scripted, _browser_says, response, text

QUESTION = "What is my protein goal?"
ANSWER = "Your protein goal is 150 g."


class Held(Scripted):
    """A scripted client that answers only once ``release()`` is called, so
    the test can put the chat away while it is still answering."""

    def __init__(self, *replies):
        super().__init__(*replies)
        self.gate = asyncio.Event()

    def release(self) -> None:
        self.gate.set()

    async def create(self, **kwargs):
        await self.gate.wait()
        return await super().create(**kwargs)


def _label(user) -> str:
    return next(iter(user.find(marker="ask-open").elements)).props["aria-label"]


async def _ask_and_wait(user, monkeypatch, page: str = "/library") -> Held:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Held(response(text(ANSWER)))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open(page)
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type(QUESTION)
    user.find(marker="ask-send").click()
    await user.should_see("Looking it up…")
    return client


async def test_an_answer_while_the_chat_is_put_away_puts_a_dot_on_its_button(
        seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    user.find(marker="ask-close").click()
    await user.should_not_see(marker="ask-unread")       # still answering: no dot yet
    client.release()
    await user.should_see(marker="ask-unread")
    assert _label(user) == ask.UNREAD_LABEL               # said to a screen reader too
    user.find(marker="ask-open").click()                   # seen: the dot goes
    await user.should_see(ANSWER)
    user.find(marker="ask-close").click()
    await user.should_not_see(marker="ask-unread")
    assert _label(user) == ask.LAUNCHER_LABEL


async def test_no_dot_when_he_watches_the_answer_come(seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    client.release()
    await user.should_see(ANSWER)
    user.find(marker="ask-close").click()
    await user.should_not_see(marker="ask-unread")


async def test_the_dot_comes_on_the_page_he_moved_to(seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    user.find(marker="ask-close").click()
    await user.open("/today")                             # moved on while it answers
    await user.should_not_see(marker="ask-unread")
    client.release()
    await user.should_see(marker="ask-unread")
    user.find(marker="ask-open").click()
    await user.should_see(ANSWER)


async def test_an_answer_that_came_before_the_next_page_has_its_dot_there(
        seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    user.find(marker="ask-close").click()
    client.release()
    await user.should_see(marker="ask-unread")
    await user.open("/today")
    await user.should_see(marker="ask-unread")
    user.find(marker="ask-open").click()
    await user.should_see(ANSWER)
    await user.open("/library")                           # seen: not on the next page either
    await user.should_not_see(marker="ask-unread")


async def test_with_the_chat_open_on_the_next_page_the_answer_shows_there(
        seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    await user.open("/today")                             # the chat opens again there
    await user.should_see("Looking it up…")
    client.release()
    await user.should_see(ANSWER)
    await user.should_not_see(marker="ask-unread")


async def test_while_it_answers_the_put_away_chat_shows_a_spinner_then_the_dot(
        seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    user.find(marker="ask-close").click()
    await user.should_see(marker="ask-busy")
    assert _label(user) == ask.BUSY_LABEL
    client.release()
    await user.should_see(marker="ask-unread")             # the spinner becomes the dot
    await user.should_not_see(marker="ask-busy")
    assert _label(user) == ask.UNREAD_LABEL


async def test_the_spinner_shows_on_the_page_he_moved_to(seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    user.find(marker="ask-close").click()
    await user.open("/today")
    await user.should_see(marker="ask-busy")
    client.release()
    await user.should_see(marker="ask-unread")
    await user.should_not_see(marker="ask-busy")


async def test_no_spinner_once_a_failed_answer_is_in(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Held(RuntimeError("the line went dead"))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type(QUESTION)
    user.find(marker="ask-send").click()
    user.find(marker="ask-close").click()
    await user.should_see(marker="ask-busy")
    client.release()
    await user.should_see(marker="ask-unread")             # an error is an answer too
    await user.should_not_see(marker="ask-busy")


class EstimateHeld(Held):
    """The answer at once; the estimate of the card's new food only once
    ``release()`` is called."""

    async def create(self, **kwargs):
        if kwargs.get("tools") and kwargs["tools"][0]["name"] == "estimates":
            await self.gate.wait()
        return await Scripted.create(self, **kwargs)


async def test_the_dot_waits_for_the_values_on_the_card(seeded, user, monkeypatch):
    """The answer is there, but its card's values are still being estimated:
    the button keeps its spinner, and the dot comes when the values are in,
    also when he looked at the answer meanwhile (18 December)."""
    from tests.test_chat import use
    from tests.test_chat_after_add import _estimate
    from tests.test_plate import KAPSALON
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = EstimateHeld(response(use("propose_log", {"items": [KAPSALON]}),
                                   stop="tool_use"), _estimate())
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Kapsalon gegeten")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-estimating-0", retries=20)   # the card, no values
    user.find(marker="ask-close").click()
    await user.should_see(marker="ask-busy")                       # still on its way
    await user.should_not_see(marker="ask-unread")
    assert _label(user) == ask.BUSY_LABEL
    client.release()
    await user.should_see(marker="ask-unread", retries=30)         # the values are in
    await user.should_not_see(marker="ask-busy")
    user.find(marker="ask-open").click()
    await user.should_not_see(marker="ask-estimating-0")


async def test_no_dot_when_he_watches_the_values_come(seeded, user, monkeypatch):
    from tests.test_chat import use
    from tests.test_chat_after_add import _estimate
    from tests.test_plate import KAPSALON
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = EstimateHeld(response(use("propose_log", {"items": [KAPSALON]}),
                                   stop="tool_use"), _estimate())
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Kapsalon gegeten")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-estimating-0", retries=20)
    client.release()
    await user.should_not_see(marker="ask-estimating-0", retries=30)
    user.find(marker="ask-close").click()
    await user.should_not_see(marker="ask-unread")
    await user.should_not_see(marker="ask-busy")


# --- away while it answers: the card's values still come (25 December) -----------------------
async def _ask_for_a_new_food(user, monkeypatch, client) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Kapsalon gegeten")
    user.find(marker="ask-send").click()


def _a_new_food(kind):
    from tests.test_chat import use
    from tests.test_chat_after_add import _estimate
    from tests.test_plate import KAPSALON
    return kind(response(use("propose_log", {"items": [KAPSALON]}), stop="tool_use"),
                _estimate())


async def _add_it(db, user) -> dict:
    user.find(marker="ask-once-0").click()
    user.find(marker="ask-add").click()
    for _ in range(100):
        if rows := [r for r in db.entries_for_day(today_iso()) if r["name"] == "Kapsalon"]:
            return rows[0]
        await asyncio.sleep(0.02)
    raise AssertionError("nothing was added")


async def test_the_values_come_when_his_page_was_gone_at_the_answer(
        seeded, user, monkeypatch):
    """Jesse: "it is stuck on estimating its values forever (…) because I
    minimized the app. But now I can not add it." """
    db, _ = seeded
    client = _a_new_food(Held)
    await _ask_for_a_new_food(user, monkeypatch, client)
    await user.should_see("Looking it up…")
    gone = user.client
    await user.open("/today")
    for socket in list(gone._socket_to_document_id):       # that page has no connection
        gone.handle_disconnect(socket)
    assert not gone.has_socket_connection
    client.release()
    await user.should_see("Not in your library · estimated by Claude", retries=30)
    await user.should_not_see(marker="ask-estimating-0")
    assert (await _add_it(db, user))["energy_kcal"] > 0


async def test_back_from_the_background_the_page_shows_what_came_meanwhile(
        seeded, user, monkeypatch):
    """The phone drops the connection and the same page gets it back."""
    db, _ = seeded
    client = _a_new_food(EstimateHeld)
    await _ask_for_a_new_food(user, monkeypatch, client)
    await user.should_see(marker="ask-estimating-0", retries=20)
    page, tab = user.client, user.client.tab_id
    (socket, document), = page._socket_to_document_id.items()
    page.handle_disconnect(socket)
    client.release()
    await asyncio.sleep(0.3)
    assert len(client.sent) == 2
    await page.handle_handshake("again", tab, None, document, None)
    await user.should_see("Not in your library · estimated by Claude", retries=20)
    await user.should_not_see(marker="ask-estimating-0")


async def test_a_card_nobody_estimates_any_more_gets_its_values_when_it_is_opened(
        seeded, user, monkeypatch):
    """The server stopped before the values were in: the conversation kept
    for a day still has the card waiting."""
    from nutrition import chat_actions, chat_history
    from tests.test_chat_after_add import _estimate
    from tests.test_plate import KAPSALON
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(_estimate())
    monkeypatch.setattr(chat, "_client", lambda: client)
    card = {**chat_actions.check(db, {"items": [KAPSALON]})["proposal"],
            "estimating": True, "estimate_id": "of the server before"}
    messages = [{"role": "user", "text": "Kapsalon gegeten"},
                {"role": "assistant", "text": "Een kapsalon.", "error": False,
                 "lookups": [], "cost": 0.0, "proposal": card}]
    db.save_conversation("kept", "Kapsalon gegeten", chat_history.for_keeping(messages))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-history").click()
    user.find(marker="ask-history-0").click()
    await user.should_see("Not in your library · estimated by Claude", retries=30)
    assert len(client.sent) == 1
    assert (await _add_it(db, user))["energy_kcal"] > 0


async def test_without_budget_a_card_left_waiting_says_so(seeded, monkeypatch):
    from nutrition import chat_actions
    from tests.test_plate import KAPSALON
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "0.000001")
    chat._add_usage(db, 10, 10, 1.0, "")
    card = {**chat_actions.check(db, {"items": [KAPSALON]})["proposal"], "estimating": True}
    wrong, dollars = await chat.fill_in_again(db, card)
    assert "budget" in wrong and dollars == 0
    assert "estimating" not in card and card["estimate_failed"] == wrong


# --- the app was put away and comes back as a new tab (29 December) ---------------------------
def _put_the_app_away(user) -> None:
    """The phone drops the page's connection."""
    page = user.client
    for socket in list(page._socket_to_document_id):
        page.handle_disconnect(socket)
    assert not page.has_socket_connection


async def _until(done) -> None:
    for _ in range(150):
        if done():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("it never came")


async def test_an_answer_he_never_saw_is_there_in_a_new_tab(seeded, user, monkeypatch):
    """Jesse: "when I opened the chat, it opens an empty chat (…) in the case
    of an unread message, I would like it to immediately open in that chat"."""
    db, _ = seeded
    client = await _ask_and_wait(user, monkeypatch)       # the chat stays open
    _put_the_app_away(user)
    client.release()
    await _until(lambda: ask.unread_conversation(db))
    user.tab_id = "opened again"                          # nothing in its own store
    await user.open("/")
    await user.should_see(marker="ask-unread")
    assert _label(user) == ask.UNREAD_LABEL
    user.find(marker="ask-open").click()
    await user.should_see(ANSWER)
    await user.should_see(QUESTION)
    assert ask.unread_conversation(db) == ""               # seen
    user.find(marker="ask-close").click()
    await user.should_not_see(marker="ask-unread")
    user.tab_id = "and once more"
    await user.open("/")
    await user.should_not_see(marker="ask-unread")
    user.find(marker="ask-open").click()
    await user.should_not_see(ANSWER)                      # a new, empty chat as before


async def test_back_in_a_new_tab_before_the_answer_the_dot_comes_with_it(
        seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    _put_the_app_away(user)
    user.tab_id = "opened again"
    await user.open("/")
    await user.should_not_see(marker="ask-unread")
    client.release()
    await user.should_see(marker="ask-unread")


async def test_an_empty_chat_open_in_a_new_tab_gets_the_answer(seeded, user, monkeypatch):
    client = await _ask_and_wait(user, monkeypatch)
    _put_the_app_away(user)
    user.tab_id = "opened again"
    await user.open("/")
    user.find(marker="ask-open").click()
    await user.should_not_see(QUESTION)
    client.release()
    await user.should_see(ANSWER)


async def test_an_answer_counts_as_seen_when_the_browser_says_the_page_is_on_screen(
        seeded, user, monkeypatch):
    db, _ = seeded
    asked = []
    user.javascript_rules[re.compile(r"[\s\S]*ph_ask_seen")] = lambda _: asked.append(1)
    client = await _ask_and_wait(user, monkeypatch)
    client.release()
    await user.should_see(ANSWER)
    await _until(lambda: asked)                            # asked, not said yet: put away
    assert ask.unread_conversation(db)
    _browser_says(user, "ph_ask_seen", {})
    await _until(lambda: not ask.unread_conversation(db))


async def test_words_from_a_page_start_their_own_chat_and_leave_the_dot(
        seeded, user, monkeypatch):
    db, _ = seeded
    await _an_unread_one(db)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    await user.open("/library")
    await user.should_see(marker="ask-unread")
    with user.client:
        await ask.open_with("Verander dit", new=True)
    await user.should_not_see(ANSWER)
    assert ask.unread_conversation(db) == "kept"


async def test_the_chat_shortcut_opens_the_answer_he_has_not_seen(seeded, user, monkeypatch):
    db, _ = seeded
    await _an_unread_one(db)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    await user.open("/today?ask=1")
    await user.should_see(ANSWER)


async def test_a_day_later_it_is_no_longer_unread(seeded):
    db, _ = seeded
    settings.set_text(db, "chat_unread", json.dumps(
        {"id": "old", "at": "2020-01-01T10:00:00+00:00"}))
    assert ask.unread_conversation(db) == ""
    settings.set_text(db, "chat_unread", "no json")
    assert ask.unread_conversation(db) == ""


async def _an_unread_one(db) -> None:
    from nutrition import chat_history
    messages = [{"role": "user", "text": QUESTION},
                {"role": "assistant", "text": ANSWER, "error": False, "lookups": [],
                 "cost": 0.0}]
    db.db.execute("INSERT INTO chat_conversations(id, title, messages, created_at, "
                  "updated_at) VALUES ('kept', ?, ?, ?, ?)",
                  (QUESTION, chat_history.for_keeping(messages),
                   *[datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")] * 2))
    ask.set_unread(db, "kept")
