"""Choosing a food's photo online, with Claude's pick.

``find`` gathers the candidates: Open Food Facts (the product's own photos by
barcode, or front photos of products with its name) and freely licensed
photos from the web (``importer.web_photos``: Openverse, else Wikimedia
Commons), searched with a short English term that Fast makes from the name
(``search_terms``). A food whose values Claude read on a web page (the chat's
"read by Claude", ``food["page"]``) also gets that page's own photo, first
(``page_photo``): Claude's pick takes it when it shows the product itself, not
when it is a logo or a banner. Then ``pick`` as below. The chooser and the
chat's cards both use it.

The chooser (``library._photo_chooser``) shows the photos Open Food Facts has
of a product (``importer.off_photos``: its front photos and other uploads,
not the label shots), or for a food without a barcode the front photos of
products with its name (``importer.off_photo_search``). Claude looks at them
once, on Fast, and says which would make the best small tile, with a box
around the product to crop to (``pick``), or that none shows the food
(``NONE_FITS``): then nothing is picked, and a card or a new food gets no
photo rather than one of something else (a house, 18 December). Nothing is
saved here except by ``prepare``, which fetches the photo he chose (cropped
if he kept the crop) into the photo folder, like an upload, and returns its
name for the usual machinery (``upsert_food`` / ``set_food_photo``) to keep.

A scanned product that Open Food Facts has no photo of gets Jumbo's own
first, when Jumbo sells exactly that barcode (``jumbo_photo``, only in
``auto_photo``); then no pick is needed.

The pick is a suggestion: he can choose any photo, and the crop is a
switch he can turn off. The call counts toward the assistant's monthly
budget, as ``photos`` in ``chat.usage``. No UI in here, and no network in
the tests: ``pick`` takes the client and the photo bytes can be handed in.
"""
from __future__ import annotations

import asyncio
import base64
import html
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse
from uuid import uuid4

import requests

from . import chat, shops
from .core import config
from .db import NutritionDB
from .photo_crop import crop_image, load_photo, parse_box
from .storage import photo_extension

MODEL = chat.MODELS["fast"]        # looking at a few photos needs no more
MAX_TOKENS = 400
THINKING = {"type": "disabled"}
MAX_SHOWN = 9                      # photos shown and looked at (a 3 x 3 grid)
MIN_SIDE = 0.15                    # a crop narrower than this is not believed
NONE_FITS = "none of the photos shows this food"   # Claude's pick was 0
_FETCH_TIMEOUT = (3, 4)            # connect, read: a slow photo is skipped
# Time limits, so the chooser never hangs: the SDK's own default is ten
# minutes with two retries, and once a pick took longer than five minutes.
TERMS_SECONDS = 5                  # the search terms (else: the name)
SEARCH_SECONDS = 7                 # the photo sites (what came back by then)
PICK_SECONDS = 15                  # Claude's pick, fetching the photos included
PAGE_SECONDS = 10                  # the page its values come from (as a shop's page)
JUMBO_PAGES = 4                    # Jumbo's products with the name whose pages are read
_UA = "PersonalHub-Nutrition/0.1 (personal project)"

SYSTEM = """You choose the photo for a food in someone's personal food log. \
It is shown as a small square tile among his other foods, so it should show \
the product itself: the front of the package or the food, whole, sharp and \
well lit, with little else around it. Never a nutrition table, an ingredient \
list, a barcode, a receipt or a shelf, and never a photo of something else. \
For a branded product prefer a photo of that product; for a dish or a plain \
food, the clearest appetising photo of it. A photo marked as from the page \
the food's values come from is the maker's or seller's own: take it when it \
shows the product itself, but not when it is a logo, a banner, people or \
something else. Go by what a photo shows, not by its title: a photo site can \
answer with a town or a building that shares a word with the food's name. When \
none of the photos shows this food, pick 0: no photo is better than a photo \
of something else. Call pick_photo once."""

TERMS = {
    "name": "search_terms",
    "description": "Short English search terms for photos of this food.",
    "input_schema": {"type": "object", "properties": {"terms": {
        "type": "array", "items": {"type": "string"}, "maxItems": 2,
        "description": "One or two terms of 1-3 words, the most typical "
                       "first, e.g. 'corn dog' or 'baguette'."}},
        "required": ["terms"]},
}
OFF_SHOWN = 4                      # of the candidates, at most this many from Open Food Facts

