""""Make it a variation of…" on the page of a food of its own: it joins a
product in the library (or, with another food of its own, a new product holds
both), with its log, values and photo as they were."""
from __future__ import annotations

from nicegui.testing import User

from nutrition.db import variation_label
from tests.scenario import day


async def test_a_food_of_its_own_joins_a_product(seeded, user: User):
    db, ids = seeded
    weizen = db.upsert_food({"name": "Grolsch Weizen", "serving_grams": 300,
                             "energy_kcal": 46})
    entry = db.add_entry(day(1), weizen, 300)
    await user.open(f"/food/{weizen}")
    user.find(marker="join-product").click()
    await user.should_see("A variation of…")
    await user.should_see("3 variations")                # Bier, as one tile
    await user.should_not_see(marker=f"pickertile-{ids['meal_wrap']}")   # foods only
    user.find(marker=f"pickertile-{ids['pils']}").click()
    await user.should_see("A variation of Bier")           # no "which one?" first
    assert db.get_food(weizen)["group_id"] is None         # nothing before the tap
    user.find(marker="join-product-confirm").click()
    await user.should_see("Bier")
    food = db.get_food(weizen)
    assert food["group_id"] == ids["beer"] and food["name"] == "Grolsch Weizen"
    row = next(r for r in db.entries_for_day(day(1)) if r["entry_id"] == entry)
    assert variation_label(row) == "Bier - Grolsch Weizen"


async def test_two_foods_of_their_own_need_a_product_name(seeded, user: User):
    db, ids = seeded
    caramel = db.upsert_food({"name": "Barebells Caramel"})
    peanut = db.upsert_food({"name": "Barebells Salty Peanut"})
    await user.open(f"/food/{peanut}")
    user.find(marker="join-product").click()
    user.find(marker=f"pickertile-{caramel}").click()
    await user.should_see("One product for both")
    user.find(marker="join-product-confirm").click()
    await user.should_see("Give the new product a name.")
    assert db.get_food(caramel)["group_id"] is None
    user.find(marker="join-product-name").type("Eiwitreep")
    user.find(marker="join-product-confirm").click()
    await user.should_see("Eiwitreep")
    gid = db.get_food(peanut)["group_id"]
    assert gid and db.get_food(caramel)["group_id"] == gid
    assert db.get_product(gid)["name"] == "Eiwitreep"


async def test_a_meal_joins_meals_and_a_variation_has_no_button(seeded, user: User):
    db, ids = seeded
    await user.open(f"/food/{ids['meal_porridge']}")
    user.find(marker="join-product").click()
    await user.should_see(marker=f"pickertile-{ids['meal_wrap']}")
    await user.should_not_see(marker=f"pickertile-{ids['pils']}")
    await user.open(f"/food/{ids['wit']}")
    await user.should_see("Add another variation")
    await user.should_not_see(marker="join-product")


async def test_the_picker_keeps_its_height_for_a_few_search_results(seeded, user: User):
    # A centred picker that shrank around one or two results slid under a
    # phone's keyboard, as the add sheet did before.
    db, ids = seeded
    weizen = db.upsert_food({"name": "Grolsch Weizen"})
    await user.open(f"/food/{weizen}")
    user.find(marker="join-product").click()
    picker = next(iter(user.find(marker="food-picker").elements))
    assert picker.style["height"] == "88vh"
    user.find(marker="picker-search").type("bier")
    await user.should_see(marker=f"pickertile-{ids['pils']}")
    assert picker.style["height"] == "88vh"


async def test_the_which_variation_step_fits_its_content(seeded, user: User):
    _, ids = seeded
    await user.open("/compare")
    user.find("Add a food to compare").click()
    picker = next(iter(user.find(marker="food-picker").elements))
    assert picker.style["height"] == "88vh"
    user.find(marker=f"pickertile-{ids['pils']}").click()
    await user.should_see("Which Bier?")
    assert picker.style["height"] == "auto"
