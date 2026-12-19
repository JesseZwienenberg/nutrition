"""Simple messages in the chat, understood without AI (nutrition/chat_simple.py):
"nog banaan", "log 3 pannenkoeken gisteren". On the chat bench's made-up Dutch
library. What it does not understand completely must go to Claude (None)."""
from __future__ import annotations

import shutil
from datetime import date, timedelta

import pytest

from bench import cases as bench_cases
from bench import library, run
from nutrition import chat, chat_actions, chat_simple, settings
from nutrition import db as db_module
from nutrition.nutrients import NUTRIENT_KEYS
from tests.test_chat import Scripted, response, text, use
from tests.test_chat_photos import _attach
from tests.test_round_trips import counting

TODAY = date.today()


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


def add(db, name: str, portion: float = 100, label: str = "", brand: str = "", **more) -> int:
    return db.upsert_food({"name": name, "brand": brand, "serving_grams": portion,
                           "serving_label": label, **dict.fromkeys(NUTRIENT_KEYS, 1.0), **more})


@pytest.fixture()
def shelf(db):
    """The bench library with pancakes: ``(db, ids)``."""
    ids = library.build(db)
    ids["pannenkoek"] = add(db, "Pannenkoek", 80, "stuk")
    return db, ids


def card(db, words: str, messages=(), path: str = "/") -> tuple | None:
    """``(days ago, {food id: grams})`` of the card, or None for Claude."""
    reply = chat_simple.answer(db, words, messages, path)
    if reply is None:
        return None
    assert reply.without_ai and not reply.error and reply.cost == 0 and reply.text
    proposal = reply.proposal
    assert not proposal["planned"]
    return ((TODAY - date.fromisoformat(proposal["day"])).days,
            {i["food_id"]: i["grams"] for i in proposal["items"]})


# --- what it understands -----------------------------------------------------------------
@pytest.mark.parametrize("words, days, foods", [
    # his own examples
    ("nog banaan", 0, {"banaan": 120}),
    ("log 3 pannenkoeken gisteren", 1, {"pannenkoek": 240}),
    # how much
    ("Banaan", 0, {"banaan": 120}),
    ("Ik heb nog een banaan gegeten.", 0, {"banaan": 120}),
    ("een halve banaan", 0, {"banaan": 60}),
    ("½ banaan", 0, {"banaan": 60}),
    ("1/2 banaan", 0, {"banaan": 60}),
    ("2,5 banaan", 0, {"banaan": 300}),
    ("anderhalve pannenkoek", 0, {"pannenkoek": 120}),
    ("2x banaan", 0, {"banaan": 240}),
    ("banaan x2", 0, {"banaan": 240}),
    ("nog een keer banaan", 0, {"banaan": 120}),
    ("2 porties havermout", 0, {"havermout": 80}),
    ("150g havermout", 0, {"havermout": 150}),
    ("havermout 50 gram eergisteren", 2, {"havermout": 50}),
    ("een zalmfilet van 150 gram", 0, {"zalm": 150}),
    ("een ons jong belegen kaas", 0, {"kaas": 100}),
    ("0,5 liter halfvolle melk", 0, {"melk": 500}),
    ("twee glazen halfvolle melk", 0, {"melk": 500}),
    ("melk 2 glazen", 0, {"melk": 500}),
    ("kopje koffie zwart", 0, {"koffie": 150}),
    ("2 sneetjes volkoren brood", 0, {"brood_volkoren": 70}),
    ("2 plakken kaas", 0, {"kaas": 40}),
    # what it is called
    ("2 gekookte eieren", 0, {"ei": 110}),
    ("eitje", 0, {"ei": 55}),
    ("kapsalon gegeten", 0, {"kapsalon": 500}),
    ("pinda kaas", 0, {"pindakaas": 15}),
    ("proteineshake", 0, {"whey": 30}),
    ("schaaltje magere kwark", 0, {"kwark_mager": 250}),
    ("wit brood", 0, {"brood_wit": 35}),
    ("pizza margherita van Dr. Oetker", 0, {"pizza": 330}),
    ("blikje cola zero gedronken", 0, {"cola": 330}),
    ("glas melk", 0, {"melk": 250}),            # the one "Halfvolle melk"
    ("yoghurt", 0, {"yoghurt": 150}),           # the one "Griekse yoghurt 10%"
    ("havermoutpap", 0, {"pap": 410}),          # a meal of his
    # more than one thing
    ("banaan, 2 appels en 3 pannenkoeken", 0,
     {"banaan": 120, "appel": 300, "pannenkoek": 240}),
    ("O ja, en ook nog een stroopwafel", 0, {"stroopwafel": 30}),
    ("2 bananen en nog een banaan", 0, {"banaan": 360}),
    ("gisteren een banaan en een appel", 1, {"banaan": 120, "appel": 150}),
    ("een banaan en een appel gisteren", 1, {"banaan": 120, "appel": 150}),
    # which day
    ("gisteravond een stroopwafel", 1, {"stroopwafel": 30}),
    ("gisteren morgen een banaan", 1, {"banaan": 120}),
    ("voor gisteren: 2 bananen", 1, {"banaan": 240}),
    ("I had two stroopwafels yesterday", 1, {"stroopwafel": 60}),
])
def test_a_simple_message_is_a_card(shelf, words, days, foods):
    db, ids = shelf
    assert card(db, words) == (days, {ids[k]: grams for k, grams in foods.items()})


