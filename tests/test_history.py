"""Changing a food or a meal: every day (a mistake fixed), or from today on,
with the days before keeping what they had (review F5)."""
from __future__ import annotations

import pytest
from nicegui import ui

from nutrition import db as dbmod
from nutrition.nutrients import NUTRIENT_KEYS
from tests.scenario import day, nutrients

TODAY = 0


@pytest.fixture()
def kitchen(db):
    """Chicken (priced) and bread, a wrap made of both, logged on three days:
    on its own, as a wrap with its saved recipe, and as a wrap with amounts
    typed for that one entry."""
    chicken = db.upsert_food({"name": "Kip", "price": 5, "price_grams": 500,
                              **nutrients(energy_kcal=100, protein_g=20, fat_g=2)})
    bread = db.upsert_food({"name": "Wrap bread", "price": 1, "price_grams": 100,
                            **nutrients(energy_kcal=300, carbs_g=50, protein_g=8)})
    wrap = db.save_meal("Wrap", "", [{"food_id": chicken, "grams": 150},
                                     {"food_id": bread, "grams": 60}])
    e = {
        "d2_kip": db.add_entry(day(2), chicken, 200),
        "d1_kip": db.add_entry(day(1), chicken, 100),
        "d1_wrap": db.add_entry(day(1), wrap, 210),
        "d1_own": db.add_entry_with_components(
            day(1), wrap, [{"food_id": chicken, "grams": 100},
                           {"food_id": bread, "grams": 60}]),
        "d0_kip": db.add_entry(day(TODAY), chicken, 150),
        "d0_wrap": db.add_entry(day(TODAY), wrap, 210),
    }
    return {"chicken": chicken, "bread": bread, "wrap": wrap, "entries": e}


def _past(db, days=(2, 1)) -> dict:
    """Everything a day before today shows, to compare before and after."""
    start, end = day(max(days)), day(min(days))
    return {
        "totals": {n: db.totals_for_day(day(n)) for n in days},
        "range": db.daily_totals_range(start, end),
        "cost": [{**d, "unpriced_foods": sorted(d["unpriced_foods"])}
                 for d in db.daily_cost_range(start, end)],
        "breakdown": db.product_nutrient_breakdowns(start, end, NUTRIENT_KEYS),
        "product_cost": db.product_cost_breakdown(start, end),
        "entries": {n: [(r["entry_id"], r["base_id"], r["name"],
                         *(round(r[k], 6) for k in NUTRIENT_KEYS))
                        for r in db.entries_for_day(day(n))] for n in days},
        "expanded": [(x["food"]["id"], x["food"]["name"], x["day"], round(x["grams"], 6),
                      x["meal"] and x["meal"]["id"], round(x["per100"]["energy_kcal"], 6))
                     for x in db.expanded_entries(start, end)],
    }


def _versions(db) -> list[dict]:
    return db.db.query("SELECT id, name, version_of, archived FROM foods "
                       "WHERE version_of IS NOT NULL ORDER BY id")


def _edit(db, food_id, from_day=None, **values):
    db.upsert_food({**db.get_food(food_id), **values}, food_id, from_day=from_day)


# --- fixing a mistake: every day --------------------------------------------------
def test_fixing_a_mistake_changes_every_day_and_its_meals_at_once(db, kitchen):
    k = kitchen
    before = db.totals_for_day(day(1))
    _edit(db, k["chicken"], energy_kcal=150)
    after = db.totals_for_day(day(1))
    # 100 g on its own + 150 g in the saved wrap + 100 g in the typed wrap
    assert after["energy_kcal"] - before["energy_kcal"] == pytest.approx(50 * 3.5)
    assert _versions(db) == []
    # The wrap's own values follow straight away, so the day total and the
    # breakdown per product agree (review F5: they used to differ).
    breakdown = db.product_nutrient_breakdowns(day(1), day(1), ["energy_kcal"])["energy_kcal"]
    assert sum(breakdown.values()) == pytest.approx(after["energy_kcal"])


