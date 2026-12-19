"""Grams and portions of a food, kept in step without rounding surprises.

An entry stores grams (rounded to 0.1 g). A portion is ``serving`` grams,
which need not be a round number (a pack of 250 g with 30 biscuits is
8.33 g each). Working out the portions back from the rounded grams then
gives 2.01 or 4.99 where 2 or 5 was meant. Two rules avoid that:

- going from grams to portions, a count that is a whole number of quarter
  portions wins when it gives the same grams (``portions_of``);
- the + and − buttons count in portions, and the grams follow (``step``).

The ×⅓, ×½, ×2 and ×3 buttons multiply the amount that is there (``times``);
1× sets one portion (Jesse, 19 December).

Pure.
"""
from __future__ import annotations

QUARTERS = 4          # the portions field steps by a quarter
SHARES = 24           # ``times`` recognises halves, thirds, quarters, sixths, eighths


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


def times(grams: float, serving: float, factor: float) -> tuple[float, float]:
    """The amount multiplied by ``factor``: ``(portions, grams)``. 4 portions
    × 3 is 12. Multiplying the rounded grams would drift (100 g × ⅓ is 33.3,
    × 3 again 99.9), so when the grams are a whole number of 24ths of a
    portion, that count is multiplied and the grams follow from it."""
    grams = max(0.0, grams)
    if serving and serving > 0:
        share = round(grams / serving * SHARES) / SHARES
        if abs(grams_of(share, serving) - round(grams, 1)) < 0.05:
            portions = share * factor
            return round(portions, 2), grams_of(portions, serving)
    new = round(grams * factor, 1)
    return portions_of(new, serving), new
