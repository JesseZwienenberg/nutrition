"""A product from Jumbo's site on a card (16 December): "voeg toe Liga Evergreen
krentenbiscuit van de Jumbo" gave a food called "... (Jumbo)", without a
photo, a price or its brand. The chat only finds the product's page; the app
reads the photo, the price and the label there, through Claude's web fetch.
Here it is found by web search, as happens when the product is not in the open
list (``tests/test_shops.py`` has that, and the other shops). Scripted client:
no network, no key. The page and its tables are in the shape the real ones had
that day, shortened."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace as NS

import pytest

from nutrition import chat, chat_actions, importer, photopick, shops
from nutrition.db import today_iso
from tests.test_chat import Scripted, response, text, use

PAGE = ("https://www.jumbo.com/producten/"
        "liga-evergreen-koekjes-krenten-6-x-2-stuks-225g-208912STK")
PHOTO = ("https://www.jumbo.com/dam-images/fit-in/360x360/Products/"
         "04032026_1772590310005_208912_STK_07622210410900_H1N1_s03.png")
NAME = "Liga Evergreen Krenten 6x2 biscuits 225 g"
SHOP_NAME = "Liga Evergreen Krenten 6x2 biscuits"      # as the card then calls it
PRICE = "Prijs: € 2,89\n\n289\n\n€ 12,84 per kilo\n\n12,84/kilo"
TABLE = """| Voedingswaarden             |  | Per 100 g  | Per 100 g, %ADH | Per 38 g   |
| --------------------------- | --- | ---------- | --------------- | ---------- |
| Energie                     |  | 1612.0 kJ  |                 | 605.0 kJ   |
|                             |  | 383.0 kCal |                 | 144.0 kCal |
| Vetten                      |  | 9.1 g      |                 | 3.4 g      |
| waarvan verzadigde vetzuren |  | 0.9 g      |                 | 0.3 g      |
| waarvan onverzadigde vetzuren |  | 7.9 g    |                 | 3.0 g      |
| Koolhydraten                |  | 65.0 g     |                 | 24.0 g     |
| waarvan suikers             |  | 27.0 g     |                 | 10.0 g     |
| Vezels                      |  | 7.5 g      |                 | 2.8 g      |
| Eiwitten                    |  | 6.9 g      |                 | 2.6 g      |
| Zout                        |  | 0.26 g     |                 | 0.1 g      |"""
LABEL = {"energy_kcal": 383, "protein_g": 6.9, "carbs_g": 65, "sugar_g": 27,
         "fat_g": 9.1, "saturated_g": 0.9, "fiber_g": 7.5, "salt_g": 0.26,
         "sodium_mg": 104, "alcohol_g": 0}
# what the chat read in the search results: of another package, and not all of it
READ = {"energy_kcal": 400, "protein_g": 7, "carbs_g": 66, "fat_g": 10}
ASKED = "voeg toe Liga Evergreen krentenbiscuit van de Jumbo"


def page(name: str = NAME, price: str = PRICE, sku: str = "208912STK",
         table: str = TABLE, about: str = "Biscuits met krenten.") -> str:
    """Jumbo's product page as text, its meta tags on top."""
    return f"""---
canonical: https://www.jumbo.com/producten/liga-evergreen-{sku}
meta-description: {name} online bestellen? Je vindt het bij Jumbo.
meta-og:image: {PHOTO}
meta-og:image:alt: {name}
meta-og:title: {name}
meta-og:url: https://www.jumbo.com/producten/liga-evergreen-krenten-{sku}
title: {name} bestellen? | Jumbo
---

[Ga naar zoeken](#siteSearch) [Ga naar hoofdinhoud](#mainContent)

![]({PHOTO})

# {name}

{price}

Toevoegen aan mandje

[Ingrediënten](#ingredients-section)[Voedingswaarden](#nutritional-values-section)

## Voedingswaarden

{table}

### Productomschrijving

{about}

## Andere soorten

### Liga Evergreen Krenten XL 9x2 biscuits 337.5 g

Oude prijs: € 4,19

Prijs: € 3,89

€ 11,53 per kilo
"""


def fetched(body: str | None = None):
    """The answer with a page Claude fetched; None: it could not."""
    got = (NS(type="web_fetch_tool_result_error", error_code="url_not_accessible")
           if body is None else
           NS(type="web_fetch_result", url=PAGE, content=NS(type="document", source=NS(
               type="text", media_type="text/plain", data=body))))
    return NS(content=[NS(type="server_tool_use", id="srv_2", name="web_fetch",
                          input={"url": PAGE}),
                       NS(type="web_fetch_tool_result", tool_use_id="srv_2", content=got),
                       text("ok")],
              stop_reason="end_turn", usage=NS(input_tokens=6500, output_tokens=100))


