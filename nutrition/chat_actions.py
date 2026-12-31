"""What the assistant may *propose* to change. It never changes anything.

Six tools, and none of them writes:

- ``propose_log``: the model names foods and amounts for a day. ``check``
  validates it and turns it into a proposal the chat panel shows as a card;
  only the user's tap on "Add" writes, through ``NutritionDB.add_entries``.
- ``propose_food``: the model fills in a new food (from a label the user typed,
  or an estimate it says is one). ``check_food`` validates it; the panel opens
  the ordinary food form with those values, and only the user's Save there
  writes, through ``NutritionDB.upsert_food``.
- ``propose_changes``: the model names entries already logged and what
  becomes of them (a new amount, another day, out, eaten). ``check_changes``
  validates it; the panel shows each change, and only "Apply" writes,
  through ``NutritionDB.apply_entry_changes``.
- ``propose_meal``: a recipe made of library foods. ``check_meal`` validates
  it; the panel opens the meal builder filled in, and only its Save writes,
  through ``NutritionDB.save_meal``.
- ``propose_remember``: one line to remember for later conversations.
  ``check_remember`` validates it; only his tap adds it to "About you"
  (``settings.remember``).
- ``propose_photo``: a photo he sent as the picture of a food on a card in
  this conversation. ``check_photo`` validates it; on a card that is still
  open the panel puts it there at once (nothing is saved yet), for a food in
  his log or library only his tap writes (``NutritionDB.set_food_photo``).

So a mistake by the model costs one tap on "Cancel", never a wrong entry or a
wrong food.

Kept apart from ``assistant.py`` on purpose: that file is the read-only
look-ups, and a test fails if a write ever appears in it.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urlparse

from . import chat_photos, clock
from .db import NutritionDB, _nocase, today_iso, variation_label
from .importer import CORE_KEYS, LABEL_KEYS, own_name, unsaid
from .nutrients import BY_KEY, NUTRIENT_KEYS, salt_and_sodium
from .shops import SHOPS, shop_of

MAX_ITEMS = 12
MAX_GRAMS = 10_000.0
MAX_TIMES = 100          # of one thing on a card, as many as a count he names
MAX_DAYS_BACK = 366
FOOD_VALUES = [k for k in NUTRIENT_KEYS if k != "sodium_mg"]   # sodium follows salt
PER_100G = {"type": "object",
            "description": "Nutrients per 100 g (or 100 ml). Alcohol in grams of "
                           "pure alcohol (ABV% x 0.789).",
            "properties": {k: {"type": "number"} for k in FOOD_VALUES}}

# "off": filled in by the app from a barcode (Open Food Facts); a shop: from that
# shop itself (Albert Heijn's range, or the product's page); "earlier": from a
# food he logged just once before (same_as)
VALUES_FROM = ("him", "web", "off", *SHOPS)


def from_the_shop(values_from, missing=()) -> bool:
    """Whether a new food's values are the supermarket's own label, copied by
    the app itself from the shop's page or app (``chat._from_products``,
    ``_from_pages``): no model read or guessed them. Such a food starts as
    checked ("I've checked this product's data", ``verified``; 18 December).
    Not Open Food Facts (anyone fills it in, and what is missing there is 0
    here) and not "web" (numbers Claude read on a page, which can be cut off).
    Not either a label that lacks protein, carbs or fat (``missing``): that is
    half a label, or one the app could not read whole."""
    return (isinstance(values_from, str) and values_from in SHOPS
            and not set(missing or ()) & set(CORE_KEYS))


def _missing(value) -> list[str]:
    """What a label does not say, as the app put it on a call: only keys a
    label can have, in their usual order."""
    given = value if isinstance(value, (list, tuple)) else ()
    return [k for k in LABEL_KEYS if k in given]


def missing_text(item: dict) -> str:
    """The line on a card for what a new food's label or page does not say:
    those values count as 0, and he should know (18 December). "" when it
    says everything, and for his own values and estimates."""
    missing = _missing(item.get("missing"))
    if not missing:
        return ""
    where = "page" if item.get("values_from") == "web" else "label"
    return (f"Not on the {where}, counted as 0: "
            + ", ".join(BY_KEY[k].label.lower() for k in missing))
# Which of the photos he sent may become a new food's picture: a photo of just
# its label may not (the panel finds one online instead).
PHOTO_NUMBER = {"type": "integer",
                "description": "For every food, when photos came along: the number of "
                               "the photo that shows what he had (the food itself, "
                               "the front of its package, a plate with it on). It "
                               "becomes a new food's picture, also when its values "
                               "come from a product you looked up; for a food from "
                               "his library it is the picture of this one entry. A "
                               "single photo is number 1. 0 when they show only its "
                               "label (nutrition values, ingredients) or something "
                               "else."}

BARCODE = {"type": "string",
           "description": "The barcode of a product found with search_products, as it "
                          "stands there. When he names a shop: that shop's own."}
LABEL_BARCODE = {"type": "string",
                 "description": "Next to barcode, for a shop that shows no label (the "
                                "note of search_products says so): the same product's "
                                "barcode at Open Food Facts, for its label values."}

OWN_NAME = ("What it is, without its brand (that goes in brand), the shop or the "
            "package size: 'Kiwi gold', never 'Zespri Kiwi gold'; 'Evergreen "
            "krentenbiscuits', never '… (Jumbo)' or '… 225 g'.")
BRAND = {"type": "string",
         "description": "The brand on its package, if it has one (Liga, Calvé). The "
                        "shop's name only when it is the shop's own brand."}
BRAND_IS_NAME = {"type": "boolean",
                 "description": "true only when the brand is what this product is "
                                "called, so it has no other name: Coca-Cola Zero, Red "
                                "Bull, Snickers, Hertog Jan Pils. The name then keeps "
                                "it. Not for a kiwi of Zespri or a yoghurt of Arla: "
                                "the app takes the brand out of those names."}

VARIATION_OF = {"type": "integer",
                "description": "When this new food is another kind of one of his "
                               "products (another brand, flavour or size of it, as a "
                               "Barebells bar is of his product Eiwitreep): that "
                               "product's variation_of from search_foods (on a food "
                               "of it, or in his_products). The card then offers to "
                               "save it as a variation of that product. Leave it out "
                               "when none of his products is the same kind of thing."}
VARIATION_OF_FOOD = {"type": "integer",
                     "description": "The same, when what it is another kind of is not a "
                                    "product but one food in his library (a hit of "
                                    "search_foods without variation_of: his 'Kiwi' when "
                                    "this is a gold kiwi): that food's food_id. The card "
                                    "then offers one product that holds both. Give "
                                    "product_name with it. Not for a dish that only has "
                                    "that food in it (a kiwi smoothie)."}
PRODUCT_NAME = {"type": "string",
                "description": "With variation_of_food: the general name that covers "
                               "both, in his language ('Kiwi', 'Pindakaas')."}

NOTE = {"type": "string",
        "description": "One or two short lines for him, in the language he writes "
                       "in, shown with the card as your answer: what you assumed "
                       "(a weight, a portion, which variant) and, when an answer "
                       "would change the card, one question. Not a list of what "
                       "is on the card: he sees that. No nutrient numbers and "
                       "nothing about which values a page had or lacked: the app "
                       "may fill in the shop's own label, and the card says where "
                       "its values come from and what is missing. Never say "
                       "anything is logged, added, changed or saved: it is not "
                       "until he taps."}

PROPOSE_LOG = {
    "name": "propose_log",
    "description": (
        "Propose foods to add to the food log. This saves NOTHING: the user is "
        "shown the list, can change the amounts, and adds it himself with one "
        "tap, or cancels. Call it when he asks you to log, add or plan food, "
        "says he ate or drank something that is not logged yet, or sends a "
        "photo of what he ate. Also when he only names, links or shows a food "
        "without saying whether he wants to log it or put it into his library: "
        "the card lets him choose, so do not ask him which. Use food ids from "
        "search_foods; never "
        "invent an id. A food that is not in his library goes in with a name "
        "instead of a food_id, and its values come from one of: a barcode from "
        "search_products (the app takes its label, and at a shop its photo and "
        "price); per_100g with "
        "values_from 'him' when he gave them himself (typed, or on a label); "
        "per_100g with values_from 'web' and source_url when you read them on "
        "a page found with web_search or one he gave a link to (source_url alone "
        "for a supermarket's own page of the product: the app reads it; his link "
        "comes first, before any search); same_as when search_foods shows he "
        "logged the same thing just once before; otherwise a description, and "
        "the app has its values per 100 g estimated by a more capable model. Either "
        "way he then chooses on the card whether it goes into his library or is "
        "logged just this once: never ask him to save it first. If he gave no "
        "amount, assume he had all of it: the whole package or piece (its "
        "weight from the label or package), or one usual portion of a pack "
        "that holds many; do not ask him first. If he named pieces or a share, "
        "use the food's portion_g when it is the thing he names, otherwise "
        "estimate the grams (from a photo, or from what such a thing usually "
        "weighs). Either way, say which amount you took. One call holds "
        "everything he asks for now, never what a card in this conversation "
        "already added to his log; calling it again replaces the card he was "
        "shown."),
    "input_schema": {
        "type": "object",
        "properties": {
            "day": {"type": "string",
                    "description": "ISO date (YYYY-MM-DD), 'today' or 'yesterday'. "
                                   "Default: today."},
            "planned": {"type": "boolean",
                        "description": "true to add them as planned (not eaten yet)."},
            "together_name": {"type": "string",
                              "description": "With two or more items that make one "
                                             "dish or snack (a wrap, a sandwich, a "
                                             "bowl): its name in his words, e.g. "
                                             "'Wrap met sla en tomaat'. The card then "
                                             "offers to log the whole as one product."},
            "as_one": {"type": "boolean",
                       "description": "true when he asked to log it as one product "
                                      "(give together_name too)."},
            "note": NOTE,
            "replaces": {"type": "array", "items": {"type": "integer"},
                         "description": "entry_ids (from day_summary, or named in "
                                        "his message) of logged entries these items "
                                        "come instead of, when he says what something "
                                        "he logged really was. Add then swaps them: "
                                        "one card, not a removal and a new log."},
            "items": {
                "type": "array", "minItems": 1, "maxItems": MAX_ITEMS,
                "items": {"type": "object",
                          "properties": {
                              "food_id": {"type": "integer",
                                          "description": "A food in his library."},
                              "grams": {"type": "number",
                                        "description": "The total he had of it."},
                              "pieces": {"type": "number",
                                         "description": "For a food that is not in "
                                                        "his library, when he names a "
                                                        "count or a share of one "
                                                        "whole thing: how many of it "
                                                        "he had (2 cupcakes: 2; 3 "
                                                        "glasses of wine: 3; 60% "
                                                        "of a chocolate letter: 0.6; "
                                                        "half a pizza: 0.5; three "
                                                        "quarters of a baguette: "
                                                        "0.75). grams stays what he "
                                                        "had; one whole piece becomes "
                                                        "its portion."},
                              "piece_g": {"type": "number",
                                          "description": "With pieces (1 for one), for "
                                                         "a food that is not in his "
                                                         "library: the grams of one "
                                                         "piece as the page or label "
                                                         "its values come from gives "
                                                         "them, when its portion is "
                                                         "one piece (Portiegrootte "
                                                         "7,5 g of zoute stengels, 20 "
                                                         "in a pack of 150 g). Never "
                                                         "your own guess. The app then "
                                                         "takes pieces × piece_g as "
                                                         "grams. Leave it out when a "
                                                         "portion is several pieces "
                                                         "(a handful of sticks) or "
                                                         "he gave the grams himself."},
                              "whole_g": {"type": "number",
                                          "description": "For a food that is not in "
                                                         "his library, when he says "
                                                         "what one whole package or "
                                                         "piece weighs besides what he "
                                                         "had (200 g of a bag of 272 "
                                                         "g: 272). grams stays what he "
                                                         "had; the whole becomes its "
                                                         "portion. Never your own "
                                                         "guess."},
                              "day": {"type": "string",
                                      "description": "Only when this item belongs to "
                                                     "another day than the call's day "
                                                     "(he named several days in one "
                                                     "message): he then gets a card "
                                                     "per day."},
                              "again": {"type": "boolean",
                                        "description": "true only when he says he had "
                                                       "it another time, after a card "
                                                       "with it was already added in "
                                                       "this conversation."},
                              "same_as": {"type": "integer",
                                          "description": "A once_id from search_foods' "
                                                         "eaten_before: the same thing "
                                                         "he logged just once before, "
                                                         "with the same values. No name "
                                                         "or description needed."},
                              "from_card": {"type": "boolean",
                                            "description": "true for a new food that is "
                                                           "on the card that is still "
                                                           "open and stays the same food "
                                                           "(he changes its amount or "
                                                           "portion, or another line). "
                                                           "With its name as on that "
                                                           "card and grams, no source or "
                                                           "description: the app keeps "
                                                           "its values, photo and price. "
                                                           "Do not look it up again."},
                              "name": {"type": "string",
                                       "description": "Only for a food that is not "
                                                      "in his library. " + OWN_NAME},
                              "brand": {**BRAND, "description": "Only with name. "
                                                 + BRAND["description"]},
                              "brand_is_name": BRAND_IS_NAME,
                              "description": {
                                  "type": "string",
                                  "description": "Only with name: what it is, what "
                                                 "is in it and how it was made, and "
                                                 "what the photo shows of it; the "
                                                 "estimate of its values starts "
                                                 "from this."},
                              "barcode": {**BARCODE, "description": "Only with name. "
                                          + BARCODE["description"]},
                              "label_barcode": LABEL_BARCODE,
                              "per_100g": {
                                  **PER_100G,
                                  "description": "Only with name: values per 100 g "
                                                 "that he gave, or that you read on "
                                                 "a web page (see values_from); "
                                                 "never your own numbers. Used "
                                                 "exactly as given."},
                              "values_from": {"type": "string", "enum": ["him", "web"],
                                              "description": "With per_100g: 'him' "
                                                             "(default) or 'web'."},
                              "source_url": {"type": "string",
                                             "description": "The page web_search found, "
                                                            "or the link he gave, as "
                                                            "he gave it. "
                                                            "A supermarket's own page "
                                                            "of the product is enough "
                                                            "by itself: no per_100g, "
                                                            "price or description. Any "
                                                            "other: with values_from "
                                                            "'web', the page they are "
                                                            "on."},
                              "price": {"type": "number",
                                        "description": "With values_from 'web': the "
                                                       "price in euros that page shows "
                                                       "for this very product, if it "
                                                       "does; with price_grams."},
                              "price_grams": {"type": "number",
                                              "description": "The package size that "
                                                             "price is for, in grams "
                                                             "(ml)."},
                              "photo_number": PHOTO_NUMBER,
                              "variation_of": {**VARIATION_OF,
                                               "description": "Only with name. "
                                               + VARIATION_OF["description"]},
                              "variation_of_food": VARIATION_OF_FOOD,
                              "product_name": PRODUCT_NAME},
                          "required": ["grams"]}},
        },
        "required": ["items"],
    },
}


def check(db: NutritionDB, arguments: dict) -> dict:
    """``{"proposal": {...}}`` for a call that can be shown to the user, or
    ``{"error": ...}`` with what is wrong, for the model to correct. The
    proposal: ``{"day", "planned", "items": [{"food_id", "name", "grams",
    "energy_kcal", "kcal_per_100"}], "energy_kcal"}``. An item for a food
    that is not in the library has ``food_id`` None, its ``description``,
    ``photo_number`` when the model said which photo that came along shows
    that food (only then is it its picture; a photo of just its label is
    not; a food from his library has it too, for this one entry), and ``new`` None until its values are estimated
    (``fill_estimates``; the chat does that with a more capable model, see
    ``estimates.py``); the user then decides what becomes of it (see
    ``apply``). Reads only."""
    value = arguments.get("day")
    if value in (None, "", "today"):
        day = today_iso()
    elif value == "yesterday":
        day = (clock.today() - timedelta(days=1)).isoformat()
    else:
        try:
            day = date.fromisoformat(str(value)).isoformat()
        except ValueError:
            return {"error": "day must be an ISO date like 2026-11-18, 'today' "
                             "or 'yesterday'"}
    span = (clock.today() - date.fromisoformat(day)).days
    if not -MAX_DAYS_BACK <= span <= MAX_DAYS_BACK:
        return {"error": "that day is more than a year away"}
    items = arguments.get("items")
    if not isinstance(items, list) or not items:
        return {"error": "items must be a list with at least one food"}
    if len(items) > MAX_ITEMS:
        return {"error": f"at most {MAX_ITEMS} foods per proposal"}
    wanted: list[tuple[int | dict, float]] = []
    shown: dict[int, int | None] = {}  # which photo shows a food of his library
    library = None                     # read once, only when a new food needs it
    before = None                      # what he logged just once, likewise
    for item in items:
        try:
            grams = float(item["grams"])
            if item.get("food_id") is not None:
                shown[len(wanted)] = photo_number(item.get("photo_number"))
                wanted.append((int(item["food_id"]), grams))
                continue
        except (KeyError, TypeError, ValueError):
            return {"error": "every item needs grams (number) and a food_id (integer) "
                             "from search_foods"}
        if item.get("same_as") is not None:
            if before is None:
                before = {f["id"]: f for f in db.once_foods()}
            try:
                earlier = before.get(int(item["same_as"]))
            except (TypeError, ValueError):
                earlier = None
            if not earlier:
                return {"error": f"same_as {item['same_as']!r} is no once_id from "
                                 "search_foods' eaten_before; give a name and a "
                                 "description instead"}
            wanted.append(({**earlier_food(earlier),       # a new photo of it counts too
                            "photo_number": photo_number(item.get("photo_number")),
                            "pieces": _pieces(item.get("pieces")),
                            "whole_g": _amount(item.get("whole_g")),
                            **_kind_of(item)}, grams))
            continue
        name = without_shop(str(item.get("name") or "").strip())
        if not name:
            return {"error": "every item needs a food_id from search_foods, or, for a "
                             "food that is not in his library, a name and a "
                             "description"}
        if len(name) > MAX_NAME:
            return {"error": f"{name[:40]}…: the name is longer than {MAX_NAME} characters"}
        if library is None:
            library = db.foods(include_variations=True)
        if item.get("card_line"):      # put there by the app (from_card)
            kept = item["card_line"]["new"]
            if same := (_same_name(library, name, "") or _same_product(library, {
                    "values_from": kept.get("source"), "shop_id": kept.get("product_id")})):
                shown[len(wanted)] = photo_number(item.get("photo_number"))
                wanted.append((same["id"], grams))     # in his library by now
                continue
            wanted.append(({"name": item["card_line"]["name"], "line": item["card_line"],
                            "photo_number": photo_number(item.get("photo_number")),
                            "pieces": _pieces(item.get("pieces")),
                            "whole_g": _amount(item.get("whole_g")),
                            **_by_the_piece(item)}, grams))
            continue
        brand = str(item.get("brand") or "").strip()[:MAX_NAME]
        said, name = name, _without_brand(name, item)
        same = _same_name(library, said, "") or _same_name(library, name, brand)
        if same:
            return {"error": f"there is already a food called {variation_label(same)!r} "
                             f"(id {same['id']}) in his library; use its food_id"
                             + _OTHER_BRAND.format(id=same["id"], brand=brand)
                             * bool(brand and not same["brand"])}
        same = _same_product(library, item)
        if same:
            return {"error": f"he has that very product in his library as "
                             f"{variation_label(same)!r} (id {same['id']}); use its food_id"}
        given = None
        if item.get("per_100g") is not None:
            checked = check_food(db, {"name": name, "estimate": False,
                                      "per_100g": item["per_100g"]}, for_form=True)
            if "error" in checked:
                return {"error": f"{name}: {checked['error']}"}
            given = {k: checked["proposal"][k] for k in NUTRIENT_KEYS}
            source = item.get("values_from") or "him"
            if source not in VALUES_FROM:
                return {"error": f"{name}: values_from must be 'him' or 'web'"}
            if source == "web" and not str(item.get("source_url") or "").startswith(
                    ("http://", "https://")):
                return {"error": f"{name}: give source_url, the page the values are on"}
            if source == "web":
                wrong = half_read(name, item["per_100g"])
                if wrong:
                    return {"error": wrong}
                item = {**item, "missing": unsaid(item["per_100g"])}
        wanted.append(({"name": name,
                        "description": str(item.get("description") or "").strip()[:600],
                        "given": given,
                        "values_from": (item.get("values_from") or "him") if given else None,
                        "source": str(item.get("source_url") or item.get("barcode")
                                      or "")[:300],
                        "brand": brand,
                        # put there by the app (chat._from_products, _from_pages)
                        "image": str(item.get("image") or ""),
                        "shop": str(item.get("shop") or ""),
                        "shop_id": str(item.get("shop_id") or ""),
                        "missing": _missing(item.get("missing")) if given and (
                            item.get("values_from") or "him") != "him" else [],
                        # the shop's, or the one on the page the values are on:
                        # never a price with his own values
                        **({"price": _amount(item.get("price")),
                            "price_grams": _amount(item.get("price_grams"))}
                           if item.get("shop") or (
                               given and item.get("values_from") == "web") else {}),
                        "photo_number": photo_number(item.get("photo_number")),
                        "pieces": _pieces(item.get("pieces")),
                        "whole_g": _amount(item.get("whole_g")),
                        **_by_the_piece(item),
                        **_kind_of(item)},
                       grams))
    foods = db.get_foods([fid for fid, _ in wanted if not isinstance(fid, dict)])
    out = []
    for place, (food_id, grams) in enumerate(wanted):
        new = isinstance(food_id, dict)
        food = food_id if new else foods.get(food_id)
        if food is None or food.get("archived"):
            return {"error": f"there is no food with id {food_id} in the library; "
                             "look it up with search_foods"}
        label = food["name"] if new else variation_label(food)
        if new and food.get("piece_g"):
            # one piece as its page or label weighs it: the grams follow from
            # the count (five zoute stengels of 7.5 g, 18 December)
            grams = food["count"] * food["piece_g"]
        if not 0 < grams <= MAX_GRAMS:
            return {"error": f"grams for {label} must be above 0 "
                             f"and at most {MAX_GRAMS:.0f}"}
        if new:
            line = food.get("line")
            given = food.get("given")
            if line:
                out.append({**line, "food_id": None, "grams": round(grams, 1),
                            "energy_kcal": round((line.get("kcal_per_100") or 0)
                                                 * grams / 100), "from_card": True})
            else:
                out.append({"food_id": None, "name": label, "grams": round(grams, 1),
                            "description": food["description"], "new": None,
                            "kcal_per_100": 0, "energy_kcal": 0})
            if food["photo_number"]:          # this photo of his is its picture
                out[-1]["photo_number"] = food["photo_number"]
            if food.get("piece_g"):
                # the page's or the label's piece is the portion
                out[-1].update(portion_g=round(food["piece_g"], 1),
                               **({"pieces": food["pieces"]} if food.get("pieces") else {}))
            elif food.get("pieces") and grams / food["pieces"] <= MAX_GRAMS:
                # 2 cupcakes: one cupcake is the portion; 60% of a letter of
                # 200 g: the whole letter is
                out[-1].update(pieces=food["pieces"],
                               portion_g=round(grams / food["pieces"], 1))
            elif _pieces(_of_whole(grams, food.get("whole_g"))):
                # 200 g of a bag of 272 g he named: the bag is the portion
                # (20 December)
                out[-1].update(pieces=_of_whole(grams, food["whole_g"]),
                               portion_g=round(food["whole_g"], 1))
            if food.get("price") and food.get("price_grams"):
                out[-1].update(price=round(food["price"], 2),
                               price_grams=round(food["price_grams"], 1))
            # the shop's photo is its picture
            out[-1].update({k: food[k] for k in ("brand", "shop", "image") if food.get(k)})
            if any(_kind_of(food).values()):
                if library is None:
                    library = db.foods(include_variations=True)
                out[-1].update(variation_of(library, **_kind_of(food)))
            if given:                  # values from him, a label or a page: as they are
                out[-1].update(new={**given, "name": label,
                                    "is_estimate": int(food.get("is_estimate", 0)),
                                    **_besides_values(out[-1]), **food.get("kept", {})},
                               values_from=food["values_from"],
                               kcal_per_100=given["energy_kcal"],
                               energy_kcal=round(given["energy_kcal"] * grams / 100))
                if food["source"]:
                    out[-1]["source"] = food["source"]
                if food.get("image_path"):          # the picture it had last time
                    out[-1]["image_path"] = food["image_path"]
                if food["values_from"] in ("off", *SHOPS):
                    out[-1]["new"].update(source=food["values_from"],
                                          product_id=food["shop_id"])
                if food.get("missing"):       # 0 on the card, and said so
                    out[-1]["missing"] = food["missing"]
                if from_the_shop(food["values_from"], food.get("missing")):
                    out[-1]["new"]["verified"] = 1
            continue
        per_100 = food.get("energy_kcal") or 0
        out.append({"food_id": food_id, "name": label, "grams": round(grams, 1),
                    "kcal_per_100": per_100, "energy_kcal": round(per_100 * grams / 100),
                    # his photo of it, for this one entry
                    **({"photo_number": shown[place]} if shown.get(place) else {})})
    together = str(arguments.get("together_name") or "").strip()[:MAX_NAME]
    replaced = []
    if arguments.get("replaces"):
        try:
            ids = sorted({int(i) for i in arguments["replaces"]})
        except (TypeError, ValueError):
            return {"error": "replaces must hold entry_ids (integers) from day_summary"}
        entries = db.entries_by_id(ids)
        gone = [i for i in ids if i not in entries]
        if gone:
            return {"error": f"there is no entry with id {gone[0]}; take entry_id from "
                             "day_summary"}
        replaced = [{"entry_id": i, "day": entries[i]["day"],
                     "name": (f'{entries[i]["group_name"]} - {entries[i]["name"]}'
                              if entries[i]["group_name"] else entries[i]["name"]),
                     "grams": round(entries[i]["grams"], 1)} for i in ids]
        _keep_pictures(db, out, [entries[i]["food_id"] for i in ids])
    return {"proposal": {"day": day, "planned": bool(arguments.get("planned")),
                         **({"replaces": replaced} if replaced else {}),
                         "items": out,
                         "energy_kcal": sum(i["energy_kcal"] for i in out),
                         "together_name": together or together_default(out),
                         "as_one": bool(arguments.get("as_one")) and len(out) > 1}}


def _kind_of(item: dict) -> dict:
    """What a call says a new food is another kind of."""
    return {k: item.get(k) for k in ("variation_of", "variation_of_food", "product_name")}


def _id(value) -> int | None:
    try:
        return None if isinstance(value, bool) else int(value)
    except (TypeError, ValueError):
        return None


def variation_of(library: list[dict], variation_of=None, variation_of_food=None,
                 product_name="") -> dict:
    """What a new food can become a variation of: ``{"variation_of": product
    id, "variation_product": its name}`` when the first is one of his
    products of foods (not meals), or when the food in the second belongs to
    one. For a food of its own ``{"variation_of_food": its id,
    "variation_food": its name, "variation_product": a name for the product
    that will hold both}`` (29 December: a gold kiwi next to his "Kiwi").
    Else ``{}``: only a suggestion that his tap decides on, so a wrong one is
    left out rather than sent back."""
    foods = [f for f in library if not f["is_meal"] and not f.get("archived")]
    group, food_id = _id(variation_of), _id(variation_of_food)
    other = next((f for f in foods if food_id is not None and f["id"] == food_id), None)
    for wanted in (group, other and other.get("group_id")):
        for f in foods if wanted else []:
            if f.get("group_id") == wanted and f.get("group_name"):
                return {"variation_of": wanted, "variation_product": f["group_name"]}
    if other is None or other.get("group_id"):
        return {}
    return {"variation_of_food": other["id"], "variation_food": other["name"],
            "variation_product": str(product_name or "").strip()[:MAX_NAME]
            or other["name"]}


def where_from(food: dict) -> dict:
    """What the app itself put on a new food (``chat._from_products``,
    ``_from_pages``): its photo, the shop, the product its label is of, and
    whether that label is the shop's own (``verified``)."""
    found = {k: food[k] for k in ("image", "shop") if food.get(k)}
    if food.get("values_from") in ("off", *SHOPS):
        found.update(source=food["values_from"], product_id=str(food.get("shop_id") or ""))
    missing = _missing(food.get("missing"))
    if missing and food.get("values_from") in ("web", "off", *SHOPS):
        found.update(missing=missing, values_from=food["values_from"])
    if from_the_shop(food.get("values_from"), missing):
        found["verified"] = 1
    return found


