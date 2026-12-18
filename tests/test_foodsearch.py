"""Typing to find a food (nutrition/foodsearch.py)."""
from __future__ import annotations

from nutrition.db import display_name
from nutrition.foodsearch import listed, normalize, rank


def _foods(*names):
    return [{"id": i, "name": n, "group_name": None} for i, n in enumerate(names, 1)]


def test_accents_and_case_do_not_matter():
    assert normalize("Proteïne-REEP") == "proteine-reep"
    found, total = rank(_foods("Proteïnereep", "Banaan"), "proteine")
    assert [f["name"] for f in found] == ["Proteïnereep"] and total == 1


def test_names_that_start_with_the_text_come_first():
    foods = _foods("Magere kwark", "Kwark bowl", "Volle kwark (Franse)")
    found, _ = rank(foods, "kwa")
    assert [f["name"] for f in found] == ["Kwark bowl", "Magere kwark", "Volle kwark (Franse)"]


def test_every_word_must_match_and_the_limit_reports_the_total():
    foods = _foods("Brood volkoren", "Brood wit", "Volkoren wraps", "Kaas")
    found, total = rank(foods, "brood volk")
    assert [f["name"] for f in found] == ["Brood volkoren"] and total == 1
    found, total = rank(foods, "o", limit=2)
    assert len(found) == 2 and total == 3


def test_what_you_log_often_wins_a_tie():
    foods = _foods("Kaas jong", "Kaas oud")
    found, _ = rank(foods, "kaas", boost={2: 3.0})
    assert [f["name"] for f in found] == ["Kaas oud", "Kaas jong"]


def test_a_variation_is_found_by_its_product_name():
    foods = [{"id": 1, "name": "Pilsener", "group_name": "Bier"}]
    assert rank(foods, "bier")[1] == 1
    assert rank(foods, "")[0] == foods


# --- variations found by their own name ------------------------------------
def _library():
    """The rows of foods(include_variations=True): Candy bar (default Mars,
    Snickers, Twix), Chocoladereep (default Milka) and a food of its own."""
    rows = [
        {"id": 1, "name": "Mars", "group_id": 10, "group_name": "Candy bar", "listed": 1},
        {"id": 2, "name": "Snickers", "group_id": 10, "group_name": "Candy bar", "listed": 0},
        {"id": 3, "name": "Twix", "group_id": 10, "group_name": "Candy bar", "listed": 0},
        {"id": 4, "name": "Milka", "group_id": 20, "group_name": "Chocoladereep", "listed": 1},
        {"id": 5, "name": "Snickers ijs", "group_id": None, "group_name": None, "listed": 1},
    ]
    return listed(rows), rows


def test_listed_is_the_list_without_variations():
    foods, rows = _library()
    assert [f["id"] for f in foods] == [1, 4, 5]


def test_a_variation_is_found_by_its_own_name_as_itself():
    foods, rows = _library()
    assert rank(foods, "twix")[1] == 0                  # without variations: nothing
    found, total = rank(foods, "twix", variations=rows)
    assert total == 1 and found[0]["id"] == 3 and found[0]["variation_hit"]
    assert display_name(found[0]) == "Candy bar - Twix"
    assert "variation_hit" not in rows[2]               # a copy is marked


def test_the_default_variation_too():
    foods, rows = _library()
    found, _ = rank(foods, "milka", variations=rows)
    assert [f["id"] for f in found] == [4] and found[0]["variation_hit"]


def test_a_product_found_by_its_name_stays_one_tile():
    foods, rows = _library()
    found, total = rank(foods, "candy", variations=rows)
    assert total == 1 and found[0]["id"] == 1 and not found[0].get("variation_hit")
    assert display_name(found[0]) == "Candy bar"


def test_words_can_come_from_the_product_and_the_variation():
    foods, rows = _library()
    found, _ = rank(foods, "bar snick", variations=rows)
    assert [f["id"] for f in found] == [2]


def test_a_variation_whose_name_starts_with_it_ranks_with_names_that_do():
    foods, rows = _library()
    found, _ = rank(foods, "snickers", variations=rows)
    # both start with "snickers"; the order of the list breaks the tie
    assert [f["id"] for f in found] == [2, 5]
    found, _ = rank(foods, "snickers", variations=rows, boost={5: 1.0})
    assert [f["id"] for f in found] == [5, 2]


def test_only_variations_of_products_in_the_list_count():
    foods, rows = _library()
    meals_only = [f for f in foods if f["id"] == 5]     # say, another filter
    found, _ = rank(meals_only, "twix", variations=rows)
    assert found == []
