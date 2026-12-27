"""The assistant's conversation loop (nutrition/chat.py), with a scripted
client: no network, no key."""
from __future__ import annotations

import asyncio
import inspect
import json
import re
import threading
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest
from anthropic.resources.messages import AsyncMessages

from nutrition import chat, settings
from tests.scenario import day


# an empty day within the year a proposal may be for
SOON = (date.today() + timedelta(days=200)).isoformat()


def text(value: str):
    return NS(type="text", text=value)


def use(name: str, arguments: dict, call_id: str = "call_1"):
    return NS(type="tool_use", id=call_id, name=name, input=arguments)


def response(*blocks, stop="end_turn", tokens=(1000, 100)):
    return NS(content=list(blocks), stop_reason=stop,
              usage=NS(input_tokens=tokens[0], output_tokens=tokens[1]))


def instructions(sent: dict) -> str:
    """The system prompt of a request, as one text."""
    return "\n\n".join(block["text"] for block in sent["system"])


def unmarked(messages: list[dict]) -> list[dict]:
    """The messages of a request without the prompt-cache mark: a message
    that is just words is a string again, as before the cache."""
    out = []
    for message in messages:
        content = message["content"]
        if isinstance(content, list) and all(isinstance(b, dict) for b in content):
            content = [{k: v for k, v in b.items() if k != "cache_control"} for b in content]
            if len(content) == 1 and content[0].get("type") == "text":
                content = content[0]["text"]
        out.append({**message, "content": content})
    return out


class Scripted:
    """Stands in for anthropic.AsyncAnthropic: replies from a list, and
    remembers what it was sent. An option the real one doesn't take is an error
    here too: taking anything hid for a week that no photo was ever picked."""
    OPTIONS = set(inspect.signature(AsyncMessages.create).parameters)

    def __init__(self, *replies):
        self.replies = list(replies)
        self.sent: list[dict] = []
        self.messages = self

    async def create(self, **kwargs):
        if unknown := set(kwargs) - self.OPTIONS:
            raise TypeError(f"create() got an unexpected keyword argument {unknown}")
        self.sent.append({**kwargs, "messages": list(kwargs["messages"])})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


