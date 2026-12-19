"""Supermarkets: finding a product at the shop he names, and reading its page.

Finding it is free. Checkjebon (github.com/supermarkt/checkjebon, open data)
lists the products of Dutch supermarkets, each with its page at the shop;
``find`` searches that list. Only the name, the size and the page are used. Its
prices are not: on 16 December half of those compared with the shop were out
of date (Jumbo, Spar and Poiesz are refreshed almost daily, the others had not
changed since September at least).

The rest comes from the product's own page, which Claude fetches as text
(``chat._page_text``). ``read_page`` takes the label per 100 g, the photo, the
usual price and the package size from it. Albert Heijn is not in here for that:
it is asked through its app API (``importer.ah_products``, ``importer.shop_page``).
Left out: DekaMarkt and Lidl (no readable page behind the list), Aldi and
Ekoplaza (empty in the list).

No database and no UI; nothing here raises.
"""
from __future__ import annotations

import json
import re
import threading
import time
import zlib
from dataclasses import dataclass

import requests

from .foodsearch import normalize
from .importer import (_AH_WORDS, _GRAMS_PER, _NOTHING, _SIZE, _describe, _num, _priced,
                       _whole_label, package_grams, shop_name, unsaid)
from .nutrients import ALCOHOL_DENSITY_G_PER_ML


@dataclass(frozen=True)
class Shop:
    name: str                  # as he calls it, for the card
    said: str                  # how he names it
    page: str                  # its product pages; group 1 is the product's id
    price: str = ""            # the prices on such a page, below the product's name
    label: bool = True         # whether that page shows the label
    says_which: bool = True    # whether it says which product it is of, by this id


# "Plus", "Spar" and "Dirk" are ordinary words and names too: only as a place
_AT = r"\b(?:van|bij|uit|from|at)(?: de)? "

SHOPS = {
    "ah": Shop("Albert Heijn", _AH_WORDS.pattern,
               r"ah\.(?:nl|be)/producten/product/wi(\d+)"),
    # Prijs: € 2,89, or on offer Oude prijs: € 1,29 and Nieuwe prijs: € 0,96
    "jumbo": Shop("Jumbo", r"\bjumbo\b",
                  r"jumbo\.com/producten/(?:[^/?#]*-)?(\d{4,}[a-z]{2,4})/?(?:[?#]|$)",
                  r"^(?:Oude prijs|Nieuwe prijs|Prijs): €\s*([\d.,]+)"),
    # 2. and 19 on two lines, on offer the old 2.25 in one piece below it
    "plus": Shop("Plus", _AT + r"plus\b", r"plus\.nl/product/[^/?#]*-(\d{4,})/?(?:[?#]|$)",
                 r"^(\d+\.\s*\d\d)$"),
    # 3.79, on offer 2.99 and then 3.79
    "hoogvliet": Shop("Hoogvliet", r"\bhoogvliet\b",
                      r"hoogvliet\.(?:com|nl)/product/([^/?#]+)",
                      r"^(\d+\.\d\d)$", says_which=False),
    # 2 . 45 or 4 .-
    "spar": Shop("Spar", _AT + r"spar\b", r"spar\.nl/[^/?#]*-(\d{5,})/?(?:[?#]|$)",
                 r"^(\d+ ?\. ?(?:\d\d|-))$"),
    # 229; an offer, 2502.99, is left alone
    "poiesz": Shop("Poiesz", r"\bpoiesz\b",
                   r"webwinkel\.poiesz-supermarkten\.nl/boodschappen/producten/(\d+)",
                   r"^(\d{2,5})$", says_which=False),
    # 199, on offer PER STUK van 2.29 and then 199
    "dirk": Shop("Dirk", _AT + r"dirk\b", r"dirk\.nl/boodschappen/[^?#]*?/(\d+)/?(?:[?#]|$)",
                 r"^(\d{2,5})$|\bvan (\d+\.\d\d)$", label=False),
    "vomar": Shop("Vomar", r"\bvomar\b", r"vomar\.nl/producten/[^?#]*?/(\d+)/?(?:[?#]|$)",
                  r"^€\s*(\d+,\d\d)$", label=False),
}
LISTED = [key for key in SHOPS if key != "ah"]       # found in the list


