"""Photos in the chat (15 December): a product and its label in one message or
one after the other, and a photo of the product that comes after the card.
Scripted client: no network, no key."""
from __future__ import annotations

import asyncio
import io
import json
import re

import pytest
from nicegui.elements.upload_files import SmallFileUpload
from PIL import Image

from nutrition import chat, chat_actions, chat_history, chat_photos, labels, photopick, storage
from nutrition.db import today_iso
from nutrition.pages import ask, today
from tests.test_chat import LABEL, Scripted, _until, instructions, response, unmarked, use
from tests.test_plate import ESTIMATE, KAPSALON, estimated

SMALL = {"mime": "image/webp", "data": "AAAA"}
VALUES = {"energy_kcal": 76, "protein_g": 10, "carbs_g": 5.6, "sugar_g": 4.3, "fat_g": 1.5,
          "saturated_g": 1, "salt_g": 0.13}
PUDDING = {"name": "Proteïnepudding", "grams": 200, "per_100g": VALUES, "values_from": "him"}


def _card(state="open", *names, **more) -> dict:
    """An answer with a card for new foods, as the panel stores it."""
    items = [{"food_id": None, "name": n, "grams": 100, "new": None} for n in names]
    return {"role": "assistant", "text": "", "proposal_state": state,
            "proposal": {"day": "2026-12-15", "planned": False, "items": items, **more}}


# --- which photos go along ------------------------------------------------------------
def test_a_new_photo_joins_the_earlier_ones_until_the_card_is_added():
    label, product = {"data": "label"}, {"data": "product"}
    along = chat_photos.going_along
    assert along([], [label, product], []) == [label, product]
    for open_or_none in ([], [_card("open", "Pudding")], [_card("cancelled", "Pudding")],
                         [_card("added", "Banaan"), _card("open", "Pudding")]):
        assert along([label], [product], open_or_none) == [{**label, "earlier": True}, product]
    # in his log or library: the new photo is mostly of the next thing
    saved = {"new_food": {"name": "Skyr"}, "new_food_state": "saved"}
    for done in (_card("added", "Pudding"), saved):
        assert along([label], [product], [done]) == [product]
        assert along([label], [], [done]) == [{**label, "earlier": True}]     # a follow-up
    many = [{"data": str(n)} for n in range(3)]
    assert [p["data"] for p in along(many, [label, product], [])] == [
        "1", "2", "label", "product"]                       # at most four, the newest


def test_photos_without_a_word():
    asked = chat_photos.question_for
    assert asked(1, []) == "What is in this picture? Estimate it for my log."
    assert asked(2, []) == "What is on these photos? Put it on a card for my log."
    talk = [{"role": "user", "text": "hoi"}, {"role": "assistant", "text": "hoi"}]
    assert asked(1, talk) == asked(1, [])
    assert asked(1, [_card("added", "Pudding")]) == "Here is one more photo."
    assert asked(2, [{"role": "user", "text": "x", "photos": ["…"]}]) == "Here are 2 more photos."


def test_several_photos_are_numbered_and_one_is_not():
    earlier = {**SMALL, "earlier": True}
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/webp",
                                         "data": "AAAA"}}
    assert chat_photos.content([SMALL], "Dit?") == [image, {"type": "text", "text": "Dit?"}]
    assert chat_photos.content([earlier], "Dit?")[1]["text"] == (
        chat_photos.EARLIER_PHOTO + "\nDit?")
    words = [b.get("text") for b in chat_photos.content([earlier, SMALL], "Dit?")]
    assert words == ["Photo 1 (sent earlier in this conversation):", None, "Photo 2:", None,
                     "Dit?"]


