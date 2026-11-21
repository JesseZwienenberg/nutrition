"""Rankings over a period against the period before (nutrition/movers.py)."""
from __future__ import annotations

import pytest

from nutrition import movers


def test_places_gained_lost_new_and_dropped():
    before = {1: 100, 2: 80, 3: 60, 4: 5}
    now = {1: 50, 2: 90, 5: 70, 3: 0, 4: 6}
    top, dropped = movers.ranking(now, before, limit=3)
    assert [(m.food_id, m.rank, m.previous_rank, m.climbed) for m in top] == [
        (2, 1, 2, 1), (5, 2, None, None), (1, 3, 1, -2)]
    assert top[0].share == pytest.approx(90 / 216)
    assert top[1].previous_amount == 0
    assert [(m.food_id, m.rank, m.previous_rank) for m in dropped] == [(3, 0, 3)]
    assert dropped[0].previous_amount == 60 and dropped[0].amount == 0


def test_ties_and_empty_periods():
    top, dropped = movers.ranking({7: 10, 3: 10}, {}, limit=10)
    assert [m.food_id for m in top] == [3, 7]             # equal amounts: by id
    assert all(m.previous_rank is None for m in top) and dropped == []
    top, dropped = movers.ranking({}, {1: 5})
    assert top == [] and [(m.food_id, m.rank) for m in dropped] == [(1, 0)]
    assert movers.ranking({}, {}) == ([], [])


def test_variations_of_one_product_count_together():
    foods = {4: {"group_id": 9}, 7: {"group_id": 9}, 5: {"group_id": None}, 6: {}}
    assert movers.by_product({7: 10, 4: 5, 5: 3, 6: 2, 99: 1}, foods) == {
        4: 15, 5: 3, 6: 2, 99: 1}
    # the same id in both periods, whichever variation was eaten
    assert movers.by_product({7: 1}, foods) == {4: 1}
    assert movers.by_product({}, foods) == {}
