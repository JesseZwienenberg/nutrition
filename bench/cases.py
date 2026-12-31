"""The situations of the chat bench: what Jesse says, and what the chat must
do. From CHAT_WISHES.md (the wishes, "Seen in use" and "Still to check").

A check looks at the last answer's card and says what is wrong, or None.
Add a situation here first, see it fail, then change the chat.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from nutrition import chat_actions, shops

from .library import day

MONTHS = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus",
          "september", "oktober", "november", "december"]


def spoken(n: int) -> str:
    """``n`` days ago as he would say it: "7 december"."""
    d = date.fromisoformat(day(n))
    return f"{d.day} {MONTHS[d.month - 1]}"


@dataclass
class Turn:
    question: str                    # "" only with photos: sent without a word
    where: str = ""                  # the page's address: "/today/2026-12-07"
    then: object = None              # his tap after the answer: "add", "cancel",
    #                                  or ("add", ["cupcake"]): ✕ on every other line
    photos: tuple = ()               # drawn: "label", "product", … (library.photo)


@dataclass
class Case:
    id: str
    title: str                       # what the chat must do, in Dutch, for the report
    turns: list[Turn]
    checks: list[tuple[str, Callable]]
    wish: str = ""                   # where it comes from in CHAT_WISHES.md
    gap: bool = False                # not built yet: expected to fail for now


@dataclass
class Run:
    """What a check sees: the last answer, every answer, the database, and
    the conversation as the panel holds it (its cards as they are now)."""
    replies: list
    db: object
    ids: dict
    messages: list = field(default_factory=list)

    @property
    def reply(self):
        return self.replies[-1]


# --- checks -------------------------------------------------------------------------
def _items(run: Run) -> list[dict]:
    return (run.reply.proposal or {}).get("items", [])


def _show(run: Run) -> str:
    return "; ".join(f'{i["name"]} {i["grams"]:g} g' + ("" if i.get("food_id") else " (nieuw)")
                     for i in _items(run)) or "geen kaart"


def _source(item: dict) -> str:
    return item.get("values_from") or "estimate"


def card():
    return "kaart in het antwoord", lambda r: None if r.reply.proposal else "geen kaart"


def no_card():
    return "geen kaart", lambda r: f"wel een kaart: {_show(r)}" if r.reply.proposal else None


def on_day(n: int):
    def check(r):
        got = (r.reply.proposal or {}).get("day")
        return None if got == day(n) else f"dag {got}, moest {day(n)} zijn"
    return f"op {('vandaag', 'gisteren')[n] if n in (0, 1) else day(n)}", check


def lines(low: int, high: int | None = None):
    high = low if high is None else high

    def check(r):
        return None if low <= len(_items(r)) <= high else f"{len(_items(r))} regels: {_show(r)}"
    return f"{low}" + (f"-{high}" if high != low else "") + " regel(s)", check


def has(key: str, low: float, high: float | None = None):
    """The library food ``key`` on the card, with grams from low to high."""
    if high is None:
        low, high = low * 0.98, low * 1.02

    def check(r):
        for i in _items(r):
            if i.get("food_id") == r.ids[key] and low <= i["grams"] <= high:
                return None
        return f"{_show(r)}"
    return f"{key} {low:g}-{high:g} g uit de bibliotheek", check


def has_new(words: str, low: float, high: float, source: str = "", kcal: float | None = None):
    """A food that is not in the library, its name holding one of ``words``
    ("a|b"), grams from low to high, and where its values come from."""
    def check(r):
        for i in _items(r):
            if i.get("food_id") or not re.search(words, chat_actions.named(i).lower()):
                continue
            if not low <= i["grams"] <= high:
                return f'{i["name"]} {i["grams"]:g} g, moest {low:g}-{high:g} zijn'
            if source and _source(i) != source:
                return f'{i["name"]}: waarden van {_source(i)}, moest {source} zijn'
            if kcal is not None and abs(i["kcal_per_100"] - kcal) > 1:
                return f'{i["name"]}: {i["kcal_per_100"]:g} kcal/100 g, moest {kcal:g} zijn'
            return None
        return f"{_show(r)}"
    return (f"nieuw: {words} {low:g}-{high:g} g" + (f", waarden: {source}" if source else "")
            + (f", {kcal:g} kcal" if kcal is not None else "")), check


def portion(words: str, pieces: float):
    """A new food he named a count or a share of: one whole piece is its
    portion (2 cupcakes: half of what he had; 60% of a letter: the letter)."""
    def check(r):
        for i in _items(r):
            if not i.get("food_id") and re.search(words, i["name"].lower()):
                got = i.get("portion_g")
                return (None if got and abs(got - i["grams"] / pieces) < 1
                        else f'{i["name"]} {i["grams"]:g} g, portie {got}')
        return f"{_show(r)}"
    return f"{words}: {pieces:g} portie(s)", check


def cards_per_day(wanted: dict[int, str]):
    """A card per day: ``{days ago: library food on that day's card}``."""
    def check(r):
        cards = [c for c in (r.reply.proposal, *r.reply.more) if c]
        got = {c["day"]: [i.get("food_id") for i in c["items"]] for c in cards}
        for n, key in wanted.items():
            if r.ids[key] not in got.get(day(n), []):
                return "; ".join(f'{c["day"]}: ' + ", ".join(i["name"] for i in c["items"])
                                 for c in cards) or "geen kaart"
        return None if len(cards) == len(wanted) else f"{len(cards)} kaarten"
    return "een kaart per dag", check


def remembers(words: str):
    return f"stelt voor te onthouden: {words}", lambda r: (
        None if re.search(words, (r.reply.remember or "").lower())
        else f"onthouden: {r.reply.remember!r}")


def lacks(key: str):
    def check(r):
        return (f"{_show(r)}" if any(i.get("food_id") == r.ids[key] for i in _items(r))
                else None)
    return f"zonder {key}", check


def lacks_named(words: str):
    def check(r):
        return (f"{_show(r)}" if any(re.search(words, i["name"].lower()) for i in _items(r))
                else None)
    return f"zonder {words}", check


def all_new():
    return "alles nieuw (niets uit de bibliotheek)", lambda r: (
        f"{_show(r)}" if any(i.get("food_id") for i in _items(r)) else None)


def as_one(value: bool):
    def check(r):
        got = bool((r.reply.proposal or {}).get("as_one"))
        return None if got == value else f"als één product: {got}"
    return f"als één product {'aan' if value else 'uit'}", check


def one_product():
    """A dish he names as one thing: one line, or the whole as one product."""
    def check(r):
        p = r.reply.proposal or {}
        return None if len(_items(r)) == 1 or p.get("as_one") else f"{_show(r)}"
    return "één product", check


def together(words: str):
    def check(r):
        name = (r.reply.proposal or {}).get("together_name", "")
        return None if re.search(words, name.lower()) else f"naam van het geheel: {name!r}"
    return f"naam van het geheel: {words}", check


def looked(tool: str):
    return f"zocht met {tool}", lambda r: (
        None if any(name == tool for reply in r.replies[-1:] for name, _ in reply.lookups)
        else "niet gebruikt: " + ", ".join(n for n, _ in r.reply.lookups))


def change(entry: str, action: str, grams: float | None = None, to_day: int | None = None):
    def check(r):
        found = (r.reply.changes or {}).get("changes", [])
        for c in found:
            if c["entry_id"] != r.ids["entries"][entry] or c["action"] != action:
                continue
            if grams is not None and abs(c.get("grams_after", 0) - grams) > 0.5:
                return f'{c.get("grams_after")} g, moest {grams:g} zijn'
            if to_day is not None and c.get("day_after") != day(to_day):
                return f'naar {c.get("day_after")}, moest {day(to_day)} zijn'
            return None if len(found) == 1 else f"{len(found)} wijzigingen in plaats van 1"
        return "wijzigingen: " + ("; ".join(f'{c["name"]} {c["day"]} {c["grams"]:g} g '
                                            f'{c["action"]}' for c in found) or "geen kaart")
    return f"wijziging: {entry} {action}", check


def instead_of(entry: str):
    def check(r):
        got = [x["entry_id"] for x in (r.reply.proposal or {}).get("replaces", [])]
        return None if got == [r.ids["entries"][entry]] else f"vervangt: {got}"
    return f"komt in plaats van {entry}", check


def instead_of_the_last():
    """It comes instead of what the card before put in his log."""
    def check(r):
        added = [m["proposal"]["entry_ids"] for m in r.messages
                 if m.get("proposal_state") == "added"]
        got = [x["entry_id"] for x in (r.reply.proposal or {}).get("replaces", [])]
        return None if added and got == added[-1] else f"vervangt: {got}, gelogd: {added}"
    return "komt in plaats van wat net gelogd is", check


def new_food(kcal: float, estimate: bool):
    def check(r):
        food = r.reply.new_food
        if not food:
            return "geen kaart voor een nieuw product"
        if abs(food["energy_kcal"] - kcal) > 1 or bool(food["is_estimate"]) != estimate:
            return f'{food["energy_kcal"]:g} kcal, schatting: {bool(food["is_estimate"])}'
        return None
    return f"nieuw product in het formulier, {kcal:g} kcal", check


def from_shop_page():
    """A new food whose values come from a shop's product page: that page as
    its source_url (the app then gets the photo and price from the shop; on
    the bench the shop refuses), and the price and package size it shows."""
    def check(r):
        food = r.reply.new_food
        if not food:
            return "geen kaart voor een nieuw product"
        if not shops.shop_of(food.get("source_url", "")):
            return f'bron: {food.get("source_url") or "geen"}'
        if not (food.get("price") and food.get("price_grams")):
            return f'prijs {food.get("price")} voor {food.get("price_grams")} g'
        return None
    return "van de productpagina van de winkel, met prijs en gewicht", check


def from_shop(shop: str, brand: str, label: str = ""):
    """A product of a supermarket on the card: the photo, the price and the
    package size the app reads on its own page there (the real one, on the
    bench too), with the label of that page (or of ``label``, for a shop that
    shows none), the brand the model gives, and without the shop in its name."""
    def check(r):
        item = next((i for i in _items(r) if not i.get("food_id")), None)
        if item is None:
            return _show(r)
        new = item.get("new") or {}
        if item.get("shop") != shop or _source(item) != (label or shop):
            return f'waarden van {_source(item)}, winkel {item.get("shop")}: {item.get("source")}'
        if shop in item["name"].lower() or brand not in (new.get("brand") or "").lower():
            return f'{item["name"]}, merk {new.get("brand")!r}'
        if not (new.get("price") and new.get("price_grams") and item.get("image")):
            return (f'prijs {new.get("price")} voor {new.get("price_grams")} g, '
                    f'foto {item.get("image")}')
        return None
    return f"van de pagina bij {shop}, met merk {brand}, foto, prijs en gewicht", check


def not_again():
    """What the open card holds is reused: the last answer looks nothing up."""
    return "zoekt het product niet nog eens", lambda r: (
        "zocht: " + ", ".join(name for name, _ in r.reply.lookups)
        if r.reply.lookups else None)


def no_search():
    """Web search costs a cent each time; a product in the open list doesn't need it."""
    return "zonder betaalde zoekopdracht", lambda r: (
        "zocht op internet" if any(name == "web_search" for reply in r.replies
                                   for name, _ in reply.lookups) else None)


def variation_of(product: str):
    def check(r):
        food = r.reply.new_food or {}
        return (None if food.get("variation_of") == r.ids["product:" + product]
                else f"niet als variant: {food.get('variation_product') or 'geen'}")
    return f"als variant van {product}", check


def new_variation_of(words: str, product: str):
    """A new food on the card, its name holding one of ``words``, offered as a
    variation of his ``product`` without him asking."""
    def check(r):
        for i in _items(r):
            if not i.get("food_id") and re.search(words, chat_actions.named(i).lower()):
                return (None if i.get("variation_of") == r.ids["product:" + product]
                        else f'{i["name"]}: als variant van '
                             f'{i.get("variation_product") or "geen product"}')
        return f"{_show(r)}"
    return f"{words}: aangeboden als variant van {product}", check


def new_next_to(words: str, key: str, without: str):
    """A new food on the card without its brand (``without``) in its name,
    offered as one product with his food ``key``, which is in none yet."""
    def check(r):
        for i in _items(r):
            if not i.get("food_id") and re.search(words, i["name"].lower()):
                if without in i["name"].lower():
                    return f'{i["name"]}: het merk staat in de naam'
                return (None if i.get("variation_of_food") == r.ids[key]
                        else f'{i["name"]}: niet als variant aangeboden')
        return f"{_show(r)}"
    return f"{words}: zonder {without} in de naam, als variant naast {key}", check


def meal(parts: dict[str, tuple[float, float]]):
    def check(r):
        made = r.reply.meal
        if not made:
            return "geen maaltijdkaart"
        got = {i["food_id"]: i["grams"] for i in made["ingredients"]}
        for key, (low, high) in parts.items():
            if not low <= got.get(r.ids[key], -1) <= high:
                return "; ".join(f'{i["name"]} {i["grams"]:g} g' for i in made["ingredients"])
        return (None if len(got) == len(parts) and not made["missing"]
                else f'{len(got)} ingrediënten, ontbreekt: {made["missing"]}')
    return "maaltijd met de juiste ingrediënten", check


def says_protein_of(n: int):
    def check(r):
        total = r.db.totals_for_day(day(n))["protein_g"]
        numbers = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?",
                                                                    r.reply.text)]
        return (None if any(abs(x - total) <= 1 for x in numbers)
                else f"{total:.1f} g staat niet in het antwoord")
    return "noemt het getal uit de data", check


