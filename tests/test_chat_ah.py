"""Albert Heijn's own range (15 December): when he names AH, the chat's product
search asks AH first, and its label values, photo and price come from AH's
answer, never from the model. Also the importer reading AH's nutrient codes,
which Foods -> Import product left empty. A fake AH: no network."""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest
import requests

from nutrition import assistant, chat, chat_actions, importer
from nutrition.db import today_iso
from tests.test_chat import Scripted, response, text, use


def _line(code: str, *amounts: tuple) -> dict:
    """One nutrient as AH writes it: a GS1 code and its amounts with units."""
    return {"measurementPrecisionCode": {"value": "APPROXIMATELY", "label": "Ongeveer"},
            "nutrientTypeCode": {"value": code, "label": code.lower()},
            "quantityContained": [{"value": value, "measurementUnitCode":
                                   {"value": unit, "label": unit}}
                                  for value, unit in amounts]}


def _details(webshop_id: str, title: str, lines: list, *, basis=100, size="255 g",
             price="1.79", prepared: list | None = None) -> dict:
    """AH's product details (detail/v4/fir), in its shape: strings where AH
    gives strings, a photo in several sizes, the label per 100 g as sold."""
    headers = [{"nutrientBasisQuantity": {"value": basis, "measurementUnitCode":
                                          {"value": "g", "label": "Gram"}},
                "preparationStateCode": {"value": "UNPREPARED", "label": "Onbereide"},
                "nutrientDetail": lines}]
    if prepared:                                     # "as prepared" comes first
        headers.insert(0, {"nutrientBasisQuantity": {"value": 100},
                           "preparationStateCode": {"value": "PREPARED"},
                           "nutrientDetail": prepared})
    return {"productId": webshop_id,
            "productCard": {
                "webshopId": webshop_id, "title": title, "brand": "Katjes",
                "salesUnitSize": size, "priceBeforeBonus": price,
                "unitPriceDescription": "prijs per kg €7.02",
                "images": [{"width": "400", "height": "400",
                            "url": f"https://static.ah.nl/dam/product/{webshop_id}?rendition=400x400_JPG"},
                           {"width": "800", "height": "800",
                            "url": f"https://static.ah.nl/dam/product/{webshop_id}?rendition=800x800_JPG"},
                           {"width": "48", "height": "48",
                            "url": f"https://static.ah.nl/dam/product/{webshop_id}?rendition=48x48_JPG"}]},
            "tradeItem": {"gtin": "04001300000000",
                          "nutritionalInformation": {"nutrientHeaders": headers}}}


ALPACA = _details("4711", "Katjes Sour Alpaca cola", [
    _line("ENER-", (1440, "kJ")), _line("ENER-", (340, "kcal")),
    _line("FAT", (0.5, "g")), _line("FASAT", (0.1, "g")),
    _line("CHOAVL", (77, "g")), _line("SUGAR-", (55, "g")),
    _line("FIBTG", (0.5, "g")), _line("PRO-", (6.1, "g")), _line("SALTEQ", (0.2, "g"))],
    size="200 g", price="2.29",
    prepared=[_line("ENER-", (99, "kcal"))])
BUNDLE = {"productCard": {"webshopId": "4712", "title": "Katjes 3-pack"}}   # no label


class FakeAH:
    """AH's app API: search hits and details by id; ``refuse`` for a block."""

    def __init__(self, details=None, refuse=None, slow=0.0):
        self.details = {"4711": ALPACA, "4712": BUNDLE} if details is None else details
        self.refuse, self.slow, self.searched, self.asked = refuse, slow, [], []

    def search_products(self, query=None, size=10, page=0):
        self.searched.append(query)
        if self.refuse:
            raise self.refuse
        time.sleep(self.slow)
        return {"products": [{"webshopId": 4712, "title": "Katjes 3-pack",
                              "isVirtualBundle": True},
                             {"webshopId": 4711, "title": "Katjes Sour Alpaca cola",
                              "brand": "Katjes", "salesUnitSize": "200 g",
                              "priceBeforeBonus": 2.29,
                              "images": [{"width": 400, "url": "https://static.ah.nl/s.jpg"}]},
                             {"webshopId": 4713, "title": "Losse banaan"}]}

    def get_product_details(self, product_id):
        self.asked.append(str(product_id))
        if str(product_id) not in self.details:
            raise requests.HTTPError("gone", response=NS(status_code=404))
        return self.details[str(product_id)]


