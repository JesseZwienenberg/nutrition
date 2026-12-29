"""A new food in the chat that is another kind of one of his products (a
Barebells bar when he has a product "Eiwitreep"): search_foods shows his
products, the card offers to save it as a variation of one, and his switch
and the food form's Save decide."""
from __future__ import annotations

import pytest

from nutrition import assistant, chat, chat_actions
from tests.test_chat import LABEL, Scripted, instructions, response, text, use

WEIZEN = {"name": "Grolsch Weizen", "brand": "Grolsch", "grams": 300,
          "per_100g": {"energy_kcal": 46, "carbs_g": 3.6, "alcohol_g": 4.2},
          "values_from": "him"}


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


# --- what the model sees ---------------------------------------------------------
def test_search_foods_shows_his_products_when_something_is_not_in_his_library(seeded):
    db, ids = seeded
    db.create_product("Wraps", ids["meal_wrap"])             # meals are left out
    found = assistant.search_foods(db, queries=["inedit", "wrap"])
    inedit, = found["results"][0]["foods"]
    assert (inedit["name"], inedit["variation_of"]) == ("Bier - Inedit (Wit)", ids["beer"])
    assert all("variation_of" not in f for f in found["results"][1]["foods"])
    assert "his_products" not in found                       # everything was found

    found = assistant.search_foods(db, queries=["inedit", "barebells"])
    assert found["results"][1]["matches_in_total"] == 0
    assert found["his_products"] == [{"variation_of": ids["beer"], "product": "Bier",
                                      "variations": 3}]
    assert assistant.search_foods(db, query="barebells")["his_products"] == (
        found["his_products"])
    assert "his_products" not in assistant.search_foods(db, query="inedit")


def test_the_tools_and_instructions_say_how():
    item = chat_actions.PROPOSE_LOG["input_schema"]["properties"]["items"]["items"]
    assert item["properties"]["variation_of"]["type"] == "integer"
    assert "variation_of" in chat_actions.PROPOSE_FOOD["input_schema"]["properties"]
    search, = [t for t in assistant.TOOLS if t["name"] == "search_foods"]
    assert "his_products" in search["description"]
    assert "Make it a variation of" in chat._instructions()


# --- the check: a suggestion, never a reason to send the card back ----------------
def test_a_new_food_on_a_card_carries_the_product_it_is_a_variation_of(seeded):
    db, ids = seeded
    item, = chat_actions.check(db, {"items": [{**WEIZEN, "variation_of": ids["beer"]}]}
                               )["proposal"]["items"]
    assert (item["food_id"], item["variation_of"], item["variation_product"]) == (
        None, ids["beer"], "Bier")
    meals = db.create_product("Wraps", ids["meal_wrap"])
    for wrong in (meals, 99999, True, "Bier", None):         # left out, the card stays
        item, = chat_actions.check(db, {"items": [{**WEIZEN, "variation_of": wrong}]}
                                   )["proposal"]["items"]
        assert "variation_of" not in item and item["name"] == "Weizen", wrong
    library, = chat_actions.check(db, {"items": [{"food_id": ids["chicken"], "grams": 100,
                                                  "variation_of": ids["beer"]}]}
                                  )["proposal"]["items"]
    assert "variation_of" not in library                      # only for a new food


def test_a_new_food_for_the_library_carries_it_too(seeded):
    db, ids = seeded
    food = chat_actions.check_food(db, {**LABEL, "variation_of": ids["beer"]})["proposal"]
    assert (food["variation_of"], food["variation_product"]) == (ids["beer"], "Bier")
    assert "variation_of" not in chat_actions.check_food(db, LABEL)["proposal"]
    read = chat_actions.check_food(db, {**LABEL, "variation_of": ids["beer"]},
                                   for_form=True)["proposal"]
    assert "variation_of" not in read                         # a label read into a form


def test_the_history_says_what_was_offered(seeded):
    db, ids = seeded
    proposal = chat_actions.check(db, {"items": [{**WEIZEN, "variation_of": ids["beer"]}]}
                                  )["proposal"]
    note = chat_actions.card_note({"proposal": proposal})
    assert f"offered as a variation of Bier (variation_of {ids['beer']})" in note
    proposal["items"][0]["as_variation"] = False
    assert "he switched that off" in chat_actions.card_note({"proposal": proposal})
    food = chat_actions.check_food(db, {**LABEL, "variation_of": ids["beer"]})["proposal"]
    assert "a variation of Bier" in chat_actions.card_note({"new_food": food})


