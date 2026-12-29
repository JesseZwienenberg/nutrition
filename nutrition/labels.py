"""Reading a food label from a photo, for the food form.

One request to Claude with the photo: it answers through the same
``propose_food`` tool the chat uses (``chat_actions.py``), and the values go
through the same checks. Nothing is saved here: the form is filled in and you
check it before you press Save. The photo itself is not kept.

Which model reads it is a choice in Settings ("label_model", Fast by
default). The cost counts toward the assistant's monthly budget, as
``labels`` in ``chat.usage``. No UI in here (the button is in
``pages/library.py``), and no network in the tests: ``read`` takes the
client as an argument.
"""
from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
from uuid import uuid4

from . import chat, chat_actions, settings, storage
from .core import config
from .db import NutritionDB

MAX_SIDE = 1568            # px: larger photos are scaled down to this by the API anyway
TARGET_BYTES = 1_500_000   # keep the small print sharp; well under the API's 10 MB
MAX_TOKENS = 4000          # the models think first, and that counts here too
TRIES = 2                  # values that fail the checks go back once, to be corrected
IMAGE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
THUMB_SIDE = 320           # px: the small copy of a chat photo for the screen
THUMB_BYTES = 30_000

SYSTEM = """You read the nutrition table on a photo of a food package and fill \
in the food with the propose_food tool. The photos are mostly of Dutch or \
other EU packaging. Call propose_food exactly once.

- Use the column per 100 g (or per 100 ml). EU labels always have one. Only \
if there is none, convert the per-portion values to per 100 g with the \
portion size printed on the label.
- Energy in kcal. Labels show kJ and kcal side by side ("1046 kJ / 250 kcal"); \
take the kcal number, never the kJ one.
- Dutch words: energie = energy, vetten = fat, waarvan verzadigde (vetzuren) = \
saturated fat, koolhydraten = carbs, waarvan suikers = sugar, \
voedingsvezel / vezels = fibre, eiwitten = protein, zout = salt. "Waarvan" \
lines are part of the line above them.
- A comma is the decimal sign: 4,5 means 4.5. A value written as "<0,5 g" \
or "sporen" (traces) is 0.
- For a drink with alcohol, alcohol_g is the ABV (% vol) times 0.789.
- Leave out any value you cannot read clearly. Never guess a number: a \
missing value is filled in by hand, a wrong one may not be noticed.
- name and brand: as printed on the package, if the photo shows them, the \
brand not in the name; otherwise leave them out. serving_grams and serving_label: the portion the \
label names ("per portie van 30 g"), if any.
- Set estimate to false: these are label values.
- If the photo shows no nutrition table, or it is too blurred to read, do \
not call the tool; say in one short sentence what is wrong."""

INSTRUCTION = "Fill in this food from its label."


@dataclass
class Reading:
    """What came out of one photo. ``values`` is ``check_food``'s proposal
    (every nutrient per 100 g, plus name, brand and the portion when the
    label gave them), or None with ``error`` saying why not."""
    values: dict | None = None
    error: str = ""
    missing: list[str] = field(default_factory=list)   # nutrients not on the label
    serving_given: bool = False                         # the label named a portion
    model: str = ""
    cost: float = 0.0


def model(db: NutritionDB) -> str:
    """The model that reads labels: the choice in Settings."""
    return chat.MODELS.get(settings.get(db, "label_model"), chat.DEFAULT_MODEL)


def prepare(data: bytes) -> tuple[bytes, str]:
    """The photo as it is sent: turned upright and scaled down to
    ``MAX_SIDE``. Raises ValueError for a file that is no image the API takes."""
    image, mime = storage.shrink(data, max_side=MAX_SIDE, target_bytes=TARGET_BYTES)
    if mime not in IMAGE_TYPES:
        raise ValueError("That file is not a photo the app can read. Take a "
                         "photo with the camera, or choose a JPEG or PNG.")
    return image, mime


def for_chat(data: bytes) -> dict:
    """A photo for the chat: ``{"mime", "data"}`` as it is sent (``prepare``,
    base64), and ``thumb``, a small copy as a data URI for the screen. The
    panel sends its photos to the browser again at every redraw, so there it
    uses the small one. Raises ValueError as ``prepare`` does."""
    image, mime = prepare(data)
    small, kind = storage.shrink(image, max_side=THUMB_SIDE, target_bytes=THUMB_BYTES)
    return {"mime": mime, "data": base64.b64encode(image).decode("ascii"),
            "thumb": f"data:{kind};base64,{base64.b64encode(small).decode('ascii')}"}