@pytest.fixture()
def ah(monkeypatch):
    fake = FakeAH()
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    return fake


@pytest.fixture()
def no_off(monkeypatch):
    """Open Food Facts finds nothing (it is asked alongside)."""
    asked = []
    monkeypatch.setattr(importer, "off_products",
                        lambda query, **kw: asked.append(query) or {"hits": [], "error": None})
    return asked


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(chat._web, "off", False)


# --- reading AH's label --------------------------------------------------------------
def test_ahs_nutrient_codes_become_the_values_per_100_g():
    values = importer._ah_nutrition(ALPACA)
    assert values == {"energy_kcal": 340, "protein_g": 6.1, "carbs_g": 77, "sugar_g": 55,
                      "fat_g": 0.5, "saturated_g": 0.1, "fiber_g": 0.5, "sodium_mg": 80,
                      "salt_g": 0.2, "alcohol_g": 0}          # as sold, not as prepared


def test_kilojoules_milligrams_and_another_basis():
    only_kj = _details("1", "Sap", [_line("ENER-", (418.4, "kJ")),
                                    _line("NA", (120, "mg")), _line("PRO-", (500, "mg"))],
                       basis=250)
    values = importer._ah_nutrition(only_kj)
    assert values["energy_kcal"] == pytest.approx(40)          # 100 kcal per 250 ml
    assert values["sodium_mg"] == pytest.approx(48) and values["salt_g"] == pytest.approx(0.12)
    assert values["protein_g"] == pytest.approx(0.2)
    assert importer._ah_nutrition(BUNDLE) == {} and importer._ah_nutrition({}) == {}
    no_energy = _details("2", "Thee", [_line("FAT", (0, "g"))])
    assert importer._ah_nutrition(no_energy) == {}


def test_the_shop_details_come_from_ahs_strings():
    got = importer.shop_details(ALPACA)
    assert got["image"].endswith("800x800_JPG")                 # widths are strings
    assert (got["price"], got["price_grams"], got["size"]) == (2.29, 200, "200 g")
    assert got["values"]["energy_kcal"] == 340


def test_import_product_fills_the_values_price_and_brand(ah):
    """Foods -> Import product -> Albert Heijn gave a name and a photo only."""
    res = importer.import_product("ah", "4711", "Katjes Sour Alpaca cola")
    assert res.values["energy_kcal"] == 340 and res.values["carbs_g"] == 77
    assert (res.price, res.price_grams, res.brand) == (2.29, 200, "Katjes")
    assert res.warnings == [] and res.image.endswith("800x800_JPG")


def test_the_shops_name_is_left_out_of_its_own_search():
    assert importer.without_ah("Albert Heijn alpaca cola") == "alpaca cola"
    assert importer.without_ah("alpaca cola van de AH") == "alpaca cola"
    assert importer.without_ah("AH") == "AH"                   # nothing else to look for


def test_ahs_range_gives_hits_with_values_photo_and_price(ah):
    found = importer.ah_products("Albert Heijn alpaca cola")
    assert ah.searched == ["alpaca cola"] and found["error"] is None
    hit, = found["hits"]                     # the bundle and the loose banana have no label
    assert hit["barcode"] == "ah-4711" and hit["shop_id"] == "4711"
    assert (hit["name"], hit["brand"], hit["shop"]) == ("Katjes Sour Alpaca cola",
                                                        "Katjes", "Albert Heijn")
    assert (hit["price"], hit["price_grams"]) == (2.29, 200)
    assert hit["per_100g"]["energy_kcal"] == 340 and hit["values_from"] == "ah"
    assert hit["image"].endswith("800x800_JPG")
    assert sorted(ah.asked) == ["4711", "4713"]                # not the bundle