# --- which food a later photo is of ------------------------------------------------------
def test_the_foods_a_later_photo_can_be_of():
    library = _card("open", "Pudding", "Kwark")
    library["proposal"]["items"][1]["food_id"] = 7             # one of his own foods
    messages = [
        {"role": "user", "text": "…"},
        _card("added", "Salade", entry_ids=[31]),
        _card("added", "Brood", "Kaas", as_one=True, together_name="Tosti", entry_ids=[32]),
        _card("replaced", "Pudding"), _card("cancelled", "Cake"),
        {"role": "assistant", "text": "", "new_food": {"name": "Skyr"}},
        {"role": "assistant", "text": "", "new_food": {"name": "Muesli"}, "new_food_id": 9,
         "new_food_state": "saved"},
        library]
    assert chat_photos.foods_here(messages) == [            # the newest card first
        {"name": "Pudding", "card": 7}, {"name": "Kwark", "card": 7},
        {"name": "Muesli", "food_id": 9}, {"name": "Skyr", "card": 5},
        {"name": "Tosti", "entry_id": 32, "day": "2026-12-15"},
        {"name": "Salade", "entry_id": 31, "day": "2026-12-15"}]
    # once logged, a food of his own is known by its entry and its food; a new one
    # he put into his library from the card is not: its picture is still to come
    library["proposal"]["entry_ids"], library["proposal_state"] = [40, 41], "added"
    library["proposal"]["items"][0].update(food_id=8, choice="library")
    assert chat_photos.foods_here([library]) == [
        {"name": "Pudding", "entry_id": 40, "day": "2026-12-15"},
        {"name": "Kwark", "entry_id": 41, "day": "2026-12-15", "food_id": 7}]
    whole = [_card("open", "Brood", "Kaas", as_one=True, together_name="Tosti")]
    assert chat_photos.foods_here(whole) == [{"name": "Tosti", "card": 0}]


def test_a_photo_can_only_go_to_a_food_on_a_card():
    foods = [{"name": "Pudding", "card": 1}, {"name": "Kwark", "food_id": 7}]
    check = chat_actions.check_photo
    assert check({"name": " pudding ", "photo_number": 2}, 2, foods)["proposal"] == {
        "name": "Pudding", "photo_number": 2, "open": True}
    assert check({"name": "Kwark", "photo_number": 1}, 1, foods)["proposal"]["open"] is False
    # a part of the name will do, when it is of one food only
    some = [{"name": "Proteïnepudding chocolade", "card": 1}, {"name": "Chocoladereep", "card": 1}]
    assert chat_photos.find(some, "proteinepudding") is some[0]
    assert chat_photos.find(some, "Chocoladereep melk 180 g") is some[1]
    assert chat_photos.find(some, "chocolade") is None and chat_photos.find(some, "") is None
    # another food is never taken for the only one there is
    assert chat_photos.find(foods[:1], "Skyr") is None
    for arguments, photos, here, word in [
            ({"name": "Pudding", "photo_number": 1}, 0, foods, "no photo came along"),
            ({"name": "Pudding", "photo_number": 0}, 2, foods, "from 1 to 2"),
            ({"name": "Pudding", "photo_number": 3}, 2, foods, "from 1 to 2"),
            ({"name": "Pudding", "photo_number": 1}, 1, [], "no food on a card"),
            ({"name": "Taart", "photo_number": 1}, 1, foods, "on them: Pudding, Kwark")]:
        assert word in check(arguments, photos, here)["error"]


def test_a_later_photo_goes_on_the_open_card_and_asks_once_it_is_added():
    photo = {"data": "product"}
    answer = {"role": "assistant", "text": "…"}
    # on the card: instead of the one found online, or of none after its cross
    messages = [_card("open", "Pudding", "Kaas"), dict(answer)]
    pudding = messages[0]["proposal"]["items"][0]
    pudding.update(web_photo={"thumb": "x"}, web_box=[0, 0, 1, 1], no_photo=True)
    chat_photos.give(messages, 1, "Pudding", photo)
    assert pudding["photo"] == photo and messages[1]["card_from"] == 0
    assert not {"web_photo", "web_box", "no_photo"} & set(pudding)
    assert "photo" not in messages[0]["proposal"]["items"][1]
    # the whole as one product, and a new food that waits for its form
    messages = [_card("open", "Brood", "Kaas", as_one=True, together_name="Tosti"),
                {"role": "assistant", "text": "", "new_food": {"name": "Skyr"}}, dict(answer)]
    chat_photos.give(messages, 2, "Tosti", photo)
    assert ask._his_photo(messages[0]["proposal"]) == photo
    chat_photos.give(messages, 2, "Skyr", photo)
    assert messages[1]["photo"] == photo and messages[2]["card_from"] == 1
    # added in the meantime: a card that asks
    messages = [_card("added", "Pudding", entry_ids=[31]), dict(answer)]
    chat_photos.give(messages, 1, "Pudding", photo)
    assert messages[1]["picture"] == {"name": "Pudding", "entry_id": 31, "day": "2026-12-15",
                                      "photo": photo}
    assert "card_from" not in messages[1]
    note = chat_actions.card_note({**messages[1], "picture_state": "saved"})
    assert note == "[Card: his photo as the picture of Pudding, he uses it]"
    kept = json.loads(chat_history.for_keeping(messages))
    assert "photo" not in kept[1]["picture"]                      # photos are not kept