# --- a change from today -----------------------------------------------------------
def test_a_change_from_today_keeps_every_earlier_day_as_it_was(db, kitchen):
    k = kitchen
    before = _past(db)
    today_before = db.totals_for_day(day(TODAY))
    _edit(db, k["chicken"], from_day=day(TODAY), energy_kcal=150, protein_g=30, price=6)

    assert _past(db) == before
    today = db.totals_for_day(day(TODAY))
    # 150 g on its own and 150 g in the wrap, at 50 kcal more per 100 g
    assert today["energy_kcal"] - today_before["energy_kcal"] == pytest.approx(50 * 3)
    kip = db.get_food(k["chicken"])
    assert (kip["energy_kcal"], kip["price"], kip["archived"]) == (150, 6, 0)


def test_a_change_from_today_leaves_one_food_in_the_library(db, kitchen):
    k = kitchen
    _edit(db, k["chicken"], from_day=day(TODAY), energy_kcal=150)
    names = [f["name"] for f in db.foods(include_variations=True)]
    assert names.count("Kip") == 1 and names.count("Wrap") == 1
    old_kip, old_wrap = _versions(db)
    assert (old_kip["name"], old_kip["version_of"], old_kip["archived"]) == ("Kip", k["chicken"], 1)
    assert (old_wrap["name"], old_wrap["version_of"], old_wrap["archived"]) == ("Wrap", k["wrap"], 1)
    assert db.get_food(old_kip["id"])["energy_kcal"] == 100
    # the old wrap's recipe is made with the old chicken
    assert [(c["food_id"], c["grams"]) for c in db.meal_components(old_wrap["id"])] == [
        (old_kip["id"], 150), (k["bread"], 60)]
    # the new values are counted from today: earlier days use the old ones now
    assert db.earlier_days(k["chicken"], day(TODAY)) == 0


def test_per_food_numbers_count_the_earlier_version_with_the_food(db, kitchen):
    k = kitchen
    start, end = day(2), day(TODAY)
    stats = db.food_log_stats(k["chicken"])
    grams = db.food_consumption_grams(k["chicken"], start, end)
    counts = db.consumption_counts(start, end)
    popular = [(f["id"], f["log_count"]) for f in db.popular_foods(limit=5)]
    recent = [(f["id"], f["variations_logged"]) for f in db.recent_foods()]
    by_day = db.food_grams_by_day([k["chicken"]], start, end)
    cost = db.product_cost_breakdown(start, day(1))
    _edit(db, k["chicken"], from_day=day(TODAY), energy_kcal=150, price=6)

    assert db.food_log_stats(k["chicken"]) == stats
    assert db.food_consumption_grams(k["chicken"], start, end) == pytest.approx(grams)
    assert db.consumption_counts(start, end) == counts
    assert [(f["id"], f["log_count"]) for f in db.popular_foods(limit=5)] == popular
    assert [(f["id"], f["variations_logged"]) for f in db.recent_foods()] == recent
    assert db.food_grams_by_day([k["chicken"]], start, end) == pytest.approx(by_day)
    assert db.product_cost_breakdown(start, day(1)) == pytest.approx(cost)
    breakdown = db.product_nutrient_breakdowns(start, end, ["protein_g"])["protein_g"]
    assert set(breakdown) == {k["chicken"], k["bread"]}


def test_last_grams_and_evening_foods_include_the_earlier_version(db, kitchen):
    k = kitchen
    db.delete_entry(k["entries"]["d0_kip"])
    db.delete_entry(k["entries"]["d0_wrap"])
    db.db.execute("UPDATE log_entries SET eaten_at = '19:00'")
    _edit(db, k["chicken"], from_day=day(TODAY), energy_kcal=150)
    assert db.last_grams(k["chicken"]) == 100                # yesterday, on its own
    evening = db.evening_foods(day(3), day(TODAY))
    assert sorted((f["id"], f["times"]) for f in evening) == sorted(
        [(k["chicken"], 2), (k["wrap"], 2)])


