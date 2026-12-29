"""A card that replaces one still open keeps the new foods that were on it
(29 December: every correction of "Jumbo ontvette ham" searched for the same
ham again). Scripted client: no network, no key."""
from __future__ import annotations

import pytest

from nutrition import chat, chat_actions
from nutrition.db import today_iso
from tests.test_chat import Scripted, response, use
from tests.test_plate import KAPSALON

PAGE = "https://www.jumbo.com/producten/jumbo-ontvette-ham-140-g-123456PAK"
HAM = {"food_id": None, "name": "Jumbo Ontvette Ham", "grams": 125.0, "description": "",
       "kcal_per_100": 113.0, "energy_kcal": 141, "values_from": "jumbo", "source": PAGE,
       "shop": "jumbo", "image": "https://jumbo.example/ham.jpg", "brand": "Jumbo",
       "price": 2.79, "price_grams": 140.0, "base_one": 125.0, "choice": "once",
       "new": {**dict.fromkeys(chat_actions.NUTRIENT_KEYS, 0.0), "energy_kcal": 113.0,
               "protein_g": 21.0, "carbs_g": 1.0, "fat_g": 2.5, "salt_g": 2.0,
               "name": "Jumbo Ontvette Ham", "is_estimate": 0, "verified": 1,
               "brand": "Jumbo", "price": 2.79, "price_grams": 140.0,
               "source": "jumbo", "product_id": "123456PAK"}}


def _card(day, *items) -> dict:
    return {"day": day, "planned": False, "items": list(items)}


async def _corrected(db, item: dict, *lines, question: str = "Maak er 15 g van", **more):
    """The answer to a correction whose card has ``item``, and the client."""
    client = Scripted(response(use("propose_log", {"items": [item]}), stop="tool_use"),
                      *more.pop("then", ()))
    reply = await chat.ask(db, [], question, client=client, estimate_later=True,
                           waiting=_card(today_iso(), *(lines or (HAM,))), **more)
    return reply, client


@pytest.mark.parametrize("said", [
    {"name": "Jumbo Ontvette Ham", "from_card": True},
    {"name": "jumbo ontvette ham"},                                # without saying so
    {"name": "Jumbo Ontvette Ham", "description": "Magere ham"},   # its label stays
    {"name": "Ham", "barcode": "jumbo-123456PAK"},
    {"name": "Ham", "source_url": PAGE}])
async def test_a_corrected_card_keeps_the_product_without_a_look_up(seeded, said):
    db, _ = seeded
    reply, client = await _corrected(db, {**said, "grams": 15})
    assert len(client.sent) == 1 and not reply.lookups and reply.finish is None
    item, = reply.proposal["items"]
    assert (item["name"], item["grams"], item["energy_kcal"]) == ("Jumbo Ontvette Ham", 15, 17)
    assert item["new"] == HAM["new"]
    assert {k: item[k] for k in ("values_from", "source", "image", "price")} == {
        k: HAM[k] for k in ("values_from", "source", "image", "price")}
    assert chat_actions.portion_of(item) == 15
    assert "choice" not in item and "base_one" not in item          # his to choose again
    assert HAM["grams"] == 125                                       # the old card as it was


async def test_a_count_makes_one_piece_the_portion(seeded):
    db, _ = seeded
    reply, _ = await _corrected(db, {"name": "Jumbo Ontvette Ham", "from_card": True,
                                     "grams": 45, "pieces": 3})
    assert chat_actions.portion_of(reply.proposal["items"][0]) == 15


async def test_an_estimate_is_kept_until_the_food_is_described_anew(seeded):
    db, _ = seeded
    line = {**HAM, "name": "Kapsalon", "description": "Groot", "estimated_by": "Balanced",
            "range_pct": 25, "new": {**HAM["new"], "name": "Kapsalon", "is_estimate": 1,
                                     "source": "", "product_id": ""}}
    for key in ("values_from", "source", "shop", "image"):
        line.pop(key)
    reply, _ = await _corrected(db, {"name": "Kapsalon", "from_card": True, "grams": 300}, line)
    item, = reply.proposal["items"]
    assert item["range_pct"] == 25 and not reply.proposal.get("estimating")
    reply, _ = await _corrected(db, {"name": "Kapsalon", "grams": 300,
                                     "description": "Zonder kaas"}, line)
    assert reply.proposal["estimating"]                              # another dish now


