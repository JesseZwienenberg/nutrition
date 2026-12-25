"""Behaviour of the data layer: food library, meals, products, the log,
goals and saved plans. Written against the original SQLite-only code and kept
unchanged, so they double as the safety net for database refactors."""
from __future__ import annotations

import pytest

from nutrition import db as dbmod
from nutrition.nutrients import NUTRIENT_KEYS, NUTRIENTS
from tests.scenario import day, nutrients


def names(rows):
    return [r["name"] for r in rows]


# --- first run ----------------------------------------------------------------
def test_first_run_seeds_examples_and_default_goals(db):
    assert names(db.foods()) == ["Banana", "Chicken breast", "Greek yoghurt", "Oats", "Whole milk"]
    goals = db.goals()
    assert set(goals) == {n.key for n in NUTRIENTS if n.default_thresholds is not None}
    kcal = goals["energy_kcal"]
    assert (kcal["unhealthy_low"], kcal["healthy_low"], kcal["ideal"], kcal["healthy_high"],
            kcal["unhealthy_high"]) == (1400, 1700, 2000, 2300, 2600)
    assert kcal["enabled"] == 1 and kcal["target"] == 2000 and kcal["direction"] == "target"
    assert goals["protein_g"]["direction"] == "min"


def test_seeding_happens_only_once(db, reopen):
    for f in db.foods():
        db.archive_food(f["id"])
    db.set_goal("energy_kcal", unhealthy_low=1, healthy_low=2, ideal=3, healthy_high=4,
                unhealthy_high=5, enabled=False)
    again = reopen()
    assert again.foods() == []
    assert len(again.foods(include_archived=True)) == 5
    assert again.goals()["energy_kcal"]["ideal"] == 3
    assert again.goals()["energy_kcal"]["enabled"] == 0


# --- goals --------------------------------------------------------------------
def test_set_goal_inserts_and_updates(db):
    db.set_goal("alcohol_g", unhealthy_low=0, healthy_low=0, ideal=0, healthy_high=10,
                unhealthy_high=20, enabled=True)
    assert db.goals()["alcohol_g"]["healthy_high"] == 10
    db.set_goal("alcohol_g", unhealthy_low=0, healthy_low=0, ideal=0, healthy_high=5,
                unhealthy_high=20, enabled=False)
    g = db.goals()["alcohol_g"]
    assert g["healthy_high"] == 5 and g["enabled"] == 0


# --- foods ----------------------------------------------------------------------
def test_upsert_food_defaults_and_update(db):
    fid = db.upsert_food({"name": "Rice", **nutrients(energy_kcal=350, carbs_g=78)})
    f = db.get_food(fid)
    assert f["name"] == "Rice" and f["brand"] == "" and f["image_path"] == ""
    assert f["standalone"] == 1 and f["recipe_portions"] == 1 and f["archived"] == 0
    assert f["group_id"] is None and f["group_name"] is None
    assert f["is_meal"] == 0 and f["verified"] == 0 and f["price"] == 0
    assert f["energy_kcal"] == 350 and f["protein_g"] == 0

    same = db.upsert_food({**f, "name": "Basmati", "verified": 1, "price": 2, "price_grams": 1000}, fid)
    assert same == fid
    f = db.get_food(fid)
    assert f["name"] == "Basmati" and f["verified"] == 1
    assert dbmod.price_per_100g(f) == pytest.approx(0.2)


def test_new_ids_keep_counting_up(db):
    a = db.upsert_food({"name": "A"})
    b = db.upsert_food({"name": "B"})
    assert b == a + 1


def test_library_order_is_meals_estimates_products_each_case_insensitive(db):
    db.upsert_food({"name": "apple"})
    db.upsert_food({"name": "Zucchini"})
    db.upsert_food({"name": "guess", "is_estimate": 1})
    db.save_meal("stew", "", [])
    db.save_meal("Curry", "", [])
    assert names(db.foods()) == [
        "Curry", "stew", "guess", "apple", "Banana", "Chicken breast", "Greek yoghurt",
        "Oats", "Whole milk", "Zucchini"]
    assert names(db.foods(only="meal")) == ["Curry", "stew"]
    assert names(db.foods(only="estimate")) == ["guess"]
    assert "guess" not in names(db.foods(only="product"))


def test_archive_hides_a_food(db):
    fid = db.upsert_food({"name": "Gone"})
    db.archive_food(fid)
    assert "Gone" not in names(db.foods())
    assert "Gone" in names(db.foods(include_archived=True))
    assert db.get_food(fid)["archived"] == 1


def test_set_standalone(db):
    fid = db.upsert_food({"name": "Onion"})
    db.set_standalone(fid, False)
    assert db.get_food(fid)["standalone"] == 0
    db.set_standalone(fid, True)
    assert db.get_food(fid)["standalone"] == 1


# --- meals ----------------------------------------------------------------------
@pytest.fixture()
def pantry(db):
    a = db.upsert_food({"name": "A", "price": 2, "price_grams": 100,
                        **nutrients(energy_kcal=100, protein_g=10)})
    b = db.upsert_food({"name": "B", "price": 1, "price_grams": 200,
                        **nutrients(energy_kcal=300, protein_g=0, fat_g=20)})
    c = db.upsert_food({"name": "C", **nutrients(energy_kcal=50)})       # no price
    return a, b, c