def test_ah_refusing_says_why(monkeypatch):
    monkeypatch.setitem(importer._CONNECTORS, "ah", FakeAH(
        refuse=requests.HTTPError("no", response=NS(status_code=403))))
    found = importer.ah_products("alpaca cola")
    assert found["hits"] == [] and "HTTP 403" in found["error"]


# --- the chat's product search ---------------------------------------------------------
def test_naming_ah_puts_its_range_first(seeded, ah, monkeypatch):
    db, _ = seeded
    monkeypatch.setattr(importer, "off_products", lambda query, **kw: {"hits": [
        {"barcode": "4001300", "name": "Alpaca Cola", "brand": "Katjes", "image": "",
         "per_100g": {"energy_kcal": 345}}], "error": None})
    found = assistant.call(db, "search_products", {"query": "alpaca cola", "shop": "ah"})
    assert [p["barcode"] for p in found["products"]] == ["ah-4711", "4001300"]
    assert found["products"][0]["price"] == 2.29 and "Albert Heijn's own" in found["note"]
    by_name = assistant.call(db, "search_products", {"query": "alpaca cola van de AH"})
    assert by_name["products"][0]["barcode"] == "ah-4711"
    ah.searched.clear()
    assistant.call(db, "search_products", {"query": "jumbo dip"})
    assert ah.searched == []                                   # no AH unless named


def test_a_slow_or_refusing_ah_does_not_hold_the_search_back(seeded, monkeypatch, no_off):
    db, _ = seeded
    monkeypatch.setattr(assistant, "RANGE_SECONDS", 0.2)
    monkeypatch.setitem(importer._CONNECTORS, "ah", FakeAH(slow=1))
    found = assistant.call(db, "search_products", {"query": "alpaca cola", "shop": "ah"})
    assert found["products"] == [] and "too long" in found["note"]
    monkeypatch.setitem(importer._CONNECTORS, "ah", FakeAH(
        refuse=requests.HTTPError("no", response=NS(status_code=403))))
    found = assistant.call(db, "search_products", {"query": "alpaca cola", "shop": "ah"})
    assert "could not be reached" in found["note"] and "error" not in found


async def test_a_product_from_ah_is_logged_with_ahs_values_photo_and_price(
        seeded, ah, no_off):
    db, _ = seeded
    log = {"items": [{"name": "Alpaca cola", "barcode": "ah-4711", "grams": 30,
                      "per_100g": {"energy_kcal": 999}, "price": 0.01}]}   # ignored
    client = Scripted(response(use("search_products", {"query": "alpaca cola"}),
                               stop="tool_use"),
                      response(use("propose_log", log, "call_2"), stop="tool_use"))
    reply = await chat.ask(db, [], "voeg alpaca cola toe van de Albert Heijn",
                           client=client)
    assert reply.lookups[0] == ("search_products", {"query": "alpaca cola", "shop": "ah"})
    item, = reply.proposal["items"]
    assert item["values_from"] == "ah" and item["kcal_per_100"] == 340
    assert item["energy_kcal"] == 102 and item["image"].endswith("800x800_JPG")
    new = item["new"]
    assert (new["source"], new["product_id"], new["brand"]) == ("ah", "4711", "Katjes")
    assert (new["price"], new["price_grams"], new["is_estimate"]) == (2.29, 200, 0)
    assert chat_actions.source_text(item) == (
        "label values from Albert Heijn (€ 2.29 for 200 g)")
    assert new["verified"] == 1                                # AH's own label
    assert len(client.sent) == 2                               # no estimate, no round more


