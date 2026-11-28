"""Grams and portions in step (nutrition/portions.py)."""
from __future__ import annotations

import pytest

from nutrition import portions


@pytest.mark.parametrize("serving", [8.33, 12.46, 10.0, 33.3, 150.0, 7.0, 0.9, 62.5])
def test_stepping_by_a_portion_gives_whole_portions(serving):
    grams = float(serving)                                  # the sheet starts at one
    assert portions.portions_of(grams, serving) == 1.0
    for expected in (2.0, 3.0, 4.0, 5.0, 6.0):
        count, grams = portions.step(grams, serving, +1)
        assert count == expected, (serving, count)          # never 2.01
        assert grams == round(expected * serving, 1)
    for expected in (5.0, 4.0, 3.0, 2.0, 1.0, 0.0, 0.0):
        count, grams = portions.step(grams, serving, -1)
        assert count == expected and grams >= 0


def test_what_was_stored_reads_back_as_the_portions_it_was():
    # 5 speculaas of 8.33 g are stored as 41.6 g (41.65 rounded); 41.6 / 8.33 = 4.99
    assert portions.grams_of(5, 8.33) == 41.6
    assert portions.portions_of(41.6, 8.33) == 5.0
    assert portions.portions_of(portions.grams_of(2.5, 12.46), 12.46) == 2.5
    assert portions.portions_of(portions.grams_of(0.75, 33.3), 33.3) == 0.75
    for n in range(1, 13):
        assert portions.portions_of(portions.grams_of(n, 8.33), 8.33) == n


def test_grams_that_are_not_a_round_number_of_portions_stay_as_typed():
    assert portions.portions_of(250, 150) == 1.67           # typed in grams
    assert portions.portions_of(100, 30) == 3.33
    assert portions.step(250, 150, +1) == (2.67, 400.5)
    assert portions.portions_of(40, 0) == 0.0 and portions.portions_of(0, 25) == 0.0
    assert portions.step(10, 25, -1) == (0.0, 0.0)          # never below nothing