def named(text: str) -> str:
    """The shop ``text`` names ("van de Jumbo", "bij Dirk", "AH"): its key in
    SHOPS, or "" when it names none, or more than one."""
    found = [key for key, shop in SHOPS.items() if re.search(shop.said, text or "", re.I)]
    return found[0] if len(found) == 1 else ""


def shop_of(url: str) -> tuple[str, str] | None:
    """``(shop, product id)`` for a shop's product page, else None."""
    for key, shop in SHOPS.items():
        found = re.match(r"https?://(?:www\.)?" + shop.page, (url or "").strip(), re.I)
        if found:
            return key, found.group(1).upper() if key == "jumbo" else found.group(1)
    return None


# --- the list ----------------------------------------------------------------------
LIST = ("https://raw.githubusercontent.com/supermarkt/checkjebon/main/data/"
        "supermarkets.json")           # 10 MB, 2 MB on its way
LIST_SECONDS = 15                      # the longest it may keep quiet while it comes
LIST_HOURS = 12                        # then it is fetched anew
_kept: dict = {"until": 0.0, "shops": {}}         # per shop its products, packed
_fetching = threading.Lock()


def _products(shop: str) -> list[list[str]]:
    """The products of ``shop`` in the list, ``[name, page, size]`` each. The
    list is fetched when there is none yet (online: after every start) or it
    got old; an old one is better than none. Raises when there is none."""
    with _fetching:
        if time.time() > _kept["until"]:
            try:
                answer = requests.get(LIST, timeout=LIST_SECONDS)
                answer.raise_for_status()
                _kept["shops"] = {
                    s["n"]: zlib.compress(json.dumps(
                        [[p["n"], s["u"] + p["l"], p.get("s") or ""] for p in s["d"]]
                    ).encode()) for s in answer.json() if s.get("n") in LISTED}
                _kept["until"] = time.time() + LIST_HOURS * 3600
            except Exception as problem:  # noqa: BLE001
                print(f"[shops] the list could not be fetched: {_describe(problem)}")
                if not _kept["shops"]:
                    raise
                _kept["until"] = time.time() + 3600
        packed = _kept["shops"].get(shop)
    return json.loads(zlib.decompress(packed)) if packed else []


_SMALL_WORDS = frozenset("van de het een der den bij uit met en in of the a of from at with "
                         "and g gr gram kg ml cl l liter stuks stuk per".split())


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", normalize(text)) if w not in _SMALL_WORDS]


def _fits(word: str, name: list[str]) -> float:
    """How well a word he asks for is in a product's name: 1 for the word
    itself, less for a form of it ("biscuit" and "biscuits"), a part of it
    ("krentenbiscuit" and "krenten", "kwark" in "roomkwark") or the same
    start, else 0."""
    if word in name:
        return 1.0
    best = 0.0
    for other in name:
        short, long = sorted((word, other), key=len)
        if len(short) >= 4 and long.startswith(short):
            return 0.8
        if len(short) >= 4 and short in long:
            best = 0.7
        elif word[:5] == other[:5] and len(short) >= 5:
            best = max(best, 0.5)
    return best


def find(shop: str, query: str, limit: int = 8) -> dict:
    """The products of ``shop`` that fit ``query`` best, for the chat:
    ``{"hits": [{"id", "name", "size", "page"}], "error"}``. Free: the search
    is done here, in the list. At least half of what was asked must be in a
    product's name."""
    wanted = [w for w in _words(re.sub(SHOPS[shop].said, " ", query or "", flags=re.I))
              if w != shop]
    if not wanted:
        return {"hits": [], "error": None}
    try:
        products = _products(shop)
    except Exception as problem:  # noqa: BLE001
        return {"hits": [], "error": _describe(problem)}
    scored = []
    for place, (name, page, size) in enumerate(products):
        words = _words(name)
        fit = sum(_fits(w, words) for w in wanted) / len(wanted)
        if fit >= 0.5:
            # alike: the plainest name first ("Skyr naturel" before "… mango")
            scored.append((-round(fit, 2), len(words), place, name, page, size))
    scored.sort()
    hits = []
    for *_, name, page, size in scored[:limit]:
        known = shop_of(page)
        if known:
            hits.append({"id": known[1], "name": name, "size": size, "page": page})
    return {"hits": hits, "error": None}


