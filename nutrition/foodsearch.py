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


def rank(foods: list[dict], term: str | None, limit: int | None = None,
         boost: dict[int, float] | None = None) -> tuple[list[dict], int]:
    """``(best matches, number of matches)`` for what was typed.

    Every word typed must occur in the food's name (its product name, for a
    variation). Best first: names that start with the text, then names with a
    word starting with it, then the rest; within each group foods with a higher
    ``boost`` (how recently and often you log them, by food id) come first, and
    otherwise the order ``foods`` came in is kept. An empty ``term`` matches
    everything, in the original order."""
    words = normalize(term).split()
    if not words:
        return (foods if limit is None else foods[:limit]), len(foods)
    text = " ".join(words)
    boost = boost or {}
    scored = []
    for position, food in enumerate(foods):
        name = _name(food)
        if not all(w in name for w in words):
            continue
        if name.startswith(text):
            group = 0
        elif any(part.startswith(words[0]) for part in name.replace("(", " ").split()):
            group = 1
        else:
            group = 2
        scored.append((group, -boost.get(food["id"], 0.0), position, food))
    scored.sort(key=lambda t: t[:3])
    matches = [t[3] for t in scored]
    return (matches if limit is None else matches[:limit]), len(matches)
