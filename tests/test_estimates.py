"""The values of a food that is not in the library come from a more capable
model than the chat's (nutrition/estimates.py, and how chat.ask uses it).
Scripted client: no network, no key."""
from __future__ import annotations

import json

import pytest

from nutrition import chat, chat_actions, estimates, settings
from tests.test_chat import Scripted, response, text, use
from tests.test_plate import ESTIMATE, KAPSALON, estimated

FOODS = [{"name": "Kapsalon", "description": KAPSALON["description"], "grams": 450}]
# 4*11 + 4*14 + 9*14 = 226 kcal from the macros, not 120
WRONG = {**ESTIMATE, "energy_kcal": 120}


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


# --- estimates.refine -------------------------------------------------------------
async def test_the_estimate_is_asked_with_the_description_the_amount_and_the_photo(db):
    client = Scripted(estimated())
    photo = {"mime": "image/webp", "data": "AAAA"}
    made = await estimates.refine(db, FOODS, model=chat.MODELS["balanced"],
                                  client=client, question="What is on my plate?",
                                  photo=photo)
    (sent,) = client.sent
    assert sent["model"] == "claude-sonnet-5-5" and sent["tools"] == [estimates.ESTIMATES]
    assert sent["max_tokens"] == estimates.MAX_TOKENS and "thinking" not in sent
    image, words = sent["messages"][0]["content"]
    assert image["source"] == {"type": "base64", "media_type": "image/webp", "data": "AAAA"}
    asked = json.loads(words["text"].split("\n")[1])
    assert asked == [{"number": 1, "name": "Kapsalon", "grams_eaten": 450,
                      "description": KAPSALON["description"]}]
    assert "What he asked: What is on my plate?" in words["text"]

    assert made.error == "" and len(made.values) == 1
    values = made.values[0]
    assert (values["energy_kcal"], values["fat_g"], values["is_estimate"]) == (230, 14, 1)
    assert values["sodium_mg"] == pytest.approx(440)          # from the salt
    assert (made.tokens_in, made.tokens_out) == (1000, 100)


async def test_without_a_photo_only_words_are_sent(db):
    client = Scripted(estimated())
    await estimates.refine(db, FOODS, model=chat.MODELS["balanced"], client=client)
    (words,) = client.sent[0]["messages"][0]["content"]
    assert words["type"] == "text" and "What he asked" not in words["text"]


async def test_energy_that_does_not_go_with_the_macros_is_sent_back_once(db):
    client = Scripted(estimated(WRONG, "est_1"), estimated(call_id="est_2"))
    made = await estimates.refine(db, FOODS, model=chat.MODELS["balanced"], client=client)
    assert made.values[0]["energy_kcal"] == 230 and made.error == ""
    assert (made.tokens_in, made.tokens_out) == (2000, 200)
    back = client.sent[1]["messages"][-1]["content"][0]
    assert back["type"] == "tool_result" and back["tool_use_id"] == "est_1"
    assert back["is_error"] and "does not go with the macros" in back["content"]


async def test_a_second_wrong_answer_gives_no_values(db):
    client = Scripted(estimated(WRONG), estimated(WRONG, "est_2"))
    made = await estimates.refine(db, FOODS, model=chat.MODELS["balanced"], client=client)
    assert made.values is None and "does not go with the macros" in made.error
    assert len(client.sent) == estimates.TRIES


async def test_the_ordinary_checks_hold_too(db):
    sugar = {**ESTIMATE, "sugar_g": 30}                       # more than the carbs
    made = await estimates.refine(db, FOODS, model=chat.MODELS["balanced"],
                                  client=Scripted(estimated(sugar), estimated(sugar)))
    assert made.values is None and "sugar_g is more than carbs_g" in made.error


async def test_every_food_has_to_be_there(db):
    two = FOODS + [{"name": "Frikandel", "description": "deep-fried sausage", "grams": 70}]
    made = await estimates.refine(db, two, model=chat.MODELS["balanced"],
                                  client=Scripted(estimated(), estimated()))
    assert made.values is None and made.error == "food 2 (Frikandel) is missing"


@pytest.mark.parametrize("reply, why", [
    (response(text("About 230 kcal per 100 g.")), "it gave no estimate"),
    (response(stop="max_tokens"), "it ran out of room"),
    (RuntimeError("no network"), "RuntimeError: no network"),
])
async def test_what_goes_wrong_comes_back_without_raising(db, reply, why):
    made = await estimates.refine(db, FOODS, model=chat.MODELS["balanced"],
                                  client=Scripted(reply))
    assert (made.values, made.error) == (None, why)


def test_the_energy_check_leaves_drinks_and_round_labels_alone():
    assert chat_actions.energy_mismatch({"energy_kcal": 2, "protein_g": 0.1}) is None
    assert chat_actions.energy_mismatch(
        {"energy_kcal": 63, "protein_g": 11, "carbs_g": 4, "fat_g": 0.2}) is None
    assert chat_actions.energy_mismatch(WRONG)


# --- which model -----------------------------------------------------------------
@pytest.mark.parametrize("chat_model, estimator", [
    ("fast", "balanced"), ("balanced", "balanced"), ("best", "best")])
