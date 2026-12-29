"""Import foods from Open Food Facts, Albert Heijn and Jumbo.

Open Food Facts is an open, stable database and the dependable source.

Albert Heijn and Jumbo go through the `supermarktconnector` package, i.e.
their *unofficial* mobile APIs: they can change, rate-limit, or block requests
(hosted servers are blocked more often than a home connection), and not every
product exposes full nutrition. Everything here is defensive: ``search`` and
``import_product`` never raise, and a refused request comes back as a clear
reason ("the store blocked the request…") rather than looking like "no
results" or breaking the page.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import requests

from .nutrients import NUTRIENT_KEYS, salt_and_sodium

log = logging.getLogger("nutrition.importer")

# supermarktconnector calls requests.get/post with no timeout, so a slow or
# unreachable store would hang. Give every request a default timeout so it fails
# fast and we can show a real message.
_ORIG_REQUEST = requests.sessions.Session.request


def _request_with_timeout(self, *args, **kwargs):
    kwargs.setdefault("timeout", 12)
    return _ORIG_REQUEST(self, *args, **kwargs)


requests.sessions.Session.request = _request_with_timeout

_LABEL_MAP: list[tuple[str, str]] = [
    ("energie", "energy_kcal"), ("kcal", "energy_kcal"),
    ("eiwit", "protein_g"), ("protein", "protein_g"),
    ("waarvan verzadigd", "saturated_g"), ("verzadigd", "saturated_g"),
    ("saturate", "saturated_g"),
    ("vet", "fat_g"), ("fat", "fat_g"),
    ("waarvan suiker", "sugar_g"), ("suiker", "sugar_g"), ("sugar", "sugar_g"),
    ("koolhydra", "carbs_g"), ("carbohydra", "carbs_g"),
    ("vezel", "fiber_g"), ("fibre", "fiber_g"), ("fiber", "fiber_g"),
    ("natrium", "sodium_mg"), ("sodium", "sodium_mg"),
    ("zout", "salt_g"), ("salt", "salt_g"),
]

_CONNECTORS: dict = {}

# Open Food Facts: a free, open, stable product database (incl. Lidl, Aldi, store
# brands and more), keyed by barcode, with nutrition per 100 g. No auth; just a
# descriptive User-Agent as they request.
#
# Search uses the newer search-a-licious service (search.openfoodfacts.org),
# not the legacy world.openfoodfacts.org/cgi/search.pl or /api/v2/search —
# both of those routinely return HTTP 503 under load. Barcode lookups still
# go through the stable world.openfoodfacts.org v2 product API.
_OFF_SEARCH = "https://search.openfoodfacts.org/search"
_OFF_PRODUCT = "https://world.openfoodfacts.org/api/v2/product/{code}.json"
_OFF_UA = "PersonalHub-Nutrition/0.1 (personal project)"


@dataclass
class ImportResult:
    name: str = ""
    brand: str = ""
    source: str = "manual"
    product_id: str = ""
    image: str = ""
    values: dict = field(default_factory=lambda: {k: 0.0 for k in NUTRIENT_KEYS})
    warnings: list[str] = field(default_factory=list)
    price: float = 0.0              # euros, for price_grams (a shop's usual price)
    price_grams: float = 0.0
    serving_grams: float = 0.0      # one portion as the pack says it, 0: not known
    missing: list[str] = field(default_factory=list)   # what its label does not say


# Jumbo periodically bumps its mobile API version and retires old ones (v15 now
# hangs, v17 returns 404). Rather than hardcode a number that goes stale, we
# probe a range once and cache whichever version actually answers.
_JUMBO_VERSIONS = ["v17", "v18", "v19", "v20", "v21", "v16", "v22", "v23"]
_JUMBO_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:102.0) "
             "Gecko/20100101 Firefox/102.0")
_jumbo_version: str | None = None
# The refusal (403, 429, ...) from the last version probe, if Jumbo answered
# that way: lets the message say "blocked" rather than "timed out".
_jumbo_blocked: requests.Response | None = None


def _detect_jumbo_version() -> str | None:
    global _jumbo_version, _jumbo_blocked
    if _jumbo_version:
        return _jumbo_version
    _jumbo_blocked = None
    for v in _JUMBO_VERSIONS:
        try:
            r = requests.get(f"https://mobileapi.jumbo.com/{v}/search",
                             headers={"User-Agent": _JUMBO_UA},
                             params={"q": "melk", "limit": 1, "offset": 0},
                             timeout=2.5)
        except requests.Timeout:
            # A stall here (TLS connects, then nothing) means Jumbo's edge is
            # tarpitting non-app traffic entirely — every other version will
            # behave the same way, so stop probing after the first one.
            break
        except Exception:  # noqa: BLE001
            continue
        if r.status_code in _BLOCKED_STATUSES:
            _jumbo_blocked = r
            break                      # refused outright: no version will differ
        if r.status_code == 200:
            _jumbo_version = v
            print(f"[import] jumbo API version detected: {v}")
            return v
    return None


def _build_connector(source: str):
    if source == "ah":
        from supermarktconnector.ah import AHConnector
        return AHConnector()
    from supermarktconnector.jumbo import JumboConnector
    version = _detect_jumbo_version()
    if version is None:
        # Don't fall through to a guessed default version — if none of the
        # known versions answered, Jumbo is unreachable right now and a
        # search call would just hang for the full 12s timeout for nothing.
        if _jumbo_blocked is not None:
            raise requests.HTTPError("Jumbo refused the request", response=_jumbo_blocked)
        raise requests.Timeout("Jumbo API did not respond on any known version")
    conn = JumboConnector()
    conn.jumbo_api_version = version
    return conn


def _connector(source: str):
    # Cache: AHConnector fetches an auth token on construction, so rebuilding it
    # on every keystroke is slow. Reuse until something goes wrong.
    if source not in _CONNECTORS:
        _CONNECTORS[source] = _build_connector(source)
    return _CONNECTORS[source]


# HTTP statuses a store answers with when it refuses us rather than the query.
_BLOCKED_STATUSES = {401, 403, 407, 429, 451}
_BLOCKED_HINT = ("these unofficial store APIs refuse some networks, hosted "
                 "servers in particular; Open Food Facts keeps working")


def _describe(exc: Exception) -> str:
    """A short, human-readable reason for a failed store call. It is shown
    after "<store> couldn't be searched — ", so it reads as a clause."""
    if isinstance(exc, ImportError):
        return ("the supermarktconnector package isn't installed "
                "(pip install supermarktconnector)")
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        status = exc.response.status_code
        if status in _BLOCKED_STATUSES:
            return f"the store blocked the request (HTTP {status}): {_BLOCKED_HINT}"
        return f"store returned HTTP {status}"
    if isinstance(exc, requests.Timeout):
        return "the store timed out"
    if isinstance(exc, requests.ConnectionError):
        return "could not connect to the store"
    if isinstance(exc, ValueError):
        # A JSON decode error (requests' is a ValueError): an HTML challenge
        # or error page came back where data was expected.
        return ("the store sent a page instead of data, which usually means "
                f"it is blocking this app: {_BLOCKED_HINT}")
    return f"{type(exc).__name__}: {exc}"


def _num(text) -> float | None:
    if text is None:
        return None
    s = str(text).replace(",", ".")
    m = re.search(r"-?\d+(\.\d+)?", s)
    return float(m.group()) if m else None


def _parse_hits(raw) -> list[dict]:
    """Handle AH (products = list) and Jumbo (products = {'data': [...]})."""
    if not isinstance(raw, dict):
        return []
    products = raw.get("products")
    if isinstance(products, list):
        items = products
    elif isinstance(products, dict):
        items = products.get("data") or products.get("products") or []
    else:
        items = raw.get("data") or []
    hits = []
    for p in items or []:
        if isinstance(p, dict) and isinstance(p.get("product"), dict):
            inner = p["product"]
            p = inner.get("data", inner)
        if not isinstance(p, dict):
            continue
        hits.append({
            "id": str(p.get("id") or p.get("webshopId") or p.get("sku") or ""),
            "title": p.get("title") or p.get("name") or "Unknown",
            "brand": p.get("brand") or "",
            "image": _first_image(p),
        })
    return hits


def search(source: str, query: str, limit: int = 10) -> dict:
    """Return {'hits': [...], 'error': str|None}. Never raises.

    ``error`` is a human-readable reason when the store call failed, so the UI
    can distinguish "no matches" from "Jumbo blocked us".
    """
    query = (query or "").strip()
    if not query:
        return {"hits": [], "error": None}
    if source == "off":
        return _off_search(query, limit)
    try:
        conn = _connector(source)
        raw = conn.search_products(query=query, size=limit, page=0)
    except Exception as exc:  # noqa: BLE001
        _CONNECTORS.pop(source, None)  # force a rebuild next time
        reason = _describe(exc)
        log.warning("%s search failed: %s", source, reason)
        print(f"[import] {source} search failed: {reason}")
        return {"hits": [], "error": reason}
    hits = _parse_hits(raw)
    if not hits:
        keys = list(raw.keys()) if isinstance(raw, dict) else type(raw).__name__
        print(f"[import] {source} returned no parseable products; top-level={keys}")
    return {"hits": hits, "error": None}


def _first_image(node) -> str:
    found = []

    def visit(n):
        if found:
            return
        if isinstance(n, dict):
            # An image descriptor object, e.g. Jumbo's {"url": "...png", "width": 360}
            url = n.get("url")
            if isinstance(url, str) and url.startswith("http") and any(
                    url.lower().split("?")[0].endswith(e)
                    for e in (".jpg", ".jpeg", ".png", ".webp")):
                found.append(url)
                return
            for key in ("image", "images", "imageUrl", "thumbnail", "primaryView"):
                v = n.get(key)
                if isinstance(v, list) and v:
                    for item in v:
                        u = item.get("url") if isinstance(item, dict) else item
                        if isinstance(u, str) and u.startswith("http"):
                            found.append(u)
                            return
                elif isinstance(v, str) and v.startswith("http"):
                    found.append(v)
                    return
            for v in n.values():
                visit(v)
        elif isinstance(n, list):
            for v in n:
                visit(v)

    visit(node)
    return found[0] if found else ""


# Albert Heijn's product details give the label as GS1 nutrient codes:
# tradeItem.nutritionalInformation.nutrientHeaders[].nutrientDetail[], each with
# nutrientTypeCode.value ("ENER-", "FAT", ...) and quantityContained[] (value and
# measurementUnitCode.value: "kcal", "kJ", "g", "mg"), for nutrientBasisQuantity
# (100 g or ml, mostly) of the product as sold (preparationStateCode UNPREPARED).
_GS1 = {"FAT": "fat_g", "FASAT": "saturated_g", "CHOAVL": "carbs_g", "CHO-": "carbs_g",
        "SUGAR-": "sugar_g", "SUGAR": "sugar_g", "FIBTG": "fiber_g", "FIB-": "fiber_g",
        "PRO-": "protein_g", "SALTEQ": "salt_g", "NA": "sodium_mg"}
_GRAMS_PER = {"g": 1.0, "grm": 1.0, "mg": 0.001, "mgm": 0.001, "mcg": 1e-6, "mc": 1e-6}


def _code(node) -> str:
    """The ``value`` of a code object ({"value": "kcal", "label": ...}), upper case."""
    return str((node or {}).get("value") if isinstance(node, dict) else node or "").upper()


def _ah_nutrition(details: dict) -> dict[str, float]:
    """The label values per 100 g (ml) in Albert Heijn's product details, or
    {} when they have none. Energy in kcal (from kJ when that is all)."""
    return _ah_label(details)[0]


def _ah_label(details: dict) -> tuple[dict[str, float], list[str]]:
    """``_ah_nutrition`` and what that label does not say (``unsaid``)."""
    info = ((details or {}).get("tradeItem") or {}).get("nutritionalInformation") or {}
    headers = [h for h in info.get("nutrientHeaders") or [] if isinstance(h, dict)]
    if not headers:
        return {}, []
    header = next((h for h in headers if _code(h.get("preparationStateCode"))
                   == "UNPREPARED"), headers[0])
    basis = header.get("nutrientBasisQuantity") or {}
    per = _num(basis.get("value")) or 100.0
    scale = 100.0 / per if 0 < per <= 1000 else 1.0
    values: dict[str, float] = {}
    kj = None
    for line in header.get("nutrientDetail") or []:
        if not isinstance(line, dict):
            continue
        code = _code(line.get("nutrientTypeCode"))
        for amount in line.get("quantityContained") or []:
            if not isinstance(amount, dict):
                continue
            number = _num(amount.get("value"))
            unit = _code(amount.get("measurementUnitCode")).lower()
            if number is None or number < 0:
                continue
            number *= scale
            if code.startswith("ENER"):
                if unit in ("kcal", "e14"):
                    values["energy_kcal"] = number
                elif unit in ("kj", "kjo"):
                    kj = number
            elif code in _GS1 and unit in _GRAMS_PER:
                grams = number * _GRAMS_PER[unit]
                key = _GS1[code]
                values[key] = grams * 1000 if key == "sodium_mg" else grams
    missing = unsaid(values)
    whole = _whole_label(values, kj)
    return whole, missing if whole else []


# What a label is expected to say, next to its energy. Sodium follows salt and
# alcohol has its own line, so neither is ever "missing".
LABEL_KEYS = ("protein_g", "carbs_g", "sugar_g", "fat_g", "saturated_g", "fiber_g", "salt_g")
CORE_KEYS = ("protein_g", "carbs_g", "fat_g")      # without these it is half a label


def unsaid(values: dict) -> list[str]:
    """The nutrients a label (as read, before ``_whole_label`` fills it up)
    does not say: they count as 0, and the card says so instead of keeping
    quiet (18 December). [] for no label at all."""
    if not values:
        return []
    return [k for k in LABEL_KEYS if values.get(k) is None
            and not (k == "salt_g" and values.get("sodium_mg") is not None)]


def _whole_label(values: dict[str, float], kj: float | None) -> dict[str, float]:
    """What was read of a label as every nutrient per 100 g: the kcal from the
    kJ when those are all, salt and sodium from each other, 0 for what it
    doesn't say. {} without any energy: then it was no label."""
    if "energy_kcal" not in values and kj is not None:
        values["energy_kcal"] = kj / 4.184
    values.update(salt_and_sodium(values.get("salt_g", 0.0), values.get("sodium_mg", 0.0)))
    if not values.get("energy_kcal"):
        return {}
    return {k: round(values.get(k, 0.0), 3) for k in NUTRIENT_KEYS}