def found(tool: str = "propose_log", url: str = PAGE, **food):
    """A reply in which web search found Jumbo's page and the chat made a
    card from it: the page as its source, and what else it gives (``food``)."""
    item = {"name": "Liga Evergreen krentenbiscuits (Jumbo)", "brand": "Liga",
            "source_url": url, **food}
    arguments = ({"items": [{"grams": 37.5, **item}]} if tool == "propose_log" else
                 {"estimate": False, "per_100g": READ, **item})
    return NS(content=[
        NS(type="server_tool_use", id="srv_1", name="web_search",
           input={"query": "liga evergreen krenten jumbo"}),
        NS(type="web_search_tool_result", tool_use_id="srv_1",
           content=[NS(type="web_search_result", url=url, title=NAME)]),
        use(tool, arguments)],
        stop_reason="tool_use",
        usage=NS(input_tokens=2000, output_tokens=100,
                 server_tool_use=NS(web_search_requests=1)))


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(chat._web, "off", False)


# --- Jumbo's page --------------------------------------------------------------------
def test_which_pages_of_jumbo_are_a_product():
    assert shops.shop_of(PAGE) == ("jumbo", "208912STK")
    for same in ("https://jumbo.com/producten/campina-melk-1-l-293407stk?x=1",
                 "http://www.jumbo.com/producten/campina-melk-1-l-293407STK/"):
        assert shops.shop_of(same) == ("jumbo", "293407STK")
    for other in ("https://www.jumbo.com/producten/koek,-snoep/liga/",
                  "https://www.jumbo.com/producten/merk/liga",
                  "https://www.jumbo.com/producten/blikje-330ml",
                  "https://www.jumbo.com/aanbiedingen/alle-liga/3016559",
                  "https://www.jumbo.com/recepten/taart-1234STK",
                  "https://notjumbo.com/producten/x-208912STK"):
        assert shops.shop_of(other) is None, other


def test_jumbos_page_gives_the_photo_the_price_and_the_package():
    assert shops.read_page(page(), PAGE) == {
        "shop": "jumbo", "brand": "", "image": PHOTO, "size": "225 g", "price": 2.89,
        "price_grams": 225.0, "values": LABEL, "error": None, "prepared": False,
        "name": "Liga Evergreen Krenten 6x2 biscuits", "missing": []}     # no size behind it


@pytest.mark.parametrize("table, about, values", [
    # both energies in one cell, and "per" without a capital
    ("| Voedingswaarden | per 100 g |\n| --- | --- |\n| Energie | 255 kJ 60 kcal |\n"
     "| Vetten | 0 g |\n| Koolhydraten | 4.0 g |\n| Eiwitten | 10 g |\n| Zout | 0.14 g |",
     "", {"energy_kcal": 60, "carbs_g": 4, "protein_g": 10, "salt_g": 0.14}),
    # a drink, with its alcohol in the text
    ("| Voedingswaarden | Per 100 ml |\n| --- | --- |\n| Energie | 176.0 kJ |\n"
     "|  | 42.0 kCal |\n| Koolhydraten | 4.0 g |\n| waarvan suikers | 0.2 g |\n"
     "| Eiwitten | 0.3 g |\n| 100 | |", "Bier.\n\nAlcohol Percentage: 4.5%.",
     {"energy_kcal": 42, "carbs_g": 4, "sugar_g": 0.2, "protein_g": 0.3,
      "alcohol_g": 3.55}),
    # Jumbo's own cheese (18 December): the unit before the number, both in one cell
    ("| Voedingswaarden | per 100 g |\n| --- | --- |\n| Energie | kJ 1619 / kcal 390 |\n"
     "| Vetten | 32.0 g |\n| waarvan verzadigde vetzuren | 23.0 g |\n"
     "| Koolhydraten | 0.0 g |\n| waarvan suikers | 0.0 g |\n| Vezels | 0.0 g |\n"
     "| Eiwitten | 24.0 g |\n| Zout | 1.80 g |", "",
     {"energy_kcal": 390, "fat_g": 32, "saturated_g": 23, "protein_g": 24, "salt_g": 1.8}),
    ("| Voedingswaarden | per 100 g |\n| --- | --- |\n| Energie | kJ 1619 |\n"
     "| Eiwitten | 24.0 g |", "", {"energy_kcal": 386.95, "protein_g": 24}),
    # kilojoules alone, and sodium instead of salt
    ("| Voedingswaarden | Per 38 g | Per 100 g |\n| --- | --- | --- |\n"
     "| Energie | 605 kJ | 1612 kJ |\n| Natrium | 40 mg | 104 mg |", "",
     {"energy_kcal": 385.277, "sodium_mg": 104, "salt_g": 0.26}),
    # nothing per 100 g of what is in the package; nothing at all
    ("| Voedingswaarden | Per 100 ml bereid |\n| --- | --- |\n| Energie | 60 kcal |", "", None),
    ("| Voedingswaarden | Per stuk |\n| --- | --- |\n| Energie | 60 kcal |", "", None),
    ("Geen informatie", "", None)])
