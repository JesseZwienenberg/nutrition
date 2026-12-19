"""The card and what happens after Add (13 December): the card before its
estimate, a range with an estimate, portion sizes, the chat out of the way
with the new lines in sight (17 December), lit up and with an Undo, and a photo
for a food added quickly. Scripted client: no network, no key."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess

import pytest

from nutrition import chat, chat_actions, estimates, photopick
from nutrition.pages import ask, today
from tests.test_chat import SOON, Scripted, _until, response, use
from tests.test_plate import ESTIMATE, KAPSALON


def _estimate(pct=None):
    return response(use("estimates", {"foods": [{
        "number": 1, "per_100g": ESTIMATE, "portion_g": 450, "portion_name": "portie",
        **({"uncertainty_pct": pct} if pct is not None else {})}]}, "est_1"),
        stop="tool_use")


# --- the card first, the estimate after ----------------------------------------------
async def test_the_card_comes_back_before_its_estimate(seeded):
    db, ids = seeded
    plate = {"items": [{"food_id": ids["chicken"], "grams": 150}, KAPSALON]}
    client = Scripted(response(use("propose_log", plate), stop="tool_use"), _estimate(30))
    reply = await chat.ask(db, [], "Ik heb kip en een kapsalon gegeten", client=client,
                           estimate_later=True)
    card = reply.proposal
    assert len(client.sent) == 1 and card["estimating"] is True
    assert card["items"][1]["new"] is None
    assert "de kcal volgen zo (schatting)" in reply.text
    before = chat.usage(db)["cost"]

    wrong, dollars = await reply.finish(card)
    assert wrong is None and "estimating" not in card
    kapsalon = card["items"][1]
    assert kapsalon["new"]["energy_kcal"] == 230 and kapsalon["estimated_by"] == "Balanced"
    assert kapsalon["energy_kcal"] == round(230 * 4.5) and kapsalon["range_pct"] == 30
    assert card["energy_kcal"] == card["items"][0]["energy_kcal"] + kapsalon["energy_kcal"]
    assert dollars == pytest.approx(chat.cost(chat.MODELS["balanced"], 1000, 100))
    assert chat.usage(db)["cost"] == pytest.approx(before + dollars, abs=1e-6)
    assert chat.usage(db)["estimates"] == 0             # counted as cost, not as a thing


async def test_without_estimate_later_nothing_waits(seeded):
    db, ids = seeded
    plate = {"items": [KAPSALON]}
    client = Scripted(response(use("propose_log", plate), stop="tool_use"), _estimate())
    reply = await chat.ask(db, [], "I had a kapsalon", client=client)
    assert reply.finish is None and reply.proposal["items"][0]["new"]["energy_kcal"] == 230
    library = Scripted(response(use("propose_log", {"items": [
        {"food_id": ids["chicken"], "grams": 150}]}), stop="tool_use"))
    reply = await chat.ask(db, [], "I had chicken", client=library, estimate_later=True)
    assert reply.finish is None and "estimating" not in reply.proposal


async def test_an_estimate_that_fails_is_said_on_the_card(seeded):
    db, _ = seeded
    client = Scripted(response(use("propose_log", {"items": [KAPSALON]}), stop="tool_use"),
                      response(), response())
    reply = await chat.ask(db, [], "Kapsalon gegeten", client=client, estimate_later=True)
    wrong, _ = await reply.finish(reply.proposal)
    assert wrong and reply.proposal["estimate_failed"] == wrong
    assert "estimating" not in reply.proposal and reply.proposal["items"][0]["new"] is None


async def test_a_line_taken_off_while_estimating_is_not_filled_in(seeded):
    db, _ = seeded
    two = {"items": [KAPSALON, {"name": "Frikandel", "grams": 80, "description": "one"}]}
    client = Scripted(response(use("propose_log", two), stop="tool_use"),
                      _estimate(), _estimate())
    reply = await chat.ask(db, [], "Kapsalon en frikandel", client=client,
                           estimate_later=True)
    card = reply.proposal
    kapsalon = card["items"][0]

    async def refine(*args, **kwargs):
        if kapsalon in card["items"]:
            card["items"].remove(kapsalon)        # ✕ on the kapsalon meanwhile
        return await real(*args, **kwargs)
    real, estimates.refine = estimates.refine, refine
    try:
        wrong, _ = await reply.finish(card)
    finally:
        estimates.refine = real
    assert wrong is None and [i["name"] for i in card["items"]] == ["Frikandel"]
    assert card["items"][0]["new"]["energy_kcal"] == 230
    assert kapsalon["new"] is None


class _Slow(Scripted):
    """Estimates that take a moment each, and how many ran at once."""

    def __init__(self, *replies):
        super().__init__(*replies)
        self.now = self.most = 0

    async def create(self, **kwargs):
        if kwargs.get("tools") and kwargs["tools"][0]["name"] == "estimates":
            self.now += 1
            self.most = max(self.most, self.now)
            await asyncio.sleep(0.05)
            self.now -= 1
        return await super().create(**kwargs)


def _estimates(count: int):
    return response(use("estimates", {"foods": [
        {"number": n, "per_100g": ESTIMATE} for n in range(1, count + 1)]}, "est_1"),
        stop="tool_use")


def test_new_foods_go_in_at_most_four_even_groups():
    assert [len(g) for g in chat.estimate_groups(list(range(3)))] == [1, 1, 1]
    assert [len(g) for g in chat.estimate_groups(list(range(9)))] == [3, 2, 2, 2]
    assert chat.estimate_groups(list(range(6))) == [[0, 1], [2, 3], [4], [5]]
    assert chat.estimate_groups([]) == []


async def test_the_new_foods_are_estimated_side_by_side_and_filled_in_as_they_come(seeded):
    """Nine parts of a salad took long: one request had to think about and
    write out all of them before any line showed (18 December). Now they are
    split over a few requests at once, and the lines of each are filled in
    as soon as it is in."""
    db, _ = seeded
    parts = [{"name": f"Deel {n}", "grams": 50, "description": "groente"} for n in range(6)]
    client = _Slow(response(use("propose_log", {"items": parts}), stop="tool_use"),
                   _estimates(2), _estimates(2), _estimates(1), _estimates(1))
    reply = await chat.ask(db, [], "Een salade", client=client, estimate_later=True)
    card = reply.proposal
    filled = []
    wrong, dollars = await reply.finish(
        card, progress=lambda: filled.append(sum(1 for i in card["items"] if i["new"])))
    assert wrong is None and "estimating" not in card
    assert filled == [2, 4, 5, 6]                               # group by group
    asked = [json.loads(c["messages"][0]["content"][-1]["text"].split("\n")[1])
             for c in client.sent[1:]]
    assert [[f["name"] for f in a] for a in asked] == [
        ["Deel 0", "Deel 1"], ["Deel 2", "Deel 3"], ["Deel 4"], ["Deel 5"]]
    assert client.most == chat.ESTIMATE_REQUESTS                 # side by side
    assert dollars == pytest.approx(chat.cost(chat.MODELS["balanced"], 4000, 400))
    assert card["energy_kcal"] == sum(i["energy_kcal"] for i in card["items"])
    assert all(i["new"]["energy_kcal"] == 230 for i in card["items"])


async def test_one_food_that_cannot_be_estimated_leaves_the_others(seeded):
    db, _ = seeded
    two = {"items": [KAPSALON, {"name": "Frikandel", "grams": 80, "description": "one"}]}
    client = Scripted(response(use("propose_log", two), stop="tool_use"),
                      response(), _estimate())             # nothing for the kapsalon
    reply = await chat.ask(db, [], "Kapsalon en frikandel", client=client,
                           estimate_later=True)
    wrong, _ = await reply.finish(reply.proposal)
    kapsalon, frikandel = reply.proposal["items"]
    assert wrong.startswith("Kapsalon") and reply.proposal["estimate_failed"] == wrong
    assert kapsalon["new"] is None and frikandel["new"]["energy_kcal"] == 230


# --- a range with an estimate ---------------------------------------------------------
def test_the_range_of_an_estimate_is_for_the_grams_on_the_card():
    item = {"food_id": None, "kcal_per_100": 230, "grams": 450, "range_pct": 30}
    assert chat_actions.kcal_range(item) == (720, 1350)
    assert chat_actions.kcal_range({**item, "grams": 200}) == (320, 600)
    assert chat_actions.kcal_range({**item, "range_pct": None}) is None
    assert chat_actions.kcal_range({**item, "food_id": 3}) is None


@pytest.mark.parametrize("given, kept", [(30, 30), (12.4, 12), (5, 5), (60, 60),
                                         (4, None), (80, None), ("x", None), (None, None)])
def test_only_a_believable_margin_is_kept(given, kept):
    assert estimates._uncertainty(given) == kept


# --- portion sizes -------------------------------------------------------------------
def test_small_and_large_are_round_amounts():
    assert [ask._size(450, f) for _, f in ask.SIZES] == [315, 450, 630]
    assert [ask._size(187.5, f) for _, f in ask.SIZES] == [130, 187.5, 260]
    assert [ask._size(12, f) for _, f in ask.SIZES] == [8, 12, 17]


# --- after Add --------------------------------------------------------------------------
async def test_after_add_the_chat_goes_away_and_the_day_shows_what_was_added(
        seeded, user, monkeypatch):
    db, ids = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    items = [{"food_id": ids["chicken"], "grams": 123}, {"food_id": ids["banana"], "grams": 90}]
    monkeypatch.setattr(chat, "_client", lambda: Scripted(response(
        use("propose_log", {"day": SOON, "items": items}), stop="tool_use")))
    scrolled = []          # the page the script ran on, and what was lit by then
    user.javascript_rules[re.compile(re.escape(today._TO_WHAT_WAS_ADDED))] = (
        lambda _: scrolled.append((user.back_history[-1],
                                   len(user.find(marker="just-added").elements))))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Log kip en banaan")
    user.find(marker="ask-send").click()
    await user.should_see(f"Add to {SOON}")
    user.find(marker="ask-add").click()
    # the day's page, with the new lines lit up, an Undo, and no chat on top
    await user.should_see("Added 2 lines from the chat", retries=20)
    await user.should_see(marker="just-added")
    await user.should_not_see(marker="ask-box")
    assert [r["grams"] for r in db.entries_for_day(SOON)] == [123, 90]
    await _until(lambda: scrolled, "the page scrolled to them")
    assert scrolled == [(f"/today/{SOON}", 2)]
    user.find(marker="undo").click()
    await user.should_not_see(marker="just-added")
    assert db.entries_for_day(SOON) == []
    await user.open(f"/today/{SOON}")                        # once: not on a next visit
    await user.should_see("Nothing logged yet")
    assert len(scrolled) == 1


NODE = shutil.which("node")


def _scroll(*lit: tuple[int, int], undo: bool = True, wide: bool = False,
            still: bool = False) -> dict | None:
    """How far the day's page scrolls for lit lines at (top, bottom) on a phone's
    screen 780 px high, with the Undo bar at 644 and the tab bar at 716 (on a
    wide screen that one is not shown); None when it stays where it is."""
    bars = {".ph-undo": [644, 704] if undo else None, ".ph-tabbar": [0, 0] if wide else [716, 780]}
    script = f"""
