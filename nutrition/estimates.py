"""Estimating the nutrients of a food that is not in the library.

The chat's own model names such a food, describes it and judges the amount;
the values per 100 g come from here, from one more request to a more capable
model (Balanced; Best when the chat itself runs on Best), with the photo when
the question had one. The Fast model's own guesses were too far off to log.

The answer comes through the ``estimates`` tool and goes through the same
checks as any new food (``chat_actions.check_food``), plus one more: the
energy has to go with the macros. What fails goes back once to be corrected.
Nothing is saved here, and there is no network in the tests: ``refine``
takes the client as an argument.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from . import chat_actions
from .db import NutritionDB, clean_icon

MAX_TOKENS = 4000          # it thinks first, and that counts here too
TRIES = 2
MAX_PORTION_G = 2000.0     # a usual portion above this is not believed

ESTIMATES = {
    "name": "estimates",
    "description": "Your estimate per 100 g for every food, by its number.",
    "input_schema": {
        "type": "object",
        "properties": {
            "foods": {
                "type": "array",
                "items": {"type": "object",
                          "properties": {
                              "number": {"type": "integer"},
                              "per_100g": chat_actions.PER_100G,
                              "portion_g": {"type": "number",
                                            "description": "One usual portion as "
                                                           "eaten, in grams."},
                              "portion_name": {"type": "string",
                                               "description": "What that portion is "
                                                              "called, in his language: "
                                                              "portie, bord, stuk…"},
                              "uncertainty_pct": {
                                  "type": "number",
                                  "description": "How far off your energy per 100 g "
                                                 "may reasonably be, in percent: about "
                                                 "10 for a standard product, 20 for a "
                                                 "common dish, 35 for a restaurant "
                                                 "dish of unknown recipe."},
                              "emoji": {"type": "string",
                                        "description": "One emoji that shows the "
                                                       "food, for its tile."}},
                          "required": ["number", "per_100g"]}}},
        "required": ["foods"]},
}

SYSTEM = """You estimate nutrients for Jesse's food log, for foods that are not \
in his food library: a restaurant dish, a snack-bar meal, something homemade. \
For each food you get a number, its name, a description, and how much he ate; \
sometimes the photo it was seen on, and what he asked.

Give typical values per 100 g of the food as eaten: prepared, cooked, with its \
sauce. For a Dutch dish (kapsalon, frikandel speciaal, stamppot) take the way \
it is usually made in the Netherlands. Use what the photo shows: the share of \
fries, meat, cheese, sauce, and how much oil is visible.

