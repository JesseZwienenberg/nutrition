"""A product from Jumbo's site on a card (16 December): "voeg toe Liga Evergreen
krentenbiscuit van de Jumbo" gave a food called "... (Jumbo)", without a
photo, a price or its brand. Its page has the photo and the price; the app
reads them there through Claude's web fetch. Scripted client: no network, no
key. The page is in the shape the real one had that day, shortened."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace as NS

import pytest

from nutrition import chat, chat_actions, importer, photopick
from nutrition.db import today_iso
from tests.test_chat import Scripted, instructions, response, text, use

PAGE = ("https://www.jumbo.com/producten/"
        "liga-evergreen-koekjes-krenten-6-x-2-stuks-225g-208912STK")
PHOTO = ("https://www.jumbo.com/dam-images/fit-in/360x360/Products/"
         "04032026_1772590310005_208912_STK_07622210410900_H1N1_s03.png")
NAME = "Liga Evergreen Krenten 6x2 biscuits 225 g"
PRICE = "Prijs: € 2,89\n\n289\n\n€ 12,84 per kilo\n\n12,84/kilo"
VALUES = {"energy_kcal": 383, "protein_g": 6.9, "carbs_g": 65, "sugar_g": 27,
          "fat_g": 9.1, "saturated_g": 0.9, "fiber_g": 7.5, "salt_g": 0.26}
ASKED = "voeg toe Liga Evergreen krentenbiscuit van de Jumbo"


def page(name: str = NAME, price: str = PRICE, sku: str = "208912STK") -> str:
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
    card from it, with what it read there (``food``)."""
    item = {"name": "Liga Evergreen krentenbiscuits (Jumbo)", "per_100g": VALUES,
            "source_url": url, **food}
    arguments = ({"items": [{"grams": 37.5, "values_from": "web", **item}]}
                 if tool == "propose_log" else {"estimate": False, **item})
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
    assert importer.shop_of(PAGE) == ("jumbo", "208912STK")
    for same in ("https://jumbo.com/producten/campina-melk-1-l-293407stk?x=1",
                 "http://www.jumbo.com/producten/campina-melk-1-l-293407STK/"):
        assert importer.shop_of(same) == ("jumbo", "293407STK")
    for other in ("https://www.jumbo.com/producten/koek,-snoep/liga/",
                  "https://www.jumbo.com/producten/merk/liga",
                  "https://www.jumbo.com/producten/blikje-330ml",
                  "https://www.jumbo.com/aanbiedingen/alle-liga/3016559",
                  "https://www.jumbo.com/recepten/taart-1234STK",
                  "https://notjumbo.com/producten/x-208912STK"):
        assert importer.shop_of(other) is None, other


def test_jumbos_page_gives_the_photo_the_price_and_the_package():
    assert importer.jumbo_details(page(), PAGE) == {
        "shop": "jumbo", "brand": "", "image": PHOTO, "size": "225 g", "price": 2.89,
        "price_grams": 225.0, "values": {}, "error": None}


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
    got = importer.jumbo_details(page(name, price), PAGE)
    assert (got["price"], got["price_grams"]) == (euros, grams)


def test_another_page_than_the_products_gives_nothing():
    """A product that is gone, or a check for robots, answers with a page too."""
    for body in (page(sku="404868DS"), "---\ntitle: Even geduld\n---\n\n# Even geduld", ""):
        got = importer.jumbo_details(body, PAGE)
        assert (got["image"], got["price"]) == ("", 0.0) and got["error"]


# --- on a card to log ------------------------------------------------------------------
async def test_a_product_from_jumbo_comes_with_its_photo_price_and_brand(seeded):
    db, _ = seeded
    client = Scripted(found(brand="Liga"), fetched(page()))
    reply = await chat.ask(db, [], ASKED, client=client)
    item, = reply.proposal["items"]
    assert item["name"] == item["new"]["name"] == "Liga Evergreen krentenbiscuits"
    assert (item["image"], item["new"]["brand"]) == (PHOTO, "Liga")
    assert (item["new"]["price"], item["new"]["price_grams"]) == (2.89, 225)
    assert (item["kcal_per_100"], item["energy_kcal"]) == (383, 144)
    assert item["new"]["is_estimate"] == 0
    assert chat_actions.source_text(item) == (
        "values from jumbo.com (read by Claude) · € 2.89 for 225 g")
    asked = client.sent[1]                          # the page, and no round more
    assert asked["tools"] == [chat.WEB_FETCH] and PAGE in asked["messages"][0]["content"]
    assert len(client.sent) == 2
    spent = chat.cost(chat.MODELS["fast"], 2000 + 6500, 200) + chat.WEB_SEARCH_PRICE
    assert reply.cost == pytest.approx(spent)
    assert chat.usage(db)["input_tokens"] == 8500