const box = (at) => at && ({{getBoundingClientRect: () => ({{top: at[0], bottom: at[1],
                                                          height: at[1] - at[0]}})}});
const lit = {json.dumps(lit)}, bars = {json.dumps(bars)};
let moved = null;
globalThis.document = {{
  querySelectorAll: (what) => (what === '.ph-just-added' ? lit.map(box) : []),
  querySelector: (what) => box(bars[what])}};
globalThis.matchMedia = () => ({{matches: {json.dumps(still)}}});
globalThis.window = {{innerHeight: 780, scrollBy: (by) => {{ moved = by; }}}};
{today._TO_WHAT_WAS_ADDED};
console.log(JSON.stringify(moved));
"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_day_scrolls_to_what_was_added():
    """Jesse: "Dat je het product daadwerkelijk in je beeldscherm ziet." """
    # one line, far down: in the middle of what shows above the Undo bar (0 to 644)
    assert _scroll((1501, 1731)) == {"top": 1501 - 207, "behavior": "smooth"}
    # two rows together in the middle; more than fit: from the first one on
    assert _scroll((1500, 1730), (1748, 1978))["top"] == 1500 - 83
    assert _scroll((1500, 1730), (1748, 1978), (1996, 2226))["top"] == 1500 - 12
    # half under the Undo bar is not in sight
    assert _scroll((500, 730))["top"] == 500 - 207
    # no Undo (changed, or a new photo): above the phone's tab bar
    assert _scroll((1501, 1731), undo=False)["top"] == 1501 - 243
    assert _scroll((500, 730), undo=False)["top"] == 500 - 243
    assert _scroll((1501, 1731), undo=False, wide=True)["top"] == 1501 - 275
    # without moving pictures for who asked his phone for that
    assert _scroll((1501, 1731), still=True)["behavior"] == "auto"


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_day_stays_put_when_it_is_in_sight_already():
    assert _scroll((300, 530)) is None
    assert _scroll((500, 730), undo=False, wide=True) is None
    assert _scroll() is None