def test_save_meal_computes_nutrition_serving_and_price(db, pantry):
    a, b, _ = pantry
    mid = db.save_meal("Mix", "", [{"food_id": a, "grams": 100}, {"food_id": b, "grams": 300}],
                       portions=2)
    m = db.get_food(mid)
    assert m["is_meal"] == 1 and m["source"] == "meal"
    assert m["energy_kcal"] == pytest.approx(250)        # (100 + 900) kcal over 400 g
    assert m["protein_g"] == pytest.approx(2.5)
    assert m["serving_grams"] == pytest.approx(200) and m["recipe_portions"] == 2
    assert m["serving_label"] == "portion"
    assert m["price"] == pytest.approx(2 + 1.5) and m["price_grams"] == pytest.approx(400)
    comps = db.meal_components(mid)
    assert [(c["food_id"], c["grams"], c["name"]) for c in comps] == [(a, 100, "A"), (b, 300, "B")]
    per_portion = db.meal_portion_breakdown(mid)
    assert [r["energy_kcal"] for r in per_portion] == [pytest.approx(50), pytest.approx(450)]


def test_meal_price_unknown_when_an_ingredient_has_no_price(db, pantry):
    a, _, c = pantry
    mid = db.save_meal("Half priced", "", [{"food_id": a, "grams": 100}, {"food_id": c, "grams": 100}])
    m = db.get_food(mid)
    assert m["price"] == 0 and m["price_grams"] == 0
    assert dbmod.price_per_100g(m) is None


def test_editing_a_meal_replaces_its_recipe(db, pantry):
    a, b, _ = pantry
    mid = db.save_meal("Mix", "", [{"food_id": a, "grams": 100}])
    assert db.save_meal("Mix 2", "", [{"food_id": b, "grams": 50}], mid) == mid
    assert [(c["food_id"], c["grams"]) for c in db.meal_components(mid)] == [(b, 50)]
    assert db.get_food(mid)["name"] == "Mix 2"


def test_changing_a_product_recalculates_its_meals_straight_away(db, pantry):
    a, b, _ = pantry
    mid = db.save_meal("Mix", "", [{"food_id": a, "grams": 100}, {"food_id": b, "grams": 100}])
    other = db.save_meal("Other", "", [{"food_id": b, "grams": 100}])
    before_other = db.get_food(other)

    db.upsert_food({**db.get_food(a), "name": "A renamed"}, a)      # nutrients unchanged
    assert db.get_food(mid)["energy_kcal"] == pytest.approx(200)

    db.upsert_food({**db.get_food(a), "energy_kcal": 200, "price": 4}, a)
    m = db.get_food(mid)
    assert m["stale"] == 0
    assert m["energy_kcal"] == pytest.approx(250)                    # (200 + 300) / 2
    assert m["price"] == pytest.approx(4 + 0.5)                      # 100 g of each
    assert m["name"] == "Mix"
    assert db.get_food(other) == before_other                        # B did not change


def test_recompute_still_brings_an_old_stale_meal_up_to_date(db, pantry):
    """Meals left stale by the app before it recalculated them itself."""
    a, b, _ = pantry
    mid = db.save_meal("Mix", "", [{"food_id": a, "grams": 100}, {"food_id": b, "grams": 100}])
    db.db.execute("UPDATE foods SET energy_kcal = 200 WHERE id = ?", (a,))
    db.db.execute("UPDATE foods SET stale = 1 WHERE id = ?", (mid,))
    db.recompute_meal(mid)
    m = db.get_food(mid)
    assert m["stale"] == 0 and m["energy_kcal"] == pytest.approx(250) and m["name"] == "Mix"


# --- products with variations -----------------------------------------------------
def test_products_group_variations_behind_a_default(db):
    pils = db.upsert_food({"name": "Pils", **nutrients(energy_kcal=43)})
    gid = db.create_product("Bier", pils)
    wit = db.add_variation(gid, {"name": "Wit", **nutrients(energy_kcal=45)})
    assert db.get_product(gid)["default_food_id"] == pils
    assert db.get_food(wit)["group_id"] == gid and db.get_food(wit)["group_name"] == "Bier"

    row = next(f for f in db.foods() if f["group_id"] == gid)
    assert row["id"] == pils and row["group_name"] == "Bier" and row["variant_count"] == 2
    assert dbmod.display_name(row) == "Bier"
    assert dbmod.variation_label(db.get_food(wit)) == "Bier - Wit"
    assert "Wit" not in names(db.foods())
    assert {"Pils", "Wit"} <= set(names(db.foods(include_variations=True)))

    db.set_default_variant(gid, wit)
    assert next(f for f in db.foods() if f["group_id"] == gid)["id"] == wit
    assert names(db.product_variations(gid)) == ["Wit", "Pils"]       # default first

    db.rename_product(gid, "Beer")
    assert db.get_product(gid)["name"] == "Beer"


