"""A photo of your plate in the chat: Claude proposes what to log, you correct
the amounts, and you decide per food that is not in your library whether it
goes into the library or is logged just this once. Scripted client: no
network, no key."""
from __future__ import annotations

import asyncio
import io

import pytest
from nicegui.elements.upload_files import SmallFileUpload
from PIL import Image

from nutrition import chat, chat_actions, chat_photos, nutrients
from nutrition.db import today_iso
from tests.test_chat import Scripted, instructions, response, text, unmarked, use

KAPSALON = {"name": "Kapsalon", "grams": 450,
            "description": "fries, döner meat, gouda, salad, garlic sauce"}
# what the Balanced model estimates for it (energy goes with the macros)
ESTIMATE = {"energy_kcal": 230, "protein_g": 11, "carbs_g": 14, "sugar_g": 2,
            "fat_g": 14, "saturated_g": 6, "salt_g": 1.1}


def estimated(per_100g: dict | None = None, call_id: str = "est_1"):
    """The estimator's answer: values for food number 1."""
    return response(use("estimates", {"foods": [{"number": 1,
                                                 "per_100g": per_100g or ESTIMATE}]},
                        call_id), stop="tool_use")


def estimate_values(db) -> dict:
    return chat_actions.check_food(db, {"name": "Kapsalon", "estimate": True,
                                        "per_100g": ESTIMATE}, for_form=True)["proposal"]


def photo() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1800), "white").save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


# --- the proposal -------------------------------------------------------------------
def test_a_proposal_may_hold_a_food_that_is_not_in_the_library(seeded):
    db, ids = seeded
    p = chat_actions.check(db, {"items": [{"food_id": ids["chicken"], "grams": 150},
                                          KAPSALON]})["proposal"]
    chicken, kapsalon = p["items"]
    assert chicken["food_id"] == ids["chicken"] and "new" not in chicken
    assert (kapsalon["food_id"], kapsalon["name"], kapsalon["grams"]) == (None, "Kapsalon", 450)
    assert kapsalon["new"] is None and kapsalon["description"].startswith("fries")
    assert chat_actions.new_foods(p) == [kapsalon]
    chat_actions.fill_estimates(p, [estimate_values(db)], "Balanced")
    assert kapsalon["new"]["is_estimate"] == 1 and kapsalon["new"]["sodium_mg"] == pytest.approx(440)
    assert kapsalon["energy_kcal"] == round(230 * 4.5) and kapsalon["kcal_per_100"] == 230
    assert kapsalon["estimated_by"] == "Balanced"
    assert p["energy_kcal"] == chicken["energy_kcal"] + kapsalon["energy_kcal"]
    for item, word in [({"grams": 100}, "a name and a description"),
                       ({"name": "Chicken breast", "grams": 100}, "already a food called"),
                       ({"name": "x" * 200, "grams": 100}, "longer than"),
                       ({**KAPSALON, "grams": 0}, "above 0")]:
        assert word in chat_actions.check(db, {"items": [item]})["error"], item


def test_accepting_logs_in_order_and_a_food_just_once_stays_out_of_the_library(seeded):
    db, ids = seeded
    day = "2026-10-01"
    p = chat_actions.check(db, {"day": day, "items": [
        {"food_id": ids["chicken"], "grams": 150}, KAPSALON]})["proposal"]
    chat_actions.fill_estimates(p, [estimate_values(db)], "Balanced")
    with pytest.raises(ValueError, match="just this once"):
        chat_actions.apply(db, p)                             # not decided yet
    assert db.entries_for_day(day) == []
    p["items"][0]["grams"] = 175                              # corrected
    p["items"][1].update(choice="once", grams=400)
    chat_actions.apply(db, p)
    rows = db.entries_for_day(day)
    assert [(r["name"], r["grams"]) for r in rows] == [("Chicken breast", 175),
                                                       ("Kapsalon", 400)]
    kapsalon = db.get_food(rows[1]["food_id"])
    assert (kapsalon["archived"], kapsalon["is_custom"], kapsalon["is_estimate"]) == (1, 1, 1)
    assert rows[1]["energy_kcal"] == pytest.approx(920)
    assert "Kapsalon" not in [f["name"] for f in db.foods()]