def test_a_supermarkets_own_product_keeps_the_shops_photo():
    """Jesse, 18 December, after a Jumbo bar got his own photo: "if a product
    is literally exactly found on the website of a supermarket, then I want to
    use the photo on the website of the supermarket"."""
    photos, shop = [{"data": "label"}, {"data": "package"}], "https://jumbo.com/bar.png"

    def card(**item):
        made = {"items": [{"food_id": None, "name": "Reep", "photo_number": 2, **item}]}
        chat_photos.hand_out(photos, [made])
        return made["items"][0]
    assert "photo" not in card(shop="jumbo", image=shop)                    # the shop's
    assert "photo" not in card(shop="ah", image=shop)
    assert card(shop="jumbo", image="")["photo"] == photos[1]               # the shop gave none
    assert card(image="https://images.openfoodfacts.org/x.jpg")["photo"] == photos[1]  # no shop
    assert card()["photo"] == photos[1]
    # a new food for the library goes the same way
    assert chat_photos.his_for(photos, {"photo_number": 2, "shop": "plus", "image": shop}) is None
    assert chat_photos.his_for(photos, {"photo_number": 2}) == photos[1]
    assert ask._shop_photo({"shop": "jumbo", "image": shop}) == shop


# --- the conversation ------------------------------------------------------------------------
async def test_two_photos_go_to_the_model_and_to_the_estimator(seeded):
    db, _ = seeded
    client = Scripted(response(use("propose_log", {"items": [{**KAPSALON, "photo_number": 2}]}),
                               stop="tool_use"), estimated())
    reply = await chat.ask(db, [], "Dit gegeten", client=client,
                           photos=[SMALL, {**SMALL, "data": "BBBB"}])
    first, estimate = client.sent
    blocks = unmarked(first["messages"])[-1]["content"]
    assert [b["type"] for b in blocks] == ["text", "image", "text", "image", "text"]
    assert [b["source"]["data"] for b in blocks if b["type"] == "image"] == ["AAAA", "BBBB"]
    assert first["max_tokens"] == chat.MAX_TOKENS_PHOTO
    rules = instructions(first)
    assert "the package and its label" in rules and "photo_number" in rules
    assert [b["type"] for b in estimate["messages"][0]["content"]] == ["image", "image", "text"]
    assert reply.proposal["items"][0]["photo_number"] == 2


async def test_the_model_has_to_say_which_photo_shows_a_new_food(seeded):
    """Left out, his photo would quietly not be the picture (seen with the
    real model, for a product it found on Open Food Facts)."""
    db, ids = seeded
    card = {"items": [{"food_id": ids["banana"], "grams": 100, "photo_number": 0}, PUDDING]}
    said = {"items": [card["items"][0], {**PUDDING, "photo_number": 1}]}
    client = Scripted(response(use("propose_log", card), stop="tool_use"),
                      response(use("propose_log", said, "call_2"), stop="tool_use"))
    reply = await chat.ask(db, [], "Dit gegeten", client=client, photos=[SMALL])
    back = client.sent[1]["messages"][-1]["content"][0]
    assert back["is_error"] is True and "Proteïnepudding: photos came along" in back["content"]
    assert reply.proposal["items"][1]["photo_number"] == 1
    client = Scripted(response(use("propose_food", LABEL), stop="tool_use"),
                      response(use("propose_food", {**LABEL, "photo_number": 0}, "call_2"),
                               stop="tool_use"))
    reply = await chat.ask(db, [], "Voeg toe", client=client, photos=[SMALL])
    assert reply.new_food["name"] == "Skyr naturel" and "photo_number" not in reply.new_food
    assert len(client.sent) == 2
    # without photos there is nothing to say
    client = Scripted(response(use("propose_log", {"items": [PUDDING]}), stop="tool_use"))
    reply = await chat.ask(db, [], "Pudding van 200 g: 76 kcal per 100 g", client=client)
    assert reply.proposal and len(client.sent) == 1