@pytest.mark.parametrize("words", [
    "", "nog een", "nog 2", "voeg toe", "gisteren", "🍌",
    # not in his library, or only something like it
    "broodje kroket", "banaan en een broodje kroket", "klein bolletje", "pizza", "wrap", "cola",
    "kip", "salade", "chocolade",
    # two foods that could both be meant
    "kipfilet", "150 g kipfilet",
    # an amount that his library does not know
    "een brood", "half brood", "2 pindakaas", "een stuk pizza margherita", "fles melk",
    "pannenkoeken", "een paar bananen", "wat havermout", "0 bananen", "150 banaan",
    "2 bananen van 150 g", "een grote banaan",
    # bread as well, not just what is on it
    "2 boterhammen pindakaas", "boterham met pindakaas",
    # a question, or something else to do
    "Banaan?", "heb ik gisteren een banaan gegeten", "hoeveel banaan heb ik gegeten",
    "nog geen banaan gegeten", "haal de banaan eruit",
    "de banaan van gisteren was 100 gram", "3 pannenkoeken van gisteren",
    "een banaan of een appel", "ik heb zin in een banaan", "doe maar een halve banaan",
    "als één product: banaan en appel", "voeg banaan toe aan mijn bibliotheek",
    # more days than one, or a day to come
    "gisteren een appel en vandaag een banaan", "een banaan en gisteren een appel",
    "een appel gisteren en een banaan", "morgen een banaan", "straks een banaan",
    "3 pannenkoeken met stroop", "banaan " * 31,
])
def test_anything_else_is_for_claude(shelf, words):
    db, _ = shelf
    assert chat_simple.answer(db, words) is None


def test_the_line_with_the_card_is_in_his_language(shelf):
    db, _ = shelf
    assert chat_simple.answer(db, "nog banaan").text == (
        "Kaart voor vandaag: 1 regel, 107 kcal. Nog niet gelogd: pas aan wat niet klopt "
        "en tik op Add.")
    assert chat_simple.answer(db, "I had two stroopwafels").text.startswith(
        "Card for today: 1 line, 274 kcal.")


def test_it_only_reads_and_asks_the_database_little(shelf):
    db, ids = shelf
    before = db.entries_for_day(ago(0), include_planned=True)
    with counting() as seen:
        assert card(db, "2 sneetjes brood, een banaan, een appel en 3 pannenkoeken")
    assert seen["statements"] <= 4
    with counting() as seen:
        assert chat_simple.answer(db, "Hoeveel eiwit heb ik vandaag gegeten?") is None
    assert seen["statements"] == 0                  # a question costs nothing extra
    assert db.entries_for_day(ago(0), include_planned=True) == before


# --- which day -----------------------------------------------------------------------------
def test_without_a_day_it_is_for_the_day_he_looks_at_and_otherwise_today(shelf):
    db, ids = shelf
    there = f"/today/{ago(5)}"
    banana = {ids["banaan"]: 120}
    assert card(db, "nog een banaan", path=there) == (5, banana)
    assert card(db, "zet op deze dag ook een banaan", path=there) == (5, banana)
    assert card(db, "nog een banaan", path="/today") == (0, banana)
    assert card(db, "nog een banaan", path=f"/food/{ids['appel']}") == (0, banana)
    # what he says about the day counts from today, whatever page it is
    for words, days in (("vandaag een banaan", 0), ("net een banaan gegeten", 0),
                        ("gisteren een banaan", 1)):
        assert card(db, words, path=there) == (days, banana)
    # a day to come, or the planner: planned or eaten? "Deze dag" is no day elsewhere
    assert card(db, "een banaan", path=f"/today/{ago(-2)}") is None
    assert card(db, "een banaan", path="/plan") is None
    assert card(db, "een banaan op deze dag", path="/library") is None


def test_a_weekday_is_the_last_one_before_today(shelf):
    db, ids = shelf
    names = "maandag dinsdag woensdag donderdag vrijdag zaterdag zondag".split()
    for back in range(1, 7):
        name = names[(TODAY - timedelta(days=back)).weekday()]
        assert card(db, f"{name} 2 bananen") == (back, {ids["banaan"]: 240})
        assert card(db, f"{name} eet ik een banaan") is None            # a plan
    assert card(db, f"{names[TODAY.weekday()]} een banaan") is None     # today, or last week?


def test_tonight_is_only_today_once_it_is_evening(shelf, monkeypatch):
    db, ids = shelf
    assert card(db, "vanavond een banaan") is None              # at 12:00 it is a plan
    monkeypatch.setattr(db_module, "_clock", lambda: "19:30")
    assert card(db, "vanavond een banaan") == (0, {ids["banaan"]: 120})


# --- a plan ---------------------------------------------------------------------------------
def plan(db, words: str, messages=(), path: str = "/") -> tuple | None:
    """``(days ago, {food id: grams})`` of a card of planned foods, or None."""
    reply = chat_simple.answer(db, words, messages, path)
    if reply is None:
        return None
    assert reply.without_ai and reply.cost == 0 and reply.proposal["planned"], words
    return ((TODAY - date.fromisoformat(reply.proposal["day"])).days,
            {i["food_id"]: i["grams"] for i in reply.proposal["items"]})