async def test_a_question_runs_the_tools_and_returns_the_answer(seeded):
    db, ids = seeded
    logged = db.daily_totals_range(day(30), day(1))[-1]["day"]
    client = Scripted(
        response(use("day_summary", {"day": logged}), stop="tool_use"),
        response(text("It was the sugar.")))
    reply = await chat.ask(db, [], "Why was that day low?", client=client)
    assert (reply.text, reply.error) == ("It was the sugar.", False)
    assert reply.lookups == [("day_summary", {"day": logged})]

    first, second = client.sent
    assert first["model"] == chat.DEFAULT_MODEL and first["tools"]
    assert unmarked(first["messages"]) == [{"role": "user",
                                            "content": "Why was that day low?"}]
    assert "mathematician" in instructions(first)
    assert date.today().isoformat() in instructions(first)
    # the instructions are marked for the prompt cache, and so is the end of
    # the conversation so far
    assert first["system"][0]["cache_control"] == chat.CACHE
    assert first["messages"][-1]["content"][-1]["cache_control"] == chat.CACHE
    assert second["messages"][-1]["content"][-1]["cache_control"] == chat.CACHE
    assert "cache_control" not in str(second["messages"][:-1])
    result = second["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "call_1"
    sent_back = json.loads(result["content"])
    assert sent_back["day"] == logged and sent_back["totals"]["energy_kcal"] > 0
    assert "is_error" not in result

    spent = chat.usage(db)
    assert (spent["questions"], spent["input_tokens"], spent["output_tokens"]) == (1, 2000, 200)
    assert spent["cost"] == pytest.approx(chat.cost(chat.DEFAULT_MODEL, 2000, 200))
    assert reply.cost == pytest.approx(spent["cost"])


async def test_a_bad_tool_call_goes_back_as_an_error_the_model_can_fix(seeded):
    db, _ = seeded
    client = Scripted(
        response(use("day_summary", {"day": "last tuesday"}), stop="tool_use"),
        response(use("delete_everything", {}, "call_2"), stop="tool_use"),
        response(text("I cannot do that.")))
    reply = await chat.ask(db, [], "Delete my log", client=client)
    assert reply.text == "I cannot do that." and not reply.error
    for sent in client.sent[1:]:
        result = sent["messages"][-1]["content"][0]
        assert result["is_error"] is True and "error" in json.loads(result["content"])


async def test_earlier_turns_are_sent_along_but_only_the_last_few(seeded):
    db, _ = seeded
    history = []
    for i in range(10):
        history += [{"role": "user", "content": f"q{i}"},
                    {"role": "assistant", "content": f"a{i}"}]
    client = Scripted(response(text("ok")))
    await chat.ask(db, history, "and now?", client=client)
    sent = unmarked(client.sent[0]["messages"])
    assert len(sent) == 2 * chat.HISTORY_TURNS + 1
    assert sent[0] == {"role": "user", "content": "q4"} and sent[-1]["content"] == "and now?"


async def test_it_stops_after_a_fixed_number_of_rounds(seeded):
    db, _ = seeded
    loop = [response(use("get_goals", {}, f"c{i}"), stop="tool_use")
            for i in range(chat.MAX_ROUNDS)]
    client = Scripted(*loop, response(text("Here is what I have.")))
    reply = await chat.ask(db, [], "Everything, please", client=client)
    assert reply.text == "Here is what I have."
    assert len(reply.lookups) == chat.MAX_ROUNDS
    assert "tools" not in client.sent[-1]                 # the last round must answer
    assert chat.usage(db)["questions"] == 1


async def test_the_monthly_budget_stops_further_questions(seeded, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "0.01")
    client = Scripted(response(text("one"), tokens=(400_000, 50_000)),
                      response(text("two")))
    assert (await chat.ask(db, [], "first", client=client)).text == "one"
    stopped = await chat.ask(db, [], "second", client=client)
    assert stopped.error and "budget" in stopped.text
    assert len(client.sent) == 1                          # the second was never sent
    # a new month starts from zero
    assert chat.usage(db, date(2099, 1, 1))["cost"] == 0


async def test_failures_are_told_not_raised(seeded, monkeypatch):
    db, _ = seeded
    assert (await chat.ask(db, [], "   ", client=Scripted())).error
    no_key = await chat.ask(db, [], "hello")
    assert no_key.error and "API key" in no_key.text
    broken = await chat.ask(db, [], "hello",
                            client=Scripted(RuntimeError("connection refused")))
    assert broken.error and "RuntimeError" in broken.text and "refused" in broken.text
    silent = await chat.ask(db, [], "hello", client=Scripted(response()))
    assert silent.error
    half = Scripted(response(use("get_goals", {}), stop="tool_use"),
                    RuntimeError("timeout"))
    before = chat.usage(db)["input_tokens"]
    assert (await chat.ask(db, [], "hello", client=half)).error
    assert chat.usage(db)["input_tokens"] == before + 1000   # what was used is counted


def test_cost_model_and_budget_settings(monkeypatch):
    assert chat.cost("claude-sonnet-5-5", 1_000_000, 100_000) == pytest.approx(3.0)
    assert chat.cost("something-new", 1_000_000, 0) == pytest.approx(8.0)   # careful side
    assert chat.model() == chat.DEFAULT_MODEL == "claude-haiku-5-5"
    assert chat.budget() == 10.0
    monkeypatch.setenv("NUTRITION_ASSISTANT_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "not a number")
    assert chat.model() == "claude-sonnet-5-5" and chat.budget() == 10.0
    assert not chat.available()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert chat.available()


def test_a_long_tool_result_is_cut():
    long = chat._result_text({"values": {str(i): i for i in range(5000)}})
    assert len(long) < chat.MAX_RESULT_CHARS + 100 and "cut" in long
    assert chat._result_text({"a": 1}) == '{"a":1}'


async def test_the_panel_opens_on_any_page_answers_and_survives_moving_on(
        seeded, user, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(use("get_goals", {}), stop="tool_use"),
                      response(text("Your protein goal is 150 g.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    await user.should_not_see("Ask anything about what you logged,")
    user.find(marker="ask-open").click()
    await user.should_see("Ask anything about what you logged,")
    user.find(marker="ask-box").type("What is my protein goal?")
    user.find(marker="ask-send").click()
    await user.should_see("What is my protein goal?")
    await user.should_see("Your protein goal is 150 g.")
    await user.should_see("Looked up: get goals")
    await user.should_see("1 question,")
    user.find(marker="ask-close").click()
    await user.should_not_see("Your protein goal is 150 g.")
    user.find(marker="ask-open").click()                      # and back
    await user.should_see("Your protein goal is 150 g.")
    user.find(marker="ask-new").click()
    await user.should_not_see("Your protein goal is 150 g.")
    await user.should_see("Ask anything about what you logged,")


async def test_without_a_key_the_panel_says_so(seeded, user):
    await user.open("/today")
    user.find(marker="ask-open").click()
    await user.should_see("No API key yet")


def test_only_answered_questions_are_sent_along():
    from nutrition.pages import ask
    messages = [
        {"role": "user", "text": "q1"},
        {"role": "assistant", "text": "a1", "error": False, "lookups": [], "cost": 0},
        {"role": "user", "text": "q2"},
        {"role": "assistant", "text": "it broke", "error": True, "lookups": [], "cost": 0},
        {"role": "user", "text": "q3"},
    ]
    assert ask._history(messages) == [{"role": "user", "content": "q1"},
                                      {"role": "assistant", "content": "a1"}]
    assert ask._history([]) == []


async def test_the_model_comes_from_settings_unless_the_environment_says_so(
        seeded, monkeypatch):
    db, _ = seeded
    assert chat.model(db) == "claude-haiku-5-5"                # the cheapest by default
    settings.set_value(db, "assistant_model", "balanced")
    assert chat.model(db) == "claude-sonnet-5-5"
    client = Scripted(response(text("ok"), tokens=(1_000_000, 0)))
    reply = await chat.ask(db, [], "hello", client=client)
    assert client.sent[0]["model"] == "claude-sonnet-5-5"
    assert reply.cost == pytest.approx(chat.PRICES["claude-sonnet-5-5"][0])
    monkeypatch.setenv("NUTRITION_ASSISTANT_MODEL", "claude-opus-5-5")
    assert chat.model(db) == "claude-opus-5-5"
    assert set(chat.MODELS.values()) <= set(chat.PRICES)


async def test_a_silent_turn_after_the_look_ups_is_asked_once_more(seeded):
    db, _ = seeded
    call = response(use("weekday_averages", {"nutrient": "sugar_g"}), stop="tool_use")
    # 1. silence with no content at all: the nudge joins the tool results
    client = Scripted(call, response(), response(text("Saturdays.")))
    reply = await chat.ask(db, [], "Which weekdays?", client=client)
    assert (reply.text, reply.error) == ("Saturdays.", False)
    last = client.sent[-1]
    assert "tools" not in last
    assert last["messages"][-1]["role"] == "user"
    assert unmarked(last["messages"])[-1]["content"][-1] == {"type": "text",
                                                             "text": chat._NUDGE}
    roles = [m["role"] for m in last["messages"]]
    assert all(a != b for a, b in zip(roles, roles[1:]))        # still alternating
    # 2. silence with a non-text block: a new turn asks
    thinking = response(NS(type="thinking", thinking="…"))
    client = Scripted(call, thinking, response(text("Sundays.")))
    assert (await chat.ask(db, [], "Which weekdays?", client=client)).text == "Sundays."
    assert unmarked(client.sent[-1]["messages"])[-1] == {"role": "user",
                                                         "content": chat._NUDGE}
    # 3. still nothing: say so, with why it stopped; only one nudge
    client = Scripted(call, response(), response(stop="max_tokens"))
    stuck = await chat.ask(db, [], "Which weekdays?", client=client)
    assert stuck.error and "max_tokens" in stuck.text and len(client.sent) == 3


async def test_an_answer_cut_off_at_the_limit_says_so(seeded):
    db, _ = seeded
    reply = await chat.ask(db, [], "Tell me everything",
                           client=Scripted(response(text("First,"), stop="max_tokens")))
    assert not reply.error and reply.text.startswith("First,") and "cut off" in reply.text


async def test_a_proposal_to_log_writes_nothing_until_it_is_accepted(seeded):
    from nutrition import chat_actions
    db, ids = seeded
    before = len(db.entries_for_day(SOON, include_planned=True))
    client = Scripted(
        response(use("search_foods", {"query": "chick"}), stop="tool_use"),
        response(use("propose_log", {"day": SOON, "note": "I took 150 g.", "items": [
            {"food_id": ids["chicken"], "grams": 150}]}, "call_2"), stop="tool_use"))
    reply = await chat.ask(db, [], "Log 150 g chicken", client=client)
    # the card is the answer: its note, and no round more to describe it
    assert not reply.error and reply.text == "I took 150 g." and len(client.sent) == 2
    assert reply.lookups == [("search_foods", {"query": "chick"})]      # not the proposal
    p = reply.proposal
    assert (p["day"], p["planned"], len(p["items"])) == (SOON, False, 1)
    assert p["items"][0]["food_id"] == ids["chicken"] and p["items"][0]["grams"] == 150
    assert p["energy_kcal"] == p["items"][0]["energy_kcal"] > 0
    assert chat_actions.PROPOSE_LOG in client.sent[0]["tools"]
    # nothing was written by the conversation ...
    assert len(db.entries_for_day(SOON, include_planned=True)) == before
    # ... only by accepting
    new = chat_actions.apply(db, p)
    rows = db.entries_for_day(SOON)
    assert len(new) == 1 and rows[0]["grams"] == 150 and rows[0]["food_id"] == ids["chicken"]


async def test_a_bad_proposal_goes_back_to_the_model_and_is_not_shown(seeded):
    from nutrition import chat_actions
    db, ids = seeded
    ok = {"food_id": ids["chicken"], "grams": 100}
    for arguments, word in [
            ({"items": []}, "at least one"),
            ({"items": [{"food_id": 999999, "grams": 50}]}, "no food with id"),
            ({"items": [{"food_id": ids["chicken"], "grams": 0}]}, "above 0"),
            ({"items": [{"food_id": ids["chicken"], "grams": 50000}]}, "at most"),
            ({"items": [{"food_id": "x"}]}, "food_id"),
            ({"items": [ok] * 13}, "at most 12"),
            ({"day": "soon", "items": [ok]}, "ISO date"),
            ({"day": "2020-01-01", "items": [ok]}, "more than a year")]:
        assert word in chat_actions.check(db, arguments)["error"], arguments
    planned = chat_actions.check(db, {"planned": True, "items": [ok]})["proposal"]
    assert planned["planned"] is True and planned["day"] == date.today().isoformat()
    client = Scripted(
        response(use("propose_log", {"items": [{"food_id": 999999, "grams": 50}]}),
                 stop="tool_use"),
        response(text("That food is not in your library.")))
    reply = await chat.ask(db, [], "Log a unicorn", client=client)
    assert reply.proposal is None and not reply.error
    assert client.sent[-1]["messages"][-1]["content"][0]["is_error"] is True
    # a proposal with no words still reaches the user
    silent = Scripted(response(use("propose_log", {"items": [ok]}), stop="tool_use"))
    quiet = await chat.ask(db, [], "Please add the chicken I had", client=silent)
    assert quiet.proposal is not None and not quiet.error
    assert quiet.text == ("Card for today: 1 line, 165 kcal. Nothing is logged yet: "
                          "change what is off and tap Add.")
    again = Scripted(response(use("propose_log", {"items": [ok]}), stop="tool_use"))
    dutch = await chat.ask(db, [], "Ik heb kip gegeten", client=again)
    assert dutch.text == ("Kaart voor vandaag: 1 regel, 165 kcal. Nog niet gelogd: "
                          "pas aan wat niet klopt en tik op Add.")


async def test_the_panel_adds_a_proposal_only_on_add(seeded, user, monkeypatch):
    db, ids = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    item = {"food_id": ids["chicken"], "grams": 123}

    answers = iter(["Proposed.", "Proposed again."])

    def scripted():
        return Scripted(response(use("propose_log", {"day": SOON, "note": next(answers),
                                                      "items": [item]}), stop="tool_use"))
    monkeypatch.setattr(chat, "_client", scripted)
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Log 123 g chicken")
    user.find(marker="ask-send").click()
    await user.should_see(f"Add to {SOON}")
    assert db.entries_for_day(SOON) == []
    user.find(marker="ask-cancel").click()
    await user.should_see("Cancelled, nothing was added.")
    assert db.entries_for_day(SOON) == []
    user.find(marker="ask-box").type("Again please")
    user.find(marker="ask-send").click()
    await user.should_see("Proposed again.")
    user.find(marker="ask-add").click()
    await user.should_see("Added")
    assert [r["grams"] for r in db.entries_for_day(SOON)] == [123]


async def test_a_suggestion_can_be_tapped(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(response(text("Because."))))
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find("Why was last Friday graded so low?").click()
    await user.should_see("Because.")


async def test_the_client_is_made_off_the_event_loop(seeded, monkeypatch):
    """Importing the SDK takes seconds on Cloud Run. On the event loop that
    froze the page, so a sent question sat in the box until it was done."""
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    made_in = []

    def make():
        made_in.append(threading.current_thread())
        return Scripted(response(text("ok")))
    monkeypatch.setattr(chat, "_client", make)
    assert (await chat.ask(db, [], "hello")).text == "ok"
    assert made_in and made_in[0] is not threading.current_thread()


async def test_the_question_shows_while_the_answer_is_on_its_way(
        seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    release = asyncio.Event()

    class Slow(Scripted):
        async def create(self, **kwargs):
            await release.wait()
            return await super().create(**kwargs)
    monkeypatch.setattr(chat, "_client", lambda: Slow(response(text("Here it is."))))
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Still there?")
    user.find(marker="ask-send").click()
    await user.should_see("Still there?")
    await user.should_see("Looking it up…")
    assert next(iter(user.find(marker="ask-box").elements)).value == ""
    await user.should_not_see("Here it is.")
    release.set()
    await user.should_see("Here it is.")


# --- a new food ---------------------------------------------------------------------
LABEL = {"name": "Skyr naturel", "brand": "Milbona", "estimate": False,
         "per_100g": {"energy_kcal": 63, "protein_g": 11, "carbs_g": 4, "sugar_g": 4,
                      "fat_g": 0.2, "saturated_g": 0.1, "salt_g": 0.1},
         "serving_grams": 150, "serving_label": "bakje"}


def test_a_new_food_from_a_label_is_checked_and_completed(seeded):
    from nutrition import chat_actions
    db, _ = seeded
    p = chat_actions.check_food(db, LABEL)["proposal"]
    assert (p["name"], p["brand"], p["is_estimate"]) == ("Skyr naturel", "Milbona", 0)
    assert (p["energy_kcal"], p["protein_g"], p["fiber_g"]) == (63, 11, 0)
    assert p["sodium_mg"] == pytest.approx(40)              # follows the salt
    assert (p["serving_grams"], p["serving_label"], p["price"]) == (150, "bakje", 0)
    other_way = chat_actions.check_food(db, {**LABEL, "per_100g": {"sodium_mg": 400}})
    assert other_way["proposal"]["salt_g"] == pytest.approx(1)
    guess = chat_actions.check_food(db, {**LABEL, "estimate": True, "brand": ""})
    assert guess["proposal"]["is_estimate"] == 1


def test_impossible_values_for_a_new_food_go_back_to_the_model(seeded):
    from nutrition import chat_actions
    db, _ = seeded
    per = LABEL["per_100g"]
    for change, word in [
            ({"name": " "}, "needs a name"),
            ({"name": "x" * 200}, "longer than"),
            ({"estimate": None}, "estimate (true or false)"),
            ({"per_100g": {}}, "per_100g"),
            ({"per_100g": {**per, "vitamin_c": 3}}, "unknown nutrients"),
            ({"per_100g": {**per, "protein_g": -1}}, "0 or more"),
            ({"per_100g": {**per, "protein_g": "lots"}}, "must be a number"),
            ({"per_100g": {**per, "fat_g": 120}}, "more than 100 g"),
            ({"per_100g": {**per, "energy_kcal": 1500}}, "more than 900"),
            ({"per_100g": {**per, "protein_g": 60, "carbs_g": 60}}, "add up to"),
            ({"per_100g": {**per, "sugar_g": 9}}, "sugar_g is more than carbs_g"),
            ({"per_100g": {**per, "saturated_g": 2}}, "saturated_g is more than fat_g"),
            ({"serving_grams": 50000}, "serving_grams"),
            ({"price": 1.99}, "price_grams"),
            ({"name": "chicken BREAST", "brand": ""}, "already a food called")]:
        result = chat_actions.check_food(db, {**LABEL, **change})
        assert word in result.get("error", ""), (change, result)


async def test_a_new_food_is_proposed_and_nothing_is_saved(seeded):
    from nutrition import chat_actions
    db, _ = seeded
    before = len(db.foods(include_archived=True, include_variations=True))
    client = Scripted(
        response(use("search_foods", {"query": "skyr"}), stop="tool_use"),
        response(use("propose_food", LABEL, "call_2"), stop="tool_use"))
    reply = await chat.ask(db, [], "Add skyr: 63 kcal, 11 g protein…", client=client)
    assert not reply.error and reply.proposal is None
    assert reply.new_food["name"] == "Skyr naturel" and reply.new_food["is_estimate"] == 0
    assert reply.lookups == [("search_foods", {"query": "skyr"})]
    assert "Skyr naturel" in reply.text and "Not saved yet" in reply.text
    assert chat_actions.PROPOSE_FOOD in client.sent[0]["tools"]
    assert "propose_food" in instructions(client.sent[0])
    assert "estimate" in instructions(client.sent[0])
    assert len(db.foods(include_archived=True, include_variations=True)) == before
    # a bad one goes back as an error, and is not shown
    bad = Scripted(response(use("propose_food", {**LABEL, "estimate": "maybe"}),
                            stop="tool_use"),
                   response(text("Is that from a label?")))
    asked = await chat.ask(db, [], "Add skyr", client=bad)
    assert asked.new_food is None
    assert bad.sent[-1]["messages"][-1]["content"][0]["is_error"] is True
    # one with no words still reaches the user
    quiet = await chat.ask(db, [], "Add skyr", client=Scripted(
        response(use("propose_food", LABEL), stop="tool_use"), response()))
    assert quiet.new_food is not None and not quiet.error and quiet.text


async def test_the_panel_saves_a_new_food_only_from_the_form(seeded, user, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    calls = iter([LABEL, {**LABEL, "name": "Skyr (guess)", "brand": "", "estimate": True}])
    # an estimate's values come from the Balanced model: the same as the label here
    balanced = response(use("estimates", {"foods": [{"number": 1, "per_100g": {
        **LABEL["per_100g"], "energy_kcal": 62}}]}, "est_1"), stop="tool_use")

    def scripted():
        arguments = next(calls)
        return Scripted(response(use("propose_food", arguments), stop="tool_use"),
                        *([balanced] if arguments["estimate"] else []),
                        response(text("Check it, please.")))
    monkeypatch.setattr(chat, "_client", scripted)

    def saved(name):
        return [f for f in db.foods() if f["name"] == name]

    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Add skyr from this label")
    user.find(marker="ask-send").click()
    await user.should_see("Skyr naturel · Milbona")
    user.find(marker="ask-food-cancel").click()
    await user.should_see("Cancelled, nothing was saved.")
    assert saved("Skyr naturel") == []

    user.find(marker="ask-box").type("Then estimate it")
    user.find(marker="ask-send").click()
    await user.should_see("New food: an estimate")
    user.find(marker="ask-food-check").click()
    await user.should_see("Check the new food")
    assert saved("Skyr (guess)") == []                       # not before Save
    user.find(marker="food-save").click()
    await user.should_see("Saved in your library.")
    food, = saved("Skyr (guess)")
    assert (food["energy_kcal"], food["protein_g"], food["is_estimate"]) == (62, 11, 1)
    assert (food["serving_grams"], food["serving_label"]) == (150, "bakje")
    assert food["sodium_mg"] == pytest.approx(40)


def test_without_an_amount_it_takes_all_of_it_and_does_not_ask():
    """"I ate this chocolate letter yesterday": the whole letter goes on a
    card at once; he says so when he had less."""
    from nutrition import chat_actions
    rules = chat.system_prompt()
    assert "assume he had all of it" in rules and "Do not ask how much" in rules
    assert "call propose_log right away" in rules
    assert "assume he had all of it" in chat_actions.PROPOSE_LOG["description"]


async def test_planning_a_day_goes_through_the_planner_and_a_planned_proposal(seeded):
    db, ids = seeded
    first = response(use("plan_day", {"day": SOON}), stop="tool_use")
    client = Scripted(first)
    # the second reply depends on what the planner said: script it after the call
    planned_items: list[dict] = []

    async def create(**kwargs):
        client.sent.append({**kwargs, "messages": list(kwargs["messages"])})
        if len(client.sent) == 1:
            return first
        if len(client.sent) == 2:
            plan = json.loads(kwargs["messages"][-1]["content"][0]["content"])["plan"]
            planned_items.extend({"food_id": p["food_id"], "grams": p["grams"]}
                                 for p in plan)
            return response(use("propose_log", {"day": SOON, "planned": True,
                                                "items": planned_items}, "call_2"),
                            stop="tool_use")
        return response(text("Here is a plan for that day."))

    client.create = create
    reply = await chat.ask(db, [], "Plan that day for me", client=client)
    assert not reply.error and reply.lookups == [("plan_day", {"day": SOON})]
    assert planned_items, "the planner found something for an empty day"
    assert reply.proposal["planned"] is True
    assert [i["food_id"] for i in reply.proposal["items"]] == [
        i["food_id"] for i in planned_items]
    assert "plan_day" in instructions(client.sent[0])
    assert db.entries_for_day(SOON, include_planned=True) == []     # nothing written


# --- talking to it ------------------------------------------------------------------
# While he speaks, the page's script puts his words in the box, as typing would
# (test_chat_voice.py). Here: what the app does once he has stopped.
def _browser_says(user, event: str, args: dict) -> None:
    """What the page's script would send: a global event on the layout."""
    layout = user.current_layout
    found = [lid for lid, listener in layout._event_listeners.items()
             if listener.type == event]
    assert found, f"nothing listens to {event}"
    for lid in found:
        layout._handle_event({"listener_id": lid, "args": args})


def _box(user):
    return next(iter(user.find(marker="ask-box").elements))


async def _until(check, what: str) -> None:
    for _ in range(200):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"never happened: {what}")


async def test_what_was_heard_waits_in_the_box_tidied_until_send(seeded, user, monkeypatch):
    """Jesse: "Als ik de microfoon gebruik in de chat, wil ik niet automatisch
    het bericht versturen. Ik wil het eerst even terug kunnen lezen." """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    tidied = response(use("tidy_question", {
        "misheard": [{"heard": "suiter", "meant": "suiker"}],
        "sentence": "Wanneer eet ik de meeste suiker?"}))
    client = Scripted(tidied, response(text("Mostly on Saturdays.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/today")
    user.find(marker="ask-open").click()
    await user.should_see(marker="ask-voice")
    await user.should_see(marker="ask-voice-lang")
    user.find(marker="ask-box").type("wanneer eet ik de meeste suiter")    # live
    _browser_says(user, "ph_voice_text", {"text": "wanneer eet ik de meeste suiter",
                                          "before": ""})
    await _until(lambda: _box(user).value == "Wanneer eet ik de meeste suiker?",
                 "the tidied words in the box")
    assert "wanneer eet ik de meeste suiter" in client.sent[0]["messages"][0]["content"]
    await asyncio.sleep(0.2)
    assert len(client.sent) == 1, "only tidied, not sent"
    await user.should_not_see("Mostly on Saturdays.")
    await user.should_see("Ask anything about what you logged,")     # still empty

    user.find(marker="ask-send").click()             # he read it: now it goes
    await user.should_see("Mostly on Saturdays.")
    assert unmarked(client.sent[1]["messages"])[-1] == {
        "role": "user", "content": "Wanneer eet ik de meeste suiker?"}
    assert _box(user).value == ""


async def test_what_was_heard_stays_as_heard_when_tidying_fails(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(RuntimeError("no network"), response(text("About 80 g.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("hoeveel eiwit vandaag")
    _browser_says(user, "ph_voice_text", {"text": "hoeveel eiwit vandaag", "before": ""})
    await _until(lambda: len(client.sent) >= 1, "the tidying tried")
    await asyncio.sleep(0.2)
    assert _box(user).value == "hoeveel eiwit vandaag"
    assert len(client.sent) == 1, "not sent"
    user.find(marker="ask-send").click()
    await user.should_see("About 80 g.")
    assert unmarked(client.sent[1]["messages"])[-1] == {
        "role": "user", "content": "hoeveel eiwit vandaag"}


async def test_what_was_heard_comes_after_what_is_in_the_box(seeded, user, monkeypatch):
    """Speaking again adds to what is there: nothing he said or typed is lost,
    and only the new words are tidied."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(use("tidy_question", {
        "misheard": [], "sentence": "En een banaan."})))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("ik heb een appel gegeten en een banaan")
    _browser_says(user, "ph_voice_text", {"text": "en een banaan",
                                          "before": "ik heb een appel gegeten"})
    await _until(lambda: _box(user).value == "ik heb een appel gegeten En een banaan.",
                 "the new words after the old ones")
    asked = client.sent[0]["messages"][0]["content"].splitlines()[0]
    assert asked == "His question, as heard: en een banaan"
    await asyncio.sleep(0.2)
    assert len(client.sent) == 1, "not sent"


async def test_what_was_heard_is_added_when_the_script_found_no_box(seeded, user):
    await user.open("/today")                        # no key: nothing to tidy with
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("ik heb een appel gegeten")
    _browser_says(user, "ph_voice_text", {"text": "en een banaan", "before": None})
    await _until(lambda: _box(user).value == "ik heb een appel gegeten en een banaan",
                 "his words after what was there")


class _Slow(Scripted):
    """Answers only once ``release`` is set."""
    def __init__(self, *replies):
        super().__init__(*replies)
        self.release = asyncio.Event()

    async def create(self, **kwargs):
        await self.release.wait()
        return await super().create(**kwargs)


async def test_typing_while_it_is_tidied_wins(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = _Slow(response(use("tidy_question", {
        "misheard": [], "sentence": "Hoeveel eiwit?"})))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/today")
    user.find(marker="ask-open").click()
    _browser_says(user, "ph_voice_text", {"text": "hoeveel eiwit", "before": ""})
    await _until(lambda: _box(user).value == "hoeveel eiwit", "the words in the box")
    user.find(marker="ask-box").type(" vandaag")     # he fixes it before the tidying is back
    client.release.set()
    await _until(lambda: len(client.sent) >= 1, "the tidying answered")
    await asyncio.sleep(0.2)
    assert _box(user).value == "hoeveel eiwit vandaag"


async def test_speaking_again_while_it_is_tidied_leaves_the_box_to_the_script(
        seeded, user, monkeypatch):
    """New words are coming in after the first part. Only the page's script
    knows how far they are, so it gets the tidied part to put them after."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = _Slow(response(use("tidy_question", {
        "misheard": [], "sentence": "Ik heb een banaan \"gegeten\"."})))
    monkeypatch.setattr(chat, "_client", lambda: client)
    told = []
    await user.open("/today")
    user.javascript_rules[re.compile(r".*phVoiceTidied\((.*)\)$")] = (
        lambda call: told.append(json.loads(f"[{call.group(1)}]")))
    user.find(marker="ask-open").click()
    _browser_says(user, "ph_voice_text", {"text": "ik heb een banaan gegeten", "before": ""})
    await _until(lambda: _box(user).value == "ik heb een banaan gegeten", "the first part")
    user.find(marker="ask-box").type(" en een")      # he goes on speaking
    client.release.set()
    await _until(lambda: told, "the script told of the tidied part")
    assert told == [["ik heb een banaan gegeten", 'Ik heb een banaan "gegeten".']]
    assert _box(user).value == "ik heb een banaan gegeten en een"


async def test_sending_stops_the_microphone_before_the_app_hears_of_it(seeded, user):
    """His words are in the box while it still listens, so he may tap Send then.
    Anything heard after that must not come back into the emptied box."""
    await user.open("/today")
    user.find(marker="ask-open").click()
    for marker, event in (("ask-send", "click"), ("ask-box", "keydown")):
        element = next(iter(user.find(marker=marker).elements))
        handlers = [listener.js_handler for listener in element._event_listeners.values()
                    if listener.type.startswith(event)]
        assert len(handlers) == 1
        assert 0 < handlers[0].index("phVoiceOff()") < handlers[0].index("emit()")


async def test_nothing_heard_sends_nothing(seeded, user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted()
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/today")
    user.find(marker="ask-open").click()
    _browser_says(user, "ph_voice_text", {"text": "   ", "before": ""})
    assert client.sent == []


async def test_a_blocked_microphone_says_how_to_fix_it(seeded, user):
    await user.open("/today")
    user.find(marker="ask-open").click()
    _browser_says(user, "ph_voice_error", {"error": "not-allowed"})
    await user.should_see("The microphone is blocked")


async def test_the_microphone_is_hidden_by_a_class_not_by_its_own_style(seeded, user):
    """The script shows the buttons by marking <html>. With display:none in
    their own style, every redraw of the panel (opening it, an answer) put
    that back, and the microphone vanished again."""
    from nutrition.core import theme
    await user.open("/today")
    user.find(marker="ask-open").click()
    for marker in ("ask-voice", "ask-voice-lang"):
        button = next(iter(user.find(marker=marker).elements))
        assert "ph-voice" in button.classes
        assert "display" not in button.style
    assert "html:not(.ph-voice-ok) .ph-voice" in theme._CSS


# --- about him ---------------------------------------------------------------------
async def test_what_he_wrote_about_himself_goes_with_every_question(seeded):
    db, _ = seeded
    client = Scripted(response(text("ok")), response(text("ok")))
    await chat.ask(db, [], "hello", client=client)
    assert "About him" not in instructions(client.sent[0])    # nothing written yet
    settings.set_about_me(db, "  Vegetarian on weekdays. I play padel.  ")
    await chat.ask(db, [], "hello again", client=client)
    system = instructions(client.sent[1])
    assert system.endswith("Vegetarian on weekdays. I play padel.")
    # what differs per question comes after the cached part, not inside it
    assert "Vegetarian" not in client.sent[1]["system"][0]["text"]
    assert client.sent[1]["system"][0] == client.sent[0]["system"][0]
    assert "the planner still decide every number" in system


def test_about_me_is_trimmed_and_capped(db):
    assert settings.about_me(db) == ""
    long = "x" * (settings.ABOUT_ME_MAX + 50)
    assert settings.set_about_me(db, long) == "x" * settings.ABOUT_ME_MAX
    assert settings.set_about_me(db, "   ") == "" and settings.about_me(db) == ""


async def test_about_me_is_written_in_settings(seeded, user):
    db, _ = seeded
    await user.open("/settings/assistant")
    user.find(marker="about-me").type("No pork, please.")
    user.find(marker="about-save").click()
    await user.should_see("Saved")
    assert settings.about_me(db) == "No pork, please."


# --- the page he asks from ------------------------------------------------------------
def test_each_page_in_words():
    today = date.today().isoformat()
    assert chat.where_text("/") == "Home"
    assert chat.where_text("/today") == f"Today, the day {today}"
    assert chat.where_text("/today/2026-11-30") == (
        "the log of the day 2026-11-30 (not today)")
    assert chat.where_text("/today/2026-11-30/insights") == "Insights for the day 2026-11-30"
    assert chat.where_text("/week/2026-11-24") == "the Weekly review of the week from 2026-11-24"
    assert chat.where_text("/week") == "the Weekly review of the last full week"
    assert chat.where_text("/plan/2026-12-08") == "Plan a day, for 2026-12-08"
    assert chat.where_text("/food/12", "Kwark, food_id 12") == (
        "the page of one food (Kwark, food_id 12)")
    assert chat.where_text("/today/not-a-day") == f"Today, the day {today}"
    assert chat.where_text("/quick/") == "" and chat.where_text("/nonsense") == ""
    system = chat.system_prompt(where="Trends (the range picked is 2026-11-01 to 2026-11-30)")
    assert "open on Trends (the range picked is 2026-11-01 to 2026-11-30)" in system
    assert "this period" in system
    assert "open on" not in chat.system_prompt()


async def _ask_on(user, monkeypatch, path: str) -> Scripted:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("Sure.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open(path)
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("And this?")
    user.find(marker="ask-send").click()
    await user.should_see("Sure.")
    return client


async def test_the_chat_knows_the_food_page_it_is_on(seeded, user, monkeypatch):
    _, ids = seeded
    client = await _ask_on(user, monkeypatch, f'/food/{ids["chicken"]}')
    assert f'open on the page of one food (Chicken breast, food_id {ids["chicken"]})' \
        in instructions(client.sent[0])


async def test_the_chat_knows_the_day_and_the_trends_range(seeded, user, monkeypatch):
    client = await _ask_on(user, monkeypatch, f"/today/{day(2)}")
    assert f"open on the log of the day {day(2)} (not today)" in instructions(client.sent[0])


async def test_the_chat_knows_the_range_on_trends(seeded, user, monkeypatch):
    client = await _ask_on(user, monkeypatch, "/trends")
    assert "open on Trends (the range picked is " in instructions(client.sent[0])


async def test_an_empty_chat_offers_questions_about_the_page(seeded, user, monkeypatch):
    from nutrition.pages import ask
    _, ids = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    await user.open(f'/food/{ids["chicken"]}')
    user.find(marker="ask-open").click()
    await user.should_see("How much of this food did I eat in the last 30 days?")
    assert ask.suggestions("/today")[:2] == ["How is this day going so far?",
                                            "Why was last Friday graded so low?"]
    assert ask.suggestions("/settings") == ask.SUGGESTIONS[:ask.SHOWN_SUGGESTIONS]
    assert len(set(ask.suggestions("/trends"))) == ask.SHOWN_SUGGESTIONS


async def test_it_knows_when_his_log_starts(seeded):
    """Asked about all his days it guessed 2015, which the look-ups refuse
    (22 December)."""
    db, _ = seeded
    client = Scripted(response(text("Fine.")))
    await chat.ask(db, [], "How is my diet over all my days?", client=client)
    sent = client.sent[0]
    assert f"The first day in his log is {db.first_log_day()}." in instructions(sent)
    assert "first day in his log" not in sent["system"][0]["text"]     # the cached part
    assert "first day in his log" not in chat.system_prompt()          # nothing logged yet