async def test_a_later_photo_is_one_call_and_changes_nothing_else(seeded):
    db, _ = seeded
    here = [{"name": "Proteïnepudding", "card": 1}]
    call = {"name": "Proteïnepudding", "photo_number": 2}
    client = Scripted(response(use("propose_photo", call), stop="tool_use"))
    reply = await chat.ask(db, [], "Dit is het product", client=client, foods=here,
                           photos=[{**SMALL, "earlier": True}, SMALL])
    assert reply.picture == {**call, "open": True} and reply.proposal is None
    assert len(client.sent) == 1                              # the card is the answer
    assert reply.text == "Je foto staat nu op de kaart bij Proteïnepudding."
    assert chat_actions.PROPOSE_PHOTO in client.sent[0]["tools"]
    logged = [{"name": "Proteïnepudding", "entry_id": 4, "day": today_iso()}]
    client = Scripted(response(use("propose_photo", {**call, "photo_number": 1}),
                               stop="tool_use"))
    reply = await chat.ask(db, [], "This is the product", client=client, foods=logged,
                           photos=[SMALL])
    assert reply.text == "Shall I use this photo for Proteïnepudding?"
    # a photo that is not there goes back to the model
    client = Scripted(response(use("propose_photo", call), stop="tool_use"),
                      response(use("propose_photo", {**call, "photo_number": 1}, "call_2"),
                               stop="tool_use"))
    reply = await chat.ask(db, [], "Dit is het product", client=client, foods=here,
                           photos=[SMALL])
    assert client.sent[1]["messages"][-1]["content"][0]["is_error"] is True
    assert reply.picture["photo_number"] == 1


# --- the panel -------------------------------------------------------------------------------
COLORS = {"label": (250, 250, 250), "product": (120, 60, 30)}


def _file(kind: str) -> SmallFileUpload:
    """A photo of the label (white) or of the product (brown), as from his phone."""
    buf = io.BytesIO()
    Image.new("RGB", (2000, 1500), COLORS[kind]).save(buf, "JPEG")
    return SmallFileUpload(name=f"{kind}.jpg", content_type="image/jpeg", _data=buf.getvalue())


def _picture_of(db, food_id: int) -> str | None:
    """Which of his photos a food has as its picture."""
    path = db.get_food(food_id)["image_path"]
    if not path:
        return None
    data, _ = storage.photos.read(path)
    red = Image.open(io.BytesIO(data)).convert("RGB").getpixel((5, 5))[0]
    return "label" if red > 200 else "product"


