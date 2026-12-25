"""A meal with a choice per ingredient: pick the kind when you log it.

A meal's ingredient can have *choices*: other foods that can take its place
("Boulogne" for "fijn volkoren", "pindakaas" or "hagelslag" for "kaas"),
each with its own grams for the whole recipe. One meal "Brood met beleg" then
covers every combination. When it is logged, one option per ingredient is
picked; the recipe's own food is option 0. An ingredient can also be
``multi``: then one *or more* of its options are picked (kaas, tomaat and kip
together, or just kip and tomaat). And an option can bring *extras* that come
along whenever it is picked ("boter" with "hagelslag", not with "kaas").

The slots come from ``NutritionDB.meal_slots``::

    [{"food": <food row>, "grams": float, "label": str, "multi": bool,
      "extras": [{"food": row, "grams": float}],          # with option 0
      "choices": [{"food": row, "grams": float, "extras": [...]}]}]

``picks`` holds, per slot, a list of the picked option indexes (0 = the
recipe's own food): exactly one for an ordinary slot, one or more for a
``multi`` one. ``label`` is what he calls the ingredient and its choices
together ("Brood", "Beleg"; "" without a name), only for showing.

A portion is the same share of the recipe whatever is picked, so picking a
lighter kind makes the portion lighter: two portions of "Brood met beleg" are
two portions with pindakaas too, not the same grams as with kaas.

Pure: no database, no UI.
"""
from __future__ import annotations

from collections.abc import Iterable

from .nutrients import NUTRIENT_KEYS


def options(slot: dict) -> list[dict]:
    """The foods this ingredient can be, the recipe's own first:
    ``[{"food": row, "grams": float, "extras": [...]}, ...]``."""
    return [{"food": slot["food"], "grams": float(slot["grams"]),
             "extras": list(slot.get("extras") or ())},
            *({"food": c["food"], "grams": float(c["grams"]),
               "extras": list(c.get("extras") or ())} for c in slot["choices"])]


def has_choices(slots: list[dict]) -> bool:
    return any(s["choices"] for s in slots)


def recipe_picks(slots: list[dict]) -> list[list[int]]:
    return [[0] for _ in slots]


def chosen(slots: list[dict], picks: list) -> list[list[int]]:
    """Picks as they can be used: each slot's indexes in range, in order,
    once; exactly one for an ordinary slot, at least one for any; option 0
    where nothing usable is left."""
    out = []
    for i, slot in enumerate(slots):
        given = picks[i] if i < len(picks) else [0]
        if isinstance(given, int):
            given = [given]
        n = len(options(slot))
        kept = sorted({p for p in given if isinstance(p, int) and 0 <= p < n})
        if not slot.get("multi"):
            kept = kept[:1]
        out.append(kept or [0])
    return out


def toggle(slots: list[dict], picks: list[list[int]], i: int, j: int) -> bool:
    """Tap option ``j`` of slot ``i``, changing ``picks`` in place. An
    ordinary slot takes ``j`` as its one pick; a ``multi`` slot adds it, or
    takes it off unless it is the last one picked (a slot always has one).
    Returns whether anything changed."""
    current = picks[i]
    if not slots[i].get("multi"):
        if current == [j]:
            return False
        picks[i] = [j]
        return True
    if j in current:
        if len(current) == 1:
            return False
        picks[i] = [p for p in current if p != j]
        return True
    picks[i] = sorted([*current, j])
    return True


def picked(slots: list[dict], picks: list) -> list[dict]:
    """The whole recipe with these picks: ``[{"food": row, "grams": float}]``
    in recipe order, each picked option followed by its extras. A food that
    comes twice (an extra of two options) is one part with both amounts."""
    parts: list[dict] = []
    seen: dict[int, dict] = {}
    for slot, indexes in zip(slots, chosen(slots, picks)):
        opts = options(slot)
        for j in indexes:
            o = opts[j]
            for food, grams in [(o["food"], o["grams"]),
                                *((x["food"], float(x["grams"])) for x in o["extras"])]:
                if food["id"] in seen:
                    seen[food["id"]]["grams"] += grams
                    continue
                part = {"food": food, "grams": grams}
                seen[food["id"]] = part
                parts.append(part)
    return parts


def is_recipe(slots: list[dict], picks: list) -> bool:
    """Whether these picks give exactly the recipe (its own food for each
    ingredient, nothing more): then the meal is logged as it always was,
    without ingredient amounts of its own."""
    return [(p["food"]["id"], round(p["grams"], 1)) for p in picked(slots, picks)] == \
        [(s["food"]["id"], round(float(s["grams"]), 1)) for s in slots]


def batch_grams(slots: list[dict], picks: list) -> float:
    """What the whole recipe weighs with these picks."""
    return sum(o["grams"] for o in picked(slots, picks))


def serving(slots: list[dict], picks: list, recipe_portions: float) -> float:
    """One portion with these picks, in grams (100 for an empty recipe)."""
    total = batch_grams(slots, picks)
    return total / (recipe_portions or 1) if total > 0 else 100.0


def per_100g(slots: list[dict], picks: list) -> dict[str, float]:
    """The meal's nutrients per 100 g with these picks."""
    parts = picked(slots, picks)
    total = sum(o["grams"] for o in parts)
    out = {k: 0.0 for k in NUTRIENT_KEYS}
    if total <= 0:
        return out
    for o in parts:
        for k in NUTRIENT_KEYS:
            out[k] += float(o["food"].get(k) or 0) * o["grams"]
    return {k: v / total for k, v in out.items()}


def components(slots: list[dict], picks: list, grams: float) -> list[dict]:
    """The ingredient amounts to log for ``grams`` of the meal with these
    picks: ``[{"food_id", "grams"}]``, in recipe order, in proportion to the
    picked options' grams (extras included). Grams to 0.1 g, as the log keeps
    them."""
    parts = picked(slots, picks)
    total = sum(o["grams"] for o in parts)
    if total <= 0 or grams <= 0:
        return []
    scale = grams / total
    return [{"food_id": o["food"]["id"], "grams": round(o["grams"] * scale, 1)}
            for o in parts if o["grams"] > 0]


def last_picks(slots: list[dict], eaten: Iterable[int] | None) -> list[list[int]]:
    """The picks of the last time (``eaten``: the foods of the meal's last
    entry, earlier versions counted as the food). An ordinary slot takes the
    first option that was eaten, a ``multi`` slot every one; the recipe's own
    food when none of its options was."""
    eaten = set(eaten or ())
    picks = []
    for slot in slots:
        hits = [i for i, o in enumerate(options(slot)) if o["food"]["id"] in eaten]
        if not slot.get("multi"):
            hits = hits[:1]
        picks.append(hits or [0])
    return picks


def default_choice_grams(ingredient_grams: float, ingredient_serving: float,
                         choice_serving: float) -> float:
    """The grams a new choice (or an extra) starts at in the meal builder: as
    many of its own portions as the ingredient (or the option) has of its
    portions. Two slices of volkoren (2 x 35 g) become two slices of Boulogne
    (2 x 30 g), one slice of kaas one portion of pindakaas. Without portions to
    go by, the same grams."""
    if ingredient_serving and ingredient_serving > 0 and choice_serving and choice_serving > 0:
        return round(ingredient_grams / ingredient_serving * choice_serving, 1)
    return round(float(ingredient_grams), 1)