def _extract_nutrition(details: dict) -> dict[str, float]:
    from_ah = _ah_nutrition(details)
    if from_ah:
        return from_ah
    values = {k: 0.0 for k in NUTRIENT_KEYS}

    def visit(node):
        if isinstance(node, dict):
            label = str(node.get("name") or node.get("label") or "").lower()
            val = node.get("value") or node.get("valuePer100g") or node.get("amount")
            if label and val is not None:
                for needle, key in _LABEL_MAP:
                    if needle in label:
                        num = _num(val)
                        if num is not None:
                            values[key] = num
                        break
            for v in node.values():
                visit(v)
        elif isinstance(node, list):
            for v in node:
                visit(v)

    visit(details)
    return {**values, **salt_and_sodium(values["salt_g"], values["sodium_mg"])}


def import_product(source: str, product_id: str, title: str = "", brand: str = "",
                   image: str = "") -> ImportResult:
    if source == "off":
        return _off_import(product_id, title, brand, image)
    result = ImportResult(name=title, brand=brand, source=source,
                          product_id=product_id, image=image)
    try:
        conn = _connector(source)
        details = (_ah_details(conn, product_id) if source == "ah"
                   else conn.get_product_details(product_id))
    except Exception as exc:  # noqa: BLE001
        _CONNECTORS.pop(source, None)
        reason = _describe(exc)
        print(f"[import] {source} details failed: {reason}")
        result.warnings.append(f"Couldn't fetch details ({reason}). "
                               "Enter values manually.")
        return result

    result.values.update(_extract_nutrition(details or {}))
    if not result.image:
        result.image = _first_image(details or {})
    if source == "ah":
        shop = shop_details(details or {})
        result.price, result.price_grams = shop["price"], shop["price_grams"]
        result.image = shop["image"] or result.image          # its largest photo
        result.brand = result.brand or str(_first_key(details or {}, ("brand",)) or "")
    if not any(result.values.values()):
        result.warnings.append(
            "No nutrition fields were found for this product — please fill them in.")
    return result