def half_read(name: str, per_100g) -> str | None:
    """What is wrong with values the model read on a web page when the energy,
    protein, carbs or fat is not among them: left out, it would quietly be 0
    on the card. None when they are all there (a 0 the page itself says is
    fine: it is given)."""
    given = per_100g if isinstance(per_100g, dict) else {}
    lacking = [k for k in ("energy_kcal", *CORE_KEYS) if given.get(k) is None]
    if not lacking:
        return None
    return (f"{name}: per_100g from a page must hold energy_kcal, protein_g, carbs_g and "
            f"fat_g as that page gives them, and {', '.join(lacking)} is missing (0 only "
            "when the page itself says 0). Never fill in a number the page does not "
            "show. If you could not read its whole label: web_search once more for a "
            "page that shows it, or give a description instead, so the values are "
            "estimated.")


def _besides_values(item: dict) -> dict:
    """What a new food on a card has next to its values per 100 g, whatever
    those come from: its brand, and the shop's price with the package size."""
    return {k: item[k] for k in ("brand", "price", "price_grams") if item.get(k)}


def photo_unsaid(items) -> str | None:
    """What is wrong when photos came along and a food does not say which of
    them shows it: left out, his own photo would quietly not be its picture
    (of this one entry, for a food from his library). None when every food
    says so (0 for none is fine)."""
    for item in items if isinstance(items, list) else []:
        if (isinstance(item, dict) and item.get("same_as") is None
                and not item.get("card_line") and "photo_number" not in item):
            what = item.get("name") or (f"food_id {item['food_id']}" if item.get("food_id")
                                        is not None else "the new food")
            return (f"{what}: photos came along, so give "
                    "photo_number too: the number of the photo that shows this food "
                    "itself or its package, or 0 when none does")
    return None


