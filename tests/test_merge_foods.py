""""Merge into…" on a food's page: two foods (two variations of a product)
that are really the same become one, and nothing logged so far changes."""
from __future__ import annotations

import pytest
from nicegui.testing import User

from nutrition.db import variation_label
from nutrition.nutrients import NUTRIENT_KEYS
from tests.scenario import day, nutrients

DAYS = (3, 2, 1, 0)


@pytest.fixture()
def shelf(db):
    """Kwark in two variations, ``old`` (the default) and ``kept``; a meal
    with ``old`` in its recipe; all of it logged, today too."""
    old = db.upsert_food({"name": "Halfvol", "source": "off", "product_id": "871",
                          "price": 1, "price_grams": 500,
                          **nutrients(energy_kcal=60, protein_g=8)})
    product = db.create_product("Kwark", old)
    kept = db.add_variation(product, {"name": "Halfvolle", "price": 2, "price_grams": 500,
                                      **nutrients(energy_kcal=66, protein_g=9)})
    oats = db.upsert_food({"name": "Havermout", "price": 1, "price_grams": 500,
                           **nutrients(energy_kcal=370, carbs_g=60)})
    bowl = db.save_meal("Ontbijt", "", [{"food_id": old, "grams": 200},
                                        {"food_id": oats, "grams": 40}])
    db.add_entry(day(3), old, 250)
    db.add_entry(day(2), kept, 100)
    db.add_entry(day(2), bowl, 240)
    db.add_entry_with_components(day(1), bowl, [{"food_id": old, "grams": 150},
                                                {"food_id": oats, "grams": 40}])
    db.add_entry(day(0), old, 200)
    db.add_entry(day(0), bowl, 240)
    return {"old": old, "kept": kept, "oats": oats, "bowl": bowl, "product": product}


def _logged(db) -> dict:
    """What the log says: values, names and cost, per entry and per day."""
    return {
        "entries": {n: [(r["entry_id"], variation_label(r), r["grams"],
                         *(round(r[k], 6) for k in NUTRIENT_KEYS))
                        for r in db.entries_for_day(day(n))] for n in DAYS},
        "totals": {n: db.totals_for_day(day(n)) for n in DAYS},
        "cost": [d["cost"] for d in db.daily_cost_range(day(3), day(0))],
    }


def test_a_merged_variation_counts_as_the_other_and_the_log_stays(db, shelf):
    k, before = shelf, _logged(db)
    db.merge_into(k["old"], k["kept"])
    assert _logged(db) == before
    assert {r["base_id"] for n in (3, 2) for r in db.entries_for_day(day(n))} == {
        k["kept"], k["bowl"]}
    assert db.food_log_stats(k["kept"])["total"] >= 3
    # one left in the product, as its default; the other is out of the library
    assert [v["id"] for v in db.product_variations(k["product"])] == [k["kept"]]
    assert db.get_product(k["product"])["default_food_id"] == k["kept"]
    assert k["old"] not in {f["id"] for f in db.foods(include_variations=True)}


def test_its_meals_take_the_other_from_now_on(db, shelf):
    k = shelf
    before = db.get_food(k["bowl"])["energy_kcal"]
    db.merge_into(k["old"], k["kept"])
    assert [(c["food_id"], c["grams"]) for c in db.meal_components(k["bowl"])] == [
        (k["kept"], 200), (k["oats"], 40)]
    now = db.get_food(k["bowl"])
    assert now["energy_kcal"] == pytest.approx((66 * 2 + 370 * .4) / 2.4)
    assert now["energy_kcal"] != pytest.approx(before) and not now["archived"]
    db.add_entry(day(0), k["bowl"], 240)
    assert db.entries_for_day(day(0))[-1]["energy_kcal"] == pytest.approx(280)


def test_choices_and_what_comes_along_take_the_other_too(db, shelf):
    k = shelf
    skyr = db.upsert_food({"name": "Skyr", **nutrients(energy_kcal=62)})
    meal = db.save_meal("Bakje", "", [
        {"food_id": skyr, "grams": 200, "label": "Basis", "multi": True, "choices": [
            {"food_id": k["old"], "grams": 180},
            {"food_id": k["kept"], "grams": 170},
            {"food_id": k["oats"], "grams": 50,
             "extras": [{"food_id": k["old"], "grams": 30}]}]}])
    db.add_entry_with_components(day(1), meal, [{"food_id": k["old"], "grams": 180}])
    before = _logged(db)
    db.merge_into(k["old"], k["kept"])
    assert _logged(db) == before
    [slot] = db.meal_slots(meal)
    assert slot["label"] == "Basis" and slot["multi"]
    assert [(c["food"]["id"], c["grams"]) for c in slot["choices"]] == [
        (k["kept"], 180), (k["oats"], 50)]                          # once, not twice
    assert [(x["food"]["id"], x["grams"]) for x in slot["choices"][1]["extras"]] == [
        (k["kept"], 30)]
    # a pick from before is still a pick, not a change by hand
    row = next(r for r in db.entries_for_day(day(1)) if r["food_id"] == meal)
    assert row["entry_id"] in db.picked_servings([row])


def test_the_barcode_and_experiments_follow(db, shelf):
    k = shelf
    exp = db.add_experiment("Meer kwark", day(1), day(0), food_id=k["old"])
    db.merge_into(k["old"], k["kept"])
    assert db.food_by_product_id("off", "871")["id"] == k["kept"]
    assert next(e for e in db.experiments() if e["id"] == exp)["food_id"] == k["kept"]


def test_what_cannot_be_merged(db, shelf):
    k = shelf
    for a, b in ((k["old"], k["old"]), (k["old"], k["bowl"]), (k["bowl"], k["old"])):
        with pytest.raises(ValueError):
            db.merge_into(a, b)
    db.merge_into(k["old"], k["kept"])
    with pytest.raises(ValueError):
        db.merge_into(k["old"], k["oats"])                          # already gone


async def test_merge_on_the_foods_page(db, shelf, user: User):
    k = shelf
    await user.open(f"/food/{k['old']}")
    user.find(marker="merge-into").click()
    await user.should_see("Merge Kwark - Halfvol into…")
    await user.should_see("Kwark - Halfvolle")                      # a tile of its own
    await user.should_not_see(marker=f"pickertile-{k['old']}")
    await user.should_not_see(marker=f"pickertile-{k['bowl']}")      # foods only
    user.find(marker="picker-search").type("halfvolle")
    await user.should_not_see(marker=f"pickertile-{k['oats']}")
    user.find(marker=f"pickertile-{k['kept']}").click()
    await user.should_see("Merge into Kwark - Halfvolle")
    assert not db.get_food(k["old"])["archived"]                    # nothing before the tap
    user.find(marker="merge-confirm").click()
    await user.should_see("Merged into Kwark - Halfvolle")
    assert db.get_food(k["old"])["version_of"] == k["kept"]
