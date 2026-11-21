"""Rankings that move: who supplied the most of a nutrient in a period, and
how that compares with the period before. Pure."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Mover:
    food_id: int
    amount: float
    share: float                    # of the period's total, 0..1
    rank: int                       # 1 = most
    previous_rank: int | None       # None: not eaten in the period before
    previous_amount: float

    @property
    def climbed(self) -> int | None:
        """Places gained (+) or lost (-); None for a newcomer."""
        return None if self.previous_rank is None else self.previous_rank - self.rank


def _ranked(amounts: dict[int, float]) -> list[tuple[int, float]]:
    """Most first; equal amounts by id, so the order never depends on the
    database."""
    return sorted(((fid, a) for fid, a in amounts.items() if a > 0),
                  key=lambda item: (-item[1], item[0]))


def by_product(amounts: dict[int, float], foods: dict[int, dict]) -> dict[int, float]:
    """Add the variations of one product together (two kinds of the same
    cookie are one row). ``foods`` maps a food id to its row (``group_id``);
    the product is filed under the lowest food id of its group in ``foods``,
    so two periods merged with the same ``foods`` use the same id."""
    lowest: dict[int, int] = {}
    for fid, food in foods.items():
        group = food.get("group_id")
        if group is not None:
            lowest[group] = min(fid, lowest.get(group, fid))
    out: dict[int, float] = {}
    for fid, amount in amounts.items():
        group = (foods.get(fid) or {}).get("group_id")
        key = lowest[group] if group is not None else fid
        out[key] = out.get(key, 0.0) + (amount or 0.0)
    return out


def ranking(now: dict[int, float], before: dict[int, float],
            limit: int = 10) -> tuple[list[Mover], list[Mover]]:
    """``(top, dropped)``: the ``limit`` biggest contributors now, each with
    its place in the period before; and the foods that were in the earlier top
    ``limit`` and no longer are (their ``rank`` is the current one, 0 when
    not eaten at all now), biggest earlier amount first."""
    current, earlier = _ranked(now), _ranked(before)
    total = sum(a for _, a in current)
    place_before = {fid: i + 1 for i, (fid, _) in enumerate(earlier)}
    place_now = {fid: i + 1 for i, (fid, _) in enumerate(current)}
    top = [Mover(fid, amount, amount / total if total else 0.0, i + 1,
                 place_before.get(fid), before.get(fid, 0.0) or 0.0)
           for i, (fid, amount) in enumerate(current[:limit])]
    shown = {m.food_id for m in top}
    dropped = [Mover(fid, now.get(fid, 0.0) or 0.0,
                     (now.get(fid, 0.0) or 0.0) / total if total else 0.0,
                     place_now.get(fid, 0), place_before[fid], amount)
               for fid, amount in earlier[:limit] if fid not in shown]
    return top, dropped