def test_the_label_in_the_table_on_the_page(table, about, values):
    got = shops.read_page(page(table=table, about=about), PAGE)["values"]
    assert {k: round(v, 3) for k, v in got.items() if v} == (
        pytest.approx({**values, **({"sodium_mg": values["salt_g"] * 400}
                                    if "salt_g" in values else {})}, abs=0.01)
        if values else {})


def test_a_page_cut_off_in_the_table_gives_no_half_label():
    whole = page()
    got = shops.read_page(whole[:whole.index("| Eiwitten")], PAGE)
    assert got["values"] == {} and got["price"] == 2.89


@pytest.mark.parametrize("name, price, euros, grams", [
    # an offer: the usual price, and the package from the offer's price per kilo
    ("Turks brood 500g", "Oude prijs: € 1,29\n\n1,29\n\nNieuwe prijs: € 0,96\n\n096\n\n"
                         "€ 1,92 per kilo\n\n1,92/kilo\n\n25% korting", 1.29, 500),
    ("Corona - Extra - Fles - 6 x 330ML", "Prijs: € 9,99\n\n999\n\n€ 5,05 per liter\n\n"
                                          "Vanaf € 10,00", 9.99, 1980),
    ("Liga Evergreen Krenten XL 9x2 biscuits 337.5 g",
     "Prijs: € 3,89\n\n€ 11,53 per kilo", 3.89, 337.5),
    ("Energiedrank 250 ml 4-pack", "Prijs: € 5,49\n\n€ 5,49 per liter", 5.49, 1000),
    ("Verse quiche", "Prijs: € 5,61\n\n€ 14,03 per kilo", 5.61, 400),
    ("Kwark 25 g eiwit 450 g", "Prijs: € 2,25", 2.25, 450),     # not the 25 g protein
    ("Scharreleieren 10 stuks", "Prijs: € 3,19\n\n€ 0,32 per stuk", 0, 0),
    ("Krentenbollen 6 stuks", "Niet leverbaar", 0, 0)])
def test_the_usual_price_and_the_weight_it_is_for(name, price, euros, grams):
    got = shops.read_page(page(name, price), PAGE)
    assert (got["price"], got["price_grams"]) == (euros, grams)


def test_another_page_than_the_products_gives_nothing():
    """A product that is gone, or a check for robots, answers with a page too."""
    for body in (page(sku="404868DS"), "---\ntitle: Even geduld\n---\n\n# Even geduld", ""):
        got = shops.read_page(body, PAGE)
        assert (got["image"], got["price"]) == ("", 0.0) and got["error"]


# --- on a card to log ------------------------------------------------------------------
async def test_a_product_from_jumbo_comes_with_its_label_photo_price_and_brand(seeded):
    """The chat gives its page and nothing more."""
    db, _ = seeded
    client = Scripted(found(), fetched(page()))
    reply = await chat.ask(db, [], ASKED, client=client)
    item, = reply.proposal["items"]
    new = item["new"]
    assert item["name"] == new["name"] == SHOP_NAME        # Jumbo's own, not the chat's
    assert (item["image"], new["brand"]) == (PHOTO, "Liga")
    assert (new["price"], new["price_grams"], new["is_estimate"]) == (2.89, 225, 0)
    assert {k: new[k] for k in LABEL} == LABEL
    assert (item["kcal_per_100"], item["energy_kcal"]) == (383, 144)
    assert reply.proposal["energy_kcal"] == 144
    assert (new["source"], new["product_id"], item["source"]) == ("jumbo", "208912STK", PAGE)
    assert chat_actions.source_text(item) == "label values from Jumbo (€ 2.89 for 225 g)"
    assert new["verified"] == 1                     # Jumbo's own label, copied by the app
    asked = client.sent[1]                          # the page, and no round more
    assert asked["tools"] == [chat.WEB_FETCH] and PAGE in asked["messages"][0]["content"]
    assert len(client.sent) == 2
    spent = chat.cost(chat.MODELS["fast"], 2000 + 6500, 200) + chat.WEB_SEARCH_PRICE
    assert reply.cost == pytest.approx(spent)
    assert chat.usage(db)["input_tokens"] == 8500