def test_a_meal_with_its_own_amounts_keeps_them_and_the_old_values(db, kitchen):
    k = kitchen
    own = k["entries"]["d1_own"]
    kcal = next(r for r in db.entries_for_day(day(1)) if r["entry_id"] == own)["energy_kcal"]
    _edit(db, k["chicken"], from_day=day(TODAY), energy_kcal=150)
    row = next(r for r in db.entries_for_day(day(1)) if r["entry_id"] == own)
    assert row["base_id"] == k["wrap"] and row["customized"] == 1   # the wrap as it was
    assert row["energy_kcal"] == pytest.approx(kcal)
    assert [c["grams"] for c in db.entry_components(own)] == [100, 60]
    old_kip = next(v for v in _versions(db) if v["name"] == "Kip")
    assert [c["food_id"] for c in db.entry_components(own)] == [old_kip["id"], k["bread"]]


def test_a_meal_typed_without_the_food_keeps_its_own_ingredients(db, kitchen):
    """A wrap logged without chicken that day: the day keeps the wrap as it was
    (its recipe has chicken, and its price is the wrap's), and the amounts typed
    for it stay as they were."""
    k = kitchen
    entry = db.add_entry_with_components(day(3), k["wrap"],
                                         [{"food_id": k["bread"], "grams": 60}])
    _edit(db, k["chicken"], from_day=day(TODAY), energy_kcal=150)
    row = db.entries_for_day(day(3))[0]
    assert row["entry_id"] == entry and row["base_id"] == k["wrap"]
    assert [c["food_id"] for c in db.entry_components(entry)] == [k["bread"]]


def test_a_recipe_change_from_today_keeps_the_old_recipe_on_earlier_days(db, kitchen):
    k = kitchen
    before = _past(db)
    new_recipe = [{"food_id": k["chicken"], "grams": 100}, {"food_id": k["bread"], "grams": 120}]
    db.save_meal("Wrap", "", new_recipe, k["wrap"], from_day=day(TODAY))

    assert _past(db) == before
    old_wrap, = _versions(db)
    assert old_wrap["version_of"] == k["wrap"]
    assert [(c["food_id"], c["grams"]) for c in db.meal_components(old_wrap["id"])] == [
        (k["chicken"], 150), (k["bread"], 60)]
    # today's wrap is the new recipe: 100 g chicken + 120 g bread per 220 g
    wrap = db.get_food(k["wrap"])
    assert wrap["energy_kcal"] == pytest.approx((100 + 360) / 220 * 100)
    assert [(c["food_id"], c["grams"]) for c in db.meal_components(k["wrap"])] == [
        (k["chicken"], 100), (k["bread"], 120)]


def test_saving_a_meal_without_changing_its_recipe_makes_no_version(db, kitchen):
    k = kitchen
    same = [{"food_id": k["bread"], "grams": 60}, {"food_id": k["chicken"], "grams": 150}]
    db.save_meal("Chicken wrap", "", same, k["wrap"], from_day=day(TODAY))
    assert _versions(db) == []
    assert db.get_food(k["wrap"])["name"] == "Chicken wrap"


def test_nothing_is_copied_when_no_earlier_day_has_the_food(db):
    fid = db.upsert_food({"name": "New", **nutrients(energy_kcal=100)})
    db.add_entry(day(TODAY), fid, 100)
    _edit(db, fid, from_day=day(TODAY), energy_kcal=120)
    assert _versions(db) == []
    assert db.totals_for_day(day(TODAY))["energy_kcal"] == pytest.approx(120)


def test_only_a_change_in_values_makes_a_version(db, kitchen):
    k = kitchen
    _edit(db, k["chicken"], from_day=day(TODAY), name="Kipfilet", serving_grams=125)
    assert _versions(db) == []
    assert db.entries_for_day(day(2))[0]["name"] == "Kipfilet"


