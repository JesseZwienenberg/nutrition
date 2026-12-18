"""A new food from a shop's product page (15 December): its photo, price and
package size come from the shop, next to the values the chat read on that
page. Scripted client and a stubbed shop: no network, no key."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from nutrition import chat, chat_actions, importer, shops
from tests.test_chat import Scripted, instructions, use

PAGE = "https://www.ah.nl/producten/product/wi4189/katja-biggetjes"
VALUES = {"energy_kcal": 353, "protein_g": 0.8, "carbs_g": 86, "sugar_g": 60,
          "fat_g": 0.2, "saturated_g": 0.1, "fiber_g": 0, "salt_g": 0}
AH_ANSWER = {"productCard": {
    "title": "Katja Biggetjes", "salesUnitSize": "255 g",
    "priceBeforeBonus": 1.79, "currentPrice": 1.29,             # 1.29: a bonus
    "images": [{"width": 48, "height": 48, "url": "https://static.ah.nl/k48"},
               {"width": 800, "height": 800, "url": "https://static.ah.nl/k800"}]}}


def _found(page: str = PAGE, **food):
    """A reply in which web search found ``page`` and the chat proposed the food."""
    return NS(content=[
        NS(type="server_tool_use", id="srv_1", name="web_search",
           input={"query": "katja biggetjes voedingswaarden"}),
        NS(type="web_search_tool_result", tool_use_id="srv_1",
           content=[NS(type="web_search_result", url=page, title="Katja Biggetjes")]),
        use("propose_food", {"name": "Katja Biggetjes", "brand": "Katja",
                             "estimate": False, "per_100g": VALUES,
                             "serving_grams": 25, "source_url": page, **food})],
        stop_reason="tool_use",
        usage=NS(input_tokens=2000, output_tokens=100,
                 server_tool_use=NS(web_search_requests=1)))


class FakeAH:
    def __init__(self, answer=AH_ANSWER, problem=None):
        self.answer, self.problem, self.asked = answer, problem, []

    def get_product_details(self, product_id):
        self.asked.append(product_id)
        if self.problem:
            raise self.problem
        return self.answer


@pytest.fixture()
def shop(monkeypatch):
    fake = FakeAH()
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    return fake


# --- the shop's page -----------------------------------------------------------------
@pytest.mark.parametrize("size, grams", [
    ("255 g", 255), ("1,5 kg", 1500), ("6 x 330 ml", 1980), ("12 x 0,25 l", 3000),
    ("500 gram", 500), ("per stuk", None), ("", None), ("0 g", None)])
def test_the_package_size_in_grams(size, grams):
    assert importer.package_grams(size) == grams


def test_which_pages_are_a_shops_product_page():
    assert shops.shop_of(PAGE) == ("ah", "4189")
    assert shops.shop_of("https://ah.nl/producten/product/wi12/x?x=1") == ("ah", "12")
    for other in ("https://www.ah.nl/allerhande/recept/R-R123", "https://www.jumbo.com/x",
                  "https://example.com/producten/product/wi1", ""):
        assert shops.shop_of(other) is None


def test_the_shop_gives_its_largest_photo_and_its_usual_price(shop):
    got = importer.shop_page(PAGE)
    assert got == {"shop": "ah", "brand": "", "image": "https://static.ah.nl/k800",
                   "size": "255 g", "price": 1.79, "price_grams": 255.0, "values": {},
                   "missing": [], "name": "Katja Biggetjes", "error": None}
    assert shop.asked == ["4189"]
    no_size = importer.shop_details({"priceBeforeBonus": 1.79, "salesUnitSize": "per stuk"})
    assert (no_size["price"], no_size["price_grams"]) == (0.0, 0.0)  # a price for what?


def test_a_shop_that_refuses_gives_nothing_and_says_why(monkeypatch):
    import requests
    refused = requests.HTTPError("no", response=NS(status_code=403))
    monkeypatch.setitem(importer._CONNECTORS, "ah", FakeAH(problem=refused))
    got = importer.shop_page(PAGE)
    assert (got["image"], got["price"]) == ("", 0.0) and "HTTP 403" in got["error"]
    assert "ah" not in importer._CONNECTORS                      # rebuilt next time
    assert importer.shop_page("https://example.com")["error"]


# --- in the chat --------------------------------------------------------------------------
async def test_a_food_from_a_shops_page_gets_its_photo_and_price(seeded, shop):
    db, _ = seeded
    client = Scripted(_found(price=1.29, price_grams=255))
    reply = await chat.ask(db, [], "Ik wil katja biggetjes toevoegen aan mijn library",
                           client=client)
    food = reply.new_food
    assert food["source_url"] == PAGE and food["shop"] == "ah"
    assert food["image"] == "https://static.ah.nl/k800"
    assert (food["price"], food["price_grams"]) == (1.79, 255)    # the shop's, not a bonus
    assert food["energy_kcal"] == 353 and food["is_estimate"] == 0
    rules = instructions(client.sent[0])
    assert "its source_url, and the price and package size" in rules
    props = chat_actions.PROPOSE_FOOD["input_schema"]["properties"]
    assert "source_url" in props and "shop's page" in props["price"]["description"]


async def test_when_the_shop_refuses_the_price_from_the_page_stays(seeded, monkeypatch):
    import requests
    db, _ = seeded
    monkeypatch.setitem(importer._CONNECTORS, "ah", FakeAH(
        problem=requests.HTTPError("no", response=NS(status_code=403))))
    reply = await chat.ask(db, [], "Voeg katja biggetjes toe",
                           client=Scripted(_found(price=1.79, price_grams=255)))
    food = reply.new_food
    assert "image" not in food and (food["price"], food["price_grams"]) == (1.79, 255)


async def test_a_page_web_search_did_not_find_is_refused(seeded, shop):
    db, _ = seeded
    client = Scripted(_found(source_url="https://www.ah.nl/producten/product/wi9/x"),
                      _found(source_url=PAGE))
    reply = await chat.ask(db, [], "Voeg katja biggetjes toe", client=client)
    assert reply.new_food["source_url"] == PAGE and shop.asked == ["4189"]
    told = str(client.sent[1]["messages"][-1])
    assert "source_url must be a page web_search found" in told


async def test_a_slow_shop_does_not_hold_the_card_back(seeded, monkeypatch):
    import time
    db, _ = seeded
    monkeypatch.setitem(chat.SHOP_SECONDS, "ah", 0.2)
    monkeypatch.setattr(importer, "shop_page", lambda url: time.sleep(1) or {})
    reply = await chat.ask(db, [], "Voeg katja biggetjes toe",
                           client=Scripted(_found(price=1.79, price_grams=255)))
    assert reply.new_food and "image" not in reply.new_food


async def test_the_card_shows_the_photo_and_price_and_the_form_gets_them(
        seeded, user, monkeypatch, shop):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(_found()))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Ik wil katja biggetjes toevoegen")
    user.find(marker="ask-send").click()
    await user.should_see("€ 1.79 for 255 g at Albert Heijn", retries=20)
    user.find(marker="ask-food-check").click()
    await user.should_see("Check the new food")