async def test_a_photo_goes_with_the_question_only(seeded):
    db, _ = seeded
    client = Scripted(response(text("Rice and chicken, about 600 kcal.")),
                      response(text("Then about 750 kcal.")))
    sent = {"mime": "image/webp", "data": "AAAA"}
    reply = await chat.ask(db, [], "What is on my plate?", client=client, photos=[sent])
    first = client.sent[0]
    assert first["max_tokens"] == chat.MAX_TOKENS_PHOTO
    image, words = unmarked(first["messages"])[-1]["content"]
    assert image == {"type": "image", "source": {"type": "base64",
                                                 "media_type": "image/webp", "data": "AAAA"}}
    assert words == {"type": "text", "text": "What is on my plate?"}
    assert "photo of what he eats or drinks" in instructions(first)
    history = [{"role": "user", "content": "What is on my plate?"},
               {"role": "assistant", "content": reply.text}]
    await chat.ask(db, history, "The rice was 300 g", client=client)
    later = client.sent[1]
    assert later["max_tokens"] == chat.MAX_TOKENS
    assert all(isinstance(m["content"], str)
               for m in unmarked(later["messages"]))                       # no photo again


# --- the panel ------------------------------------------------------------------------
def _scripted(ids, monkeypatch):
    # a photo of the plate: it shows the kapsalon, so it can be its picture
    plate = {"items": [{"food_id": ids["chicken"], "grams": 150, "photo_number": 0},
                       {**KAPSALON, "photo_number": 1}]}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    clients = []

    def make():
        clients.append(Scripted(response(use("propose_log", plate), stop="tool_use"),
                                estimated(),
                                response(text("Chicken and a kapsalon; the amounts "
                                              "are estimates from the photo."))))
        return clients[-1]
    monkeypatch.setattr(chat, "_client", make)
    return clients


async def _send_photo(user) -> None:
    user.find(marker="ask-open").click()
    await user.should_see(marker="ask-photo")
    picker = next(iter(user.find(marker="ask-photo-upload").elements))
    await picker.handle_uploads([SmallFileUpload(name="plate.jpg",
                                                 content_type="image/jpeg", _data=photo())])
    await user.should_see("Goes with your next message.", retries=50)
    user.find(marker="ask-send").click()
    await user.should_see("Not in your library · estimated by Claude (Balanced)",
                          retries=20)


async def test_a_plate_is_logged_with_the_amounts_you_set(seeded, user, monkeypatch):
    db, ids = seeded
    clients = _scripted(ids, monkeypatch)
    await user.open("/library")
    await _send_photo(user)
    sent = clients[0].sent[0]["messages"][-1]["content"]
    assert sent[0]["type"] == "image" and sent[0]["source"]["media_type"] == "image/webp"
    assert sent[1]["text"] == "What is in this picture? Estimate it for my log."
    # a photo is looked at by Balanced, also when the chat is on Fast (18 December);
    # the kapsalon's values came from Balanced too, with the photo
    assert clients[0].sent[0]["model"] == chat.MODELS["balanced"]
    estimate = clients[0].sent[1]
    assert estimate["model"] == chat.MODELS["balanced"]
    assert estimate["messages"][0]["content"][0]["type"] == "image"
    await user.should_not_see("Goes with your next message.")

    before = len(db.entries_for_day(today_iso()))
    user.find(marker="ask-add").click()                    # Kapsalon not decided yet
    await user.should_see("log it just this once, or put it into your library first")
    assert len(db.entries_for_day(today_iso())) == before

    next(iter(user.find(marker="ask-grams-0").elements)).value = 180
    user.find(marker="ask-once-1").click()
    await user.should_see(marker="ask-once-1")
    user.find(marker="ask-add").click()
    await user.should_see("Added")
    rows = db.entries_for_day(today_iso())[before:]
    assert [(r["name"], r["grams"]) for r in rows] == [("Chicken breast", 180),
                                                       ("Kapsalon", 450)]
    assert db.get_food(rows[1]["food_id"])["is_custom"] == 1


