"""The chat button while the chat is put away (pages/ask.py: ``show_status``,
``answered``): a spinner while an answer is on its way, then a dot until he
opens it. He puts the chat away while it answers, also to look at another
page (18 December)."""
from __future__ import annotations

import asyncio

from nutrition import chat
from nutrition.pages import ask
from tests.test_chat import Scripted, response, text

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