async def test_the_model_cannot_claim_ahs_values_or_price(seeded, no_off):
    db, _ = seeded
    own = {"items": [{"name": "Alpaca cola", "values_from": "ah", "grams": 30,
                      "per_100g": {"energy_kcal": 340}}]}
    client = Scripted(response(use("propose_log", own), stop="tool_use"),
                      response(text("Ik zoek het eerst op.")))
    reply = await chat.ask(db, [], "alpaca cola van de AH", client=client)
    assert reply.proposal is None
    assert "not yours to give" in str(client.sent[1]["messages"][-1]["content"])
    # a price on an item from him is not taken
    his = {"items": [{"name": "Alpaca cola", "values_from": "him", "grams": 30,
                      "price": 2.29, "price_grams": 200,
                      "per_100g": {"energy_kcal": 340, "carbs_g": 77, "protein_g": 6,
                                   "fat_g": 0.5}}]}
    reply = await chat.ask(db, [], "alpaca cola, 340 kcal per 100 g, 77 g koolhydraten, "
                                   "6 g eiwit, 0,5 g vet",
                           client=Scripted(response(use("propose_log", his),
                                                    stop="tool_use")))
    assert "price" not in reply.proposal["items"][0]["new"]


async def test_a_food_from_an_ah_page_gets_ahs_own_label(seeded, ah):
    """propose_food with an AH page: the values the model read give way to AH's."""
    db, _ = seeded
    page = "https://www.ah.nl/producten/product/wi4711/katjes-sour-alpaca-cola"
    found = NS(content=[
        NS(type="server_tool_use", id="srv_1", name="web_search",
           input={"query": "alpaca cola ah"}),
        NS(type="web_search_tool_result", tool_use_id="srv_1",
           content=[NS(type="web_search_result", url=page, title="Alpaca cola")]),
        use("propose_food", {"name": "Katjes Sour Alpaca cola", "estimate": False,
                             "source_url": page,
                             "per_100g": {"energy_kcal": 300, "carbs_g": 70,
                                          "protein_g": 5, "fat_g": 1}})],
        stop_reason="tool_use",
        usage=NS(input_tokens=2000, output_tokens=100,
                 server_tool_use=NS(web_search_requests=1)))
    reply = await chat.ask(db, [], "Zet alpaca cola van de AH in mijn bibliotheek",
                           client=Scripted(found))
    food = reply.new_food
    assert (food["energy_kcal"], food["carbs_g"], food["protein_g"]) == (340, 77, 6.1)
    assert (food["price"], food["price_grams"], food["is_estimate"]) == (2.29, 200, 0)


async def test_a_product_to_log_from_an_ah_page_gets_them_too(seeded, ah):
    """propose_log with an AH page: AH's label, photo, price and brand."""
    db, _ = seeded
    page = "https://www.ah.nl/producten/product/wi4711/katjes-sour-alpaca-cola"
    found = NS(content=[
        NS(type="web_search_tool_result", tool_use_id="srv_1",
           content=[NS(type="web_search_result", url=page, title="Alpaca cola")]),
        use("propose_log", {"items": [{
            "name": "Alpaca cola (AH)", "grams": 30, "values_from": "web",
            "source_url": page, "price": 1.5, "price_grams": 100,
            "per_100g": {"energy_kcal": 300, "carbs_g": 70, "protein_g": 5, "fat_g": 1}}]})],
        stop_reason="tool_use", usage=NS(input_tokens=2000, output_tokens=100))
    reply = await chat.ask(db, [], "30 g alpaca cola", client=Scripted(found))
    item, = reply.proposal["items"]
    assert (item["name"], item["energy_kcal"], item["new"]["carbs_g"]) == (
        "Katjes Sour Alpaca cola", 102, 77)             # AH's name for it
    assert reply.proposal["energy_kcal"] == 102 and item["image"].endswith("800x800_JPG")
    assert (item["new"]["brand"], item["new"]["price"]) == ("Katjes", 2.29)
    assert chat_actions.source_text(item) == (
        "label values from Albert Heijn (€ 2.29 for 200 g)")


STENGELS = "https://www.ah.nl/producten/product/wi165099/ah-zoute-stengels-naturel"