def test_two_changes_each_keep_their_own_days(db, kitchen):
    k = kitchen
    _edit(db, k["chicken"], from_day=day(1), energy_kcal=150)
    _edit(db, k["chicken"], from_day=day(TODAY), energy_kcal=200)
    kip = {n: next(r for r in db.entries_for_day(day(n)) if r["base_id"] == k["chicken"])
           for n in (2, 1, TODAY)}
    assert kip[2]["energy_kcal"] == pytest.approx(200)          # 200 g at 100 kcal
    assert kip[1]["energy_kcal"] == pytest.approx(150)          # 100 g at 150 kcal
    assert kip[TODAY]["energy_kcal"] == pytest.approx(300)      # 150 g at 200 kcal
    assert [v["version_of"] for v in _versions(db) if v["name"] == "Kip"] == [
        k["chicken"], k["chicken"]]
    assert db.food_log_stats(k["chicken"])["total"] == 3


def test_a_later_fix_still_reaches_every_day(db, kitchen):
    """A recipe change keeps the earlier days' recipe, but fixing a mistake in
    an ingredient afterwards is a fix for those days too."""
    k = kitchen
    db.save_meal("Wrap", "", [{"food_id": k["chicken"], "grams": 100}], k["wrap"],
                 from_day=day(TODAY))
    before = db.totals_for_day(day(1))["energy_kcal"]
    _edit(db, k["chicken"], energy_kcal=150)
    # 100 g on its own + 150 g in the old wrap + 100 g in the typed wrap
    assert db.totals_for_day(day(1))["energy_kcal"] - before == pytest.approx(50 * 3.5)


def test_copying_an_earlier_entry_logs_the_food_as_it_is_now(db, kitchen):
    k = kitchen
    _edit(db, k["chicken"], from_day=day(TODAY), energy_kcal=150)
    e = k["entries"]
    new_ids = db.copy_entries_to_day([e["d1_kip"], e["d1_wrap"], e["d1_own"]], day(TODAY))
    rows = {r["entry_id"]: r for r in db.entries_for_day(day(TODAY))}
    assert [rows[i]["food_id"] for i in new_ids] == [k["chicken"], k["wrap"], k["wrap"]]
    assert [c["food_id"] for c in db.entry_components(new_ids[2])] == [k["chicken"], k["bread"]]
    assert rows[new_ids[0]]["energy_kcal"] == pytest.approx(150)


# --- asking first -------------------------------------------------------------------
def test_earlier_days_counts_the_days_a_change_would_reach(db, kitchen):
    k = kitchen
    assert db.earlier_days(k["chicken"], day(TODAY)) == 2       # on its own and in wraps
    assert db.earlier_days(k["bread"], day(TODAY)) == 1         # only in wraps
    assert db.earlier_days(k["wrap"], day(TODAY)) == 1
    assert db.earlier_days(k["chicken"], day(1)) == 1
    # a wrap typed with something else: the wrap's recipe still has chicken
    other = db.upsert_food({"name": "Other", **nutrients(energy_kcal=10)})
    db.add_entry_with_components(day(5), k["wrap"], [{"food_id": other, "grams": 10}])
    assert db.earlier_days(k["chicken"], day(TODAY)) == 3
    assert db.earlier_days(other, day(TODAY)) == 1
    db.add_entry(day(6), db.save_meal("Plain", "", [{"food_id": other, "grams": 5}]), 5)
    assert db.earlier_days(k["chicken"], day(TODAY)) == 3
    assert db.earlier_days(other, day(TODAY)) == 2