def test_archiving_variations_keeps_the_product_consistent(db):
    pils = db.upsert_food({"name": "Pils"})
    gid = db.create_product("Bier", pils)
    wit = db.add_variation(gid, {"name": "Wit"})

    db.archive_variation(pils)                       # the default: another one is promoted
    assert db.get_product(gid)["default_food_id"] == wit
    assert names(db.product_variations(gid)) == ["Wit"]
    assert names(db.product_variations(gid, include_archived=True)) == ["Wit", "Pils"]

    db.archive_variation(wit)                        # the last one: the product goes too
    assert db.get_product(gid)["archived"] == 1
    assert all(f["group_id"] != gid for f in db.foods())

    plain = db.upsert_food({"name": "Plain"})
    db.archive_variation(plain)                      # ungrouped: same as archive_food
    assert db.get_food(plain)["archived"] == 1


def test_a_food_of_its_own_joins_a_product_with_its_log(db):
    pils = db.upsert_food({"name": "Pils", **nutrients(energy_kcal=43)})
    gid = db.create_product("Bier", pils)
    wit = db.add_variation(gid, {"name": "Wit"})
    weizen = db.upsert_food({"name": "Grolsch Weizen", "image_path": "w.jpg",
                             **nutrients(energy_kcal=46)})
    entry = db.add_entry(day(3), weizen, 300)
    # the day before a change keeps a version of it, which joins too
    db.upsert_food({**db.get_food(weizen), "energy_kcal": 48}, weizen, from_day=day(1))
    version = db.entries_for_day(day(3))[0]["food_id"]
    assert version != weizen

    assert db.join_product(weizen, wit) == gid             # any variation names the product
    food = db.get_food(weizen)
    assert (food["group_id"], food["group_name"], food["name"], food["image_path"],
            food["energy_kcal"]) == (gid, "Bier", "Grolsch Weizen", "w.jpg", 48)
    assert db.get_product(gid)["default_food_id"] == pils          # the default stays
    assert names(db.product_variations(gid)) == ["Pils", "Grolsch Weizen", "Wit"]
    row = db.entries_for_day(day(3))[0]
    assert (row["entry_id"], row["grams"], dbmod.variation_label(row)) == (
        entry, 300, "Bier - Grolsch Weizen")
    assert db.get_food(version)["group_id"] == gid
    assert "Grolsch Weizen" not in names(db.foods())          # one tile: the product's


def test_two_foods_of_their_own_become_one_product(db):
    caramel = db.upsert_food({"name": "Barebells Caramel"})
    peanut = db.upsert_food({"name": "Barebells Salty Peanut"})
    db.add_entry(day(0), peanut, 55)
    with pytest.raises(ValueError, match="name"):
        db.join_product(peanut, caramel)                   # a new product needs a name
    assert db.get_food(caramel)["group_id"] is None        # and nothing changed

    gid = db.join_product(peanut, caramel, "  Eiwitreep ")
    assert db.get_product(gid)["name"] == "Eiwitreep"
    assert db.get_product(gid)["default_food_id"] == caramel       # the one picked
    assert names(db.product_variations(gid)) == ["Barebells Caramel",
                                                  "Barebells Salty Peanut"]
    assert dbmod.variation_label(db.entries_for_day(day(0))[0]) == (
        "Eiwitreep - Barebells Salty Peanut")


def test_what_cannot_join_a_product(db, pantry):
    a, b, c = pantry
    gid = db.create_product("AB", a)
    meal = db.save_meal("Mix", "", [{"food_id": c, "grams": 100}])
    gone = db.upsert_food({"name": "Gone"})
    db.archive_food(gone)
    for food_id, other_id, why in ((b, b, "itself"), (a, b, "already"),
                                   (meal, a, "meal"), (b, meal, "meal"),
                                   (gone, a, "library"), (b, gone, "library")):
        with pytest.raises(ValueError, match=why):
            db.join_product(food_id, other_id, "X")
    db.archive_variation(a)                               # its product goes with it
    with pytest.raises(ValueError):
        db.join_product(b, a)
    assert db.get_food(b)["group_id"] is None and db.get_product(gid)["archived"] == 1


def test_meal_variation_keeps_its_group_when_edited(db, pantry):
    a, _, _ = pantry
    first = db.save_meal("Pizza salami", "", [{"food_id": a, "grams": 100}])
    gid = db.create_product("Pizza", first)
    second = db.save_meal("Pizza bbq", "", [{"food_id": a, "grams": 200}], group_id=gid)
    assert db.get_food(second)["group_id"] == gid
    db.save_meal("Pizza bbq XL", "", [{"food_id": a, "grams": 300}], second)
    assert db.get_food(second)["group_id"] == gid


