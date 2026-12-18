"""Supermarkets (16 December): "2 cents, that's a lot for just a single
product". Most of it was the paid web search that found the product's page.
The app now finds it in Checkjebon's open list, for free, at Jumbo and the
other shops in it, and reads the label, the photo and the price on the page.
Scripted client, a small list and pages in the shape of the real ones that
day, shortened: no network, no key."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
import requests

from nutrition import assistant, chat, chat_actions, importer, photopick, shops
from tests.test_chat import Scripted, instructions, response, text, use

LIGA = "liga-evergreen-krenten-6x2-biscuits-225-g-208912STK"
LIST = [
    {"n": "ah", "u": "https://www.ah.nl/producten/product/", "c": "AH", "d": [
        {"n": "Liga Evergreen krenten", "l": "wi3771/liga-evergreen-krenten", "p": 2.89, "s": "225 g"}]},
    {"n": "aldi", "u": "https://www.aldi.nl/producten/", "c": "ALDI", "d": []},
    {"n": "dirk", "u": "https://www.dirk.nl/boodschappen/x/x/x/", "c": "Dirk", "d": [
        {"n": "Arla Skyr naturel", "l": "12427", "p": 1.85, "s": "450 g"}]},
    {"n": "hoogvliet", "u": "https://www.hoogvliet.com/product/", "c": "Hoogvliet", "d": [
        {"n": "Hoogvliet Mini varkenssate", "l": "hoogvliet-mini-varkenssate3", "p": 2.49, "s": "100 gram"}]},
    {"n": "jumbo", "u": "https://www.jumbo.com/producten/", "c": "Jumbo", "d": [
        {"n": "Jumbo Krenten 250 g", "l": "jumbo-krenten-250-g-736593ZK", "p": 1.99, "s": "250 g"},
        {"n": "Liga Evergreen Appelsmaak 6x2 biscuits 250 g",
         "l": "liga-evergreen-appelsmaak-6x2-biscuits-250-g-208880STK", "p": 2.89, "s": ""},
        {"n": "Liga Evergreen Krenten XL Voordeelverpakking 9x2 biscuits 337.5 g",
         "l": "liga-evergreen-krenten-xl-9x2-biscuits-3375-g-404868DS", "p": 3.89, "s": ""},
        {"n": "Liga Evergreen Krenten 6x2 biscuits 225 g", "l": LIGA, "p": 9.99, "s": ""},
        {"n": "Calvé Pindakaas Regular 350 g", "l": "calve-pindakaas-350-g-216438STK", "p": 3.99, "s": "350 g"},
        {"n": "Knorr Champignon Crème Cup-a-Soup 10 x 175 ml",
         "l": "knorr-champignon-creme-cup-a-soup-10-x-175-ml-391050DS", "p": 6.19, "s": "10 x 17 g"}]},
    {"n": "lidl", "u": "https://boodschaapje.nl/product/", "c": "Lidl", "d": [
        {"n": "Skyr naturel", "l": "144376", "p": 1.49, "s": "500 g"}]},
    {"n": "plus", "u": "https://www.plus.nl/product/", "c": "PLUS", "d": [
        {"n": "Arla Skyr naturel", "l": "arla-skyr-naturel-beker-450-g-726914", "p": 1.99, "s": "Per 450 g"}]}]

# the label of the skyr as each shop writes it
SKYR = {"energy_kcal": 60, "protein_g": 10, "carbs_g": 4, "sugar_g": 4, "salt_g": 0.14,
        "sodium_mg": 56}
PLUS = """---
canonical: https://www.plus.nl/product/arla-skyr-naturel-beker-450-g-726914
meta-og:image: https://images.ctfassets.net/s0lod/726914_M/614b/726914.png
meta-og:url: https://www.plus.nl/product/arla-skyr-naturel-beker-450-g-726914
---

# Arla Skyr naturel yoghurt 0% vet

Per Beker 450 g (per kilo €4.87)

2.

19

Toevoegen

### Voedingswaarden

Deze waarden gelden voor het niet bereide product

Voedingswaarden per

100 gram

*Voedingswaarden*

