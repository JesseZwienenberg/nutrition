"""Typing to find a food (nutrition/foodsearch.py)."""
from __future__ import annotations

from nutrition.foodsearch import normalize, rank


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
