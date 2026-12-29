"""A food's name is what it is; its brand has a place of its own (29 December:
"Zespri Kiwi sungold" for what is a kiwi gold, of Zespri)."""
from __future__ import annotations

import pytest

from nutrition import chat_actions
from nutrition.importer import own_name

VALUES = {"energy_kcal": 58, "protein_g": 1, "carbs_g": 14, "fat_g": 0.3}


@pytest.mark.parametrize("name, brand, own", [
    ("Zespri Kiwi sungold", "Zespri", "Kiwi sungold"),
    ("ZESPRI\u00ae kiwi gold", "Zespri", "Kiwi gold"),
    ("Kiwi gold (Zespri)", "Zespri", "Kiwi gold"),
    ("Kiwi gold - Zespri", "Zespri", "Kiwi gold"),
    ("Kiwi gold van Zespri", "Zespri", "Kiwi gold"),
    ("Calve pindakaas", "Calv\u00e9", "Pindakaas"),
    ("Lay\u2019s Oven Baked chips", "Lay's", "Oven Baked chips"),
    ("AH Lange vingers", "Albert Heijn", "Lange vingers"),
    ("Arla Skyr", "Arla Foods, Arla", "Skyr"),
    ("zespri kiwi", "Zespri", "kiwi"),
    # the brand is its name, or what is left says nothing
    ("Snickers", "Snickers", "Snickers"),
    ("Coca-Cola Zero Sugar", "Coca-Cola", "Coca-Cola Zero Sugar"),
    ("Hertog Jan Pils", "Hertog Jan", "Hertog Jan Pils"),
    ("Fanta 0.0", "Fanta", "Fanta 0.0"),
    # not the brand as a word of its own
    ("Coca-Cola Vanille ijs", "Coca", "Coca-Cola Vanille ijs"),
    ("Kiwi gold", "", "Kiwi gold"), ("Kiwi gold", "Zespri", "Kiwi gold"),
    ("Appelsap", "Appel", "Appelsap"), ("", "Zespri", ""),
])
def test_the_name_without_its_brand(name, brand, own):
    assert own_name(name, brand) == own


def _item(db, **food):
    return chat_actions.check(db, {"items": [{"grams": 100, "per_100g": VALUES, **food}]})


def test_a_card_has_the_brand_beside_the_name(db):
    item, = _item(db, name="Zespri Kiwi sungold", brand="Zespri")["proposal"]["items"]
    assert (item["name"], item["new"]["name"], item["new"]["brand"]) == (
        "Kiwi sungold", "Kiwi sungold", "Zespri")
    assert chat_actions.named(item) == "Kiwi sungold \u00b7 Zespri"
    food = chat_actions.check_food(db, {"name": "Zespri Kiwi", "brand": "Zespri",
                                        "estimate": False, "per_100g": VALUES})["proposal"]
    assert (food["name"], food["brand"]) == ("Kiwi", "Zespri")


def test_a_brand_that_is_the_name_stays(db):
    item, = _item(db, name="Red Bull Tropical", brand="Red Bull", brand_is_name=True
                  )["proposal"]["items"]
    assert item["name"] == chat_actions.named(item) == "Red Bull Tropical"


def test_a_food_saved_with_its_brand_in_the_name_is_still_known(db):
    fid = db.upsert_food({"name": "Zespri Kiwi sungold", "brand": "Zespri", **VALUES})
    assert f"(id {fid})" in _item(db, name="Kiwi sungold", brand="Zespri")["error"]


def test_another_brand_of_a_food_without_one_can_be_added(db):
    fid = db.upsert_food({"name": "Pindakaas", "brand": "", **VALUES})
    wrong = _item(db, name="Pindakaas", brand="Calv\u00e9")["error"]
    assert f"variation_of_food {fid}" in wrong and "'Calv\u00e9' in front" in wrong
    item, = _item(db, name="Calv\u00e9 Pindakaas", brand="Calv\u00e9", variation_of_food=fid
                  )["proposal"]["items"]
    assert (item["name"], item["variation_of_food"]) == ("Pindakaas", fid)


def test_the_same_food_with_its_brand_again_is_known_on_the_card(db):
    card = _item(db, name="Zespri Kiwi sungold", brand="Zespri")["proposal"]
    items = [{"name": "Zespri Kiwi sungold", "grams": 75}]
    assert chat_actions.from_card(items, card) is None
    assert items[0]["card_line"]["name"] == "Kiwi sungold"
    call = {"day": "2026-12-29", "items": [
        {"name": "Zespri Kiwi sungold", "brand": "Zespri", "grams": 100}, {"food_id": 1}]}
    assert chat_actions.drop_added(call, [{"day": "2026-12-29", "food_id": None,
                                           "name": "Kiwi sungold"}]) == ["Kiwi sungold"]


def test_the_estimator_still_hears_the_brand():
    item = {"name": "Kiwi sungold", "brand": "Zespri", "description": "A gold kiwi."}
    assert chat_actions.to_estimate(item)["description"] == "A gold kiwi. Brand: Zespri"
    assert chat_actions.to_estimate({"name": "Kiwi", "description": "x"})["description"] == "x"