def _keep_pictures(db: NutritionDB, items: list[dict], food_ids: list[int]) -> None:
    """A new food that comes instead of one with the same name (the same
    thing, with the values of its label) keeps the picture that one had,
    unless one of his photos shows it now."""
    had = [f for f in db.get_foods(food_ids).values() if f.get("image_path")]
    for item in items:
        if item.get("food_id") or item.get("photo_number") or item.get("image_path"):
            continue
        same = chat_photos.find(had, item["name"])
        if same:
            item["image_path"] = same["image_path"]


def photo_number(value) -> int | None:
    """Which photo shows a food, by its number; None when the model says none
    does (0) or gives anything else that is no number of a photo."""
    try:
        number = 0 if isinstance(value, bool) else int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


MIN_SHARE = 0.05       # a share of one whole thing below this is not believed


def _by_the_piece(item: dict) -> dict:
    """``{"count", "piece_g"}`` when a new food's call gives the grams of one
    piece from the page or label its values come from (``piece_g``) and how
    many he had (``pieces``, 1 too); else ``{}``, and its grams stay as given.
    He asked for five zoute stengels with the link of AH's page, which says
    "Portiegrootte 7,5 gram"; the card kept the chat's own 2 g a piece (18
    December)."""
    piece, count = _amount(item.get("piece_g")), _amount(item.get("pieces"))
    if not ((count == 1 or _pieces(count)) and 0 < count * piece <= MAX_GRAMS):
        return {}
    return {"count": count, "piece_g": piece}