# --- Albert Heijn's products, as its app reads them now ---------------------------
# With GraphQL. The older details address (supermarktconnector's get_product_details)
# is reported gone since November 2026 (gwillem/appie-go, pull request 35, where these
# headers and the price and nutrient fields come from; the other fields are in its copy
# of AH's schema). Two queries, so that a field AH drops from the label does not take
# the portion and price of a scan with it.
_AH_GRAPHQL = "https://api.ah.nl/graphql"
_AH_CLIENT = {"x-client-name": "appie-ios", "x-client-version": "9.28"}
_AH_EXTRAS = """query Product($id: Int!) {
  product(id: $id) {
    id salesUnitSize
    priceV2 { now { amount } was { amount } }
    tradeItem { contents { servingSize } }
  }
}"""
_AH_DETAILS = """query Product($id: Int!) {
  product(id: $id) {
    id title brand salesUnitSize
    priceV2 { now { amount } was { amount } }
    imagePack { large { url width height } medium { url width height } }
    tradeItem {
      contents { servingSize }
      nutritions { basisQuantity preparationState nutrients { type value } }
    }
  }
}"""


def _ah_product(conn, product_id, query: str) -> dict:
    """AH's answer to one of the queries above. Raises when there is none."""
    from supermarktconnector.ah import HEADERS
    token = conn._access_token["access_token"]
    r = requests.post(_AH_GRAPHQL,
                      headers={**HEADERS, **_AH_CLIENT, "Authorization": f"Bearer {token}"},
                      json={"query": query, "variables": {"id": int(product_id)}},
                      timeout=5)
    r.raise_for_status()
    answer = r.json()
    if answer.get("errors"):
        print(f"[import] ah product {product_id}: {str(answer['errors'])[:300]}")
    product = (answer.get("data") or {}).get("product")
    if not product:
        raise LookupError("no product in Albert Heijn's answer")
    return product


def _ah_price(product: dict) -> float | None:
    """The usual price: what it was before an offer, else what it is."""
    prices = product.get("priceV2") or {}
    return next((p for p in (_num((prices.get(when) or {}).get("amount"))
                             for when in ("was", "now")) if p), None)


def _extras_of(product: dict) -> dict:
    return {"serving_grams": _portion(_first_key(product.get("tradeItem"), ("servingSize",))),
            **_priced(_ah_price(product),
                      package_grams(str(product.get("salesUnitSize") or "")))}


def _ah_extras(conn, product_id) -> dict:
    """``{"serving_grams", "price", "price_grams"}`` of an Albert Heijn product:
    one portion, and its usual price (not an offer) for the package. 0 for what
    AH does not say, all 0 when it does not answer. Never raises: the rest of
    the scan goes on without."""
    try:
        return _extras_of(_ah_product(conn, product_id, _AH_EXTRAS))
    except Exception as exc:  # noqa: BLE001
        print(f"[import] ah extras {product_id} failed: {_describe(exc)}")
        return _extras_of({})


