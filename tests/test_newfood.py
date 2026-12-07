"""A food that is not in the library, filled in by Claude from the add sheet
(nutrition/newfood.py, the sheet's steps in pages/today.py), the emoji on a
food's tile (foods.icon) and the estimator's usual portion. Scripted client:
no network, no key."""
from __future__ import annotations

import io
import json
from datetime import date

import pytest
from nicegui.testing import User

from nutrition import chat, estimates, newfood, quick
from nutrition.db import clean_icon
from tests.test_chat import Scripted, response, use
from tests.test_plate import ESTIMATE

TODAY = date.today().isoformat()


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def filled_in(per_100g: dict | None = None, call_id: str = "est_1", **extra):
    """The estimator's answer for one food, with a portion and an emoji."""
    line = {"number": 1, "per_100g": per_100g or ESTIMATE, "portion_g": 450,
            "portion_name": "portie", "emoji": "🍟", **extra}
    return response(use("estimates", {"foods": [line]}, call_id), stop="tool_use")


def _photo() -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 120, 40)).save(buffer, "JPEG")
    return buffer.getvalue()


# --- the estimator's portion and emoji ------------------------------------------
async def test_the_estimate_brings_a_portion_and_an_emoji(db):
    made = await estimates.refine(db, [{"name": "Kapsalon", "description": ""}],
                                  model=chat.MODELS["balanced"],
                                  client=Scripted(filled_in()))
    values = made.values[0]
    assert (values["serving_grams"], values["serving_label"]) == (450, "portie")
    assert values["icon"] == "🍟" and values["portion_given"] is True


async def test_an_odd_portion_or_emoji_is_left_out_not_sent_back(db):
    client = Scripted(filled_in(portion_g=99999, emoji="fries"))
    made = await estimates.refine(db, [{"name": "Kapsalon", "description": ""}],
                                  model=chat.MODELS["balanced"], client=client)
    values = made.values[0]
    assert len(client.sent) == 1                        # not a reason to ask again
    assert values["serving_grams"] == 100 and values["portion_given"] is False
    assert values["icon"] == ""


def test_an_icon_is_one_emoji_or_nothing():
    assert clean_icon(" 🍎 ") == "🍎"
    assert clean_icon("🇳🇱") == "🇳🇱"                      # a flag is two characters
    assert clean_icon("👨‍🍳") == "👨‍🍳"                    # joined ones too
    for odd in (None, "", "apple", "A", "7", "🍎" * 17):
        assert clean_icon(odd) == ""


# --- filling in -------------------------------------------------------------------
async def test_fill_in_asks_the_estimator_and_counts_the_cost(db):
    client = Scripted(filled_in())
    made = await newfood.fill_in(db, " Kapsalon ", "from the snack bar", client=client)
    (sent,) = client.sent
    assert sent["model"] == chat.MODELS["balanced"]       # never Fast
    (words,) = sent["messages"][0]["content"]
    asked = json.loads(words["text"].split("\n")[1])
    assert asked[0]["name"] == "Kapsalon" and asked[0]["description"] == "from the snack bar"
    v = made.values
    assert made.error == "" and v["name"] == "Kapsalon" and v["is_estimate"] == 1
    assert (v["energy_kcal"], v["icon"], v["serving_grams"]) == (230, "🍟", 450)
    assert made.cost == pytest.approx(chat.cost(chat.MODELS["balanced"], 1000, 100))
    spent = chat.usage(db)
    assert spent["estimates"] == 1 and spent["questions"] == 0
    assert spent["cost"] == pytest.approx(made.cost)


async def test_fill_in_on_best_estimates_with_best(db):
    from nutrition import settings
    settings.set_value(db, "assistant_model", "best")
    client = Scripted(filled_in())
    await newfood.fill_in(db, "Kapsalon", client=client)
    assert client.sent[0]["model"] == chat.MODELS["best"]


