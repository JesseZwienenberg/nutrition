"""A food that is not in the library yet, filled in by Claude from the add sheet.

Search, nothing found, "Let Claude fill it in": the name he typed, a few
words about it if he likes ("from the snack bar", "homemade, with beef"), and
a photo if he has one. One request to the estimator (``estimates.refine``:
Balanced, or Best when the chat is on Best; Fast was too far off), with the
same checks as the chat's estimates: impossible values and calories that do
not go with the macros go back once to be corrected. Besides the values it
gives a usual portion and an emoji for the food's tile, so a food needs no
photo; a photo he took is used instead.

Nothing is saved by ``fill_in``. The sheet shows the values and only his tap
writes, through ``add``: into the library (an estimate, like any other) or
just this once. The cost counts toward the assistant's monthly budget, as
``estimates`` in ``chat.usage``. No UI in here, and no network in the tests:
``fill_in`` takes the client as an argument.
"""
from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass

from . import chat, chat_actions, estimates, labels
from .db import NutritionDB

MAX_DESCRIPTION = 300


@dataclass
class Filled:
    """``values``: the food as the food form takes it (``check_food``'s
    proposal: every nutrient per 100 g, name, the usual portion as
    ``serving_grams`` / ``serving_label``) plus ``icon``, marked as an
    estimate; None with ``error`` saying why not."""
    values: dict | None = None
    error: str = ""
    model: str = ""
    cost: float = 0.0


def available() -> bool:
    """Can Claude fill in a food here: is there a key?"""
    return chat.available()


async def fill_in(db: NutritionDB, name: str, description: str = "",
                  photo: bytes | None = None, client=None) -> Filled:
    """Have Claude estimate the food called ``name``. ``photo``: the file as
    uploaded, of the food or the dish. Never raises: what goes wrong comes
    back in ``Filled.error``."""
    name = (name or "").strip()[:chat_actions.MAX_NAME]
    description = (description or "").strip()[:MAX_DESCRIPTION]
    if not name:
        return Filled(error="Give the food a name first.")
    if client is None and not available():
        return Filled(error="Filling in a food needs the Claude API key "
                            "(ANTHROPIC_API_KEY), like the assistant.")
    spent = chat.usage(db)
    if spent["cost"] >= chat.budget():
        return Filled(error=f"This month's budget for Claude is used up "
                            f"(${spent['cost']:.2f} of ${chat.budget():.2f}).")
    pictures = []
    if photo:
        try:
            image, mime = await asyncio.to_thread(labels.prepare, photo)
        except ValueError as problem:
            return Filled(error=str(problem))
        pictures = [{"mime": mime, "data": base64.b64encode(image).decode("ascii")}]

    client = client or await asyncio.to_thread(chat._client)
    model = chat.estimate_model(chat.model(db))
    made = await estimates.refine(
        db, [{"name": name, "description": description, "grams": None}],
        model=model, client=client,
        question="He is adding this food to his log and has no label for it.",
        photos=pictures)
    dollars = chat.cost(model, made.tokens_in, made.tokens_out)
    if made.tokens_in or made.tokens_out:
        chat._add_usage(db, made.tokens_in, made.tokens_out, dollars, what="estimates")
    if made.values is None:
        return Filled(error=f"Claude could not estimate it ({made.error}). Try "
                            "again, or say a little more about what it is.",
                      model=model, cost=dollars)
    values = {**made.values[0], "name": name, "is_estimate": 1, "verified": 0,
              "standalone": 1, "source": "manual"}
    return Filled(values=values, model=model, cost=dollars)


def add(db: NutritionDB, values: dict, grams: float, day: str, *, keep: bool,
        planned: bool = False, image_path: str = "") -> tuple[int | None, int]:
    """Log a filled-in food, as he tapped: ``keep`` puts it in his library
    first (an estimate, kept out of leaderboards and Plan a day like any
    other), otherwise it is logged just this once. ``image_path``: the photo
    he took for it, if any (see ``library._save_upload``). Returns (the new
    library food's id or None, the entry's id)."""
    food = {**values, "image_path": image_path}
    if keep:
        return db.add_food_and_entry(food, day, grams, planned=planned)
    once = chat_actions.once({**food, "serving_grams": grams})
    return None, db.add_entries(day, [(once, grams)], planned=planned)[0]