# --- the log ---------------------------------------------------------------------
def test_logging_and_day_totals(db, pantry):
    a, b, _ = pantry
    e1 = db.add_entry(day(0), a, 150)
    e2 = db.add_entry(day(0), b, 50)
    rows = db.entries_for_day(day(0))
    assert [(r["entry_id"], r["name"], r["grams"]) for r in rows] == [(e1, "A", 150), (e2, "B", 50)]
    assert rows[0]["energy_kcal"] == pytest.approx(150) and rows[0]["protein_g"] == pytest.approx(15)
    assert not rows[0]["customized"] and not rows[0]["nutrients_customized"]
    totals = db.totals_for_day(day(0))
    assert set(totals) == set(NUTRIENT_KEYS)
    assert totals["energy_kcal"] == pytest.approx(300) and totals["fat_g"] == pytest.approx(10)
    assert db.totals_for_day(day(1)) == {k: 0 for k in NUTRIENT_KEYS}

    db.update_entry_grams(e1, 100)
    assert db.totals_for_day(day(0))["energy_kcal"] == pytest.approx(250)
    db.delete_entry(e2)
    assert [r["entry_id"] for r in db.entries_for_day(day(0))] == [e1]


def test_planned_entries_do_not_count_until_confirmed(db, pantry):
    a, _, _ = pantry
    real = db.add_entry(day(0), a, 100)
    planned = db.add_entry(day(0), a, 200, planned=True)
    assert [r["entry_id"] for r in db.entries_for_day(day(0))] == [real]
    both = db.entries_for_day(day(0), include_planned=True)
    assert [(r["entry_id"], r["planned"]) for r in both] == [(real, 0), (planned, 1)]
    assert db.totals_for_day(day(0))["energy_kcal"] == pytest.approx(100)
    assert db.log_summary(day(0), day(0)) == {"entries": 1, "days": 1}

    db.mark_entry_actual(planned)
    assert db.totals_for_day(day(0))["energy_kcal"] == pytest.approx(300)
    assert db.log_summary(day(0), day(0)) == {"entries": 2, "days": 1}


def test_meal_entry_with_changed_ingredients(db, pantry):
    a, b, _ = pantry
    meal = db.save_meal("Mix", "", [{"food_id": a, "grams": 100}, {"food_id": b, "grams": 100}])
    eid = db.add_entry_with_components(day(0), meal, [{"food_id": a, "grams": 50}])
    row = db.entries_for_day(day(0))[0]
    assert row["customized"] and row["grams"] == 50
    assert row["energy_kcal"] == pytest.approx(50)
    assert [(c["food_id"], c["grams"]) for c in db.entry_components(eid)] == [(a, 50)]
    assert len(db.meal_components(meal)) == 2                     # recipe untouched

    db.update_entry_components(eid, [{"food_id": a, "grams": 50}, {"food_id": b, "grams": 10}])
    row = db.entries_for_day(day(0))[0]
    assert row["grams"] == 60 and row["energy_kcal"] == pytest.approx(80)

    db.clear_entry_components(eid)
    row = db.entries_for_day(day(0))[0]
    assert not row["customized"] and row["energy_kcal"] == pytest.approx(200 * 60 / 100)


def test_product_entry_with_changed_nutrients_and_name(db, pantry):
    a, _, _ = pantry
    eid = db.add_entry_with_nutrients(day(0), a, 200, nutrients(energy_kcal=120), name=" Special ")
    row = db.entries_for_day(day(0))[0]
    assert row["nutrients_customized"] and row["name"] == "Special"
    assert row["energy_kcal"] == pytest.approx(240) and row["protein_g"] == 0
    assert db.entry_nutrients(eid)["energy_kcal"] == 120

    db.set_entry_nutrients(eid, nutrients(energy_kcal=130))      # replaces, name back to default
    row = db.entries_for_day(day(0))[0]
    assert row["name"] == "A" and row["energy_kcal"] == pytest.approx(260)

    db.update_entry_grams(eid, 100)
    assert db.entries_for_day(day(0))[0]["energy_kcal"] == pytest.approx(130)
    db.clear_entry_nutrients(eid)
    assert db.entry_nutrients(eid) is None
    assert db.entries_for_day(day(0))[0]["energy_kcal"] == pytest.approx(100)


def test_move_and_copy_carry_the_overrides(db, pantry):
    a, b, _ = pantry
    meal = db.save_meal("Mix", "", [{"food_id": a, "grams": 100}, {"food_id": b, "grams": 100}])
    e_meal = db.add_entry_with_components(day(2), meal, [{"food_id": a, "grams": 70}])
    e_prod = db.add_entry_with_nutrients(day(2), a, 100, nutrients(energy_kcal=111), name="Odd")

    db.move_entry_to_day(e_meal, day(1))
    assert [r["entry_id"] for r in db.entries_for_day(day(2))] == [e_prod]
    assert db.entries_for_day(day(1))[0]["energy_kcal"] == pytest.approx(70)

    c_meal = db.copy_entry_to_day(e_meal, day(0))
    c_prod = db.copy_entry_to_day(e_prod, day(0))
    rows = {r["entry_id"]: r for r in db.entries_for_day(day(0))}
    assert rows[c_meal]["customized"] and rows[c_meal]["energy_kcal"] == pytest.approx(70)
    assert rows[c_prod]["name"] == "Odd" and rows[c_prod]["energy_kcal"] == pytest.approx(111)
    assert len(db.entries_for_day(day(1))) == 1 and len(db.entries_for_day(day(2))) == 1