_AMOUNT = re.compile(r"(\d+(?:[.,]\d+)*)\s*(kJ|kcal|mg|g)\b", re.I)


def _amounts(said) -> list[tuple[float, str]]:
    """"1.690 kJ (399 kcal)" -> [(1690, "kj"), (399, "kcal")], "2,9 g" -> [(2.9, "g")].
    A dot before three digits is a thousand in kJ, kcal and mg ("1.690 kJ"), but
    not in grams ("1.125 g") or after a 0."""
    found = []
    for number, unit in _AMOUNT.findall(str(said or "")):
        unit = unit.lower()
        if unit != "g" and re.fullmatch(r"[1-9]\d{0,2}\.\d{3}", number):
            number = number.replace(".", "")
        value = _num(number)
        if value is not None:
            found.append((value, unit))
    return found


def _ah_headers(product: dict) -> list[dict]:
    """AH's nutrition tables in the shape ``_ah_label`` reads. One that does not
    say per how much it is, is left out: its numbers would be a guess."""
    headers = []
    for table in (product.get("tradeItem") or {}).get("nutritions") or []:
        basis = re.search(r"\d+(?:[.,]\d+)?", str(table.get("basisQuantity") or ""))
        if not basis:
            print(f"[import] ah label of {product.get('id')} without a basis: "
                  f"{table.get('basisQuantity')!r}")
            continue
        state = str(table.get("preparationState") or "").strip().upper()
        headers.append({
            "nutrientBasisQuantity": {"value": basis.group().replace(",", ".")},
            "preparationStateCode": {"value": "UNPREPARED" if state.startswith(
                ("UNPREP", "ONBER")) else state},
            "nutrientDetail": [
                {"nutrientTypeCode": {"value": line.get("type")},
                 "quantityContained": [{"value": value, "measurementUnitCode": {"value": unit}}
                                       for value, unit in _amounts(line.get("value"))]}
                for line in table.get("nutrients") or []]})
    return headers


def _ah_details(conn, product_id) -> dict:
    """An Albert Heijn product's details: from GraphQL, put in the shape of the
    older address so that everything that reads those stays as it is (with the
    portion and price as ``extras``), else from that older address. Raises
    what the older one raises when neither answers."""
    try:
        product = _ah_product(conn, product_id, _AH_DETAILS)
        return {"productCard": {"webshopId": str(product_id), "title": product.get("title"),
                                "brand": product.get("brand"),
                                "salesUnitSize": product.get("salesUnitSize"),
                                "priceBeforeBonus": _ah_price(product),
                                "images": product.get("imagePack") or []},
                "tradeItem": {"nutritionalInformation": {
                    "nutrientHeaders": _ah_headers(product)}},
                "extras": _extras_of(product)}
    except Exception as exc:  # noqa: BLE001
        print(f"[import] ah details {product_id} failed: {_describe(exc)}")
    return conn.get_product_details(product_id) or {}


# --- a shop's product page ------------------------------------------------------
# Albert Heijn's, through its (unofficial) app API, which may refuse a hosted
# server like the importer: the photo, the price, the package size and the label.
# The pages of the other shops are read in ``shops.py``.
_SIZE = re.compile(r"(?:(\d+)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)\s*(kg|kilogram|kilo|g|gr|gram|l|"
                   r"liter|litre|cl|ml|milliliter)\b", re.I)
_SIZE_GRAMS = {"kg": 1000, "kilogram": 1000, "kilo": 1000, "g": 1, "gr": 1, "gram": 1,
               "l": 1000, "liter": 1000, "litre": 1000, "cl": 10, "ml": 1, "milliliter": 1}


def package_grams(size: str) -> float | None:
    """Grams (ml) in a package from what the shop writes: "255 g" 255,
    "1,5 kg" 1500, "6 x 330 ml" 1980. None for "per stuk" and the like."""
    found = _SIZE.search(size or "")
    if not found:
        return None
    count = int(found.group(1)) if found.group(1) else 1
    amount = float(found.group(2).replace(",", "."))
    grams = count * amount * _SIZE_GRAMS[found.group(3).lower()]
    return round(grams, 1) if 0 < grams <= 50_000 else None


def _portion(said) -> float:
    """Grams (ml) in one portion from what a source says: 6, "6", "6 gram",
    "1 koekje (17,5 g)". 0 when it gives no weight ("1 stuk") or an odd one."""
    text = str(said or "").strip()
    plain = re.fullmatch(r"\d+(?:[.,]\d+)?", text)
    grams = float(text.replace(",", ".")) if plain else package_grams(text) or 0.0
    return round(grams, 1) if 0 < grams <= 2000 else 0.0


def _largest_image(node) -> str:
    """The widest picture in the shop's answer (it lists several sizes)."""
    best: tuple[int, str] = (-1, "")

    def visit(n) -> None:
        nonlocal best
        if isinstance(n, dict):
            url, width = n.get("url"), _num(n.get("width"))
            if isinstance(url, str) and url.startswith("http") and width is not None \
                    and width > best[0]:
                best = (int(width), url)
            for v in n.values():
                visit(v)
        elif isinstance(n, list):
            for v in n:
                visit(v)
    visit(node)
    return best[1] or _first_image(node)


def _first_key(node, keys: tuple[str, ...]):
    """The first value under one of ``keys`` (in that order), anywhere."""
    for key in keys:
        stack = [node]
        while stack:
            n = stack.pop(0)
            if isinstance(n, dict):
                if n.get(key) not in (None, ""):
                    return n[key]
                stack.extend(n.values())
            elif isinstance(n, list):
                stack.extend(n)
    return None


_NOTHING = {"shop": "", "brand": "", "image": "", "price": 0.0, "price_grams": 0.0,
            "size": "", "values": {}, "missing": [], "name": "", "error": None}


def _priced(price: float | None, grams: float | None) -> dict:
    """``price`` and ``price_grams``, or 0 for both when either is missing: a
    price says nothing without the weight it is for ("per stuk")."""
    if not price or not grams or not 0 < price < 1000:
        return {"price": 0.0, "price_grams": 0.0}
    return {"price": round(price, 2), "price_grams": grams}