async def test_a_photo_goes_along(db):
    client = Scripted(filled_in())
    await newfood.fill_in(db, "Kapsalon", photo=_photo(), client=client)
    image, words = client.sent[0]["messages"][0]["content"]
    assert image["type"] == "image" and image["source"]["media_type"].startswith("image/")
    bad = await newfood.fill_in(db, "Kapsalon", photo=b"not a photo", client=Scripted())
    assert bad.values is None and "photo" in bad.error


async def test_fill_in_says_why_not(db, monkeypatch):
    assert "name" in (await newfood.fill_in(db, "  ", client=Scripted())).error
    assert "key" in (await newfood.fill_in(db, "Kapsalon")).error   # no key, no client
    wrong = {**ESTIMATE, "energy_kcal": 120}             # does not go with the macros
    client = Scripted(filled_in(wrong), filled_in(wrong, "est_2"))
    made = await newfood.fill_in(db, "Kapsalon", client=client)
    assert made.values is None and "could not estimate" in made.error
    assert chat.usage(db)["estimates"] == 1              # the attempt still costs
    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "0.0001")
    over = await newfood.fill_in(db, "Kapsalon", client=Scripted())
    assert "budget" in over.error


# --- adding it --------------------------------------------------------------------
async def _values(db) -> dict:
    return (await newfood.fill_in(db, "Kapsalon", client=Scripted(filled_in()))).values


async def test_keeping_it_puts_an_estimate_in_the_library_and_logs_it(db):
    values = await _values(db)
    food_id, entry_id = newfood.add(db, values, 450, TODAY, keep=True)
    food = db.get_food(food_id)
    assert (food["name"], food["is_estimate"], food["archived"]) == ("Kapsalon", 1, 0)
    assert (food["icon"], food["serving_grams"], food["serving_label"]) == (
        "🍟", 450, "portie")
    assert food["energy_kcal"] == 230
    (row,) = db.entries_for_day(TODAY)
    assert (row["food_id"], row["grams"]) == (food_id, 450)
    assert food_id in {f["id"] for f in db.foods()}


async def test_just_this_once_keeps_it_out_of_the_library(db):
    values = await _values(db)
    before = {f["id"] for f in db.foods()}
    food_id, entry_id = newfood.add(db, values, 300, TODAY, keep=False, planned=True)
    assert food_id is None
    (row,) = db.entries_for_day(TODAY, include_planned=True)
    assert row["planned"] and row["grams"] == 300
    once = db.get_food(row["food_id"])
    assert once["is_custom"] == 1 and once["is_estimate"] == 1 and once["archived"] == 1
    assert {f["id"] for f in db.foods()} == before
    assert once["icon"] == "🍟"


def test_an_update_without_an_icon_keeps_it(db):
    food_id = db.upsert_food({"name": "Appel", "energy_kcal": 52, "icon": "🍎"})
    food = db.get_food(food_id)
    db.upsert_food({**{k: v for k, v in food.items() if k != "icon"}, "price": 2,
                    "price_grams": 1000}, food_id)
    assert db.get_food(food_id)["icon"] == "🍎"
    db.upsert_food({**db.get_food(food_id), "icon": ""}, food_id)   # the form emptied it
    assert db.get_food(food_id)["icon"] == ""


def test_the_quick_page_gets_the_icon(db):
    food_id = db.upsert_food({"name": "Appel", "energy_kcal": 52, "icon": "🍎"})
    foods = {f["id"]: f for f in quick.foods_payload(db)["foods"]}
    assert foods[food_id]["icon"] == "🍎"


async def test_the_chats_estimate_keeps_the_estimators_portion(seeded):
    db, _ = seeded
    client = Scripted(
        response(use("propose_food", {"name": "Kapsalon", "estimate": True,
                                      "description": "from the snack bar",
                                      "per_100g": {"energy_kcal": 1}}), stop="tool_use"),
        filled_in(),
        response())
    reply = await chat.ask(db, [], "Add a kapsalon, estimate it", client=client)
    food = reply.new_food
    assert (food["serving_grams"], food["serving_label"], food["icon"]) == (450, "portie", "🍟")


