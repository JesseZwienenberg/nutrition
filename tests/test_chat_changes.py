"""Changing what is already logged by chat (chat_actions.propose_changes):
the checks, applying (all or nothing), the conversation and the card in the
panel. Nothing changes until Apply. Scripted client: no network, no key."""
from __future__ import annotations

import json
import re

import pytest
from nicegui.testing import User

from nutrition import assistant, chat, chat_actions
from nutrition.pages import today
from tests.scenario import day
from tests.test_chat import Scripted, _until, instructions, response, text, use


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def _grams(db, entry_id: int) -> float | None:
    row = db.entries_by_id([entry_id]).get(entry_id)
    return None if row is None else row["grams"]


def test_day_summary_names_each_entry(seeded):
    db, ids = seeded
    out = assistant.call(db, "day_summary", {"day": day(1)})
    e = ids["entries"]
    assert e["d1_chicken"] in {x["entry_id"] for x in out["entries"]}
    assert [x["entry_id"] for x in out["planned"]] == [e["d1_planned"]]


def test_a_proposal_spells_out_each_change(seeded):
    db, ids = seeded
    e = ids["entries"]
    out = chat_actions.check_changes(db, {"changes": [
        {"entry_id": e["d2_banana_a"], "action": "amount", "grams": 60},
        {"entry_id": e["d1_milk"], "action": "move", "day": "today"},
        {"entry_id": e["d3_cake"], "action": "remove"},
        {"entry_id": e["d1_planned"], "action": "eaten"}]})
    amount, move, remove, eaten = out["proposal"]["changes"]
    assert (amount["name"], amount["day"], amount["grams"], amount["grams_after"]) == (
        "Banana", day(2), 120, 60)
    assert amount["kcal_after"] == round(amount["kcal"] / 2)
    assert (move["day"], move["day_after"]) == (day(1), day(0))
    assert remove["action"] == "remove" and remove["kcal"] > 0
    assert eaten["planned"] is True
    json.dumps(out)
    assert db.entries_by_id([e["d3_cake"]])                     # nothing changed yet


@pytest.mark.parametrize("change, word", [
    ({"entry_id": 999999, "action": "remove"}, "no entry"),
    ({"entry_id": "x", "action": "remove"}, "entry_id"),
    ({"entry_id": None, "action": "remove"}, "entry_id"),
    ({"action": "explode"}, "action must be"),
    ({"action": "amount"}, "needs grams"),
    ({"action": "amount", "grams": 0}, "above 0"),
    ({"action": "amount", "grams": 50000}, "at most"),
    ({"action": "move", "day": "someday"}, "ISO date"),
    ({"action": "move", "day": "2001-01-01"}, "more than a year"),
    ({"action": "eaten"}, "not planned"),
])
def test_a_bad_change_goes_back_to_the_model(seeded, change, word):
    db, ids = seeded
    change = {"entry_id": ids["entries"]["d2_banana_a"], **change}
    out = chat_actions.check_changes(db, {"changes": [change]})
    assert word in out["error"], out


def test_one_change_per_entry_and_not_to_the_same_day(seeded):
    db, ids = seeded
    banana = ids["entries"]["d2_banana_a"]
    twice = chat_actions.check_changes(db, {"changes": [
        {"entry_id": banana, "action": "remove"},
        {"entry_id": banana, "action": "amount", "grams": 10}]})
    assert "once" in twice["error"]
    same = chat_actions.check_changes(db, {"changes": [
        {"entry_id": banana, "action": "move", "day": day(2)}]})
    assert "already" in same["error"]
    assert "at least one" in chat_actions.check_changes(db, {"changes": []})["error"]


def test_applying_makes_every_change(seeded):
    db, ids = seeded
    e = ids["entries"]
    proposal = chat_actions.check_changes(db, {"changes": [
        {"entry_id": e["d2_banana_a"], "action": "amount", "grams": 60},
        {"entry_id": e["d1_milk"], "action": "move", "day": day(0)},
        {"entry_id": e["d3_cake"], "action": "remove"},
        {"entry_id": e["d1_planned"], "action": "eaten"}]})["proposal"]
    chat_actions.apply_changes(db, proposal)
    rows = db.entries_by_id([e["d2_banana_a"], e["d1_milk"], e["d3_cake"],
                             e["d1_planned"]])
    assert rows[e["d2_banana_a"]]["grams"] == 60
    assert rows[e["d1_milk"]]["day"] == day(0)
    assert e["d3_cake"] not in rows
    assert rows[e["d1_planned"]]["planned"] == 0


def test_a_new_amount_keeps_an_entrys_own_ingredients_in_proportion(seeded):
    db, ids = seeded
    entry = ids["entries"]["d4_wrap_custom"]          # chicken 200 g + wrap 60 g
    before = {c["food_id"]: c["grams"] for c in db.entry_components(entry)}
    proposal = chat_actions.check_changes(db, {"changes": [
        {"entry_id": entry, "action": "amount", "grams": 130}]})["proposal"]
    chat_actions.apply_changes(db, proposal)
    after = {c["food_id"]: c["grams"] for c in db.entry_components(entry)}
    assert after == {k: pytest.approx(v / 2) for k, v in before.items()}
    assert _grams(db, entry) == pytest.approx(130)


