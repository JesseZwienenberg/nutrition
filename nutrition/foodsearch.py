"""Finding a food by typing: pure functions, no database and no UI.

The pickers used to build a tile for every food in the library and rebuild
all of them on each keystroke. They now ask ``rank`` for the best few matches.
"""
from __future__ import annotations

import unicodedata


def normalize(text: str | None) -> str:
    """Lower case without accents, so "proteine" finds "Proteïne"."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _name(food: dict) -> str:
    return normalize(food.get("group_name") or food.get("name"))


def listed(rows: list[dict]) -> list[dict]:
    """Of ``NutritionDB.foods(include_variations=True)``, the rows the list
    without variations has: standalone foods and each product's default
    variation. So one query gives both the list and its variations."""
    return [r for r in rows if r.get("listed")]


def _group(name: str, text: str, words: list[str]) -> int:
    """0: the name starts with the text; 1: a word of it starts with the
    first word typed; 2: the rest."""
    if name.startswith(text):
        return 0
    if any(part.startswith(words[0]) for part in name.replace("(", " ").split()):
        return 1
    return 2


def rank(foods: list[dict], term: str | None, limit: int | None = None,
         boost: dict[int, float] | None = None,
         variations: list[dict] | None = None) -> tuple[list[dict], int]:
    """``(best matches, number of matches)`` for what was typed.

    Every word typed must occur in the food's name (its product name, for a
    variation). Best first: names that start with the text, then names with a
    word starting with it, then the rest; within each group foods with a higher
    ``boost`` (how recently and often you log them, by food id) come first, and
    otherwise the order ``foods`` came in is kept. An empty ``term`` matches
    everything, in the original order.

    ``variations``: every variation of the products in ``foods`` (rows of
    ``foods(include_variations=True)``; other rows are skipped). A product
    whose own name doesn't have every word is then also looked for by its
    variations, each as "product name + variation name": "snickers" finds the
    variation Snickers of Candy bar. Such a variation comes back as itself,
    a copy marked ``variation_hit`` (shown as "Candy bar - Snickers", picked
    without asking which variation), in its product's place in the order. A
    product found by its own name stays one match, as without ``variations``."""
    words = normalize(term).split()
    if not words:
        return (foods if limit is None else foods[:limit]), len(foods)
    text = " ".join(words)
    boost = boost or {}
    scored = []
    place: dict[int, int] = {}      # product -> its position in ``foods``
    found: set[int] = set()         # products found by their own name
    for position, food in enumerate(foods):
        group_id = food.get("group_id")
        if group_id:
            place.setdefault(group_id, position)
        name = _name(food)
        if not all(w in name for w in words):
            continue
        if group_id:
            found.add(group_id)
        scored.append((_group(name, text, words), -boost.get(food["id"], 0.0),
                       (position, 0), food))
    for nth, food in enumerate(variations or [], 1):
        group_id = food.get("group_id")
        if group_id not in place or group_id in found:
            continue
        own = normalize(food.get("name"))
        label = f"{_name(food)} {own}"
        if not all(w in label for w in words):
            continue
        scored.append((min(_group(label, text, words), _group(own, text, words)),
                       -boost.get(food["id"], 0.0), (place[group_id], nth),
                       {**food, "variation_hit": True}))
    scored.sort(key=lambda t: t[:3])
    matches = [t[3] for t in scored]
    return (matches if limit is None else matches[:limit]), len(matches)