def _of_whole(grams: float, whole) -> float | None:
    """How many wholes ``grams`` are, for a whole he said the weight of (a
    bag of 272 g: 200 g is 0.74 of it); None without a believable whole."""
    return round(grams / whole, 3) if whole and 0 < whole <= MAX_GRAMS else None


def _pieces(value) -> float | None:
    """How many pieces he had, when that is a believable count above one or
    a share of one whole piece (0.6 of a chocolate letter). Exactly one says
    nothing: all he had is then the portion anyway."""
    try:
        pieces = float(value)
    except (TypeError, ValueError):
        return None
    return pieces if 1 < pieces <= 100 or MIN_SHARE <= pieces < 1 else None


def by_day(arguments: dict) -> list[dict] | str:
    """A ``propose_log`` call split into one call per day, the call's own day
    first: an item may name a day of its own when he told about several days
    in one message. Returns what is wrong as a string."""
    try:
        first = _parse_day(arguments.get("day"))
        days: dict[str, list] = {first: []}
        for item in arguments.get("items") or []:
            own = item.get("day") if isinstance(item, dict) else None
            days.setdefault(_parse_day(own) if own else first, []).append(item)
    except ValueError as problem:
        return str(problem)
    if len(days) == 1 or not isinstance(arguments.get("items"), list):
        return [{**arguments, "day": first}]
    whole = {k: v for k, v in arguments.items()
             if k not in ("together_name", "as_one", "replaces")}
    parts = [{**whole, "day": day, "items": items} for day, items in days.items() if items]
    if arguments.get("replaces"):        # what it comes instead of: on the first card
        parts[0]["replaces"] = arguments["replaces"]
    return parts


def drop_added(arguments: dict, added: list[dict]) -> list[str]:
    """Take out of a ``propose_log`` call (one day) the items a card in this
    conversation already added to that day, and return their names. The
    model tends to repeat the whole earlier list when he only adds something
    ("o ja, ook nog een stroopwafel"). Kept as they are: an item marked
    ``again``, and a call that holds nothing new at all (he asks for the same
    once more)."""
    def plain(name) -> str:
        return _nocase(without_shop(str(name or "")))

    day = arguments.get("day")
    had_ids = {a["food_id"] for a in added if a["day"] == day and a.get("food_id")}
    had_names = {plain(a["name"]): a["name"] for a in added if a["day"] == day}
    by_id = {a["food_id"]: a["name"] for a in added if a.get("food_id")}
    keep, dropped = [], []
    for item in arguments.get("items") or []:
        if not isinstance(item, dict) or item.get("again"):
            keep.append(item)
        elif item.get("food_id") is not None and item["food_id"] in had_ids:
            dropped.append(by_id[item["food_id"]])
        elif item.get("food_id") is None and (named := next(
                (n for n in (plain(item.get("name")), plain(_without_brand(
                    str(item.get("name") or ""), item))) if n in had_names), None)) is not None:
            dropped.append(had_names[named])
        else:
            keep.append(item)
    if not dropped or not keep:
        return []
    arguments["items"] = keep
    return dropped


def earlier_food(food: dict) -> dict:
    """A food he logged just once before (``db.once_foods``), as a new food
    for a card with the same values: no estimate is made again."""
    return {"name": without_shop(food["name"]), "description": "",
            "given": {k: float(food.get(k) or 0) for k in NUTRIENT_KEYS},
            "values_from": "earlier", "source": str(food.get("last_day") or ""),
            "brand": "", "image": "",
            "is_estimate": int(food.get("is_estimate") or 0),
            "kept": {k: food[k] for k in ("icon", "brand") if food.get(k)},
            "image_path": food.get("image_path") or ""}


# What a line of a card keeps when a newer card replaces it: the food, where its
# values came from and its picture. Not how much he had, nor what he chose.
_KEPT_ON_CARD = ("name", "description", "new", "kcal_per_100", "values_from", "source",
                 "brand", "shop", "image", "price", "price_grams", "missing", "range_pct",
                 "estimated_by", "variation_of", "variation_of_food", "variation_food",
                 "variation_product", "as_variation",
                 "photo", "web_photo", "web_box", "no_photo", "image_path")


