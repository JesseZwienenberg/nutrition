"""A meal's page shows what it is made of, without opening Edit."""
from __future__ import annotations

from nicegui import ui
from nicegui.testing import User

from nutrition import portions
from nutrition.pages.food_detail import _portions_text
from tests.scenario import nutrients


def _line(user: User, food_id: int) -> list[str]:
    """The texts of that food's lines in the list, in order."""
    lines = sorted(user.find(marker=f"recipe-line-{food_id}").elements, key=lambda e: e.id)
    return [e.text for line in lines for e in line.descendants() if isinstance(e, ui.label)
            and len(e.text) > 1]     # not the initial on a tile without a photo


def test_an_amount_in_its_own_portions_only_when_that_says_more():
    bread = {"serving_grams": 35}
    assert _portions_text(bread, 70) == "2 × 35 g"
    assert _portions_text(bread, 52.5) == "1.5 × 35 g"
    assert _portions_text(bread, 35) == ""                       # one portion
    assert _portions_text(bread, 40) == ""                       # no round number
    assert _portions_text({"serving_grams": 8.33}, portions.grams_of(5, 8.33)) == "5 × 8.3 g"
    assert _portions_text({"serving_grams": 100}, 200) == ""     # no portion of its own
    assert _portions_text({"serving_grams": 100, "serving_label": "cup"}, 200) == "2 × 100 g"
    assert _portions_text({"serving_grams": None}, 200) == ""


async def test_the_page_lists_the_ingredients_with_their_amounts(seeded, user: User):
    db, ids = seeded
    await user.open(f'/food/{ids["meal_wrap"]}')
    await user.should_see(marker="meal-ingredients")
    for key, grams in (("chicken", "150 g"), ("wrap", "60 g"), ("lettuce", "30 g")):
        texts = _line(user, ids[key])
        assert texts[0] == db.get_food(ids[key])["name"] and grams in texts
    await user.should_not_see("The whole recipe")                # it is one portion


async def test_a_recipe_for_more_portions_says_what_one_holds(seeded, user: User):
    _, ids = seeded
    await user.open(f'/food/{ids["meal_porridge"]}')
    await user.should_see("The whole recipe: 2 portions, 600 g")
    assert _line(user, ids["oats"])[-2:] == ["80 g", "40 g per portion"]
    assert _line(user, ids["milk"])[-2:] == ["400 g", "200 g per portion"]


async def test_choices_and_what_comes_along_are_listed_too(db, user: User):
    bread, white, cheese, sprinkles, butter = (
        db.upsert_food({"name": name, "serving_grams": serving, **nutrients(energy_kcal=300)})
        for name, serving in (("Volkoren", 35), ("Wit", 30), ("Kaas", 20),
                              ("Hagelslag", 15), ("Boter", 5)))
    meal = db.save_meal("Boterham", "", [
        {"food_id": bread, "grams": 70, "choices": [{"food_id": white, "grams": 60}]},
        {"food_id": cheese, "grams": 20, "multi": True, "choices": [
            {"food_id": sprinkles, "grams": 15,
             "extras": [{"food_id": butter, "grams": 10}]}]}])
    await user.open(f"/food/{meal}")
    assert _line(user, bread) == ["Volkoren", "2 × 35 g", "70 g"]
    assert _line(user, white) == ["or", "Wit", "2 × 30 g", "60 g"]
    assert _line(user, cheese) == ["Kaas", "20 g"]
    assert _line(user, sprinkles) == ["and/or", "Hagelslag", "15 g"]
    assert _line(user, butter) == ["with", "Boter", "2 × 5 g", "10 g"]


def _labels(user: User) -> list[str]:
    return [e.text for e in sorted(user.find(marker="recipe-label").elements,
                                   key=lambda e: e.id)]


async def test_the_choices_are_under_the_name_he_gave_them(db, user: User):
    bread, white, cheese, ham, butter = (
        db.upsert_food({"name": name, "serving_grams": 20, **nutrients(energy_kcal=300)})
        for name in ("Volkoren", "Wit", "Kaas", "Ham", "Boter"))
    meal = db.save_meal("Boterham", "", [
        {"food_id": bread, "grams": 70, "label": "Brood",
         "choices": [{"food_id": white, "grams": 60}]},
        {"food_id": cheese, "grams": 20, "label": "Beleg",
         "choices": [{"food_id": ham, "grams": 15}]},
        {"food_id": butter, "grams": 5}])
    await user.open(f"/food/{meal}")
    assert _labels(user) == ["Brood", "Beleg"]
    assert _line(user, bread)[0] == "Volkoren"                   # the default line stays


async def test_choices_without_a_name_show_none(db, user: User):
    bread, white = (db.upsert_food({"name": name, **nutrients(energy_kcal=300)})
                    for name in ("Volkoren", "Wit"))
    meal = db.save_meal("Boterham", "", [
        {"food_id": bread, "grams": 70, "choices": [{"food_id": white, "grams": 60}]}])
    await user.open(f"/food/{meal}")
    await user.should_see(marker="meal-ingredients")
    await user.should_not_see(marker="recipe-label")


async def test_a_food_that_is_no_meal_has_no_ingredients(seeded, user: User):
    _, ids = seeded
    await user.open(f'/food/{ids["chicken"]}')
    await user.should_see("Log today")
    await user.should_not_see(marker="meal-ingredients")