async def test_the_page_wins_over_what_the_chat_read(seeded):
    """Search results are cut off, old, or about another package."""
    db, _ = seeded
    reply = await chat.ask(db, [], ASKED, client=Scripted(
        found(per_100g=READ, values_from="web", price=3.89, price_grams=337.5),
        fetched(page())))
    new = reply.proposal["items"][0]["new"]
    assert (new["price"], new["price_grams"]) == (2.89, 225)
    assert {k: new[k] for k in LABEL} == LABEL


@pytest.mark.parametrize("trouble", [fetched(None), fetched("# Even geduld"),
                                     RuntimeError("web_fetch is not enabled")])
async def test_without_the_page_the_card_has_what_the_chat_read(seeded, trouble):
    db, _ = seeded
    reply = await chat.ask(db, [], ASKED, client=Scripted(
        found(per_100g=READ, values_from="web", price=2.89, price_grams=225), trouble))
    item, = reply.proposal["items"]
    assert "image" not in item and item["name"] == "Liga Evergreen krentenbiscuits"
    assert (item["new"]["brand"], item["new"]["price"]) == ("Liga", 2.89)
    assert item["kcal_per_100"] == 400 and chat_actions.source_text(item) == (
        "values from jumbo.com (read by Claude) · € 2.89 for 225 g")
    assert "verified" not in item["new"]          # read by Claude: still to be checked


async def test_without_the_page_and_without_values_the_chat_looks_further(
        seeded, monkeypatch):
    """The page is tried once, whatever the chat gives the second time."""
    db, _ = seeded
    monkeypatch.setattr(importer, "off_products", lambda *args, **kwargs: {"hits": [
        {"barcode": "7622210410900", "name": "Evergreen krenten", "brand": "Liga",
         "per_100g": LABEL, "image": ""}], "error": None})
    client = Scripted(
        found(), fetched(None),
        response(use("search_products", {"query": "liga evergreen krenten"}, "call_2"),
                 stop="tool_use"),
        response(use("propose_log", {"items": [
            {"name": "Liga Evergreen krentenbiscuits", "grams": 37.5, "source_url": PAGE,
             "barcode": "7622210410900"}]}, "call_3"), stop="tool_use"))
    reply = await chat.ask(db, [], ASKED, client=client)
    assert "no label on " + PAGE in str(client.sent[2]["messages"][-1])
    item, = reply.proposal["items"]
    assert (item["values_from"], item["new"]["source"], item["new"]["product_id"]) == (
        "off", "off", "7622210410900")
    assert len(client.sent) == 4


async def test_without_a_label_the_estimate_has_the_photo_and_the_price(seeded):
    db, _ = seeded
    guess = {"number": 1, "per_100g": {"energy_kcal": 250, "protein_g": 8, "carbs_g": 50,
                                       "fat_g": 2}}
    client = Scripted(
        found(), fetched(page(table="")),
        response(use("propose_log", {"items": [
            {"name": "Krentenbollen", "brand": "Jumbo", "grams": 60, "source_url": PAGE,
             "description": "krentenbol"}]}, "call_2"), stop="tool_use"),
        response(use("estimates", {"foods": [guess]}, "call_3"), stop="tool_use"))
    reply = await chat.ask(db, [], "een krentenbol van de Jumbo", client=client)
    assert "a description, so they are estimated" in str(client.sent[2]["messages"][-1])
    item, = reply.proposal["items"]
    new = item["new"]
    assert (item["image"], new["brand"], new["price"]) == (PHOTO, "Jumbo", 2.89)
    assert (new["energy_kcal"], new["is_estimate"]) == (250, 1)
    assert len([s for s in client.sent if s["tools"] == [chat.WEB_FETCH]]) == 1


async def test_the_values_he_gave_himself_stay(seeded):
    db, _ = seeded
    reply = await chat.ask(db, [], ASKED + ", 390 kcal per 100 g", client=Scripted(
        found(per_100g={"energy_kcal": 390}, values_from="him"), fetched(page())))
    item, = reply.proposal["items"]
    assert (item["values_from"], item["kcal_per_100"]) == ("him", 390)
    assert (item["image"], item["new"]["price"]) == (PHOTO, 2.89)