def test_deleting_an_entry_removes_its_overrides(db, pantry):
    a, b, _ = pantry
    meal = db.save_meal("Mix", "", [{"food_id": a, "grams": 100}])
    e_meal = db.add_entry_with_components(day(0), meal, [{"food_id": b, "grams": 70}])
    e_prod = db.add_entry_with_nutrients(day(0), a, 100, nutrients(energy_kcal=111))
    db.delete_entry(e_meal)
    db.delete_entry(e_prod)
    assert db.entry_components(e_meal) == []
    assert db.entry_nutrients(e_prod) is None
    assert db.consumption_counts(day(1), day(0)) == []


def test_ranges_and_history_helpers(db, pantry):
    a, b, _ = pantry
    assert db.first_log_day() is None
    assert db.logging_streak() == {"current": 0, "logged_today": False, "best": 0}
    db.add_entry(day(5), a, 100)
    db.add_entry(day(4), a, 100)
    db.add_entry(day(4), b, 100)
    db.add_entry(day(1), b, 100)
    db.add_entry(day(1), a, 100, planned=True)
    assert db.first_log_day() == day(5)
    assert db.recent_log_days(day(0), 2) == [day(1), day(4)]
    assert db.recent_log_days(day(2), 5) == [day(4), day(5)]
    assert [(r["day"], r["energy_kcal"]) for r in db.daily_totals_range(day(9), day(0))] == [
        (day(5), pytest.approx(100)), (day(4), pytest.approx(400)), (day(1), pytest.approx(300))]
    # Newest day first; within a day in the order logged (entries logged in the
    # same second have no defined order, so compare those as a set per day).
    rng = db.entries_for_range(day(9), day(0))
    assert [r["day"] for r in rng] == [day(1), day(4), day(4), day(5)]
    assert sorted(r["name"] for r in rng if r["day"] == day(4)) == ["A", "B"]
    assert db.log_summary(day(9), day(0)) == {"entries": 4, "days": 3}
    assert db.logging_streak() == {"current": 1, "logged_today": False, "best": 2}


# --- saved plans -------------------------------------------------------------------
def test_saved_plans_roundtrip_and_delete(db, pantry):
    a, b, _ = pantry
    meal = db.save_meal("Mix", "", [{"food_id": a, "grams": 100}])
    pid = db.save_plan("Plan", [
        {"food_id": a, "grams": 100},
        {"food_id": meal, "grams": 80, "comps": [{"food_id": b, "grams": 80}]},
        {"food_id": b, "grams": 50, "nutrients": nutrients(energy_kcal=10)},
    ], 6.5)
    low = db.save_plan("Low", [], 2.0)
    ungraded = db.save_plan("Ungraded", [], None)
    assert [p["id"] for p in db.saved_plans()] == [pid, low, ungraded]
    plan = db.get_saved_plan(pid)
    assert plan["name"] == "Plan" and plan["grade"] == 6.5 and plan["created_at"]

    items = db.saved_plan_items(pid)
    assert [(i["food_id"], i["grams"], bool(i["customized"]), bool(i["nutrients_customized"]))
            for i in items] == [(a, 100, False, False), (meal, 80, True, False), (b, 50, False, True)]
    assert [(c["food_id"], c["grams"]) for c in db.saved_plan_item_components(items[1]["item_id"])] == [(b, 80)]
    assert db.saved_plan_item_nutrients(items[2]["item_id"])["energy_kcal"] == 10
    assert db.saved_plan_item_nutrients(items[0]["item_id"]) is None
    assert [r["food_id"] for r in db.saved_plan_top_kcal(pid, limit=2)] == [b, a]

    db.delete_saved_plan(pid)
    assert db.get_saved_plan(pid) is None and db.saved_plan_items(pid) == []
    assert db.saved_plan_item_components(items[1]["item_id"]) == []
    assert db.saved_plan_item_nutrients(items[2]["item_id"]) is None


def test_saved_plan_created_at_is_a_utc_timestamp_string(db):
    from datetime import datetime, timezone
    pid = db.save_plan("Now", [], None)
    stamp = datetime.strptime(db.get_saved_plan(pid)["created_at"], "%Y-%m-%d %H:%M:%S")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    assert abs((now - stamp).total_seconds()) < 120


# --- pure helpers --------------------------------------------------------------------
def test_ranking_helpers():
    foods = [
        {"id": 1, "name": "a", "price": 1, "price_grams": 100, "protein_g": 10, "sugar_g": 5},
        {"id": 2, "name": "b", "price": 1, "price_grams": 200, "protein_g": 20, "sugar_g": 0},
        {"id": 3, "name": "c", "price": 0, "price_grams": 0, "protein_g": 0, "sugar_g": 50},
    ]
    priced = [f for f in foods if dbmod.price_per_100g(f) is not None]
    assert [f["id"] for f, _ in dbmod.cheapest_ordered(priced)] == [2, 1]
    assert [f["id"] for f, _ in dbmod.density_ordered(foods, "protein_g")] == [2, 1]
    assert [(f["id"], v) for f, v in dbmod.value_ordered(priced, "protein_g")] == [(2, 40), (1, 10)]
    assert dbmod.rank_of(dbmod.density_ordered(foods, "protein_g"), 1) == (2, 2)
    assert dbmod.rank_of(dbmod.density_ordered(foods, "protein_g"), 3) is None
    mix = dbmod.mix_ordered(foods, {"protein_g": 1, "sugar_g": -1})
    assert [(r["food"]["id"], r["grams"], r["net"]) for r in mix] == [(2, 500, 100), (1, 1000, 50)]
    assert dbmod.mix_ordered(foods, {"sugar_g": -1}) == []