async def test_he_had_more_than_the_one_on_the_photo(seeded, user, monkeypatch):
    """One on the photo, three eaten: + on its line, for a new food and for one
    of his library; the sizes keep the count (25 December)."""
    db, ids = seeded
    _scripted(ids, monkeypatch)
    await user.open("/library")
    await _send_photo(user)

    def shown(marker: str):
        return next(iter(user.find(marker=marker).elements))
    assert [shown(f"ask-times-{n}").text for n in (0, 1)] == ["1×", "1×"]
    assert not shown("ask-remove-one-0").enabled
    await user.should_not_see(marker="ask-size-small-0")      # sizes: a new food's only
    user.find(marker="ask-add-one-0").click()
    user.find(marker="ask-add-one-1").click()
    user.find(marker="ask-add-one-1").click()
    assert (shown("ask-times-0").text, shown("ask-grams-0").value) == ("2×", 300)
    assert (shown("ask-times-1").text, shown("ask-grams-1").value) == ("3×", 1350)
    user.find(marker="ask-size-small-1").click()
    assert (shown("ask-times-1").text, shown("ask-grams-1").value) == ("3×", 945)
    user.find(marker="ask-size-normal-1").click()
    user.find(marker="ask-remove-one-0").click()
    before = len(db.entries_for_day(today_iso()))
    user.find(marker="ask-once-1").click()
    user.find(marker="ask-add").click()
    await user.should_see("Added")
    rows = db.entries_for_day(today_iso())[before:]
    assert [r["grams"] for r in rows] == [150, 1350]
    assert db.get_food(rows[1]["food_id"])["serving_grams"] == 450      # 3 portions


async def test_a_new_food_can_go_into_the_library_first(seeded, user, monkeypatch):
    db, ids = seeded
    _scripted(ids, monkeypatch)
    await user.open("/library")
    await _send_photo(user)
    user.find(marker="ask-leave-0").click()                 # no chicken after all
    await user.should_not_see(marker="ask-grams-1")
    user.find(marker="ask-library-0").click()
    await user.should_see("Check the new food")
    assert [f for f in db.foods() if f["name"] == "Kapsalon"] == []
    user.find(marker="food-save").click()
    await user.should_see(marker="ask-add")
    food, = [f for f in db.foods() if f["name"] == "Kapsalon"]
    assert food["is_estimate"] == 1 and food["energy_kcal"] == pytest.approx(230)
    assert food["image_path"]                               # the plate photo came along
    before = len(db.entries_for_day(today_iso()))
    user.find(marker="ask-add").click()
    await user.should_see("Added")
    row, = db.entries_for_day(today_iso())[before:]
    assert (row["food_id"], row["grams"]) == (food["id"], 450)


async def test_a_photo_can_be_taken_off_before_sending(seeded, user, monkeypatch):
    db, ids = seeded
    _scripted(ids, monkeypatch)
    await user.open("/today")
    user.find(marker="ask-open").click()
    picker = next(iter(user.find(marker="ask-photo-upload").elements))
    await picker.handle_uploads([SmallFileUpload(name="plate.jpg",
                                                 content_type="image/jpeg", _data=photo())])
    await user.should_see("Goes with your next message.", retries=50)
    user.find(marker="ask-photo-remove").click()
    await user.should_not_see("Goes with your next message.")
    user.find(marker="ask-send").click()                    # nothing typed, no photo
    await user.should_not_see("What is in this picture?")


# --- his own values, the photo kept and put on the food ------------------------------
SALAD = {"name": "Salade met burrata", "grams": 680,
         "per_100g": {"energy_kcal": 108, "protein_g": 8.2, "carbs_g": 3.4,
                      "sugar_g": 2.8, "fat_g": 6.7, "saturated_g": 3.0,
                      "fiber_g": 1.0, "salt_g": 0.82}}
