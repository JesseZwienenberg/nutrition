"""The chat made cheaper and faster (13 December): the prompt cache, one
search for everything, a card without a round to describe it, and the same
values for the same thing twice. Scripted client: no network, no key."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from nutrition import assistant, chat, chat_actions
from nutrition.db import today_iso
from tests.scenario import day
from tests.test_chat import Scripted, response, text, use
from tests.test_plate import ESTIMATE, KAPSALON, estimated


# --- the prompt cache --------------------------------------------------------------
def test_cached_tokens_are_counted_at_their_own_price():
    plain = chat.cost("claude-haiku-5-5", 1_000_000, 0)
    assert chat.cost("claude-haiku-5-5", 0, 0, cache_read=1_000_000) == pytest.approx(plain / 10)
    assert chat.cost("claude-haiku-5-5", 0, 0, cache_written=1_000_000) == pytest.approx(
        plain * 1.25)


async def test_what_the_cache_stored_and_gave_back_is_in_the_cost_and_the_usage(seeded):
    db, _ = seeded
    stored = NS(content=[text("ok")], stop_reason="end_turn",
                usage=NS(input_tokens=200, output_tokens=50,
                         cache_creation_input_tokens=15_000, cache_read_input_tokens=0))
    read = NS(content=[text("ok")], stop_reason="end_turn",
              usage=NS(input_tokens=200, output_tokens=50,
                       cache_creation_input_tokens=300, cache_read_input_tokens=15_000))
    first = await chat.ask(db, [], "hello", client=Scripted(stored))
    second = await chat.ask(db, [], "hello again", client=Scripted(read))
    assert first.cost == pytest.approx(chat.cost(chat.DEFAULT_MODEL, 200, 50, 15_000, 0))
    assert second.cost == pytest.approx(chat.cost(chat.DEFAULT_MODEL, 200, 50, 300, 15_000))
    assert second.cost < first.cost / 5          # a follow-up reads, it does not pay again
    spent = chat.usage(db)
    assert spent["input_tokens"] == 200 + 15_000 + 200 + 300 + 15_000
    assert spent["cost"] == pytest.approx(first.cost + second.cost, abs=1e-6)


def test_the_cached_part_of_the_instructions_does_not_change_with_the_page():
    here = chat.system_blocks(where="Today, the day 2026-12-08", about="I play padel.")
    there = chat.system_blocks(where="Trends")
    assert here[0] == there[0] and here[0]["cache_control"] == chat.CACHE
    assert "2026-12-08" in here[1]["text"] and "padel" in here[1]["text"]
    assert "cache_control" not in here[1]
    assert chat.system_prompt(where="Trends").endswith(there[1]["text"])
    assert len(chat.system_blocks()) == 1


# --- one search for everything ------------------------------------------------------
def test_one_call_looks_up_several_things(seeded):
    db, ids = seeded
    found = assistant.call(db, "search_foods", {"queries": ["chick", "oat", "unicorn"]})
    chick, oat, unicorn = found["results"]
    assert chick["query"] == "chick"
    assert ids["chicken"] in [f["food_id"] for f in chick["foods"]]
    assert oat["foods"] and unicorn == {"query": "unicorn", "matches_in_total": 0,
                                        "foods": []}
    assert "error" in assistant.call(db, "search_foods", {"queries": []})
    assert "error" in assistant.call(db, "search_foods", {"queries": ["a"] * 9})


def test_a_food_is_found_by_its_brand_and_its_variation(data_dir):
    from bench import library
    from nutrition.db import NutritionDB
    db = NutritionDB()
    ids = library.build(db)
    pizza, kwark = assistant.search_foods(
        db, queries=["pizza margherita dr oetker", "magere kwark"])["results"]
    assert [f["food_id"] for f in pizza["foods"]] == [ids["pizza"]] and "near" not in pizza
    assert [f["food_id"] for f in kwark["foods"]] == [ids["kwark_mager"]]


def test_no_food_with_every_word_gives_the_similar_ones_marked_near(data_dir):
    from bench import library
    from nutrition.db import NutritionDB
    db = NutritionDB()
    ids = library.build(db)
    result, = assistant.search_foods(db, queries=["klein bolletje kipfilet"])["results"]
    assert result["near"] is True and result["matches_in_total"] == 0
    assert {ids["kip_rauw"], ids["kip_beleg"]} == {f["food_id"] for f in result["foods"]}
    single = assistant.search_foods(db, "banaan")
    assert single["foods"][0]["food_id"] == ids["banaan"] and "near" not in single


# --- a card needs no round to describe it ---------------------------------------------
def test_the_line_the_app_writes_with_a_card_is_in_his_language(seeded):
    db, ids = seeded
    card = chat_actions.check(db, {"day": "yesterday", "planned": True, "items": [
        {"food_id": ids["chicken"], "grams": 100},
        {"food_id": ids["banana"], "grams": 100}]})["proposal"]
    assert chat.card_line("Plan gisteren voor me", proposal=card).startswith(
        "Plan voor gisteren: 2 regels, ")
    assert chat.card_line("I had these yesterday", proposal=card).startswith(
        "Plan for yesterday: 2 lines, ")
    assert chat.dutch("Kapsalon gegeten") and chat.dutch("Tony's 180 g")   # in doubt, Dutch
    assert not chat.dutch("I had two stroopwafels")
    for words in (chat.card_line("x", changes={"changes": [1, 2]}),
                  chat.card_line("x", meal={"name": "Pap"}),
                  chat.card_line("x", new_food={"name": "Skyr", "is_estimate": 1})):
        assert "Nog niet" in words or "Nog niets" in words


async def test_a_card_that_failed_still_goes_back_to_the_model(seeded):
    db, ids = seeded
    client = Scripted(
        response(use("propose_log", {"note": "x", "items": [
            {"food_id": 999999, "grams": 50}]}), stop="tool_use"),
        response(use("propose_log", {"note": "Ik nam 150 g.", "items": [
            {"food_id": ids["chicken"], "grams": 150}]}, "call_2"), stop="tool_use"))
    reply = await chat.ask(db, [], "Ik heb kip gegeten", client=client)
    assert reply.proposal["items"][0]["grams"] == 150 and reply.text == "Ik nam 150 g."
    assert len(client.sent) == 2


# --- the same thing twice: the same values, no new estimate ------------------------------
def _logged_once(db, name="Kapsalon", grams=450.0) -> int:
    values = chat_actions.check_food(db, {"name": name, "estimate": True,
                                          "per_100g": ESTIMATE}, for_form=True)["proposal"]
    db.add_entries(day(3), [(chat_actions.once({**values, "icon": "🥙"}), grams)])
    return db.entries_for_day(day(3))[-1]["food_id"]


def test_what_he_logged_once_is_offered_again(seeded):
    db, _ = seeded
    once_id = _logged_once(db)
    result, = assistant.search_foods(db, queries=["kapsalon"])["results"]
    assert result["foods"] == []                        # it is not in his library
    assert result["eaten_before"] == [{
        "once_id": once_id, "name": "Kapsalon", "last_logged": day(3), "grams_then": 450,
        "kcal_per_100g": ESTIMATE["energy_kcal"], "an_estimate": True}]
    assert db.once_foods()[0]["id"] == once_id          # newest first


async def test_same_as_gives_the_values_of_last_time_without_an_estimate(seeded):
    db, _ = seeded
    once_id = _logged_once(db)
    client = Scripted(response(use("propose_log", {"items": [
        {"same_as": once_id, "grams": 500}]}), stop="tool_use"))
    reply = await chat.ask(db, [], "Weer een kapsalon gegeten", client=client)
    assert len(client.sent) == 1                        # the estimator was not asked
    item, = reply.proposal["items"]
    assert (item["name"], item["values_from"], item["source"]) == ("Kapsalon", "earlier",
                                                                   day(3))
    assert item["new"]["energy_kcal"] == ESTIMATE["energy_kcal"]
    assert item["new"]["is_estimate"] == 1 and item["new"]["icon"] == "🥙"
    assert item["energy_kcal"] == round(ESTIMATE["energy_kcal"] * 5)
    assert chat_actions.source_text(item) == f"the same values as on {day(3)} (an estimate)"
    item["choice"] = "once"
    chat_actions.apply(db, reply.proposal)
    again = db.get_food(db.entries_for_day(today_iso())[-1]["food_id"])
    assert again["energy_kcal"] == ESTIMATE["energy_kcal"] and again["is_estimate"] == 1
    for wrong in (999999, "x"):
        assert "eaten_before" in chat_actions.check(db, {"items": [
            {"same_as": wrong, "grams": 100}]})["error"]


async def test_the_same_name_again_is_not_estimated_again(seeded):
    db, ids = seeded
    _logged_once(db)
    plate = {"items": [{"food_id": ids["chicken"], "grams": 150}, KAPSALON]}
    client = Scripted(response(use("propose_log", plate), stop="tool_use"), estimated())
    reply = await chat.ask(db, [], "I had chicken and a kapsalon", client=client)
    assert len(client.sent) == 1 and client.replies       # the estimate was never asked for
    assert reply.proposal["items"][1]["values_from"] == "earlier"
    assert reply.cost == pytest.approx(chat.cost(chat.DEFAULT_MODEL, 1000, 100))