def _plain(value):
    """A copy without the tab store's own (observable) kinds of dict and list."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return [_plain(v) for v in value] if isinstance(value, list) else value


def from_card(items, waiting: dict | None, fresh=lambda item: False) -> str | None:
    """Mark the new foods of a call that are on the card he has not added yet
    (``waiting``): ``check`` then takes that line as it is, so a corrected
    amount needs no second look-up (29 December: each correction searched
    for the same ham again). The model says so (``from_card``), or it is
    clear: the same page or barcode, not looked up again in this answer
    (``fresh``); the same name with no other source, unless it describes an
    estimated food anew. Values he gives himself always count. A line he has
    put into his library meanwhile is that food. Returns what is wrong, or
    None."""
    lines = [i for i in (waiting or {}).get("items", []) if i.get("name")]
    for item in items if isinstance(items, list) else []:
        if (not isinstance(item, dict) or item.get("food_id") is not None
                or item.get("same_as") is not None):
            continue
        said = item.pop("from_card", None) is True
        his = item.get("per_100g") and item.get("values_from") != "web"
        name = _nocase(without_shop(str(item.get("name") or "").strip()))
        source = item.get("source_url") or item.get("barcode") or item.get("label_barcode")
        line = next((i for i in lines if _nocase(without_shop(i["name"])) in (
            name, _nocase(own_name(name, i.get("brand") or "")))), None)
        if his or source:
            if his or fresh(item):
                continue
            line = next((i for i in lines if _same_source(i, item)), line if said else None)
        elif line and not said:
            new, told = line.get("new") or {}, str(item.get("description") or "").strip()
            if item.get("per_100g") or (new.get("is_estimate", 1) and told
                                        and told != line.get("description")):
                continue
        if line is None:
            if said:
                return (f"{item.get('name') or 'from_card'}: no such line on a card that is "
                        "still open" + (". Its lines: " + ", ".join(i["name"] for i in lines)
                                        if lines else "")
                        + ". Give the name as it is there, or look the food up")
            continue
        for key in ("source_url", "barcode", "label_barcode", "per_100g", "values_from"):
            item.pop(key, None)
        if line.get("food_id"):
            item["food_id"] = line["food_id"]
        elif line.get("new"):
            item.update(name=line["name"], card_line=_plain(
                {k: line[k] for k in _KEPT_ON_CARD if line.get(k) is not None}))
        else:                          # its values are still being estimated
            item.update(name=line["name"], description=item.get("description")
                        or line.get("description") or line["name"])
    return None


def _same_source(line: dict, item: dict) -> bool:
    """Whether a call names the page or barcode a line of a card came from."""
    source = str(line.get("source") or "")
    product = shop_of(source)
    named = [str(item.get(k) or "").strip() for k in ("source_url", "barcode")]
    return any(n and (n == source or (product is not None and (
        shop_of(n) == product or n == "-".join(product)))) for n in named)


def reuse_earlier(db: NutritionDB, proposal: dict) -> None:
    """Give the new foods of a proposal that still need an estimate the values
    of a food with the same name that he logged just once before, when there
    is one: the same thing twice gets the same numbers, without a new
    estimate (the most expensive part of a log)."""
    waiting = new_foods(proposal)
    if not waiting:
        return
    known = {_nocase(without_shop(f["name"])): f for f in reversed(db.once_foods())}
    for item in waiting:
        food = known.get(_nocase(item["name"]))
        if not food:
            continue
        again = earlier_food(food)
        item.update(new={**again["given"], "name": item["name"],
                         "is_estimate": again["is_estimate"], **again["kept"],
                         **_besides_values(item)},
                    values_from="earlier", source=again["source"],
                    kcal_per_100=again["given"]["energy_kcal"],
                    energy_kcal=round(again["given"]["energy_kcal"] * item["grams"] / 100))
        if again["image_path"]:
            item["image_path"] = again["image_path"]
    proposal["energy_kcal"] = sum(i["energy_kcal"] for i in proposal["items"])


def together_default(items: list[dict]) -> str:
    """A name for the whole when the model gave none: its parts."""
    names = [str(i.get("name") or "").strip() for i in items if i.get("name")]
    return (names[0] + " met " + " en ".join(names[1:]) if len(names) > 1
            else names[0] if names else "")[:MAX_NAME]


def combine(db: NutritionDB, proposal: dict, name: str) -> tuple[dict, float]:
    """All lines of a proposal as one product logged just this once, and its
    grams: values per 100 g of the whole, weighted by each part's grams
    (library foods as they are now, new foods as on the card). An estimate
    when any part is one. Raises ValueError when there is nothing to weigh."""
    items = proposal["items"]
    known = db.get_foods([i["food_id"] for i in items if i.get("food_id")])
    total = sum(float(i["grams"] or 0) for i in items)
    if total <= 0:
        raise ValueError("no amounts")
    values = dict.fromkeys(NUTRIENT_KEYS, 0.0)
    estimate = False
    for item in items:
        food = known.get(item["food_id"]) if item.get("food_id") else item.get("new")
        if not food:
            raise ValueError(f"{item['name']}: no values")
        estimate = estimate or bool(food.get("is_estimate"))
        for key in NUTRIENT_KEYS:
            values[key] += float(food.get(key) or 0) * float(item["grams"]) / 100
    food = {k: round(v * 100 / total, 3) for k, v in values.items()}
    name = (name or "").strip()[:MAX_NAME] or together_default(items)
    return once({**food, "name": name, "serving_grams": round(total, 1),
                 "is_estimate": int(estimate),
                 "image_path": proposal.get("image_path") or ""}), round(total, 1)


def new_foods(proposal: dict) -> list[dict]:
    """The items of a proposal for foods that are not in the library and
    still need their values estimated (not those whose values he gave)."""
    return [i for i in proposal["items"] if not i.get("food_id") and i["new"] is None]


def fill_estimates(proposal: dict, values: list[dict], estimated_by: str) -> None:
    """Put the estimated values (``check_food`` proposals, in the order of
    ``new_foods``) into the proposal's new foods, and count their energy."""
    for item, food in zip(new_foods(proposal), values, strict=True):
        fill_estimate(proposal, item, food, estimated_by)


def fill_estimate(proposal: dict, item: dict, food: dict, estimated_by: str) -> None:
    """Put one new food's estimated values (a ``check_food`` proposal) on its
    line of the proposal, and count the proposal's energy again: the lines
    of a card are filled in one by one, as their estimates come in."""
    item["new"] = {**food, "name": item["name"], "is_estimate": 1,
                   **_besides_values(item)}
    item["kcal_per_100"] = food["energy_kcal"]
    item["energy_kcal"] = round(food["energy_kcal"] * item["grams"] / 100)
    item["estimated_by"] = estimated_by
    if food.get("uncertainty_pct"):       # how far off the energy may be
        item["range_pct"] = food["uncertainty_pct"]
    proposal["energy_kcal"] = sum(i.get("energy_kcal") or 0 for i in proposal["items"])


def kcal_range(item: dict) -> tuple[int, int] | None:
    """The energy an estimated food on a card may really have, from how
    unsure the estimator said it was: ``(low, high)`` kcal for the grams on
    the card, rounded to tens. None for anything that is not an estimate."""
    pct = item.get("range_pct")
    if not pct or item.get("food_id"):
        return None
    kcal = (item.get("kcal_per_100") or 0) * (item.get("grams") or 0) / 100
    return (int(round(kcal * (1 - pct / 100), -1)), int(round(kcal * (1 + pct / 100), -1)))


def source_text(item: dict) -> str:
    """Where the values of a new food on a card come from, for its label,
    with the price when it has one."""
    origin, new = item.get("values_from"), item.get("new") or {}
    price = (f'€ {new["price"]:.2f} for {new["price_grams"]:g} g'
             if new.get("price") and new.get("price_grams") else "")
    if origin == "him":
        return "your values"
    if origin == "off":                # the price is of the shop, when he named one
        return "label values from Open Food Facts" + (
            f" · {price} at {SHOPS[item['shop']].name}" if price and item.get("shop") else "")
    if origin in SHOPS:
        return f"label values from {SHOPS[origin].name}" + (f" ({price})" if price else "")
    if origin == "web":
        site = urlparse(item.get("source") or "").netloc.removeprefix("www.")
        return (f"values from {site or 'a web page'} (read by Claude)"
                + (f" · {price}" if price else ""))
    if origin == "earlier":
        day = item.get("source") or ""
        return ("the same values as " + (f"on {day}" if day else "last time")
                + (" (an estimate)" if (item.get("new") or {}).get("is_estimate") else ""))
    by = item.get("estimated_by")
    return "estimated by Claude" + (f" ({by})" if by else "")


_STATES = {"open": "shown, not added yet", "added": "added to his log",
           "cancelled": "cancelled", "replaced": "replaced by a newer card",
           "saved": "saved in his library"}


def card_note(message: dict) -> str:
    """What the cards under an answer held, as a line for the history sent
    with later questions: those turns are text only, so without it the
    model no longer knows which values the app filled in or where from (it
    once "corrected" an estimate it had not made). Empty without a card."""
    notes = []
    proposal = message.get("proposal")
    if proposal:
        parts = []
        for item in proposal["items"]:
            text = f'{named(item)} {item["grams"]:g} g'
            if item.get("times", 1) > 1:       # he set it on the card
                text += f' ({item["times"]} × {item["grams"] / item["times"]:.3g} g)'
            if item.get("food_id"):
                text += f' (food_id {item["food_id"]})'
            elif item.get("new"):
                v = item["new"]
                text += (f" (not in library; per 100 g {v['energy_kcal']:g} kcal, "
                         f"protein {v['protein_g']:g} g, carbs {v['carbs_g']:g} g, "
                         f"fat {v['fat_g']:g} g; {source_text(item)}"
                         + _as_variation(item) + ")")
            parts.append(text)
        state = _STATES.get(message.get("proposal_state", "open"), "")
        whole = (f' as one product "{proposal.get("together_name", "")}"'
                 if proposal.get("as_one") else "")
        if proposal.get("replaces"):
            whole += " instead of " + ", ".join(
                f'{r["name"]} {r["grams"]:g} g (entry_id {r["entry_id"]})'
                for r in proposal["replaces"])
        notes.append(f'[Card: {"plan" if proposal["planned"] else "log"} for '
                     f'{proposal["day"]}{whole}, {state}: ' + "; ".join(parts) + "]")
    if message.get("remember"):
        state = {"saved": "he keeps it", "no": "he did not want it"}.get(
            message.get("remember_state", ""), "shown, not kept yet")
        notes.append(f'[Card: remember "{message["remember"]}", {state}]')
    if message.get("picture"):
        state = {"saved": "he uses it", "no": "he did not want it"}.get(
            message.get("picture_state", ""), "shown, not used yet")
        notes.append(f'[Card: his photo as the picture of {message["picture"]["name"]}, '
                     f'{state}]')
    food = message.get("new_food")
    if food:
        state = _STATES.get(message.get("new_food_state", "open"), "")
        notes.append(f"[Card: new food {food['name']}, {state}; per 100 g "
                     f"{food['energy_kcal']:g} kcal"
                     + ("; an estimate" if food.get("is_estimate") else "")
                     + _as_variation(food) + "]")
    return "\n".join(notes)