HIS_TEXT = ("Voeg toe aan vandaag: salade met burrata, 680 g. Per 100 g: 108 kcal, "
            "eiwit 8,2 g, koolhydraten 3,4 g, suiker 2,8 g, vet 6,7 g, verzadigd 3,0 g, "
            "vezels 1,0 g, zout 0,82 g")


def test_his_own_values_are_used_as_given_and_are_no_estimate(seeded):
    db, _ = seeded
    p = chat_actions.check(db, {"items": [SALAD]})["proposal"]
    salad, = p["items"]
    assert salad["values_from"] == "him" and chat_actions.new_foods(p) == []   # nothing to estimate
    assert salad["new"]["is_estimate"] == 0 and salad["new"]["protein_g"] == 8.2
    assert salad["energy_kcal"] == round(108 * 6.8) and p["energy_kcal"] == salad["energy_kcal"]
    salad["choice"] = "once"
    row_id, = chat_actions.apply(db, p)
    row, = db.entries_for_day(today_iso())[-1:]
    food = db.get_food(row["food_id"])
    assert (food["is_custom"], food["is_estimate"], food["archived"]) == (1, 0, 1)
    assert food["salt_g"] == pytest.approx(0.82)
    bad = {**SALAD, "per_100g": {**SALAD["per_100g"], "sugar_g": 9}}
    assert "sugar_g is more than carbs_g" in chat_actions.check(db, {"items": [bad]})["error"]


def test_only_a_photo_that_shows_the_food_may_be_its_picture(seeded):
    db, ids = seeded
    p = chat_actions.check(db, {"items": [
        {"food_id": ids["chicken"], "grams": 150, "photo_number": 1},
        {**KAPSALON, "photo_number": 2},
        {**SALAD, "photo_number": 0},                       # a photo of just its label
        {"name": "Corndog", "grams": 100, "description": "a corn dog"},   # not said
        {"name": "Stroopwafel", "grams": 30, "description": "one", "photo_number": "yes"}]})
    chicken, kapsalon, salad, corndog, waffle = p["proposal"]["items"]
    assert kapsalon["photo_number"] == 2
    assert chicken["photo_number"] == 1                     # his own food: for this entry
    assert not any("photo_number" in i for i in (salad, corndog, waffle))
    assert [chat_actions.photo_number(v) for v in (1, "2", 0, -1, True, None, "x")] == [
        1, 2, None, None, None, None, None]


async def test_the_chat_takes_his_values_without_an_estimate(seeded):
    db, _ = seeded
    client = Scripted(response(use("propose_log", {"items": [SALAD]}), stop="tool_use"))
    reply = await chat.ask(db, [], HIS_TEXT, client=client)
    assert len(client.sent) == 1                       # no call to the estimator
    salad, = reply.proposal["items"]
    assert salad["values_from"] == "him" and salad["new"]["energy_kcal"] == 108


async def test_values_he_never_gave_are_not_taken_as_his(seeded):
    db, _ = seeded
    made_up = {**SALAD, "per_100g": {**SALAD["per_100g"], "energy_kcal": 140,
                                     "fat_g": 10.3}}
    client = Scripted(response(use("propose_log", {"items": [made_up]}), stop="tool_use"),
                      response(text("Dan moet ik het schatten.")))
    reply = await chat.ask(db, [], "Log een salade met burrata, 680 g", client=client)
    assert reply.proposal is None
    result = client.sent[1]["messages"][-1]["content"][0]["content"]
    assert "only for values he gave" in result


def _salad_once(monkeypatch, *extra):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    salad = {**SALAD, "photo_number": 1}                   # a photo of the salad
    client = Scripted(response(use("propose_log", {"items": [salad]}), stop="tool_use"),
                      response(text("Klaargezet.")), *extra)
    monkeypatch.setattr(chat, "_client", lambda: client)
    return client


