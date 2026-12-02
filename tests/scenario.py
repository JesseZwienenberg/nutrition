"""One realistic little history, used by the snapshot and page tests.

Days are relative to today (``day(3)`` = three days ago) because several
queries look back from today.
"""
from __future__ import annotations

from datetime import date, timedelta

from nutrition.nutrients import NUTRIENT_KEYS


def day(n: int) -> str:
    return (date.today() - timedelta(days=n)).isoformat()


def nutrients(**kw) -> dict:
    return {k: float(kw.get(k, 0)) for k in NUTRIENT_KEYS}


def build(db) -> dict:
    """Fill ``db`` and return the ids the tests refer to."""
    ids: dict = {}
    examples = {f["name"]: f["id"] for f in db.foods()}
    ids["chicken"] = examples["Chicken breast"]
    ids["oats"] = examples["Oats"]
    ids["milk"] = examples["Whole milk"]
    ids["banana"] = examples["Banana"]
    ids["yoghurt"] = examples["Greek yoghurt"]

    # Prices on some products, not all.
    for key, price, grams in (("chicken", 6.0, 600), ("oats", 1.2, 500), ("milk", 1.1, 1000)):
        f = db.get_food(ids[key])
        db.upsert_food({**f, "price": price, "price_grams": grams}, ids[key])

    ids["wrap"] = db.upsert_food({
        "name": "tortilla Wrap", "brand": "Bakker", "source": "off", "product_id": "8712345",
        "serving_grams": 60, "serving_label": "wrap", "verified": 1,
        "price": 1.5, "price_grams": 360,
        **nutrients(energy_kcal=300, protein_g=8, carbs_g=50, sugar_g=3, fat_g=7,
                    saturated_g=3, fiber_g=2.5, sodium_mg=500, salt_g=1.25)})
    ids["lettuce"] = db.upsert_food({
        "name": "Lettuce", "serving_grams": 30, "standalone": 0,
        **nutrients(energy_kcal=15, protein_g=1.4, carbs_g=2.9, sugar_g=0.8, fat_g=0.2,
                    fiber_g=1.3, sodium_mg=28, salt_g=0.07)})
    db.set_standalone(ids["lettuce"], False)

    # A product with variations.
    ids["pils"] = db.upsert_food({
        "name": "Pils", "serving_grams": 330, "serving_label": "bottle",
        "price": 0.9, "price_grams": 330,
        **nutrients(energy_kcal=43, carbs_g=3.5, alcohol_g=3.9)})
    ids["beer"] = db.create_product("Bier", ids["pils"])
    ids["wit"] = db.add_variation(ids["beer"], {
        "name": "Inedit (Wit)", "serving_grams": 330, "serving_label": "bottle",
        **nutrients(energy_kcal=45, carbs_g=4, alcohol_g=3.8)})
    ids["zero"] = db.add_variation(ids["beer"], {
        "name": "0.0", "serving_grams": 330,
        **nutrients(energy_kcal=20, carbs_g=4.5, sugar_g=1.2, alcohol_g=0.03)})

    # Meals: one fully priced, one with an unpriced ingredient, 2 portions.
    ids["meal_wrap"] = db.save_meal(
        "Chicken wrap", "", [{"food_id": ids["chicken"], "grams": 150},
                             {"food_id": ids["wrap"], "grams": 60},
                             {"food_id": ids["lettuce"], "grams": 30}])
    ids["meal_porridge"] = db.save_meal(
        "banana Porridge", "", [{"food_id": ids["oats"], "grams": 80},
                                {"food_id": ids["milk"], "grams": 400},
                                {"food_id": ids["banana"], "grams": 120}],
        serving_label="bowl", portions=2)

    ids["estimate"] = db.upsert_food({
        "name": "Restaurant pasta", "serving_grams": 400, "is_estimate": 1,
        **nutrients(energy_kcal=160, protein_g=6, carbs_g=22, fat_g=5, saturated_g=2,
                    sodium_mg=300, salt_g=0.75)})
    ids["custom"] = db.upsert_food({
        "name": "Birthday cake", "serving_grams": 100, "is_custom": 1,
        **nutrients(energy_kcal=350, carbs_g=45, sugar_g=30, fat_g=17)})
    db.archive_food(ids["custom"])
    ids["archived"] = db.upsert_food({
        "name": "Old crackers", **nutrients(energy_kcal=400, carbs_g=70)})
    db.archive_food(ids["archived"])

    # The log: a gap at day(5), two entries of one food on day(2), today too.
    e: dict = {}
    e["d8_porridge"] = db.add_entry(day(8), ids["meal_porridge"], 300)
    e["d8_chicken"] = db.add_entry(day(8), ids["chicken"], 150)
    e["d7_wrap"] = db.add_entry(day(7), ids["meal_wrap"], 240)
    e["d7_pils"] = db.add_entry(day(7), ids["pils"], 660)
    e["d6_yoghurt"] = db.add_entry(day(6), ids["yoghurt"], 150)
    e["d6_estimate"] = db.add_entry(day(6), ids["estimate"], 400)
    e["d4_wrap_custom"] = db.add_entry_with_components(
        day(4), ids["meal_wrap"], [{"food_id": ids["chicken"], "grams": 200},
                                   {"food_id": ids["wrap"], "grams": 60}])
    e["d4_wit"] = db.add_entry_with_nutrients(
        day(4), ids["wit"], 330, nutrients(energy_kcal=50, carbs_g=4.2, alcohol_g=4.3),
        name="Hoegaarden")
    e["d3_oats"] = db.add_entry(day(3), ids["oats"], 40)
    e["d3_zero"] = db.add_entry(day(3), ids["zero"], 330)
    e["d3_cake"] = db.add_entry(day(3), ids["custom"], 120)
    e["d2_banana_a"] = db.add_entry(day(2), ids["banana"], 120)
    e["d2_banana_b"] = db.add_entry(day(2), ids["banana"], 100)
    e["d2_porridge"] = db.add_entry(day(2), ids["meal_porridge"], 300)
    e["d1_chicken"] = db.add_entry(day(1), ids["chicken"], 180)
    e["d1_milk"] = db.add_entry(day(1), ids["milk"], 250)
    e["d1_planned"] = db.add_entry(day(1), ids["yoghurt"], 150, planned=True)
    e["d0_oats"] = db.add_entry(day(0), ids["oats"], 60)
    e["d0_planned_meal"] = db.add_entry_with_components(
        day(0), ids["meal_wrap"], [{"food_id": ids["chicken"], "grams": 100},
                                   {"food_id": ids["lettuce"], "grams": 50}], planned=True)
    ids["entries"] = e

    # A meal whose ingredient changed after it was saved and that was never
    # worked out again: "stale". Editing a product used to leave its meals
    # like that; now they are recalculated with it, but a database can still
    # hold such meals (and the golden snapshot was made with this one).
    db.db.execute("UPDATE foods SET energy_kcal = 16 WHERE id = ?", (ids["lettuce"],))
    db.db.execute("UPDATE foods SET stale = 1 WHERE id = ?", (ids["meal_wrap"],))

    db.set_goal("fiber_g", unhealthy_low=12, healthy_low=22, ideal=32, healthy_high=45,
                unhealthy_high=65, enabled=True)
    db.set_goal("sugar_g", unhealthy_low=0, healthy_low=0, ideal=20, healthy_high=40,
                unhealthy_high=60, enabled=False)

    ids["plan_a"] = db.save_plan("Lean day", [
        {"food_id": ids["chicken"], "grams": 200},
        {"food_id": ids["meal_wrap"], "grams": 210,
         "comps": [{"food_id": ids["chicken"], "grams": 150},
                   {"food_id": ids["wrap"], "grams": 60}]},
        {"food_id": ids["oats"], "grams": 50,
         "nutrients": nutrients(energy_kcal=370, protein_g=12, carbs_g=60)},
    ], 7.5)
    ids["plan_b"] = db.save_plan("Ungraded", [{"food_id": ids["banana"], "grams": 120}], None)
    ids["plan_c"] = db.save_plan("Top day", [{"food_id": ids["yoghurt"], "grams": 300}], 9.1)
    return ids
