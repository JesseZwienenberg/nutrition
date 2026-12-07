"""Choosing a food's photo from Open Food Facts, with Claude's pick.

The chooser (``library._photo_chooser``) shows the photos Open Food Facts has
of a product (``importer.off_photos``: its front photos and other uploads,
not the label shots), or for a food without a barcode the front photos of
products with its name (``importer.off_photo_search``). Claude looks at them
once, on Fast, and says which would make the best small tile, with a box
around the product to crop to (``pick``). Nothing is saved here except by
``prepare``, which fetches the photo he chose (cropped if he kept the
crop) into the photo folder, like an upload, and returns its name for the
usual machinery (``upsert_food`` / ``set_food_photo``) to keep.

The pick is a suggestion: he can choose any photo, and the crop is a
switch he can turn off. The call counts toward the assistant's monthly
budget, as ``photos`` in ``chat.usage``. No UI in here, and no network in
the tests: ``pick`` takes the client and the photo bytes can be handed in.
"""
from __future__ import annotations

import asyncio
import base64
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from uuid import uuid4

import requests

from . import chat
from .core import config
from .db import NutritionDB
from .photo_crop import crop_image, load_photo, parse_box

MODEL = chat.MODELS["fast"]        # looking at a few photos needs no more
MAX_TOKENS = 400
THINKING = {"type": "disabled"}
MAX_SHOWN = 8                      # photos Claude looks at
MIN_SIDE = 0.15                    # a crop narrower than this is not believed
_FETCH_TIMEOUT = 8
_UA = "PersonalHub-Nutrition/0.1 (personal project)"

SYSTEM = """You choose the photo for a food in someone's personal food log. \
It is shown as a small square tile among his other foods, so it should show \
the product itself: the front of the package or the food, whole, sharp and \
well lit, with little else around it. Never a nutrition table, an ingredient \
list, a barcode, a receipt or a shelf. Call pick_photo once."""

PICK = {
    "name": "pick_photo",
    "description": "The photo that makes the best tile, and where to crop it.",
    "input_schema": {
        "type": "object",
        "properties": {
            "number": {"type": "integer",
                       "description": "The photo's number, as labelled."},
            "crop": {"type": "object",
                     "description": "A box around the product, as fractions of "
                                    "the photo's width and height (0 to 1), with "
                                    "a small margin; as square as the product "
                                    "allows. Leave it out when the photo already "
                                    "shows little but the product.",
                     "properties": {k: {"type": "number"} for k in
                                    ("left", "top", "right", "bottom")},
                     "required": ["left", "top", "right", "bottom"]},
            "why": {"type": "string", "description": "A few words: why this one."}},
        "required": ["number"]},
}


@dataclass
class Pick:
    """``index`` into the photos Claude saw (None: no pick), ``box`` to crop
    to or None, ``why`` in a few words, ``error`` when it could not pick."""
    index: int | None = None
    box: tuple[float, float, float, float] | None = None
    why: str = ""
    error: str = ""
    cost: float = 0.0


def _fetch(url: str) -> bytes | None:
    try:
        r = requests.get(url, timeout=_FETCH_TIMEOUT, headers={"User-Agent": _UA})
        r.raise_for_status()
    except requests.RequestException as exc:
        print(f"[nutrition] couldn't fetch photo {url}: {exc}")
        return None
    return r.content or None


def fetch_thumbs(photos: list[dict]) -> list[bytes | None]:
    """The 400 px versions of ``photos`` (what Claude looks at), side by
    side; None for one that could not be had."""
    if not photos:
        return []
    with ThreadPoolExecutor(max_workers=min(6, len(photos))) as pool:
        return list(pool.map(lambda p: _fetch(p["thumb"]), photos))


