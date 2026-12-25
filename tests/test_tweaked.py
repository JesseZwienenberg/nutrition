"""TWEAKED is for ingredients or amounts changed by hand (Jesse, 25 December):
kinds picked from a meal's own choices are the meal as he made it, and a
portion on the card weighs what those kinds weigh."""
from __future__ import annotations

from datetime import date

import pytest
from nicegui.testing import User

from nutrition import clock, mealchoice
from tests.scenario import day, nutrients
from tests.test_meal_choices import _brood, _multi_slots
from tests.test_round_trips import counting

TODAY = date.today().isoformat()


def _kwark(db) -> dict:
    """Kwark with havermout, or blauwe bessen, or both: 340 g with both."""
    k = {name: db.upsert_food({"name": name.capitalize(), "serving_grams": 100,
                               **nutrients(energy_kcal=kcal)})
         for name, kcal in (("kwark", 55), ("havermout", 370), ("bessen", 45))}
    k["meal"] = db.save_meal("Kwark met havermout", "", [
        {"food_id": k["kwark"], "grams": 250},
        {"food_id": k["havermout"], "grams": 35, "multi": True,
         "choices": [{"food_id": k["bessen"], "grams": 55}]}])
    return k


def _log(db, k: dict, picks: list, grams: float, on: str = TODAY, planned=False) -> int:
    return db.add_entry_with_components(
        on, k["meal"], mealchoice.components(db.meal_slots(k["meal"]), picks, grams),
        planned=planned)


def _servings(db, on: str = TODAY) -> dict:
    return db.picked_servings(db.entries_for_day(on, include_planned=True))


@pytest.mark.parametrize("picks", [
    [[0], [0]], [[1], [0, 1]], [[0], [2]], [[0], [3]], [[1], [2, 3]], [[0], [0, 1, 2, 3]]])
@pytest.mark.parametrize("grams", [33, 97, 340, 1000])
def test_the_picks_are_read_back_from_the_amounts(picks, grams):
    slots = _multi_slots()
    assert mealchoice.picks_of(slots, mealchoice.components(slots, picks, grams)) == picks


def test_an_amount_or_food_changed_by_hand_is_no_pick():
    slots = _multi_slots()
    parts = mealchoice.components(slots, [[0], [0, 1]], 120)
    assert mealchoice.picks_of(slots, [{**parts[0], "grams": 60}, *parts[1:]]) is None
    assert mealchoice.picks_of(slots, [*parts, {"food_id": 77, "grams": 10}]) is None
    assert mealchoice.picks_of(slots, parts[:1]) is None            # nothing on it
    assert mealchoice.picks_of(slots, []) is None
    # hagelslag without the boter that comes along with it
    alone = mealchoice.components(slots, [[0], [2]], 90)
    assert mealchoice.picks_of(slots, [p for p in alone if p["food_id"] != 9]) is None


def test_picked_kinds_weigh_their_own_portion_and_hand_changes_are_left_out(db):
    k = _kwark(db)
    both = _log(db, k, [[0], [0, 1]], 340)
    half = _log(db, k, [[0], [1]], 152.5, planned=True)
    by_hand = db.add_entry_with_components(TODAY, k["meal"], [
        {"food_id": k["kwark"], "grams": 250}, {"food_id": k["havermout"], "grams": 60}])
    db.add_entry(TODAY, k["meal"], 285)
    assert _servings(db) == {both: pytest.approx(340), half: pytest.approx(305)}
    assert by_hand not in _servings(db)


def test_a_recipe_for_two_and_extras(db):
    k = _brood(db)
    slots = db.meal_slots(k["meal"])
    db.save_meal("Brood met beleg", "", [
        {"food_id": s["food"]["id"], "grams": s["grams"], "multi": s["multi"],
         "choices": [{"food_id": c["food"]["id"], "grams": c["grams"],
                      "extras": [{"food_id": x["food"]["id"], "grams": x["grams"]}
                                 for x in c["extras"]]} for c in s["choices"]]}
        for s in slots], k["meal"], portions=2)
    e = _log(db, k, [[1], [4]], 80)                    # Boulogne, hagelslag with boter
    assert _servings(db) == {e: pytest.approx(40)}


def test_a_choice_that_left_the_library_and_an_earlier_version(db):
    k = _kwark(db)
    e = _log(db, k, [[0], [0, 1]], 340, on=day(3))
    # the kwark changes from today on: the earlier day gets a copy of the meal
    db.upsert_food({**db.get_food(k["kwark"]), "energy_kcal": 60}, k["kwark"], from_day=TODAY)
    [row] = db.entries_for_day(day(3))
    assert row["food_id"] != k["meal"]
    assert _servings(db, day(3)) == {e: pytest.approx(340)}
    db.db.execute("UPDATE foods SET archived = 1 WHERE id = ?", (k["bessen"],))
    assert _servings(db, day(3)) == {e: pytest.approx(340)}


def test_a_day_costs_two_queries_and_none_without_own_amounts(db):
    k = _kwark(db)
    db.add_entry(TODAY, k["meal"], 285)
    plain = db.entries_for_day(TODAY)
    with counting() as seen:
        assert db.picked_servings(plain) == {}
    assert seen["statements"] == 0
    for _ in range(4):
        _log(db, k, [[0], [0, 1]], 340)
    rows = db.entries_for_day(TODAY)
    with counting() as seen:
        assert len(db.picked_servings(rows)) == 4
    assert seen["statements"] == 2


@pytest.mark.parametrize("view", ["list", "cards"])
async def test_today_shows_tweaked_only_for_a_change_by_hand(db, user: User, view):
    from nutrition import settings
    settings.set_value(db, "today_view", view)
    k = _kwark(db)
    _log(db, k, [[0], [0, 1]], 340, planned=True)
    await user.open("/today")
    await user.should_see("340 g · 1x")
    await user.should_not_see("TWEAKED")
    db.add_entry_with_components(TODAY, k["meal"], [
        {"food_id": k["kwark"], "grams": 250}, {"food_id": k["havermout"], "grams": 60}])
    await user.open("/today")
    await user.should_see("TWEAKED")


async def test_plan_a_day_says_the_same(db, user: User):
    k = _kwark(db)
    on = clock.today_iso()
    _log(db, k, [[0], [0, 1]], 340, on=on)
    await user.open(f"/plan/{on}")
    await user.should_see("Kwark met havermout")
    await user.should_not_see("Ingredients tweaked")
    db.add_entry_with_components(on, k["meal"], [
        {"food_id": k["kwark"], "grams": 250}, {"food_id": k["havermout"], "grams": 60}])
    await user.open(f"/plan/{on}")
    await user.should_see("Ingredients tweaked")
