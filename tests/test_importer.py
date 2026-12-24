"""The store importers never raise: a blocked or broken store gives a clear
reason, and Open Food Facts keeps working. No test here uses the network."""
from __future__ import annotations

import sys

import pytest
import requests

from nutrition import importer


class FakeResponse:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self.ok = status < 400
        self._payload = payload
        self.text = text

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(f"{self.status_code} error", response=self)

    def json(self):
        if self._payload is None:
            raise requests.exceptions.JSONDecodeError("Expecting value", self.text, 0)
        return self._payload


@pytest.fixture(autouse=True)
def fresh_importer(monkeypatch):
    monkeypatch.setattr(importer, "_CONNECTORS", {})
    monkeypatch.setattr(importer, "_jumbo_version", None)
    monkeypatch.setattr(importer, "_jumbo_blocked", None)


def respond(monkeypatch, handler):
    """Answer every HTTP call made through ``requests`` with ``handler(url)``."""
    def fake(self, method, url, *args, **kwargs):
        return handler(url)
    monkeypatch.setattr(requests.sessions.Session, "request", fake)


@pytest.mark.parametrize("status", [401, 403, 429])
def test_blocked_albert_heijn_search_explains_itself(monkeypatch, status):
    respond(monkeypatch, lambda url: FakeResponse(status))
    res = importer.search("ah", "melk")
    assert res["hits"] == []
    assert f"blocked the request (HTTP {status})" in res["error"]
    assert "Open Food Facts keeps working" in res["error"]


def test_blocked_albert_heijn_details_gives_a_warning_not_an_error(monkeypatch):
    respond(monkeypatch, lambda url: FakeResponse(403))
    res = importer.import_product("ah", "wi123", title="Melk", brand="AH")
    assert res.name == "Melk" and res.source == "ah"
    assert any("blocked the request (HTTP 403)" in w for w in res.warnings)
    assert not any(res.values.values())


def test_html_challenge_page_is_reported_as_blocking(monkeypatch):
    respond(monkeypatch, lambda url: FakeResponse(200, None, "<html>Access denied</html>"))
    res = importer.search("ah", "melk")
    assert res["hits"] == [] and "blocking this app" in res["error"]


def test_blocked_jumbo_search(monkeypatch):
    respond(monkeypatch, lambda url: FakeResponse(403))
    res = importer.search("jumbo", "melk")
    assert res["hits"] == [] and "blocked the request (HTTP 403)" in res["error"]


def test_silent_jumbo_is_a_timeout(monkeypatch):
    def stall(url):
        raise requests.Timeout("stalled")
    respond(monkeypatch, stall)
    assert importer.search("jumbo", "melk") == {"hits": [], "error": "the store timed out"}


def test_unreachable_store(monkeypatch):
    def down(url):
        raise requests.ConnectionError("no route")
    respond(monkeypatch, down)
    assert importer.search("ah", "melk") == {"hits": [], "error": "could not connect to the store"}
    assert importer.search("off", "melk") == {"hits": [], "error": "could not connect to the store"}


def test_server_error_is_not_called_blocking(monkeypatch):
    respond(monkeypatch, lambda url: FakeResponse(503))
    assert importer.search("ah", "melk")["error"] == "store returned HTTP 503"


def test_missing_supermarktconnector_package(monkeypatch):
    monkeypatch.setitem(sys.modules, "supermarktconnector.ah", None)   # import now fails
    res = importer.search("ah", "melk")
    assert res["hits"] == [] and "supermarktconnector package isn't installed" in res["error"]


def test_empty_query_makes_no_request():
    assert importer.search("ah", "  ") == {"hits": [], "error": None}


def test_open_food_facts_search_and_import_work(monkeypatch):
    def off(url):
        if "search.openfoodfacts.org" in url:
            return FakeResponse(200, {"hits": [
                {"code": "20001234", "product_name": "Halfvolle melk", "brands": ["Milbona"],
                 "image_front_small_url": "https://images.example/melk.jpg"},
                {"code": "", "product_name": "no barcode"},
                {"code": "1", "product_name": ""}]})
        assert "/api/v2/product/20001234.json" in url
        return FakeResponse(200, {"product": {
            "product_name": "Halfvolle melk", "brands": "Milbona",
            "image_front_url": "https://images.example/melk-large.jpg",
            "nutriments": {"energy-kcal_100g": 46, "proteins_100g": "3,4", "carbohydrates_100g": 4.7,
                           "sugars_100g": 4.7, "fat_100g": 1.5, "saturated-fat_100g": 1.0,
                           "sodium_100g": 0.04, "salt_100g": 0.1}}})
    respond(monkeypatch, off)

    res = importer.search("off", "melk")
    assert res["error"] is None
    assert res["hits"] == [{"id": "20001234", "title": "Halfvolle melk", "brand": "Milbona",
                            "image": "https://images.example/melk.jpg"}]

    product = importer.import_product("off", "20001234")
    assert product.warnings == []
    assert product.name == "Halfvolle melk" and product.brand == "Milbona"
    assert product.image == "https://images.example/melk-large.jpg"
    assert product.values["energy_kcal"] == 46 and product.values["protein_g"] == 3.4
    assert product.values["sodium_mg"] == 40 and product.values["salt_g"] == 0.1


