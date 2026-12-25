"""A meal with a choice per ingredient: "Boterham" is volkoren or wit brood,
with kaas or pindakaas. The kinds are picked when it is logged (last time's
first), a portion weighs what the picked kinds weigh, and the meal builder
keeps a list of choices per ingredient."""
from __future__ import annotations

from datetime import date

import pytest
from nicegui.testing import User

from nutrition import backup, mealchoice
from nutrition.core import config
from nutrition.core.db import Database
from tests.scenario import day, nutrients

TODAY = date.today().isoformat()


def _boterham(db) -> dict:
    """Two slices of volkoren (35 g each) with a slice of kaas (20 g); or
    two slices of wit brood (30 g each), or a layer of pindakaas (15 g)."""
    k = {
        "volkoren": db.upsert_food({"name": "Volkoren brood", "serving_grams": 35,
                                    **nutrients(energy_kcal=240, protein_g=10)}),
        "wit": db.upsert_food({"name": "Wit brood", "serving_grams": 30,
                               **nutrients(energy_kcal=260, protein_g=8)}),
        "kaas": db.upsert_food({"name": "Kaas", "serving_grams": 20,
                                **nutrients(energy_kcal=360, protein_g=25)}),
        "pindakaas": db.upsert_food({"name": "Pindakaas", "serving_grams": 15,
                                     **nutrients(energy_kcal=620, protein_g=25)}),
    }
    k["meal"] = db.save_meal(
        "Boterham", "", [
            {"food_id": k["volkoren"], "grams": 70,
             "choices": [{"food_id": k["wit"], "grams": 60}]},
            {"food_id": k["kaas"], "grams": 20,
             "choices": [{"food_id": k["pindakaas"], "grams": 15}]}],
        serving_label="boterham")
    return k


def _parts(db, entry_id: int) -> list[tuple[int, float]]:
    return [(c["food_id"], c["grams"]) for c in db.entry_components(entry_id)]


def _today(db, food_id: int) -> list[dict]:
    return [r for r in db.entries_for_day(TODAY) if r["food_id"] == food_id]


def _choice_list(choices: list[dict]) -> list[list[tuple[int, float]]]:
    return [[(c["food_id"], c["grams"]) for c in ch["choices"]] for ch in choices]


def _pressed(user: User, marker: str) -> bool:
    return next(iter(user.find(marker=marker).elements)).props["aria-pressed"] == "true"


# --- the picks, without a database -------------------------------------------
def _slots() -> list[dict]:
    def food(i, kcal):
        return {"id": i, "name": f"f{i}", **nutrients(energy_kcal=kcal)}
    return [{"food": food(1, 240), "grams": 70, "choices": [{"food": food(2, 260), "grams": 60}]},
            {"food": food(3, 360), "grams": 20, "choices": [{"food": food(4, 620), "grams": 15}]},
            {"food": food(5, 700), "grams": 5, "choices": []}]


def test_a_portion_weighs_what_the_picked_kinds_weigh():
    slots = _slots()
    assert mealchoice.serving(slots, [[0], [0], [0]], 1) == 95
    assert mealchoice.serving(slots, [[1], [1], [0]], 1) == 80
    assert mealchoice.serving(slots, [[1], [1], [0]], 2) == 40  # a recipe for two
    assert mealchoice.is_recipe(slots, [[0], [0], [0]])
    assert not mealchoice.is_recipe(slots, [[0], [1], [0]])


def test_the_ingredients_to_log_follow_the_picks_and_the_amount():
    slots = _slots()
    assert mealchoice.components(slots, [[1], [1], [0]], 160) == [
        {"food_id": 2, "grams": 120.0}, {"food_id": 4, "grams": 30.0},
        {"food_id": 5, "grams": 10.0}]
    assert mealchoice.components(slots, [[0], [1], [0]], 0) == []
    per100 = mealchoice.per_100g(slots, [[0], [1], [0]])
    assert per100["energy_kcal"] == pytest.approx((240 * 70 + 620 * 15 + 700 * 5) / 90)


