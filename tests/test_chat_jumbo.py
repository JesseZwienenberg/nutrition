"""A product from Jumbo's site on a card (16 December): "voeg toe Liga Evergreen
krentenbiscuit van de Jumbo" gave a food called "... (Jumbo)", without a
photo, a price or its brand. Its page has all of them. Scripted client and a
made-up page in the shape of Jumbo's: no network, no key."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest
import requests

from nutrition import chat, chat_actions, importer, photopick
from nutrition.db import today_iso
from tests.test_chat import Scripted, instructions, response, text, use

PAGE = ("https://www.jumbo.com/producten/"
        "liga-evergreen-koekjes-krenten-6-x-2-stuks-225g-208912STK")
PHOTO = ("https://www.jumbo.com/dam-images/fit-in/360x360/Products/"
         "04032026_1772590310005_208912_STK_07622210410900_H1N1_s03.png")
NAME = "Liga Evergreen Krenten 6x2 biscuits 225 g"
VALUES = {"energy_kcal": 383, "protein_g": 6.9, "carbs_g": 65, "sugar_g": 27,
          "fat_g": 9.1, "saturated_g": 0.9, "fiber_g": 7.5, "salt_g": 0.26}
OFFERS = {"@type": "AggregateOffer", "priceCurrency": "EUR", "lowPrice": 2.89,
          "highPrice": 2.89, "offerCount": 99}


def page(name: str = NAME, offers: dict | None = None, sku: str = "208912STK",
         **product) -> str:
    """Jumbo's product page, as far as it matters: what it tells search
    engines (schema.org) and apps that show a link (og:)."""
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList",
              "itemListElement": [{"@type": "ListItem", "position": 1, "name": "Koek"}]}
    data = {"@context": "https://schema.org", "@type": "Product", "sku": sku, "name": name,
            "brand": {"@type": "Brand", "name": "Liga"}, "offers": offers or OFFERS,
            **product}
    return f"""<!DOCTYPE html><html lang="nl-NL"><head><meta charset="utf-8">