async def test_the_photo_goes_on_the_food_logged_just_this_once(seeded, user, monkeypatch):
    db, _ = seeded
    _salad_once(monkeypatch)
    await user.open("/library")
    user.find(marker="ask-open").click()
    picker = next(iter(user.find(marker="ask-photo-upload").elements))
    await picker.handle_uploads([SmallFileUpload(name="salad.jpg",
                                                 content_type="image/jpeg", _data=photo())])
    await user.should_see("Goes with your next message.", retries=50)
    user.find(marker="ask-box").type(HIS_TEXT)
    user.find(marker="ask-send").click()
    await user.should_see("Not in your library · your values", retries=20)
    await user.should_see(marker="ask-no-photo-0")
    user.find(marker="ask-once-0").click()
    await user.should_see(marker="ask-once-0")
    user.find(marker="ask-add").click()
    await user.should_see("Added")
    row = db.entries_for_day(today_iso())[-1]
    food = db.get_food(row["food_id"])
    assert food["is_estimate"] == 0 and food["image_path"]
    from nutrition import storage
    assert storage.photos.exists(food["image_path"])


async def test_a_photo_can_be_left_off_the_food(seeded, user, monkeypatch):
    db, _ = seeded
    _salad_once(monkeypatch)
    await user.open("/library")
    user.find(marker="ask-open").click()
    picker = next(iter(user.find(marker="ask-photo-upload").elements))
    await picker.handle_uploads([SmallFileUpload(name="salad.jpg",
                                                 content_type="image/jpeg", _data=photo())])
    await user.should_see("Goes with your next message.", retries=50)
    user.find(marker="ask-box").type(HIS_TEXT)
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-no-photo-0", retries=20)
    user.find(marker="ask-no-photo-0").click()
    await user.should_not_see(marker="ask-no-photo-0")
    user.find(marker="ask-once-0").click()
    await user.should_see(marker="ask-once-0")
    user.find(marker="ask-add").click()
    await user.should_see("Added")
    assert not db.get_food(db.entries_for_day(today_iso())[-1]["food_id"])["image_path"]


async def test_the_photo_goes_along_with_follow_ups(seeded, user, monkeypatch):
    db, ids = seeded
    clients = _scripted(ids, monkeypatch)
    await user.open("/library")
    await _send_photo(user)
    await user.should_see("Your earlier photo still goes along.")
    await _ask(user, clients, "Het was eenmalig")
    follow_up = clients[1].sent[0]["messages"][-1]["content"]
    assert follow_up[0]["type"] == "image"
    assert follow_up[1]["text"] == chat_photos.EARLIER_PHOTO + "\nHet was eenmalig"
    assert clients[1].sent[0]["max_tokens"] == chat.MAX_TOKENS_PHOTO
    user.find(marker="ask-earlier-remove").click()           # stop sending it
    await user.should_not_see("Your earlier photo still goes along.")
    await _ask(user, clients, "En nu?")
    assert all(isinstance(m["content"], str)
               for m in unmarked(clients[2].sent[0]["messages"]))


async def _ask(user, clients, question: str) -> None:
    """Type and send a follow-up, and wait until its answer is complete."""
    count = len(clients)
    user.find(marker="ask-box").type(question)
    user.find(marker="ask-send").click()
    for _ in range(100):
        if len(clients) > count and len(clients[-1].sent) == 3:
            break
        await asyncio.sleep(0.05)
    assert len(clients) == count + 1


async def test_a_new_conversation_forgets_the_photo(seeded, user, monkeypatch):
    db, ids = seeded
    _scripted(ids, monkeypatch)
    await user.open("/library")
    await _send_photo(user)
    await user.should_see("Your earlier photo still goes along.")
    user.find(marker="ask-new").click()
    await user.should_not_see("Your earlier photo still goes along.")