def test_local_image_filename():
    assert dbmod.local_image_filename("http://localhost:8080/food-images/abc.jpg?x=1") == "abc.jpg"
    assert dbmod.local_image_filename("https://example.com/pic.jpg") is None


def test_startup_does_not_wait_for_a_remote_photo(db, reopen, monkeypatch):
    """A food whose photo is still a web address is fetched in the background:
    opening the database returns at once, and the photo arrives later."""
    import threading

    import nutrition.db as dbmod

    food = db.upsert_food({"name": "Web photo", **{k: 1.0 for k in dbmod.NUTRIENT_KEYS}})
    db.db.execute("UPDATE foods SET image_path = ? WHERE id = ?",
                  ("https://example.test/pic.jpg", food))
    release = threading.Event()

    def slow_download(url):
        release.wait(timeout=10)
        return "pic.jpg"

    monkeypatch.setattr(dbmod, "_download_image", slow_download)
    again = reopen()                       # would hang here if it waited
    assert again.get_food(food)["image_path"].startswith("https://")
    release.set()
    for t in threading.enumerate():
        if t.name == "photo-backfill":
            t.join(timeout=10)
    assert again.get_food(food)["image_path"] == "pic.jpg"


def test_recent_foods_puts_what_you_log_lately_first(db):
    from datetime import date, timedelta
    foods = {f["name"]: f["id"] for f in db.foods()}
    day = lambda n: (date.today() - timedelta(days=n)).isoformat()
    db.add_entry(day(40), foods["Banana"], 100)
    db.add_entry(day(40), foods["Banana"], 100)
    db.add_entry(day(1), foods["Oats"], 55)
    db.add_entry(day(3), foods["Oats"], 40)
    db.add_entry(day(2), foods["Chicken breast"], 150, planned=True)   # not eaten
    db.add_entry(day(90), foods["Whole milk"], 200)                    # too long ago
    gone = db.upsert_food({"name": "One-off", "is_custom": 1})
    db.archive_food(gone)
    db.add_entry(day(0), gone, 100)                                    # archived
    recent = db.recent_foods()
    assert [f["name"] for f in recent] == ["Oats", "Banana"]
    assert recent[0]["last_grams"] == 55 and recent[0]["last_day"] == day(1)
    assert recent[0]["recency"] > recent[1]["recency"]
    assert [f["name"] for f in db.recent_foods(limit=1)] == ["Oats"]


def test_a_deleted_entry_can_be_put_back_with_its_overrides(seeded):
    from tests.scenario import day
    db, ids = seeded
    plain = db.add_entry(day(2), ids["chicken"], 120)
    tweaked = db.add_entry_with_components(day(2), ids["meal_wrap"], [
        {"food_id": ids["chicken"], "grams": 80}, {"food_id": ids["lettuce"], "grams": 15}])
    renamed = db.add_entry_with_nutrients(
        day(2), ids["chicken"], 90, {k: 2.0 for k in db.get_food(ids["chicken"])
                                     if k.endswith(("_g", "_mg", "_kcal"))}, "Other chicken")
    before = db.totals_for_day(day(2))
    rows_before = sorted((r["food_id"], r["grams"], r["customized"], r["nutrients_customized"])
                         for r in db.entries_for_day(day(2)))
    for entry in (plain, tweaked, renamed):
        snapshot = db.entry_snapshot(entry)
        db.delete_entry(entry)
        assert db.entry_snapshot(entry) is None
        new_id = db.restore_entry(snapshot)
        assert new_id != entry
    assert db.totals_for_day(day(2)) == pytest.approx(before)
    assert sorted((r["food_id"], r["grams"], r["customized"], r["nutrients_customized"])
                  for r in db.entries_for_day(day(2))) == rows_before
    names = [db.entry_nutrients(r["entry_id"]).get("name")
             for r in db.entries_for_day(day(2)) if r["nutrients_customized"]]
    assert "Other chicken" in names


def test_marking_a_planned_entry_eaten_can_be_undone(db):
    food = next(f["id"] for f in db.foods())
    entry = db.add_entry("2026-01-05", food, 100, planned=True)
    db.mark_entry_actual(entry)
    assert len(db.entries_for_day("2026-01-05")) == 1
    db.mark_entry_planned(entry)
    assert db.entries_for_day("2026-01-05") == []
    assert db.entries_for_day("2026-01-05", include_planned=True)[0]["planned"] == 1