def test_changes_are_all_or_nothing(seeded):
    db, ids = seeded
    e = ids["entries"]
    with pytest.raises(ValueError):
        db.apply_entry_changes([
            {"entry_id": e["d3_cake"], "action": "remove"},
            {"entry_id": e["d2_banana_a"], "action": "explode"}])
    assert db.entries_by_id([e["d3_cake"]])             # the removal was rolled back


async def test_the_conversation_proposes_and_changes_nothing(seeded):
    db, ids = seeded
    banana = ids["entries"]["d2_banana_a"]
    client = Scripted(
        response(use("day_summary", {"day": day(2)}), stop="tool_use"),
        response(use("propose_changes", {"changes": [
            {"entry_id": banana, "action": "amount", "grams": 80}]}, "call_2"),
            stop="tool_use"))
    reply = await chat.ask(db, [], "The banana two days ago was only 80 g", client=client)
    assert not reply.error and reply.lookups == [("day_summary", {"day": day(2)})]
    (change,) = reply.changes["changes"]
    assert (change["entry_id"], change["grams_after"]) == (banana, 80)
    assert reply.text == "1 change is ready. Nothing is changed yet: tap Apply."
    assert len(client.sent) == 2              # no round more to describe the card
    assert chat_actions.PROPOSE_CHANGES in client.sent[0]["tools"]
    assert "propose_changes" in instructions(client.sent[0])
    assert _grams(db, banana) == 120                     # nothing written


async def _ask_for_a_change(user: User, monkeypatch, ids) -> int:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    cake = ids["entries"]["d3_cake"]
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(use("propose_changes", {"changes": [
            {"entry_id": cake, "action": "remove"}]}), stop="tool_use"),
        response(text("Here it is."))))
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Take the cake out")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-changes")
    from datetime import date
    d = date.fromisoformat(day(3))
    await user.should_see(f"Take out Birthday cake, 120 g ({d:%a} {d.day} {d:%b})")
    return cake


async def test_the_panel_applies_only_on_apply(seeded, user: User, monkeypatch):
    db, ids = seeded
    cake = await _ask_for_a_change(user, monkeypatch, ids)
    assert db.entries_by_id([cake])                      # shown, not done
    user.find(marker="ask-changes-apply").click()
    await user.should_see("Changed")
    assert not db.entries_by_id([cake])


def _lit(user: User) -> set[str]:
    """The lines of the day that are lit up."""
    return {mark for e in user.find(marker="just-added").elements for mark in e._markers
            if mark.startswith("entry-")}


async def test_after_apply_the_day_goes_to_the_changed_lines(seeded, user: User, monkeypatch):
    """The page of the first change, at what changed there: not at what is out,
    or on another day. No Undo: that is for what Add put in."""
    db, ids = seeded
    e = ids["entries"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(response(
        use("propose_changes", {"changes": [
            {"entry_id": e["d1_milk"], "action": "move", "day": "today"},
            {"entry_id": e["d0_oats"], "action": "amount", "grams": 80},
            {"entry_id": e["d0_planned_meal"], "action": "remove"},
            {"entry_id": e["d2_banana_a"], "action": "amount", "grams": 60}]}),
        stop="tool_use")))
    scrolled = []
    user.javascript_rules[re.compile(re.escape(today._TO_WHAT_WAS_ADDED))] = (
        lambda _: scrolled.append(user.back_history[-1]))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("De melk was vandaag, en het was 80 g havermout")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-changes")
    user.find(marker="ask-changes-apply").click()
    await user.should_see(marker="just-added")
    assert _lit(user) == {f'entry-{e["d1_milk"]}', f'entry-{e["d0_oats"]}'}
    await user.should_not_see(marker="ask-box")
    await user.should_not_see(marker="undo-bar")
    await _until(lambda: scrolled, "the page scrolled to them")
    assert scrolled == [f"/today/{day(0)}"]


async def test_after_taking_something_out_there_is_nothing_to_go_to(
        seeded, user: User, monkeypatch):
    db, ids = seeded
    await _ask_for_a_change(user, monkeypatch, ids)
    user.find(marker="ask-changes-apply").click()
    await user.should_see("Changed")
    await _until(lambda: user.back_history[-1] == f"/today/{day(3)}", "that day's page")
    await user.should_not_see(marker="just-added")


async def test_cancel_changes_nothing(seeded, user: User, monkeypatch):
    db, ids = seeded
    cake = await _ask_for_a_change(user, monkeypatch, ids)
    user.find(marker="ask-changes-cancel").click()
    await user.should_see("Cancelled, nothing was changed.")
    assert db.entries_by_id([cake])