@pytest.mark.parametrize("words, foods", [
    ("plan een banaan", {"banaan": 120}),
    ("Plan 3 pannenkoeken.", {"pannenkoek": 240}),
    ("plan 2 sneetjes volkoren brood in", {"brood_volkoren": 70}),
    ("2 bananen inplannen", {"banaan": 240}),
    ("een banaan en een appel plannen", {"banaan": 120, "appel": 150}),
    ("ik heb een stroopwafel gepland", {"stroopwafel": 30}),
    ("plan voor vanavond een stroopwafel", {"stroopwafel": 30}),     # at noon
    ("plan vandaag nog een banaan", {"banaan": 120}),
    ("plan two stroopwafels for tonight", {"stroopwafel": 60}),
])
def test_a_plan_is_a_card_of_planned_foods(shelf, words, foods):
    db, ids = shelf
    assert plan(db, words) == (0, {ids[k]: grams for k, grams in foods.items()})


@pytest.mark.parametrize("words, days, foods", [
    ("plan morgen een banaan", 1, {"banaan": 120}),
    ("Plan voor morgen 2 sneetjes volkoren brood.", 1, {"brood_volkoren": 70}),
    ("plan 3 pannenkoeken voor morgenavond", 1, {"pannenkoek": 240}),
    ("plan morgen avond een stroopwafel", 1, {"stroopwafel": 30}),
    ("overmorgen een banaan inplannen", 2, {"banaan": 120}),
    ("plan two stroopwafels for tomorrow", 1, {"stroopwafel": 60}),
])
def test_a_plan_may_be_for_a_day_to_come(shelf, words, days, foods):
    """His "Ja" of 18 December to morgen, overmorgen and weekdays."""
    db, ids = shelf
    assert plan(db, words) == (-days, {ids[k]: grams for k, grams in foods.items()})
    # what he says counts from today, whatever day he looks at
    assert plan(db, words, path=f"/today/{ago(4)}") == (
        -days, {ids[k]: grams for k, grams in foods.items()})


def test_a_weekday_to_plan_is_the_coming_one(shelf):
    db, ids = shelf
    names = "maandag dinsdag woensdag donderdag vrijdag zaterdag zondag".split()
    for ahead in range(1, 7):
        name = names[(TODAY + timedelta(days=ahead)).weekday()]
        assert plan(db, f"plan {name} 2 bananen") == (-ahead, {ids["banaan"]: 240})
        assert plan(db, f"plan voor {name} avond een banaan") == (-ahead, {ids["banaan"]: 120})
        assert card(db, f"{name} 2 bananen") == (7 - ahead, {ids["banaan"]: 240})  # eaten
    assert plan(db, f"plan {names[TODAY.weekday()]} een banaan") is None    # today, or next week?


def test_the_plan_of_his_screenshot(db):
    """18 December: "Plan 4 kaiserbroodjes." went to Claude, for the same card."""
    db.db.execute("DELETE FROM foods")
    rolls = add(db, "Kaiserbroodje", 50, energy_kcal=253)
    reply = chat_simple.answer(db, "Plan 4 kaiserbroodjes.")
    assert plan(db, "Plan 4 kaiserbroodjes.") == (0, {rolls: 200})
    assert reply.text == ("Plan voor vandaag: 1 regel, 506 kcal. Nog niet gelogd: pas aan "
                          "wat niet klopt en tik op Add.")


def test_a_plan_is_for_the_day_he_looks_at_when_that_has_not_gone_by(shelf):
    db, ids = shelf
    banana = {ids["banaan"]: 120}
    assert plan(db, "plan een banaan", path=f"/today/{ago(-2)}") == (-2, banana)
    assert plan(db, "plan op deze dag een banaan", path=f"/today/{ago(-2)}") == (-2, banana)
    assert plan(db, "plan een banaan", path="/plan") == (0, banana)
    assert plan(db, "plan een banaan", path=f"/plan/{ago(-1)}") == (-1, banana)
    # without "plan" a day to come stays Claude's, and so does Plan a day
    assert card(db, "een banaan", path=f"/today/{ago(-2)}") is None
    assert card(db, "log een banaan", path="/plan") is None
    # a day that has gone by is no day to plan
    assert plan(db, "plan een banaan", path=f"/today/{ago(3)}") is None
    assert plan(db, "plan gisteren een banaan") is None


@pytest.mark.parametrize("words", [
    "plan", "plan mijn dag", "plan morgen", "plan de rest van mijn dag",
    "plan een gezonde lunch", "plan iets met banaan", "plan morgen voor me",
    "plan morgen een banaan en vandaag een appel", "plan vandaag morgen een banaan",
    "plan een banaan of een appel", "kun je een banaan plannen",
    # planned and eaten at once
    "plan een banaan, gegeten", "een banaan gepland en opgegeten",
    "plan een banaan en log een appel", "plan net een banaan",
])
def test_a_plan_it_does_not_understand_is_for_claude(shelf, words):
    db, _ = shelf
    assert chat_simple.answer(db, words) is None


def test_a_plan_joins_an_open_plan_and_not_a_card_to_log(shelf):
    db, ids = shelf
    planned = chat_actions.check(db, {"planned": True, "items": [
        {"food_id": ids["banaan"], "grams": 120}]})["proposal"]
    waiting = [answered("Plan.", proposal=planned)]
    assert plan(db, "plan nog een banaan", waiting) == (0, {ids["banaan"]: 240})
    assert plan(db, "plan ook een appel", waiting) == (
        0, {ids["banaan"]: 120, ids["appel"]: 150})
    assert chat_simple.answer(db, "nog een appel", waiting) is None   # planned, or eaten?
    logged = chat_actions.check(db, {"items": [
        {"food_id": ids["banaan"], "grams": 120}]})["proposal"]
    assert plan(db, "plan een appel", [answered("Kaart.", proposal=logged)]) is None


