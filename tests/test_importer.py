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