def shop_details(details: dict) -> dict:
    """``{"brand", "image", "price", "price_grams", "size", "values", "missing",
    "name"}`` from Albert Heijn's product details: the largest photo, the usual
    price (not a temporary offer) in euros, the grams (ml) that price is for,
    the label values per 100 g ({} when it has none) with what that label does
    not say, and what AH calls the product. Missing ones are empty or 0."""
    price = _num(_first_key(details, ("priceBeforeBonus", "currentPrice", "price")))
    size = str(_first_key(details, ("salesUnitSize", "unitSize", "packageSize")) or "")
    values, missing = _ah_label(details)
    card = (details or {}).get("productCard") if isinstance(details, dict) else None
    return {"brand": str(_first_key(details, ("brand",)) or ""),
            "image": _largest_image(details), "size": size,
            **_priced(price, package_grams(size)), "values": values, "missing": missing,
            "name": shop_name(str((card or {}).get("title") or ""))}


_SIZE_BEHIND = re.compile(
    r"[\s,]+(?:\d+\s*x\s*)?\d+(?:[.,]\d+)?\s*(?:g|gr|gram|kg|kilo|ml|cl|l|liter|stuks?)\.?$",
    re.I)


def shop_name(title: str) -> str:
    """What the shop calls a product, as a food's name: without the package
    size behind it ("Turks brood 500g" is "Turks brood")."""
    name = " ".join((title or "").split())
    return (_SIZE_BEHIND.sub("", name) or name)[:120]


# What is left of a name without its brand must say what the food is: "Zero" of
# "Coca-Cola Zero" does not, and neither does "Melk" of a chocolate bar.
_KIND_ONLY = frozenset(
    "zero sugar free suikervrij light lite max diet regular original originals origineel "
    "classic classics naturel natural melk milk puur dark wit white extra mild ultra energy "
    "pils pilsener bier beer drink the de het no geen cherry lemon lime vanille vanilla mini maxi xl".split())
_SHORT_BRANDS = {"ah": "albert heijn", "albert heijn": "ah"}


def _folded(text: str) -> str:
    """``text`` in lower case without accents, letter for letter as long."""
    plain = (unicodedata.normalize("NFKD", c)[0].lower()[:1] or c for c in text)
    return "".join("'" if c in "\u2018\u2019`\u00b4" else c for c in plain)


def own_name(name: str, brand: str) -> str:
    """A food's name without its brand in front or behind: "Zespri Kiwi
    sungold" of Zespri is "Kiwi sungold" (Jesse, 29 December: the brand has a
    place of its own). It stays when the food would have no name of its own
    left: "Snickers", "Coca-Cola Zero"."""
    name = " ".join((name or "").split())
    folded = _folded(name)
    brands = {_folded(" ".join(b.split())) for b in [brand or "", *(brand or "").split(",")]}
    brands |= {_SHORT_BRANDS[b] for b in brands if b in _SHORT_BRANDS}
    for known in sorted((b for b in brands if len(b) > 1), key=len, reverse=True):
        words = re.escape(known)
        front = re.match(rf"{words}[\u00ae\u2122]?(?:\s*[:,|\u00b7]\s*|\s+(?:[-\u2013]\s+)?)", folded)
        behind = re.search(rf"(?:\s*[,|\u00b7(\[]\s*|\s+(?:[-\u2013]\s+)?)(?:(?:van|by)\s+)?"
                           rf"{words}[\u00ae\u2122]?\s*[)\]]?$", folded)
        rest = (name[front.end():] if front else name[:behind.start()] if behind else "").strip()
        left = re.findall(r"[a-z]+", _folded(rest))
        if (not left or all(w in _KIND_ONLY for w in left)
                or re.match(r"(?:&|\+|en\b|and\b|van\b|met\b)", _folded(rest))):
            continue
        return rest[0].upper() + rest[1:] if name[0].isupper() else rest
    return name


def shop_page(url: str) -> dict:
    """What an Albert Heijn product page shows besides the values, from AH's
    app API: ``{"shop", "brand", "image", "price", "price_grams", "size",
    "values", "error"}``. ``error`` says why there is nothing (not such a page,
    or the shop refused). Never raises."""
    known = re.search(r"\bah\.(?:nl|be)/producten/product/wi(\d+)", url or "", re.I)
    if not known:
        return {**_NOTHING, "error": "not a product page of Albert Heijn"}
    source, product_id = "ah", known.group(1)
    try:
        details = _ah_details(_connector(source), product_id)
    except Exception as exc:  # noqa: BLE001
        _CONNECTORS.pop(source, None)
        reason = _describe(exc)
        print(f"[import] {source} product page {product_id} failed: {reason}")
        return {**_NOTHING, "shop": source, "error": reason}
    return {**_NOTHING, "shop": source, **shop_details(details or {})}


# --- Albert Heijn's range, for the chat ---------------------------------------------
# When he names Albert Heijn, the chat's product search asks AH itself first: its
# search, then the details of the first few hits (in parallel), for the label
# values, the photo and the price, all from AH and none from the model.
_AH_WORDS = re.compile(r"\b(albert[\s-]*heijn|appie|ah)\b", re.I)
AH_DETAILS = 3


def without_ah(query: str) -> str:
    """The query without the shop's name: AH's own search looks for products,
    and "albert heijn alpaca cola" finds less than "alpaca cola"."""
    rest = re.sub(r"\b(van|bij|de|der)\b", " ", _AH_WORDS.sub(" ", query or ""), flags=re.I)
    return " ".join(rest.split()) or (query or "").strip()


def ah_products(query: str, limit: int = AH_DETAILS) -> dict:
    """Products from Albert Heijn's range with their label values, for the
    chat: ``{"hits": [{"barcode" ("ah-<id>"), "shop_id", "name", "brand",
    "image", "per_100g", "missing", "price", "price_grams", "size", "shop",
    "values_from"}],
    "error"}``. Hits without label values (bundles, loose fruit) are left
    out. Never raises."""
    query = without_ah(query)
    if not query:
        return {"hits": [], "error": None}
    try:
        conn = _connector("ah")
        raw = conn.search_products(query=query, size=limit * 2, page=0)
    except Exception as exc:  # noqa: BLE001
        _CONNECTORS.pop("ah", None)
        reason = _describe(exc)
        print(f"[import] ah search for the chat failed: {reason}")
        return {"hits": [], "error": reason}
    found = [p for p in (raw.get("products") if isinstance(raw, dict) else None) or []
             if isinstance(p, dict) and p.get("webshopId")
             and str(p.get("isVirtualBundle")).lower() != "true"][:limit]

    def details(product: dict):
        try:
            return _ah_details(conn, product["webshopId"])
        except Exception as exc:  # noqa: BLE001
            print(f"[import] ah details {product['webshopId']} failed: {_describe(exc)}")
            return None

    with ThreadPoolExecutor(max_workers=max(1, len(found))) as pool:
        answers = list(pool.map(details, found))
    hits = []
    for product, answer in zip(found, answers):
        shop = shop_details(answer or {})
        if not shop["values"]:
            continue
        if not (shop["price"] and shop["price_grams"]):     # the search hit has them too
            shop.update({k: v for k, v in shop_details(product).items()
                         if k in ("price", "price_grams", "size")})
        card = (answer or {}).get("productCard") or {}
        hits.append({"barcode": f"ah-{product['webshopId']}",
                     "shop_id": str(product["webshopId"]),
                     "name": str(card.get("title") or product.get("title") or ""),
                     "brand": str(card.get("brand") or product.get("brand") or ""),
                     "image": shop["image"] or _first_image(product),
                     "per_100g": shop["values"], "missing": shop["missing"],
                     "price": shop["price"],
                     "price_grams": shop["price_grams"], "size": shop["size"],
                     "shop": "Albert Heijn", "values_from": "ah"})
    return {"hits": hits, "error": None}