# --- which food -----------------------------------------------------------------------------
def test_a_product_gives_the_variation_he_had_last(shelf):
    db, ids = shelf
    reply = chat_simple.answer(db, "2 sneetjes brood")
    assert [i["food_id"] for i in reply.proposal["items"]] == [ids["brood_volkoren"]]
    assert reply.text.endswith("Van Brood nam ik Volkoren, die had je het laatst.")
    db.add_entry(ago(1), ids["brood_wit"], 35)
    assert card(db, "2 sneetjes brood") == (0, {ids["brood_wit"]: 70})
    # none of them lately: Claude may ask which
    assert card(db, "biertje") is None
    db.add_entry(ago(3), ids["bier_weizen"], 300)
    assert card(db, "nog een biertje") == (0, {ids["bier_weizen"]: 300})
    assert card(db, "bier hertog jan") == (0, {ids["bier_hertog"]: 300})    # he says which
    assert card(db, "bier heineken") is None                     # his library has the 0.0
    assert card(db, "2 heineken 0.0") == (0, {ids["bier_00"]: 660})
    assert "nam ik" not in chat_simple.answer(db, "bier hertog jan").text


def test_one_word_of_a_name_is_not_enough_for_another_thing(db):
    db.db.execute("DELETE FROM foods")
    add(db, "Optimel drinkyoghurt aardbei", brand="Optimel")
    add(db, "Cup-a-Soup tomaat", brand="Unox")
    add(db, "Milka melk", brand="Milka")
    db.create_product("Smoothie", add(db, "Banaan", 250, "flesje"))
    add(db, "Broodje kaas tomaat")
    for words in ("aardbeien", "tomaat", "melk", "broodje kaas", "brood"):
        assert card(db, words) is None, words
    assert card(db, "smoothie banaan") is not None
    berries = add(db, "AH Aardbeien", 150, brand="AH")           # the shop may be left out
    assert card(db, "aardbeien") == (0, {berries: 150})


def test_a_word_for_its_kind_may_be_left_out_in_english_too(db):
    """18 December: "plan twee kiwi's" went to Claude for his "Kiwi Green"."""
    db.db.execute("DELETE FROM foods")
    kiwi = add(db, "Kiwi Green", 75, brand="Zespri")
    milk = add(db, "Semi skimmed milk", 250, "glas")
    yoghurt = add(db, "Greek yoghurt", 150)
    reply = chat_simple.answer(db, "plan twee kiwi's")
    assert reply.proposal["planned"] and [(i["food_id"], i["grams"]) for i in
                                          reply.proposal["items"]] == [(kiwi, 150)]
    assert card(db, "nog een kiwi") == (0, {kiwi: 75})
    assert card(db, "glas milk en yoghurt") == (0, {milk: 250, yoghurt: 150})
    # another thing, not another kind
    for name, words in (("Dried apricots", "apricots"), ("Smoked salmon", "salmon"),
                        ("Cola light", "cola"), ("Kiwi smoothie", "smoothie")):
        add(db, name)
        assert card(db, words) is None, words
    # two kinds of it: which one?
    add(db, "Kiwi Gold", 85, brand="Zespri")
    assert card(db, "kiwi") is None
    assert card(db, "kiwi green") == (0, {kiwi: 75})


def test_a_variation_by_its_own_name_when_nothing_else_goes_by_it(db):
    """19 December: "plan Snickers" went to Claude for his "Candybar - Snickers".
    His word on it: with a small letter too, and "paprika" is the product
    paprika before any variation called paprika."""
    db.db.execute("DELETE FROM foods")
    snickers = add(db, "Snickers", 50)
    candybar = db.create_product("Candybar", snickers)
    twix = add(db, "Twix", 50)
    db.db.execute("UPDATE foods SET group_id = ? WHERE id = ?", (candybar, twix))
    smoothie = add(db, "Banaan", 250, "flesje")
    db.create_product("Smoothie", smoothie)
    assert plan(db, "plan Snickers") == (0, {snickers: 50})
    assert plan(db, "plan snickers") == (0, {snickers: 50})
    assert card(db, "Snickers") == (0, {snickers: 50})
    assert card(db, "gisteren 2 snickers en een twix") == (1, {snickers: 100, twix: 50})
    assert card(db, "nog een banaan") == (0, {smoothie: 250})       # nothing else is
    # a food, a product or a kind of it by that word comes first
    banana = add(db, "Banaan", 120, "stuk")
    assert card(db, "nog een banaan") == (0, {banana: 120})
    chips = add(db, "Paprika", 25)
    db.create_product("Chips", chips)
    assert card(db, "paprika") == (0, {chips: 25})
    red = add(db, "Rode paprika", 150)
    assert card(db, "paprika") == (0, {red: 150})
    pepper = add(db, "Geel", 150)
    db.create_product("Paprika", pepper)
    assert card(db, "paprika") == (0, {pepper: 150})
    kaas = add(db, "Jong belegen", 20)
    db.create_product("Kaas", kaas)
    db.create_product("Broodje", add(db, "Kaas", 120))
    assert card(db, "nog een kaas") == (0, {kaas: 20})
    # a word that only says which kind names nothing by itself
    for kind in ("Naturel", "30+"):
        db.create_product("Chips" if kind == "Naturel" else "Kaas 2", add(db, kind, 25))
    assert card(db, "naturel") is None and card(db, "30+") is None
    # another food with the word, or a second variation by that name: which one?
    add(db, "Snickers ijs", 60)
    assert card(db, "nog een snickers") is None
    db.create_product("Reep", add(db, "Twix", 25))
    assert card(db, "twix") is None