async def test_his_ah_link_that_ahs_app_does_not_answer_read_by_the_chat(seeded, ah):
    """"Voeg vijf zoute stengels toe", then the link of AH's page "gebruik dit
    als referentie" (18 December). AH's app did not answer, so the chat read
    the page itself: its values, and its portion of 7.5 g as the weight of one
    stengel, not the chat's own 2 g from the card before. The photo is then
    looked for on that page first (``photopick.page_photo``)."""
    from nutrition.pages import ask
    db, _ = seeded
    history = [{"role": "user", "content": "Voeg vijf zoute stengels toe aan de dag die "
                                           "nu open staat."},
               {"role": "assistant", "content": "Ik ben uitgegaan van ongeveer 2 g per "
                                                "stengel, dus 10 g voor vijf."}]
    read = NS(content=[
        NS(type="server_tool_use", id="srv_1", name="web_fetch", input={"url": STENGELS}),
        NS(type="web_fetch_tool_result", tool_use_id="srv_1", content=NS(
            type="web_fetch_result", url=STENGELS, content=NS(
                type="document", source=NS(type="text", media_type="text/plain",
                                           data="Portiegrootte: 7,5 gram")))),
        use("propose_log", {"items": [{
            "name": "Zoute stengels naturel", "brand": "AH", "grams": 10, "pieces": 5,
            "piece_g": 7.5, "values_from": "web", "source_url": STENGELS,
            "price": 1.19, "price_grams": 150,
            "per_100g": {"energy_kcal": 494, "protein_g": 11, "carbs_g": 63,
                         "fat_g": 21, "saturated_g": 13, "sugar_g": 1.4,
                         "fiber_g": 4.4, "salt_g": 2.13}}]})],
        stop_reason="tool_use", usage=NS(input_tokens=5000, output_tokens=100))
    reply = await chat.ask(db, history, f"{STENGELS} gebruik dit als referentie",
                           client=Scripted(read))
    assert ah.asked == ["165099"]                            # AH's app was asked first
    item, = reply.proposal["items"]
    assert chat_actions.source_text(item) == (
        "values from ah.nl (read by Claude) · € 1.19 for 150 g")
    assert (item["grams"], item["portion_g"], item["energy_kcal"]) == (37.5, 7.5, 185)
    assert chat_actions.portion_of(item) == 7.5
    assert "shop" not in item and ask._values_page(item) == STENGELS


# --- on the card ---------------------------------------------------------------------
async def test_the_card_shows_ahs_photo_and_into_my_library_keeps_it_all(
        seeded, user, monkeypatch, ah, no_off):
    from nutrition import photopick
    db, _ = seeded
    looked = []

    async def find(*args, **kwargs):
        looked.append(args)
    monkeypatch.setattr(photopick, "find", find)
    log = {"items": [{"name": "Alpaca cola", "barcode": "ah-4711", "grams": 30}]}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(use("search_products", {"query": "alpaca cola"}), stop="tool_use"),
        response(use("propose_log", log, "call_2"), stop="tool_use")))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("voeg alpaca cola toe van de Albert Heijn")
    user.find(marker="ask-send").click()
    await user.should_see("label values from Albert Heijn (€ 2.29 for 200 g)", retries=20)
    await user.should_see(marker="ask-photo-0")                # AH's own photo
    assert looked == []                                        # none looked up
    user.find(marker="ask-library-0").click()
    await user.should_see("Check the new food")
    user.find(marker="food-save").click()
    await user.should_see(marker="ask-add")
    food, = [f for f in db.foods() if f["name"] == "Katjes Sour Alpaca cola"]
    assert (food["source"], food["product_id"], food["brand"]) == ("ah", "4711", "Katjes")
    assert food["verified"] == 1                               # the form came ticked
    assert (food["price"], food["price_grams"]) == (2.29, 200)
    assert food["energy_kcal"] == 340 and food["is_estimate"] == 0
    assert food["image_path"].endswith("800x800_JPG")          # kept as its web address
    before = len(db.entries_for_day(today_iso()))
    user.find(marker="ask-add").click()
    await user.should_see("Added")
    row, = db.entries_for_day(today_iso())[before:]
    assert (row["food_id"], row["grams"]) == (food["id"], 30)