PICK = {
    "name": "pick_photo",
    "description": "The photo that makes the best tile, and where to crop it.",
    "input_schema": {
        "type": "object",
        "properties": {
            "number": {"type": "integer",
                       "description": "The photo's number, as labelled; 0 when "
                                      "none of them shows this food."},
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
        try:
            thumbs = await asyncio.wait_for(asyncio.to_thread(fetch_thumbs, photos),
                                            PICK_SECONDS / 2)
        except asyncio.TimeoutError:
            return Pick(error="the photos took too long to fetch")
    shown = [(i, data) for i, data in enumerate(thumbs[:len(photos)]) if data]
    if not shown:
        return Pick(error="none of the photos could be fetched")
    try:
        return await asyncio.wait_for(_ask_pick(db, name, photos, shown, client),
                                      PICK_SECONDS)
    except asyncio.TimeoutError:
        return Pick(error="Claude took too long")


async def _ask_pick(db, name, photos, shown, client) -> Pick:

    content: list[dict] = []
    from .storage import sniff_mime
    for number, (i, data) in enumerate(shown, 1):
        about = photos[i].get("title") or ""
        content.append({"type": "text", "text": f"Photo {number}"
                                                + (f" ({about})" if about else "") + ":"})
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
            messages=[{"role": "user", "content": content}], timeout=PICK_SECONDS)
    except Exception as exc:  # noqa: BLE001
        print(f"[nutrition] Claude could not pick a photo: {type(exc).__name__}: {exc}")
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
    if number == 0:
        return Pick(error=NONE_FITS, cost=dollars)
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
        raise ValueError("the photo could not be fetched")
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


async def search_terms(db: NutritionDB, name: str, client=None) -> list[str]:
    """One or two English search terms for photos of ``name`` (Dutch names
    find little on the photo sites). Fast, thinking off, one forced call,
    counted as "photos". Any trouble: the name itself."""
    name = (name or "").strip()
    if not name:
        return []
    if client is None and not chat.available():
        return [name]
    if chat.usage(db)["cost"] >= chat.budget():
        return [name]
    if name.lower() in _terms_cache:
        return list(_terms_cache[name.lower()])
    client = client or await asyncio.to_thread(chat._client)
    try:
        response = await asyncio.wait_for(client.messages.create(
            model=MODEL, max_tokens=100, thinking=THINKING, tools=[TERMS],
            tool_choice={"type": "tool", "name": TERMS["name"]},
            messages=[{"role": "user", "content": f"The food: {name}"}],
            timeout=TERMS_SECONDS), TERMS_SECONDS)
    except Exception as exc:  # noqa: BLE001 - a timeout too: search with the name
        print(f"[nutrition] no search terms for {name}: {type(exc).__name__}: {exc}")
        return [name]
    tokens_in = getattr(response.usage, "input_tokens", 0) or 0
    tokens_out = getattr(response.usage, "output_tokens", 0) or 0
    chat._add_usage(db, tokens_in, tokens_out, chat.cost(MODEL, tokens_in, tokens_out),
                    what="photos")
    call = next((b for b in response.content if getattr(b, "type", "") == "tool_use"),
                None)
    terms = (getattr(call, "input", None) or {}).get("terms") or []
    terms = [str(t).strip()[:40] for t in terms if str(t).strip()][:2] or [name]
    _terms_cache[name.lower()] = terms
    return list(terms)


_terms_cache: dict[str, list[str]] = {}     # name -> terms, while the app runs


@dataclass
class Found:
    """What ``find`` came back with: the candidates, Claude's pick among them
    (``pick.index`` into ``photos``), and why there are none."""
    photos: list[dict]
    pick: Pick
    error: str | None = None


def query(food: dict) -> str:
    """What to look for: the name, with the brand when the name lacks it."""
    name, brand = (str(food.get(key) or "").strip() for key in ("name", "brand"))
    return name if brand.lower() in name.lower() else f"{name} {brand}".strip()


def photo_on(page: str, url: str = "") -> str:
    """The product's photo on the web page at ``url`` as Claude's web fetch
    gives it (its meta tags on top, as in ``shops.read_page``): its og:image
    (else twitter:image), else a picture named after its heading. "" when it
    has none on https."""
    image = ""
    for tag in ("og:image", "twitter:image"):
        found = re.search(rf"^meta-{tag}: +(\S+)\s*$", page, re.M)
        if found:
            image = found.group(1)
            break
    if not image:
        title = page.partition("\n# ")[2].partition("\n")[0].strip()
        shown = title and re.search(r"!\[" + re.escape(title) + r"[^\]]*\]\((\S+?)\)",
                                    page, re.I)
        image = shown.group(1) if shown else ""
    image = html.unescape(image)
    if image.startswith("//"):
        image = "https:" + image
    image = urljoin(url, image) if image else ""
    return image if image.startswith("https://") else ""


async def page_photo(db: NutritionDB, url: str, client=None) -> dict | None:
    """The photo on the page a food's values come from (``url``, which the
    chat's web search found: "read by Claude"), as a candidate for the pick,
    marked as that page's. Read through Claude's web fetch on Fast, like a
    shop's page, and counted as "photos". A supermarket's page too: when the
    app read it itself the shop's photo is on the card and nothing is looked
    up, so here the app could not, and Claude read the values (AH's zoute
    stengels, 18 December: the card got a stock photo of zoute sticks). None
    when there is no such photo, or on any trouble. Never raises."""
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        return None
    if client is None and not chat.available():
        return None
    if chat.usage(db)["cost"] >= chat.budget():
        return None
    used = chat.Tokens()

    async def read() -> dict | None:
        page = await chat._page_text(client or await asyncio.to_thread(chat._client),
                                     url, used)
        image = photo_on(page, url)
        # only a picture Claude can look at: an svg logo or an error page among
        # the photos would make it refuse all of them
        if not image or not photo_extension(await asyncio.to_thread(_fetch, image)):
            return None
        site = urlparse(url).netloc.removeprefix("www.")
        return {"key": f"page:{image}", "thumb": image, "full": image, "source": "page",
                "title": f"from {site}, the page the food's values come from",
                "page": url}
    try:
        return await asyncio.wait_for(read(), PAGE_SECONDS)
    except Exception as exc:  # noqa: BLE001 - a timeout too: the other photos
        print(f"[nutrition] no photo from the page {url}: {type(exc).__name__}: {exc}")
        return None
    finally:
        if used.all_input or used.output:
            chat._add_usage(db, used.all_input, used.output, used.cost(MODEL),
                            what="photos")


def _of_barcode(image: str, code: str) -> bool:
    """Whether a photo at Jumbo is of the product with this barcode: its file
    name ends in it (".../20102026_1792481596400_1792481601395_5000112668339_1.png",
    checked on four products, 27 December)."""
    code = str(code or "").strip().lstrip("0")
    name = urlparse(image).path.rpartition("/")[2].rpartition(".")[0]
    return len(code) >= 7 and code in {part.lstrip("0") for part in name.split("_")}


async def jumbo_photo(db: NutritionDB, food: dict, client=None) -> str:
    """The address of Jumbo's own photo of a scanned food, "" when there is
    none. Scanned Sportdrank of Jumbo got a photo of another drink (27
    December): Open Food Facts had no photo, and the photo sites only its
    name. Jumbo's products with that name come from the open list
    (``shops.find``, free), the pages of the best JUMBO_PAGES are read through
    Claude's web fetch on Fast (counted as "photos"), and only a photo with the
    food's own barcode is taken: a name alone could be another flavour. Never
    raises."""
    code = str(food.get("product_id") or "")
    if food.get("source") != "off" or not code.isdigit():
        return ""
    if client is None and not chat.available():
        return ""
    if chat.usage(db)["cost"] >= chat.budget():
        return ""
    used = chat.Tokens()

    async def read(hit: dict) -> str:
        try:
            page = await asyncio.wait_for(chat._page_text(client, hit["page"], used),
                                          PAGE_SECONDS)
            image = shops.read_page(page, hit["page"], hit["name"])["image"]
        except Exception as exc:  # noqa: BLE001 - a timeout too: the other pages
            print(f"[nutrition] no photo from {hit['page']}: {type(exc).__name__}: {exc}")
            return ""
        return image if _of_barcode(image, code) else ""
    try:
        listed = await asyncio.to_thread(shops.find, "jumbo", query(food), JUMBO_PAGES)
        if not listed["hits"]:
            return ""
        client = client or await asyncio.to_thread(chat._client)
        return next(filter(None, await asyncio.gather(*map(read, listed["hits"]))), "")
    except Exception as exc:  # noqa: BLE001 - the photo sites are next
        print(f"[nutrition] no photo from Jumbo: {type(exc).__name__}: {exc}")
        return ""
    finally:
        if used.all_input or used.output:
            chat._add_usage(db, used.all_input, used.output, used.cost(MODEL),
                            what="photos")


async def find(db: NutritionDB, food: dict, client=None, pick_it: bool = True) -> Found:
    """Photo candidates for ``food`` (name, brand, source, product_id; and
    ``page``, the web page its values come from) from that page, Open Food
    Facts and the web, and Claude's pick (``pick_it``). Never raises."""
    from . import importer
    code = str(food.get("product_id") or "") if food.get("source") == "off" else ""
    name = query(food)
    # the page's own photo, while the search terms and the photo sites are asked
    own = (asyncio.ensure_future(page_photo(db, food["page"], client=client))
           if food.get("page") else None)
    terms = await search_terms(db, str(food.get("name") or ""), client=client)
    empty = {"photos": [], "error": None}
    tasks = [asyncio.ensure_future(asyncio.to_thread(importer.off_photos, code) if code
                                   else asyncio.to_thread(importer.off_photo_search, name))]
    tasks += [asyncio.ensure_future(asyncio.to_thread(importer.web_photos, t))
              for t in terms]
    # what came back in time; a site that is slower is left out this once
    await asyncio.wait(tasks, timeout=SEARCH_SECONDS)
    results = []
    for task in tasks:
        if task.done() and not task.cancelled() and task.exception() is None:
            results.append(task.result())
        else:
            task.cancel()
            results.append({**empty, "error": "too slow"})
    photos = [dict(p, source=p.get("source") or "off") for p in
              results[0]["photos"][:OFF_SHOWN]]
    mine = await own if own is not None else None      # its own time limit
    if mine and mine["full"] not in {p["full"] for p in photos}:
        photos.insert(0, mine)
    seen = {p["full"] for p in photos}
    for found in results[1:]:
        for p in found["photos"]:
            if p["full"] not in seen:
                seen.add(p["full"])
                photos.append(p)
    photos = photos[:MAX_SHOWN]
    errors = [r["error"] for r in results if r["error"]]
    error = None if photos else (errors[0] if errors else None)
    if not photos or not pick_it:
        return Found(photos, Pick(error="no photos" if not photos else "not asked"), error)
    made = await pick(db, name or "this food", photos, client=client)
    return Found(photos, made, error)


async def auto_photo(db: NutritionDB, food_id: int, client=None,
                     once: bool = False, page: str = "") -> str | None:
    """Give a new food without a photo Claude's pick, cropped, in the
    background (setting ``auto_photo``). Only a food that still has no photo
    when the photo is ready gets it, so one chosen meanwhile is never
    replaced. A scanned food gets Jumbo's photo of that barcode when there is
    one (``jumbo_photo``). ``once``: a food logged just this once from a chat card, added
    before its photo was found (otherwise such foods are left alone);
    ``page``: the web page its values come from, whose photo is a candidate
    too (``find``). Returns the photo's name, or None. Never raises."""
    from . import settings
    try:
        if settings.get(db, "auto_photo") != "on":
            return None
        if client is None and not chat.available():
            return None
        food = db.get_food(food_id)
        if not food or food.get("image_path") or food.get("is_meal"):
            return None
        if (food.get("archived") or food.get("is_custom")) and not once:
            return None
        theirs = await jumbo_photo(db, food, client=client)
        if theirs:
            try:
                path = await asyncio.to_thread(prepare, {"full": theirs, "thumb": theirs})
            except ValueError:          # refused to the server: his browser fetches it
                path = theirs
            return path if db.set_food_photo_if_none(food_id, path) else None
        found = await find(db, {**food, "page": page} if page else food,
                           client=client)
        made = found.pick
        if made.index is None:
            return None
        path = await asyncio.to_thread(prepare, found.photos[made.index], made.box)
        return path if db.set_food_photo_if_none(food_id, path) else None
    except Exception as exc:  # noqa: BLE001 - a photo is a nicety
        print(f"[nutrition] no automatic photo for food {food_id}: {exc}")
        return None
