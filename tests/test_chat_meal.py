"""A meal from a recipe by chat (chat_actions.propose_meal): the checks, the
conversation, and the card that opens the meal builder filled in. Nothing is
saved until the meal builder's Save. Scripted client: no network, no key."""
from __future__ import annotations

import json

import pytest
from nicegui.testing import User

from nutrition import chat, chat_actions
from tests.test_chat import Scripted, response, text, use


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def _porridge(ids, **extra) -> dict:
    return {"name": "Havermout met banaan", "portions": 2, "portion_name": "kom",
            "ingredients": [{"food_id": ids["oats"], "grams": 160},
                            {"food_id": ids["milk"], "grams": 500},
                            {"food_id": ids["banana"], "grams": 240}],
            "missing": ["kaneel"], **extra}


def test_a_meal_proposal_adds_up_the_recipe(seeded):
    db, ids = seeded
    out = chat_actions.check_meal(db, _porridge(ids))["proposal"]
    foods = db.get_foods([ids["oats"], ids["milk"], ids["banana"]])
    total = sum(round(foods[i["food_id"]]["energy_kcal"] * i["grams"] / 100)
                for i in out["ingredients"])
    assert out["energy_kcal"] == total and out["kcal_per_portion"] == round(total / 2)
    assert [i["name"] for i in out["ingredients"]] == ["Oats", "Whole milk", "Banana"]
    assert out["missing"] == ["kaneel"] and out["portion_name"] == "kom"
    json.dumps(out)


@pytest.mark.parametrize("change, word", [
    ({"name": " "}, "needs a name"),
    ({"name": "Chicken wrap"}, "already a food"),
    ({"portions": 0}, "portions must be"),
    ({"portions": "lots"}, "portions must be a number"),
    ({"ingredients": []}, "at least one"),
    ({"ingredients": [{"food_id": 999999, "grams": 50}]}, "no food with id"),
    ({"ingredients": [{"food_id": "x", "grams": 50}]}, "food_id"),
    ({"ingredients": [{"food_id": 1, "grams": 0}]}, "above 0"),
])
def test_a_bad_meal_goes_back_to_the_model(seeded, change, word):
    db, ids = seeded
    out = chat_actions.check_meal(db, _porridge(ids, **change))
    assert word in out["error"], out


async def test_the_conversation_proposes_a_meal_and_saves_nothing(seeded):
    db, ids = seeded
    before = len(db.foods())
    client = Scripted(
        response(use("search_foods", {"query": "havermout"}), stop="tool_use"),
        response(use("propose_meal", _porridge(ids), "call_2"), stop="tool_use"),
        response(text("Here it is; cinnamon isn't in your library.")))
    reply = await chat.ask(db, [], "Recipe: 160 g oats, 500 ml milk, 2 bananas, "
                                   "cinnamon. Makes 2 bowls.", client=client)
    assert reply.meal["name"] == "Havermout met banaan" and not reply.error
    told = json.loads(client.sent[-1]["messages"][-1]["content"][0]["content"])
    assert told["saved"] is False
    assert chat_actions.PROPOSE_MEAL in client.sent[0]["tools"]
    assert "propose_meal" in client.sent[0]["system"]
    assert len(db.foods()) == before


async def test_the_card_opens_the_meal_builder_filled_in(seeded, user: User, monkeypatch):
    db, ids = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(use("propose_meal", _porridge(ids)), stop="tool_use"),
        response(text("Here it is."))))
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("My porridge recipe")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-meal")
    await user.should_see("New meal: Havermout met banaan")
    await user.should_see(marker="ask-meal-missing")
    assert "Havermout met banaan" not in {f["name"] for f in db.foods()}
    user.find(marker="ask-meal-check").click()
    await user.should_see("New meal")
    user.find(marker="meal-save").click()
    await user.should_see("Meal saved")
    meal = next(f for f in db.foods() if f["name"] == "Havermout met banaan")
    assert meal["is_meal"] and meal["serving_label"] == "kom"
    assert meal["recipe_portions"] == 2
    parts = {c["food_id"]: c["grams"] for c in db.meal_components(meal["id"])}
    assert parts == {ids["oats"]: 160, ids["milk"]: 500, ids["banana"]: 240}
    await user.should_see("Saved in your library.")