def _as_variation(food: dict) -> str:
    """For ``card_note``: the product a new food was offered as a variation
    of, and whether that was switched off."""
    if not (food.get("variation_of") or food.get("variation_of_food")):
        return ""
    return (f"; offered as a variation of {food.get('variation_product', '')} "
            + (f"(variation_of {food['variation_of']})" if food.get("variation_of") else
               f"(a new product with variation_of_food {food['variation_of_food']})")
            + ("" if food.get("as_variation", True) else ", he switched that off"))


def energy_mismatch(values: dict, tolerance: float = 0.15) -> str | None:
    """Why the energy does not go with the macros (4 kcal per g protein and
    carbs, 9 fat, 2 fibre, 7 alcohol), or None. For estimates: a label may
    round, an estimate has no excuse."""
    made_of = (4 * values.get("protein_g", 0) + 4 * values.get("carbs_g", 0)
               + 9 * values.get("fat_g", 0) + 2 * values.get("fiber_g", 0)
               + 7 * values.get("alcohol_g", 0))
    kcal = values.get("energy_kcal", 0)
    if max(kcal, made_of) < 20:
        return None                     # water, tea, a few kcal: no telling
    if abs(kcal - made_of) > tolerance * max(kcal, made_of):
        return (f"energy_kcal {kcal:g} does not go with the macros, which make "
                f"{made_of:.0f} kcal per 100 g")
    return None


def times_of(item: dict) -> int:
    """How many times he had what a line of a card stands for: what he set
    with its − and +, else the count he named (three glasses), else once."""
    if item.get("times"):
        return int(item["times"])
    pieces = item.get("pieces") or 1
    return int(pieces) if pieces >= 1 and pieces == int(pieces) else 1


def set_times(item: dict, times: int) -> None:
    """He had it ``times`` times (one kransje on the photo, three eaten): the
    grams on the card are of all of them, so they follow. A typed amount or
    a size is for all of them too, and is kept per time."""
    times = max(1, min(int(times), MAX_TIMES))
    one = (item.get("grams") or 0) / times_of(item) or item.get("base_one") or 0
    item.update(times=times, grams=round(one * times, 1))


def portion_of(item: dict) -> float:
    """One portion of a new food on a card: one piece when he named a count
    (and still has at least that much on the card), the whole piece when he
    named a share of it (60% of a chocolate letter of 200 g: 200 g, whatever
    the grams on the card), else all he had, divided by how many times he
    said he had it (three kransjes of 8 g: 8 g)."""
    piece = item.get("portion_g")
    if not piece:
        return round(item["grams"] / times_of(item), 2)
    share = 0 < (item.get("pieces") or 0) < 1
    return piece if share or piece <= item["grams"] else item["grams"]


def once(food: dict) -> dict:
    """The food data for a new food logged just this once: kept out of the
    library, and marked as an estimate unless its values are his own."""
    return {k: v for k, v in food.items()
            if k not in ("price", "price_grams", "serving_label")} | {
        "is_custom": 1, "is_estimate": int(food.get("is_estimate", 1))}


def apply(db: NutritionDB, proposal: dict) -> list[int]:
    """Write a proposal the user accepted, with the amounts as he left them.
    Returns the new entry ids, also kept on the proposal (``entry_ids``): a
    photo he sends later finds its food by them. A new food must have been
    decided on first: saved into the library (it then has a ``food_id``) or
    ``choice`` "once". A food from his library with an ``entry_photo`` (a
    photo name) gets that as the picture of this entry only."""
    if proposal.get("as_one"):
        food, grams = combine(db, proposal, proposal.get("together_name", ""))
        new = db.add_entries(proposal["day"], [(food, grams)],
                             planned=proposal["planned"])
        proposal["entry_ids"] = new
        _take_out_replaced(db, proposal)
        return new
    rows = []
    for item in proposal["items"]:
        if item.get("food_id"):
            rows.append((item["food_id"], item["grams"]))
        elif item.get("choice") == "once":
            rows.append((once({**item["new"], "name": item["name"],
                               "serving_grams": portion_of(item),
                               "image_path": item.get("image_path") or ""}),
                         item["grams"]))
        else:
            raise ValueError(f"{item['name']}: library or just this once?")
    new = db.add_entries(proposal["day"], rows, planned=proposal["planned"], photos={
        n: item["entry_photo"] for n, item in enumerate(proposal["items"])
        if item.get("food_id") and item.get("entry_photo")})
    proposal["entry_ids"] = new
    _take_out_replaced(db, proposal)
    return new


def _take_out_replaced(db: NutritionDB, proposal: dict) -> None:
    """The entries a card comes instead of go out, after the new ones are in:
    if anything fails in between he has both, never neither."""
    gone = [{"entry_id": r["entry_id"], "action": "remove"}
            for r in proposal.get("replaces") or []]
    if gone:
        db.apply_entry_changes(gone)


# --- a new food ----------------------------------------------------------------
MAX_NAME = 120
MAX_KCAL = 900.0           # per 100 g: pure fat is about 900
MAX_SODIUM_MG = 40_000.0   # per 100 g: pure salt is about 39,300

PROPOSE_FOOD = {
    "name": "propose_food",
    "description": (
        "Propose a new food for his library. This saves NOTHING: he sees the "
        "values in the food form, checks or corrects them, and saves it himself. "
        "Call it when he clearly asks you to put a food or product into his "
        "library (add or create it there) without logging it; when that is "
        "unclear, call propose_log instead. Values are "
        "per 100 g (per 100 ml for a drink). When he gives a label, use exactly "
        "its numbers, converted to per 100 g if the label is per portion, and "
        "set estimate to false. A product found with search_products: its "
        "barcode instead of values. Only when he has no label and asks you to "
        "estimate, set estimate to true and describe the food in description: "
        "a more capable model then estimates the values, which replace any you "
        "give. First check with search_foods that it is not in his library "
        "already. Leave out what you do not know rather than guessing: it "
        "becomes 0 and he can fill it in."),
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "As it should be in the "
                     "library, in the language he uses for it (mostly Dutch). "
                     + OWN_NAME},
            "brand": BRAND,
            "brand_is_name": BRAND_IS_NAME,
            "barcode": {**BARCODE, "description": BARCODE["description"] + " Then no "
                        "per_100g, estimate or price: the app takes them."},
            "label_barcode": LABEL_BARCODE,
            "description": {"type": "string",
                            "description": "With estimate true: what it is, what is "
                                           "in it and how it is made; a more capable "
                                           "model estimates the values from this."},
            "estimate": {"type": "boolean",
                         "description": "true when the values are your estimate, "
                                        "false when they come from a label he gave."},
            "per_100g": PER_100G,
            "serving_grams": {"type": "number",
                              "description": "One portion in grams, if known."},
            "serving_label": {"type": "string",
                              "description": "What one portion is called: slice, "
                                             "bar, glass…"},
            "price": {"type": "number", "description": "Price in euros: what he "
                      "said, or what the shop's page (source_url) shows; with "
                      "price_grams."},
            "price_grams": {"type": "number",
                            "description": "How many grams (ml) that price is for: "
                                           "the package size, 255 for a 255 g bag."},
            "source_url": {"type": "string",
                           "description": "When the values come from a page that "
                                          "web_search found in this answer (a "
                                          "shop's product page) or that he gave "
                                          "a link to: that page. A "
                                          "supermarket's own page of the product "
                                          "the app reads itself: the label, the "
                                          "photo and the price."},
            "photo_number": PHOTO_NUMBER,
            "variation_of": VARIATION_OF,
            "variation_of_food": VARIATION_OF_FOOD,
            "product_name": PRODUCT_NAME,
            "note": NOTE,
        },
        "required": ["name"],
    },
}


_SHOP_NAMES = ("jumbo|albert heijn|ah|lidl|aldi|plus|dirk|coop|spar|hoogvliet|vomar|"
               "picnic|ekoplaza|kruidvat|etos|hema")
_SHOP_BEHIND = re.compile(
    rf"\s*[(\[]\s*(?:van\s+)?(?:de\s+)?(?:{_SHOP_NAMES})\s*[)\]]\s*$", re.I)


def without_shop(name: str) -> str:
    """A name without the shop in brackets behind it: "Krentenbiscuits
    (Jumbo)" is "Krentenbiscuits". Where he bought it is not its name, and the
    model likes to add it. For the brand, see ``_without_brand``."""
    return _SHOP_BEHIND.sub("", name) or name


def _without_brand(name: str, food: dict) -> str:
    """The name of a new food without its brand (``importer.own_name``),
    whoever put it there: the model, or the shop on its page. Not when the
    model says that the brand is what the product is called."""
    if food.get("brand_is_name") is True:
        return name
    return own_name(name, str(food.get("brand") or ""))


_OTHER_BRAND = (". Only if this is not that same food but another brand's: call again "
                "with '{brand}' in front of the name and variation_of_food {id}")