async def test_a_price_without_its_weight_is_left_out(seeded):
    db, _ = seeded
    reply = await chat.ask(db, [], ASKED, client=Scripted(
        found(per_100g=READ, values_from="web", price=2.89), fetched(None)))
    assert "price" not in reply.proposal["items"][0]["new"]


async def test_only_the_app_says_what_comes_from_the_shop(seeded):
    db, _ = seeded
    client = Scripted(found(per_100g=READ, values_from="jumbo"),
                      found(per_100g=READ, values_from="web", image="https://x.nl/a.jpg",
                            shop="jumbo", shop_id="1"), fetched(None))
    reply = await chat.ask(db, [], ASKED, client=client)
    assert "not yours to give" in str(client.sent[1]["messages"][-1])
    item, = reply.proposal["items"]
    assert not {"image", "shop"} & set(item) and "product_id" not in item["new"]


async def test_a_page_the_chat_did_not_find_is_not_opened(seeded):
    db, _ = seeded
    other = PAGE.replace("208912STK", "404868DS")
    made_up = found()
    made_up.content[-1].input["items"][0]["source_url"] = other
    client = Scripted(made_up, found(), fetched(page()))
    reply = await chat.ask(db, [], ASKED, client=client)
    assert "source_url must be a page web_search found" in str(client.sent[1]["messages"][-1])
    assert reply.proposal["items"][0]["image"] == PHOTO
    assert all(other not in str(s["messages"][0]["content"]) for s in client.sent)


async def test_a_card_that_is_refused_does_not_open_the_page_again(seeded):
    """And the chat is shown its own call, not what the app filled in."""
    db, _ = seeded
    client = Scripted(found(grams=0), fetched(page()), found())
    reply = await chat.ask(db, [], ASKED, client=client)
    assert reply.proposal["items"][0]["kcal_per_100"] == 383
    assert [s["tools"] == [chat.WEB_FETCH] for s in client.sent] == [False, True, False]
    its_call = client.sent[2]["messages"][-2]["content"][-1].input["items"][0]
    assert not {"per_100g", "image", "shop"} & set(its_call)


async def test_a_slow_page_does_not_hold_the_card_back(seeded, monkeypatch):
    db, _ = seeded
    monkeypatch.setitem(chat.SHOP_SECONDS, "jumbo", 0.1)

    class Slow(Scripted):
        async def create(self, **kwargs):
            if kwargs["tools"] == [chat.WEB_FETCH]:
                await asyncio.sleep(5)
            return await super().create(**kwargs)
    reply = await asyncio.wait_for(chat.ask(db, [], ASKED, client=Slow(
        found(per_100g=READ, values_from="web"))), 3)
    item, = reply.proposal["items"]
    assert "image" not in item and item["new"]["brand"] == "Liga"


async def test_a_page_of_no_shop_is_not_fetched(seeded):
    db, _ = seeded
    client = Scripted(found(url="https://www.voedingswaardetabel.nl/liga",
                            per_100g=READ, values_from="web"))
    reply = await chat.ask(db, [], "krentenbiscuits", client=client)
    item, = reply.proposal["items"]
    assert len(client.sent) == 1 and "image" not in item and item["new"]["brand"] == "Liga"


# --- a link he gives (18 December) ---------------------------------------------------
# "https://www.jumbo.com/producten/jumbo-kaas-jong-belegen-48-plakken-190-g-554726TRA
# Ik bedoelde deze." gave a card "estimated by Claude": his link was refused,
# because only pages that web search found counted.
CHEESE = ("https://www.jumbo.com/producten/"
          "jumbo-kaas-jong-belegen-48-plakken-190-g-554726TRA")
CHEESE_TABLE = """| Voedingswaarden             |  | Per 100 g  |
| --------------------------- | --- | ---------- |
| Energie                     |  | 1619.0 kJ  |
|                             |  | 390.0 kCal |
| Vetten                      |  | 32.0 g     |
| waarvan verzadigde vetzuren |  | 23.0 g     |
| Koolhydraten                |  | 0.0 g      |
| waarvan suikers             |  | 0.0 g      |
| Eiwitten                    |  | 24.0 g     |
| Zout                        |  | 1.8 g      |"""
CHEESE_PAGE = page("Jumbo Kaas Jong Belegen 48+ Plakken 190 g",
                   "Prijs: € 3,09\n\n309\n\n€ 16,26 per kilo", "554726TRA", CHEESE_TABLE,
                   "Jonge belegen Goudse kaas in plakken.")
EARLIER = [{"role": "user", "content": "Ik heb een pak jong belegen kaas van de Jumbo op"},
           {"role": "assistant", "content": "Ik nam MinusL jong belegen, 190 g."}]