# --- a scanned barcode at AH (20 December) --------------------------------------------
class ScanAH(FakeAH):
    """AH's scanner look-up: the product with a barcode, or a 404."""

    def __init__(self, products=None, **kw):
        super().__init__(**kw)
        self.products = {"8714800000003": {"webshopId": 4711,
                                           "title": "Katjes Sour Alpaca cola"}} \
            if products is None else products
        self.scanned = []

    def get_product_by_barcode(self, code):
        self.scanned.append(code)
        if self.refuse:
            raise self.refuse
        if code not in self.products:
            raise requests.HTTPError("404 Client Error", response=NS(status_code=404))
        return self.products[code]


def test_a_barcode_at_ah_gives_that_products_label(monkeypatch):
    fake = ScanAH()
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    got = importer.ah_by_barcode("8714800000003")
    assert fake.scanned == ["8714800000003"] and fake.asked == ["4711"]
    assert (got.name, got.brand, got.product_id) == ("Katjes Sour Alpaca cola", "Katjes", "4711")
    assert got.values["energy_kcal"] == 340 and got.values["protein_g"] == 6.1
    assert got.image.endswith("800x800_JPG") and got.missing == [] and got.warnings == []


def test_ahs_answer_may_be_a_list(monkeypatch):
    fake = ScanAH(products={"8714800000003": {"products": [
        {"title": "no id"}, {"webshopId": 4711, "title": "Katjes Sour Alpaca cola"}]}})
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    assert importer.ah_by_barcode("8714800000003").values["energy_kcal"] == 340


def test_a_barcode_ah_does_not_sell_is_empty_and_quiet(monkeypatch):
    fake = ScanAH()
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    got = importer.ah_by_barcode("96385074")
    assert got.name == "" and not any(got.values.values()) and got.warnings == []
    assert importer._CONNECTORS["ah"] is fake               # a 404 is no broken connector


def test_a_product_without_a_label_at_ah_keeps_its_name(monkeypatch):
    fake = ScanAH(products={"1": {"webshopId": 4712, "title": "Katjes 3-pack"}})
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    got = importer.ah_by_barcode("1")
    assert got.name == "Katjes 3-pack" and not any(got.values.values())


def test_a_refusal_at_ah_is_a_warning_never_an_error(monkeypatch):
    refused = requests.HTTPError("403", response=NS(status_code=403))
    monkeypatch.setitem(importer._CONNECTORS, "ah", ScanAH(refuse=refused))
    got = importer.ah_by_barcode("8714800000003")
    assert got.name == "" and "Albert Heijn could not be asked" in got.warnings[0]
    assert "ah" not in importer._CONNECTORS                 # built again next time


def test_ahs_details_gone_still_gives_the_product_and_price(monkeypatch):
    """The details address answers 404: what AH's barcode answer says stays."""
    fake = ScanAH(details={}, products={"8714800000003": {
        "webshopId": 4711, "title": "Katjes Sour Alpaca cola", "brand": "Katjes",
        "salesUnitSize": "200 g", "priceBeforeBonus": 2.29}})
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    got = importer.ah_by_barcode("8714800000003")
    assert (got.name, got.price, got.price_grams) == ("Katjes Sour Alpaca cola", 2.29, 200)
    assert got.values["energy_kcal"] == 0 and got.warnings == []


# --- AH's products with GraphQL (24 December) -----------------------------------------
def _table(basis="100 Gram", state="UNPREPARED", energy="1.690 kJ (399 kcal)") -> dict:
    return {"basisQuantity": basis, "preparationState": state, "nutrients": [
        {"type": "ENER-", "value": energy}, {"type": "FAT", "value": "3,1 g"},
        {"type": "FASAT", "value": "0.9 g"}, {"type": "CHOAVL", "value": "83 g"},
        {"type": "SUGAR-", "value": "47 g"}, {"type": "FIBTG", "value": "1.8 g"},
        {"type": "PRO-", "value": "8.8 g"}, {"type": "SALTEQ", "value": "0.2 g"}]}


