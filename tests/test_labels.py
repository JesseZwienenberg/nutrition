"""Reading a food label from a photo (nutrition/labels.py) and the "Read a
label" button of the food form, with a scripted client: no network, no key."""
from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from nutrition import chat, chat_actions, labels, settings
from tests.test_chat import Scripted, response, text, use

SKYR = {"name": "Skyr naturel", "brand": "Milbona", "estimate": False,
        "per_100g": {"energy_kcal": 63, "protein_g": 11, "carbs_g": 4, "sugar_g": 4,
                     "fat_g": 0.2, "saturated_g": 0.1, "salt_g": 0.1},
        "serving_grams": 150, "serving_label": "bakje"}


def photo(size=(3000, 2000), fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, fmt)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def test_a_photo_is_turned_and_scaled_down_before_it_is_sent():
    image, mime = labels.prepare(photo())
    assert mime == "image/webp"
    assert max(Image.open(io.BytesIO(image)).size) <= labels.MAX_SIDE
    small, _ = labels.prepare(photo((800, 600), "PNG"))
    assert Image.open(io.BytesIO(small)).size == (800, 600)     # never made larger
    with pytest.raises(ValueError, match="not a photo"):
        labels.prepare(b"%PDF-1.4 not an image")


async def test_a_label_is_read_into_values_and_counted(db):
    client = Scripted(response(text("Reading it."),
                               use("propose_food", {**SKYR, "estimate": True}),
                               stop="tool_use", tokens=(2500, 400)))
    reading = await labels.read(db, photo(), client=client)
    assert reading.error == "" and reading.model == chat.MODELS["fast"]
    v = reading.values
    assert (v["name"], v["brand"], v["energy_kcal"], v["protein_g"]) == (
        "Skyr naturel", "Milbona", 63, 11)
    assert v["is_estimate"] == 0                     # a label, whatever the model said
    assert v["sodium_mg"] == pytest.approx(40)
    assert reading.serving_given and v["serving_grams"] == 150
    assert reading.missing == ["fiber_g"]            # neither given nor alcohol

    sent, = client.sent
    assert sent["tools"] == [chat_actions.PROPOSE_FOOD]
    assert "kcal" in sent["system"] and "waarvan suikers" in sent["system"]
    image, words = sent["messages"][0]["content"]
    assert image["type"] == "image" and image["source"]["media_type"] == "image/webp"
    assert max(Image.open(io.BytesIO(base64.b64decode(image["source"]["data"]))).size) \
        <= labels.MAX_SIDE
    assert words == {"type": "text", "text": labels.INSTRUCTION}

    spent = chat.usage(db)
    assert (spent["labels"], spent["questions"], spent["input_tokens"]) == (1, 0, 2500)
    assert spent["cost"] == pytest.approx(chat.cost(chat.MODELS["fast"], 2500, 400))


async def test_the_form_holds_the_name_so_it_may_be_missing_or_known(seeded):
    db, _ = seeded
    known = {**SKYR, "name": "Chicken breast", "brand": ""}
    reading = await labels.read(db, photo(), client=Scripted(
        response(use("propose_food", known), stop="tool_use")))
    assert reading.values["name"] == "Chicken breast"
    nameless = {k: v for k, v in SKYR.items() if k not in ("name", "brand", "serving_grams")}
    reading = await labels.read(db, photo(), client=Scripted(
        response(use("propose_food", nameless), stop="tool_use")))
    assert reading.values["name"] == "" and not reading.serving_given


async def test_values_that_do_not_add_up_go_back_once(db):
    wrong = {**SKYR, "per_100g": {**SKYR["per_100g"], "sugar_g": 40}}
    client = Scripted(response(use("propose_food", wrong), stop="tool_use"),
                      response(use("propose_food", SKYR, "call_2"), stop="tool_use"))
    reading = await labels.read(db, photo(), client=client)
    assert reading.error == "" and reading.values["sugar_g"] == 4
    told = client.sent[1]["messages"][-1]["content"][0]
    assert told["is_error"] is True and "sugar_g is more than carbs_g" in told["content"]
    assert chat.usage(db)["labels"] == 1                       # one photo, two calls

    twice = await labels.read(db, photo(), client=Scripted(
        response(use("propose_food", wrong), stop="tool_use"),
        response(use("propose_food", wrong), stop="tool_use")))
    assert twice.values is None and "don't add up" in twice.error