# --- Open Food Facts ---------------------------------------------------------
def _off_search(query: str, limit: int = 12) -> dict:
    try:
        r = requests.get(
            _OFF_SEARCH,
            params={"q": query, "page_size": limit,
                    "fields": "code,product_name,brands,"
                              "image_front_small_url,image_front_url"},
            headers={"User-Agent": _OFF_UA}, timeout=12)
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        reason = _describe(exc)
        print(f"[import] Open Food Facts search failed: {reason}")
        return {"hits": [], "error": reason}
    hits = []
    for p in data.get("hits", []):
        name = (p.get("product_name") or "").strip()
        if not name or not p.get("code"):
            continue
        brand = p.get("brands") or ""
        if isinstance(brand, list):
            brand = ", ".join(brand)
        hits.append({
            "id": str(p["code"]),
            "title": name,
            "brand": brand,
            # the 400 px front: the 200 px one became a blurry tile
            "image": p.get("image_front_url") or p.get("image_front_small_url") or "",
        })
    return {"hits": hits, "error": None}


def off_products(query: str, limit: int = 5, details: int = 3) -> dict:
    """Products on Open Food Facts with their label values, for the chat:
    ``{"hits": [{"barcode", "name", "brand", "image", "per_100g", "missing"}],
    "error"}`` (``missing``: what it does not say of the product, 0 in the values).
    The search asks for the nutriments too; a hit that comes without them is
    looked up one by one (at most ``details`` of them). Hits without any
    values are left out. Never raises."""
    query = (query or "").strip()
    if not query:
        return {"hits": [], "error": None}
    try:
        r = requests.get(
            _OFF_SEARCH,
            params={"q": query, "page_size": limit,
                    "fields": "code,product_name,brands,image_front_url,"
                              "image_front_small_url,nutriments"},
            headers={"User-Agent": _OFF_UA}, timeout=12)
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        reason = _describe(exc)
        print(f"[import] Open Food Facts search failed: {reason}")
        return {"hits": [], "error": reason}
    hits, looked_up = [], 0
    for p in (data.get("hits") or [])[:limit]:
        name = (p.get("product_name") or "").strip()
        code = str(p.get("code") or "")
        if not name or not code:
            continue
        brand = p.get("brands") or ""
        if isinstance(brand, list):
            brand = ", ".join(brand)
        image = p.get("image_front_url") or p.get("image_front_small_url") or ""
        values = _map_off_nutriments(p.get("nutriments") or {})
        missing = _off_unsaid(p.get("nutriments") or {})
        if not any(values.values()) and looked_up < details:
            looked_up += 1
            found = _off_import(code, name, brand, image)
            values, image, missing = found.values, found.image or image, []
        if not any(values.values()):
            continue
        hits.append({"barcode": code, "name": name, "brand": brand,
                     "image": image, "per_100g": values,
                     "missing": missing})
    return {"hits": hits, "error": None}


def _f(nutriments: dict, key: str, mult: float = 1.0) -> float:
    v = nutriments.get(key)
    n = _num(v)
    return round(n * mult, 3) if n is not None else 0.0


def _map_off_nutriments(n: dict) -> dict:
    energy = n.get("energy-kcal_100g")
    if energy is None and n.get("energy_100g") is not None:  # only kJ available
        kj = _num(n.get("energy_100g"))
        energy = (kj / 4.184) if kj is not None else None
    return {
        "energy_kcal": round(_num(energy) or 0.0, 1),
        "protein_g": _f(n, "proteins_100g"),
        "carbs_g": _f(n, "carbohydrates_100g"),
        "sugar_g": _f(n, "sugars_100g"),
        "fat_g": _f(n, "fat_100g"),
        "saturated_g": _f(n, "saturated-fat_100g"),
        "fiber_g": _f(n, "fiber_100g"),
        # OFF's sodium is in grams; it may give only one of the two
        **salt_and_sodium(_f(n, "salt_100g"), _f(n, "sodium_100g", 1000.0)),
    }


_OFF_KEYS = {"protein_g": "proteins_100g", "carbs_g": "carbohydrates_100g",
             "sugar_g": "sugars_100g", "fat_g": "fat_100g",
             "saturated_g": "saturated-fat_100g", "fiber_g": "fiber_100g",
             "salt_g": "salt_100g", "sodium_mg": "sodium_100g"}


def _off_unsaid(n: dict) -> list[str]:
    """What Open Food Facts does not say of a product (``unsaid``)."""
    return unsaid({key: n.get(theirs) for key, theirs in _OFF_KEYS.items()} if n else {})


def _off_import(code: str, title: str = "", brand: str = "",
                image: str = "") -> ImportResult:
    result = ImportResult(name=title, brand=brand, source="off",
                          product_id=code, image=image)
    try:
        r = requests.get(
            _OFF_PRODUCT.format(code=code),
            params={"fields": "product_name,brands,nutriments,serving_quantity,serving_size,"
                              "image_front_url,image_url"},
            headers={"User-Agent": _OFF_UA}, timeout=12)
        if r.status_code == 404:     # how Open Food Facts says "no such product"
            data = {}
        else:
            r.raise_for_status()
            data = r.json()
    except Exception as exc:  # noqa: BLE001
        reason = _describe(exc)
        print(f"[import] Open Food Facts details failed: {reason}")
        result.warnings.append(f"Couldn't fetch details ({reason}). "
                               "Enter values manually.")
        return result
    prod = data.get("product") or {}
    if not result.name:
        result.name = prod.get("product_name") or title
    if not result.brand:
        result.brand = prod.get("brands") or brand
    if not result.image:
        result.image = prod.get("image_front_url") or prod.get("image_url") or ""
    result.values.update(_map_off_nutriments(prod.get("nutriments") or {}))
    result.serving_grams = _portion(prod.get("serving_quantity")) or _portion(
        prod.get("serving_size"))
    if not any(result.values.values()):
        result.warnings.append(
            "No nutrition on file for this product — please fill it in.")
    return result