def test_every_food_goes_by_its_own_name_and_by_no_other(shelf):
    """Whatever he types of a name: that food, or Claude. Never another one."""
    db, _ = shelf
    foods = db.foods(include_variations=True)
    for food in foods:
        name = db_module.variation_label(food)
        assert card(db, name) == (0, {food["id"]: food["serving_grams"]}), name
        assert card(db, f"gisteren 150 g {name}") == (1, {food["id"]: 150}), name
        words = name.replace("(", " ").replace(")", " ").split()
        for part in {*words, *(" ".join(words[:n]) for n in range(2, len(words)))}:
            got = card(db, part)
            holds = [f["id"] for f in foods if part.casefold() in
                     f'{db_module.variation_label(f)} {f["brand"]}'.casefold()
                     or food["id"] == f["id"]]
            assert got is None or set(got[1]) <= set(holds), (part, got)


@pytest.mark.parametrize("name, product, words", [
    ("Liga Evergreen Krenten biscuits", "", "liga evergreen krentenbiscuit"),
    ("Liga Evergreen Krenten biscuits", "", "liga evergreen krentenbiscuits"),
    ("Liga Evergreen Krenten biscuits", "", "evergreen krenten biscuits"),     # its brand unsaid
    ("Optimel Drinkyoghurt framboos", "", "optimel drink yoghurt framboos"),
    ("Pindakaas", "", "pinda kaas"),
    ("Appel sap", "", "appelsap"),
    ("Volkoren", "Brood", "volkorenbrood"),
])
def test_a_name_may_be_written_together_or_apart(db, name, product, words):
    db.db.execute("DELETE FROM foods")
    food = add(db, name, 38, brand="Liga" if "Liga" in name else "")
    if product:
        db.create_product(product, food)
    assert card(db, words) == (0, {food: 38})
    assert card(db, f"gisteren 50 g {words}") == (1, {food: 50})


def test_a_word_made_of_two_is_not_the_two_the_other_way_round(db):
    db.db.execute("DELETE FROM foods")
    add(db, "Broodje kaas")
    add(db, "Liga Evergreen Krenten biscuits", brand="Liga")
    assert card(db, "krentenbiscuit") is None                   # only a part of the name
    assert card(db, "liga evergreen biscuitkrenten") is None
    assert card(db, "kaasbroodje") is None                      # that is puff pastry
    db.create_product("Broodje", add(db, "Kaas"))
    assert card(db, "kaasbroodje") is None


def test_the_plain_one_comes_before_the_special_one(db):
    db.db.execute("DELETE FROM foods")
    deli = add(db, "Kipfilet (vleeswaren)", 15, "plak")
    assert card(db, "kipfilet") == (0, {deli: 15})
    plain = add(db, "Kipfilet", 150, "stuk")
    assert card(db, "kipfilet") == (0, {plain: 150})
    add(db, "Kipfilet", 100)                                     # twice the same name
    assert card(db, "kipfilet") is None
    zero, ten = add(db, "Griekse yoghurt 0%"), add(db, "Griekse yoghurt 10%")
    assert card(db, "yoghurt") is None and card(db, "griekse yoghurt") is None
    assert card(db, "griekse yoghurt 10%") == (0, {ten: 100}) and zero
    db.archive_food(zero)
    assert card(db, "griekse yoghurt") == (0, {ten: 100})


def test_a_name_may_hold_a_number_or_join_two_things(db):
    db.db.execute("DELETE FROM foods")
    dip = add(db, "Dip en smeer", 30)
    pizza = add(db, "Pizza 4 kazen", 350, "pizza")
    zero = add(db, "Heineken 0.0", 330, "flesje", brand="Heineken")
    sweets = add(db, "M&M's", 45, "zakje")
    breakfast = add(db, "Mijn ontbijt", 400, "portion")
    assert card(db, "mijn ontbijt") == (0, {breakfast: 400})
    assert card(db, "dip en smeer en 2 heineken 0.0") == (0, {dip: 30, zero: 660})
    assert card(db, "pizza 4 kazen") == (0, {pizza: 350})
    assert card(db, "2 pizza's 4 kazen") == (0, {pizza: 700})
    assert card(db, "zakje M&M's") == (0, {sweets: 45})
    assert card(db, "heineken") is None                          # that is another beer


@pytest.mark.parametrize("name, portion, label, words, grams", [
    ("Pannenkoek", 80, "", "3 pannenkoeken", 240),          # no name for a portion: each is one
    ("Pannenkoek", 80, "80 g", "3 pannenkoeken", 240),
    ("Pannenkoek", 80, "portie", "3 pannenkoeken", 240),
    ("Pannenkoeken", 80, "per stuk", "3 pannenkoeken", 240),
    ("Pannenkoeken", 80, "grote pannenkoek", "3 pannenkoeken", 240),
    ("AH Pannenkoeken naturel", 100, "", "3 pannenkoeken", 300),
    ("Pannenkoeken", 240, "3 stuks (bord)", "2 pannenkoeken", 160),     # a portion is three
    ("Pannenkoeken", 240, "3 stuks (bord)", "pannenkoeken", 240),
    ("Pannenkoeken", 240, "portion", "3 pannenkoeken", None),           # a portion is some
    ("Pannenkoeken", 240, "portion", "3 porties pannenkoeken", 720),
    ("Aardbeien", 150, "bakje", "5 aardbeien", None),                   # not five of these
    ("Aardbeien", 150, "", "5 aardbeien", None),
    ("Aardbeien", 150, "bakje", "2 bakjes aardbeien", 300),
    ("Aardbeien", 150, "bakje", "bakje aardbeien", 150),
    ("Aardbeien", 150, "bakje", "bakjes aardbeien", None),              # how many?
    ("Aardbeien", 150, "bakje", "bak aardbeien", None),                 # another size
    ("Kwark", 250, "schaaltje", "2 kwark", 500),
    ("Cola", 330, "blikje 330 ml", "2 cola's", 660),
    ("Komkommer", 100, "stuk van 10 cm", "een komkommer", None),
    ("Tarwebrood", 35, "snee brood", "een tarwebrood", None),
    ("Tarwebrood", 35, "snee", "2 sneetjes tarwebrood", 70),
])
def test_what_he_counts_must_be_what_his_portion_is(db, name, portion, label, words, grams):
    db.db.execute("DELETE FROM foods")
    food = add(db, name, portion, label)
    assert card(db, words) == (None if grams is None else (0, {food: grams}))