@pytest.fixture()
def claude(monkeypatch):
    """The answers, one per question: ``claude(use(...), ...)``. Returns the
    clients, to see what was sent. No photos are found online."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")

    async def none(db, food, client=None, pick_it=True):
        return photopick.Found([], photopick.Pick())
    monkeypatch.setattr(photopick, "find", none)

    def script(*calls):
        clients, waiting = [], list(calls)

        def make():
            clients.append(Scripted(response(waiting.pop(0), stop="tool_use")))
            return clients[-1]
        monkeypatch.setattr(chat, "_client", make)
        return clients
    return script


def _picker(user, marker="ask-photo-upload"):
    return next(iter(user.find(marker=marker).elements))


async def _attach(user, *kinds, marker="ask-photo-upload") -> None:
    for kind in kinds:                                 # each in a request of its own
        await _picker(user, marker).handle_uploads([_file(kind)])
    note = {1: "Goes", 2: "Both go"}[len(kinds)] + " with your next message."
    await user.should_see(note, retries=50)


async def _send(user, words: str = "") -> None:
    if words:
        user.find(marker="ask-box").type(words)
    user.find(marker="ask-send").click()


async def _log_label(user) -> None:
    """The label alone, first: a card with its values."""
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _attach(user, "label")
    await _send(user, "Dit heb ik net gegeten")
    await user.should_see("Not in your library · your values", retries=30)


async def _add(db, user) -> dict:
    """Just this once and Add; the entry."""
    before = len(db.entries_for_day(today_iso()))
    if user.find(marker="ask-once-0").elements:
        user.find(marker="ask-once-0").click()
    user.find(marker="ask-add").click()
    for _ in range(100):
        rows = db.entries_for_day(today_iso())
        if len(rows) > before:
            return rows[-1]
        await asyncio.sleep(0.02)
    raise AssertionError("nothing was added")


async def test_the_product_and_its_label_in_one_go(seeded, user, claude):
    db, _ = seeded
    clients = claude(use("propose_log", {"items": [{**PUDDING, "photo_number": 2}]}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    assert _picker(user).props["multiple"] is True            # the gallery gives several
    await _attach(user, "label", "product")
    assert len(user.find(marker="ask-photo-waiting").elements) == 2
    await _send(user)
    await user.should_see("Not in your library · your values", retries=30)
    assert len(user.find(marker="ask-his-photo").elements) == 2
    sent = clients[0].sent[0]["messages"][-1]["content"]
    assert sum(b["type"] == "image" for b in sent) == 2
    assert sent[-1]["text"] == chat_photos.PHOTOS_QUESTION
    await user.should_see("Your earlier photos still go along.")
    entry = await _add(db, user)
    food = db.get_food(entry["food_id"])
    assert (food["energy_kcal"], food["sugar_g"], food["is_estimate"]) == (76, 4.3, 0)
    assert _picture_of(db, food["id"]) == "product"


async def test_the_camera_takes_them_one_by_one_and_a_cross_takes_one_off(seeded, user, claude):
    claude()
    await user.open("/library")
    user.find(marker="ask-open").click()
    camera = _picker(user, "ask-camera-upload")
    await camera.handle_uploads([_file("product")])
    await user.should_see("Goes with your next message.", retries=50)
    await camera.handle_uploads([_file("label")])
    await user.should_see("Both go with your next message.", retries=50)
    user.find(marker="ask-photo-remove-0").click()
    await user.should_see("Goes with your next message.")
    assert len(user.find(marker="ask-photo-waiting").elements) == 1
    for _ in range(chat_photos.MAX_PHOTOS - 1):
        await camera.handle_uploads([_file("label")])
    await user.should_see("All go with your next message.", retries=50)
    await camera.handle_uploads([_file("label")])
    await user.should_see("At most 4 photos go with one message.", retries=50)


async def test_a_photo_of_the_product_later_goes_on_the_card(seeded, user, claude):
    """Jesse: "als ik later in de conversatie een plaatje upload van het product
    zelf dan wordt het niet de afbeelding"."""
    db, _ = seeded
    clients = claude(use("propose_log", {"items": [{**PUDDING, "photo_number": 0}]}),
                     use("propose_photo", {"name": "Proteïnepudding", "photo_number": 2}))
    await _log_label(user)
    await user.should_not_see(marker="ask-photo-0")             # its label is no picture
    user.find(marker="ask-once-0").click()                       # he chose already
    next(iter(user.find(marker="ask-grams-0").elements)).value = 150
    await _attach(user, "product")
    await user.should_see("Your earlier photo still goes along.")        # the label
    await _send(user)
    await user.should_see("Here is one more photo.")
    await user.should_see(marker="ask-photo-0", retries=30)
    sent = clients[1].sent[0]["messages"][-1]["content"]
    assert sent[0]["text"] == "Photo 1 (sent earlier in this conversation):"
    # the same card, with what he did on it, and only once
    await user.should_see("This card is further down, with your photo.")
    assert len(user.find(marker="ask-add").elements) == 1
    user.find(marker="ask-add").click()
    await user.should_see("Added", retries=30)
    entry = db.entries_for_day(today_iso())[-1]
    assert entry["grams"] == 150 and entry["energy_kcal"] == pytest.approx(114)
    assert _picture_of(db, entry["food_id"]) == "product"