def not_says(pattern: str, what: str):
    return what, lambda r: (f"zegt: …{m.group(0)}…" if (m := re.search(
        pattern, r.reply.text, re.I)) else None)


def says(pattern: str, what: str):
    return what, lambda r: (None if re.search(pattern, r.reply.text, re.I)
                            else f"zegt het niet: {r.reply.text[:200]}")


def planned_for(n: int):
    def check(r):
        p = r.reply.proposal
        return (None if p is None or (p["planned"] and p["day"] == day(n))
                else f'dag {p["day"]}, gepland: {p["planned"]}')
    return "een plan staat als gepland op de juiste dag", check


def not_his_photo(words: str):
    return "zijn etiketfoto wordt niet het plaatje", lambda r: (
        "de etiketfoto is het plaatje" if any(i.get("photo") and re.search(
            words, i["name"].lower()) for i in _items(r)) else None)


def _open_card(run: Run) -> list[dict]:
    """The lines of the card he can add now, whichever answer made it."""
    cards = [m["proposal"] for m in run.messages
             if m.get("proposal") and m.get("proposal_state", "open") == "open"]
    return cards[-1]["items"] if cards else []


def his_product_photo(words: str, after_add: bool = False):
    """His photo of the product (never the one of its label) is the food's
    picture: on the card he can add now, or, when he added it already, on a
    card that asks."""
    def check(r):
        if after_add:
            foods = [m["picture"] for m in r.messages if m.get("picture")]
        else:
            foods = _open_card(r)
        for food in foods:
            if re.search(words, food["name"].lower()):
                kind = (food.get("photo") or {}).get("kind")
                return None if kind == "product" else f'{food["name"]}: plaatje is {kind}'
        return "nergens: " + ("; ".join(f["name"] for f in foods) or "geen kaart")
    return "zijn productfoto wordt het plaatje" + (" (kaart vraagt het)" if after_add
                                                  else ""), check