@pytest.mark.parametrize("name, words, grams, said", [
    ("Krenten biscuits", "2 krenten biscuits", 76,
     "Van Krenten biscuits nam ik 2 porties van 38 g."),
    ("Krenten biscuits", "anderhalve krentenbiscuit", 57,
     "Van Krenten biscuits nam ik 1,5 portie van 38 g."),
    ("Krenten biscuits", "I had one krenten biscuit", 38,
     "For Krenten biscuits I took 1 portion of 38 g."),
    ("Krenten biscuits", "krenten biscuits", 38, ""),             # nothing counted
    ("Krenten biscuits", "40 g krenten biscuits", 40, ""),
    ("Krenten biscuits", "2 porties krenten biscuits", 76, ""),
    ("Heineken", "een heineken", 38, ""),                         # one is one
    ("Krentenbol", "2 krentenbollen", 76, ""),
])
def test_a_count_of_portions_without_a_name_says_how_big_they_are(
        db, name, words, grams, said):
    """38 g is two of these biscuits, but his library does not say so."""
    db.db.execute("DELETE FROM foods")
    food = add(db, name, 38)
    reply = chat_simple.answer(db, words)
    assert [i["grams"] for i in reply.proposal["items"]] == [grams]
    assert reply.text.endswith(said or "tik op Add.")
    if said:                                                     # now it does
        db.upsert_food({**db.get_food(food), "serving_label": "2 biscuits"}, food)
        reply = chat_simple.answer(db, words)
        assert [i["grams"] for i in reply.proposal["items"]] == [grams / 2]
        assert said not in reply.text


# --- in a conversation -----------------------------------------------------------------------
def said(words: str) -> dict:
    return {"role": "user", "text": words}


def answered(words: str, **more) -> dict:
    return {"role": "assistant", "text": words, "error": False, **more}


def test_what_may_be_a_reply_to_a_question_is_for_claude(shelf):
    db, ids = shelf
    asked = [said("500 g kwark gisteren"), answered("Welke kwark was dat?")]
    failed = [said("magere kwark"), {**answered("No network."), "error": True}]
    assert card(db, "magere kwark", asked) is None
    assert card(db, "magere kwark", asked + failed) is None
    told = [said("hoeveel eiwit?"), answered("80 g.")]
    assert card(db, "magere kwark", told) == (0, {ids["kwark_mager"]: 250})
    assert card(db, "magere kwark", asked + told) is not None


def test_what_he_told_the_chat_to_remember_goes_before_the_name(shelf):
    """"Met brood bedoel ik …" is kept in About you, which only Claude reads."""
    db, ids = shelf
    settings.set_about_me(db, "Ik ontbijt met havermout en een banaan.\n"
                              "Met brood bedoelt hij 2 sneetjes wit brood.\n"
                              "Met zalm filet bedoel ik 2 stuks.")
    assert card(db, "brood") is None and card(db, "banaan en brood") is None
    assert card(db, "zalm filet") is None                       # "Zalmfilet"
    assert card(db, "banaan") == (0, {ids["banaan"]: 120})


def test_what_he_names_next_joins_the_card_that_is_still_open(shelf):
    db, ids = shelf
    first = chat_simple.answer(db, "2 bananen").proposal
    first["items"][0]["grams"] = 200                             # changed on the card
    waiting = [said("2 bananen"), answered("Kaart.", proposal=first)]
    both = {ids["banaan"]: 200, ids["appel"]: 150}
    assert card(db, "en een appel", waiting) == (0, both)
    # the same food or another kind of it may be a correction; another day is not clear
    assert card(db, "1 banaan", waiting) is None
    assert card(db, "gisteren een appel", waiting) is None
    bread = [answered("Kaart.", proposal=chat_simple.answer(db, "wit brood").proposal)]
    assert card(db, "volkoren brood", bread) is None
    # a card that is added, cancelled or replaced is done with
    for state in ("added", "cancelled", "replaced"):
        done = [said("2 bananen"), answered("Kaart.", proposal=first, proposal_state=state)]
        assert card(db, "nog een banaan", done) == (0, {ids["banaan"]: 120})