def test_copying_several_entries_to_another_day(seeded):
    from tests.scenario import day
    db, ids = seeded
    a = db.add_entry(day(1), ids["chicken"], 120)
    b = db.add_entry_with_components(day(1), ids["meal_wrap"], [
        {"food_id": ids["chicken"], "grams": 80}, {"food_id": ids["lettuce"], "grams": 15}])
    before_source = db.totals_for_day(day(1))
    target = "2031-03-04"
    new = db.copy_entries_to_day([a, b], target)
    assert len(new) == 2 and not set(new) & {a, b}
    rows = db.entries_for_day(target)
    assert sorted(r["grams"] for r in rows) == [95, 120]
    assert [r["customized"] for r in rows if r["food_id"] == ids["meal_wrap"]] == [1]
    assert db.totals_for_day(day(1)) == pytest.approx(before_source)      # source untouched
    planned = db.copy_entries_to_day([a], "2031-03-05", planned=True)
    assert db.entries_for_day("2031-03-05") == []
    assert db.entries_for_day("2031-03-05", include_planned=True)[0]["entry_id"] == planned[0]
    assert db.copy_entries_to_day([], target) == []


def test_a_day_marked_not_fully_logged_leaves_the_statistics(seeded):
    from tests.scenario import day
    db, ids = seeded
    before = db.daily_totals_range(day(30), day(0))
    target = before[0]["day"]
    assert db.partial_days() == set() and not db.is_day_partial(target)
    db.set_day_partial(target, True)
    assert db.is_day_partial(target) and db.partial_days() == {target}
    after = db.daily_totals_range(day(30), day(0))
    assert [r["day"] for r in after] == [r["day"] for r in before[1:]]
    assert db.daily_totals_range(day(30), day(0), include_partial=True) == before
    assert db.entries_for_day(target)                      # still in the log
    db.set_day_partial(target, False)                      # and back
    assert db.daily_totals_range(day(30), day(0)) == before
    assert db.partial_days() == set()


def test_a_custom_food_is_logged_in_one_go_or_not_at_all(seeded, monkeypatch):
    db, ids = seeded
    data = {"name": "Stroopwafel van de markt", "image_path": "", "serving_grams": 40,
            "is_meal": 0, "is_estimate": 0, "is_custom": 1,
            "energy_kcal": 450, "protein_g": 4, "carbs_g": 68, "fat_g": 18}
    foods_before = len(db.foods(include_archived=True))
    entry_id = db.add_custom_entry("2031-04-01", data, 40)
    row = db.entries_for_day("2031-04-01")[0]
    assert row["entry_id"] == entry_id and row["energy_kcal"] == pytest.approx(180)
    assert "Stroopwafel van de markt" not in [f["name"] for f in db.foods()]   # not in the library
    assert len(db.foods(include_archived=True)) == foods_before + 1

    def boom(*_a, **_k):
        raise RuntimeError("connection lost")
    monkeypatch.setattr(db, "add_entry", boom)
    with pytest.raises(RuntimeError):
        db.add_custom_entry("2031-04-02", {**data, "name": "Half gelukt"}, 40)
    assert len(db.foods(include_archived=True)) == foods_before + 1           # rolled back
    assert db.entries_for_day("2031-04-02") == []


def test_recent_foods_lists_a_product_once_whatever_variation_was_logged(seeded):
    from datetime import date, timedelta
    db, ids = seeded
    today = date.today()
    far = (today + timedelta(days=0)).isoformat()
    for entry in db.entries_for_range((today - timedelta(days=60)).isoformat(), far):
        db.delete_entry(entry["entry_id"])              # start from an empty window
    yesterday = (today - timedelta(days=1)).isoformat()
    db.add_entry((today - timedelta(days=3)).isoformat(), ids["pils"], 330)
    db.add_entry(yesterday, ids["wit"], 250)
    db.add_entry(yesterday, ids["chicken"], 120)
    recent = db.recent_foods()
    beer = [f for f in recent if f["group_id"] == ids["beer"]]
    assert len(beer) == 1                                # one row for the product
    assert beer[0]["id"] == ids["wit"] and beer[0]["last_grams"] == 250
    assert beer[0]["variations_logged"] == 2
    chicken = next(f for f in recent if f["id"] == ids["chicken"])
    assert chicken["variations_logged"] == 1
    assert beer[0]["recency"] > chicken["recency"]       # two logs against one


def test_when_an_entry_was_eaten(seeded, monkeypatch):
    from datetime import date, timedelta
    from nutrition import db as db_module
    db, ids = seeded
    monkeypatch.setattr(db_module, "_clock", lambda: "12:34")
    today = date.today().isoformat()
    other = (date.today() - timedelta(days=400)).isoformat()

    def time_of(entry_id: int, day: str):
        rows = db.entries_for_day(day, include_planned=True)
        return next(r["eaten_at"] for r in rows if r["entry_id"] == entry_id)

    now = db.add_entry(today, ids["chicken"], 100)
    assert time_of(now, today) == "12:34"                    # eaten today: now
    back = db.add_entry(other, ids["chicken"], 100)
    assert time_of(back, other) is None                      # another day: not known
    planned = db.add_entry(today, ids["chicken"], 100, planned=True)
    assert time_of(planned, today) is None                   # not eaten yet
    monkeypatch.setattr(db_module, "_clock", lambda: "18:05")
    db.mark_entry_actual(planned)
    assert time_of(planned, today) == "18:05"                # eaten when ticked off
    db.mark_entry_actual(now)
    assert time_of(now, today) == "12:34"                    # already eaten: untouched

    db.set_entry_time(back, "7:5")
    assert time_of(back, other) == "07:05"
    db.set_entry_time(back, None)
    assert time_of(back, other) is None
    for bad in ("25:00", "noon", "12:60", "12"):
        with pytest.raises(ValueError):
            db.set_entry_time(back, bad)

    # undo of a delete brings the time back; a planned copy has none
    snapshot = db.entry_snapshot(now)
    db.delete_entry(now)
    assert time_of(db.restore_entry(snapshot), today) == "12:34"
    copy = db.copy_entries_to_day([planned], today, planned=True)[0]
    assert time_of(copy, today) is None
    assert {"12:34", "18:05"} <= {r["eaten_at"] for r in db.entries_for_range(today, today)}