async def test_an_estimated_new_food_keeps_the_suggestion(seeded):
    db, ids = seeded
    guess = {"name": "Barebells Salty Peanut", "brand": "Barebells", "estimate": True,
             "description": "protein bar", "per_100g": LABEL["per_100g"],
             "variation_of": ids["beer"]}
    balanced = response(use("estimates", {"foods": [{"number": 1, "per_100g": {
        **LABEL["per_100g"], "energy_kcal": 62}}]}, "est_1"), stop="tool_use")
    client = Scripted(response(use("propose_food", guess), stop="tool_use"), balanced,
                      response(text("Check it, please.")))
    reply = await chat.ask(db, [], "Estimate a Barebells Salty Peanut", client=client)
    assert reply.new_food["is_estimate"] == 1
    assert (reply.new_food["variation_of"], reply.new_food["variation_product"]) == (
        ids["beer"], "Bier")
    assert "variation_of" in instructions(client.sent[0])


# --- the panel: his switch and the food form decide ------------------------------
def _answers(monkeypatch, *calls):
    """The chat answers each question with the next call, as a card."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    pending = iter(calls)

    def scripted():
        name, arguments = next(pending)
        return Scripted(response(use(name, arguments), stop="tool_use"),
                        response(text("")))
    monkeypatch.setattr(chat, "_client", scripted)


async def _ask(user, question: str) -> None:
    user.find(marker="ask-box").type(question)
    user.find(marker="ask-send").click()


async def test_into_the_library_as_a_variation_of_his_product(seeded, user, monkeypatch):
    db, ids = seeded
    _answers(monkeypatch, ("propose_log", {"items": [{**WEIZEN,
                                                      "variation_of": ids["beer"]}]}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _ask(user, "Grolsch Weizen van 300 ml, 46 kcal per 100 ml")
    await user.should_see("As a variation of Bier")
    user.find(marker="ask-library-0").click()
    await user.should_see("New variation of Bier")
    assert [f for f in db.foods(include_variations=True) if f["name"] == "Weizen"
            ] == []                                          # not before Save
    user.find(marker="food-save").click()
    await user.should_see("Bier - Weizen")           # the card's line
    food, = [f for f in db.foods(include_variations=True) if f["name"] == "Weizen"]
    assert food["group_id"] == ids["beer"] and food["energy_kcal"] == 46
    assert db.get_product(ids["beer"])["default_food_id"] == ids["pils"]


async def test_switched_off_it_is_a_food_of_its_own(seeded, user, monkeypatch):
    db, ids = seeded
    _answers(monkeypatch, ("propose_log", {"items": [{**WEIZEN,
                                                      "variation_of": ids["beer"]}]}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _ask(user, "Grolsch Weizen van 300 ml, 46 kcal per 100 ml")
    await user.should_see("As a variation of Bier")
    next(iter(user.find(marker="ask-variation-0").elements)).value = False
    user.find(marker="ask-library-0").click()
    await user.should_see("Check the new food")
    user.find(marker="food-save").click()
    await user.should_see(marker="ask-add")
    food, = [f for f in db.foods() if f["name"] == "Weizen"]
    assert food["group_id"] is None


async def test_the_new_food_card_saves_it_as_a_variation(seeded, user, monkeypatch):
    db, ids = seeded
    _answers(monkeypatch, ("propose_food", {**LABEL, "variation_of": ids["beer"]}),
             ("propose_food", {**LABEL, "name": "Skyr vanille"}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _ask(user, "Voeg deze skyr toe")
    await user.should_see("As a variation of Bier")
    user.find(marker="ask-food-check").click()
    await user.should_see("New variation of Bier")
    user.find(marker="food-save").click()
    await user.should_see("Saved in your library, as a variation of Bier.")
    food, = [f for f in db.foods(include_variations=True) if f["name"] == "Skyr naturel"]
    assert food["group_id"] == ids["beer"]

    await _ask(user, "En de vanille")                        # nothing offered
    await user.should_see("Skyr vanille · Milbona")
    await user.should_not_see(marker="ask-food-variation")


# --- next to a food of its own (29 December: a gold kiwi and his "Kiwi") -----------
GOLD = {"name": "Zespri Kiwi sungold", "brand": "Zespri", "grams": 100,
        "per_100g": {"energy_kcal": 58, "carbs_g": 14}, "values_from": "him"}


def _kiwi(db) -> int:
    return db.upsert_food({"name": "Kiwi", "brand": "Zespri", "energy_kcal": 61,
                           "serving_grams": 75, "source": "manual"})


def test_a_food_of_its_own_can_be_what_it_is_a_variation_of(seeded):
    db, ids = seeded
    kiwi = _kiwi(db)

    def item(**more):
        return chat_actions.check(db, {"items": [{**GOLD, **more}]})["proposal"]["items"][0]
    line = item(variation_of_food=kiwi, product_name="Kiwi's")
    assert (line["name"], line["brand"]) == ("Kiwi sungold", "Zespri")
    assert (line["variation_of_food"], line["variation_food"], line["variation_product"]
            ) == (kiwi, "Kiwi", "Kiwi's")
    assert item(variation_of_food=kiwi)["variation_product"] == "Kiwi"     # his own name
    # a food that is in a product already: that product
    line = item(variation_of_food=ids["pils"])
    assert line["variation_of"] == ids["beer"] and "variation_of_food" not in line
    for wrong in (ids["meal_wrap"], 99999, True, "Kiwi", None):
        assert not {"variation_of", "variation_of_food"} & set(item(variation_of_food=wrong))
    food = chat_actions.check_food(db, {**LABEL, "variation_of_food": kiwi})["proposal"]
    assert food["variation_of_food"] == kiwi
    note = chat_actions.card_note({"proposal": {
        **chat_actions.check(db, {"items": [{**GOLD, "variation_of_food": kiwi}]})["proposal"]}})
    assert "Kiwi sungold · Zespri" in note and f"variation_of_food {kiwi}" in note


async def test_saving_it_makes_one_product_of_both(seeded, user, monkeypatch):
    db, _ = seeded
    kiwi = _kiwi(db)
    _answers(monkeypatch, ("propose_log", {"items": [{**GOLD, "variation_of_food": kiwi,
                                                      "product_name": "Kiwi"}]}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _ask(user, "Kiwi gold, 58 kcal per 100 g en 14 g koolhydraten")
    await user.should_see("As a variation of Kiwi")
    await user.should_see("Kiwi sungold · Zespri")
    next(iter(user.find(marker="ask-variation-0-product").elements)).value = "Kiwi's"
    user.find(marker="ask-library-0").click()
    await user.should_see("New variation of Kiwi")
    assert db.get_food(kiwi)["group_id"] is None             # not before Save
    user.find(marker="food-save").click()
    await user.should_see("Kiwi's - Kiwi sungold")           # the card's line
    gold, = [f for f in db.foods(include_variations=True) if f["name"] == "Kiwi sungold"]
    old = db.get_food(kiwi)
    assert gold["group_id"] == old["group_id"] and old["name"] == "Kiwi"
    assert db.get_product(gold["group_id"])["default_food_id"] == kiwi


@pytest.mark.parametrize("on", [True, False])
async def test_a_new_food_card_next_to_a_food_of_its_own(seeded, user, monkeypatch, on):
    db, _ = seeded
    kiwi = _kiwi(db)
    _answers(monkeypatch, ("propose_food", {**LABEL, "variation_of_food": kiwi}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _ask(user, "Voeg toe")
    await user.should_see("As a variation of Kiwi")
    next(iter(user.find(marker="ask-food-variation").elements)).value = on
    user.find(marker="ask-food-check").click()
    await user.should_see("New variation of Kiwi" if on else "Check the new food")
    user.find(marker="food-save").click()
    await user.should_see("Saved in your library" + (
        ", as a variation of Kiwi." if on else "."))
    assert bool(db.get_food(kiwi)["group_id"]) is on
