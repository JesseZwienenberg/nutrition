"""Most eaten on Patterns: how often, how many grams, how many portions."""
from __future__ import annotations

import pytest
from nicegui.testing import User

from nutrition.pages import patterns
from tests.scenario import day


@pytest.fixture
def eaten(db):
    """Water often and a lot, bread often, a stew now and then."""
    ids = {name: db.upsert_food({"name": name, "energy_kcal": 100, "serving_grams": g})
           for name, g in (("Bread", 35), ("Water", 250), ("Meat", 100), ("Beans", 50))}
    ids["Stew"] = db.save_meal("Stew", "", [{"food_id": ids["Meat"], "grams": 100},
                                            {"food_id": ids["Beans"], "grams": 300}])
    for n in range(3):
        db.add_entry(day(n), ids["Bread"], 70)
    db.add_entry(day(0), ids["Bread"], 35)              # twice on one day: one time
    for n in range(2):
        db.add_entry(day(n), ids["Water"], 500)
    db.add_entry(day(1), ids["Stew"], 200)                       # half the recipe
    db.add_entry_with_components(day(2), ids["Stew"], [          # by hand, no beans
        {"food_id": ids["Meat"], "grams": 30}])
    db.add_entry(day(0), ids["Meat"], 10)
    db.add_entry(day(0), ids["Meat"], 999, planned=True)         # not eaten yet
    return ids


def test_grams_of_every_food(db, eaten):
    rows = {r["name"]: r for r in db.consumption_counts(day(6), day(0))}
    assert {n: (r["times"], r["grams"]) for n, r in rows.items()} == {
        "Bread": (3, 245), "Water": (2, 1000), "Stew": (2, 230),
        "Meat": (3, 90), "Beans": (1, 150)}              # 50 + 30 + 10
    for r in rows.values():                              # what the food's page says
        assert r["grams"] == pytest.approx(
            db.food_consumption_grams(r["id"], day(6), day(0)))


def test_ranked_by_what_is_counted():
    foods = [{"name": "Bread", "times": 3, "grams": 245.0, "serving_grams": 35},
             {"name": "Water", "times": 2, "grams": 1000.0, "serving_grams": 250},
             {"name": "Loose", "times": 1, "grams": 5.0, "serving_grams": None}]
    rows = lambda m: [(f["name"], *patterns._amount_eaten(f, m))
                      for f in patterns._most_eaten(foods, m)]
    assert rows("times") == [("Bread", "3×", ""), ("Water", "2×", ""), ("Loose", "1×", "")]
    assert rows("grams") == [("Water", "1,000", "g"), ("Bread", "245", "g"),
                             ("Loose", "5", "g")]
    assert rows("portions") == [("Bread", "7", "× 35 g"), ("Water", "4", "× 250 g"),
                                ("Loose", "–", "")]


async def test_the_switch_on_patterns(db, eaten, user: User):
    amounts = lambda: sorted(e.text for e in user.find(marker="eaten-amount").elements)
    await user.open("/patterns")
    assert amounts() == ["2×", "2×", "3×", "3×"]         # beans are in the stew
    user.find(marker="eaten-grams").click()
    await user.should_see("1,000")
    assert amounts() == ["1,000", "230", "245", "90"]
    user.find(marker="eaten-portions").click()
    await user.should_see("× 35 g")
    grams, = user.find(marker="eaten-grams").elements
    portions, = user.find(marker="eaten-portions").elements
    assert "on" in portions.classes and "on" not in grams.classes