async def test_a_photo_later_is_for_the_whole_when_it_is_one_product(seeded, user, claude):
    db, ids = seeded
    claude(use("propose_log", {"together_name": "Tosti", "as_one": True, "items": [
        {"food_id": ids["oats"], "grams": 60}, {"food_id": ids["milk"], "grams": 40}]}),
           use("propose_photo", {"name": "Tosti", "photo_number": 1}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _send(user, "Tosti gegeten, als één product")
    await user.should_see(marker="ask-as-one-name", retries=30)
    await user.should_not_see(marker="ask-whole-photo")
    await _attach(user, "product")
    await _send(user, "Dit is hem")
    await user.should_see(marker="ask-whole-photo", retries=30)
    user.find(marker="ask-add").click()
    await user.should_see("Added", retries=30)
    entry = db.entries_for_day(today_iso())[-1]
    assert entry["name"] == "Tosti" and _picture_of(db, entry["food_id"]) == "product"


async def test_after_add_a_photo_becomes_its_picture_with_a_tap(seeded, user, claude):
    db, _ = seeded
    clients = claude(use("propose_log", {"items": [{**PUDDING, "photo_number": 0}]}),
                     use("propose_photo", {"name": "Proteïnepudding", "photo_number": 1}))
    await _log_label(user)
    entry = await _add(db, user)
    logged = len(db.entries_for_day(today_iso()))
    await user.should_see(marker="just-added", retries=30)                 # the day
    assert _picture_of(db, entry["food_id"]) is None
    user.find(marker="ask-open").click()
    await _attach(user, "product")
    await user.should_not_see("Your earlier photo still goes along.")      # that one is done
    await _send(user, "Dit is het product")
    await user.should_see("Zal ik deze foto gebruiken voor Proteïnepudding?", retries=30)
    sent = clients[1].sent[0]["messages"][-1]["content"]
    assert sum(b["type"] == "image" for b in sent) == 1
    assert _picture_of(db, entry["food_id"]) is None             # only with his tap
    scrolled = []
    user.javascript_rules[re.compile(re.escape(today._TO_WHAT_WAS_ADDED))] = scrolled.append
    user.find(marker="ask-picture-use").click()
    await user.should_not_see(marker="ask-box")                  # the day, without the chat
    await _until(lambda: scrolled, "the page scrolled to the line with the photo")
    lit, = user.find(marker="just-added").elements
    assert f'entry-{entry["entry_id"]}' in lit._markers
    await user.should_not_see(marker="undo-bar")                 # that was for Add
    assert _picture_of(db, entry["food_id"]) == "product"
    assert len(db.entries_for_day(today_iso())) == logged         # nothing logged twice


async def test_no_leaves_the_picture_as_it_is(seeded, user, claude):
    db, _ = seeded
    claude(use("propose_food", {**LABEL, "photo_number": 0}),
           use("propose_photo", {"name": "Skyr naturel", "photo_number": 1}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _send(user, "Voeg deze toe")
    await user.should_see("Skyr naturel · Milbona", retries=30)
    user.find(marker="ask-food-check").click()
    await user.should_see("Check the new food")
    user.find(marker="food-save").click()
    await user.should_see("Saved in your library.")
    food, = [f for f in db.foods() if f["name"] == "Skyr naturel"]
    db.set_food_photo(food["id"], "mine.jpg")
    await _attach(user, "product")
    await _send(user, "Dit is hem")
    await user.should_see(marker="ask-picture", retries=30)
    user.find(marker="ask-picture-no").click()
    await user.should_see("Not used.")
    assert db.get_food(food["id"])["image_path"] == "mine.jpg"


async def test_a_photo_for_a_new_food_goes_along_into_its_form(seeded, user, claude):
    db, _ = seeded
    claude(use("propose_food", {**LABEL, "photo_number": 0}),
           use("propose_photo", {"name": "Skyr naturel", "photo_number": 2}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _attach(user, "label")
    await _send(user, "Voeg deze toe aan mijn bibliotheek")
    await user.should_see("Skyr naturel · Milbona", retries=30)
    await user.should_not_see(marker="ask-food-photo")
    await _attach(user, "product")
    await _send(user, "En dit is het product")
    await user.should_see(marker="ask-food-photo", retries=30)
    user.find(marker="ask-food-check").click()
    await user.should_see("Check the new food")
    user.find(marker="food-save").click()
    await user.should_see("Saved in your library.")
    food, = [f for f in db.foods() if f["name"] == "Skyr naturel"]
    assert _picture_of(db, food["id"]) == "product"


@pytest.mark.parametrize("tool", ["propose_log", "propose_food"])
async def test_his_photo_of_a_product_on_jumbos_site_gives_way_to_jumbos(
        seeded, user, claude, monkeypatch, tool):
    """The bar in his hand, "Voeg toe": the card and his log or library get
    the photo on Jumbo's product page, not his."""
    from tests.test_chat_jumbo import PHOTO, fetched, found, page
    db, _ = seeded
    monkeypatch.setitem(chat._web, "off", False)
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        found(tool, photo_number=1), fetched(page())))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _attach(user, "product")
    await _send(user, "Voeg toe")
    if tool == "propose_log":
        await user.should_see("label values from Jumbo (€ 2.89 for 225 g)", retries=30)
        shown, = user.find(marker="ask-photo-0").elements
        assert shown.source == PHOTO
        food = db.get_food((await _add(db, user))["food_id"])
    else:
        await user.should_see("€ 2.89 for 225 g at Jumbo", retries=30)
        await user.should_not_see(marker="ask-food-photo")             # his photo
        user.find(marker="ask-food-check").click()
        await user.should_see("Check the new food")
        user.find(marker="food-save").click()
        await user.should_see("Saved in your library.")
        food, = [f for f in db.foods() if f["name"] == "Evergreen Krenten 6x2 biscuits"]
    assert food["image_path"] == PHOTO                       # Jumbo's, kept as its address


async def test_the_label_later_keeps_the_product_as_the_picture(seeded, user, claude):
    db, _ = seeded
    claude(use("propose_log", {"items": [{**PUDDING, "per_100g": {**VALUES, "energy_kcal": 90},
                                          "photo_number": 1}]}),
           use("propose_log", {"items": [{**PUDDING, "photo_number": 1}]}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _attach(user, "product")
    await _send(user, "Dit heb ik net gegeten")
    await user.should_see("180 kcal together", retries=30)
    await _attach(user, "label")
    await _send(user, "En dit is het etiket")
    await user.should_see("152 kcal together", retries=30)
    await user.should_see("Replaced by the newer proposal below.")
    entry = await _add(db, user)
    assert _picture_of(db, entry["food_id"]) == "product"


def test_the_label_after_add_replaces_the_values_and_keeps_the_picture(seeded):
    """The card was added with his photo of the product; then comes its label:
    the same food instead of the logged one, with the picture it has."""
    db, ids = seeded
    card = chat_actions.check(db, {"items": [KAPSALON]})["proposal"]
    values = chat_actions.check_food(db, {"name": "x", "estimate": True, "per_100g": ESTIMATE},
                                     for_form=True)["proposal"]
    chat_actions.fill_estimates(card, [values], "Balanced")
    card["items"][0].update(choice="once", image_path="his-own.jpg")
    old, = chat_actions.apply(db, card)
    assert card["entry_ids"] == [old]

    def instead(**item):
        return chat_actions.check(db, {"replaces": [old], "items": [{**PUDDING, **item}]})[
            "proposal"]["items"][0]
    assert instead(name="Kapsalon groot")["image_path"] == "his-own.jpg"
    assert "image_path" not in instead(name="Kapsalon", photo_number=1)   # a new photo shows it
    assert "image_path" not in instead(name="Zalm")                       # something else


def test_a_new_photo_of_something_logged_once_before_is_its_picture(seeded):
    """Without one it keeps the picture it had."""
    db, _ = seeded
    values = chat_actions.check_food(db, {"name": "Kapsalon", "estimate": True,
                                          "per_100g": ESTIMATE}, for_form=True)["proposal"]
    db.add_entries(today_iso(), [(chat_actions.once(
        {**values, "image_path": "last-time.jpg"}), 450)])
    once_id = db.once_foods()[0]["id"]

    def again(**item):
        return chat_actions.check(db, {"items": [{"same_as": once_id, "grams": 400, **item}]})[
            "proposal"]["items"][0]
    assert again(photo_number=1)["photo_number"] == 1
    assert "photo_number" not in again() and again()["image_path"] == "last-time.jpg"


async def test_send_waits_for_photos_that_are_still_on_their_way(seeded, user, claude,
                                                                 monkeypatch):
    clients = claude(use("propose_log", {"items": [{**PUDDING, "photo_number": 1}]}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    gallery = user.find(marker="ask-photo-upload")
    gallery.trigger("added", 2)                    # he picked two: the browser says so at once
    await user.should_see("Uploading 2 photos…")
    await _picker(user).handle_uploads([_file("product")])
    await user.should_see("Uploading a photo…", retries=50)
    await _send(user, "Net gegeten")
    await asyncio.sleep(0.3)
    assert clients == []                                       # the second is still coming
    await _picker(user).handle_uploads([_file("label")])
    await user.should_see("Not in your library · your values", retries=50)
    sent = clients[0].sent[0]["messages"][-1]["content"]
    assert sum(b["type"] == "image" for b in sent) == 2 and sent[-1]["text"] == "Net gegeten"
    # one that never comes: said, and the next tap goes without it
    monkeypatch.setattr(ask, "UPLOAD_WAIT", 1)
    gallery.trigger("added", 1)
    await _send(user, "En nu?")
    await user.should_see("A photo is not coming through.", retries=30)
    assert len(clients) == 1
    await user.should_not_see("Uploading a photo…")


async def test_a_photo_that_is_lost_or_left_out_is_said(seeded, user, claude):
    claude()
    await user.open("/library")
    user.find(marker="ask-open").click()
    gallery = user.find(marker="ask-photo-upload")
    gallery.trigger("added", 1)
    gallery.trigger("failed", 1)
    await user.should_see("A photo did not come through. Pick it again.")
    await user.should_not_see("Uploading a photo…")
    gallery.trigger("rejected", ["max-files", "max-files"])
    await user.should_see("At most 4 photos at a time: the rest is left out.")
    gallery.trigger("rejected", ["max-file-size"])
    await user.should_see("That photo is too large (at most 25 MB).")


def test_the_screen_gets_a_small_copy_of_a_photo():
    """The panel sends its photos to the browser at every redraw."""
    noise = Image.effect_noise((2400, 1800), 60).convert("RGB")
    buf = io.BytesIO()
    noise.save(buf, "JPEG", quality=92)
    photo = labels.for_chat(buf.getvalue())
    assert photo["mime"] == "image/webp"
    assert photo["thumb"].startswith("data:image/webp;base64,")
    assert len(photo["thumb"]) * 5 < len(photo["data"])
    assert ask._small(photo) == photo["thumb"]
    assert ask._small(SMALL) == "data:image/webp;base64,AAAA"
    with pytest.raises(ValueError, match="not a photo"):
        labels.for_chat(b"no photo")


async def test_an_estimate_on_its_way_still_lands_on_the_card(seeded, user, monkeypatch):
    """The card comes before its estimate. A photo sent meanwhile goes on that
    same card, and the values still arrive on it."""
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    go_on = asyncio.Event()
    card = use("propose_log", {"items": [{**KAPSALON, "photo_number": 0}]})
    later = use("propose_photo", {"name": "Kapsalon", "photo_number": 1})

    class Slow(Scripted):
        async def create(self, **kwargs):
            if kwargs["tools"][0]["name"] == "estimates":
                await go_on.wait()
            return await super().create(**kwargs)
    answers = [Slow(response(card, stop="tool_use"), estimated(ESTIMATE)),
               Slow(response(later, stop="tool_use"))]
    monkeypatch.setattr(chat, "_client", lambda: answers.pop(0))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _send(user, "Kapsalon gegeten")
    await user.should_see(marker="ask-estimating-0", retries=30)
    await _attach(user, "product")
    await _send(user, "Dit was hem")
    await user.should_see(marker="ask-photo-0", retries=30)
    await user.should_see(marker="ask-estimating-0")
    go_on.set()
    await user.should_see("1035 kcal together", retries=30)
    entry = await _add(db, user)
    assert entry["energy_kcal"] == pytest.approx(1035)
    assert _picture_of(db, entry["food_id"]) == "product"