def named(item: dict) -> str:
    """A line of a card with the brand of a new food behind its name, which
    does not hold it."""
    brand = "" if item.get("food_id") else str(item.get("brand") or (
        item.get("new") or {}).get("brand") or "")
    return f'{item["name"]} · {brand}' if brand and _nocase(brand) not in _nocase(
        item["name"]) else item["name"]


def to_estimate(item: dict) -> dict:
    """A new food as the estimator gets it: with its brand, which is not in
    its name."""
    brand, about = str(item.get("brand") or ""), str(item.get("description") or "")
    if brand and _nocase(brand) not in _nocase(f"{item['name']} {about}"):
        about = f"{about.rstrip('. ')}. Brand: {brand}" if about else f"Brand: {brand}"
    return {"name": item["name"], "description": about}


def _same_name(library: list[dict], name: str, brand: str) -> dict | None:
    """A library food with this name (or product and variation) and brand;
    a shop in brackets behind either name makes no difference, nor the brand
    in the name of the one in his library."""
    wanted = _nocase(without_shop(name))
    for f in library:
        if (wanted in (_nocase(without_shop(f["name"])),
                       _nocase(without_shop(variation_label(f))),
                       _nocase(own_name(without_shop(f["name"]), f["brand"] or "")))
                and _nocase(brand) == _nocase(f["brand"] or "")):
            return f
    return None


def _same_product(library: list[dict], food: dict) -> dict | None:
    """The library food made from the same product as this new one (the same
    barcode, or number at the shop), whatever he called it."""
    source = where_from(food)
    return next((f for f in library if f["product_id"] and (f["source"], f["product_id"])
                 == (source.get("source"), source.get("product_id"))), None)


