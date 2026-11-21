"""Small rules of the Today page that need no browser."""
from __future__ import annotations

from nutrition.pages import today


def test_amounts_that_cannot_be_logged():
    assert today._amount_problem(0) is not None
    assert today._amount_problem(-5) is not None
    assert today._amount_problem(today.MAX_ENTRY_GRAMS + 1) is not None
    assert today._amount_problem(0.5) is None
    assert today._amount_problem(3250) is None        # a whole recipe is fine
    assert today._amount_problem(today.MAX_ENTRY_GRAMS) is None