def test_values_differ_ignores_the_rounding_of_the_form():
    food = {**nutrients(energy_kcal=123.456789, protein_g=8), "price": 2.5, "price_grams": 500}
    assert not dbmod.values_differ(food, {**food, "energy_kcal": 123.457})
    assert not dbmod.values_differ(food, {**food, "name": "Other"})
    assert dbmod.values_differ(food, {**food, "protein_g": 8.1})
    assert dbmod.values_differ(food, {**food, "price": 2.75})
    assert dbmod.values_differ({**food, "fiber_g": 0}, {**food, "fiber_g": 0.5})


def test_recipe_differs_looks_at_ingredients_and_amounts_only():
    a = [{"food_id": 1, "grams": 100, "name": "x"}, {"food_id": 2, "grams": 50}]
    assert not dbmod.recipe_differs(a, list(reversed(a)))
    assert dbmod.recipe_differs(a, a[:1])
    assert dbmod.recipe_differs(a, [a[0], {"food_id": 2, "grams": 60}])
    assert dbmod.recipe_differs(a, [a[0], {"food_id": 3, "grams": 50}])


# --- the pages ------------------------------------------------------------------------
def _set(user, label: str, value: str) -> None:
    box = next(e for e in user.find(kind=ui.input).elements if e.props.get("label") == label)
    box.value = value


async def test_editing_a_logged_food_asks_and_can_keep_earlier_days(seeded, user):
    db, ids = seeded
    chicken = ids["chicken"]
    before = db.totals_for_day(day(1))
    await user.open(f"/food/{chicken}")
    user.find("Edit").click()
    await user.should_see("Edit product")
    _set(user, "Calories (kcal)", "250")
    user.find(marker="food-save").click()
    await user.should_see("Change earlier days too?")
    user.find(marker="change-from-today").click()
    await user.should_see("Saved")
    assert db.get_food(chicken)["energy_kcal"] == 250
    assert db.totals_for_day(day(1)) == before


async def test_editing_a_logged_food_can_fix_every_day(seeded, user):
    db, ids = seeded
    chicken = ids["chicken"]
    before = db.totals_for_day(day(1))["energy_kcal"]
    await user.open(f"/food/{chicken}")
    user.find("Edit").click()
    await user.should_see("Edit product")
    _set(user, "Calories (kcal)", "250")
    user.find(marker="food-save").click()
    await user.should_see("Change earlier days too?")
    user.find(marker="change-every-day").click()
    await user.should_see("Saved")
    assert db.totals_for_day(day(1))["energy_kcal"] > before
    assert _versions(db) == []


async def test_saving_an_untouched_food_does_not_ask(seeded, user):
    db, ids = seeded
    await user.open(f'/food/{ids["chicken"]}')
    user.find("Edit").click()
    await user.should_see("Edit product")
    user.find(marker="food-save").click()
    await user.should_see("Saved")
    await user.should_not_see("Change earlier days too?")


async def test_changing_a_logged_meal_can_keep_the_old_recipe_for_earlier_days(seeded, user):
    db, ids = seeded
    wrap = ids["meal_wrap"]
    before = {n: db.totals_for_day(day(n)) for n in range(1, 9)}
    await user.open(f"/food/{wrap}")
    user.find("Edit").click()
    await user.should_see("Edit meal")
    chicken = next(e for e in user.find(kind=ui.number).elements
                   if e.props.get("suffix") == "g" and e.value == 150)
    chicken.value = 200
    user.find(marker="meal-save").click()
    await user.should_see("Change earlier days too?")
    user.find(marker="change-from-today").click()
    await user.should_see("Meal saved")
    assert [c["grams"] for c in db.meal_components(wrap)] == [200, 60, 30]
    assert {n: db.totals_for_day(day(n)) for n in range(1, 9)} == before


async def test_the_page_of_an_earlier_version_shows_the_food(seeded, user):
    db, ids = seeded
    _edit(db, ids["chicken"], from_day=day(TODAY), energy_kcal=250)
    old = next(v for v in _versions(db) if v["version_of"] == ids["chicken"])
    await user.open(f'/food/{old["id"]}')
    await user.should_see("Chicken breast")
    await user.should_see("Edit")