@pytest.mark.parametrize("trouble", [fetched(None), fetched("# Even geduld"),
                                     RuntimeError("web_fetch is not enabled")])
async def test_without_the_page_the_card_has_what_the_chat_read(seeded, trouble):
    db, _ = seeded
    read = {"brand": "Liga", "price": 2.89, "price_grams": 225}
    reply = await chat.ask(db, [], ASKED, client=Scripted(found(**read), trouble))
    item, = reply.proposal["items"]
    assert "image" not in item and item["name"] == "Liga Evergreen krentenbiscuits"
    assert {k: item["new"][k] for k in read} == read


async def test_a_price_without_its_weight_is_left_out(seeded):
    db, _ = seeded
    reply = await chat.ask(db, [], ASKED, client=Scripted(found(price=2.89), fetched(None)))
    assert "price" not in reply.proposal["items"][0]["new"]


async def test_jumbos_price_wins_over_the_one_the_chat_read(seeded):
    """The page shows the prices of other products too."""
    db, _ = seeded
    reply = await chat.ask(db, [], ASKED, client=Scripted(
        found(price=3.89, price_grams=337.5), fetched(page())))
    new = reply.proposal["items"][0]["new"]
    assert (new["price"], new["price_grams"]) == (2.89, 225)


async def test_a_slow_page_does_not_hold_the_card_back(seeded, monkeypatch):
    db, _ = seeded
    monkeypatch.setitem(chat.SHOP_SECONDS, "jumbo", 0.1)

    class Slow(Scripted):
        async def create(self, **kwargs):
            if kwargs["tools"] == [chat.WEB_FETCH]:
                await asyncio.sleep(5)
            return await super().create(**kwargs)
    reply = await asyncio.wait_for(chat.ask(db, [], ASKED, client=Slow(
        found(brand="Liga"))), 3)
    item, = reply.proposal["items"]
    assert "image" not in item and item["new"]["brand"] == "Liga"


async def test_a_page_of_no_shop_is_not_fetched(seeded):
    db, _ = seeded
    client = Scripted(found(url="https://www.voedingswaardetabel.nl/liga", brand="Liga"))
    reply = await chat.ask(db, [], "krentenbiscuits", client=client)
    item, = reply.proposal["items"]
    assert len(client.sent) == 1 and "image" not in item and item["new"]["brand"] == "Liga"


async def test_a_new_food_for_the_library_gets_them_too(seeded):
    db, _ = seeded
    reply = await chat.ask(db, [], "Zet Liga Evergreen krenten van de Jumbo in mijn "
                                   "bibliotheek", client=Scripted(
        found("propose_food", brand="Liga"), fetched(page())))
    food = reply.new_food
    assert (food["name"], food["brand"]) == ("Liga Evergreen krentenbiscuits", "Liga")
    assert (food["image"], food["price"], food["price_grams"]) == (PHOTO, 2.89, 225)
    assert food["shop"] == "jumbo"


async def test_the_chat_is_told_where_jumbos_products_are(seeded):
    db, _ = seeded
    client = Scripted(response(text("Ok")))
    await chat.ask(db, [], "hoi", client=client)
    assert "jumbo.com" in instructions(client.sent[0])
    fields = chat_actions.PROPOSE_LOG["input_schema"]["properties"]["items"]["items"][
        "properties"]
    assert {"brand", "price", "price_grams"} <= set(fields)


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
    monkeypatch.setattr(chat, "_client", lambda: Scripted(found(brand="Liga"),
                                                          fetched(page())))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type(ASKED)
    user.find(marker="ask-send").click()
    await user.should_see("€ 2.89 for 225 g", retries=20)
    await user.should_see(marker="ask-photo-0")                # Jumbo's own photo
    await user.should_not_see("(Jumbo)")
    assert looked == []                                        # none looked up
    user.find(marker="ask-library-0").click()
    await user.should_see("Check the new food")
    user.find(marker="food-save").click()
    await user.should_see(marker="ask-add")
    food, = [f for f in db.foods() if f["name"] == "Liga Evergreen krentenbiscuits"]
    assert (food["brand"], food["price"], food["price_grams"]) == ("Liga", 2.89, 225)
    assert (food["energy_kcal"], food["serving_grams"]) == (383, 37.5)
    assert food["image_path"] == PHOTO                 # kept as its web address