# --- a product's page ---------------------------------------------------------------
def _euros(said: str) -> float:
    """"2,89", "2.\\n\\n19", "4 .-" and, in cents, "199"."""
    plain = re.sub(r"\s", "", said).replace(",", ".").replace("-", "00")
    return _num(plain) or 0.0 if "." in plain else int(plain) / 100


def _alike(one: str, other: str) -> bool:
    """Whether two names of a product share at least half of the first one's words."""
    words = [w for w in _words(one) if not w[0].isdigit()]
    return bool(words) and 2 * sum(_fits(w, _words(other)) >= 0.7 for w in words) >= len(words)


def read_page(page: str, url: str, name: str = "") -> dict:
    """What the product page at ``url`` says, from its text with the page's
    meta tags on top, in the shape of ``importer.shop_page``:

        meta-og:image: https://www.jumbo.com/dam-images/....png
        # Turks brood 500g
        Oude prijs: € 1,29
        Nieuwe prijs: € 0,96
        € 1,92 per kilo
        ## Voedingswaarden

    The price is the usual one, not an offer. ``prepared``: the label is of the
    product as made ready (a cup of soup), not of what is in the package. The
    brand is "": the pages don't say it plainly. ``name``: the page's own name
    of the product, without the package size. ``missing``: what its label does
    not say. ``name``: what the product is
    called, for the shops whose page doesn't say which product it is of; some
    show another page when a product is gone."""
    shop, product_id = shop_of(url)
    nothing = {**_NOTHING, "shop": shop, "error": "the page shows no such product"}
    meta = dict(re.findall(r"^(canonical|meta-og:(?:url|image)): (.+)$", page, re.M))
    title, _, below = page.partition("\n# ")[2].partition("\n")
    lives_at = [shop_of(meta[tag]) for tag in ("canonical", "meta-og:url") if tag in meta]
    if SHOPS[shop].says_which:
        right = (shop, product_id) in lives_at
    else:
        right = None not in lives_at and _alike(name or title, title)
    if not right:
        return nothing
    # From the name to the next heading, that one too (Spar's is the size; a
    # linked one is the brand): further down are other products and their prices.
    heading = re.search(r"^##+ (?!\[).*$", below, re.M)
    top = re.sub(r"(gram|liter)(\d)", r"\1 \2",                      # "450 Gram5.09 per KG"
                 below[:heading.end()] if heading else below, flags=re.I)
    prices = [_euros(m.group(m.lastindex)) for m in re.finditer(SHOPS[shop].price, top, re.M)]
    size = next((m.group(0) for m in _SIZE.finditer(top)), "") or next(
        (m.group(0) for m in reversed(list(_SIZE.finditer(title)))), "")
    grams = package_grams(size)
    per = _num((re.search(r"^€\s*([\d.,]+) per (?:kilo|liter)\b", top, re.M) or [0, None])[1])
    if prices and per:                 # what the price buys: "250 ml 4-pack" is a liter
        bought = round(min(prices) / per * 1000)
        if not grams or abs(bought - grams) > 0.02 * grams:
            grams = bought
    image = meta.get("meta-og:image", "")
    if not image:
        shown = re.search(r"!\[" + re.escape(title) + r"[^\]]*\]\((https://[^)\s]+)\)", page, re.I)
        image = shown.group(1) if shown else ""
    if "ctfassets.net" in image and "?" not in image:       # Plus: the original is very large
        image += "?w=800&h=800&fit=pad&fm=webp"
    values, prepared, missing = _label(page, size)
    return {**_NOTHING, "shop": shop, "size": size, "name": shop_name(title.strip()),
            "image": image if image.startswith("https://") else "",
            **_priced(max(prices, default=0), grams), "values": values, "missing": missing,
            "prepared": prepared}


# What a line of a label is about, by the first of these words in it; None: a
# part of the one above it, or nothing that is tracked.
_ABOUT = (("onverzadigd", None), ("trans", None), ("omega", None), ("toegevoegd", None),
          ("verzadigd", "saturated_g"), ("vet", "fat_g"), ("suiker", "sugar_g"),
          ("koolhydra", "carbs_g"), ("vezel", "fiber_g"), ("eiwit", "protein_g"),
          ("zout", "salt_g"), ("natrium", "sodium_mg"))