def test_last_times_kinds_come_first():
    slots = _slots()
    assert mealchoice.last_picks(slots, None) == [[0], [0], [0]]
    assert mealchoice.last_picks(slots, {2, 4, 5}) == [[1], [1], [0]]
    assert mealchoice.last_picks(slots, {1, 2}) == [[0], [0], [0]]  # one for one


def test_a_new_choice_starts_at_as_many_of_its_own_portions():
    assert mealchoice.default_choice_grams(70, 35, 30) == 60   # two slices
    assert mealchoice.default_choice_grams(20, 20, 15) == 15   # one portion
    assert mealchoice.default_choice_grams(50, 0, 15) == 50    # nothing to go by


# --- the database -------------------------------------------------------------
def test_choices_are_saved_with_the_meal_and_replaced(db):
    k = _boterham(db)
    choices = db.meal_choices(k["meal"])
    assert _choice_list(choices) == [[(k["wit"], 60)], [(k["pindakaas"], 15)]]
    assert choices[0]["choices"][0]["name"] == "Wit brood"
    assert [ch["multi"] for ch in choices] == [False, False]
    # The meal's own values are the recipe's: volkoren and kaas.
    meal = db.get_food(k["meal"])
    assert meal["serving_grams"] == 90
    assert meal["energy_kcal"] == pytest.approx((240 * 70 + 360 * 20) / 90)
    # Saved again: what is given replaces it; the ingredient itself, a second
    # one of a food and one without grams are left out.
    db.save_meal("Boterham", "", [
        {"food_id": k["volkoren"], "grams": 70,
         "choices": [{"food_id": k["volkoren"], "grams": 70},
                     {"food_id": k["wit"], "grams": 60},
                     {"food_id": k["wit"], "grams": 50},
                     {"food_id": k["pindakaas"], "grams": 0}]},
        {"food_id": k["kaas"], "grams": 20}], k["meal"], "boterham")
    assert _choice_list(db.meal_choices(k["meal"])) == [[(k["wit"], 60)], []]
    assert db.db.query_one("SELECT COUNT(*) AS n FROM meal_choices")["n"] == 1


def test_recompute_keeps_the_choices(db):
    k = _boterham(db)
    db.recompute_meal(k["meal"])
    assert [len(ch["choices"]) for ch in db.meal_choices(k["meal"])] == [1, 1]


def test_slots_hold_whole_rows_and_leave_out_a_removed_food(db):
    k = _boterham(db)
    slots = db.meal_slots(k["meal"])
    assert [s["food"]["id"] for s in slots] == [k["volkoren"], k["kaas"]]
    assert [s["grams"] for s in slots] == [70, 20]
    assert slots[1]["choices"][0]["food"]["energy_kcal"] == 620
    db.archive_food(k["pindakaas"])
    assert db.meal_slots(k["meal"])[1]["choices"] == []
    assert db.meal_choices(k["meal"])[1]["choices"] == []
    assert db.meal_slots(k["wit"]) == []                       # not a meal


def test_the_last_time_is_the_last_eaten_entry(db):
    k = _boterham(db)
    assert db.last_meal_parts(k["meal"]) == set()               # never
    db.add_entry_with_components(day(3), k["meal"], [
        {"food_id": k["wit"], "grams": 60}, {"food_id": k["pindakaas"], "grams": 15}])
    assert db.last_meal_parts(k["meal"]) == {k["wit"], k["pindakaas"]}
    db.add_entry_with_components(day(0), k["meal"], [          # planned: not eaten
        {"food_id": k["volkoren"], "grams": 70}], planned=True)
    assert db.last_meal_parts(k["meal"]) == {k["wit"], k["pindakaas"]}
    db.add_entry(day(1), k["meal"], 90)                         # as the recipe
    assert db.last_meal_parts(k["meal"]) == {k["volkoren"], k["kaas"]}