def test_a_food_added_before_its_photo_was_found_gets_one_afterwards(seeded, monkeypatch):
    db, ids = seeded
    asked = []
    monkeypatch.setattr(photopick, "auto_photo",
                        lambda db, food_id, once=False, page="": asked.append((food_id, once)))
    monkeypatch.setattr(ask.background_tasks, "create", lambda job, name="": None)
    values = chat_actions.check_food(db, {"name": "x", "estimate": True,
                                          "per_100g": ESTIMATE}, for_form=True)["proposal"]
    card = {"day": SOON, "planned": False, "items": [
        {"food_id": ids["chicken"], "name": "Chicken", "grams": 100},
        {"food_id": None, "name": "Kapsalon", "grams": 450, "new": values, "choice": "once"},
        {"food_id": None, "name": "Friet", "grams": 200, "new": values, "choice": "once",
         "no_photo": True},                                      # he took the photo off
        {"food_id": None, "name": "Loempia", "grams": 90, "new": values, "choice": "once",
         "image_path": "had-one.jpg"}]}
    new_ids = chat_actions.apply(db, card)
    ask._photos_after_add(db, card, new_ids)
    kapsalon = db.entries_by_id(new_ids)[new_ids[1]]["food_id"]
    assert asked == [(kapsalon, True)]


async def test_a_food_logged_just_once_gets_a_photo_only_when_asked_for(seeded, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    values = chat_actions.check_food(db, {"name": "Kapsalon", "estimate": True,
                                          "per_100g": ESTIMATE}, for_form=True)["proposal"]
    db.add_entries(SOON, [(chat_actions.once(values), 450)])
    food = db.entries_for_day(SOON)[-1]["food_id"]
    looked = []

    async def find(db, food, client=None, pick_it=True):
        looked.append(food["id"])
        return photopick.Found([], photopick.Pick())
    monkeypatch.setattr(photopick, "find", find)
    assert await photopick.auto_photo(db, food) is None and looked == []
    assert await photopick.auto_photo(db, food, once=True) is None and looked == [food]