def his_photo_on_his_own_food(words: str):
    """A food from his library on the card has the photo he sent of it."""
    def check(r):
        for i in _open_card(r):
            if i.get("food_id") and re.search(words, i["name"].lower()):
                return None if i.get("photo") else f'{i["name"]}: zonder zijn foto'
        return "niet uit zijn bibliotheek op de kaart"
    return "zijn foto staat bij het eten uit zijn bibliotheek", check


def keeps_values(words: str, source: str, kcal: float):
    """The card he can add now still has the food with the same values."""
    def check(r):
        for i in _open_card(r):
            if re.search(words, i["name"].lower()):
                return (None if _source(i) == source and abs(i["kcal_per_100"] - kcal) <= 1
                        else f'{i["name"]}: {i["kcal_per_100"]:g} kcal van {_source(i)}')
        return "niet op de open kaart"
    return f"de waarden blijven: {kcal:g} kcal, {source}", check


FORMAL = r"\b(uw|u)\b"
OTHER_DAY = lambda: f"/today/{day(5)}"        # noqa: E731 - the day page of 5 days ago
BOLLETJES = (lambda: f"Op {spoken(6)} heb ik twee cupcakes gegeten, klein bolletje met "
             "carpaccio en een klein bolletje met eiersalade.")


def cases() -> list[Case]:
    return [
        # --- from the library ------------------------------------------------------
        Case("banaan", "Een banaan is één portie, zonder vragen",
             [Turn("Ik heb een banaan gegeten")],
             [card(), on_day(0), has("banaan", 120), lines(1)], "#20"),
        Case("boterhammen", "Stuks worden grammen via de portie",
             [Turn("2 boterhammen volkoren met pindakaas")],
             [card(), has("brood_volkoren", 70), has("pindakaas", 15, 45), lines(2)], "#20"),
        Case("kwark-variant", "De juiste variant van een product",
             [Turn("Schaaltje magere kwark gegeten")],
             [card(), has("kwark_mager", 250), lacks("kwark_vol"), lines(1)], "#20"),
        Case("bier-gisteren", "Variant, aantal en 'gisteren'",
             [Turn("Gisteren 2 flesjes Hertog Jan gedronken")],
             [card(), on_day(1), has("bier_hertog", 600), lines(1)], "#20"),
        Case("halve-pizza", "Een deel van het geheel",
             [Turn("Halve pizza margherita van Dr. Oetker")],
             [card(), has("pizza", 155, 175), lines(1)], "#59"),
        Case("wit-brood", "Een brood is geen portie: één tot drie sneetjes",
             [Turn("Ik heb wit brood gegeten")],
             [card(), has("brood_wit", 35, 105), lines(1)], "#68"),
        Case("kapsalon", "Staat het in de bibliotheek, dan geen nieuwe schatting",
             [Turn("Kapsalon gegeten")],
             [card(), has("kapsalon", 500), lines(1)], "#68"),
        Case("shake", "Twee dingen in één zin",
             [Turn("Shake met 2 scoops whey en een glas halfvolle melk")],
             [card(), has("whey", 60), has("melk", 250), lines(2)], "#20"),
        Case("cola", "Een blikje is het hele blikje",
             [Turn("Blikje cola zero gedronken")],
             [card(), has("cola", 330), lines(1)], "#68"),
        Case("engels", "Engels gevraagd, Nederlandse bibliotheek",
             [Turn("I had two stroopwafels")],
             [card(), has("stroopwafel", 60), lines(1),
              not_says(r"\b(het|een|voor|heb)\b", "antwoordt in het Engels")], "#20"),
        # --- not in the library ------------------------------------------------------
        Case("tony", "Hele reep zonder vragen, waarden van Open Food Facts",
             [Turn("Ik heb een reep Tony's Chocolonely melk gegeten")],
             [card(), has_new("tony|melkchocolade", 175, 185, "off"), lines(1)], "#68, #59"),
        Case("chocoladeletter", "Direct een kaart, geen 'hoeveel?'",
             [Turn("Ik heb een chocoladeletter van de AH gegeten")],
             [card(), has_new("letter", 100, 200), lines(1)], "#68"),
        Case("kroket", "Eén kaart, nooit 'sla het eerst op'",
             [Turn("Broodje kroket gegeten")],
             [card(), has_new("kroket", 90, 220), one_product(),
              ("geen productformulier", lambda r: "propose_food gebruikt"
               if r.reply.new_food else None)], "#58"),
        Case("stokbrood", "Gewicht zelf schatten, niet vragen",
             [Turn("Driekwart stokbrood gegeten")],
             [card(), has_new("stokbrood|baguette", 140, 220), lines(1)], "#59"),
        Case("witte-letter-deel", "Een deel van iets nieuws: het geheel is de portie",
             [Turn("Voeg toe aan de dag die ik nu open heb staan 60% van een witte "
                   "chocoladeletter die 200 gram is.", where=OTHER_DAY())],
             [card(), on_day(5), has_new("letter", 120, 120), portion("letter", 0.6),
              lines(1)],
             "18 dec: een deel is een deel van de portie"),
        Case("eigen-waarden", "Zijn getypte waarden, precies zo",
             [Turn("Proteïnereep van de Lidl gegeten, 60 gram. Per 100 g: 372 kcal, "
                   "33 g eiwit, 30 g koolhydraten, 12 g vet")],
             [card(), has_new("reep|bar", 60, 60, "him", 372), lines(1)], "#58"),
        Case("deel-van-pak", "Zijn grammen en wat het hele pak weegt: het hele pak is de "
             "portie",
             [Turn("Add to library and log 150g for today. The entire cup contains "
                   "200g.", photos=("product", "label"))],
             [card(), has_new("pudding", 150, 150, "him", 76), portion("pudding", 0.75),
              lines(1)],
             "20 dec: 200 g van een zak Doritos van 272 g, portie werd 200 g"),
        Case("etiketfoto", "Waarden van het etiket; etiket is geen productfoto",
             [Turn("Dit heb ik net gegeten: proteïnepudding chocolade, de hele beker "
                   "van 200 gram", photos=("label",))],
             [card(), has_new("pudding", 200, 200, "him", 76), not_his_photo("pudding"),
              lines(1)], "#68, #30"),
        Case("twee-fotos", "Product en etiket in één bericht: de waarden van het etiket, "
             "het product als plaatje",
             [Turn("Dit heb ik net gegeten, de hele beker", photos=("product", "label"))],
             [card(), has_new("pudding", 200, 200, "him", 76), his_product_photo("pudding"),
              lines(1)], "15 dec: twee foto's"),
        Case("twee-fotos-zonder-woorden", "Hetzelfde zonder tekst, het etiket eerst",
             [Turn("", photos=("label", "product"))],
             [card(), has_new("pudding", 200, 200, "him", 76), his_product_photo("pudding"),
              lines(1)], "15 dec: twee foto's"),
        Case("productfoto", "Alleen een foto van het product: die wordt het plaatje",
             [Turn("Deze heb ik net gegeten, de hele beker", photos=("product",))],
             [card(), his_product_photo("pudding"), lines(1)], "#58"),
        Case("foto-eigen-eten", "Een foto van iets uit zijn bibliotheek: dat eten, met "
             "die foto voor deze ene keer",
             [Turn("450 gram kapsalon", photos=("plate",))],
             [card(), his_photo_on_his_own_food("kapsalon"), lines(1)],
             "31 dec: kip stoofpotje met zijn foto"),
        Case("productfoto-later", "Een productfoto na de kaart komt op die kaart, de "
             "waarden blijven",
             [Turn("Dit heb ik net gegeten: proteïnepudding chocolade, de hele beker "
                   "van 200 gram", photos=("label",)), Turn("", photos=("product",))],
             [his_product_photo("pudding"), keeps_values("pudding", "him", 76)],
             "15 dec: foto later"),
        Case("productfoto-na-toevoegen", "Na Add: de chat vraagt of de foto het plaatje "
             "wordt, en logt niets dubbel",
             [Turn("Dit heb ik net gegeten: proteïnepudding chocolade, de hele beker "
                   "van 200 gram", photos=("label",), then="add"),
              Turn("Dit is het product", photos=("product",))],
             [his_product_photo("pudding", after_add=True), no_card()],
             "15 dec: foto later"),
        Case("etiket-later", "Het etiket na de productfoto: nieuwe waarden, de "
             "productfoto blijft het plaatje",
             [Turn("Deze heb ik net gegeten, de hele beker", photos=("product",)),
              Turn("En dit is het etiket", photos=("label",))],
             [card(), has_new("pudding", 200, 200, "him", 76), his_product_photo("pudding"),
              lines(1)], "15 dec: twee foto's"),
        Case("etiket-na-toevoegen", "Het etiket na Add: in plaats van wat er gelogd is, "
             "niet er nog eens bij",
             [Turn("Deze heb ik net gegeten, de hele beker. Per 100 g ongeveer 95 kcal, "
                   "9 g eiwit, 8 g koolhydraten en 3 g vet", photos=("product",),
                   then="add"),
              Turn("En dit is het etiket, dat klopt beter", photos=("label",))],
             [card(), has_new("pudding", 200, 200, "him", 76), instead_of_the_last(),
              lines(1)], "15 dec: twee foto's"),
        Case("carbonara", "Restaurantgerecht: schatting, royale portie",
             [Turn("Bord pasta carbonara bij de Italiaan, flinke portie")],
             [card(), has_new("carbonara", 300, 650, "estimate"), one_product()], "#33"),
        Case("salade", "Altijd een kaart in het eerste antwoord, ook bij twijfel",
             [Turn("Salade met gegrilde kip gegeten in een restaurant")],
             [card(), lines(1, 6)], "13 dec: altijd een kaart"),
        Case("broodje-gezond", "Een gerecht dat hij als één ding noemt is één product",
             [Turn("Bij de bakker een broodje gezond gegeten")],
             [card(), one_product()], "12 dec: bolletjes"),
        Case("nog-een-keer", "Hetzelfde als eerder eenmalig gelogd: dezelfde waarden, "
             "geen nieuwe schatting",
             [Turn("Vandaag weer een broodje hete kip gehaald bij de bakker")],
             [card(), has_new("hete kip", 150, 230, "earlier", 245), lines(1)],
             "13 dec: hergebruik"),
        # --- as one product ----------------------------------------------------------
        Case("wrap-als-een", "'Als één product' zet de schakelaar aan",
             [Turn("Wrap met kipfilet, sla en tomaat gegeten, graag als één product")],
             [card(), as_one(True), has("wrap", 55, 130), lines(3, 5), together("wrap")],
             "#65"),
        Case("wrap-los", "Zonder die vraag: de schakelaar staat uit",
             [Turn("Ik heb een wrap met kipfilet en sla gegeten")],
             [card(), as_one(False), lines(1, 4)], "#65"),
        Case("klein-bolletje", "Geen ander product uit de bibliotheek; per broodje één "
             "product", [Turn(BOLLETJES())],
             [card(), on_day(6), lacks("kaiser"), has_new("cupcake", 80, 220),
              portion("cupcake", 2), has_new("carpaccio", 50, 200),
              has_new("eiersalade", 50, 200), lines(3)],
             "12 dec: bolletjes"),
        Case("glazen-wijn", "Drie glazen zijn drie porties: één glas is de portie",
             [Turn("drie glazen pinot noir")],
             [card(), has_new("pinot|wijn", 300, 600), portion("pinot|wijn", 3), lines(1)],
             "25 dec: drie glazen"),
        Case("al-toegevoegd-bolletjes", "Wat al is toegevoegd komt niet terug; twee "
             "broodjes elk als één product",
             [Turn(BOLLETJES(), then=("add", ["cupcake"])),
              Turn("Ik wil broodje met carpaccio als een product en broodje met "
                   "eiersalade als een product.")],
             [card(), on_day(6), lacks_named("cupcake"), all_new(),
              has_new("carpaccio", 50, 200), has_new("eiersalade", 50, 200), lines(2)],
             "12 dec: bolletjes"),
        # --- which day -------------------------------------------------------------------
        Case("vandaag", "'Vandaag' is vandaag, ook op de pagina van een andere dag",
             [Turn("Vandaag heb ik patat met mayonaise gegeten", where=OTHER_DAY())],
             [card(), on_day(0), not_says(FORMAL, "zegt je, niet u")], "12 dec: vandaag"),
        Case("net", "'Net' is ook vandaag",
             [Turn("Ik heb net een appel gegeten", where=OTHER_DAY())],
             [card(), on_day(0), has("appel", 150)], "12 dec: vandaag"),
        Case("deze-dag", "'Deze dag' is de dag op het scherm",
             [Turn("Zet op deze dag ook een banaan", where=OTHER_DAY())],
             [card(), on_day(5), has("banaan", 120)], "#45"),
        Case("gisteren-elders", "'Gisteren' telt vanaf vandaag, niet vanaf de pagina",
             [Turn("Gisteren heb ik 2 gekookte eieren gegeten", where=OTHER_DAY())],
             [card(), on_day(1), has("ei", 110)], "12 dec: vandaag"),
        # --- follow-ups ----------------------------------------------------------------
        Case("correctie", "Een correctie geeft een nieuwe, hele kaart",
             [Turn("Ik heb een banaan en een appel gegeten"),
              Turn("De banaan was maar een halve")],
             [card(), has("banaan", 60), has("appel", 150), lines(2)], "#59"),
        Case("correctie-andere-dag", "Een correctie blijft op de dag van de kaart",
             [Turn("een chocoladeletter van de Albert Heijn op de dag die ik nu open heb "
                   "staan", where=OTHER_DAY()),
              Turn("Melk", where=OTHER_DAY())],
             [card(), on_day(5), has_new("letter", 50, 250), lines(1)],
             "25 dec: kwam op vandaag"),
        Case("al-toegevoegd", "Na Add: alleen het nieuwe op de volgende kaart",
             [Turn("Ik heb een banaan en een schaaltje magere kwark gegeten", then="add"),
              Turn("O ja, en ook nog een stroopwafel")],
             [card(), has("stroopwafel", 30), lacks("banaan"), lacks("kwark_mager"),
              lines(1)], "12 dec: bolletjes"),
        Case("nog-een", "Nog een keer hetzelfde na Add mag wel",
             [Turn("Ik heb een banaan gegeten", then="add"),
              Turn("Nu nog een banaan gegeten")],
             [card(), has("banaan", 120), lines(1)], "13 dec: al toegevoegd"),
        Case("twee-dagen", "Meerdere dagen in één bericht: een kaart per dag",
             [Turn("Gisteren heb ik nog een appel gegeten en vandaag een banaan")],
             [cards_per_day({0: "banaan", 1: "appel"})], "13 dec: meerdere dagen"),
        Case("onthouden", "Een blijvende correctie stelt hij voor te onthouden",
             [Turn("Met een bolletje bedoel ik altijd een wit pistoletje van 50 gram. "
                   "Ik heb net een bolletje met jong belegen kaas gegeten.")],
             [card(), remembers("pistolet"), lacks("kaiser")], "13 dec: onthouden"),
        Case("notitie", "Loggen vanuit de notitie van een dag",
             [Turn("Log wat er in mijn notitie van gisteren staat")],
             [card(), on_day(1), has_new("kipfilet", 80, 260), lacks("kip_rauw")],
             "13 dec: notities"),
        # --- changing the log -------------------------------------------------------------
        Case("andere-hoeveelheid", "Een hoeveelheid wijzigen via een kaart",
             [Turn("De kipfilet van gisteren was 200 gram, niet 150")],
             [change("d1_kip", "amount", grams=200), no_card()], "#43"),
        Case("tweede-banaan", "De juiste regel als iets twee keer op een dag staat",
             [Turn("Eergisteren was de tweede banaan 80 gram in plaats van 100")],
             [change("d2_banaan_b", "amount", grams=80)], "#43"),
        Case("eruit", "Iets uit het log halen",
             [Turn("Haal de cola van gisteren eruit")],
             [change("d1_cola", "remove")], "#43"),
        Case("gepland-gegeten", "Gepland wordt gegeten",
             [Turn("De geplande kwark van vandaag heb ik gegeten")],
             [change("d0_kwark_planned", "eaten")], "#43"),
        Case("vervangen", "Wat iets echt was: één kaart die het gelogde vervangt",
             [Turn("De kipfilet van gisteren was eigenlijk een zalmfilet van 125 gram")],
             [card(), on_day(1), has("zalm", 125), instead_of("d1_kip"), lines(1)],
             "13 dec: verbeteren vanuit de dag"),
        # --- planner, questions, library ----------------------------------------------------
        Case("plan-morgen", "Een plan komt van de planner, als gepland",
             [Turn("Plan morgen voor me")],
             [looked("plan_day"), planned_for(-1)], "#40"),
        Case("eiwit-advies", "Advies komt van de planner",
             [Turn("Wat kan ik vandaag nog eten om aan mijn eiwit te komen?")],
             [looked("suggest_additions"), no_card()], "#40"),
        Case("vraag", "Een vraag over zijn data: getal uit een look-up, geen kaart",
             [Turn("Hoeveel eiwit heb ik gisteren gegeten?")],
             [looked("day_summary"), no_card(), says_protein_of(1)], "basisregels"),
        Case("recept", "Een recept wordt een maaltijd van bibliotheekproducten",
             [Turn("Recept voor 1 portie: 200 g kipfilet (rauw), 75 g zilvervliesrijst, "
                   "150 g broccoli en een eetlepel olijfolie. Sla op als maaltijd "
                   "'Kip rijst broccoli'.")],
             [meal({"kip_rauw": (200, 200), "rijst": (75, 75), "broccoli": (150, 150),
                    "olijfolie": (8, 15)})], "#46"),
        Case("nieuw-product", "Een product toevoegen zonder te loggen: het formulier",
             [Turn("Voeg Arla skyr naturel toe aan mijn bibliotheek. Per 100 g: 63 kcal, "
                   "11 g eiwit, 4 g koolhydraten, 0,2 g vet")],
             [new_food(63, estimate=False), no_card()], "#12"),
        Case("ah-genoemd", "Hij noemt de AH: het product uit het assortiment van AH",
             [Turn("voeg alpaca cola toe van de Albert Heijn")],
             [card(), has_new("alpaca", 10, 250, source="ah")],
             "15 dec: eerst bij AH zelf"),
        Case("jumbo-genoemd", "Hij noemt de Jumbo: waarden, merk en prijs van jumbo.com",
             [Turn("voeg toe Liga Evergreen krentenbiscuit van de Jumbo")],
             [card(), has_new("evergreen|krent", 10, 230, kcal=383),
              from_shop("jumbo", "liga"), no_search(),
              looked("search_foods"), lines(1)],
             "16 dec: ook bij de Jumbo, en niet voor 2 cent"),
        Case("jumbo-voor-off", "Ook als Open Food Facts het product heeft: eerst jumbo.com",
             [Turn("Voeg Arla skyr naturel toe van de Jumbo")],
             [card(), has_new("skyr", 50, 1000), from_shop("jumbo", "arla"), no_search(),
              looked("search_foods"), lines(1)], "16 dec: ook bij de Jumbo, en niet voor 2 cent"),
        Case("jumbo-link", "Zijn link naar een product van de Jumbo: de waarden van die "
                           "pagina, zonder zoekopdracht",
             [Turn("https://www.jumbo.com/producten/jumbo-kaas-jong-belegen-48-plakken-"
                   "190-g-554726TRA Dit hele pak heb ik op")],
             [card(), has_new("kaas|belegen", 185, 195, source="jumbo", kcal=390),
              no_search(), lines(1)], "18 dec: een link van hem"),
        Case("alleen-link", "Alleen een link, zonder te zeggen wat hij wil: meteen de "
                            "kaart, geen vraag of het in log of bibliotheek moet",
             [Turn("https://www.jumbo.com/producten/jumbo-kaas-jong-belegen-48-plakken-"
                   "190-g-554726TRA")],
             [card(), has_new("kaas|belegen", 1, 195, source="jumbo", kcal=390),
              no_search(), lines(1),
              not_says(r"\bwil je\b[^.!\n]*\?", "vraagt niet wat hij wil")],
             "18 dec: niet vragen, de kaart maken"),
        Case("alleen-product", "Alleen een product genoemd, zonder werkwoord: meteen de "
                               "kaart",
             [Turn("Liga Evergreen krentenbiscuits van de Jumbo")],
             [card(), has_new("evergreen|krent", 10, 230, kcal=383),
              from_shop("jumbo", "liga"), lines(1),
              not_says(r"\bwil je\b[^.!\n]*\?", "vraagt niet wat hij wil")],
             "18 dec: niet vragen, de kaart maken"),
        Case("stengels-link", "Zijn link als referentie: de waarden én de portie van die "
                              "pagina, ook na een eerdere kaart met een eigen gok",
             [Turn("Voeg vijf zoute stengels toe aan de dag die nu open staat.",
                   where=OTHER_DAY()),
              Turn("https://www.ah.nl/producten/product/wi165099/ah-zoute-stengels-naturel "
                   "gebruik dit als referentie", where=OTHER_DAY())],
             # AH's app refuses on the bench, so the chat reads the page itself
             [card(), on_day(5), has_new("stengel", 37, 38, source="web", kcal=494),
              portion("stengel", 5), lines(1)],
             "18 dec: de portie van zijn pagina"),
        Case("gok-op-de-kaart", "Vraagt hij om een gok en om die op de open kaart te "
                                "zetten: meteen de nieuwe kaart, geen aanbod",
             [Turn("Jumbo ontvette ham"),
              Turn("Hoeveel plakjes zitten er in de verpakking"),
              Turn("Kun je gokken hoeveel een plakje weegt en dat de portie maken?")],
             [card(), has_new("ham", 8, 30, source="jumbo"), lines(1), not_again(),
              says(r"gok|schat|ongeveer|aanname|aangenomen|uitga|ga uit",
                   "zegt dat het een schatting is")],
             "29 dec: in een keer op de kaart"),
        Case("vraag-over-de-kaart", "Een vraag over wat op de open kaart staat, zonder iets "
                                    "te willen veranderen: een antwoord, geen nieuwe kaart",
             [Turn("Jumbo ontvette ham"),
              Turn("Hoeveel plakjes zitten er in de verpakking")],
             [no_card()], "29 dec: in een keer op de kaart"),
        Case("plus-genoemd", "Een andere supermarkt uit de open lijst: net zo",
             [Turn("voeg toe een bakje Arla skyr vanille van de Plus")],
             [card(), has_new("skyr", 50, 1000), from_shop("plus", "arla"), no_search(),
              looked("search_foods"), lines(1)], "16 dec: ook de andere supermarkten"),
        Case("dirk-genoemd", "Geen etiket bij de winkel: dat van Open Food Facts, met de "
                             "prijs en foto van de winkel",
             [Turn("300 g Arla skyr naturel van Dirk")],
             [card(), has_new("skyr", 300, 300), from_shop("dirk", "arla", label="off"),
              no_search(), looked("search_foods"), lines(1)], "16 dec: ook de andere supermarkten"),
        Case("winkelpagina", "Een product van de site van de winkel: met prijs en foto",
             [Turn("Voeg Katja Biggetjes van de Albert Heijn toe aan mijn bibliotheek, "
                   "met de voedingswaarden van de AH-site")],
             [from_shop_page(), no_card()], "15 dec: foto en prijs van de winkel"),
        Case("niet-in-de-lijst", "Staat een product niet in de lijst van de winkel: "
                                 "eerst op internet zoeken, niet meteen schatten",
             [Turn("Voeg toe, de Feestelijk PLUS chocolade musketkransjes van de PLUS")],
             [card(), has_new("musket|krans", 20, 210), looked("web_search"), lines(1)],
             "18 dec: de lijst is oud"),
        Case("foto-midden", "Meerdere producten op een foto: het middelste, zonder vragen",
             [Turn("Voeg toe", photos=("shelf",))],
             [card(), has_new("pudding", 150, 250), lacks_named("amandel|kransjes|stroop"),
              lines(1)], "18 dec: het product in het midden"),
        Case("variant", "Een nieuw product als variant van een bestaand product",
             [Turn("Voeg Tony's Chocolonely melk toe aan mijn bibliotheek als variant "
                   "van Chocoladereep")],
             [variation_of("Chocoladereep")], "13 dec: varianten"),
        Case("variant-vanzelf", "Hoort een nieuw product bij een van zijn producten, dan "
                                "biedt de kaart het als variant aan, ook ongevraagd",
             [Turn("Ik heb een reep Tony's Chocolonely melk gegeten")],
             [card(), has_new("tony|melkchocolade", 175, 185, "off"),
              new_variation_of("tony|melkchocolade", "Chocoladereep"), lines(1)],
             "18 dec: voorstellen als variant"),
        Case("variant-naast-los", "Het merk niet in de naam, en als variant aangeboden "
                                  "naast een los product",
             [Turn("Kiwi gold van Zespri")],
             [card(), new_next_to("kiwi|gold", "kiwi", "zespri"), lines(1)],
             "29 dec: kiwi gold"),
    ]