OTHER_SITE = "https://www.granolafabriek.nl/producten/granola-noten"


def cheese_card(url: str = CHEESE, **food):
    return response(use("propose_log", {"items": [
        {"name": "Jumbo Kaas Jong Belegen 48+", "brand": "Jumbo", "grams": 190,
         "source_url": url, **food}], "note": "Het hele pak van 190 g."}), stop="tool_use")


async def test_his_link_to_a_shops_page_gives_the_label_of_that_page(seeded):
    db, _ = seeded
    client = Scripted(cheese_card(), fetched(CHEESE_PAGE))
    reply = await chat.ask(db, EARLIER, CHEESE + " Ik bedoelde deze.", client=client)
    item, = reply.proposal["items"]
    assert chat_actions.source_text(item) == "label values from Jumbo (€ 3.09 for 190 g)"
    assert (item["kcal_per_100"], item["energy_kcal"]) == (390, 741)
    assert (item["new"]["protein_g"], item["new"]["fat_g"], item["new"]["is_estimate"]) == (
        24, 32, 0)
    assert item["new"]["product_id"] == "554726TRA" and item["image"] == PHOTO
    assert len(client.sent) == 2 and reply.lookups == []      # no search: his page
    assert client.sent[1]["tools"] == [chat.WEB_FETCH]        # the app reads his page
    assert CHEESE in str(client.sent[1]["messages"])


@pytest.mark.parametrize("said, given", [
    (f"Deze: {CHEESE}.", CHEESE),                            # a full stop behind it
    (f"({CHEESE})", CHEESE),
    (CHEESE, CHEESE.replace("www.", "").replace("TRA", "tra")),   # copied a bit off
    (CHEESE.replace("jumbo-kaas", "kaas"), CHEESE)])          # another name, one product
async def test_his_link_counts_as_he_wrote_it(seeded, said, given):
    db, _ = seeded
    reply = await chat.ask(db, EARLIER, said, client=Scripted(
        cheese_card(given), fetched(CHEESE_PAGE)))
    assert reply.proposal["items"][0]["kcal_per_100"] == 390


async def test_his_link_in_an_earlier_message_counts_too(seeded):
    db, _ = seeded
    history = [{"role": "user", "content": CHEESE + " Ik bedoelde deze."},
               {"role": "assistant", "content": "Ik nam het hele pak van 190 g."}]
    reply = await chat.ask(db, history, "Nee, maar 2 plakken, 40 g", client=Scripted(
        cheese_card(grams=40, pieces=2), fetched(CHEESE_PAGE)))
    item, = reply.proposal["items"]
    assert (item["values_from"], item["kcal_per_100"], item["grams"]) == ("jumbo", 390, 40)
    assert item["portion_g"] == 20                            # one slice


async def test_a_link_of_another_site_is_read_by_the_chat_itself(seeded):
    """No shop the app knows: the chat reads the page with web fetch."""
    db, _ = seeded
    client = Scripted(NS(content=[
        NS(type="server_tool_use", id="srv_1", name="web_fetch", input={"url": OTHER_SITE}),
        NS(type="web_fetch_tool_result", tool_use_id="srv_1", content=NS(
            type="web_fetch_result", url=OTHER_SITE, content=NS(
                type="document", source=NS(type="text", media_type="text/plain",
                                           data="Per 100 g: 450 kcal")))),
        use("propose_log", {"items": [
            {"name": "Granola noten", "grams": 50, "source_url": OTHER_SITE,
             "values_from": "web", "per_100g": {"energy_kcal": 450, "protein_g": 12,
                                                "carbs_g": 50, "fat_g": 20}}]})],
        stop_reason="tool_use", usage=NS(input_tokens=5000, output_tokens=100)))
    reply = await chat.ask(db, [], f"50 g hiervan: {OTHER_SITE}", client=client)
    item, = reply.proposal["items"]
    assert chat_actions.source_text(item) == "values from granolafabriek.nl (read by Claude)"
    assert item["kcal_per_100"] == 450 and item["new"]["is_estimate"] == 0
    assert chat.WEB_FETCH in client.sent[0]["tools"] and len(client.sent) == 1
    assert reply.lookups == [("web_fetch", {"url": OTHER_SITE})]


