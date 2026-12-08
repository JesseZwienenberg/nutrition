"""The chat looking things up online: products on Open Food Facts (by barcode,
the app takes the label values itself), Claude's web search (values only from
a page it found), what the cards held in later turns, and a new card replacing
one still waiting. Scripted client and a fake Open Food Facts: no network."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
import requests

from nutrition import assistant, chat, chat_actions, importer
from tests.test_chat import Scripted, response, text, use

DIP = {"energy-kcal_100g": 312, "proteins_100g": 1.5, "carbohydrates_100g": 6,
       "sugars_100g": 4, "fat_100g": 31, "saturated-fat_100g": 2.5, "salt_100g": 1.2}


class Answer:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")

    def json(self):
        return self.payload


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(chat._web, "off", False)


def _off(monkeypatch, with_values=True):
    asked = []

    def get(url, params=None, **kwargs):
        asked.append(url)
        if "search" in url:
            return Answer({"hits": [{"code": "8718452000001",
                                     "product_name": "Dip en smeer knoflook",
                                     "brands": "Jumbo",
                                     "image_front_url": "https://img/off.jpg",
                                     **({"nutriments": DIP} if with_values else {})}]})
        return Answer({"product": {"product_name": "Dip en smeer knoflook",
                                   "nutriments": DIP}})
    monkeypatch.setattr(importer.requests, "get", get)
    return asked


def test_products_come_with_their_label_values(seeded, monkeypatch):
    db, _ = seeded
    asked = _off(monkeypatch)
    found = assistant.call(db, "search_products", {"query": "jumbo dip en smeer"})
    hit, = found["products"]
    assert (hit["barcode"], hit["brand"]) == ("8718452000001", "Jumbo")
    assert hit["per_100g"]["energy_kcal"] == 312 and hit["per_100g"]["fat_g"] == 31
    assert len(asked) == 1                        # values came with the search
    asked = _off(monkeypatch, with_values=False)
    hit, = assistant.call(db, "search_products", {"query": "dip"})["products"]
    assert hit["per_100g"]["fat_g"] == 31 and len(asked) == 2   # looked up one by one


def test_open_food_facts_out_of_reach_says_so(seeded, monkeypatch):
    db, _ = seeded

    def down(url, **kwargs):
        raise requests.ConnectionError("no route")
    monkeypatch.setattr(importer.requests, "get", down)
    found = assistant.call(db, "search_products", {"query": "dip"})
    assert found["products"] == [] and "web_search" in found["error"]


async def test_a_product_is_logged_with_the_values_from_open_food_facts(seeded, monkeypatch):
    db, ids = seeded
    _off(monkeypatch)
    log = {"day": "yesterday", "items": [
        {"food_id": ids["oats"], "grams": 200},
        {"name": "Dip en smeer (Jumbo)", "barcode": "8718452000001", "grams": 10,
         "per_100g": {"energy_kcal": 999}}]}           # its own numbers are ignored
    client = Scripted(response(use("search_products", {"query": "jumbo dip en smeer"}),
                               stop="tool_use"),
                      response(use("propose_log", log, "call_2"), stop="tool_use"),
                      response(text("Klaargezet; de smeer met etiketwaarden.")))
    reply = await chat.ask(db, [], "3/4 stokbrood met dip en smeer van de Jumbo",
                           client=client)
    dip = reply.proposal["items"][1]
    assert dip["values_from"] == "off" and dip["new"]["energy_kcal"] == 312
    assert dip["new"]["is_estimate"] == 0 and dip["new"]["product_id"] == "8718452000001"
    assert dip["image"] == "https://img/off.jpg" and dip["energy_kcal"] == 31
    assert chat_actions.source_text(dip) == "label values from Open Food Facts"
    assert len(client.sent) == 3                       # no estimate was asked for
    assert chat.WEB_SEARCH in client.sent[0]["tools"]


async def test_a_barcode_it_did_not_find_is_refused(seeded):
    db, _ = seeded
    log = {"items": [{"name": "Dip", "barcode": "123", "grams": 10}]}
    client = Scripted(response(use("propose_log", log), stop="tool_use"),
                      response(text("Ik zoek het eerst op.")))
    reply = await chat.ask(db, [], "Log dip", client=client)
    assert reply.proposal is None
    assert "search for it first" in client.sent[1]["messages"][-1]["content"][0]["content"]


def _searched(url: str, searches: int = 1):
    """A reply in which Claude's web search ran and found ``url``."""
    return NS(content=[
        NS(type="server_tool_use", id="srv_1", name="web_search",
           input={"query": "jumbo dip en smeer voedingswaarde"}),
        NS(type="web_search_tool_result", tool_use_id="srv_1",
           content=[NS(type="web_search_result", url=url, title="Dip en smeer")]),
        use("propose_log", {"items": [{
            "name": "Dip en smeer (Jumbo)", "grams": 10, "values_from": "web",
            "source_url": "https://www.jumbo.com/dip-en-smeer",
            "per_100g": {"energy_kcal": 300, "fat_g": 30, "carbs_g": 6,
                         "protein_g": 1.4}}]})],
        stop_reason="tool_use",
        usage=NS(input_tokens=2000, output_tokens=100,
                 server_tool_use=NS(web_search_requests=searches)))