def test_an_earlier_version_counts_as_the_food(db):
    k = _boterham(db)
    db.add_entry_with_components(day(3), k["meal"], [
        {"food_id": k["wit"], "grams": 60}, {"food_id": k["kaas"], "grams": 20}])
    wit = db.get_food(k["wit"])
    db.upsert_food({**wit, "energy_kcal": 270}, k["wit"], from_day=day(0))
    assert db.last_meal_parts(k["meal"]) == {k["wit"], k["kaas"]}
    # the choice itself still points at the food, with its new values
    assert db.meal_slots(k["meal"])[0]["choices"][0]["food"]["energy_kcal"] == 270


def test_a_backup_keeps_the_choices(db, tmp_path):
    k = _boterham(db)
    path = tmp_path / "backup.db"
    backup.export_file(db.db, path)
    copy = Database(config.sqlite_url(path))
    try:
        rows = copy.query("SELECT food_id, grams FROM meal_choices ORDER BY id")
    finally:
        copy.dispose()
    assert [(r["food_id"], r["grams"]) for r in rows] == [(k["wit"], 60), (k["pindakaas"], 15)]


# --- the add sheet on Today ---------------------------------------------------
async def _open_amount(user: User, meal_id: int) -> None:
    await user.open("/today")
    user.find(marker="add-food").click()
    await user.should_see(marker="sheet-search")
    user.find(marker="sheet-search").type("Boterham")
    await user.should_see(marker=f"sheettile-{meal_id}")
    user.find(marker=f"sheettile-{meal_id}").click()
    await user.should_see("How much?")


async def test_the_add_sheet_starts_at_last_times_kinds_and_logs_the_picked_ones(
        db, user: User):
    k = _boterham(db)
    db.add_entry_with_components(day(2), k["meal"], [            # 2 boterhammen
        {"food_id": k["wit"], "grams": 120}, {"food_id": k["pindakaas"], "grams": 30}])
    await _open_amount(user, k["meal"])
    await user.should_see("One portion: boterham (≈ 75 g)")
    assert _pressed(user, f'pick-0-{k["wit"]}') and _pressed(user, f'pick-1-{k["pindakaas"]}')
    assert not _pressed(user, f'pick-0-{k["volkoren"]}')
    user.find(marker=f'pick-0-{k["volkoren"]}').click()            # volkoren this time
    await user.should_see("One portion: boterham (≈ 85 g)")
    assert _pressed(user, f'pick-0-{k["volkoren"]}')
    user.find(marker="confirm-add").click()
    await user.should_see("Added Boterham (Volkoren brood, Pindakaas)")
    [row] = _today(db, k["meal"])
    assert row["grams"] == 170                                   # still two
    assert _parts(db, row["entry_id"]) == [(k["volkoren"], 140), (k["pindakaas"], 30)]
    assert row["energy_kcal"] == pytest.approx(240 * 1.4 + 620 * 0.3)


async def test_the_recipes_own_kinds_log_a_plain_entry(db, user: User):
    k = _boterham(db)
    await _open_amount(user, k["meal"])
    await user.should_see("One portion: boterham (≈ 90 g)")
    assert _pressed(user, f'pick-0-{k["volkoren"]}') and _pressed(user, f'pick-1-{k["kaas"]}')
    user.find(marker="portion-more").click()
    user.find(marker="confirm-add").click()
    await user.should_see("Added Boterham (Volkoren brood, Kaas)")
    [row] = _today(db, k["meal"])
    assert row["grams"] == 180 and not row["customized"]


async def test_customizing_starts_from_the_picked_kinds(db, user: User):
    k = _boterham(db)
    await _open_amount(user, k["meal"])
    user.find(marker=f'pick-1-{k["pindakaas"]}').click()
    user.find("Customize ingredients").click()
    await user.should_see("Ingredients this time")
    await user.should_see("Pindakaas")
    user.find(marker="confirm-add").click()
    [row] = _today(db, k["meal"])
    assert _parts(db, row["entry_id"]) == [(k["volkoren"], 70), (k["pindakaas"], 15)]