async def test_when_the_app_cannot_read_his_shop_page_the_chat_reads_it(seeded):
    db, _ = seeded
    read = cheese_card(per_100g={"energy_kcal": 390, "protein_g": 24, "carbs_g": 0,
                                 "fat_g": 32}, values_from="web")
    read.content[:0] = [NS(type="server_tool_use", id="srv_1", name="web_fetch",
                           input={"url": CHEESE})]
    client = Scripted(cheese_card(), fetched(None), read)
    reply = await chat.ask(db, EARLIER, CHEESE + " Ik bedoelde deze.", client=client)
    assert "web_fetch, when it is a link he gave" in str(client.sent[2]["messages"][-1])
    item, = reply.proposal["items"]
    assert chat_actions.source_text(item) == "values from jumbo.com (read by Claude)"
    assert (item["kcal_per_100"], item["new"]["is_estimate"]) == (390, 0)
    assert len(client.sent) == 3                       # his page fetched by the app once


async def test_without_a_link_the_chat_gets_no_web_fetch(seeded):
    db, _ = seeded
    client = Scripted(found(), fetched(page()))
    await chat.ask(db, [], ASKED, client=client)
    assert chat.WEB_FETCH not in client.sent[0]["tools"]


async def test_without_web_fetch_for_this_key_his_shop_link_still_works(seeded):
    db, _ = seeded
    client = Scripted(RuntimeError("web_fetch is not enabled for this organization"),
                      cheese_card(), fetched(CHEESE_PAGE))
    reply = await chat.ask(db, EARLIER, CHEESE, client=client)
    assert chat.WEB_FETCH in client.sent[0]["tools"]
    assert chat.WEB_FETCH not in client.sent[1]["tools"]
    assert reply.proposal["items"][0]["kcal_per_100"] == 390


def test_a_link_the_chat_made_up_is_still_not_his():
    assert chat._links(["kaas van de Jumbo", None]) == set()
    assert not chat._found(PAGE, chat._links([f"Deze: {CHEESE}."]))
    assert chat._found(CHEESE.lower(), {CHEESE})


@pytest.mark.parametrize("given", [{}, {"per_100g": {}}, {"estimate": True}])
async def test_a_new_food_for_the_library_gets_them_too(seeded, given):
    db, _ = seeded
    reply = await chat.ask(db, [], "Zet Liga Evergreen krenten van de Jumbo in mijn "
                                   "bibliotheek", client=Scripted(
        found("propose_food", **given), fetched(page())))
    food = reply.new_food
    assert (food["name"], food["brand"]) == (SHOP_NAME, "Liga")
    assert (food["image"], food["price"], food["price_grams"]) == (PHOTO, 2.89, 225)
    assert food["shop"] == "jumbo" and food["is_estimate"] == 0
    assert {k: food[k] for k in LABEL} == LABEL
    assert food["verified"] == 1                  # Jumbo's own label, copied by the app


async def test_just_this_once_keeps_it_checked(seeded):
    """Logged just this once, the food behind the line is checked too, so it
    still is when he puts it into his library later."""
    db, _ = seeded
    reply = await chat.ask(db, [], ASKED, client=Scripted(found(), fetched(page())))
    reply.proposal["items"][0]["choice"] = "once"
    entry_id, = chat_actions.apply(db, reply.proposal)
    food = db.get_food(db.entries_by_id([entry_id])[entry_id]["food_id"])
    assert (food["is_custom"], food["is_estimate"], food["verified"]) == (1, 0, 1)


def test_the_chat_is_told_that_the_page_is_enough():
    fields = chat_actions.PROPOSE_LOG["input_schema"]["properties"]["items"]["items"][
        "properties"]
    assert {"brand", "price", "price_grams"} <= set(fields)
    assert "enough by itself" in fields["source_url"]["description"].replace("  ", " ")


# --- the brand, whatever the values come from --------------------------------------------
def test_the_brand_goes_along_with_his_own_values_and_with_an_estimate(seeded):
    db, _ = seeded
    card = chat_actions.check(db, {"items": [
        {"name": "Proteïnereep", "brand": "Barebells", "grams": 55, "values_from": "him",
         "per_100g": {"energy_kcal": 360, "protein_g": 36, "carbs_g": 30, "fat_g": 12}},
        {"name": "Karamelreep", "brand": "Barebells", "grams": 55,
         "description": "eiwitreep met karamel"}]})["proposal"]
    assert card["items"][0]["new"]["brand"] == "Barebells"
    guess = chat_actions.check_food(db, {"name": "x", "estimate": True, "per_100g": {
        "energy_kcal": 360, "protein_g": 36, "carbs_g": 30, "fat_g": 12}})["proposal"]
    chat_actions.fill_estimates(card, [guess], "Balanced")
    assert card["items"][1]["new"]["brand"] == "Barebells"


