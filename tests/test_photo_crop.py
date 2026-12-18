"""Cropping a food's photo: the picture handling, and a photo that is still a
web address the server can't download (a store's photo the phone shows fine:
the browser's copy is cropped instead). The dragging itself is browser-side."""
from __future__ import annotations

import asyncio
import base64
import io
import re

import pytest
from PIL import Image

from nutrition import photo_crop


def _png(width: int, height: int, color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, "PNG")
    return buf.getvalue()


def _size(data: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(data)).size


def test_the_box_is_cut_out_of_the_picture():
    data, ext = photo_crop.crop_image(_png(200, 100), (0.25, 0.0, 0.75, 1.0))
    assert _size(data) == (100, 100)
    assert ext == ".jpg"


def test_the_whole_picture_stays_the_same_size():
    data, _ = photo_crop.crop_image(_png(120, 80), (0, 0, 1, 1))
    assert _size(data) == (120, 80)


def test_a_box_outside_the_picture_is_clamped_to_it():
    data, _ = photo_crop.crop_image(_png(100, 100), (-0.5, 0.5, 2.0, 3.0))
    assert _size(data) == (100, 50)


def test_a_picture_with_transparency_stays_a_png():
    buf = io.BytesIO()
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(buf, "PNG")
    data, ext = photo_crop.crop_image(buf.getvalue(), (0, 0, 0.5, 0.5))
    assert ext == ".png"
    assert _size(data) == (20, 20)


@pytest.mark.parametrize("box", [(0.5, 0, 0.5, 1), (0.6, 0, 0.4, 1), (0, 0.5, 1, 0.5),
                                 (0, 0, 1), "abc", None, (0, 0, "x", 1)])
def test_an_empty_or_malformed_box_is_refused(box):
    with pytest.raises(ValueError):
        photo_crop.crop_image(_png(50, 50), box)


def test_something_that_is_not_a_picture_is_refused():
    with pytest.raises(ValueError):
        photo_crop.crop_image(b"this is not an image", (0, 0, 1, 1))


def test_a_very_thin_box_still_gives_at_least_one_pixel():
    data, _ = photo_crop.crop_image(_png(100, 100), (0.5, 0.5, 0.5001, 0.5001))
    assert min(_size(data)) >= 1


# --- turning a quarter at a time ---------------------------------------------
RED, BLUE = (220, 20, 20), (20, 20, 220)