async def test_one_still_being_estimated_is_estimated_for_the_new_card(seeded):
    db, _ = seeded
    line = {**KAPSALON, "food_id": None, "new": None, "energy_kcal": 0}
    reply, _ = await _corrected(db, {"name": KAPSALON["name"], "from_card": True,
                                     "grams": 200}, line)
    assert reply.proposal["estimating"]
    assert reply.proposal["items"][0]["description"] == KAPSALON["description"]


async def test_what_he_put_into_his_library_meanwhile_is_that_food(seeded):
    db, ids = seeded
    reply, _ = await _corrected(db, {"name": "Jumbo Ontvette Ham", "from_card": True,
                                     "grams": 15}, {**HAM, "food_id": ids["chicken"]})
    assert reply.proposal["items"][0]["food_id"] == ids["chicken"]


async def test_values_he_gives_win_over_the_card(seeded):
    db, _ = seeded
    his = {"energy_kcal": 100, "protein_g": 20, "carbs_g": 1, "fat_g": 1.5}
    reply, _ = await _corrected(
        db, {"name": "Jumbo Ontvette Ham", "grams": 15, "per_100g": his, "values_from": "him"},
        question="Op het pak staat 100 kcal, 20 eiwit, 1 koolhydraten, 1,5 vet")
    item, = reply.proposal["items"]
    assert item["values_from"] == "him" and item["kcal_per_100"] == 100


async def test_a_name_that_is_not_on_the_card_goes_back(seeded):
    db, ids = seeded
    reply, client = await _corrected(
        db, {"name": "Achterham", "from_card": True, "grams": 15},
        then=[response(use("propose_log", {"items": [{"food_id": ids["chicken"],
                                                      "grams": 15}]}), stop="tool_use")])
    assert "Jumbo Ontvette Ham" in str(client.sent[1]["messages"][-1])
    assert reply.proposal["items"][0]["food_id"] == ids["chicken"]


async def test_only_the_app_can_say_what_a_line_held(seeded):
    db, _ = seeded
    made_up = {**HAM, "new": {**HAM["new"], "energy_kcal": 1.0}}
    reply, _ = await _corrected(db, {"name": "Rookvlees", "description": "Rookvlees",
                                     "grams": 15, "card_line": made_up})
    assert reply.proposal["estimating"] and reply.proposal["items"][0]["name"] == "Rookvlees"


async def test_the_photo_stays_and_the_model_need_not_name_one(seeded):
    db, _ = seeded
    line = {**HAM, "web_photo": {"thumb": "data:x", "data": "abc"}, "photo": {"data": "p"}}
    reply, _ = await _corrected(db, {"name": "Jumbo Ontvette Ham", "from_card": True,
                                     "grams": 15}, line,
                                photos=[{"mime": "image/jpeg", "data": "aGk="}])
    item, = reply.proposal["items"]
    assert item["web_photo"] == line["web_photo"] and item["photo"] == {"data": "p"}


async def test_without_an_open_card_nothing_is_taken_along(seeded):
    db, _ = seeded
    client = Scripted(response(use("propose_log", {"items": [
        {"name": "Jumbo Ontvette Ham", "description": "Ham", "grams": 15}]}), stop="tool_use"))
    reply = await chat.ask(db, [], "Ham", client=client, estimate_later=True)
    assert reply.proposal["estimating"]


async def test_in_the_panel_a_correction_needs_no_second_estimate(seeded, user, monkeypatch):
    from tests.test_chat_after_add import _estimate
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(
        response(use("propose_log", {"items": [KAPSALON]}), stop="tool_use"), _estimate(),
        response(use("propose_log", {"items": [{"name": KAPSALON["name"], "from_card": True,
                                                "grams": 123}]}), stop="tool_use"))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Kapsalon gegeten")
    user.find(marker="ask-send").click()
    await user.should_see("Not in your library · estimated by Claude", retries=30)
    user.find(marker="ask-box").type("Kun je gokken wat een klein bakje weegt?")
    user.find(marker="ask-send").click()
    await user.should_see("Replaced by the newer proposal below.", retries=30)
    grams = next(iter(user.find(marker="ask-grams-0").elements))
    assert grams.value == 123
    await user.should_not_see(marker="ask-estimating-0")
    assert len(client.sent) == 3