# --- the shop is no part of a name -------------------------------------------------------
@pytest.mark.parametrize("said, name", [
    ("Liga Evergreen krentenbiscuits (Jumbo)", "Liga Evergreen krentenbiscuits"),
    ("Dip en smeer (van de Jumbo)", "Dip en smeer"),
    ("Chocoladeletter melk (AH)", "Chocoladeletter melk"),
    ("Kwark [Albert Heijn] ", "Kwark"), ("Skyr (lidl)", "Skyr"),
    ("Jumbo Halfvolle melk", "Jumbo Halfvolle melk"),           # its brand, in front
    ("Kaas (jong belegen)", "Kaas (jong belegen)"),
    ("Ahornsiroop (ahorn)", "Ahornsiroop (ahorn)"), ("(Jumbo)", "(Jumbo)")])
def test_the_shop_behind_a_name_goes(said, name):
    assert chat_actions.without_shop(said) == name


def test_a_product_in_his_library_is_found_back_by_its_name_and_brand(seeded):
    """With its brand filled in, a second one would not be seen as the same."""
    db, _ = seeded
    fid = db.upsert_food({"name": "Liga Evergreen krentenbiscuits", "brand": "Liga"})
    again = {"name": "Liga Evergreen krentenbiscuits (Jumbo)", "brand": "Liga",
             "grams": 37.5, "description": "koek"}
    assert f"id {fid}" in chat_actions.check(db, {"items": [again]})["error"]
    other = {**again, "brand": "Jumbo"}                         # another brand's
    assert "proposal" in chat_actions.check(db, {"items": [other]})
    old = db.upsert_food({"name": "Dip en smeer (Jumbo)"})       # from before
    assert f"id {old}" in chat_actions.check(db, {"items": [
        {"name": "Dip en smeer", "grams": 20, "description": "saus"}]})["error"]


def test_what_was_added_or_logged_before_with_the_shop_behind_it_is_still_known(seeded):
    db, _ = seeded
    day = today_iso()
    call = {"day": day, "items": [{"name": "Dip en smeer (Jumbo)", "grams": 20},
                                  {"name": "Toast", "grams": 10}]}
    assert chat_actions.drop_added(call, [{"day": day, "food_id": None,
                                           "name": "Dip en smeer"}]) == ["Dip en smeer"]
    db.add_entries(day, [({"name": "Soep (Jumbo)", "energy_kcal": 40, "is_custom": 1,
                           "is_estimate": 1}, 250)])
    card = chat_actions.check(db, {"items": [
        {"name": "Soep (Jumbo)", "grams": 250, "description": "tomatensoep"}]})["proposal"]
    chat_actions.reuse_earlier(db, card)
    item, = card["items"]
    assert (item["name"], item["values_from"], item["kcal_per_100"]) == ("Soep", "earlier", 40)


def test_the_photo_search_names_the_brand_once():
    assert photopick.query({"name": "Liga Evergreen krenten", "brand": "Liga"}) == (
        "Liga Evergreen krenten")
    assert photopick.query({"name": "Skyr naturel", "brand": "Arla"}) == "Skyr naturel Arla"
    assert photopick.query({"name": "Banaan", "brand": None}) == "Banaan"


# --- in the panel -------------------------------------------------------------------------
async def test_into_my_library_keeps_the_name_brand_price_and_photo(
        seeded, user, monkeypatch):
    db, _ = seeded
    looked = []

    async def find(*args, **kwargs):
        looked.append(args)
    monkeypatch.setattr(photopick, "find", find)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(found(), fetched(page())))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type(ASKED)
    user.find(marker="ask-send").click()
    await user.should_see("label values from Jumbo (€ 2.89 for 225 g)", retries=20)
    await user.should_see(marker="ask-photo-0")                # Jumbo's own photo
    await user.should_not_see("(Jumbo)")
    assert looked == []                                        # none looked up
    user.find(marker="ask-library-0").click()
    await user.should_see("Check the new food")
    user.find(marker="food-save").click()
    await user.should_see(marker="ask-add")
    food, = [f for f in db.foods() if f["name"] == SHOP_NAME]
    assert (food["brand"], food["price"], food["price_grams"]) == ("Liga", 2.89, 225)
    assert (food["energy_kcal"], food["fiber_g"], food["serving_grams"]) == (383, 7.5, 37.5)
    assert (food["source"], food["product_id"]) == ("jumbo", "208912STK")
    assert food["image_path"] == PHOTO                 # kept as its web address
    assert food["verified"] == 1                       # the form came ticked