- Energy in kcal, and it must go with the rest: 4 kcal per g of protein and of \
carbs, 9 per g of fat, 2 per g of fibre, 7 per g of alcohol.
- Sugar is part of the carbs, saturated fat part of the fat. Salt in grams.
- Restaurant and snack-bar food usually holds more fat and salt than the same \
dish made at home.
- For each food also give portion_g and portion_name: one usual portion as \
eaten (a portion of kapsalon from a snack bar, one apple, a plate of \
stamppot), and one emoji that shows it (🍎, 🍕, 🥗); when no emoji fits, \
the closest kind of food (🍲 for a stew).
- For each food also give uncertainty_pct: how far off your energy figure \
may reasonably be. Be honest: a dish whose recipe you cannot know is wide.
- Call the estimates tool once, with every food."""


@dataclass
class Estimate:
    """``values``: one ``check_food`` proposal per food, in the order asked;
    None with ``error`` when no good estimate came back."""
    values: list[dict] | None = None
    error: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    notes: list[str] = field(default_factory=list)


def _message(foods: list[dict], question: str, photo: dict | None) -> dict:
    lines = [{"number": n, "name": f["name"], "description": f.get("description", ""),
              "grams_eaten": f.get("grams")} for n, f in enumerate(foods, 1)]
    text = ("Foods to estimate:\n" + json.dumps(lines, ensure_ascii=False)
            + (f"\n\nWhat he asked: {question}" if question else ""))
    content: list[dict] = []
    if photo:
        content.append({"type": "image", "source": {"type": "base64",
                                                    "media_type": photo["mime"],
                                                    "data": photo["data"]}})
    content.append({"type": "text", "text": text})
    return {"role": "user", "content": content}


def _check(db: NutritionDB, foods: list[dict], arguments: dict) -> tuple[list | None, str]:
    given = {}
    for line in arguments.get("foods") or []:
        try:
            given[int(line["number"])] = line
        except (KeyError, TypeError, ValueError):
            return None, "every food needs its number and per_100g"
    values = []
    for n, food in enumerate(foods, 1):
        line = given.get(n) or {}
        if not isinstance(line.get("per_100g"), dict):
            return None, f"food {n} ({food['name']}) is missing"
        result = chat_actions.check_food(
            db, {"name": food["name"], "estimate": True, "per_100g": line["per_100g"],
                 **_portion(line)}, for_form=True)
        if "error" in result:
            return None, f"food {n} ({food['name']}): {result['error']}"
        mismatch = chat_actions.energy_mismatch(result["proposal"])
        if mismatch:
            return None, f"food {n} ({food['name']}): {mismatch}"
        values.append({**result["proposal"], "icon": clean_icon(line.get("emoji")),
                       "portion_given": bool(_portion(line)),
                       "uncertainty_pct": _uncertainty(line.get("uncertainty_pct"))})
    return values, ""


def _uncertainty(value) -> float | None:
    """The estimator's own margin on the energy, in percent, when it is a
    believable one (5 to 60); anything else is left out."""
    try:
        pct = float(value)
    except (TypeError, ValueError):
        return None
    return round(pct) if 5 <= pct <= 60 else None


def _portion(line: dict) -> dict:
    """The usual portion the estimate gave, when it is a sensible one: as
    ``serving_grams`` and ``serving_label``. Anything odd is left out (the
    food then gets the usual 100 g), never a reason to send it back."""
    try:
        grams = float(line.get("portion_g") or 0)
    except (TypeError, ValueError):
        return {}
    if not 0 < grams <= MAX_PORTION_G:
        return {}
    return {"serving_grams": round(grams, 1),
            "serving_label": str(line.get("portion_name") or "").strip()[:40]}


async def refine(db: NutritionDB, foods: list[dict], *, model: str, client,
                 question: str = "", photo: dict | None = None) -> Estimate:
    """Estimate ``foods`` (``[{"name", "description", "grams"}, ...]``) with
    ``model``. Never raises: what goes wrong comes back in ``error``."""
    out = Estimate()
    messages = [_message(foods, question, photo)]
    try:
        for attempt in range(TRIES):
            response = await client.messages.create(
                model=model, max_tokens=MAX_TOKENS, system=SYSTEM,
                tools=[ESTIMATES], messages=messages)
            out.tokens_in += getattr(response.usage, "input_tokens", 0) or 0
            out.tokens_out += getattr(response.usage, "output_tokens", 0) or 0
            calls = [b for b in response.content if getattr(b, "type", "") == "tool_use"
                     and getattr(b, "name", "") == ESTIMATES["name"]]
            if not calls:
                out.error = ("it ran out of room" if response.stop_reason == "max_tokens"
                             else "it gave no estimate")
                return out
            values, problem = _check(db, foods, dict(calls[0].input or {}))
            if values is not None:
                out.values, out.error = values, ""
                return out
            out.error = problem
            if attempt + 1 < TRIES:              # once: say what is wrong
                messages.append({"role": "assistant", "content": response.content})
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": calls[0].id, "is_error": True,
                     "content": f"{problem}. Correct it and call estimates again, "
                                "with every food."}]})
    except Exception as problem:     # network, key, limit: say it
        out.error = f"{type(problem).__name__}: {str(problem)[:200]}"
    return out
