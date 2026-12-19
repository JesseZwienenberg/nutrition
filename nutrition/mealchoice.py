"""A meal with a choice per ingredient: pick the kind when you log it.

A meal's ingredient can have *choices*: other foods that can take its place
("wit brood" or "spelt" for "volkoren brood", "pindakaas" or "hagelslag" for
"kaas"), each with its own grams for the whole recipe. One meal "Boterham"
then covers every combination. When it is logged, one option per ingredient
is picked; the recipe's own food is option 0.

The slots come from ``NutritionDB.meal_slots``:
``[{"food": <food row>, "grams": float, "choices": [{"food": row, "grams": float}]}]``.
``picks`` holds an option index per slot (0 = the recipe's own food).

A portion is the same share of the recipe whatever is picked, so picking a
lighter kind makes the portion lighter: two portions of "Boterham" are two
portions with pindakaas too, not the same grams as with kaas.

Pure: no database, no UI.
"""
from __future__ import annotations

from collections.abc import Iterable

from .nutrients import NUTRIENT_KEYS


def options(slot: dict) -> list[dict]:
    """The foods this ingredient can be, the recipe's own first:
    ``[{"food": row, "grams": float}, ...]``."""
    return [{"food": slot["food"], "grams": float(slot["grams"])},
            *({"food": c["food"], "grams": float(c["grams"])} for c in slot["choices"])]


def has_choices(slots: list[dict]) -> bool:
    return any(s["choices"] for s in slots)


def recipe_picks(slots: list[dict]) -> list[int]:
    return [0] * len(slots)


def is_recipe(picks: list[int]) -> bool:
    """Whether every pick is the recipe's own food: then the meal is logged
    as it always was, without ingredient amounts of its own."""
    return not any(picks)


def _clamp(slots: list[dict], picks: list[int]) -> list[int]:
    picks = list(picks) + [0] * (len(slots) - len(picks))
    return [p if 0 <= p < len(options(s)) else 0 for s, p in zip(slots, picks)]


def picked(slots: list[dict], picks: list[int]) -> list[dict]:
    """The whole recipe with these picks: ``[{"food": row, "grams": float}]``."""
    return [options(s)[p] for s, p in zip(slots, _clamp(slots, picks))]


def batch_grams(slots: list[dict], picks: list[int]) -> float:
    """What the whole recipe weighs with these picks."""
    return sum(o["grams"] for o in picked(slots, picks))


def serving(slots: list[dict], picks: list[int], recipe_portions: float) -> float:
    """One portion with these picks, in grams (100 for an empty recipe)."""
    total = batch_grams(slots, picks)
    return total / (recipe_portions or 1) if total > 0 else 100.0


def per_100g(slots: list[dict], picks: list[int]) -> dict[str, float]:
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


def components(slots: list[dict], picks: list[int], grams: float) -> list[dict]:
    """The ingredient amounts to log for ``grams`` of the meal with these
    picks: ``[{"food_id", "grams"}]``, in recipe order, in proportion to the
    picked options' grams. Grams to 0.1 g, as the log keeps them."""
    parts = picked(slots, picks)
    total = sum(o["grams"] for o in parts)
    if total <= 0 or grams <= 0:
        return []
    scale = grams / total
    return [{"food_id": o["food"]["id"], "grams": round(o["grams"] * scale, 1)}
            for o in parts if o["grams"] > 0]


def last_picks(slots: list[dict], eaten: Iterable[int] | None) -> list[int]:
    """The picks of the last time: per slot, the first option whose food was
    among the ingredients of the meal's last entry (``eaten``: food ids,
    earlier versions counted as the food). The recipe's own food when none of
    the options was, or when the meal was last logged as it is."""
    eaten = set(eaten or ())
    picks = []
    for slot in slots:
        ids = [o["food"]["id"] for o in options(slot)]
        picks.append(next((i for i, fid in enumerate(ids) if fid in eaten), 0))
    return picks


def default_choice_grams(ingredient_grams: float, ingredient_serving: float,
                         choice_serving: float) -> float:
    """The grams a new choice starts at in the meal builder: as many of its
    own portions as the ingredient has of its portions. Two slices of
    volkoren (2 x 35 g) become two slices of wit brood (2 x 30 g), one slice of
    kaas one portion of pindakaas. Without portions to go by, the same grams."""
    if ingredient_serving and ingredient_serving > 0 and choice_serving and choice_serving > 0:
        return round(ingredient_grams / ingredient_serving * choice_serving, 1)
    return round(float(ingredient_grams), 1)