def test_the_same_food_again_brings_back_the_card_that_is_still_open(db):
    """His words of 16 December. Claude had made the card, he had put the new
    food into his library from there and not tapped Add yet. Then "Log liga
    evergreen krenten biscuits" went to Claude, for the same card again."""
    db.db.execute("DELETE FROM foods")
    liga = add(db, "Liga Evergreen Krenten biscuits", 38, brand="Liga")
    proposal = chat_actions.check(db, {"items": [{"food_id": liga, "grams": 38}]})["proposal"]
    waiting = [said("voeg toe Liga Evergreen krentenbiscuit van de Jumbo"),
               answered("Ik heb 38 g genomen, dus twee biscuits.", proposal=proposal)]
    words = "Log liga evergreen krenten biscuits"
    assert card(db, words, waiting) == (0, {liga: 38})
    assert "Nog niet gelogd" in chat_simple.answer(db, words, waiting).text
    proposal["items"][0]["grams"] = 19                           # he had changed the amount
    assert card(db, words, waiting) == (0, {liga: 19})
    # 38 g is two of them, which only Claude knows: it said so
    assert card(db, "2 liga evergreen krenten biscuits", waiting) is None


@pytest.mark.parametrize("words, on_card, grams", [
    ("banaan", 120, 120),
    ("voeg een banaan toe", 120, 120),
    ("nog banaan", 120, 240),                    # on top of it
    ("nog een banaan", 200, 320),
    ("en een banaan", 120, 240),
    ("ook 2 bananen", 120, 360),
    ("2 bananen", 120, 240),                     # so it is two
    ("een halve banaan", 120, 60),
    ("150 g banaan", 120, 150),
    ("een banaan", 240, None),                   # one more, or one instead of two?
    ("log nogmaals een banaan", 120, None),      # one more, or that one once more?
    ("een stroopwafel en nog een banaan", 120, None),
])
def test_the_amount_of_a_food_that_is_on_the_card(shelf, words, on_card, grams):
    db, ids = shelf
    proposal = chat_actions.check(db, {"items": [
        {"food_id": ids["banaan"], "grams": on_card},
        {"food_id": ids["appel"], "grams": 150}]})["proposal"]
    waiting = [answered("Kaart.", proposal=proposal)]
    both = {ids["banaan"]: grams, ids["appel"]: 150}
    assert card(db, words, waiting) == (None if grams is None else (0, both))
    if grams and " en " not in words:                            # and something new with it
        assert card(db, f"{words} en een stroopwafel", waiting) == (
            0, {**both, ids["stroopwafel"]: 30})


def test_another_variation_is_more_only_when_he_says_so(shelf):
    db, ids = shelf
    white = chat_actions.check(db, {"items": [
        {"food_id": ids["brood_wit"], "grams": 35}]})["proposal"]
    waiting = [answered("Kaart.", proposal=white)]
    assert card(db, "volkoren brood", waiting) is None           # instead of the white?
    assert card(db, "nog een sneetje volkoren brood", waiting) == (
        0, {ids["brood_wit"]: 35, ids["brood_volkoren"]: 35})
    # "brood" is the one on the card, not the one he had last
    reply = chat_simple.answer(db, "nog 2 sneetjes brood", waiting)
    assert [(i["food_id"], i["grams"]) for i in reply.proposal["items"]] == [
        (ids["brood_wit"], 105)]
    assert "het laatst" not in reply.text
    waiting = [answered("Kaart.", proposal=chat_simple.answer(
        db, "nog een sneetje volkoren brood", waiting).proposal)]
    assert card(db, "2 sneetjes brood", waiting) is None         # the white or the brown?
    assert card(db, "2 sneetjes wit brood", waiting) == (
        0, {ids["brood_wit"]: 70, ids["brood_volkoren"]: 35})


def test_a_card_with_more_to_it_is_not_added_to(shelf):
    db, ids = shelf
    plain = {"items": [{"food_id": ids["banaan"], "grams": 120}]}
    logged = db.entries_for_day(ago(1))[0]["entry_id"]
    for call in ({**plain, "planned": True}, {**plain, "replaces": [logged]},
                 {"items": [{"name": "Kroket", "grams": 70, "description": "x"}]},
                 {"items": plain["items"] + [{"food_id": ids["ei"], "grams": 55}],
                  "as_one": True}):
        open_card = chat_actions.check(db, call)["proposal"]
        assert card(db, "een appel", [answered("Kaart.", proposal=open_card)]) is None
    two = [answered("Kaart.", proposal=chat_actions.check(db, plain)["proposal"])] * 2
    assert card(db, "een appel", two) is None                    # which of the two?


# --- the situations of the chat bench ----------------------------------------------------------
def test_every_bench_situation_it_answers_is_answered_right(tmp_path):
    """What is sent to the real model in bench/ (and scored there, for money),
    here through this module: each answer must pass the situation's checks,
    and the rest must be left to Claude."""
    template, ids = run.make_template(tmp_path)
    by_itself = []
    for case in bench_cases.cases():
        mine = shutil.copy(template, tmp_path / f"{case.id}.db")
        db = db_module.NutritionDB(f"sqlite:///{mine}")
        messages, replies = [], []
        for turn in case.turns:
            reply = (None if turn.photos else
                     chat_simple.answer(db, turn.question, messages, turn.where or "/"))
            if reply is None:
                break
            replies.append(reply)
            messages += [said(turn.question), answered(reply.text, proposal=reply.proposal)]
            if turn.then:
                run._tap(db, messages[-1], turn.then)
        if len(replies) == len(case.turns):
            by_itself.append(case.id)
            seen = bench_cases.Run(replies, db, ids, messages)
            wrong = {label: check(seen) for label, check in case.checks if check(seen)}
            assert not wrong, (case.id, wrong)
        db.db.dispose()
    assert by_itself == ["banaan", "kwark-variant", "halve-pizza", "wit-brood", "kapsalon",
                         "cola", "engels", "net", "deze-dag", "gisteren-elders",
                         "al-toegevoegd", "nog-een"]