async def test_a_meal_without_choices_has_nothing_to_pick(seeded, user: User):
    db, ids = seeded
    await user.open("/today")
    user.find(marker="add-food").click()
    user.find(marker="sheet-search").type("Chicken wrap")
    await user.should_see(marker=f'sheettile-{ids["meal_wrap"]}')
    user.find(marker=f'sheettile-{ids["meal_wrap"]}').click()
    await user.should_see("How much?")
    await user.should_not_see(marker="meal-picks")


# --- "Log today" on the meal's page --------------------------------------------
async def test_log_today_on_the_meals_page_picks_a_kind_too(db, user: User):
    k = _boterham(db)
    await user.open(f'/food/{k["meal"]}')
    user.find(marker="food-log-today").click()
    await user.should_see("Log today")
    user.find(marker=f'pick-1-{k["pindakaas"]}').click()
    assert next(iter(user.find(marker="log-today-grams").elements)).value == 85
    user.find(marker="log-today-add").click()
    await user.should_see("Added 85 g of Boterham (Volkoren brood, Pindakaas) to today")
    [row] = _today(db, k["meal"])
    assert _parts(db, row["entry_id"]) == [(k["volkoren"], 70), (k["pindakaas"], 15)]


# --- the meal builder ------------------------------------------------------------
async def test_the_meal_builder_keeps_a_list_of_choices_per_ingredient(db, user: User):
    k = _boterham(db)
    hagelslag = db.upsert_food({"name": "Hagelslag", "serving_grams": 15,
                                **nutrients(energy_kcal=480)})
    await user.open(f'/food/{k["meal"]}')
    user.find("Edit").click()
    await user.should_see("Edit meal")
    await user.should_see("Wit brood")
    await user.should_see("Pindakaas")
    # another kind of beleg
    user.find(marker="add-choice-1").click()
    await user.should_see("Instead of Kaas")
    user.find(marker="picker-search").type("Hagelslag")
    await user.should_see(marker=f"pickertile-{hagelslag}")
    user.find(marker=f"pickertile-{hagelslag}").click()
    await user.should_see(marker="choice-grams-1-1")
    assert next(iter(user.find(marker="choice-grams-1-1").elements)).value == 15
    # and no wit brood after all
    user.find(marker="remove-choice-0-0").click()
    user.find(marker="meal-save").click()
    await user.should_see("Meal saved")
    await user.should_not_see("Change earlier days too?")       # the recipe is the same
    assert _choice_list(db.meal_choices(k["meal"])) == [
        [], [(k["pindakaas"], 15), (hagelslag, 15)]]


async def test_an_ingredient_cannot_be_its_own_choice(db, user: User):
    k = _boterham(db)
    await user.open(f'/food/{k["meal"]}')
    user.find("Edit").click()
    await user.should_see("Edit meal")
    user.find(marker="add-choice-1").click()
    user.find(marker="picker-search").type("Kaas")
    await user.should_see(marker=f'pickertile-{k["kaas"]}')
    user.find(marker=f'pickertile-{k["kaas"]}').click()
    await user.should_see("That one is already there")


# --- one or more, and what comes along (19 December) ----------------------------
def _brood(db) -> dict:
    """Jesse's "Brood met beleg": fijn volkoren or Boulogne, and as beleg one
    or more of kaas, tomaat, kip, speculaas and hagelslag, which always comes
    with boter."""
    k = {name: db.upsert_food({"name": label, "serving_grams": g,
                               **nutrients(energy_kcal=kcal, protein_g=p)})
         for name, label, g, kcal, p in [
             ("volkoren", "Fijn volkoren", 35, 240, 10),
             ("boulogne", "Boulogne", 30, 260, 8),
             ("kaas", "Kaas", 20, 360, 25),
             ("tomaat", "Tomaat", 30, 20, 1),
             ("kip", "Kipfilet", 15, 110, 22),
             ("speculaas", "Speculaas", 15, 470, 5),
             ("hagelslag", "Hagelslag", 15, 480, 6),
             ("boter", "Boter", 5, 720, 1)]}
    k["meal"] = db.save_meal("Brood met beleg", "", [
        {"food_id": k["volkoren"], "grams": 70,
         "choices": [{"food_id": k["boulogne"], "grams": 60}]},
        {"food_id": k["kaas"], "grams": 20, "multi": True,
         "choices": [{"food_id": k["tomaat"], "grams": 30},
                     {"food_id": k["kip"], "grams": 15},
                     {"food_id": k["speculaas"], "grams": 15},
                     {"food_id": k["hagelslag"], "grams": 15,
                      "extras": [{"food_id": k["boter"], "grams": 5}]}]}],
        serving_label="boterham")
    return k