def as_upload(photo: dict) -> str:
    """A photo sent in the chat (``{"mime", "data"}``, as ``for_chat`` made
    it) written to the photo folder like an upload in the food form, so its
    name can become a food's ``image_path``: ``upsert_food`` then keeps it
    (``storage.photos.adopt``)."""
    ext = {"image/png": ".png", "image/webp": ".webp",
           "image/gif": ".gif"}.get(photo.get("mime", ""), ".jpg")
    name = f"{uuid4().hex}{ext}"
    config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    (config.IMAGES_DIR / name).write_bytes(base64.b64decode(photo["data"]))
    return name


def _calls(response) -> list:
    return [b for b in response.content if getattr(b, "type", "") == "tool_use"
            and getattr(b, "name", "") == chat_actions.PROPOSE_FOOD["name"]]


def _said(response) -> str:
    return "".join(b.text for b in response.content
                   if getattr(b, "type", "") == "text").strip()


async def read(db: NutritionDB, data: bytes, client=None) -> Reading:
    """Read the label on the photo ``data`` (the file as uploaded). Never
    raises: what goes wrong comes back in ``Reading.error``."""
    if client is None and not chat.available():
        return Reading(error="Reading a label needs the Claude API key "
                             "(ANTHROPIC_API_KEY), like the assistant.")
    spent = chat.usage(db)
    if spent["cost"] >= chat.budget():
        return Reading(error=f"This month's budget for Claude is used up "
                             f"(${spent['cost']:.2f} of ${chat.budget():.2f}).")
    try:
        image, mime = await asyncio.to_thread(prepare, data)
    except ValueError as problem:
        return Reading(error=str(problem))

    client = client or await asyncio.to_thread(chat._client)
    name = model(db)
    messages = [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": mime,
                                     "data": base64.b64encode(image).decode("ascii")}},
        {"type": "text", "text": INSTRUCTION}]}]
    tokens_in = tokens_out = 0
    reading = Reading(model=name)
    try:
        for attempt in range(TRIES):
            response = await client.messages.create(
                model=name, max_tokens=MAX_TOKENS, system=SYSTEM,
                tools=[chat_actions.PROPOSE_FOOD], messages=messages)
            tokens_in += getattr(response.usage, "input_tokens", 0) or 0
            tokens_out += getattr(response.usage, "output_tokens", 0) or 0
            calls = _calls(response)
            if not calls:
                reading.error = (
                    "Claude ran out of room before it answered. Try again."
                    if response.stop_reason == "max_tokens" else
                    _said(response) or "Claude found no nutrition table on the photo.")
                break
            call = calls[0]
            arguments = {**dict(call.input or {}), "estimate": False}
            result = chat_actions.check_food(db, arguments, for_form=True)
            if "proposal" in result:
                given = arguments.get("per_100g") or {}
                reading.values = result["proposal"]
                reading.serving_given = bool(arguments.get("serving_grams"))
                reading.missing = [k for k in chat_actions.FOOD_VALUES
                                   if k not in given and k != "alcohol_g"
                                   and not (k == "salt_g" and "sodium_mg" in given)]
                reading.error = ""
                break
            reading.error = (f"The values read from the photo don't add up "
                             f"({result['error']}). Try a sharper photo, or type "
                             "them in.")
            if attempt + 1 < TRIES:       # once: tell it what is wrong
                messages.append({"role": "assistant", "content": response.content})
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": call.id, "is_error": True,
                     "content": f"{result['error']}. Look at the label again and "
                                "call propose_food once more."}]})
    except Exception as problem:    # network, key, limit: say it, don't break the form
        kind = type(problem).__name__
        detail = str(getattr(problem, "message", "") or problem)[:300]
        reading.error = f"Claude could not read the photo ({kind}): {detail}"
    reading.cost = chat.cost(name, tokens_in, tokens_out)
    if tokens_in or tokens_out:
        chat._add_usage(db, tokens_in, tokens_out, reading.cost, what="labels")
    return reading