def _box(raw) -> tuple[float, float, float, float] | None:
    """Claude's crop as a box, or None when it is missing, impossible, too
    small to be the product, or hardly a crop at all."""
    if not isinstance(raw, dict):
        return None
    try:
        box = parse_box([raw.get(k) for k in ("left", "top", "right", "bottom")])
    except ValueError:
        return None
    width, height = box[2] - box[0], box[3] - box[1]
    if width < MIN_SIDE or height < MIN_SIDE or width * height > 0.9:
        return None
    return box


async def pick(db: NutritionDB, name: str, photos: list[dict], client=None,
               thumbs: list[bytes | None] | None = None) -> Pick:
    """Ask Claude which of ``photos`` makes the best tile for ``name``, and
    where to crop it. Looks at the first MAX_SHOWN that can be fetched
    (``thumbs``: their bytes, fetched here when not given). Never raises."""
    if client is None and not chat.available():
        return Pick(error="no key")
    spent = chat.usage(db)
    if spent["cost"] >= chat.budget():
        return Pick(error="this month's budget is used up")
    photos = photos[:MAX_SHOWN]
    if thumbs is None:
        thumbs = await asyncio.to_thread(fetch_thumbs, photos)
    shown = [(i, data) for i, data in enumerate(thumbs[:len(photos)]) if data]
    if not shown:
        return Pick(error="none of the photos could be fetched")

    content: list[dict] = []
    from .storage import sniff_mime
    for number, (_, data) in enumerate(shown, 1):
        content.append({"type": "text", "text": f"Photo {number}:"})
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": sniff_mime(data) or "image/jpeg",
            "data": base64.b64encode(data).decode("ascii")}})
    content.append({"type": "text", "text": f"The food is: {name}. Which photo makes "
                                            "the best tile, and where should it be "
                                            "cropped?"})
    client = client or await asyncio.to_thread(chat._client)
    try:
        response = await client.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM, thinking=THINKING,
            tools=[PICK], tool_choice={"type": "tool", "name": PICK["name"]},
            messages=[{"role": "user", "content": content}])
    except Exception as exc:  # noqa: BLE001
        return Pick(error=f"{type(exc).__name__}: {exc}")
    tokens_in = getattr(response.usage, "input_tokens", 0) or 0
    tokens_out = getattr(response.usage, "output_tokens", 0) or 0
    dollars = chat.cost(MODEL, tokens_in, tokens_out)
    chat._add_usage(db, tokens_in, tokens_out, dollars, what="photos")
    call = next((b for b in response.content if getattr(b, "type", "") == "tool_use"),
                None)
    answer = dict(getattr(call, "input", None) or {})
    try:
        number = int(answer.get("number"))
    except (TypeError, ValueError):
        return Pick(error="no photo number in the answer", cost=dollars)
    if not 1 <= number <= len(shown):
        return Pick(error=f"photo {number} does not exist", cost=dollars)
    return Pick(index=shown[number - 1][0], box=_box(answer.get("crop")),
                why=str(answer.get("why") or "").strip()[:140], cost=dollars)


def prepare(photo: dict, box=None) -> str:
    """The chosen photo as an ``image_path``: fetched full size (the 400 px
    one if that fails), cropped to ``box`` when given, and written to the
    photo folder like an upload (``library._save_upload``), so the food form
    can show it and ``upsert_food`` / ``set_food_photo`` keep it. Raises
    ValueError when the photo can't be fetched or cropped."""
    data = load_photo(photo["full"]) or load_photo(photo["thumb"])
    if not data:
        raise ValueError("the photo could not be fetched from Open Food Facts")
    if box is not None:
        data, ext = crop_image(data, parse_box(box))
    else:
        from .storage import sniff_mime
        ext = {"image/png": ".png", "image/webp": ".webp"}.get(sniff_mime(data) or "",
                                                               ".jpg")
    name = f"{uuid4().hex}{ext}"
    os.makedirs(config.IMAGES_DIR, exist_ok=True)
    (config.IMAGES_DIR / name).write_bytes(data)
    return name