def _red_left_blue_right(width: int = 200, height: int = 100) -> bytes:
    img = Image.new("RGB", (width, height), BLUE)
    img.paste(RED, (0, 0, width // 2, height))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _colour(data: bytes) -> tuple[int, int, int]:
    """The colour in the middle of a picture (a JPEG is never exact)."""
    img = Image.open(io.BytesIO(data)).convert("RGB")
    r, g, b = img.getpixel((img.width // 2, img.height // 2))
    return RED if r > b else BLUE


@pytest.mark.parametrize("turns, size", [(0, (200, 100)), (1, (100, 200)), (2, (200, 100)),
                                         (3, (100, 200)), (4, (200, 100)), (-1, (100, 200))])
def test_a_turned_picture_swaps_width_and_height_on_every_quarter(turns, size):
    data, _ = photo_crop.crop_image(_red_left_blue_right(), (0, 0, 1, 1), turns)
    assert _size(data) == size


@pytest.mark.parametrize("turns, top, bottom", [(1, RED, BLUE), (3, BLUE, RED), (-1, BLUE, RED)])
def test_a_quarter_turn_goes_to_the_right(turns, top, bottom):
    """Red on the left: a quarter to the right puts it on top, three quarters
    (or one to the left) at the bottom. The box is of the turned picture."""
    picture = _red_left_blue_right()
    upper, _ = photo_crop.crop_image(picture, (0, 0, 1, 0.5), turns)
    lower, _ = photo_crop.crop_image(picture, (0, 0.5, 1, 1), turns)
    assert _size(upper) == (100, 100)
    assert (_colour(upper), _colour(lower)) == (top, bottom)


def test_upside_down_puts_the_left_on_the_right():
    left, _ = photo_crop.crop_image(_red_left_blue_right(), (0, 0, 0.5, 1), 2)
    assert _colour(left) == BLUE


@pytest.mark.parametrize("turns", [0.5, "x", None, [1], True])
def test_turns_that_are_not_a_whole_number_are_refused(turns):
    with pytest.raises(ValueError, match="quarter turns"):
        photo_crop.crop_image(_png(50, 50), (0, 0, 1, 1), turns)


def test_turns_may_come_as_a_whole_float_from_the_browser():
    data, _ = photo_crop.crop_image(_png(60, 30), (0, 0, 1, 1), 1.0)
    assert _size(data) == (30, 60)


# --- a photo that is still a web address -------------------------------------
WEB_PHOTO = "https://shop.example/images/toblerone.jpg"
FETCH = re.compile(r"(?s).*fetch\(")          # photo_from_browser's script
BOX = re.compile(r".*window\.__crop\b")       # the dialog asking for the box


def _jpeg(width: int = 400, height: int = 300) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "orange").save(buf, "JPEG")
    return buf.getvalue()


def _web_photo(db, food_id: int) -> None:
    """Give the food a web address as its photo. The tests have no network,
    so the download fails, as it does for a store that refuses the server:
    the address is kept, as it was for the Toblerone."""
    db.set_food_photo(food_id, WEB_PHOTO)
    assert db.get_food(food_id)["image_path"] == WEB_PHOTO


def _browser_has(user, data: bytes | None) -> list[str]:
    """The browser's answer to photo_from_browser; returns the scripts it ran."""
    asked: list[str] = []

    def answer(match):
        asked.append(match.string)
        return None if data is None else (
            "data:image/jpeg;base64," + base64.b64encode(data).decode())
    user.javascript_rules[FETCH] = answer
    return asked


async def _crop_on_food_page(user, food_id: int, box=(0.25, 0, 0.75, 1)) -> None:
    user.javascript_rules[BOX] = lambda _: list(box)   # default: the middle half
    await user.open(f"/food/{food_id}")
    user.find(marker="food-photo").click()
    await user.should_see(marker="save-crop")
    user.find(marker="save-crop").click()


async def test_a_web_photo_the_server_cant_download_is_cropped_from_the_browsers_copy(
        seeded, user):
    db, ids = seeded
    _web_photo(db, ids["chicken"])
    asked = _browser_has(user, _jpeg(400, 300))
    await _crop_on_food_page(user, ids["chicken"])
    await user.should_see("Photo cropped")
    assert len(asked) == 1 and WEB_PHOTO in asked[0]
    food = db.get_food(ids["chicken"])
    assert not food["image_path"].startswith("http")       # now a photo of its own
    data, _ = db.photos.read(food["image_path"])
    assert Image.open(io.BytesIO(data)).size == (200, 300)  # of 400 × 300


async def test_when_the_browser_cant_have_it_either_it_says_so_and_changes_nothing(
        seeded, user):
    db, ids = seeded
    _web_photo(db, ids["chicken"])
    _browser_has(user, None)        # e.g. the website doesn't let other pages read it
    await _crop_on_food_page(user, ids["chicken"])
    await user.should_see("Couldn't crop: the app couldn't get a copy of this photo "
                          "from the website it's on. Choose another photo, then crop "
                          "that one.")
    assert db.get_food(ids["chicken"])["image_path"] == WEB_PHOTO


async def test_a_web_photo_the_server_can_download_is_cropped_without_the_browser(
        seeded, user, monkeypatch):
    db, ids = seeded
    _web_photo(db, ids["chicken"])

    class Answer:
        content = _jpeg(400, 300)

        def raise_for_status(self):
            pass
    monkeypatch.setattr(photo_crop.requests, "get", lambda url, **_: Answer())
    asked = _browser_has(user, None)
    await _crop_on_food_page(user, ids["chicken"])
    await user.should_see("Photo cropped")
    assert asked == []
    data, _ = db.photos.read(db.get_food(ids["chicken"])["image_path"])
    assert Image.open(io.BytesIO(data)).size == (200, 300)


async def test_the_dialog_has_rotate_and_saves_the_turned_picture(seeded, user):
    """The browser hands over the box and, fifth, the quarter turns: the
    middle half of a 400 × 300 photo turned a quarter is 300 × 200."""
    db, ids = seeded
    _web_photo(db, ids["chicken"])
    _browser_has(user, _jpeg(400, 300))
    await _crop_on_food_page(user, ids["chicken"], box=(0, 0.25, 1, 0.75, 1))
    await user.should_see("Photo cropped")
    data, _ = db.photos.read(db.get_food(ids["chicken"])["image_path"])
    assert Image.open(io.BytesIO(data)).size == (300, 200)


async def test_the_rotate_button_asks_the_browser_to_turn_it(seeded, user):
    db, ids = seeded
    _web_photo(db, ids["chicken"])
    turned: list[str] = []
    user.javascript_rules[re.compile(r".*__cropRotate")] = lambda m: turned.append(m.string)
    await user.open(f"/food/{ids['chicken']}")
    user.find(marker="food-photo").click()
    await user.should_see(marker="crop-rotate")
    user.find(marker="crop-rotate").click()
    for _ in range(100):            # the call goes out with the next message
        if turned:
            break
        await asyncio.sleep(0.01)
    assert turned == ["window.__cropRotate && window.__cropRotate()"]


def test_crop_food_photo_turns_before_it_crops(seeded):
    db, ids = seeded
    _web_photo(db, ids["chicken"])
    name = photo_crop.crop_food_photo(db, ids["chicken"], (0, 0, 1, 0.5), _jpeg(400, 300), 3)
    data, _ = db.photos.read(name)
    assert Image.open(io.BytesIO(data)).size == (300, 200)


def test_only_a_web_address_is_worth_asking_the_browser_for(seeded):
    db, ids = seeded
    _web_photo(db, ids["chicken"])
    with pytest.raises(photo_crop.NotDownloaded) as raised:
        photo_crop.crop_food_photo(db, ids["chicken"], (0, 0, 1, 1))
    assert raised.value.url == WEB_PHOTO
    db.set_food_photo(ids["oats"], "gone.jpg")             # a photo of ours that isn't there
    with pytest.raises(ValueError, match="no photo that can be loaded") as raised:
        photo_crop.crop_food_photo(db, ids["oats"], (0, 0, 1, 1))
    assert not isinstance(raised.value, photo_crop.NotDownloaded)


def test_the_bytes_the_browser_hands_over_are_cropped_like_a_download(seeded):
    db, ids = seeded
    _web_photo(db, ids["chicken"])
    name = photo_crop.crop_food_photo(db, ids["chicken"], (0, 0, 0.5, 0.5), _jpeg(400, 300))
    assert db.get_food(ids["chicken"])["image_path"] == name
    data, _ = db.photos.read(name)
    assert Image.open(io.BytesIO(data)).size == (200, 150)