async def test_a_follow_up_knows_the_card_and_a_new_card_replaces_it(seeded, user, monkeypatch):
    db, ids = seeded
    clients = _scripted(ids, monkeypatch)
    await user.open("/library")
    await _send_photo(user)
    await _ask(user, clients, "De kapsalon was groter")
    earlier = clients[1].sent[0]["messages"][1]["content"]
    assert "[Card: log for" in earlier and "estimated by Claude (Balanced)" in earlier
    await user.should_see("Replaced by the newer proposal below.")
    assert len(list(user.find(marker="ask-add").elements)) == 1     # one card to add


# --- the whole as one product ------------------------------------------------------------
def _wrap(db, ids, as_one=False):
    return chat_actions.check(db, {"items": [
        {"food_id": ids["oats"], "grams": 60}, {"food_id": ids["milk"], "grams": 40},
        {"name": "Kapsalon", "description": "friet, shoarma", "grams": 100}],
        "together_name": "Wrap met sla en tomaat", "as_one": as_one})["proposal"]


def test_the_whole_is_one_product_with_the_values_of_its_parts(seeded):
    db, ids = seeded
    p = _wrap(db, ids, as_one=True)
    assert p["as_one"] and p["together_name"] == "Wrap met sla en tomaat"
    chat_actions.fill_estimates(p, [{**dict.fromkeys(nutrients.NUTRIENT_KEYS, 0),
                                     "energy_kcal": 230, "protein_g": 12,
                                     "is_estimate": 1}], "Balanced")
    oats, milk = db.get_food(ids["oats"]), db.get_food(ids["milk"])
    food, grams = chat_actions.combine(db, p, p["together_name"])
    assert grams == 200 and food["name"] == "Wrap met sla en tomaat"
    expected = (oats["energy_kcal"] * .6 + milk["energy_kcal"] * .4 + 230) / 2
    assert food["energy_kcal"] == pytest.approx(expected, abs=.01)
    assert food["is_custom"] == 1 and food["is_estimate"] == 1      # a part was estimated
    before = len(db.entries_for_day(today_iso()))
    entry, = chat_actions.apply(db, p)                             # one line, not three
    rows = db.entries_for_day(today_iso())
    assert len(rows) == before + 1 and rows[-1]["grams"] == 200
    assert db.get_food(rows[-1]["food_id"])["name"] == "Wrap met sla en tomaat"
    assert "as one product" in chat_actions.card_note({"proposal": p})


def test_a_name_for_the_whole_when_the_chat_gave_none(seeded):
    db, ids = seeded
    p = chat_actions.check(db, {"items": [{"food_id": ids["oats"], "grams": 60},
                                          {"food_id": ids["milk"], "grams": 40}],
                                "as_one": True})["proposal"]
    names = [i["name"] for i in p["items"]]
    assert p["together_name"] == f"{names[0]} met {names[1]}"
    one = chat_actions.check(db, {"items": [{"food_id": ids["oats"], "grams": 60}],
                                  "as_one": True})["proposal"]
    assert one["as_one"] is False                                   # one part is one product


async def test_the_card_logs_the_whole_as_one_product(seeded, user, monkeypatch):
    db, ids = seeded
    plate = {"items": [{"food_id": ids["oats"], "grams": 60},
                       {"food_id": ids["milk"], "grams": 40}],
             "together_name": "Wrap met sla en tomaat"}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(use("propose_log", plate), stop="tool_use"), response(text("Klaargezet."))))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Ik at een wrap met sla en tomaat")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-as-one", retries=20)
    await user.should_not_see(marker="ask-as-one-name")          # parts, until switched
    user.find(marker="ask-as-one").click()
    await user.should_see(marker="ask-as-one-name")
    user.find(marker="ask-as-one-name").clear().type("Wraps met sla en tomaat")
    before = len(db.entries_for_day(today_iso()))
    user.find(marker="ask-add").click()
    for _ in range(60):
        if len(db.entries_for_day(today_iso())) > before:
            break
        await asyncio.sleep(0.05)
    rows = db.entries_for_day(today_iso())
    assert len(rows) == before + 1 and rows[-1]["grams"] == 100
    food = db.get_food(rows[-1]["food_id"])
    assert food["name"] == "Wraps met sla en tomaat" and food["is_custom"] == 1