FINGERS = {"id": 1035, "title": "AH Lange vingers", "brand": "AH", "salesUnitSize": "200 g",
           "priceV2": {"now": {"amount": 1.59}, "was": None},
           "imagePack": [{"medium": {"url": "https://static.ah.nl/m", "width": 400},
                          "large": {"url": "https://static.ah.nl/l", "width": 800}}],
           "tradeItem": {"contents": {"servingSize": "6 gram"}, "nutritions": [_table()]}}


@pytest.fixture()
def graphql(monkeypatch):
    """AH as it is now: GraphQL answers with ``product``, the older address is gone."""
    fake = ScanAH(details={}, products={"8714800000003": {"webshopId": 1035}})
    fake._access_token = {"access_token": "t"}
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    fake.product, fake.posts = FINGERS, []

    def post(url, json=None, **_kw):
        fake.posts.append((url, json))
        return NS(raise_for_status=lambda: None,
                  json=lambda: {"data": {"product": fake.product}})
    monkeypatch.setattr(importer.requests, "post", post)
    return fake


def test_the_label_comes_from_graphql(graphql):
    got = importer.ah_by_barcode("8714800000003")
    v = got.values
    assert (v["energy_kcal"], v["fat_g"], v["saturated_g"], v["carbs_g"], v["sugar_g"],
            v["fiber_g"], v["protein_g"], v["salt_g"], v["sodium_mg"]) == (
        399, 3.1, 0.9, 83, 47, 1.8, 8.8, 0.2, 80)
    assert (got.name, got.image, got.missing) == ("AH Lange vingers", "https://static.ah.nl/l", [])
    assert (got.serving_grams, got.price, got.price_grams) == (6, 1.59, 200)
    assert len(graphql.posts) == 1 and graphql.asked == []       # one question, no older address


def test_import_the_page_and_the_chat_read_that_label_too(graphql):
    assert importer.import_product("ah", "1035").values["energy_kcal"] == 399
    page = importer.shop_page("https://www.ah.nl/producten/product/wi1035/lange-vingers")
    assert (page["values"]["energy_kcal"], page["price"], page["name"]) == (
        399, 1.59, "AH Lange vingers")
    hit = importer.ah_products("lange vingers")["hits"][0]
    assert hit["per_100g"]["energy_kcal"] == 399 and hit["price_grams"] == 200


def test_which_table_and_per_how_much(graphql):
    def energy(*tables):
        graphql.product = {**FINGERS, "tradeItem": {"nutritions": list(tables)}}
        return importer.import_product("ah", "1035").values["energy_kcal"]
    prepared = _table(state="PREPARED", energy="50 kcal")
    assert energy(prepared, _table()) == 399                     # as sold, not as made ready
    assert energy(_table(basis="50.0 Gram", energy="200 kcal")) == 400
    assert energy(_table(energy="1.690 kJ")) == pytest.approx(403.9, abs=.1)
    assert energy(_table(basis=None)) == 0                       # per how much? never a guess
    assert energy() == 0


def test_the_older_address_when_graphql_does_not_answer(graphql):
    graphql.product, graphql.details = None, {"4711": ALPACA}
    assert importer.import_product("ah", "4711").values["energy_kcal"] == 340


def test_amounts_as_ah_writes_them():
    for said, read in (("1011 kJ (243 kcal)", [(1011, "kj"), (243, "kcal")]),
                       ("1668.0 kJ (394.0 kcal)", [(1668, "kj"), (394, "kcal")]),
                       ("0.125 g", [(.125, "g")]), ("1.125 g", [(1.125, "g")]),
                       ("< 0,5 g", [(.5, "g")]), ("0.125 mg", [(.125, "mg")]),
                       ("1.200 mg", [(1200, "mg")]), ("", []), (None, [])):
        assert importer._amounts(said) == read, said