| Voedingsstof | Hoeveelheid | Referentie inname |
| --- | --- | --- |
| Energie KJ | 255 kilojoule |  |
| Energie KC | 60 KC |  |
| Vet | 0 gram |  |
| Waarvan verzadigd vet | 0 gram |  |
| Waarvan meervoudig onverzadigd vet | 0.6 gram |  |
| Koolhydraten | 4 gram |  |
| Waarvan suikers | 4 gram |  |
| Eiwitten | 10 gram |  |
| Zout | 0.14 gram |  |
| Natrium | 0 gram |  |
| Toegevoegde suikers | 0 gram |  |

### Wettelijke informatie
"""
HOOGVLIET = """---
canonical: https://hoogvliet.nl/product/arla-skyr-naturel-671013000
meta-og:image: https://static.hoogvliet.nl/ecom/product/671013000.jpg
---

# Arla Skyr naturel

450 gram - Prijs per kilo €4.42

1.49

1.99

Voeg toe aan winkelmand

## Productinformatie

### Voedingswaarde per 100 Gram

| Energie | 255 Kilojoule |
| --- | --- |
| Energie | 60 Kilocalorie |
| Eiwitten | 10 Gram |
| Koolhydraten | 4.0 Gram |
| Zout | 0.14 Gram |
| Vetzuren, totaal verzadigd | 0 Gram |
| Suikers, totaal | 4.0 Gram |
| Totale vetten | 0 Gram |

Disclaimer

## Andere soorten

### [Melkan Skyr naturel](https://hoogvliet.nl/product/melkan-skyr-naturel-071913000)

500 gram

9.99
"""
SPAR = """---
canonical: https://www.spar.nl/arla-yoghurt-skyr-naturel-3204332/
---

