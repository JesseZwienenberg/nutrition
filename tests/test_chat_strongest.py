"""The strongest model for one message (22 December): the switch under the
chat's box (pages/ask.py: ``set_strongest``) and ``chat.ask(strongest=True)``."""
from __future__ import annotations

import pytest

from nutrition import chat
from tests.test_chat import Scripted, response, text, use
from tests.test_chat_unread import Held

QUESTION = "Which of my habits holds my grade back most?"


async def test_it_answers_one_question_and_counts_at_its_own_price(seeded, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("NUTRITION_ASSISTANT_MODEL", chat.MODELS["fast"])   # his tap wins
    client = Scripted(response(text("Sugar.")), response(text("Yes.")))
    reply = await chat.ask(db, [], QUESTION, client=client, strongest=True)
    after = await chat.ask(db, [], "Sure?", client=client)
    first, second = client.sent
    assert first["model"] == chat.STRONGEST and second["model"] == chat.MODELS["fast"]
    assert first["max_tokens"] == chat.MAX_TOKENS_STRONGEST > second["max_tokens"]
    assert "thinking" not in first and "tool_choice" not in first     # it refuses those
    assert reply.cost == pytest.approx((1000 * 8 + 100 * 40) / 1e6) and reply.cost > after.cost


def test_its_price_is_known_and_estimates_come_from_best():
    assert chat.STRONGEST in chat.PRICES and chat.STRONGEST not in chat.MODELS.values()
    assert chat.cost(chat.STRONGEST, 0, 0, 1_000_000, 1_000_000) == pytest.approx(10.2)
    assert chat.estimate_model(chat.STRONGEST) == chat.MODELS["best"]


async def test_its_last_round_keeps_the_same_tools(seeded):
    """The API refuses its thinking back when the tools changed since."""
    db, _ = seeded
    look = [response(use("goals", {}, f"call_{n}"), stop="tool_use")
            for n in range(chat.MAX_ROUNDS)]
    client = Scripted(*look, response(text("Done.")))
    reply = await chat.ask(db, [], QUESTION, client=client, strongest=True)
    assert reply.text == "Done."
    last = client.sent[-1]
    assert last["tool_choice"] == {"type": "none"}
    assert all(sent["tools"] == last["tools"] and sent["system"] == last["system"]
               for sent in client.sent)


async def test_a_refusal_says_what_to_do(seeded):
    db, _ = seeded
    client = Scripted(response(text("Well, the"), stop="refusal"))
    reply = await chat.ask(db, [], QUESTION, client=client, strongest=True)
    assert reply.error and "without the strongest model" in reply.text
    assert "Well" not in reply.text and reply.cost > 0


def _pressed(user) -> str:
    return next(iter(user.find(marker="ask-strongest").elements)).props["aria-pressed"]


async def test_the_switch_is_for_one_message(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Held(response(text("Mostly the sugar.")), response(text("On Friday.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    await user.should_not_see(marker="ask-strongest-note")
    assert _pressed(user) == "false"
    user.find(marker="ask-strongest").click()
    await user.should_see(marker="ask-strongest-note")
    assert _pressed(user) == "true"
    user.find(marker="ask-box").type(QUESTION)
    user.find(marker="ask-send").click()
    await user.should_see(f"{chat.STRONGEST_LABEL} is thinking")
    await user.should_not_see(marker="ask-strongest-note")      # off again at once
    assert _pressed(user) == "false"
    client.release()
    await user.should_see("Mostly the sugar.")
    await user.should_see(f"{chat.STRONGEST_LABEL} — ")          # who wrote it, and the cost
    user.find(marker="ask-box").type("When was that?")
    user.find(marker="ask-send").click()
    await user.should_see("On Friday.")
    assert [sent["model"] for sent in client.sent] == [chat.STRONGEST, chat.DEFAULT_MODEL]


async def test_a_simple_message_goes_to_it_too_when_he_asks(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("One banana, then.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-strongest").click()
    user.find(marker="ask-box").type("log banana")
    user.find(marker="ask-send").click()
    await user.should_see("One banana, then.")
    assert client.sent[0]["model"] == chat.STRONGEST


async def test_a_message_from_the_page_never_uses_a_switch_left_on(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("Fine so far.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-strongest").click()
    user.find(marker="ask-close").click()
    user.find(marker="today-ask").type("How is this day going?")
    user.find(marker="today-ask-send").click()
    await user.should_see("Fine so far.")
    assert client.sent[0]["model"] == chat.DEFAULT_MODEL