def _multi_slots() -> list[dict]:
    def food(i, kcal=100):
        return {"id": i, "name": f"f{i}", **nutrients(energy_kcal=kcal)}
    boter = {"food": food(9, 720), "grams": 5}
    return [{"food": food(1), "grams": 70, "choices": [{"food": food(2), "grams": 60}]},
            {"food": food(3), "grams": 20, "multi": True,
             "choices": [{"food": food(4), "grams": 30},
                         {"food": food(5), "grams": 15, "extras": [boter]},
                         {"food": food(6), "grams": 10, "extras": [boter]}]}]


def test_a_multi_ingredient_takes_one_or_more_and_never_none():
    slots = _multi_slots()
    picks = mealchoice.recipe_picks(slots)
    assert mealchoice.toggle(slots, picks, 1, 1) and picks == [[0], [0, 1]]
    assert mealchoice.toggle(slots, picks, 1, 0) and picks == [[0], [1]]
    assert not mealchoice.toggle(slots, picks, 1, 1) and picks == [[0], [1]]  # the last one
    assert mealchoice.toggle(slots, picks, 0, 1) and picks == [[1], [1]]      # one of one
    assert not mealchoice.toggle(slots, picks, 0, 1)
    # what comes in from elsewhere is made usable
    assert mealchoice.chosen(slots, [[0, 1], [3, 1, 1, 7]]) == [[0], [1, 3]]
    assert mealchoice.chosen(slots, [5, []]) == [[0], [0]]


def test_what_comes_along_is_part_of_the_pick():
    slots = _multi_slots()
    parts = mealchoice.components(slots, [[0], [0, 1]], 120)
    assert parts == [{"food_id": 1, "grams": 70.0}, {"food_id": 3, "grams": 20.0},
                     {"food_id": 4, "grams": 30.0}]
    parts = mealchoice.components(slots, [[0], [2]], 90)        # with its boter
    assert parts == [{"food_id": 1, "grams": 70.0}, {"food_id": 5, "grams": 15.0},
                     {"food_id": 9, "grams": 5.0}]
    parts = mealchoice.components(slots, [[0], [2, 3]], 105)   # boter once, twice as much
    assert parts == [{"food_id": 1, "grams": 70.0}, {"food_id": 5, "grams": 15.0},
                     {"food_id": 9, "grams": 10.0}, {"food_id": 6, "grams": 10.0}]
    assert mealchoice.serving(slots, [[0], [2]], 1) == 90
    assert mealchoice.is_recipe(slots, [[0], [0]])
    assert not mealchoice.is_recipe(slots, [[0], [0, 1]])
    # an extra with the recipe's own food is not the recipe
    slots[0]["extras"] = [{"food": {"id": 9, "name": "boter"}, "grams": 5}]
    assert not mealchoice.is_recipe(slots, [[0], [0]])
    assert mealchoice.last_picks(_multi_slots(), {1, 4, 5, 9}) == [[0], [1, 2]]


def test_one_or_more_and_extras_are_saved_and_read(db):
    k = _brood(db)
    bread, beleg = db.meal_choices(k["meal"])
    assert not bread["multi"] and beleg["multi"]
    hagelslag = beleg["choices"][3]
    assert hagelslag["food_id"] == k["hagelslag"]
    assert [(x["food_id"], x["grams"], x["name"]) for x in hagelslag["extras"]] == [
        (k["boter"], 5, "Boter")]
    assert beleg["extras"] == [] and beleg["choices"][0]["extras"] == []
    slots = db.meal_slots(k["meal"])
    assert slots[1]["multi"] and not slots[0]["multi"]
    assert slots[1]["choices"][3]["extras"][0]["food"]["energy_kcal"] == 720
    # the meal's own values stay the recipe's: volkoren and kaas, no boter
    assert db.get_food(k["meal"])["serving_grams"] == 90
    # kept when the meal is recomputed
    db.recompute_meal(k["meal"])
    assert db.meal_choices(k["meal"])[1]["multi"]
    assert db.meal_choices(k["meal"])[1]["choices"][3]["extras"][0]["food_id"] == k["boter"]