# --- the panel ------------------------------------------------------------------------------------
def _no_claude():
    raise AssertionError("Claude was asked")


async def test_the_panel_shows_the_card_without_asking_claude(seeded, user, monkeypatch):
    db, _ = seeded
    banana, pancake = add(db, "Banaan", 120, "stuk"), add(db, "Pannenkoek", 80, "stuk")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", _no_claude)
    before = len(db.entries_for_day(ago(1)))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("log 3 pannenkoeken gisteren")
    user.find(marker="ask-send").click()
    await user.should_see(f"Add to {ago(1)}")
    await user.should_see("Found in your library, without AI")
    await user.should_see("Kaart voor gisteren: 1 regel")
    user.find(marker="ask-box").type("gisteren ook een banaan")
    user.find(marker="ask-send").click()
    await user.should_see("Kaart voor gisteren: 2 regels")
    await user.should_see("Replaced by the newer proposal below.")
    assert len(db.entries_for_day(ago(1))) == before                 # not before his tap
    user.find(marker="ask-add").click()
    await user.should_see("Added 2 lines from the chat", retries=20)
    added = db.entries_for_day(ago(1))[before:]
    assert [(r["food_id"], r["grams"]) for r in added] == [(pancake, 240), (banana, 120)]
    assert chat.usage(db)["questions"] == 0 and chat.usage(db)["cost"] == 0


async def test_the_panel_asks_claude_what_is_not_simple(seeded, user, monkeypatch):
    db, _ = seeded
    add(db, "Banaan", 120, "stuk")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("Dat waren er twee.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open(f"/today/{ago(3)}")
    user.find(marker="today-ask").type("nog banaan")
    user.find(marker="today-ask-send").click()
    await user.should_see(f"Add to {ago(3)}", retries=20)            # the day of the box
    assert client.sent == []
    user.find(marker="ask-box").type("Hoeveel bananen had ik gisteren?")
    user.find(marker="ask-send").click()
    await user.should_see("Dat waren er twee.", retries=20)
    # Claude knows what the card before held
    assert "Banaan 120 g" in str(client.sent[0]["messages"][1])


async def test_the_panel_brings_the_card_back_without_asking_claude_again(
        seeded, user, monkeypatch):
    """The screenshot of 16 December, from the chat itself."""
    db, _ = seeded
    liga = add(db, "Liga Evergreen Krenten biscuits", 38, brand="Liga")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(use("propose_log", {
        "note": "Ik heb 38 g genomen, dus twee biscuits.",
        "items": [{"food_id": liga, "grams": 38}]}), stop="tool_use"))
    monkeypatch.setattr(chat, "_client", lambda: client)
    before = len(db.entries_for_day(ago(0)))
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("wat at ik bij de thee, log dat")
    user.find(marker="ask-send").click()
    await user.should_see("dus twee biscuits", retries=20)
    asked = len(client.sent)
    user.find(marker="ask-box").type("Log liga evergreen krenten biscuits")
    user.find(marker="ask-send").click()
    await user.should_see("Found in your library, without AI")
    await user.should_see("Replaced by the newer proposal below.")
    assert len(client.sent) == asked == 1
    user.find(marker="ask-add").click()
    await user.should_see("Added 1 line from the chat", retries=20)
    added = db.entries_for_day(ago(0))[before:]
    assert [(r["food_id"], r["grams"]) for r in added] == [(liga, 38)]      # once


async def test_the_panel_plans_without_asking_claude(seeded, user, monkeypatch):
    """His screenshot of 18 December, from the chat itself."""
    db, _ = seeded
    rolls = add(db, "Kaiserbroodje", 50, energy_kcal=253)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", _no_claude)
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Plan 4 kaiserbroodjes.")
    user.find(marker="ask-send").click()
    await user.should_see("Plan for today")
    await user.should_see("Found in your library, without AI")
    assert not [r for r in db.entries_for_day(ago(0), include_planned=True)
                if r["food_id"] == rolls]                            # not before his tap
    user.find(marker="ask-add").click()
    await user.should_see("Added 1 line from the chat", retries=20)
    added = [r for r in db.entries_for_day(ago(0), include_planned=True)
             if r["food_id"] == rolls]
    assert [(r["grams"], r["planned"]) for r in added] == [(200, 1)]
    assert chat.usage(db)["questions"] == 0 and chat.usage(db)["cost"] == 0


async def test_it_works_without_a_key_and_never_stands_in_the_way(seeded, user, monkeypatch):
    db, ids = seeded
    add(db, "Banaan", 120, "stuk")
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("banaan")
    user.find(marker="ask-send").click()
    await user.should_see("Add to today")
    # something wrong in here: the message still reaches Claude
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(response(use(
        "propose_log", {"note": "Van Claude.", "items": [
            {"food_id": ids["oats"], "grams": 40}]}), stop="tool_use")))

    def broken(*args):
        raise RuntimeError("no such luck")
    monkeypatch.setattr(chat_simple, "answer", broken)
    user.find(marker="ask-box").type("havermout")
    user.find(marker="ask-send").click()
    await user.should_see("Van Claude.", retries=20)


async def test_a_message_with_a_photo_is_always_for_claude(seeded, user, monkeypatch):
    db, _ = seeded
    add(db, "Banaan", 120, "stuk")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("Een mooie banaan.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _attach(user, "product")
    user.find(marker="ask-box").type("banaan")
    user.find(marker="ask-send").click()
    await user.should_see("Een mooie banaan.", retries=20)
    assert client.sent[0]["messages"][-1]["content"][0]["type"] == "image"
