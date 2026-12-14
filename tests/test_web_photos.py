"""A food's photo that is still a web address (a store's site refused the
server's download when it was saved, while the phone shows the photo fine):
the app gets its own copy through the browser by itself. The food form does
it as soon as it shows such a photo; every page does it in the background for
saved foods (ui.keep_web_photos), once after the app starts and again after a
save kept a web address. Nobody taps a button for it any more."""
from __future__ import annotations

import asyncio
import base64
import io
import re

import pytest
from nicegui import ui
from PIL import Image

from nutrition.core import config

pytestmark = pytest.mark.web_photos

TOBLERONE = "https://shop.example/images/toblerone.jpg"
OTHER = "https://shop.example/images/other.jpg"
FETCH = re.compile(r"(?s).*fetch\(")          # ui.photo_from_browser's script


def _jpeg(width: int = 400, height: int = 300) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "orange").save(buf, "JPEG")
    return buf.getvalue()


def _browser(user, answers: dict[str, bytes | None]) -> list[str]:
    """The browser's answer per web address (None: it can't have it either);
    returns the addresses it was asked for, in order."""
    asked: list[str] = []

    def answer(match):
        url = next(u for u in answers if u in match.string)
        asked.append(url)
        data = answers[url]
        return None if data is None else (
            "data:image/jpeg;base64," + base64.b64encode(data).decode())
    user.javascript_rules[FETCH] = answer
    return asked


def _link(db, food_id: int, url: str) -> None:
    """A web address as the food's photo: the tests have no network, so the
    download fails, as it does for a store that refuses the server."""
    db.set_food_photo(food_id, url)
    assert db.get_food(food_id)["image_path"] == url


async def _until(test, seconds: float = 3.0) -> bool:
    for _ in range(int(seconds / 0.05)):
        if test():
            return True
        await asyncio.sleep(0.05)
    return test()


async def test_a_page_gives_a_saved_food_its_own_copy_of_a_web_photo(seeded, user):
    db, ids = seeded
    _link(db, ids["chicken"], TOBLERONE)
    _link(db, ids["wit"], TOBLERONE)            # a variation sharing the photo
    asked = _browser(user, {TOBLERONE: _jpeg()})
    await user.open("/")
    assert await _until(lambda: not db.get_food(ids["chicken"])["image_path"].startswith("http"))
    name = db.get_food(ids["chicken"])["image_path"]
    assert db.get_food(ids["wit"])["image_path"] == name        # fetched once, for both
    assert asked == [TOBLERONE]
    data, _ = db.photos.read(name)
    assert Image.open(io.BytesIO(data)).size == (400, 300)      # the same picture


async def test_it_tries_once_and_again_only_after_a_save_kept_another_web_address(seeded, user):
    db, ids = seeded
    _link(db, ids["chicken"], TOBLERONE)
    asked = _browser(user, {TOBLERONE: None, OTHER: _jpeg()})
    await user.open("/")
    assert await _until(lambda: asked == [TOBLERONE])
    await asyncio.sleep(0.2)
    assert db.get_food(ids["chicken"])["image_path"] == TOBLERONE   # stays a link
    await user.open("/library")
    await asyncio.sleep(0.3)
    assert asked == [TOBLERONE]                 # not again on every page
    _link(db, ids["oats"], OTHER)               # a save that kept a web address
    await user.open("/")
    assert await _until(lambda: not db.get_food(ids["oats"])["image_path"].startswith("http"))
    assert asked == [TOBLERONE, OTHER]          # only the new one; the other failed before
    assert db.get_food(ids["chicken"])["image_path"] == TOBLERONE


async def test_what_is_not_a_picture_is_never_kept(seeded, user):
    db, ids = seeded
    _link(db, ids["chicken"], TOBLERONE)
    asked = _browser(user, {TOBLERONE: b"<html>Access denied</html>"})
    await user.open("/")
    assert await _until(lambda: asked == [TOBLERONE])
    await asyncio.sleep(0.2)
    assert db.get_food(ids["chicken"])["image_path"] == TOBLERONE


async def _new_food_with_link(user, url: str) -> None:
    await user.open("/library")
    user.find(marker="tile-addfood").click()
    await user.should_see("New product")
    name = next(e for e in user.find(kind=ui.input).elements if e.props.get("label") == "Name")
    name.value = "Toblerone"
    box = next(e for e in user.find(kind=ui.input).elements
               if e.props.get("placeholder") == "or paste an image URL…")
    box.value = url
    user.find(marker="photo-link").click()


async def test_the_food_form_keeps_its_own_copy_of_a_web_photo(seeded, user):
    db, _ = seeded
    asked = _browser(user, {TOBLERONE: _jpeg()})
    await _new_food_with_link(user, TOBLERONE)
    assert await _until(lambda: any(config.IMAGES_DIR.iterdir()))   # the copy, as an upload
    await user.should_not_see("Save a local copy")
    user.find(marker="food-save").click()
    await user.should_see("Saved")
    food, = [f for f in db.foods() if f["name"] == "Toblerone"]
    assert not food["image_path"].startswith("http") and db.photos.exists(food["image_path"])
    assert asked == [TOBLERONE]


async def test_when_the_browser_cant_have_it_the_form_just_keeps_the_link(seeded, user):
    db, _ = seeded
    asked = _browser(user, {TOBLERONE: None})
    await _new_food_with_link(user, TOBLERONE)
    assert await _until(lambda: asked == [TOBLERONE])
    await user.should_not_see("Save a local copy")
    await user.should_not_see("couldn't be saved")
    user.find(marker="food-save").click()
    await user.should_see("Saved")
    food, = [f for f in db.foods() if f["name"] == "Toblerone"]
    assert food["image_path"] == TOBLERONE      # the server couldn't either: a link it stays