# --- photos -------------------------------------------------------------------
_OFF_IMAGES = "https://images.openfoodfacts.org/images/products/"
MAX_PHOTOS = 12
_LABEL_SHOTS = ("ingredients", "nutrition", "packaging")    # not for a tile


def off_folder(code: str) -> str:
    """Where Open Food Facts keeps a product's photos: a code longer than 8
    digits is padded to 13 and split 3/3/3/rest (343/566/076/8163)."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) <= 8:
        return code
    code = code.zfill(13)
    return f"{code[:3]}/{code[3:6]}/{code[6:9]}/{code[9:]}"


def _photo(code: str, key: str, rev=None) -> dict:
    """A photo as the chooser shows it: ``thumb`` (400 px) for the grid and for
    Claude, ``full`` for the food. ``rev`` makes it a selected photo (front_nl),
    cropped by Open Food Facts; without it, a photo as uploaded."""
    base = _OFF_IMAGES + off_folder(code) + "/"
    if rev is None:
        return {"key": key, "thumb": f"{base}{key}.400.jpg", "full": f"{base}{key}.jpg"}
    return {"key": key, "thumb": f"{base}{key}.{rev}.400.jpg",
            "full": f"{base}{key}.{rev}.full.jpg"}


def off_photo_list(code: str, images: dict) -> list[dict]:
    """The photos worth offering for a tile, from a product's ``images``
    field: its selected front photos first (Dutch and English before other
    languages), then the other uploads, newest first. Uploads that were
    chosen as the ingredients, nutrition or packaging photo are left out:
    those show a label, not the product. At most MAX_PHOTOS."""
    if not isinstance(images, dict):
        return []
    if "uploaded" in images or "selected" in images:        # the API's newer shape
        flat = dict(images.get("uploaded") or {})
        for kind, langs in (images.get("selected") or {}).items():
            for lang, entry in (langs or {}).items():
                flat[f"{kind}_{lang}"] = entry
        images = flat
    fronts, label_ids, uploads = [], set(), []
    for key, entry in images.items():
        if not isinstance(entry, dict):
            continue
        if key.isdigit():
            uploads.append(key)
            continue
        kind, _, lang = key.partition("_")
        if kind == "front" and entry.get("rev") is not None:
            fronts.append((0 if lang in ("nl", "en") else 1, lang, key, entry["rev"]))
        elif kind in _LABEL_SHOTS and entry.get("imgid") is not None:
            label_ids.add(str(entry["imgid"]))
    out = [_photo(code, key, rev) for _, _, key, rev in sorted(fronts)]
    for key in sorted(uploads, key=int, reverse=True):
        if key not in label_ids:
            out.append(_photo(code, key))
    return out[:MAX_PHOTOS]


def off_photos(code: str) -> dict:
    """``{"photos": [...], "error": None}`` for the product with this barcode
    on Open Food Facts (see ``off_photo_list``), or an empty list and the
    reason. Never raises."""
    try:
        r = requests.get(_OFF_PRODUCT.format(code=code),
                         params={"fields": "code,images"},
                         headers={"User-Agent": _OFF_UA}, timeout=12)
        if r.status_code == 404:
            return {"photos": [], "error": None}
        r.raise_for_status()
        prod = r.json().get("product") or {}
    except Exception as exc:  # noqa: BLE001
        reason = _describe(exc)
        print(f"[import] Open Food Facts photos failed: {reason}")
        return {"photos": [], "error": reason}
    return {"photos": off_photo_list(prod.get("code") or code, prod.get("images")),
            "error": None}


def off_photo_search(query: str) -> dict:
    """For a food without a barcode: the front photos of the products Open
    Food Facts finds for ``query`` (its name and brand), each with the
    product's name. Same shape as ``off_photos``. Never raises."""
    found = _off_search(query, limit=MAX_PHOTOS)
    photos = []
    for hit in found["hits"]:
        url = hit.get("image") or ""
        if url:
            photos.append({"key": hit["id"], "thumb": url,
                           "full": url.replace(".400.jpg", ".full.jpg"),
                           "title": " · ".join(x for x in (hit["title"], hit["brand"]) if x)})
    return {"photos": photos, "error": found["error"]}


# --- photos from the web -------------------------------------------------------
_OPENVERSE = "https://api.openverse.org/v1/images/"
_COMMONS = "https://commons.wikimedia.org/w/api.php"
WEB_PHOTOS = 6
_PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp")


def _credit(*parts) -> str:
    return " · ".join(str(p).strip() for p in parts if p and str(p).strip())[:120]


def _quick_thumb(url: str, fallback: str) -> str:
    """A small version of a photo straight from where it lives, because
    Openverse's own thumbnail service resizes on request and is slow: Flickr's
    500 px size, or Wikimedia's 400 px one. Anything else: ``fallback``."""
    flickr = re.match(r"(https://live\.staticflickr\.com/\d+/\d+_[0-9a-f]+)(_[a-z])?\.jpg$", url)
    if flickr:
        return flickr.group(1) + ".jpg"
    wiki = re.match(r"(https://upload\.wikimedia\.org/wikipedia/commons)/(\w/\w\w)/([^/]+)$", url)
    if wiki and not wiki.group(3).lower().endswith((".svg", ".tif", ".tiff")):
        return f"{wiki.group(1)}/thumb/{wiki.group(2)}/{wiki.group(3)}/400px-{wiki.group(3)}"
    return fallback


