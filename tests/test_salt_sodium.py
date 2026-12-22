"""Salt and sodium are one value (1 g salt = 400 mg sodium), however a food
gets in; the ones that differed before are Jesse's to settle; and migration
0020, which fixed what was already saved."""
from __future__ import annotations

import pytest
from alembic import command
from nicegui import ui
from nicegui.testing import User

from nutrition import importer, nutrients
from nutrition.core import db as core_db
from nutrition.pages import today
from tests.scenario import day


def _pair(row) -> tuple[float, float]:
    return pytest.approx((row["salt_g"], row["sodium_mg"]))


def _raw(db, name: str, salt: float, sodium: float, **more) -> int:
    """A food as it could be saved before: the two not one value."""
    fid = db.upsert_food({"name": name, **more})
    db.db.execute("UPDATE foods SET salt_g = ?, sodium_mg = ? WHERE id = ?",
                  (salt, sodium, fid))
    return fid


def test_what_counts_as_different():
    assert not nutrients.salt_differs(0.19, 74)         # 76, rounded
    assert not nutrients.salt_differs(1.3, 500)         # 520, rounded
    assert nutrients.salt_differs(1, 310)
    assert nutrients.salt_differs(1, 0) and nutrients.salt_differs(0, 100)


def test_a_new_food_gets_both(db):
    for given, expected in (({"salt_g": 1}, (1, 400)), ({"sodium_mg": 100}, (0.25, 100)),
                            ({"salt_g": 1, "sodium_mg": 0}, (1, 400)),
                            ({"salt_g": 1, "sodium_mg": 310}, (1, 400)), ({}, (0, 0))):
        assert _pair(db.get_food(db.upsert_food({"name": "x", **given}))) == expected


def test_in_an_update_the_changed_one_counts(db):
    fid = db.upsert_food({"name": "Kaas", "salt_g": 1})

    def save(**change):
        db.upsert_food({**db.get_food(fid), **change}, fid)
        return _pair(db.get_food(fid))
    assert save(salt_g=2) == (2, 800)
    assert save(sodium_mg=600) == (1.5, 600)
    assert save(sodium_mg=0) == (0, 0)
    assert save(sodium_mg=200) == (0.5, 200)
    assert save(salt_g=0) == (0, 0)


def test_saving_something_else_leaves_a_difference_to_be_settled(db):
    fid = _raw(db, "Kaas", 1, 310)
    db.upsert_food({**db.get_food(fid), "protein_g": 25}, fid)
    assert _pair(db.get_food(fid)) == (1, 310)
    assert [f["id"] for f in db.salt_to_check()] == [fid]


def test_one_entrys_own_values(db):
    fid = db.upsert_food({"name": "Soep", "salt_g": 1})
    entry = db.add_entry_with_nutrients(day(0), fid, 100, {"salt_g": 2, "sodium_mg": 400})
    assert _pair(db.entry_nutrients(entry)) == (2, 800)
    plan = db.save_plan("p", [{"food_id": fid, "grams": 100,
                               "nutrients": {"salt_g": 2, "sodium_mg": 400}}], None)
    item = db.saved_plan_items(plan)[0]["item_id"]
    assert _pair(db.saved_plan_item_nutrients(item)) == (2, 800)


def test_imports_with_only_one_or_a_rounded_one():
    assert _pair(importer._map_off_nutriments({"salt_100g": 1})) == (1, 400)
    assert _pair(importer._map_off_nutriments({"sodium_100g": 0.1})) == (0.25, 100)
    label = importer._whole_label({"energy_kcal": 60, "salt_g": 0.14, "sodium_mg": 0}, None)
    assert _pair(label) == (0.14, 56)


# --- settling the ones that differ ---------------------------------------------------
def test_what_there_is_to_check(db):
    big = _raw(db, "Bouillon", 5, 400)
    small = _raw(db, "Kaas", 1, 310)
    once = _raw(db, "Hapje", 2, 300, is_custom=1)
    db.archive_food(once)
    db.add_entry(day(1), once, 100)
    gone = _raw(db, "Weg", 2, 300)
    db.archive_food(gone)                                 # used nowhere
    _raw(db, "Afgerond", 1.3, 500)
    db.save_meal("Tosti", "", [{"food_id": small, "grams": 50}])
    assert [f["id"] for f in db.salt_to_check()] == [big, once, small]


def test_salt_is_right_on_every_day_and_in_meals(db):
    kaas = _raw(db, "Kaas", 1, 310)
    meal = db.save_meal("Tosti", "", [{"food_id": kaas, "grams": 50}])
    db.add_entry(day(3), kaas, 200)
    db.settle_salt([kaas], "salt_g")
    assert _pair(db.get_food(kaas)) == (1, 400) == _pair(db.get_food(meal))
    assert db.totals_for_day(day(3))["sodium_mg"] == pytest.approx(800)
    assert db.salt_to_check() == []


def test_sodium_is_right_also_in_entries_with_that_salt(db):
    kaas = _raw(db, "Kaas", 1, 310)
    copied = db.add_entry_with_nutrients(day(2), kaas, 100, {"salt_g": 1, "protein_g": 9})
    typed = db.add_entry_with_nutrients(day(2), kaas, 100, {"salt_g": 3})
    db.settle_salt([kaas], "sodium_mg")
    assert _pair(db.get_food(kaas)) == (0.775, 310) == _pair(db.entry_nutrients(copied))
    assert db.entry_nutrients(copied)["protein_g"] == 9
    assert _pair(db.entry_nutrients(typed)) == (3, 1200)
    with pytest.raises(ValueError):
        db.settle_salt([kaas], "protein_g")