def test_extras_and_one_or_more_need_choices(db):
    k = _brood(db)
    db.save_meal("Brood met beleg", "", [
        {"food_id": k["volkoren"], "grams": 70, "multi": True,
         "extras": [{"food_id": k["boter"], "grams": 5}]},          # no choices
        {"food_id": k["kaas"], "grams": 20, "multi": True,
         "extras": [{"food_id": k["kaas"], "grams": 20},            # itself
                    {"food_id": k["boter"], "grams": 0}],           # no grams
         "choices": [{"food_id": k["hagelslag"], "grams": 15,
                      "extras": [{"food_id": k["boter"], "grams": 5},
                                 {"food_id": k["boter"], "grams": 8}]}]}],
        k["meal"], "boterham")
    bread, beleg = db.meal_choices(k["meal"])
    assert not bread["multi"] and bread["extras"] == []
    assert beleg["multi"] and beleg["extras"] == []
    assert [(x["food_id"], x["grams"]) for x in beleg["choices"][0]["extras"]] == [
        (k["boter"], 5)]
    assert db.db.query_one("SELECT COUNT(*) AS n FROM meal_extras")["n"] == 1


def test_the_name_of_the_choices_is_kept(db):
    k = _boterham(db)
    assert [ch["label"] for ch in db.meal_choices(k["meal"])] == ["", ""]
    db.save_meal("Boterham", "", [
        {"food_id": k["volkoren"], "grams": 70, "label": "Brood"},      # no choices: no name
        {"food_id": k["kaas"], "grams": 20, "label": "  Beleg   erop " + "x" * 60,
         "choices": [{"food_id": k["pindakaas"], "grams": 15}]}], k["meal"], "boterham")
    db.recompute_meal(k["meal"])                                        # keeps it
    bread, beleg = db.meal_choices(k["meal"])
    assert bread["label"] == ""
    assert beleg["label"].startswith("Beleg erop x") and len(beleg["label"]) == 40
    slots = db.meal_slots(k["meal"])
    assert [s["label"] for s in slots] == ["", beleg["label"]]
    assert "part_label" not in slots[1]["food"]


async def test_the_builder_names_the_choices(db, user: User):
    k = _boterham(db)
    db.add_entry(day(3), k["meal"], 90)                 # a name is no change of the recipe
    await user.open(f'/food/{k["meal"]}')
    user.find("Edit").click()
    await user.should_see("Edit meal")
    user.find(marker="label-0").type("Brood")
    user.find(marker="label-1").type("Beleg")
    user.find(marker="meal-save").click()
    await user.should_see("Meal saved")
    assert [ch["label"] for ch in db.meal_choices(k["meal"])] == ["Brood", "Beleg"]
    assert [len(ch["choices"]) for ch in db.meal_choices(k["meal"])] == [1, 1]


async def test_the_names_are_above_the_buttons_when_logging(db, user: User):
    k = _boterham(db)
    parts = [{"food_id": k["volkoren"], "grams": 70, "label": "Brood",
              "choices": [{"food_id": k["wit"], "grams": 60}]},
             {"food_id": k["kaas"], "grams": 20, "label": "Beleg", "multi": True,
              "choices": [{"food_id": k["pindakaas"], "grams": 15}]}]
    db.save_meal("Boterham", "", parts, k["meal"], "boterham")
    await user.open(f'/food/{k["meal"]}')
    user.find(marker="food-log-today").click()
    await user.should_see(marker="pick-label-0")
    names = [next(iter(user.find(marker=f"pick-label-{i}").elements)).text for i in (0, 1)]
    assert names == ["Brood", "Beleg"]
    await user.should_see("· one or more")
    # one name taken off: that row is as it was before there were names
    parts[1]["label"] = ""
    db.save_meal("Boterham", "", parts, k["meal"], "boterham")
    await user.open(f'/food/{k["meal"]}')
    user.find(marker="food-log-today").click()
    await user.should_see("One or more")
    await user.should_see(marker="pick-label-0")
    await user.should_not_see(marker="pick-label-1")