<title>{name} bestellen? | Jumbo</title>
<meta name="description" content="{name} online bestellen? Altijd lage prijzen > elders">
<meta property="og:title" content="{name}"><meta property="og:image" content="{PHOTO}">
<meta property="og:url" content="https://www.jumbo.com/producten/liga-evergreen-{sku}">
<script type="application/ld+json">{json.dumps(crumbs)}</script>
<script type="application/ld+json">{json.dumps(data)}</script></head>
<body><h1>{name}</h1><div>Prijs: € 2,89</div><h3>Andere soorten</h3>
<a href="/producten/liga-evergreen-xl-404868DS">XL 337.5 g</a><div>Prijs: € 3,89</div>
<script>window.__NUXT__ = {{"price": 389}}</script></body></html>"""


class Answer:
    def __init__(self, body: str = "", status: int = 200):
        self.content, self.status_code = body.encode("utf-8"), status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError("no", response=self)


@pytest.fixture()
def jumbo(monkeypatch):
    """Jumbo's site: ``answer`` is the page it gives, ``asked`` what was asked.
    It keeps its photos from the server (a phone can still show them)."""
    site = NS(answer=Answer(page()), asked=[])

    def get(url, **kwargs):
        if url == PHOTO:
            return Answer(status=403)
        site.asked.append(url)
        if isinstance(site.answer, Exception):
            raise site.answer
        return site.answer
    monkeypatch.setattr(importer.requests, "get", get)
    return site


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(chat._web, "off", False)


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


def test_jumbos_page_gives_the_photo_the_price_the_size_and_the_brand(jumbo):
    got = importer.shop_page(PAGE)
    assert got == {"shop": "jumbo", "brand": "Liga", "image": PHOTO, "size": "225 g",
                   "price": 2.89, "price_grams": 225.0, "values": {}, "error": None}
    assert jumbo.asked == [PAGE]


def test_an_offer_does_not_become_the_usual_price(jumbo):
    jumbo.answer = Answer(page(offers={**OFFERS, "lowPrice": 1.99}))
    assert importer.shop_page(PAGE)["price"] == 2.89
    jumbo.answer = Answer(page(offers={"@type": "Offer", "price": "2,89"}))
    assert importer.shop_page(PAGE)["price"] == 2.89


@pytest.mark.parametrize("name, size, grams", [
    ("Liga Evergreen Krenten XL 9x2 biscuits 337.5 g", "337.5 g", 337.5),
    ("Melkunie Protein Kwark 25 g eiwit 450 g", "450 g", 450),       # not the protein
    ("Coca-Cola Zero Sugar 6 x 330 ml", "6 x 330 ml", 1980),
    ("Calvé Pindakaas 100% Pinda's 650 g", "650 g", 650),
    ("Jumbo Scharreleieren 10 Stuks", "", 0)])
def test_the_package_size_is_at_the_end_of_the_name(jumbo, name, size, grams):
    jumbo.answer = Answer(page(name))
    got = importer.shop_page(PAGE)
    assert (got["size"], got["price_grams"]) == (size, grams)
    assert got["price"] == (2.89 if grams else 0)                    # a price for what?


def test_another_page_than_the_products_gives_nothing(jumbo):
    """A product that is gone, or a check for robots, answers with a page too."""
    for body in (page(sku="404868DS"), "<html><title>Even geduld</title></html>"):
        jumbo.answer = Answer(body)
        got = importer.shop_page(PAGE)
        assert (got["image"], got["price"], got["brand"]) == ("", 0.0, "") and got["error"]


def test_jumbo_refusing_says_why(jumbo):
    jumbo.answer = Answer(status=403)
    assert "HTTP 403" in importer.shop_page(PAGE)["error"]
    jumbo.answer = requests.Timeout()
    assert importer.shop_page(PAGE)["error"] == "the store timed out"


# --- on a card to log ------------------------------------------------------------------
async def test_a_product_from_jumbo_comes_with_its_photo_price_and_brand(seeded, jumbo):
    db, _ = seeded
    client = Scripted(found())
    reply = await chat.ask(db, [], "voeg toe Liga Evergreen krentenbiscuit van de Jumbo",
                           client=client)
    item, = reply.proposal["items"]
    assert item["name"] == item["new"]["name"] == "Liga Evergreen krentenbiscuits"
    assert (item["image"], item["new"]["brand"]) == (PHOTO, "Liga")
    assert (item["new"]["price"], item["new"]["price_grams"]) == (2.89, 225)
    assert (item["kcal_per_100"], item["energy_kcal"]) == (383, 144)
    assert item["new"]["is_estimate"] == 0
    assert chat_actions.source_text(item) == (
        "values from jumbo.com (read by Claude) · € 2.89 for 225 g")
    assert len(client.sent) == 1                                     # no round more


async def test_when_jumbo_refuses_the_card_has_what_the_chat_read_there(seeded, jumbo):
    db, _ = seeded
    jumbo.answer = Answer(status=403)
    read = {"brand": "Liga", "price": 2.89, "price_grams": 225}
    reply = await chat.ask(db, [], "voeg toe Liga Evergreen krentenbiscuit van de Jumbo",
                           client=Scripted(found(**read)))
    item, = reply.proposal["items"]
    assert "image" not in item and item["name"] == "Liga Evergreen krentenbiscuits"
    assert {k: item["new"][k] for k in read} == read
    # a price without the weight it is for says nothing
    reply = await chat.ask(db, [], "en nog een keer",
                           client=Scripted(found(price=2.89)))
    assert "price" not in reply.proposal["items"][0]["new"]


async def test_jumbos_price_and_brand_win_over_the_ones_the_chat_read(seeded, jumbo):
    """The page shows the prices of other products too."""
    db, _ = seeded
    reply = await chat.ask(db, [], "krentenbiscuits van de Jumbo", client=Scripted(
        found(brand="LiGA Evergreen", price=3.89, price_grams=337.5)))
    new = reply.proposal["items"][0]["new"]
    assert (new["brand"], new["price"], new["price_grams"]) == ("Liga", 2.89, 225)


async def test_a_slow_jumbo_does_not_hold_the_card_back(seeded, monkeypatch):
    import time
    db, _ = seeded
    monkeypatch.setattr(chat, "SHOP_SECONDS", 0.2)
    monkeypatch.setattr(importer, "shop_page", lambda url: time.sleep(1) or {})
    reply = await chat.ask(db, [], "krentenbiscuits van de Jumbo",
                           client=Scripted(found(brand="Liga")))
    assert reply.proposal["items"][0]["new"]["brand"] == "Liga"


async def test_a_page_of_no_shop_is_not_asked(seeded, jumbo):
    db, _ = seeded
    reply = await chat.ask(db, [], "krentenbiscuits", client=Scripted(
        found(url="https://www.voedingswaardetabel.nl/liga", brand="Liga")))
    item, = reply.proposal["items"]
    assert jumbo.asked == [] and "image" not in item and item["new"]["brand"] == "Liga"


async def test_a_new_food_for_the_library_gets_them_too(seeded, jumbo):
    db, _ = seeded
    reply = await chat.ask(db, [], "Zet Liga Evergreen krenten van de Jumbo in mijn "
                                   "bibliotheek", client=Scripted(found("propose_food")))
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
        seeded, user, monkeypatch, jumbo):
    db, _ = seeded
    looked = []

    async def find(*args, **kwargs):
        looked.append(args)
    monkeypatch.setattr(photopick, "find", find)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(found()))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("voeg toe Liga Evergreen krentenbiscuit van de Jumbo")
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