![Arla yoghurt skyr naturel voorkant](https://media.spar.nl/blur-square/arla-34331.jpg)

# Arla yoghurt skyr naturel

### [Arla](https://www.spar.nl/boodschappen/merk-arla/)

2 . 45

## 450 Gram

## voedingswaarden

Deze waarden gelden voor het onbereide product

**soort** **per 100 gram**

Eiwitten 10.0 g

Energie (kcal) 60.0 kcal

Koolhydraten 4.0 g

Suiker (totaal)* 4.0 g

Transvetzuren 0.3 g

Vetten 0.0 g

Vetzuren, totaal verzadigd 0.0 g

Zout 0.14 g

---

anderen kochten ook

2.

29
"""
POIESZ = """---
title: Arla Skyr Naturel | Poiesz Supermarkten
---

![Arla Skyr Naturel](https://images.poiesz-supermarkten.nl/artikelen/723004.png?width=448)

# Arla Skyr Naturel

450 Gram5.09 per KG

229

### Over onze product- en prijsinformatie

### Voedingswaarden

Voedingswaarde per

100 gr

Koolhydraten

4 g

Energie

60 kcal

Vetzuren, totaal verzadigd

0 g

Vetten

0 g

Eiwitten

10 g

Zout

0,14 g

Suikers

4 g

### Bewaar en/of gebruiksadvies
"""
DIRK = """---
canonical: https://www.dirk.nl/boodschappen/x/x/x/12427
meta-og:image: https://web-fileserver.dirk.nl/artikelen/368821.png?width=800
---

# Arla Skyr naturel

450 g

VOEG TOE

450 GRAM van 1.99

149

### Ingrediënten

### Voedingswaarden

### Afzender en adres
"""
VOMAR = """---
canonical: https://www.vomar.nl/producten/vers/zuivel-boter-eieren/arla-skyr-naturel/117281
meta-og:image: https://d3vricquk1sjgf.cloudfront.net/product-images/8a66.png
---

# Arla Skyr Naturel

450 gram

€\xa01,99

### Lage prijzen
"""
JUMBO = f"""---
canonical: https://www.jumbo.com/producten/{LIGA}
meta-og:image: https://www.jumbo.com/dam-images/fit-in/360x360/Products/208912.png
meta-og:url: https://www.jumbo.com/producten/{LIGA}
---

# Liga Evergreen Krenten 6x2 biscuits 225 g

Prijs: € 2,89

289

€ 12,84 per kilo

## Voedingswaarden

| Voedingswaarden |  | Per 100 g | Per 100 g, %ADH | Per 38 g |
| --- | --- | --- | --- | --- |
| Energie |  | 1612.0 kJ |  | 605.0 kJ |
|  |  | 383.0 kCal |  | 144.0 kCal |
| Vetten |  | 9.1 g |  | 3.4 g |
| Koolhydraten |  | 65.0 g |  | 24.0 g |
| Eiwitten |  | 6.9 g |  | 2.6 g |

### Productomschrijving
"""
SOUP = """---
canonical: https://www.jumbo.com/producten/knorr-champignon-creme-cup-a-soup-10-x-175-ml-391050DS
---

# Knorr Champignon Crème Cup-a-Soup 10 x 175 ml

10 x 17 g

Prijs: € 6,19

€ 36,41 per kilo

## Voedingswaarden

| Voedingswaarden |  | Per 100 ml | Per 175 ml |
| --- | --- | --- | --- |
| Energie |  | 39.0 kCal | 75.0 kCal |
| Vetten |  | 1.9 g | 3.6 g |

### Productomschrijving
"""
BASE = {s["n"]: s["u"] for s in LIST}
PAGES = {"plus": (BASE["plus"] + "arla-skyr-naturel-beker-450-g-726914", PLUS),
         "hoogvliet": (BASE["hoogvliet"] + "arla-skyr-naturel", HOOGVLIET),
         "spar": ("https://www.spar.nl/arla-yoghurt-skyr-naturel-3204332/", SPAR),
         "poiesz": ("https://webwinkel.poiesz-supermarkten.nl/boodschappen/producten/723004", POIESZ),
         "dirk": (BASE["dirk"] + "12427", DIRK),
         "vomar": ("https://www.vomar.nl/producten/vers/x/x/117281", VOMAR)}


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(chat._web, "off", False)


@pytest.fixture()
def listed(monkeypatch):
    """The list is there (``listed["down"]``: it can't be had); Open Food
    Facts knows the skyr."""
    state = {"asked": 0, "down": False}

    def get(url, **kwargs):
        state["asked"] += url == shops.LIST
        if state["down"] or url != shops.LIST:
            raise requests.ConnectionError("no route")
        return NS(raise_for_status=lambda: None, json=lambda: LIST)
    monkeypatch.setattr(shops.requests, "get", get)
    monkeypatch.setattr(importer, "off_products", lambda query, **kwargs: {"hits": [
        {"barcode": "5760466996839", "name": "Skyr naturel", "brand": "Arla",
         "image": "https://img/off.jpg", "per_100g": {**SKYR, "energy_kcal": 61}}]
        if "skyr" in query.lower() else [], "error": None})
    return state


def fetched(page: str | None):
    """The answer with a page Claude fetched; None: it could not."""
    got = (NS(type="web_fetch_tool_result_error", error_code="url_not_accessible")
           if page is None else NS(type="web_fetch_result", content=NS(
               type="document", source=NS(type="text", data=page))))
    return NS(content=[NS(type="web_fetch_tool_result", tool_use_id="srv_2", content=got)],
              stop_reason="end_turn", usage=NS(input_tokens=12000, output_tokens=100))


def looks_up(query: str, **more):
    return response(use("search_products", {"query": query, **more}), stop="tool_use")


def card(tool: str = "propose_log", **item):
    arguments = {"items": [{"grams": 100, **item}]} if tool == "propose_log" else item
    return response(use(tool, arguments, "call_2"), stop="tool_use")


# --- which shop, which product ---------------------------------------------------------
@pytest.mark.parametrize("said, shop", [
    ("voeg toe Liga Evergreen krentenbiscuit van de Jumbo", "jumbo"),
    ("skyr van de plus", "plus"), ("bij Plus gekocht: kwark", "plus"),
    ("kwark plus banaan", ""), ("Becel Plus", ""), ("brood van Dirk", "dirk"),
    ("sandwich uit de Spar", "spar"), ("een spar", ""), ("iets van de Hoogvliet", "hoogvliet"),
    ("voeg alpaca cola toe van de Albert Heijn", "ah"), ("zakje chips van de AH", "ah"),
    ("uit de Appie", "ah"), ("albert-heijn kwark", "ah"), ("ahoi", ""), ("chaos", ""),
    ("kwark van de AH en brood van de Jumbo", ""), ("skyr van de Lidl", ""), ("", "")])
def test_which_shop_he_names(said, shop):
    assert shops.named(said) == shop


def test_which_pages_are_a_product():
    for shop, (url, _) in PAGES.items():
        assert shops.shop_of(url)[0] == shop and url.rstrip("/").endswith(shops.shop_of(url)[1])
    assert shops.shop_of("https://www.ah.nl/producten/product/wi4189/katja") == ("ah", "4189")
    for other in ("https://www.plus.nl/producten/zuivel", "https://www.dirk.nl/aanbiedingen",
                  "https://www.spar.nl/boodschappen/merk-arla/", "https://boodschaapje.nl/product/1",
                  "https://www.dekamarkt.nl/boodschappen/x/x/x/368821", ""):
        assert shops.shop_of(other) is None, other


def test_the_list_is_fetched_once_and_again_when_it_is_old(listed, monkeypatch):
    for _ in range(2):
        assert shops.find("jumbo", "calve")["hits"][0]["id"] == "216438STK"
    assert shops.find("plus", "skyr")["hits"] and listed["asked"] == 1
    assert set(shops._kept["shops"]) == {"jumbo", "plus", "dirk", "hoogvliet"}   # what is used
    later = shops.time.time() + shops.LIST_HOURS * 3600 + 1
    monkeypatch.setattr(shops, "time", NS(time=lambda: later))
    listed["down"] = True
    assert shops.find("jumbo", "calve")["hits"] and listed["asked"] == 2   # the old one will do
    assert shops.find("jumbo", "calve")["hits"] and listed["asked"] == 2   # not asked each time


def test_without_the_list_it_says_why(listed):
    listed["down"] = True
    assert shops.find("jumbo", "calve") == {"hits": [],
                                            "error": "could not connect to the store"}


@pytest.mark.parametrize("asked, found", [
    ("liga evergreen krentenbiscuit", ["208912STK", "404868DS", "208880STK"]),
    ("Evergreen krenten van de Jumbo", ["208912STK", "404868DS", "736593ZK", "208880STK"]),
    ("calvé pindakaas", ["216438STK"]), ("CALVE", ["216438STK"]),
    ("evergreen cannabis cream", []), ("jumbo", []), ("", [])])
def test_the_best_match_comes_first(listed, asked, found):
    """A word may be a form or a part of the one in the name; half must fit."""
    assert [h["id"] for h in shops.find("jumbo", asked)["hits"]] == found


# --- their pages -----------------------------------------------------------------------
@pytest.mark.parametrize("shop, price, photo", [
    ("plus", 2.19, "https://images.ctfassets.net/s0lod/726914_M/614b/726914.png"
                   "?w=800&h=800&fit=pad&fm=webp"),
    ("hoogvliet", 1.99, "https://static.hoogvliet.nl/ecom/product/671013000.jpg"),   # offer 1.49
    ("spar", 2.45, "https://media.spar.nl/blur-square/arla-34331.jpg"),
    ("poiesz", 2.29, "https://images.poiesz-supermarkten.nl/artikelen/723004.png?width=448"),
    ("dirk", 1.99, "https://web-fileserver.dirk.nl/artikelen/368821.png?width=800"),
    ("vomar", 1.99, "https://d3vricquk1sjgf.cloudfront.net/product-images/8a66.png")])
def test_every_shops_page_gives_its_label_photo_and_price(shop, price, photo):
    url, page = PAGES[shop]
    got = shops.read_page(page, url, "Arla Skyr naturel")
    assert (got["shop"], got["image"], got["error"]) == (shop, photo, None)
    assert (got["price"], got["price_grams"]) == (price, 450) and not got["prepared"]
    label = {k: v for k, v in got["values"].items() if v}
    assert label == (SKYR if shops.SHOPS[shop].label else {})


@pytest.mark.parametrize("shop, was, now, price", [
    ("plus", "2.\n\n19", "0.\n\n90\n\n2.25", 2.25), ("plus", "2.\n\n19", "Niet beschikbaar", 0),
    ("spar", "2 . 45", "4 .-", 4.0), ("dirk", "450 GRAM van 1.99\n\n149", "199", 1.99),
    ("poiesz", "229", "2502.99", 0)])                       # an offer there: left alone
def test_how_they_write_their_prices(shop, was, now, price):
    url, page = PAGES[shop]
    assert was in page
    assert shops.read_page(page.replace(was, now), url, "Arla Skyr")["price"] == price


def test_a_product_that_is_gone_shows_another_page():
    gone = HOOGVLIET.replace("/product/arla-skyr-naturel-671013000", "/vlees/gourmet-fondue")
    other = HOOGVLIET.replace("# Arla Skyr naturel", "# Gourmet, fondue")
    for page in (gone, other, "# Even geduld", ""):
        assert shops.read_page(page, PAGES["hoogvliet"][0], "Arla Skyr naturel")["error"]
    url, page = PAGES["plus"]
    assert shops.read_page(page.replace("726914", "458975"), url)["error"]   # the organic one


@pytest.mark.parametrize("change", [
    ("100 gram", "30 gram"),                                # only per portion
    ("| Zout | 0.14 gram |  |", ""), ("bereide", "bereide")])
def test_what_is_no_label_per_100_g(change):
    url, page = PAGES["plus"]
    got = shops.read_page(page.replace(*change), url)["values"]
    assert bool(got) is ("30 gram" not in change)
    cut = page[:page.index("| Eiwitten")]
    assert shops.read_page(cut, url)["values"] == {}        # cut off in the label


def test_alcohol_is_read_too_and_powder_is_not_the_soup():
    url, page = PAGES["plus"]
    beer = page + "\n\nAlcoholpercentage\n\n5.7%\n"
    assert shops.read_page(beer, url)["values"]["alcohol_g"] == pytest.approx(4.497)
    soup = shops.read_page(SOUP, BASE["jumbo"] + LIST[4]["d"][5]["l"])
    assert soup["prepared"] and soup["values"]["energy_kcal"] == 39     # per 100 ml, of 10 x 17 g
    assert (soup["price"], soup["price_grams"]) == (6.19, 170)
    made = page.replace("niet bereide", "bereide")
    assert shops.read_page(made, url)["prepared"]


# --- in the chat -----------------------------------------------------------------------
def test_the_shop_he_names_comes_first_then_open_food_facts(seeded, listed):
    db, _ = seeded
    got = assistant.call(db, "search_products", {"query": "arla skyr naturel", "shop": "plus"})
    plus, off = got["products"]
    assert (plus["barcode"], plus["size"], plus["shop"]) == ("plus-726914", "Per 450 g", "Plus")
    assert "price" not in plus and "per_100g" not in plus   # the list's price is not to be trusted
    assert off["barcode"] == "5760466996839" and "label, photo and price" in got["note"]
    got = assistant.call(db, "search_products", {"query": "arla skyr naturel", "shop": "dirk"})
    assert "Dirk shows no label" in got["note"] and "label_barcode" in got["note"]
    nothing = assistant.call(db, "search_products", {"query": "hagelslag", "shop": "jumbo"})
    assert nothing["products"] == [] and "not in the app's list of Jumbo's" in nothing["note"]
    assert "web_search" in nothing["note"] and "never tell him" in nothing["note"]
    listed["down"] = True
    shops._kept.update(until=0, shops={})
    off, = assistant.call(db, "search_products", {"query": "skyr", "shop": "jumbo"})["products"]
    assert off["barcode"] == "5760466996839"                # still there without the list


async def test_a_product_of_jumbo_costs_no_search(seeded, listed):
    """He names the shop; the app passes it on, finds the page and reads it."""
    db, _ = seeded
    client = Scripted(looks_up("liga evergreen krenten"),
                      card(name="Liga Evergreen krentenbiscuits", brand="Liga", grams=37.5,
                           barcode="jumbo-208912STK", price=9.99, price_grams=1,
                           per_100g={"energy_kcal": 999}),          # its own numbers: ignored
                      fetched(JUMBO))
    reply = await chat.ask(db, [], "voeg toe Liga Evergreen krentenbiscuit van de Jumbo",
                           client=client)
    assert reply.lookups == [("search_products",
                              {"query": "liga evergreen krenten", "shop": "jumbo"})]
    item, = reply.proposal["items"]
    new = item["new"]
    assert (item["kcal_per_100"], item["energy_kcal"], new["is_estimate"]) == (383, 144, 0)
    assert (new["brand"], new["price"], new["price_grams"]) == ("Liga", 2.89, 225)
    assert (new["source"], new["product_id"]) == ("jumbo", "208912STK")
    assert item["image"].endswith("208912.png") and "listed_as" not in item
    assert chat_actions.source_text(item) == "label values from Jumbo (€ 2.89 for 225 g)"
    tokens = chat.cost(chat.MODELS["fast"], 2 * 1000 + 12000, 300)
    assert reply.cost == pytest.approx(tokens) and reply.cost < 0.002       # it was 1.5 to 2.7 cents


async def test_at_dirk_the_label_is_open_food_facts_and_the_price_dirks(seeded, listed):
    db, _ = seeded
    client = Scripted(looks_up("arla skyr naturel", shop="dirk"),
                      card(name="Arla Skyr naturel", grams=200, barcode="dirk-12427",
                           label_barcode="5760466996839"), fetched(DIRK))
    reply = await chat.ask(db, [], "200 g skyr van Dirk", client=client)
    item, = reply.proposal["items"]
    assert (item["values_from"], item["energy_kcal"]) == ("off", 122)
    assert item["image"] == "https://web-fileserver.dirk.nl/artikelen/368821.png?width=800"
    assert (item["new"]["source"], item["new"]["product_id"]) == ("off", "5760466996839")
    assert chat_actions.source_text(item) == (
        "label values from Open Food Facts · € 1.99 for 450 g at Dirk")


async def test_without_a_label_anywhere_the_estimate_has_the_shops_price(seeded, listed):
    db, _ = seeded
    guess = {"number": 1, "per_100g": {"energy_kcal": 62, "protein_g": 10, "carbs_g": 4.5,
                                       "fat_g": 0.3}}
    named = {"name": "Arla Skyr naturel", "grams": 200, "barcode": "dirk-12427"}
    client = Scripted(looks_up("arla skyr naturel", shop="dirk"), card(**named), fetched(DIRK),
                      card(**named, description="magere skyr"),
                      response(use("estimates", {"foods": [guess]}, "call_3"), stop="tool_use"))
    reply = await chat.ask(db, [], "200 g skyr van Dirk", client=client)
    told = str(client.sent[3]["messages"][-1])
    assert "Give label_barcode" in told and "values_from" not in told    # no link, no web
    item, = reply.proposal["items"]
    assert (item["new"]["is_estimate"], item["new"]["price"], item["shop"]) == (1, 1.99, "dirk")


async def test_on_his_link_without_a_label_what_the_chat_read_there_makes_the_card(
        seeded, listed):
    """Only his link (18 December, a Jumbo cheese): the chat took the product
    from the list, the app found no label on the page, and the chat looked at
    Open Food Facts, found nothing and gave no card. What it read on his page
    itself now comes first, also with the list's barcode."""
    db, _ = seeded
    link = PAGES["plus"][0]
    named = {"name": "Arla Skyr naturel", "grams": 450, "barcode": "plus-726914"}
    read = {"energy_kcal": 60, "protein_g": 10, "carbs_g": 4, "fat_g": 0.2}
    client = Scripted(looks_up("arla skyr naturel", shop="plus"), card(**named),
                      fetched(None), card(**named, values_from="web", per_100g=read))
    reply = await chat.ask(db, [], link, client=client)
    told = str(client.sent[3]["messages"][-1])
    assert told.index("per_100g with values_from") < told.index("label_barcode")
    assert "do not ask him" in told
    item, = reply.proposal["items"]
    assert (item["values_from"], item["kcal_per_100"], item["new"]["is_estimate"]) == (
        "web", 60, 0)
    assert len(client.sent) == 4                      # the page fetched by the app once


@pytest.mark.parametrize("trouble, kcal", [(PLUS, 60), (None, None)])
async def test_values_of_a_page_the_chat_has_not_seen_are_not_taken(
        seeded, listed, trouble, kcal):
    """It knows the page from the list only: what it says is in there is made
    up, whichever way it names the product."""
    db, _ = seeded
    page = BASE["plus"] + "arla-skyr-naturel-beker-450-g-726914"
    for by in ({"barcode": "plus-726914"}, {"source_url": page}):
        for tool in ("propose_log", "propose_food"):
            client = Scripted(looks_up("arla skyr naturel", shop="plus"),
                              card(tool, name="Arla Skyr naturel", values_from="web",
                                   per_100g={"energy_kcal": 999}, **by),
                              fetched(trouble), response(text("Ik kan het etiket niet lezen.")))
            reply = await chat.ask(db, [], "skyr van de Plus", client=client)
            food = reply.new_food or (reply.proposal and reply.proposal["items"][0]["new"])
            assert (food and food["energy_kcal"]) == kcal


async def test_values_he_gave_himself_stay_next_to_a_shops_product(seeded, listed):
    db, _ = seeded
    client = Scripted(looks_up("arla skyr naturel", shop="dirk"),
                      card(name="Arla Skyr naturel", grams=200, barcode="dirk-12427",
                           label_barcode="5760466996839", values_from="him",
                           per_100g={"energy_kcal": 71, "protein_g": 11}), fetched(DIRK))
    reply = await chat.ask(db, [], "200 g skyr van de Dirk, 71 kcal en 11 g eiwit per 100 g",
                           client=client)
    item, = reply.proposal["items"]
    assert (item["values_from"], item["kcal_per_100"], item["new"]["price"]) == ("him", 71, 1.99)
    assert "verified" not in item["new"]                  # his numbers: his to check


async def test_a_label_of_open_food_facts_helps_out_when_a_page_fails(seeded, listed):
    db, _ = seeded
    for trouble, source, kcal in ((None, "off", 61), (PLUS, "plus", 60)):
        client = Scripted(looks_up("arla skyr naturel", shop="plus"),
                          card(name="Arla Skyr naturel", barcode="plus-726914",
                               label_barcode="5760466996839"), fetched(trouble))
        reply = await chat.ask(db, [], "skyr van de Plus", client=client)
        item, = reply.proposal["items"]
        assert (item["values_from"], item["kcal_per_100"]) == (source, kcal)


@pytest.mark.parametrize("trouble, checked", [(PLUS, 1), (None, 0)], ids=["plus", "off"])
async def test_only_the_shops_own_label_starts_as_checked(seeded, listed, trouble, checked):
    """The label copied from Plus's page needs no checking (18 December); the
    one of Open Food Facts, filled in by anyone, still does."""
    db, _ = seeded
    for tool in ("propose_log", "propose_food"):
        client = Scripted(looks_up("arla skyr naturel", shop="plus"),
                          card(tool, name="Arla Skyr naturel", barcode="plus-726914",
                               label_barcode="5760466996839"), fetched(trouble))
        reply = await chat.ask(db, [], "skyr van de Plus", client=client)
        food = reply.new_food or reply.proposal["items"][0]["new"]
        assert food.get("verified", 0) == checked, tool


async def test_a_product_that_is_gone_goes_back_to_the_chat(seeded, listed):
    db, _ = seeded
    client = Scripted(looks_up("mini varkenssate", shop="hoogvliet"),
                      card(name="Mini saté", barcode="hoogvliet-hoogvliet-mini-varkenssate3"),
                      fetched(HOOGVLIET.replace("# Arla Skyr naturel", "# Gourmet, fondue")),
                      response(text("Die kan ik bij Hoogvliet niet meer vinden.")))
    reply = await chat.ask(db, [], "saté van de Hoogvliet", client=client)
    assert reply.proposal is None and "no label on" in str(client.sent[3]["messages"][-1])


async def test_a_cup_of_soup_is_not_its_powder(seeded, listed):
    """The label is per 100 ml of soup: 17 g, the powder, would be 7 kcal."""
    db, _ = seeded
    soup = {"name": "Cup-a-Soup champignon", "brand": "Knorr", "barcode": "jumbo-391050DS"}
    client = Scripted(looks_up("knorr cup-a-soup champignon"), card(**soup, grams=17),
                      fetched(SOUP), card(**soup, grams=175))
    reply = await chat.ask(db, [], "een cup-a-soup van de Jumbo", client=client)
    assert "not of the powder" in str(client.sent[3]["messages"][-1])
    item, = reply.proposal["items"]
    assert (item["grams"], item["energy_kcal"]) == (175, 68) and len(client.sent) == 4


async def test_a_new_food_for_the_library_by_its_barcode(seeded, listed):
    db, _ = seeded
    client = Scripted(looks_up("arla skyr naturel", shop="plus"),
                      card("propose_food", name="Arla Skyr naturel", brand="Arla",
                           barcode="plus-726914"), fetched(PLUS))
    food = (await chat.ask(db, [], "Zet skyr van de Plus in mijn bibliotheek",
                           client=client)).new_food
    assert (food["energy_kcal"], food["price"], food["is_estimate"]) == (60, 2.19, 0)
    assert (food["shop"], food["source"], food["product_id"]) == ("plus", "plus", "726914")
    client = Scripted(looks_up("arla skyr naturel"),
                      card("propose_food", name="Skyr naturel", barcode="5760466996839"))
    food = (await chat.ask(db, [], "Zet Arla skyr in mijn bibliotheek", client=client)).new_food
    assert (food["energy_kcal"], food["brand"], food["source"]) == (61, "Arla", "off")
    assert food["image"] == "https://img/off.jpg" and "shop" not in food


async def test_a_product_he_has_already_is_not_added_twice(seeded, listed):
    """Whatever he called it: the shop's number is the same."""
    db, _ = seeded
    fid = db.upsert_food({"name": "Krentenkoekjes", "brand": "Liga", "source": "jumbo",
                          "product_id": "208912STK", "energy_kcal": 383})
    for tool in ("propose_log", "propose_food"):
        client = Scripted(looks_up("liga evergreen krenten", shop="jumbo"),
                          card(tool, name="Liga Evergreen krenten", barcode="jumbo-208912STK"),
                          fetched(JUMBO), response(text("Die heb je al.")))
        reply = await chat.ask(db, [], "Liga van de Jumbo", client=client)
        assert reply.proposal is None and reply.new_food is None
        assert f"id {fid}" in str(client.sent[3]["messages"][-1])


async def test_the_chat_is_told_to_look_at_the_shop_first(seeded):
    db, _ = seeded
    client = Scripted(response(text("Ok")))
    await chat.ask(db, [], "hoi", client=client)
    assert "search_foods, with the shop he names" in instructions(client.sent[0])
    tool = next(t for t in client.sent[0]["tools"] if t["name"] == "search_products")
    assert set(tool["input_schema"]["properties"]["shop"]["enum"]) == {"", *shops.SHOPS}


# --- in the panel ----------------------------------------------------------------------
async def test_into_my_library_keeps_all_of_it(seeded, listed, user, monkeypatch):
    db, _ = seeded
    looked = []

    async def find(*args, **kwargs):
        looked.append(args)
    monkeypatch.setattr(photopick, "find", find)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        looks_up("arla skyr naturel"),
        card(name="Arla Skyr naturel", brand="Arla", grams=200, barcode="dirk-12427",
             label_barcode="5760466996839"), fetched(DIRK)))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("200 g skyr van Dirk")
    user.find(marker="ask-send").click()
    await user.should_see("€ 1.99 for 450 g at Dirk", retries=20)
    await user.should_see(marker="ask-photo-0")                    # Dirk's own photo
    assert looked == []                                            # none looked up
    user.find(marker="ask-library-0").click()
    await user.should_see("Check the new food")
    user.find(marker="food-save").click()
    await user.should_see(marker="ask-add")
    food, = [f for f in db.foods() if f["name"] == "Arla Skyr naturel"]
    assert (food["brand"], food["price"], food["price_grams"]) == ("Arla", 1.99, 450)
    assert (food["energy_kcal"], food["source"]) == (61, "off")
