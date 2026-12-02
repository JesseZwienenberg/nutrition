"""A photo of your plate in the chat: Claude proposes what to log, you correct
the amounts, and you decide per food that is not in your library whether it
goes into the library or is logged just this once. Scripted client: no
network, no key."""
from __future__ import annotations

import io

import pytest
from nicegui.elements.upload_files import SmallFileUpload
from PIL import Image

from nutrition import chat, chat_actions
from nutrition.db import today_iso
from tests.test_chat import Scripted, response, text, use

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
    reply = await chat.ask(db, [], "What is on my plate?", client=client, photo=sent)
    first = client.sent[0]
    assert first["max_tokens"] == chat.MAX_TOKENS_PHOTO
    image, words = first["messages"][-1]["content"]
    assert image == {"type": "image", "source": {"type": "base64",
                                                 "media_type": "image/webp", "data": "AAAA"}}
    assert words == {"type": "text", "text": "What is on my plate?"}
    assert "photo of his plate" in first["system"]
    history = [{"role": "user", "content": "What is on my plate?"},
               {"role": "assistant", "content": reply.text}]
    await chat.ask(db, history, "The rice was 300 g", client=client)
    later = client.sent[1]
    assert later["max_tokens"] == chat.MAX_TOKENS
    assert all(isinstance(m["content"], str) for m in later["messages"])   # no photo again


# --- the panel ------------------------------------------------------------------------
def _scripted(ids, monkeypatch):
    plate = {"items": [{"food_id": ids["chicken"], "grams": 150}, KAPSALON]}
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
    assert sent[1]["text"] == "What is on my plate? Estimate it for my log."
    # the chat ran on Fast; the kapsalon's values came from Balanced, with the photo
    assert clients[0].sent[0]["model"] == chat.MODELS["fast"]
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
    await user.should_not_see("What is on my plate?")