def test_an_entry_moved_to_another_day_loses_its_time(seeded):
    from datetime import date, timedelta
    db, ids = seeded
    today = date.today().isoformat()
    yesterday, tomorrow = ((date.today() + timedelta(days=n)).isoformat() for n in (-1, 1))

    def time_of(entry_id: int, day: str):
        rows = db.entries_for_day(day, include_planned=True)
        return next(r["eaten_at"] for r in rows if r["entry_id"] == entry_id)

    for other in (yesterday, tomorrow):
        entry = db.add_entry(today, ids["chicken"], 100)
        assert time_of(entry, today) == "12:00"
        copy = db.copy_entry_to_day(entry, other)
        assert time_of(copy, other) is None
        db.move_entry_to_day(entry, today)                   # it is there already
        assert time_of(entry, today) == "12:00"
        db.move_entry_to_day(entry, other)
        assert time_of(entry, other) is None
        db.move_entry_to_day(entry, today)                   # back: still not known
        assert time_of(entry, today) is None

    # a time he filled in himself on a past day stays when that day is picked again
    db.set_entry_time(copy, "19:30")
    db.move_entry_to_day(copy, tomorrow)
    assert time_of(copy, tomorrow) == "19:30"

    # the chat's "move" goes the same way
    entry = db.add_entry(today, ids["chicken"], 100)
    db.apply_entry_changes([{"entry_id": entry, "action": "move", "day": yesterday}])
    assert time_of(entry, yesterday) is None


def test_several_foods_are_logged_together_or_not_at_all(seeded, monkeypatch):
    db, ids = seeded
    new = db.add_entries("2031-07-01", [(ids["chicken"], 100), (ids["lettuce"], 30)])
    assert len(new) == 2
    assert sorted(r["grams"] for r in db.entries_for_day("2031-07-01")) == [30, 100]
    planned = db.add_entries("2031-07-02", [(ids["chicken"], 50)], planned=True)
    assert db.entries_for_day("2031-07-02") == [] and len(planned) == 1
    with pytest.raises(Exception):
        db.add_entries("2031-07-03", [(ids["chicken"], 100), (999999, 10)])
    if db.db.dialect == "postgresql":            # SQLite does not check the food id
        assert db.entries_for_day("2031-07-03") == []
    assert db.add_entries("2031-07-04", []) == []


def test_a_food_is_found_by_the_barcode_it_was_imported_with(seeded):
    db, ids = seeded
    assert db.food_by_product_id("off", "8710400280507") is None
    assert db.food_by_product_id("off", "") is None
    base = {"name": "Kwark", "brand": "Milbona", "source": "off",
            "product_id": "8710400280507", "serving_grams": 100, "energy_kcal": 55}
    first = db.upsert_food(base)
    second = db.upsert_food({**base, "name": "Kwark (new pack)"})
    found = db.food_by_product_id("off", "8710400280507")
    assert found["id"] == second and "group_name" in found          # the newest
    db.archive_food(second)
    assert db.food_by_product_id("off", "8710400280507")["id"] == first
    assert db.food_by_product_id("ah", "8710400280507") is None      # another source


def test_the_last_amount_of_a_food_is_per_variation_and_ignores_planned(seeded):
    db, ids = seeded
    assert db.last_grams(999999) is None
    db.add_entry("2031-08-01", ids["pils"], 330)
    db.add_entry("2031-08-02", ids["pils"], 250)
    db.add_entry("2031-08-02", ids["pils"], 500)          # later the same day
    db.add_entry("2031-08-03", ids["pils"], 999, planned=True)
    db.add_entry("2031-08-01", ids["wit"], 300)
    assert db.last_grams(ids["pils"]) == 500
    assert db.last_grams(ids["wit"]) == 300               # the other variation keeps its own


@pytest.mark.parametrize("only", [None, "product", "meal", "estimate"])
def test_the_list_without_variations_is_in_the_rows_with_them(seeded, only):
    # One query gives both: the Foods page and the add sheet search
    # variations by their own name and still show each product once.
    from nutrition.foodsearch import listed

    db, ids = seeded
    db.archive_variation(ids["zero"])
    rows = db.foods(only=only, include_variations=True)
    assert [f["id"] for f in listed(rows)] == [f["id"] for f in db.foods(only=only)]
    if only in (None, "product"):
        beer = {f["id"]: f["listed"] for f in rows if f["group_id"] == ids["beer"]}
        assert beer == {ids["pils"]: 1, ids["wit"]: 0}