def test_a_backup_keeps_the_extras(db, tmp_path):
    k = _brood(db)
    path = tmp_path / "backup.db"
    backup.export_file(db.db, path)
    copy = Database(config.sqlite_url(path))
    try:
        rows = copy.query("SELECT option_food_id, food_id, grams FROM meal_extras")
        multi = copy.query("SELECT multi FROM meal_components ORDER BY id")
    finally:
        copy.dispose()
    assert [(r["option_food_id"], r["food_id"], r["grams"]) for r in rows] == [
        (k["hagelslag"], k["boter"], 5)]
    assert [r["multi"] for r in multi] == [0, 1]


async def test_kip_and_tomaat_on_one_slice(db, user: User):
    k = _brood(db)
    await user.open("/today")
    user.find(marker="add-food").click()
    await user.should_see(marker="sheet-search")
    user.find(marker="sheet-search").type("Brood met beleg")
    await user.should_see(marker=f'sheettile-{k["meal"]}')
    user.find(marker=f'sheettile-{k["meal"]}').click()
    await user.should_see("How much?")
    await user.should_see("One or more")
    assert _pressed(user, f'pick-1-{k["kaas"]}')
    user.find(marker=f'pick-1-{k["kip"]}').click()
    user.find(marker=f'pick-1-{k["tomaat"]}').click()
    user.find(marker=f'pick-1-{k["kaas"]}').click()                 # no kaas this time
    await user.should_see("One portion: boterham (≈ 115 g)")
    assert _pressed(user, f'pick-1-{k["kip"]}') and _pressed(user, f'pick-1-{k["tomaat"]}')
    assert not _pressed(user, f'pick-1-{k["kaas"]}')
    user.find(marker="confirm-add").click()
    await user.should_see("Added Brood met beleg (Fijn volkoren, Tomaat, Kipfilet)")
    [row] = _today(db, k["meal"])
    assert _parts(db, row["entry_id"]) == [
        (k["volkoren"], 70), (k["tomaat"], 30), (k["kip"], 15)]


async def test_hagelslag_brings_its_boter(db, user: User):
    k = _brood(db)
    await user.open(f'/food/{k["meal"]}')
    user.find(marker="food-log-today").click()
    await user.should_see("Log today")
    user.find(marker=f'pick-0-{k["boulogne"]}').click()
    user.find(marker=f'pick-1-{k["hagelslag"]}').click()
    user.find(marker=f'pick-1-{k["kaas"]}').click()
    assert next(iter(user.find(marker="log-today-grams").elements)).value == 80
    user.find(marker="log-today-add").click()
    await user.should_see("Added 80 g of Brood met beleg (Boulogne, Hagelslag) to today")
    [row] = _today(db, k["meal"])
    assert _parts(db, row["entry_id"]) == [
        (k["boulogne"], 60), (k["hagelslag"], 15), (k["boter"], 5)]


async def test_the_builder_sets_one_or_more_and_what_comes_along(db, user: User):
    k = _boterham(db)
    boter = db.upsert_food({"name": "Boter", "serving_grams": 5,
                            **nutrients(energy_kcal=720)})
    await user.open(f'/food/{k["meal"]}')
    user.find("Edit").click()
    await user.should_see("Edit meal")
    user.find(marker="multi-1").click()                             # kaas or more
    user.find(marker="add-extra-1-0").click()                       # with pindakaas
    await user.should_see("Always with Pindakaas")
    user.find(marker="picker-search").type("Boter")
    await user.should_see(marker=f"pickertile-{boter}")
    user.find(marker=f"pickertile-{boter}").click()
    await user.should_see(marker="extra-grams-1-0-0")
    assert next(iter(user.find(marker="extra-grams-1-0-0").elements)).value == 5
    user.find(marker="meal-save").click()
    await user.should_see("Meal saved")
    bread, beleg = db.meal_choices(k["meal"])
    assert not bread["multi"] and beleg["multi"]
    assert [(x["food_id"], x["grams"]) for x in beleg["choices"][0]["extras"]] == [(boter, 5)]


