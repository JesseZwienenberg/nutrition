"""The card right in one go (13 December): "vandaag" is today, what was added
does not come back, a card per day, pieces as portions, and a line to
remember. Scripted client: no network, no key."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from nutrition import chat, chat_actions, chat_simple, portions, settings
from nutrition.db import today_iso
from nutrition.nutrients import NUTRIENT_KEYS
from nutrition.pages import ask
from tests.scenario import day
from tests.test_chat import Scripted, instructions, response, use

TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()
CUPCAKES = {"name": "Cupcake", "grams": 120, "pieces": 2, "description": "two cupcakes",
            "per_100g": {"energy_kcal": 395, "protein_g": 5, "carbs_g": 50, "fat_g": 19}}


# --- "vandaag" ---------------------------------------------------------------------------
@pytest.mark.parametrize("words, today", [
    ("Vandaag heb ik patat met mayonaise gegeten", True),
    ("Vanmorgen een banaan gegeten", True),
    ("I had fries tonight", True),
    ("Ik heb net een appel gegeten", False),             # no word for a day: the model's
    ("Zet op deze dag ook een banaan", False),
    ("Gisteren patat, vandaag een appel", False),        # two days: the model's days stand
    ("Vandaag de notitie van 7 december loggen", False),
    ("Plan morgen voor me", False),
])
def test_which_words_mean_today(words, today):
    assert chat.means_today(words) is today


async def test_vandaag_is_today_whatever_page_the_chat_is_open_on(seeded):
    db, ids = seeded
    card = {"day": day(5), "items": [{"food_id": ids["chicken"], "grams": 150}]}
    where = chat.where_text(f"/today/{day(5)}")
    client = Scripted(response(use("propose_log", card), stop="tool_use"))
    reply = await chat.ask(db, [], "Vandaag heb ik kip gegeten", client=client, where=where)
    assert reply.proposal["day"] == TODAY
    assert "always count from today's date" in instructions(client.sent[0])
    # "deze dag" is the day on the screen: the model's day stands
    client = Scripted(response(use("propose_log", card), stop="tool_use"))
    reply = await chat.ask(db, [], "Zet op deze dag ook kip", client=client, where=where)
    assert reply.proposal["day"] == day(5)


# --- a correction stays on the day of the card it replaces -----------------------------
@pytest.mark.parametrize("words, planned, call, kept", [
    ("Melk", False, {}, True),                               # 25 December
    ("Het was de helft", False, {"day": "today"}, True),
    ("Melk, en het was vandaag", False, {}, False),
    ("Nee, het was gisteren", False, {}, False),
    ("Ik heb net ook een appel gegeten", False, {}, False),
    ("Melk", False, {"day": YESTERDAY}, False),              # a day the model worked out
    ("Ik heb een appel gegeten", True, {}, False),           # the open card is a plan
    ("Het was eigenlijk kip", False, {"replaces": [1]}, False),
])
def test_when_a_new_card_keeps_the_day_of_the_open_one(words, planned, call, kept):
    waiting = {"day": day(5), "planned": planned, "items": []}
    arguments = chat_actions.by_day({"items": [{"food_id": 1, "grams": 1}], **call})[0]
    assert chat.keeps_the_day(words, arguments, waiting) is kept
    assert not chat.keeps_the_day(words, arguments, None)


async def test_a_correction_stays_on_the_day_of_its_card(seeded):
    db, ids = seeded
    call = {"day": "today", "items": [{"food_id": ids["chicken"], "grams": 150}],
            "note": "Vorige kaart stond op 1 december; deze staat op vandaag."}
    client = Scripted(response(use("propose_log", call), stop="tool_use"))
    waiting = {"day": day(5), "planned": False, "items": []}
    reply = await chat.ask(db, [], "Kip", client=client, waiting=waiting)
    assert reply.proposal["day"] == day(5)
    assert "vandaag" not in reply.text                   # the model's line said today
    assert "stays on the day of the card" in instructions(client.sent[0])


def test_the_open_card_and_the_page_he_is_on():
    there, card = f"/today/{day(5)}", {"day": day(5), "items": []}
    asked = {"role": "user", "text": "kip", "path": there}
    answer = {"role": "assistant", "text": "", "proposal": card}
    assert chat_simple.still_open([asked, answer], there) == card
    assert chat_simple.still_open([asked, answer], "/library") == card
    assert chat_simple.still_open([asked, answer], f"/today/{day(2)}") is None   # he moved
    assert chat_simple.still_open([asked, answer], "/today") is None
    # "gisteren kip" asked on Today itself: still there, so it is that card
    assert chat_simple.still_open([{**asked, "path": "/today"}, answer], "/today") == card
    assert chat_simple.still_open([{"role": "user", "text": "kip"}, answer], "/today") == card
    assert chat_simple.still_open([asked, {**answer, "proposal_state": "added"}], there) is None
    assert chat_simple.still_open([asked, answer, answer], there) is None        # one per day


async def test_a_correction_in_the_panel_stays_on_the_day(seeded, user, monkeypatch):
    db, ids = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    calls = [{"day": day(5), "items": [{"food_id": ids["banana"], "grams": 120}]},
             {"items": [{"food_id": ids["chicken"], "grams": 150}]}]
    monkeypatch.setattr(chat, "_client", lambda: Scripted(response(
        use("propose_log", calls.pop(0)), stop="tool_use")))
    await user.open(f"/today/{day(5)}")
    user.find(marker="ask-open").click()
    for words in ("Iets lekkers op de dag die ik nu open heb staan", "Toch die andere"):
        user.find(marker="ask-box").type(words)
        user.find(marker="ask-send").click()
        await user.should_see(words)
        await user.should_see(f"Add to {day(5)}")
    await user.should_see("Replaced by the newer proposal below.")
    await user.should_not_see("Add to today")
    before = len(db.entries_for_day(day(5)))
    user.find(marker="ask-add").click()
    await user.should_see("Added 1 line from the chat")
    assert len(db.entries_for_day(day(5))) == before + 1


# --- already added ----------------------------------------------------------------------
async def test_what_a_card_already_added_does_not_come_back(seeded):
    db, ids = seeded
    added = [{"day": TODAY, "food_id": ids["banana"], "name": "Banana"},
             {"day": TODAY, "food_id": None, "name": "Cupcake"}]
    again = {"items": [{"food_id": ids["banana"], "grams": 120},
                       {"name": "cupcake", "grams": 120, "description": "two"},
                       {"food_id": ids["chicken"], "grams": 150}]}
    client = Scripted(response(use("propose_log", again), stop="tool_use"))
    reply = await chat.ask(db, [], "O ja, ook nog 150 g kip", client=client, added=added)
    assert [i["food_id"] for i in reply.proposal["items"]] == [ids["chicken"]]
    assert reply.text.endswith(
        "Al toegevoegd, dus niet opnieuw op de kaart: Banana, Cupcake.")
    assert len(client.sent) == 1                    # and no estimate for the cupcake


def test_the_same_once_more_and_another_day_are_kept(seeded):
    db, ids = seeded
    added = [{"day": TODAY, "food_id": ids["banana"], "name": "Banana"}]
    banana = {"food_id": ids["banana"], "grams": 120}
    only = {"day": TODAY, "items": [dict(banana)]}
    assert chat_actions.drop_added(only, added) == [] and len(only["items"]) == 1
    marked = {"day": TODAY, "items": [{**banana, "again": True},
                                      {"food_id": ids["chicken"], "grams": 100}]}
    assert chat_actions.drop_added(marked, added) == [] and len(marked["items"]) == 2
    other_day = {"day": YESTERDAY, "items": [dict(banana),
                                             {"food_id": ids["chicken"], "grams": 100}]}
    assert chat_actions.drop_added(other_day, added) == []


def test_the_panel_tells_the_chat_what_its_cards_added():
    messages = [
        {"role": "user", "text": "banaan en cupcake"},
        {"role": "assistant", "text": "Kaart.", "proposal_state": "added", "proposal": {
            "day": TODAY, "planned": False, "items": [
                {"food_id": 4, "name": "Banana", "grams": 120},
                {"food_id": None, "name": "Cupcake", "grams": 120, "new": None}]}},
        {"role": "assistant", "text": "", "proposal_state": "cancelled", "proposal": {
            "day": YESTERDAY, "planned": False, "items": [
                {"food_id": 1, "name": "Chicken", "grams": 100}]}}]
    assert ask.added_so_far(messages) == [
        {"day": TODAY, "food_id": 4, "name": "Banana"},
        {"day": TODAY, "food_id": None, "name": "Cupcake"}]
    # two cards of one answer are one turn in what is sent along
    history = ask._history(messages)
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[1]["content"].count("[Card: log for") == 2


# --- a card per day -----------------------------------------------------------------------
async def test_several_days_in_one_message_give_a_card_per_day(seeded):
    db, ids = seeded
    call = {"together_name": "x", "items": [
        {"food_id": ids["banana"], "grams": 120},
        {"food_id": ids["chicken"], "grams": 150, "day": "yesterday"},
        {"food_id": ids["oats"], "grams": 40, "day": YESTERDAY}]}
    client = Scripted(response(use("propose_log", call), stop="tool_use"))
    reply = await chat.ask(db, [], "Gisteren kip en havermout, en nu een banaan",
                           client=client)
    assert (reply.proposal["day"], len(reply.proposal["items"])) == (TODAY, 1)
    other, = reply.more
    assert (other["day"], [i["food_id"] for i in other["items"]]) == (
        YESTERDAY, [ids["chicken"], ids["oats"]])
    assert reply.text.startswith("2 kaarten, één per dag (vandaag, gisteren)")
    assert "day must be" in chat_actions.by_day({"items": [{"day": "soon", "grams": 1}]})
    one, = chat_actions.by_day({"day": "yesterday", "items": [{"grams": 1}]})
    assert one["day"] == YESTERDAY


# --- pieces ---------------------------------------------------------------------------------
def test_two_cupcakes_are_two_portions(seeded):
    db, _ = seeded
    card = chat_actions.check(db, {"items": [CUPCAKES]})["proposal"]
    item, = card["items"]
    assert (item["grams"], item["pieces"], item["portion_g"]) == (120, 2, 60)
    item["choice"] = "once"
    chat_actions.apply(db, card)
    entry = db.entries_for_day(today_iso())[-1]
    assert entry["grams"] == 120 and db.get_food(entry["food_id"])["serving_grams"] == 60
    # he had only one after all: the portion is never more than what he had
    assert chat_actions.portion_of({"grams": 50, "portion_g": 60}) == 50
    assert chat_actions.portion_of({"grams": 180}) == 180
    for odd in (1, 0, "x", None, 500, 0.01, -0.5):
        plain = chat_actions.check(db, {"items": [{**CUPCAKES, "name": "Muffin",
                                                   "pieces": odd}]})["proposal"]
        assert "portion_g" not in plain["items"][0]


PINOT = {"name": "Pinot noir (rode wijn)", "grams": 450,
         "description": "three glasses of 150 ml"}


@pytest.mark.parametrize("words, name, count", [
    ("drie glazen pinot noir", "Pinot noir (rode wijn)", 3),
    ("3 glazen van 150 ml pinot noir", "Pinot noir (rode wijn)", 3),
    ("Gisteren om 8 uur twee wijntjes gedronken", "Rode wijn", 2),
    ("pinot noir 3 glazen", "Pinot noir", 3),
    ("cola x2", "Cola", 2),
    ("two bottles of Belgian beer", "Belgian beer", 2),
    ("Pizza en 2 kroketjes", "Kroket", 2),
    ("Pizza en 2 kroketjes", "Pizza", 1),
    ("een glas witte wijn en drie glazen rode wijn", "Witte wijn", 1),
    ("een glas witte wijn en drie glazen rode wijn", "Rode wijn", 3),
    ("Twee biertjes. Pizza gegeten.", "Pizza", 1),
    # a number that counts no food
    ("een glas pinot noir", "Pinot noir", 1),
    ("pinot noir", "Pinot noir", 1),
    ("250 g kwark", "Kwark", 1),
    ("3 dl pinot noir", "Pinot noir", 1),
    ("om 3 uur pizza gegeten", "Pizza", 1),
    ("2 dagen geleden pizza", "Pizza", 1),
    ("pizza om 3 uur", "Pizza", 1),
    ("5 december pizza", "Pizza", 1),
    ("een halve pizza", "Pizza", 1),
    ("pizza https://www.ah.nl/producten/product/wi1/2-pizzas", "Pizza", 1),
    ("5 granen brood", "5 granen brood", 1),
    # not about it
    ("de glazen waren 200 ml", "Pinot noir (rode wijn)", None),
    ("drie rode appels", "Rode wijn", None),
    ("", "Pizza", None), ("pizza", "", None),
])
def test_how_many_he_named(words, name, count):
    assert chat_simple.count_said(words, name) == count


async def _pinot(db, question, *calls, history=()):
    client = Scripted(*(response(use("propose_log", {"items": [c]}), stop="tool_use")
                        for c in calls))
    reply = await chat.ask(db, list(history), question, client=client, estimate_later=True)
    return reply, client


async def test_three_glasses_are_three_portions(seeded):
    """Jesse, 25 December: "drie glazen pinot noir" was logged as 450 g, 1x."""
    db, _ = seeded
    reply, client = await _pinot(db, "drie glazen pinot noir", PINOT, {**PINOT, "pieces": 3})
    assert "by the glass" in instructions(client.sent[0])
    assert len(client.sent) == 2 and "pieces 3" in str(client.sent[1]["messages"][-1])
    item, = reply.proposal["items"]
    assert (item["grams"], item["pieces"], item["portion_g"]) == (450, 3, 150)
    # its values come in, and it is logged: 3x on Today
    chat_actions.fill_estimates(reply.proposal, [
        {**dict.fromkeys(NUTRIENT_KEYS, 0), "energy_kcal": 74}], "Balanced")
    item["choice"] = "once"
    chat_actions.apply(db, reply.proposal)
    entry = db.entries_for_day(reply.proposal["day"])[-1]
    assert portions.portions_of(entry["grams"], entry["serving_grams"]) == 3


async def test_the_count_is_asked_for_once_and_only_when_it_is_missing(seeded):
    db, _ = seeded
    reply, client = await _pinot(db, "drie glazen pinot noir", {**PINOT, "pieces": 3})
    assert len(client.sent) == 1 and reply.proposal["items"][0]["pieces"] == 3
    reply, client = await _pinot(db, "een glas pinot noir", {**PINOT, "grams": 150})
    assert len(client.sent) == 1 and reply.proposal
    # it sticks to its call: that card stands
    reply, client = await _pinot(db, "drie glazen pinot noir", PINOT, PINOT)
    assert len(client.sent) == 2 and "portion_g" not in reply.proposal["items"][0]


async def test_a_corrected_card_keeps_the_count_he_named_before(seeded):
    db, _ = seeded
    history = [{"role": "user", "content": "drie glazen pinot noir"},
               {"role": "assistant", "content": "3 glazen van 150 ml."}]
    bigger = {**PINOT, "grams": 600}
    reply, client = await _pinot(db, "De glazen waren 200 ml", bigger,
                                 {**bigger, "pieces": 3}, history=history)
    assert len(client.sent) == 2 and reply.proposal["items"][0]["portion_g"] == 200
    # the last time he names it counts: this is one more glass
    one = {**PINOT, "grams": 150, "again": True}
    _, client = await _pinot(db, "Nog een glas pinot noir", one, history=history)
    assert len(client.sent) == 1


LETTER = {"name": "Witte chocoladeletter", "grams": 120, "pieces": 0.6,
          "description": "60% van een witte chocoladeletter van 200 g",
          "per_100g": {"energy_kcal": 560, "protein_g": 6, "carbs_g": 58, "fat_g": 34}}


def test_a_share_of_a_whole_thing_makes_the_whole_its_portion(seeded):
    """60% of a chocolate letter of 200 g: 120 g, and one portion is the whole
    letter, so 0.6 portion; not 1 portion of 120 g (18 December)."""
    db, _ = seeded
    card = chat_actions.check(db, {"items": [LETTER]})["proposal"]
    item, = card["items"]
    assert (item["grams"], item["pieces"], item["portion_g"]) == (120, 0.6, 200)
    # Small / Normal / Large or a typed amount change what he had, not the letter
    item["grams"] = 84
    assert chat_actions.portion_of(item) == 200
    item["grams"], item["choice"] = 120, "once"
    chat_actions.apply(db, card)
    entry = db.entries_for_day(today_iso())[-1]
    food = db.get_food(entry["food_id"])
    assert entry["grams"] == 120 and food["serving_grams"] == 200
    assert portions.portions_of(entry["grams"], food["serving_grams"]) == 0.6
    # a whole that weighs more than anything he could have is not believed
    huge = chat_actions.check(db, {"items": [{**LETTER, "name": "Taart", "grams": 900,
                                               "pieces": 0.05}]})["proposal"]
    assert "portion_g" not in huge["items"][0]
    assert chat_actions.portion_of(huge["items"][0]) == 900


STENGELS = {"name": "Zoute stengels naturel", "brand": "AH", "grams": 10, "pieces": 5,
            "piece_g": 7.5, "values_from": "web",
            "source_url": "https://www.ah.nl/producten/product/wi165099/ah-zoute-stengels-naturel",
            "per_100g": {"energy_kcal": 494, "protein_g": 11, "carbs_g": 63, "fat_g": 21}}


def test_a_piece_its_page_weighs_sets_the_grams_and_the_portion(seeded):
    """Five zoute stengels with the link of AH's page ("Portiegrootte 7,5
    gram"): 37.5 g, and one stengel is the portion; the chat's own 10 g (2 g
    a piece) gives way (18 December)."""
    db, _ = seeded
    card = chat_actions.check(db, {"items": [STENGELS]})["proposal"]
    item, = card["items"]
    assert (item["grams"], item["pieces"], item["portion_g"]) == (37.5, 5, 7.5)
    assert (item["energy_kcal"], card["energy_kcal"]) == (185, 185)
    item["choice"] = "once"
    chat_actions.apply(db, card)
    entry = db.entries_for_day(today_iso())[-1]
    food = db.get_food(entry["food_id"])
    assert (entry["grams"], food["serving_grams"]) == (37.5, 7.5)
    assert portions.portions_of(entry["grams"], food["serving_grams"]) == 5
    # one of them; a share of a whole the label weighs
    one, = chat_actions.check(db, {"items": [{**STENGELS, "name": "Stengel",
                                              "pieces": 1}]})["proposal"]["items"]
    assert (one["grams"], one["portion_g"]) == (7.5, 7.5) and "pieces" not in one
    part, = chat_actions.check(db, {"items": [{**LETTER, "grams": 100, "piece_g": 200}]}
                               )["proposal"]["items"]
    assert (part["grams"], part["pieces"], part["portion_g"]) == (120, 0.6, 200)


DORITOS = {"name": "Chips - Doritos Sweet Chilli Pepper", "grams": 200, "whole_g": 272,
           "per_100g": {"energy_kcal": 477, "protein_g": 6.5, "carbs_g": 60, "fat_g": 23}}


def test_a_whole_package_he_names_is_the_portion(seeded):
    """"Log 200g. The entire bag contains 272g.": 200 g on the card, and the
    bag is the portion, also in the food form of Into my library; the card
    had 200 g as its portion (20 December)."""
    db, _ = seeded
    card = chat_actions.check(db, {"items": [DORITOS]})["proposal"]
    item, = card["items"]
    assert (item["grams"], item["portion_g"], item["energy_kcal"]) == (200, 272, 954)
    assert chat_actions.portion_of(item) == 272
    item["grams"] = 150                     # Small / Normal / Large: still the bag
    assert chat_actions.portion_of(item) == 272
    item["grams"], item["choice"] = 200, "once"
    chat_actions.apply(db, card)
    entry = db.entries_for_day(today_iso())[-1]
    food = db.get_food(entry["food_id"])
    assert (entry["grams"], food["serving_grams"]) == (200, 272)
    assert portions.portions_of(entry["grams"], food["serving_grams"]) == 0.74
    # two bags: one bag a portion; the whole bag: the bag
    two, = chat_actions.check(db, {"items": [{**DORITOS, "grams": 544}]}
                              )["proposal"]["items"]
    assert (two["pieces"], chat_actions.portion_of(two)) == (2, 272)
    bag, = chat_actions.check(db, {"items": [{**DORITOS, "grams": 272}]}
                              )["proposal"]["items"]
    assert chat_actions.portion_of(bag) == 272 and "pieces" not in bag
    # a count he named wins
    count, = chat_actions.check(db, {"items": [{**DORITOS, "pieces": 4}]}
                                )["proposal"]["items"]
    assert count["portion_g"] == 50


@pytest.mark.parametrize("odd", [0, "x", -272, 6000, None, 20000])
def test_without_a_believable_whole_all_he_had_is_the_portion(seeded, odd):
    db, _ = seeded
    item, = chat_actions.check(db, {"items": [{**DORITOS, "whole_g": odd}]}
                               )["proposal"]["items"]
    assert "portion_g" not in item and chat_actions.portion_of(item) == 200


@pytest.mark.parametrize("odd", [
    {"piece_g": 0}, {"piece_g": "x"}, {"piece_g": -7.5}, {"piece_g": 6000},
    {"pieces": None}, {"pieces": 0}, {"pieces": 500}])
def test_without_a_believable_piece_the_grams_stay_as_given(seeded, odd):
    db, _ = seeded
    item, = chat_actions.check(db, {"items": [{**STENGELS, **odd}]})["proposal"]["items"]
    assert item["grams"] == 10
    assert item.get("portion_g") in (None, 2)            # pieces 5 alone: 10 g / 5


def test_a_share_of_something_logged_once_before_counts_too(seeded):
    """The same thing as once before (same_as): its values come along, and a
    count or a share he names still sets its portion."""
    db, _ = seeded
    card = chat_actions.check(db, {"items": [{**LETTER, "pieces": None}]})["proposal"]
    card["items"][0]["choice"] = "once"
    chat_actions.apply(db, card)
    once_id = db.once_foods()[0]["id"]
    again = chat_actions.check(db, {"items": [{"same_as": once_id, "grams": 80,
                                               "pieces": 0.4}]})["proposal"]
    item, = again["items"]
    assert (item["values_from"], item["portion_g"]) == ("earlier", 200)
    plain = chat_actions.check(db, {"items": [{"same_as": once_id, "grams": 80}]}
                               )["proposal"]
    assert chat_actions.portion_of(plain["items"][0]) == 80


# --- something to remember ---------------------------------------------------------------------
LINE = "Met een bolletje bedoelt hij een wit pistoletje van 50 g."


async def test_a_line_to_remember_is_only_kept_on_his_tap(seeded):
    db, ids = seeded
    client = Scripted(response(
        use("propose_log", {"note": "Ik nam 50 g.", "items": [
            {"food_id": ids["chicken"], "grams": 50}]}),
        use("propose_remember", {"text": "  " + LINE + "  "}, "call_2"), stop="tool_use"))
    reply = await chat.ask(db, [], "Met een bolletje bedoel ik een pistoletje van 50 g",
                           client=client)
    assert reply.remember == LINE and reply.proposal and reply.text == "Ik nam 50 g."
    assert chat_actions.PROPOSE_REMEMBER in client.sent[0]["tools"]
    assert settings.about_me(db) == ""                        # nothing kept yet
    settings.set_about_me(db, "Ik speel padel.")
    assert settings.remember(db, LINE) and settings.remember(db, LINE)      # once
    assert settings.about_me(db) == "Ik speel padel.\n" + LINE
    assert "that is remembered already" in chat_actions.check_remember(
        {"text": LINE}, settings.about_me(db))["error"]
    assert "one short line" in chat_actions.check_remember({"text": "x" * 201})["error"]
    assert "error" in chat_actions.check_remember({"text": " "})
    settings.set_about_me(db, "x" * 990)
    assert settings.remember(db, LINE) is False and settings.about_me(db) == "x" * 990
    note = chat_actions.card_note({"remember": LINE, "remember_state": "saved"})
    assert note == f'[Card: remember "{LINE}", he keeps it]'


async def test_only_a_line_to_remember_asks_whether_to(seeded):
    db, _ = seeded
    client = Scripted(response(use("propose_remember", {"text": LINE}), stop="tool_use"))
    reply = await chat.ask(db, [], "Onthoud dat een bolletje een pistoletje is",
                           client=client)
    assert reply.text == "Zal ik dit onthouden voor volgende gesprekken?"


async def test_the_panel_shows_a_card_per_day_and_keeps_the_line(seeded, user, monkeypatch):
    db, ids = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    call = {"items": [{"food_id": ids["banana"], "grams": 120},
                      {"food_id": ids["chicken"], "grams": 150, "day": "yesterday"}]}
    monkeypatch.setattr(chat, "_client", lambda: Scripted(response(
        use("propose_log", call),
        use("propose_remember", {"text": LINE}, "call_2"), stop="tool_use")))
    before = len(db.entries_for_day(YESTERDAY))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Gisteren kip, en nu een banaan")
    user.find(marker="ask-send").click()
    await user.should_see(f"Add to {YESTERDAY}")
    await user.should_see("2 kaarten, één per dag (vandaag, gisteren)")
    await user.should_see("Remember this?")
    user.find(marker="ask-remember-yes").click()
    await user.should_see("Remembered: it is in About you (Settings → Assistant).")
    assert settings.about_me(db) == LINE
    assert len(db.entries_for_day(YESTERDAY)) == before      # the cards wrote nothing


# --- the line with a card says what the card says (18 December) --------------------------
# The model writes its line before the app knows where the values come from. Above a card
# the app estimated, it said the values came from Jumbo's page, with that page's numbers.
SAID = ("Ik nam het hele pak van 190 g. De waarden komen van de Jumbo-pagina van dit "
        "product (per 100 g: 390 kcal, eiwit 24 g, vet 32 g). Pas het gewicht aan als je "
        "minder at. Dit vervangt het MinusL-kaartje van hierboven.")
ESTIMATING = {"food_id": None, "name": "Jumbo Kaas Jong Belegen 48+", "grams": 190,
              "new": None, "kcal_per_100": 0, "energy_kcal": 0}
FROM_JUMBO = {**ESTIMATING, "values_from": "jumbo", "new": {"energy_kcal": 390},
              "kcal_per_100": 390, "energy_kcal": 741}
YOGHURT = {"food_id": 3, "name": "Yoghurt", "grams": 200, "kcal_per_100": 60,
           "energy_kcal": 120}


def card_of(*items) -> dict:
    return {"day": TODAY, "items": list(items),
            "energy_kcal": sum(i["energy_kcal"] for i in items)}


def test_a_page_the_values_did_not_come_from_is_taken_out_of_the_line():
    assert chat.note_as_the_card(SAID, [card_of(ESTIMATING)]) == (
        "Ik nam het hele pak van 190 g. Let op: de waarden op de kaart zijn een "
        "schatting. Pas het gewicht aan als je minder at. Dit vervangt het "
        "MinusL-kaartje van hierboven.")


def test_a_line_that_says_what_the_card_says_stays_as_it_is():
    assert chat.note_as_the_card(SAID, [card_of(FROM_JUMBO)]) == SAID
    said = "Ik nam een bakje van 200 g (120 kcal).\nKlopt dat?"
    assert chat.note_as_the_card(said, [card_of(YOGHURT)]) == said
    for said in ("Dit is de kaas van je link.",                  # which product, not values
                 "Ik nam de waarden van het etiket op je foto over.",
                 "Samen 1.200 kcal.", "Ruim 1,5 kcal per gram is veel."):
        card = card_of({**YOGHURT, "grams": 2000, "energy_kcal": 1200},
                       {**ESTIMATING, "values_from": "him", "new": {}})
        assert chat.note_as_the_card(said, [card]) == said, said


def test_an_energy_that_is_on_no_card_goes_and_the_rest_of_the_sentence_stays():
    card = card_of(YOGHURT)
    assert chat.note_as_the_card("Ik nam een bakje van 200 g (ongeveer 250 kcal). "
                                 "Zeg het als het meer was.", [card]) == (
        "Ik nam een bakje van 200 g. Zeg het als het meer was.")
    assert chat.note_as_the_card("Dat is 250 kcal. Zeg het als het meer was.",
                                 [card]) == "Zeg het als het meer was."
    # an estimate comes after the line: any energy of its own is the model's
    assert chat.note_as_the_card("Het hele pak, zo'n 700 kcal.", [card_of(ESTIMATING)]) == ""


def test_with_nothing_of_his_line_left_the_app_writes_its_own():
    assert chat.note_as_the_card("De waarden komen van het etiket: 390 kcal per 100 g.",
                                 [card_of(ESTIMATING)]) == ""


def test_in_english_and_for_a_new_food_too():
    said = "I took the whole pack. The values come from the product page."
    assert chat.note_as_the_card(said, [card_of(ESTIMATING)], nl=False) == (
        "I took the whole pack. Note: the values on the card are an estimate.")
    food = {"name": "Kaas", "is_estimate": 1, "energy_kcal": 357}
    assert chat.note_as_the_card("Klaar om op te slaan. Waarden van jumbo.com.", [],
                                 food) == ("Klaar om op te slaan. Let op: de waarden op "
                                           "de kaart zijn een schatting.")
    shop = {**food, "is_estimate": 0, "source": "jumbo", "energy_kcal": 390}
    assert chat.note_as_the_card("Waarden van jumbo.com: 390 kcal.", [], shop) == (
        "Waarden van jumbo.com: 390 kcal.")


async def test_the_answer_with_an_estimated_card_does_not_name_a_page(seeded):
    db, _ = seeded
    estimate = response(use("propose_log", {"items": [
        {"name": "Jumbo Kaas Jong Belegen 48+", "brand": "Jumbo", "grams": 190,
         "description": "jong belegen Goudse kaas 48+, plakken"}], "note": SAID}),
        stop="tool_use")
    # he named a shop, so it is told once to look on the web first; it says the same
    client = Scripted(estimate, estimate)
    reply = await chat.ask(db, [], "Ik heb een pak jong belegen kaas van de Jumbo op",
                           client=client, estimate_later=True)
    assert reply.proposal["estimating"]
    assert "Jumbo-pagina" not in reply.text and "390" not in reply.text
    assert reply.text.startswith("Ik nam het hele pak van 190 g. Let op: de waarden")


# --- how many times (25 December) ------------------------------------------------------------
KRANSJE = {"name": "Chocolade kransje", "grams": 8, "description": "small, dark chocolate",
           "per_100g": {"energy_kcal": 500, "protein_g": 5, "carbs_g": 60, "fat_g": 26}}


def test_three_of_the_one_on_the_photo_are_three_portions(seeded):
    """Jesse: a photo of one kransje, three eaten."""
    db, _ = seeded
    said = {k: v for k, v in KRANSJE.items() if k != "per_100g"}
    card = chat_actions.check(db, {"items": [said]})["proposal"]
    item, = card["items"]
    assert chat_actions.times_of(item) == 1
    chat_actions.set_times(item, 3)
    assert (item["grams"], chat_actions.times_of(item), chat_actions.portion_of(item)) == (24, 3, 8)
    assert "24 g (3 × 8 g)" in chat_actions.card_note({"proposal": card})
    chat_actions.fill_estimates(card, [chat_actions.check_food(
        db, {**KRANSJE, "estimate": True}, for_form=True)["proposal"]], "Balanced")
    item["choice"] = "once"
    chat_actions.apply(db, card)
    entry = db.entries_for_day(today_iso())[-1]
    serving = db.get_food(entry["food_id"])["serving_grams"]
    assert (entry["grams"], portions.portions_of(entry["grams"], serving)) == (24, 3)


def test_times_goes_by_the_amount_on_the_card():
    item = {"grams": 25, "times": 3}              # typed for all three together
    chat_actions.set_times(item, 4)
    assert item["grams"] == 33.3
    chat_actions.set_times(item, 3)
    assert item["grams"] == 25 and portions.portions_of(25, chat_actions.portion_of(item)) == 3
    chat_actions.set_times(item, 0)               # never less than one
    assert (item["times"], item["grams"]) == (1, 8.3)
    emptied = {"grams": 0, "base_one": 8}
    chat_actions.set_times(emptied, 2)
    assert emptied["grams"] == 16


def test_a_named_count_is_where_it_starts():
    glasses = {"grams": 450, "pieces": 3, "portion_g": 150}
    assert chat_actions.times_of(glasses) == 3
    chat_actions.set_times(glasses, 4)
    assert (glasses["grams"], chat_actions.portion_of(glasses)) == (600, 150)
    letter = {"grams": 120, "pieces": 0.6, "portion_g": 200}      # a share is one time
    assert chat_actions.times_of(letter) == 1 and chat_actions.times_of({"pieces": 2.5}) == 1
