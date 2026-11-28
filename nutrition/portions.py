"""Grams and portions of a food, kept in step without rounding surprises.

An entry stores grams (rounded to 0.1 g). A portion is ``serving`` grams,
which need not be a round number (a pack of 250 g with 30 biscuits is
8.33 g each). Working out the portions back from the rounded grams then
gives 2.01 or 4.99 where 2 or 5 was meant. Two rules avoid that:

- going from grams to portions, a count that is a whole number of quarter
  portions wins when it gives the same grams (``portions_of``);
- the + and − buttons count in portions, and the grams follow (``step``).

Pure.
"""
from __future__ import annotations

QUARTERS = 4          # the portions field steps by a quarter


def grams_of(portions: float, serving: float) -> float:
    """The grams of a number of portions, as they are stored."""
    return round(max(0.0, portions) * serving, 1)


def portions_of(grams: float, serving: float) -> float:
    """How many portions ``grams`` is, to two decimals; a whole number of
    quarter portions when that comes to the same grams."""
    if not serving or serving <= 0:
        return 0.0
    exact = grams / serving
    quarter = round(exact * QUARTERS) / QUARTERS
    if abs(grams_of(quarter, serving) - round(grams, 1)) < 0.05:
        return quarter
    return round(exact, 2)


def step(grams: float, serving: float, by: int) -> tuple[float, float]:
    """One portion more (``by`` = 1) or less (-1): ``(portions, grams)``.
    From 2 portions it goes to 3 and 1, never 3.01; from 1.5 to 2.5."""
    portions = max(0.0, round(portions_of(grams, serving) + by, 2))
    return portions, grams_of(portions, serving)