def test_open_food_facts_still_works_while_the_stores_block(monkeypatch):
    def mixed(url):
        if "openfoodfacts.org" in url:
            return FakeResponse(200, {"hits": [{"code": "1", "product_name": "Kwark"}]})
        return FakeResponse(403)
    respond(monkeypatch, mixed)
    assert "blocked" in importer.search("ah", "kwark")["error"]
    assert "blocked" in importer.search("jumbo", "kwark")["error"]
    assert [h["title"] for h in importer.search("off", "kwark")["hits"]] == ["Kwark"]


def test_barcodes_are_checked_by_their_last_digit():
    assert importer.clean_barcode("8710400280507") == "8710400280507"      # EAN-13
    assert importer.clean_barcode(" 87104 0028-0507 ") == "8710400280507"
    assert importer.clean_barcode("8710400280508") is None                 # wrong check digit
    assert importer.clean_barcode("96385074") == "96385074"                # EAN-8
    assert importer.clean_barcode("036000291452") == "036000291452"        # UPC-A
    for bad in ("", None, "12345", "abc", "87104002805O7", "1" * 20):
        assert importer.clean_barcode(bad) is None, bad


def test_barcode_lookup_fills_in_what_open_food_facts_knows(monkeypatch):
    class Answer:
        status_code = 200
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data

    seen = {}

    def get(url, **kwargs):
        seen["url"] = url
        return Answer({"status": 1, "product": {
            "product_name": "Kwark", "brands": "Milbona",
            "nutriments": {"energy-kcal_100g": 55, "proteins_100g": 9.5}}})
    monkeypatch.setattr(importer.requests, "get", get)
    found = importer.barcode_lookup("8710400280507")
    assert "8710400280507" in seen["url"]
    assert (found.name, found.brand, found.source, found.product_id) == (
        "Kwark", "Milbona", "off", "8710400280507")
    assert found.values["energy_kcal"] == 55 and found.values["protein_g"] == 9.5
    assert found.serving_grams == 0                              # it does not say

    monkeypatch.setattr(importer.requests, "get",
                        lambda url, **k: Answer({"status": 0}))
    unknown = importer.barcode_lookup("96385074")
    assert unknown.name == "" and unknown.warnings == [
        "Open Food Facts has no product with barcode 96385074. Fill it in by hand."]

    # What Open Food Facts really answers for a code it does not know: a 404.
    monkeypatch.setattr(importer.requests, "get", lambda url, **k: FakeResponse(
        404, {"status": 0, "status_verbose": "product not found"}))
    unknown = importer.barcode_lookup("96385074")
    assert unknown.name == "" and unknown.warnings == [
        "Open Food Facts has no product with barcode 96385074. Fill it in by hand."]

    def broken(url, **k):
        raise ConnectionError("offline")
    monkeypatch.setattr(importer.requests, "get", broken)
    offline = importer.barcode_lookup("96385074")                 # never raises
    assert offline.product_id == "96385074" and "Couldn't fetch" in offline.warnings[0]
    assert len(offline.warnings) == 1


def test_a_portion_is_read_from_what_a_source_writes():
    for said, grams in ((6, 6), ("6", 6), ("17,5", 17.5), ("6 gram", 6), ("6.0 Gram", 6),
                        ("1 koekje (17,5 g)", 17.5), ("250 ml", 250), ("1 stuk", 0),
                        ("", 0), (None, 0), (0, 0), ("99999", 0)):
        assert importer._portion(said) == grams, said


def test_open_food_facts_portion_comes_along(monkeypatch):
    for product, grams in (({"serving_quantity": "30", "serving_size": "2 sneetjes"}, 30),
                           ({"serving_size": "1 koekje (6 g)"}, 6)):
        monkeypatch.setattr(importer.requests, "get", lambda url, product=product, **k:
                            FakeResponse(200, {"product": {"product_name": "x", **product}}))
        assert importer.barcode_lookup("96385074").serving_grams == grams


def test_ahs_portion_and_usual_price(monkeypatch):
    from types import SimpleNamespace
    conn = SimpleNamespace(_access_token={"access_token": "t"})
    sent = {}

    def answer(product):
        def post(url, **kwargs):
            sent.update(kwargs, url=url)
            return FakeResponse(200, {"data": {"product": product}})
        monkeypatch.setattr(importer.requests, "post", post)
        return importer._ah_extras(conn, "1035")

    fingers = {"id": 1035, "salesUnitSize": "200 g",
               "priceV2": {"now": {"amount": 1.59}, "was": None},
               "tradeItem": {"contents": {"servingSize": "6 gram"}}}
    assert answer(fingers) == {"serving_grams": 6, "price": 1.59, "price_grams": 200}
    assert sent["url"] == importer._AH_GRAPHQL and sent["json"]["variables"] == {"id": 1035}
    assert sent["headers"]["Authorization"] == "Bearer t"
    # on offer: the usual price; no trade item: no portion; by the piece: no price
    offer = {**fingers, "priceV2": {"now": {"amount": 1.0}, "was": {"amount": 1.59}},
             "tradeItem": None}
    assert answer(offer) == {"serving_grams": 0, "price": 1.59, "price_grams": 200}
    assert answer({**fingers, "salesUnitSize": "per stuk"})["price"] == 0
    nothing = {"serving_grams": 0, "price": 0, "price_grams": 0}
    assert answer(None) == nothing

    def refuse(url, **kwargs):
        raise importer.requests.ConnectionError("offline")
    monkeypatch.setattr(importer.requests, "post", refuse)
    assert importer._ah_extras(conn, "1035") == nothing          # never raises