# --- the add sheet ------------------------------------------------------------------
async def _search(user: User, term: str) -> None:
    await user.open("/today")
    user.find(marker="add-food").click()
    await user.should_see("Browse all")
    user.find(marker="sheet-search").type(term)
    await user.should_see(marker="sheet-new-food")


async def test_a_search_that_finds_nothing_offers_claude(seeded, user: User, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    client = Scripted(filled_in())
    monkeypatch.setattr(chat, "_client", lambda: client)
    await _search(user, "Kapsalon")
    await user.should_see("Nothing called “Kapsalon” in your foods.")
    await user.should_see(marker="sheet-off")
    user.find(marker="sheet-fill").click()
    await user.should_see("Let Claude fill it in")
    user.find(marker="fill-about").type("from the snack bar")
    user.find(marker="fill-go").click()
    await user.should_see(marker="filled-keep")
    await user.should_see("ESTIMATE · by Claude (Balanced)")
    await user.should_see("🍟")
    assert next(iter(user.find(marker="filled-grams").elements)).value == 450
    user.find(marker="filled-keep").click()
    await user.should_see("Added Kapsalon, and kept it in your foods")
    (row,) = [r for r in db.entries_for_day(TODAY) if r["name"] == "Kapsalon"]
    assert row["grams"] == 450
    food = db.get_food(row["food_id"])
    assert food["is_estimate"] == 1 and food["icon"] == "🍟" and not food["archived"]


async def test_just_this_once_from_the_sheet(seeded, user: User, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(filled_in()))
    await _search(user, "Kapsalon")
    user.find(marker="sheet-fill").click()
    await user.should_see(marker="fill-go")
    user.find(marker="fill-go").click()
    await user.should_see(marker="filled-once")
    user.find(marker="filled-grams").clear().type("300")
    user.find(marker="filled-once").click()
    await user.should_see("Added Kapsalon")
    (row,) = [r for r in db.entries_for_day(TODAY) if r["name"] == "Kapsalon"]
    assert row["grams"] == 300 and db.get_food(row["food_id"])["is_custom"] == 1
    assert "Kapsalon" not in {f["name"] for f in db.foods()}


async def test_a_failed_estimate_says_why_and_adds_nothing(seeded, user: User, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    wrong = {**ESTIMATE, "energy_kcal": 120}
    monkeypatch.setattr(chat, "_client",
                        lambda: Scripted(filled_in(wrong), filled_in(wrong, "est_2")))
    await _search(user, "Kapsalon")
    user.find(marker="sheet-fill").click()
    await user.should_see(marker="fill-go")
    user.find(marker="fill-go").click()
    await user.should_see(marker="fill-problem")
    await user.should_see("Claude could not estimate it")
    assert not [r for r in db.entries_for_day(TODAY) if r["name"] == "Kapsalon"]


async def test_without_a_key_the_other_ways_remain(seeded, user: User):
    await _search(user, "Kapsalon")
    await user.should_not_see(marker="sheet-fill")
    await user.should_see(marker="sheet-off")
    await user.should_see("New food")


async def test_found_foods_still_offer_a_new_one(seeded, user: User, monkeypatch):
    _, ids = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    await _search(user, "pasta")
    await user.should_see(marker=f'sheettile-{ids["estimate"]}')
    await user.should_see("Not what you meant?")
    await user.should_see(marker="sheet-fill")


async def test_a_new_food_from_the_sheet_goes_on_to_how_much(seeded, user: User):
    db, _ = seeded
    await _search(user, "Ontbijtkoek")
    user.find(marker="sheet-new-form").click()
    await user.should_see("New food")
    await user.should_see(marker="food-icon")
    user.find(marker="food-icon").type("🍞")
    user.find(marker="food-save").click()
    await user.should_see("How much?")
    food = next(f for f in db.foods() if f["name"] == "Ontbijtkoek")
    assert food["icon"] == "🍞"