def _amount(value) -> float:
    """A price or a weight the app put there itself: a number, else 0."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if number == number and 0 < number < 1e6 else 0.0


def _number(value, what: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number") from None
    if number != number or number < 0:          # NaN or negative
        raise ValueError(f"{what} must be 0 or more")
    return number


def check_food(db: NutritionDB, arguments: dict, *, for_form: bool = False) -> dict:
    """``{"proposal": {...}}`` for a new food that can be shown to the user,
    or ``{"error": ...}`` for the model to correct. The proposal holds what
    the food form needs: ``name``, ``brand``, ``is_estimate`` (0/1),
    ``serving_grams``, ``serving_label``, ``price``, ``price_grams`` and
    every nutrient key per 100 g (sodium worked out from salt, or the other
    way round). Only impossible values are refused; the form itself warns
    about values that merely look odd. Reads only.

    ``for_form``: values read into a food form that is already open (a photo
    of a label, see ``labels.py``). The name may then be missing and may be
    one already in the library: the form holds the name, and may be editing
    that very food."""
    name = without_shop(str(arguments.get("name") or "").strip())
    if not name and not for_form:
        return {"error": "the food needs a name"}
    if len(name) > MAX_NAME:
        return {"error": f"the name is longer than {MAX_NAME} characters"}
    estimate = arguments.get("estimate")
    if not isinstance(estimate, bool):
        return {"error": "say with estimate (true or false) whether the values are "
                         "your estimate or come from a label he gave"}
    given = arguments.get("per_100g")
    if not isinstance(given, dict) or not given:
        return {"error": "per_100g must hold the nutrients per 100 g"}
    unknown = sorted(set(given) - set(NUTRIENT_KEYS))
    if unknown:
        return {"error": f"unknown nutrients {unknown}; use {FOOD_VALUES}"}
    values: dict[str, float] = {}
    try:
        for key in NUTRIENT_KEYS:
            values[key] = _number(given.get(key, 0) or 0, key)
        serving = _number(arguments.get("serving_grams") or 100, "serving_grams")
        price = _number(arguments.get("price") or 0, "price")
        price_grams = _number(arguments.get("price_grams") or 0, "price_grams")
    except ValueError as problem:
        return {"error": str(problem)}
    values.update(salt_and_sodium(values["salt_g"], values["sodium_mg"]))
    grams = [k for k in NUTRIENT_KEYS if k not in ("energy_kcal", "sodium_mg")]
    too_much = [k for k in grams if values[k] > 100]
    if too_much:
        return {"error": f"{too_much[0]} is more than 100 g per 100 g"}
    if values["energy_kcal"] > MAX_KCAL:
        return {"error": f"energy_kcal is more than {MAX_KCAL:.0f} per 100 g"}
    if values["sodium_mg"] > MAX_SODIUM_MG:
        return {"error": "sodium_mg is more than pure salt has"}
    parts = sum(values[k] for k in ("protein_g", "carbs_g", "fat_g", "fiber_g",
                                    "alcohol_g"))
    if parts > 102:
        return {"error": f"protein, carbs, fat, fibre and alcohol add up to {parts:g} g "
                         "per 100 g; values must be per 100 g"}
    if values["sugar_g"] > values["carbs_g"] + 0.5:
        return {"error": "sugar_g is more than carbs_g (sugar is part of the carbs)"}
    if values["saturated_g"] > values["fat_g"] + 0.5:
        return {"error": "saturated_g is more than fat_g (it is part of the fat)"}
    if not 0 < serving <= MAX_GRAMS:
        return {"error": f"serving_grams must be above 0 and at most {MAX_GRAMS:.0f}"}
    if price and not price_grams:
        return {"error": "give price_grams with the price: how many grams it is for"}
    brand = str(arguments.get("brand") or "").strip()[:MAX_NAME]
    name = _without_brand(name, arguments)
    library = [] if for_form else db.foods(include_variations=True)
    same = _same_name(library, name, brand) or _same_product(library, arguments)
    if same:
        return {"error": f"there is already a food called {variation_label(same)!r} "
                         f"(id {same['id']}) in his library; use that one, or "
                         "propose a different name"}
    return {"proposal": {
        "name": name, "brand": brand, "is_estimate": int(estimate),
        "serving_grams": round(serving, 1),
        "serving_label": str(arguments.get("serving_label") or "").strip()[:40],
        "price": round(price, 2), "price_grams": round(price_grams, 1) if price else 0,
        **({"source_url": str(arguments["source_url"]).strip()}
           if str(arguments.get("source_url") or "").strip() else {}),
        **variation_of(library, **_kind_of(arguments)),
        **{k: round(v, 3) for k, v in values.items()}}}


# --- something to remember ---------------------------------------------------------
MAX_REMEMBER = 200

PROPOSE_REMEMBER = {
    "name": "propose_remember",
    "description": (
        "Propose one short line to remember for every later conversation. This "
        "saves NOTHING: he sees the line and keeps it with one tap, or not. "
        "Call it when he corrects how you understood him in a way that will "
        "come back (\"met een bolletje bedoel ik een wit pistoletje van 50 g\"), "
        "or tells you something lasting about how he eats or wants things "
        "logged. Not for what he ate today. Make the card he asked for in the "
        "same turn; this comes on top of it."),
    "input_schema": {
        "type": "object",
        "properties": {"text": {"type": "string",
                                "description": "The line, in his language, as a "
                                               "fact about him: 'Met een bolletje "
                                               "bedoelt hij een wit pistoletje van "
                                               "50 g.'"},
                       "note": NOTE},
        "required": ["text"]},
}


def check_remember(arguments: dict, known: str = "") -> dict:
    """``{"proposal": line}`` for a line he can be asked to keep, or
    ``{"error": ...}``. ``known``: what is remembered already."""
    line = " ".join(str(arguments.get("text") or "").split())
    if not line:
        return {"error": "text must hold the line to remember"}
    if len(line) > MAX_REMEMBER:
        return {"error": f"at most {MAX_REMEMBER} characters: one short line"}
    if _nocase(line) in _nocase(known):
        return {"error": "that is remembered already"}
    return {"proposal": line}


# --- a photo for a food on a card ----------------------------------------------------
PROPOSE_PHOTO = {
    "name": "propose_photo",
    "description": (
        "Make a photo he sent the picture of a food that is on a card in this "
        "conversation already: one still open, or one he added or saved. Call it "
        "when he sends a photo of that food itself or of its package after its "
        "card was made. A food from his library gets it for that one entry. Only the picture changes: the amounts and values stay as "
        "they are, so do not call propose_log again for that food. Not for a "
        "photo of just its label: that gives values, not a picture."),
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {"type": "string",
                     "description": "The food, by its name on the card."},
            "photo_number": {"type": "integer",
                             "description": "The number of the photo that shows it. A "
                                            "single photo is number 1."},
            "note": NOTE},
        "required": ["name", "photo_number"]},
}


def check_photo(arguments: dict, photos: int, foods: list[dict]) -> dict:
    """``{"proposal": {"name", "photo_number", "open"}}`` for a photo that can
    become a food's picture, or ``{"error": ...}`` for the model to correct.
    ``photos``: how many came along with the question; ``foods``: what the
    cards of this conversation hold (``chat_photos.foods_here``). ``open``:
    the food is on a card he has not added yet."""
    if not photos:
        return {"error": "no photo came along with this question"}
    number = photo_number(arguments.get("photo_number"))
    if not number or number > photos:
        return {"error": f"photo_number must be a number from 1 to {photos}"}
    if not foods:
        return {"error": "there is no food on a card in this conversation yet; use "
                         "propose_log or propose_food, with photo_number"}
    name = str(arguments.get("name") or "").strip()
    food = chat_photos.find(foods, name)
    if food is None:
        names = ", ".join(dict.fromkeys(f["name"] for f in foods))
        return {"error": f"no card here has a food called {name!r}; these are on "
                         f"them: {names}"}
    return {"proposal": {"name": food["name"], "photo_number": number,
                         "open": "card" in food}}


# --- changing what is already logged ----------------------------------------------
CHANGE_ACTIONS = ("amount", "move", "remove", "eaten")

PROPOSE_CHANGES = {
    "name": "propose_changes",
    "description": (
        "Propose changes to entries that are already in his log: a new amount "
        "(action amount, with grams), another day (action move, with day), "
        "taking one out (action remove), or a planned entry that he has now "
        "eaten (action eaten). This saves NOTHING: he sees every change and "
        "applies them with one tap, or cancels. Take entry_id from "
        "day_summary (entries and planned); never invent one. One call holds "
        "every change."),
    "input_schema": {
        "type": "object",
        "properties": {
            "changes": {
                "type": "array", "minItems": 1, "maxItems": MAX_ITEMS,
                "items": {"type": "object",
                          "properties": {
                              "entry_id": {"type": "integer"},
                              "action": {"type": "string", "enum": list(CHANGE_ACTIONS)},
                              "grams": {"type": "number",
                                        "description": "With amount: the new amount "
                                                       "in grams."},
                              "day": {"type": "string",
                                      "description": "With move: the day it belongs "
                                                     "to, ISO (YYYY-MM-DD), 'today' or "
                                                     "'yesterday'."}},
                          "required": ["entry_id", "action"]}},
            "note": NOTE},
        "required": ["changes"]},
}


def _parse_day(value) -> str:
    """'today', 'yesterday' or an ISO date within a year of today; raises
    ValueError with what is wrong."""
    if value in (None, "", "today"):
        return today_iso()
    if value == "yesterday":
        return (clock.today() - timedelta(days=1)).isoformat()
    try:
        day = date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ValueError("day must be an ISO date like 2026-11-18, 'today' or "
                         "'yesterday'") from None
    if abs((clock.today() - date.fromisoformat(day)).days) > MAX_DAYS_BACK:
        raise ValueError("that day is more than a year away")
    return day


def check_changes(db: NutritionDB, arguments: dict) -> dict:
    """``{"proposal": {"changes": [...]}}`` that can be shown to him, or
    ``{"error": ...}`` for the model to correct. Each change names the entry
    as he sees it on Today (name, day, grams, kcal) and what becomes of it:
    ``grams_after`` / ``kcal_after`` for an amount, ``day_after`` for a move.
    One entry is changed at most once per proposal. Reads only."""
    wanted = arguments.get("changes")
    if not isinstance(wanted, list) or not wanted:
        return {"error": "changes must be a list with at least one change"}
    if len(wanted) > MAX_ITEMS:
        return {"error": f"at most {MAX_ITEMS} changes per proposal"}
    try:
        ids = [int(c["entry_id"]) for c in wanted]
    except (KeyError, TypeError, ValueError):
        return {"error": "every change needs an entry_id (integer) from day_summary"}
    if len(set(ids)) != len(ids):
        return {"error": "change each entry once: put everything for one entry in "
                         "one change"}
    entries = db.entries_by_id(ids)
    out = []
    for change, entry_id in zip(wanted, ids):
        entry = entries.get(entry_id)
        if entry is None:
            return {"error": f"there is no entry with id {entry_id}; take entry_id "
                             "from day_summary"}
        action = change.get("action")
        name = (f'{entry["group_name"]} - {entry["name"]}' if entry["group_name"]
                else entry["name"])
        kcal = round(entry["energy_kcal"] or 0)
        line = {"entry_id": entry_id, "action": action, "name": name,
                "day": entry["day"], "grams": round(entry["grams"], 1),
                "kcal": kcal, "planned": bool(entry["planned"])}
        if action == "amount":
            try:
                grams = float(change["grams"])
            except (KeyError, TypeError, ValueError):
                return {"error": f"the amount change of {name} needs grams (a number)"}
            if not 0 < grams <= MAX_GRAMS:
                return {"error": f"grams for {name} must be above 0 and at most "
                                 f"{MAX_GRAMS:.0f}"}
            line.update(grams_after=round(grams, 1),
                        kcal_after=round(kcal * grams / entry["grams"])
                        if entry["grams"] else 0)
        elif action == "move":
            try:
                line["day_after"] = _parse_day(change.get("day"))
            except ValueError as problem:
                return {"error": f"moving {name}: {problem}"}
            if line["day_after"] == entry["day"]:
                return {"error": f"{name} is already on {entry['day']}"}
        elif action == "eaten":
            if not entry["planned"]:
                return {"error": f"{name} is not planned: it is already eaten"}
        elif action != "remove":
            return {"error": f"action must be one of {', '.join(CHANGE_ACTIONS)}"}
        out.append(line)
    return {"proposal": {"changes": out}}


def apply_changes(db: NutritionDB, proposal: dict) -> None:
    """Make the changes of a proposal he applied, all or nothing."""
    db.apply_entry_changes([
        {"entry_id": c["entry_id"], "action": c["action"],
         "grams": c.get("grams_after"), "day": c.get("day_after")}
        for c in proposal["changes"]])


# --- a meal from a recipe -------------------------------------------------------------
MAX_MEAL_PARTS = 30
MAX_PORTIONS = 50

PROPOSE_MEAL = {
    "name": "propose_meal",
    "description": (
        "Propose a new meal for his library: a recipe made of foods that are in "
        "his library. This saves NOTHING: he sees it, opens it in the meal "
        "builder, checks it and saves it himself. Call it when he gives a recipe "
        "or describes a dish he made, typed or on a photo. Look every ingredient "
        "up with search_foods and use its food_id, with the grams the recipe "
        "uses (convert spoons, pieces and cups to grams). An ingredient that is "
        "not in his library goes in missing, by name: he adds it first. "
        "portions: how many plates the amounts make."),
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The meal's name, in the "
                     "language he uses for it."},
            "portions": {"type": "number", "description": "How many plates or "
                         "servings the recipe's amounts make."},
            "portion_name": {"type": "string", "description": "What one serving "
                             "is called: bord, kom, stuk…"},
            "ingredients": {
                "type": "array", "minItems": 1, "maxItems": MAX_MEAL_PARTS,
                "items": {"type": "object",
                          "properties": {"food_id": {"type": "integer"},
                                         "grams": {"type": "number"}},
                          "required": ["food_id", "grams"]}},
            "missing": {"type": "array", "items": {"type": "string"},
                        "description": "Ingredients that are not in his library."},
            "note": NOTE,
        },
        "required": ["name", "ingredients"],
    },
}


def check_meal(db: NutritionDB, arguments: dict) -> dict:
    """``{"proposal": {...}}`` for a meal that can be shown to him, or
    ``{"error": ...}`` for the model to correct. The proposal: ``name``,
    ``portions``, ``portion_name``, ``ingredients`` [{food_id, name, grams,
    energy_kcal}], ``missing`` [names], ``energy_kcal`` (the whole recipe)
    and ``kcal_per_portion``. Reads only."""
    name = str(arguments.get("name") or "").strip()
    if not name:
        return {"error": "the meal needs a name"}
    if len(name) > MAX_NAME:
        return {"error": f"the name is longer than {MAX_NAME} characters"}
    library = db.foods(include_variations=True)
    same = _same_name(library, name, "")
    if same:
        return {"error": f"there is already a food called {variation_label(same)!r} "
                         f"(id {same['id']}) in his library; propose another name"}
    raw = arguments.get("portions")
    try:
        portions = 1.0 if raw in (None, "") else float(raw)
    except (TypeError, ValueError):
        return {"error": "portions must be a number"}
    if not 1 <= portions <= MAX_PORTIONS:
        return {"error": f"portions must be from 1 to {MAX_PORTIONS}"}
    parts = arguments.get("ingredients")
    if not isinstance(parts, list) or not parts:
        return {"error": "ingredients must be a list with at least one food"}
    if len(parts) > MAX_MEAL_PARTS:
        return {"error": f"at most {MAX_MEAL_PARTS} ingredients"}
    try:
        wanted = [(int(p["food_id"]), float(p["grams"])) for p in parts]
    except (KeyError, TypeError, ValueError):
        return {"error": "every ingredient needs a food_id (integer) from "
                         "search_foods and grams (a number)"}
    foods = db.get_foods([fid for fid, _ in wanted])
    out = []
    for food_id, grams in wanted:
        food = foods.get(food_id)
        if food is None or food.get("archived"):
            return {"error": f"there is no food with id {food_id} in the library; "
                             "look it up with search_foods, or put it in missing"}
        if not 0 < grams <= MAX_GRAMS:
            return {"error": f"grams for {variation_label(food)} must be above 0 "
                             f"and at most {MAX_GRAMS:.0f}"}
        out.append({"food_id": food_id, "name": variation_label(food),
                    "grams": round(grams, 1),
                    "energy_kcal": round((food.get("energy_kcal") or 0) * grams / 100)})
    missing = [str(m).strip()[:MAX_NAME] for m in (arguments.get("missing") or [])
               if str(m).strip()][:MAX_MEAL_PARTS]
    total = sum(i["energy_kcal"] for i in out)
    return {"proposal": {
        "name": name, "portions": portions,
        "portion_name": str(arguments.get("portion_name") or "").strip()[:40],
        "ingredients": out, "missing": missing, "energy_kcal": total,
        "kcal_per_portion": round(total / portions)}}