def openverse_photos(query: str, limit: int = WEB_PHOTOS) -> dict:
    """Photos with an open licence that allows changes (we crop them), from
    Openverse (Flickr, Wikimedia Commons and more). Same shape as
    ``off_photos``, plus ``source`` and ``credit``. Never raises."""
    try:
        r = requests.get(_OPENVERSE, params={
            "q": query, "page_size": limit, "license_type": "modification",
            "extension": "jpg,png,webp", "mature": "false"},
            headers={"User-Agent": _OFF_UA}, timeout=(3, 6))
        r.raise_for_status()
        results = r.json().get("results") or []
    except Exception as exc:  # noqa: BLE001
        return {"photos": [], "error": _describe(exc)}
    photos = []
    for hit in results:
        url = hit.get("url") or ""
        if not url:
            continue
        kind = str(hit.get("license") or "").lower()
        licence = ("Public domain" if kind == "pdm" else "CC0" if kind == "cc0" else
                   f"CC {kind.upper()} {hit.get('license_version') or ''}".strip()
                   if kind else "")
        photos.append({"key": f"ov:{hit.get('id')}",
                       "thumb": _quick_thumb(url, hit.get("thumbnail") or url),
                        "full": url, "source": "openverse",
                        "title": _credit(hit.get("title")),
                        "credit": _credit(hit.get("creator"), licence),
                        "page": hit.get("foreign_landing_url") or ""})
    return {"photos": photos[:limit], "error": None}


def commons_photos(query: str, limit: int = WEB_PHOTOS) -> dict:
    """Photos from Wikimedia Commons (all freely licensed), for when
    Openverse is out of reach. Same shape. Never raises."""
    try:
        r = requests.get(_COMMONS, params={
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6,
            "gsrlimit": limit * 2, "prop": "imageinfo",
            "iiprop": "url|mime|extmetadata", "iiurlwidth": 800},
            headers={"User-Agent": _OFF_UA}, timeout=(3, 6))
        r.raise_for_status()
        pages = (r.json().get("query") or {}).get("pages") or {}
    except Exception as exc:  # noqa: BLE001
        return {"photos": [], "error": _describe(exc)}
    photos = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        if info.get("mime") not in _PHOTO_TYPES:
            continue
        full = info.get("thumburl") or info.get("url") or ""
        if not full:
            continue
        meta = info.get("extmetadata") or {}
        artist = re.sub(r"<[^>]+>", "", str((meta.get("Artist") or {}).get("value") or ""))
        licence = str((meta.get("LicenseShortName") or {}).get("value") or "")
        title = str(page.get("title") or "").removeprefix("File:").rsplit(".", 1)[0]
        photos.append({"key": f"wc:{page.get('pageid')}",
                       "thumb": full.replace("/800px-", "/400px-"), "full": full,
                       "source": "commons", "title": _credit(title),
                       "credit": _credit(artist, licence),
                       "page": info.get("descriptionurl") or ""})
    return {"photos": photos[:limit], "error": None}


def web_photos(query: str, limit: int = WEB_PHOTOS) -> dict:
    """Freely licensed photos of ``query`` (best in English): Openverse,
    else Wikimedia Commons. Never raises."""
    found = openverse_photos(query, limit)
    if found["photos"]:
        return found
    other = commons_photos(query, limit)
    return other if other["photos"] or not found["error"] else found


# --- barcodes -----------------------------------------------------------------
def clean_barcode(text) -> str | None:
    """The digits of a product barcode (EAN-13, EAN-8, UPC-A or a 14-digit
    case code) when its check digit is right, else None. Spaces and dashes
    are ignored, so a number typed from the pack works too."""
    digits = "".join(ch for ch in str(text or "") if ch.isdigit())
    if any(not (ch.isdigit() or ch in " -") for ch in str(text or "").strip()):
        return None
    if len(digits) not in (8, 12, 13, 14):
        return None
    # every such code: weights 3,1,3,1... counted from the digit before the last
    total = sum(int(ch) * (3 if i % 2 == 0 else 1)
                for i, ch in enumerate(reversed(digits[:-1])))
    return digits if (10 - total % 10) % 10 == int(digits[-1]) else None


def barcode_lookup(code: str) -> ImportResult:
    """The product behind a barcode, from Open Food Facts. Never raises: an
    unknown code comes back as an empty result with a warning that says so."""
    result = _off_import(code)
    if not result.name and not any(result.values.values()) and not any(
            "Couldn't fetch" in w for w in result.warnings):
        # One plain message: "no nutrition on file" would only repeat it.
        result.warnings = [f"Open Food Facts has no product with barcode {code}. "
                           "Fill it in by hand."]
    return result


def _ah_hit(raw) -> dict | None:
    """The product in AH's answer to a barcode: the product itself, or the
    first of a list of them, whichever way it comes; None when there is none."""
    if isinstance(raw, dict) and raw.get("webshopId"):
        return raw
    listed = raw.get("products") if isinstance(raw, dict) else raw
    if isinstance(listed, list):
        return next((p for p in listed if isinstance(p, dict) and p.get("webshopId")),
                    None)
    return None


def ah_by_barcode(code: str, *, label: bool = True) -> ImportResult:
    """The product behind a barcode at Albert Heijn, from its app API: the
    exact product with that barcode (AH's own scanner look-up), never one
    found by its name. With its usual price (and the grams it is for) and its
    portion. ``values`` are its label per 100 g (``missing``: what
    that label does not say, 0 in ``values``), all 0 when AH has no label for
    it or with ``label`` False (then it is not asked); ``name`` empty when AH
    does not sell it. Never raises: a refusal or a
    time-out is a warning, and the result is empty."""
    result = ImportResult(source="ah")
    try:
        conn = _connector("ah")
        hit = _ah_hit(conn.get_product_by_barcode(code))
    except Exception as exc:  # noqa: BLE001
        if getattr(getattr(exc, "response", None), "status_code", None) == 404:
            return result                  # how AH says "not in our range"
        _CONNECTORS.pop("ah", None)
        reason = _describe(exc)
        print(f"[import] ah barcode {code} failed: {reason}")
        result.warnings.append(f"Albert Heijn could not be asked ({reason}).")
        return result
    if not hit:
        return result
    details = {}
    if label:
        try:
            details = _ah_details(conn, hit["webshopId"])
        except Exception as exc:  # noqa: BLE001 - the hit still has the name and the price
            print(f"[import] ah details {hit['webshopId']} failed: {_describe(exc)}")
    shop, found = shop_details(details), shop_details(hit)
    card = details.get("productCard") or {}
    result.product_id = str(hit["webshopId"])
    result.name = shop["name"] or shop_name(str(hit.get("title") or ""))
    result.brand = str(card.get("brand") or hit.get("brand") or shop["brand"] or "")
    result.image = shop["image"] or found["image"]
    extras = (details.get("extras") or _extras_of({})) if label else _ah_extras(
        conn, hit["webshopId"])
    priced = next((p for p in (extras, shop, found) if p["price"]), found)
    result.price, result.price_grams = priced["price"], priced["price_grams"]
    result.serving_grams = extras["serving_grams"]
    if shop["values"]:
        result.values.update(shop["values"])
        result.missing = list(shop["missing"])
    return result