async def test_values_from_a_page_web_search_found(seeded):
    db, _ = seeded
    client = Scripted(_searched("https://www.jumbo.com/dip-en-smeer", searches=2),
                      response(text("Waarden van jumbo.com.")))
    reply = await chat.ask(db, [], "Log 10 g dip en smeer van de Jumbo", client=client)
    dip, = reply.proposal["items"]
    assert dip["values_from"] == "web" and dip["new"]["energy_kcal"] == 300
    assert chat_actions.source_text(dip) == "values from jumbo.com (read by Claude)"
    assert ("web_search", {"query": "jumbo dip en smeer voedingswaarde"}) in reply.lookups
    plain = chat.cost(chat.DEFAULT_MODEL, 3000, 200)
    assert reply.cost == pytest.approx(plain + 2 * chat.WEB_SEARCH_PRICE)
    assert chat.WEB_SEARCH in client.sent[1]["tools"]        # it may search on


async def test_values_from_a_page_it_never_found_are_refused(seeded):
    db, _ = seeded
    client = Scripted(_searched("https://www.ah.nl/other"),
                      response(text("Dan laat ik het schatten.")))
    reply = await chat.ask(db, [], "Log 10 g dip en smeer", client=client)
    assert reply.proposal is None
    result = client.sent[1]["messages"][-1]["content"][0]["content"]
    assert "a page web_search found" in result


async def test_a_paused_search_is_handed_back(seeded):
    db, _ = seeded
    paused = NS(content=[NS(type="server_tool_use", id="srv_1", name="web_search",
                            input={"query": "stokbrood gewicht"})],
                stop_reason="pause_turn",
                usage=NS(input_tokens=500, output_tokens=20,
                         server_tool_use=NS(web_search_requests=1)))
    client = Scripted(paused, response(text("Een stokbrood weegt zo'n 250 g.")))
    reply = await chat.ask(db, [], "Hoe zwaar is een stokbrood?", client=client)
    assert reply.text.startswith("Een stokbrood")
    assert client.sent[1]["messages"][-1] == {"role": "assistant",
                                              "content": paused.content}


async def test_without_web_search_on_the_key_it_goes_on_without(seeded):
    db, _ = seeded

    class NotEnabled(Exception):
        message = "web search is not enabled for this organization"
    client = Scripted(NotEnabled(), response(text("Zonder internet: zo'n 250 g.")),
                      response(text("Weer zonder.")))
    reply = await chat.ask(db, [], "Hoe zwaar is een stokbrood?", client=client)
    assert not reply.error and chat._web["off"] is True
    assert chat.WEB_SEARCH not in client.sent[1]["tools"]
    await chat.ask(db, [], "En een croissant?", client=client)
    assert chat.WEB_SEARCH not in client.sent[2]["tools"]     # not tried again


async def test_another_error_is_not_mistaken_for_it(seeded):
    db, _ = seeded
    client = Scripted(RuntimeError("overloaded"))
    reply = await chat.ask(db, [], "Hoe zwaar is een stokbrood?", client=client)
    assert reply.error and chat._web["off"] is False


def test_later_turns_know_what_the_card_held(seeded):
    db, ids = seeded
    p = chat_actions.check(db, {"day": "2026-12-07", "items": [
        {"food_id": ids["oats"], "grams": 51},
        {"name": "Dip en smeer (Jumbo)", "grams": 10,
         "description": "knoflooksaus"}]})["proposal"]
    values = chat_actions.check_food(db, {"name": "Dip", "estimate": True, "per_100g": {
        "energy_kcal": 247, "fat_g": 23, "carbs_g": 8, "protein_g": 2}},
        for_form=True)["proposal"]
    chat_actions.fill_estimates(p, [values], "Balanced")
    note = chat_actions.card_note({"proposal": p})
    assert note.startswith("[Card: log for 2026-12-07, shown, not added yet:")
    assert f'food_id {ids["oats"]}' in note
    assert "247 kcal" in note and "estimated by Claude (Balanced)" in note
    assert chat_actions.card_note({"text": "no card"}) == ""


def test_search_foods_says_what_a_portion_is(seeded):
    db, ids = seeded
    db.upsert_food({**db.get_food(ids["oats"]), "serving_grams": 17,
                    "serving_label": "sneetje"}, ids["oats"])
    found = assistant.call(db, "search_foods", {"query": "oat"})["foods"]
    oats = next(f for f in found if f["food_id"] == ids["oats"])
    assert (oats["portion_g"], oats["portion_is"]) == (17, "sneetje")
