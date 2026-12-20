"""Customize ingredients: each ingredient's amount in grams and in its own
portions, either one moving the other (Jesse, 20 December). The rows
(``ui.ingredient_rows``) are on the add sheet, a logged meal and Plan a day.
An amount is kept as it is typed, without drawing the rows again: a redraw
would take the field away while he types."""
from __future__ import annotations

from nicegui.testing import User

from nutrition.db import today_iso
from tests.scenario import nutrients


def _boterham(db) -> dict:
    """Two slices of volkoren (35 g each) with a slice of kaas (20 g)."""
    k = {
        "volkoren": db.upsert_food({"name": "Volkoren brood", "serving_grams": 35,
                                    "serving_label": "slice",
                                    **nutrients(energy_kcal=240, protein_g=10)}),
        "kaas": db.upsert_food({"name": "Kaas", "serving_grams": 20,
                                **nutrients(energy_kcal=360, protein_g=25)}),
    }
    k["meal"] = db.save_meal("Boterham", "", [
        {"food_id": k["volkoren"], "grams": 70}, {"food_id": k["kaas"], "grams": 20}],
        serving_label="boterham")
    return k


def _parts(db, entry_id: int) -> list[tuple[int, float]]:
    return [(c["food_id"], c["grams"]) for c in db.entry_components(entry_id)]


def _field(user: User, kind: str, food_id: int):
    """The grams or portions field of one ingredient."""
    [field] = user.find(marker=f"ingredient-{kind}-{food_id}").elements
    return field


def test_the_ingredients_carry_their_portion(db):
    k = _boterham(db)
    entry = db.add_entry_with_components(
        today_iso(), k["meal"], [{"food_id": k["volkoren"], "grams": 105}])
    for rows in (db.meal_components(k["meal"]), db.entry_components(entry)):
        assert (rows[0]["serving_grams"], rows[0]["serving_label"]) == (35, "slice")


async def test_a_logged_meals_ingredient_can_be_set_in_portions(db, user: User):
    k = _boterham(db)
    entry = db.add_entry_with_components(
        today_iso(), k["meal"],
        [{"food_id": k["volkoren"], "grams": 70}, {"food_id": k["kaas"], "grams": 20}])
    await user.open("/today")
    user.find(marker=f"entry-{entry}").click()
    await user.should_see("Ingredients this time")
    slices = _field(user, "portions", k["volkoren"])
    # the portions field says what one is: "2 × 35 g"
    assert slices.props["suffix"] == "× 35 g"
    assert _field(user, "portions", k["kaas"]).props["suffix"] == "× 20 g"
    assert (slices.value, _field(user, "portions", k["kaas"]).value) == (2, 1)
    slices.value = 3                                            # three slices
    assert _field(user, "grams", k["volkoren"]).value == 105
    _field(user, "grams", k["kaas"]).value = 30                 # and more kaas
    assert _field(user, "portions", k["kaas"]).value == 1.5
    assert _field(user, "portions", k["volkoren"]) is slices    # not drawn again
    user.find(marker="entry-save").click()
    assert _parts(db, entry) == [(k["volkoren"], 105), (k["kaas"], 30)]
    [row] = [r for r in db.entries_for_day(today_iso()) if r["entry_id"] == entry]
    assert row["grams"] == 135


async def test_the_add_sheet_takes_an_ingredient_in_portions(db, user: User):
    k = _boterham(db)
    await user.open("/today")
    user.find(marker="add-food").click()
    await user.should_see(marker="sheet-search")
    user.find(marker="sheet-search").type("Boterham")
    await user.should_see(marker=f'sheettile-{k["meal"]}')
    user.find(marker=f'sheettile-{k["meal"]}').click()
    await user.should_see("How much?")
    user.find("Customize ingredients").click()
    await user.should_see("Ingredients this time")
    _field(user, "portions", k["kaas"]).value = 2               # two slices of kaas
    assert _field(user, "grams", k["kaas"]).value == 40
    user.find(marker="confirm-add").click()
    await user.should_see("Added Boterham")
    [row] = [r for r in db.entries_for_day(today_iso()) if r["food_id"] == k["meal"]]
    assert _parts(db, row["entry_id"]) == [(k["volkoren"], 70), (k["kaas"], 40)]
    assert row["grams"] == 110