def test_fast_never_estimates(chat_model, estimator):
    assert chat.estimate_model(chat.MODELS[chat_model]) == chat.MODELS[estimator]


def _plate(ids):
    return {"items": [{"food_id": ids["chicken"], "grams": 150}, KAPSALON]}


async def test_a_new_food_in_a_proposal_gets_the_balanced_models_values(seeded):
    db, ids = seeded
    client = Scripted(response(use("propose_log", _plate(ids)), stop="tool_use"),
                      estimated(),
                      response(text("Chicken and a kapsalon.")))
    reply = await chat.ask(db, [], "I had chicken and a kapsalon", client=client)
    models = [sent["model"] for sent in client.sent]
    assert models == [chat.MODELS["fast"], chat.MODELS["balanced"], chat.MODELS["fast"]]

    kapsalon = reply.proposal["items"][1]
    assert kapsalon["new"]["energy_kcal"] == 230 and kapsalon["new"]["is_estimate"] == 1
    assert kapsalon["estimated_by"] == "Balanced"
    assert kapsalon["energy_kcal"] == round(230 * 4.5)
    # the chat model hears the values it is to talk about, and saves nothing
    told = json.loads(client.sent[2]["messages"][-1]["content"][0]["content"])
    assert told["items"][1]["new"]["energy_kcal"] == 230 and told["saved"] is False
    assert "Kapsalon" not in [f["name"] for f in db.foods()]

    spent = chat.usage(db)
    assert spent["input_tokens"] == 3000
    assert spent["cost"] == pytest.approx(chat.cost(chat.MODELS["fast"], 2000, 200)
                                          + chat.cost(chat.MODELS["balanced"], 1000, 100))
    assert reply.cost == pytest.approx(spent["cost"])


async def test_on_best_the_estimate_comes_from_best(seeded):
    db, ids = seeded
    settings.set_value(db, "assistant_model", "best")
    client = Scripted(response(use("propose_log", _plate(ids)), stop="tool_use"),
                      estimated(), response(text("Here it is.")))
    reply = await chat.ask(db, [], "I had chicken and a kapsalon", client=client)
    assert [sent["model"] for sent in client.sent] == [chat.MODELS["best"]] * 3
    assert reply.proposal["items"][1]["estimated_by"] == "Best"


async def test_a_failed_estimate_shows_no_list(seeded):
    db, ids = seeded
    client = Scripted(response(use("propose_log", _plate(ids)), stop="tool_use"),
                      estimated(WRONG), estimated(WRONG, "est_2"),
                      response(text("I could not estimate the kapsalon; ask again.")))
    reply = await chat.ask(db, [], "I had chicken and a kapsalon", client=client)
    assert reply.proposal is None and reply.text.startswith("I could not estimate")
    result = client.sent[3]["messages"][-1]["content"][0]
    assert result["is_error"] and "give no numbers of your own" in result["content"]


async def test_a_food_from_the_library_needs_no_estimate(seeded):
    db, ids = seeded
    plate = {"items": [{"food_id": ids["chicken"], "grams": 150}]}
    client = Scripted(response(use("propose_log", plate), stop="tool_use"),
                      response(text("Chicken.")))
    reply = await chat.ask(db, [], "I had chicken", client=client)
    assert len(client.sent) == 2 and reply.proposal["items"][0]["food_id"] == ids["chicken"]


LABEL = {"name": "Skyr", "brand": "Arla", "serving_grams": 150, "estimate": False,
         "per_100g": {"energy_kcal": 63, "protein_g": 11, "carbs_g": 4, "sugar_g": 4,
                      "fat_g": 0.2, "saturated_g": 0.1, "salt_g": 0.1}}


async def test_a_new_food_from_a_label_is_not_estimated(seeded):
    db, _ = seeded
    client = Scripted(response(use("propose_food", LABEL), stop="tool_use"),
                      response(text("Check it, please.")))
    reply = await chat.ask(db, [], "Here is the label", client=client)
    assert len(client.sent) == 2
    assert reply.new_food["energy_kcal"] == 63 and reply.new_food["is_estimate"] == 0
    assert "estimated_by" not in reply.new_food


async def test_a_new_food_without_a_label_takes_the_estimators_values(seeded):
    db, _ = seeded
    guess = {"name": "Kapsalon", "brand": "", "serving_grams": 450, "estimate": True,
             "description": KAPSALON["description"],
             "per_100g": {"energy_kcal": 150, "protein_g": 5, "carbs_g": 20, "fat_g": 5.5}}
    client = Scripted(response(use("propose_food", guess), stop="tool_use"),
                      estimated(), response(text("An estimate, to check.")))
    reply = await chat.ask(db, [], "Add a kapsalon to my library", client=client)
    assert client.sent[1]["model"] == chat.MODELS["balanced"]
    asked = client.sent[1]["messages"][0]["content"][-1]["text"]
    assert KAPSALON["description"] in asked
    food = reply.new_food
    assert (food["energy_kcal"], food["fat_g"], food["is_estimate"]) == (230, 14, 1)
    assert (food["name"], food["serving_grams"], food["estimated_by"]) == (
        "Kapsalon", 450, "Balanced")