async def test_what_cannot_be_read_is_said(db):
    blurred = await labels.read(db, photo(), client=Scripted(
        response(text("The photo is too blurred to read the table."))))
    assert blurred.values is None and blurred.error.startswith("The photo is too blurred")
    cut = await labels.read(db, photo(), client=Scripted(response(stop="max_tokens")))
    assert "ran out of room" in cut.error

    class Broken(Scripted):
        async def create(self, **kwargs):
            raise RuntimeError("overloaded")
    failed = await labels.read(db, photo(), client=Broken())
    assert failed.values is None and "overloaded" in failed.error
    not_a_photo = await labels.read(db, b"plain text", client=Scripted())
    assert "not a photo" in not_a_photo.error


async def test_the_model_is_a_setting_and_the_budget_holds(db, monkeypatch):
    settings.set_value(db, "label_model", "balanced")
    client = Scripted(response(use("propose_food", SKYR), stop="tool_use"))
    reading = await labels.read(db, photo(), client=client)
    assert client.sent[0]["model"] == chat.MODELS["balanced"] == reading.model

    no_key = await labels.read(db, photo())
    assert "ANTHROPIC_API_KEY" in no_key.error
    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "0")
    broke = await labels.read(db, photo(), client=Scripted())
    assert "budget" in broke.error


# --- the button in the food form --------------------------------------------------
async def _upload(user, data: bytes) -> None:
    from nicegui.elements.upload_files import SmallFileUpload
    picker = next(iter(user.find(marker="label-upload").elements))
    await picker.handle_uploads([SmallFileUpload(name="label.jpg",
                                                 content_type="image/jpeg", _data=data)])


def _box(user, label: str):
    from nicegui import ui
    return next(e for e in user.find(kind=ui.input).elements if e.props.get("label") == label)


async def test_a_photo_fills_in_the_form_and_only_save_adds_the_food(seeded, user, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    beer = {"name": "Radler", "brand": "Bavaria", "estimate": False,
            "per_100g": {"energy_kcal": 30, "carbs_g": 6.5, "sugar_g": 6, "alcohol_g": 1.58}}
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(use("propose_food", beer), stop="tool_use")))
    await user.open("/library")
    user.find(marker="tile-addfood").click()
    await user.should_see("New product")
    await user.should_see(marker="label-read")
    _box(user, "Name").value = "Radler 2.0"          # typed first: stays
    await _upload(user, photo())
    await user.should_see("Filled in from the photo", retries=50)
    await user.should_see("Not on the label, or not readable: protein, fat, "
                          "saturated fat, fiber, salt (set to 0).")
    assert _box(user, "Calories (kcal)").value == "30"
    assert _box(user, "Carbs (g)").value == "6.5"
    assert _box(user, "Name").value == "Radler 2.0"
    assert _box(user, "Brand").value == "Bavaria"
    assert [f for f in db.foods() if f["brand"] == "Bavaria"] == []
    user.find(marker="food-save").click()
    await user.should_see("Saved")
    food, = [f for f in db.foods() if f["brand"] == "Bavaria"]
    assert (food["name"], food["energy_kcal"], food["is_estimate"]) == ("Radler 2.0", 30, 0)
    assert food["alcohol_g"] == pytest.approx(1.58, abs=0.01)
    assert chat.usage(db)["labels"] == 1


async def test_a_failed_reading_changes_nothing_in_the_form(seeded, user, monkeypatch):
    db, ids = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(text("There is no nutrition table on this photo."))))
    await user.open(f'/food/{ids["chicken"]}')
    user.find("Edit").click()
    await user.should_see("Edit product")
    before = _box(user, "Calories (kcal)").value
    await _upload(user, photo())
    await user.should_see("There is no nutrition table on this photo.", retries=50)
    assert _box(user, "Calories (kcal)").value == before
    await user.should_not_see("Filled in from the photo")


async def test_without_a_key_there_is_no_button(seeded, user):
    await user.open("/library")
    user.find(marker="tile-addfood").click()
    await user.should_see("New product")
    await user.should_not_see(marker="label-read")