async def test_the_list_on_the_foods_page(db, user: User):
    a, b, c = (_raw(db, n, 1, s) for n, s in (("Kaas", 310), ("Worst", 200), ("Soep", 100)))
    await user.open("/library")
    await user.should_see("Salt and sodium differ: 3 foods")
    await user.should_see("Sodium 310 mg (= 0.78 g salt)")
    user.find(marker=f"sodium_mg-right-{a}").click()
    await user.should_see("Salt and sodium differ: 2 foods")
    assert _pair(db.get_food(a)) == (0.775, 310)
    user.find(marker="salt-all").click()
    await user.should_see("Is salt right for all of them?")
    assert _pair(db.get_food(b)) == (1, 200)              # not before he says so
    user.find("Change sodium").click()
    await user.should_not_see(marker="salt-check")
    assert _pair(db.get_food(b)) == (1, 400) == _pair(db.get_food(c))


async def test_no_list_when_nothing_differs(db, user: User):
    await user.open("/library")
    await user.should_not_see(marker="salt-check")


# --- the boxes ----------------------------------------------------------------------
def _box(user, label: str):
    return next(e for e in user.find(kind=ui.input).elements if e.props.get("label") == label)


async def test_the_boxes_follow_each_other(db, user: User):
    kaas = db.upsert_food({"name": "Kaas", "salt_g": 1})
    await user.open(f"/food/{kaas}")
    user.find("Edit").click()
    await user.should_see("Edit product")
    salt, sodium = _box(user, "Salt (g)"), _box(user, "Sodium (mg)")

    def leave(box, text):
        box.value = text
        user.find(box.props["label"]).trigger("blur")
    leave(salt, "2")
    assert sodium.value == "800"
    leave(sodium, "600")
    assert salt.value == "1.5"
    leave(salt, "1,5")                                      # the same number
    assert sodium.value == "600"
    leave(salt, "0")
    assert sodium.value == "0"


async def test_customize_nutrients_takes_sodium_along(user: User):
    got = {}

    @ui.page("/customize")
    def page():
        got["per100"] = {"salt_g": 1.0, "sodium_mg": 400.0}
        got["boxes"] = today._nutrient_override_rows(got["per100"], 50, "", "Kaas")
    await user.open("/customize")
    _name, basis, boxes, abv = got["boxes"]
    boxes["salt_g"].value = "1"                             # per 50 g
    today._sync_nutrient_refs(got["per100"], basis, boxes, abv)
    assert _pair(got["per100"]) == (2, 800)


# --- migration 0020 -----------------------------------------------------------------
def test_the_migration_fixes_what_was_saved_and_can_be_undone(db):
    only_salt = _raw(db, "Zout", 1, 0)
    only_sodium = _raw(db, "Natrium", 0, 100)
    rounded = _raw(db, "Afgerond", 1.3, 500)
    differs = _raw(db, "Kaas", 1, 310)
    meal = db.save_meal("Schotel", "", [{"food_id": only_salt, "grams": 100},
                                        {"food_id": differs, "grams": 100}])
    other = db.save_meal("Kaasblok", "", [{"food_id": differs, "grams": 100}])
    typed = db.add_entry_with_nutrients(day(1), differs, 100, {"energy_kcal": 7})
    emptied = db.add_entry_with_nutrients(day(1), differs, 100, {})
    db.db.execute("UPDATE log_entry_nutrients SET salt_g = 2, sodium_mg = 310 "
                  "WHERE entry_id = ?", (typed,))
    db.db.execute("UPDATE log_entry_nutrients SET salt_g = 0, sodium_mg = 310 "
                  "WHERE entry_id = ?", (emptied,))

    def now() -> dict:
        return {**{i: (f["salt_g"], f["sodium_mg"]) for i in
                   (only_salt, only_sodium, rounded, differs, meal, other)
                   for f in [db.get_food(i)]},
                **{f"e{i}": (n["salt_g"], n["sodium_mg"]) for i in (typed, emptied)
                   for n in [db.entry_nutrients(i)]}}
    before = now()
    others = {f["id"]: f["energy_kcal"] for f in db.foods()}
    cfg = core_db.alembic_config(db.db.engine)
    # 0020 changes no tables, so step back without running anything
    command.stamp(cfg, "0019")
    command.upgrade(cfg, "0020")
    after = now()
    expected = {only_salt: (1, 400), only_sodium: (0.25, 100), rounded: (1.3, 520),
                differs: (1, 310), meal: (1, 355), other: (1, 310),
                f"e{typed}": (2, 800), f"e{emptied}": (0, 0)}
    for key, pair in expected.items():
        assert after[key] == pytest.approx(pair), key
    assert {f["id"]: f["energy_kcal"] for f in db.foods()} == others
    assert db.entry_nutrients(typed)["energy_kcal"] == 7
    assert [f["id"] for f in db.salt_to_check()] == [differs]

    command.downgrade(cfg, "0019")
    for key, pair in now().items():
        assert pair == pytest.approx(before[key]), key
    command.upgrade(cfg, "0020")
    assert all(now()[k] == pytest.approx(after[k]) for k in after)