_UNIT = {"kilojoule": "kj", "kilocalorie": "kcal", "kc": "kcal", "gram": "g", "gr": "g",
         "milligram": "mg"}
_AMOUNT = r"([\d.,]+)\s*(kj|kilojoule|kcal|kilocalorie|kc|mg|milligram|g|gr|gram)\b"
# The energy with its unit in front: "kJ 1619 / kcal 390" (Jumbo's own products,
# 18 December). Only where no amount is written the usual way.
_ENERGY_FIRST = r"\b(kj|kilojoule|kcal|kilocalorie|kc)\s*([\d.,]+)"
_PER_100 = r"per\s+100\s*(g|gr|gram|ml|milliliter)\b"


def _label(page: str, size: str = "") -> tuple[dict[str, float], bool, list[str]]:
    """The label values per 100 g (ml) on a shop's page, whether they are of
    the product as prepared, and what the label does not say (``unsaid``: 0 in
    the values). ``({}, False, [])`` without a label. The shops write
    it as a table (Jumbo has several columns, "Per 100 g" is the one) or as
    lines, with the amount on the same line or on the next:

        | Voedingswaarden |  | Per 100 g | Per 38 g |      Voedingswaarde per
        | Energie |  | 1612.0 kJ | 605.0 kJ |               100 gr
        |  |  | 383.0 kCal | 144.0 kCal |                   Eiwitten
        | Vetten |  | 9.1 g | 3.4 g |                       10 g

    Jumbo's own products put the unit of the energy first: "| Energie | kJ
    1619 / kcal 390 |".
    """
    start = re.search(r"^#+ *voedingswaarden?\b", page, re.I | re.M)
    if not start:
        return {}, False, []
    section, *more = re.split(r"\n(?:#|---)", page[start.start():], maxsplit=1)
    per = re.search(_PER_100, re.sub(r"[\s*|]+", " ", section), re.I)
    if not more or not per:                    # cut off in the label, or per portion only
        return {}, False, []
    values: dict[str, float] = {}
    kj, column, above = None, 1, ""
    for line in section.splitlines():
        if line.startswith("|"):
            cells = [cell.strip(" *").lower() for cell in line.strip().strip("|").split("|")]
            if any(cell.startswith("per ") for cell in cells):
                column = next((n for n, cell in enumerate(cells)
                               if re.fullmatch(_PER_100, cell)), None)
                if column is None:
                    return {}, False, []
            about, amount = cells[0], cells[column] if column < len(cells) else ""
        else:
            line = line.strip(" *").lower()
            about, amount = line, line
            if re.fullmatch(_AMOUNT, line):
                about = above
            above = line or above
        for number, unit in re.findall(_AMOUNT, amount) or [
                (number, unit) for unit, number in re.findall(_ENERGY_FIRST, amount)]:
            grams, unit = _num(number) or 0.0, _UNIT.get(unit, unit)
            if unit == "kcal":
                values.setdefault("energy_kcal", grams)
            elif unit == "kj":
                kj = kj or grams
            elif key := next((key for word, key in _ABOUT if word in about), None):
                grams *= _GRAMS_PER[unit]
                values.setdefault(key, grams * 1000 if key == "sodium_mg" else grams)
    if "salt_g" in values:                     # the sodium next to it is rounded to grams
        values.pop("sodium_mg", None)
    strength = re.search(r"alcohol ?percentage\W*([\d.,]+) ?%", page, re.I)
    if strength:
        values["alcohol_g"] = (_num(strength.group(1)) or 0.0) * ALCOHOL_DENSITY_G_PER_ML
    # "10 x 17 g" of powder with a label per 100 ml: that is the soup, not the powder
    prepared = "voor het bereide product" in section.lower() or (
        per.group(1).lower() in ("ml", "milliliter")
        and bool(re.search(r"\d\s*(?:g|gr|gram)\b", size, re.I)))
    missing = unsaid(values)
    values = _whole_label(values, kj)
    return values, prepared and bool(values), missing if values else []