# --- merging a meal into another ---------------------------------------------------
def test_a_merged_meal_counts_as_the_other(db):
    k = _brood(db)
    old = db.save_meal("Brood met speculaas en hagelslag", "", [
        {"food_id": k["volkoren"], "grams": 70},
        {"food_id": k["speculaas"], "grams": 15},
        {"food_id": k["hagelslag"], "grams": 15},
        {"food_id": k["boter"], "grams": 5}])
    db.add_entry(day(5), old, 105)
    db.add_entry(day(4), old, 210)
    # the recipe changed once: an earlier version of it holds day 5
    db.save_meal("Brood met speculaas en hagelslag", "", [
        {"food_id": k["volkoren"], "grams": 70},
        {"food_id": k["speculaas"], "grams": 20}], old, from_day=day(4))
    before = {d: db.entries_for_day(d)[0] for d in (day(5), day(4))}
    assert before[day(5)]["energy_kcal"] != pytest.approx(before[day(4)]["energy_kcal"] / 2)
    db.merge_into(old, k["meal"])
    assert db.get_food(old)["archived"] and db.get_food(old)["version_of"] == k["meal"]
    assert db.food_log_stats(k["meal"])["total"] == 2
    # those days keep their values and their name
    for d in (day(5), day(4)):
        [row] = db.entries_for_day(d)
        assert row["energy_kcal"] == pytest.approx(before[d]["energy_kcal"])
        assert row["name"] == "Brood met speculaas en hagelslag"
        assert row["base_id"] == k["meal"]
    # last time's kinds come from the merged meal's recipe
    slots = db.meal_slots(k["meal"])
    picks = mealchoice.last_picks(slots, db.last_meal_parts(k["meal"]))
    assert picks == [[0], [3]]                                      # volkoren; speculaas
    assert old not in {f["id"] for f in db.foods(only="meal")}


def test_only_a_meal_in_the_library_merges_into_another(db):
    k = _brood(db)
    other = db.save_meal("Tosti", "", [{"food_id": k["boulogne"], "grams": 60}])
    with pytest.raises(ValueError):
        db.merge_into(k["meal"], k["meal"])
    with pytest.raises(ValueError):
        db.merge_into(k["kaas"], k["meal"])
    db.merge_into(other, k["meal"])
    with pytest.raises(ValueError):
        db.merge_into(other, k["meal"])                             # already gone


async def test_merge_into_on_the_meals_page(db, user: User):
    k = _brood(db)
    old = db.save_meal("Brood met kaas, tomaat en kip", "", [
        {"food_id": k["volkoren"], "grams": 70}, {"food_id": k["kaas"], "grams": 20},
        {"food_id": k["tomaat"], "grams": 30}, {"food_id": k["kip"], "grams": 15}])
    db.add_entry(day(3), old, 135)
    await user.open(f"/food/{old}")
    user.find(marker="merge-meal").click()
    await user.should_see("Merge Brood met kaas, tomaat en kip into…")
    user.find(marker="picker-search").type("Brood met beleg")
    await user.should_see(marker=f'pickertile-{k["meal"]}')
    user.find(marker=f'pickertile-{k["meal"]}').click()
    await user.should_see("Merge into Brood met beleg")
    await user.should_see("(1 day)")
    user.find(marker="merge-confirm").click()
    await user.should_see("Merged into Brood met beleg")
    assert db.get_food(old)["version_of"] == k["meal"]
    assert db.food_log_stats(k["meal"])["total"] == 1
