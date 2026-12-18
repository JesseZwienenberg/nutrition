"""Choosing a food's photo from Open Food Facts with Claude's pick:
importer.off_photos / off_photo_list, photopick.pick / prepare, and the
chooser on a food's page and in the food form. No network (requests is
mocked), no key (scripted client)."""
from __future__ import annotations

import asyncio
import io

import pytest
from nicegui.testing import User

from nutrition import chat, importer, photopick
from nutrition.core import config
from tests.test_chat import Scripted, response, use

CODE = "7614500010013"
BASE = "https://images.openfoodfacts.org/images/products/761/450/001/0013/"


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)



def _jpeg(w: int = 400, h: int = 300) -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (w, h), (180, 120, 40)).save(buffer, "JPEG")
    return buffer.getvalue()


IMAGES = {   # the API's v2 shape, trimmed
    "1": {"sizes": {"full": {"w": 3000, "h": 4000}}},
    "2": {"sizes": {"full": {"w": 3000, "h": 4000}}},
    "3": {"sizes": {"full": {"w": 3000, "h": 4000}}},
    "4": {"sizes": {"full": {"w": 3000, "h": 4000}}},
    "front_fr": {"imgid": "1", "rev": "7"},
    "front_nl": {"imgid": "3", "rev": "12"},
    "nutrition_nl": {"imgid": "2", "rev": "9"},
    "ingredients_de": {"imgid": "4", "rev": "10"},
}


# --- Open Food Facts ------------------------------------------------------------------
def test_the_folder_of_a_barcode():
    assert importer.off_folder("3435660768163") == "343/566/076/8163"
    assert importer.off_folder("87654321") == "87654321"            # EAN-8: as it is
    assert importer.off_folder("012345678905") == "001/234/567/8905"  # padded to 13


def test_front_photos_first_and_no_label_shots():
    photos = importer.off_photo_list(CODE, IMAGES)
    assert [p["key"] for p in photos] == ["front_nl", "front_fr", "3", "1"]
    assert photos[0] == {"key": "front_nl", "thumb": BASE + "front_nl.12.400.jpg",
                         "full": BASE + "front_nl.12.full.jpg"}
    assert photos[2] == {"key": "3", "thumb": BASE + "3.400.jpg", "full": BASE + "3.jpg"}
    many = {str(n): {} for n in range(1, 40)}
    assert len(importer.off_photo_list(CODE, many)) == importer.MAX_PHOTOS
    assert importer.off_photo_list(CODE, None) == []


def test_the_newer_shape_of_images_is_read_too():
    newer = {"uploaded": {"1": {}, "2": {}},
             "selected": {"front": {"en": {"imgid": "2", "rev": "5"}},
                          "nutrition": {"en": {"imgid": "1", "rev": "6"}}}}
    assert [p["key"] for p in importer.off_photo_list(CODE, newer)] == ["front_en", "2"]


class _Answer:
    def __init__(self, status: int = 200, data: dict | None = None):
        self.status_code, self._data = status, data or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._data


def test_off_photos_asks_for_the_images(monkeypatch):
    asked = {}

    def get(url, params=None, **kw):
        asked.update(url=url, params=params)
        return _Answer(data={"product": {"code": CODE, "images": IMAGES}})
    monkeypatch.setattr(importer.requests, "get", get)
    found = importer.off_photos(CODE)
    assert found["error"] is None and len(found["photos"]) == 4
    assert CODE in asked["url"] and "images" in asked["params"]["fields"]
    monkeypatch.setattr(importer.requests, "get", lambda *a, **k: _Answer(404))
    assert importer.off_photos(CODE) == {"photos": [], "error": None}
    monkeypatch.setattr(importer.requests, "get",
                        lambda *a, **k: (_ for _ in ()).throw(TimeoutError("slow")))
    gone = importer.off_photos(CODE)
    assert gone["photos"] == [] and gone["error"]


def test_a_food_without_a_barcode_gets_front_photos_by_name(monkeypatch):
    monkeypatch.setattr(importer, "_off_search", lambda q, limit=12: {"hits": [
        {"id": "1", "title": "Toblerone", "brand": "Mondelez",
         "image": BASE + "front_en.3.400.jpg"},
        {"id": "2", "title": "No photo", "brand": "", "image": ""}], "error": None})
    found = importer.off_photo_search("toblerone")
    assert found["photos"] == [{"key": "1", "thumb": BASE + "front_en.3.400.jpg",
                                "full": BASE + "front_en.3.full.jpg",
                                "title": "Toblerone · Mondelez"}]


# --- Claude's pick --------------------------------------------------------------------
PHOTOS = importer.off_photo_list(CODE, IMAGES)


def picked(number, crop=None, why="the whole bar, sharp"):
    answer = {"number": number, "why": why, **({"crop": crop} if crop else {})}
    return response(use("pick_photo", answer), stop="tool_use")


async def test_claude_picks_and_crops(db):
    client = Scripted(picked(3, {"left": .2, "top": .1, "right": .8, "bottom": .7}))
    thumbs = [_jpeg(), None, _jpeg(), _jpeg()]            # the second could not be had
    made = await photopick.pick(db, "Toblerone", PHOTOS, client=client, thumbs=thumbs)
    (sent,) = client.sent
    assert sent["model"] == chat.MODELS["fast"]
    assert sent["tool_choice"] == {"type": "tool", "name": "pick_photo"}
    images = [c for c in sent["messages"][0]["content"] if c["type"] == "image"]
    assert len(images) == 3                               # only those that were had
    assert made.index == 3                                # photo 3 of the shown = the 4th
    assert made.box == pytest.approx((.2, .1, .8, .7)) and made.why
    assert chat.usage(db)["photos"] == 1 and chat.usage(db)["cost"] > 0


@pytest.mark.parametrize("crop", [
    {"left": .5, "top": .5, "right": .4, "bottom": .9},     # impossible
    {"left": .1, "top": .1, "right": .15, "bottom": .9},    # too narrow to be it
    {"left": 0, "top": 0, "right": 1, "bottom": .98},       # hardly a crop
    {"left": "x", "top": 0, "right": 1, "bottom": 1},
])
async def test_an_odd_crop_is_dropped_but_the_pick_kept(db, crop):
    made = await photopick.pick(db, "Toblerone", PHOTOS, client=Scripted(picked(1, crop)),
                                thumbs=[_jpeg()] * 4)
    assert made.index == 0 and made.box is None


async def test_none_when_no_photo_shows_the_food(db):
    """A house for his food (18 December): the pick may say that none fits,
    and then nothing is picked; the call still counts."""
    client = Scripted(picked(0, why="a house, a town and a bicycle"))
    made = await photopick.pick(db, "Old Amsterdam", PHOTOS, client=client,
                                thumbs=[_jpeg()] * 4)
    assert made.index is None and made.error == photopick.NONE_FITS
    assert made.box is None and made.cost > 0
    (sent,) = client.sent
    assert "0 when none" in sent["tools"][0]["input_schema"]["properties"]["number"][
        "description"]
    assert "pick 0" in sent["system"] and "not by its title" in sent["system"]
    assert chat.usage(db)["photos"] == 1


async def test_the_chooser_says_when_none_fits(seeded, user: User, monkeypatch):
    db, _ = seeded
    food = _off_food(db)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(importer, "off_photos", lambda code: {"photos": PHOTOS, "error": None})

    async def none_fits(db_, name, photos, client=None, thumbs=None):
        return photopick.Pick(error=photopick.NONE_FITS)
    monkeypatch.setattr(photopick, "pick", none_fits)
    await user.open(f"/food/{food}")
    user.find(marker="food-choose-photo").click()
    await user.should_see(marker="chooser-none-fits")
    await user.should_not_see(marker="chooser-claude")
    await user.should_not_see(marker="chooser-no-pick")


async def test_no_pick_when_it_cannot(db, monkeypatch):
    assert (await photopick.pick(db, "x", PHOTOS)).error == "no key"
    made = await photopick.pick(db, "x", PHOTOS, client=Scripted(picked(9)),
                                thumbs=[_jpeg()] * 4)
    assert made.index is None and "does not exist" in made.error
    none = await photopick.pick(db, "x", PHOTOS, client=Scripted(), thumbs=[None] * 4)
    assert none.index is None and none.error
    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "0.0000001")
    chat._add_usage(db, 1, 1, 0.001)
    assert "budget" in (await photopick.pick(db, "x", PHOTOS, client=Scripted())).error


def test_prepare_keeps_the_photo_cropped_or_whole(monkeypatch, data_dir):
    from PIL import Image
    monkeypatch.setattr(photopick, "load_photo", lambda url: _jpeg(400, 300))
    whole = photopick.prepare(PHOTOS[0])
    assert (config.IMAGES_DIR / whole).read_bytes() == _jpeg(400, 300)
    cut = photopick.prepare(PHOTOS[0], (0.25, 0.0, 0.75, 1.0))
    assert Image.open(config.IMAGES_DIR / cut).size == (200, 300)
    monkeypatch.setattr(photopick, "load_photo", lambda url: None)
    with pytest.raises(ValueError):
        photopick.prepare(PHOTOS[0])


# --- the chooser ----------------------------------------------------------------------
async def _until(check, seconds: float = 3.0) -> None:
    """Wait for what "Use this photo" does in the background."""
    for _ in range(int(seconds / 0.05)):
        if check():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("it did not happen in time")


def _off_food(db) -> int:
    return db.upsert_food({"name": "Toblerone", "brand": "Mondelez", "source": "off",
                           "product_id": CODE, "serving_grams": 35, "energy_kcal": 535})


async def test_choose_a_photo_on_the_food_page(seeded, user: User, monkeypatch):
    db, _ = seeded
    food = _off_food(db)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(importer, "off_photos", lambda code: {"photos": PHOTOS, "error": None})
    asked = {}

    async def fake_pick(db_, name, photos, client=None, thumbs=None):
        asked["name"] = name
        return photopick.Pick(index=2, box=(.1, .1, .9, .9), why="the bar itself")
    monkeypatch.setattr(photopick, "pick", fake_pick)
    used = {}

    def fake_prepare(photo, box=None):
        used.update(photo=photo["key"], box=box)
        (config.IMAGES_DIR / "chosen.jpg").write_bytes(_jpeg())
        return "chosen.jpg"
    monkeypatch.setattr(photopick, "prepare", fake_prepare)

    await user.open(f"/food/{food}")
    user.find(marker="food-choose-photo").click()
    await user.should_see("Choose a photo")
    await user.should_see(marker="chooser-claude")
    await user.should_see("Claude: the bar itself")
    await user.should_see(marker="chooser-crop")              # on Claude's pick
    assert asked["name"] == "Toblerone Mondelez"
    user.find(marker="chooser-use").click()
    await _until(lambda: db.get_food(food)["image_path"] == "chosen.jpg")
    assert used == {"photo": "3", "box": (.1, .1, .9, .9)}


async def test_another_photo_is_used_whole(seeded, user: User, monkeypatch):
    db, _ = seeded
    food = _off_food(db)
    monkeypatch.setattr(importer, "off_photos", lambda code: {"photos": PHOTOS, "error": None})
    used = {}
    monkeypatch.setattr(photopick, "prepare",
                        lambda photo, box=None: used.update(photo=photo["key"], box=box)
                        or "other.jpg")
    await user.open(f"/food/{food}")
    user.find(marker="food-choose-photo").click()
    await user.should_see(marker="chooser-photo-0")
    await user.should_not_see(marker="chooser-claude")        # no key, no pick
    user.find(marker="chooser-photo-1").click()
    user.find(marker="chooser-use").click()
    await _until(lambda: used)
    assert used == {"photo": "front_fr", "box": None}


async def test_no_photos_says_so(seeded, user: User, monkeypatch):
    db, _ = seeded
    food = db.upsert_food({"name": "Ontbijtkoek", "energy_kcal": 330})
    asked = {}
    monkeypatch.setattr(importer, "off_photo_search",
                        lambda q: asked.update(q=q) or {"photos": [], "error": None})
    await user.open(f"/food/{food}")
    user.find(marker="food-choose-photo").click()
    await user.should_see(marker="chooser-none")
    assert asked["q"] == "Ontbijtkoek"


async def test_the_new_food_form_takes_a_photo_from_off(seeded, user: User, monkeypatch):
    db, _ = seeded
    monkeypatch.setattr(importer, "off_photo_search", lambda q: {"photos": PHOTOS[:1],
                                                                 "error": None})
    monkeypatch.setattr(photopick, "prepare", lambda photo, box=None: "fromoff.jpg")
    await user.open("/today")
    user.find(marker="add-food").click()
    await user.should_see("Browse all")
    user.find(marker="sheet-search").type("Ontbijtkoek")
    user.find(marker="sheet-new-form").click()
    await user.should_see(marker="photo-from-off")
    user.find(marker="photo-from-off").click()
    await user.should_see(marker="chooser-photo-0")
    user.find(marker="chooser-photo-0").click()
    user.find(marker="chooser-use").click()
    await user.should_not_see(marker="chooser-photo-0")
    await asyncio.sleep(0.2)                                 # the preview is redrawn
    user.find(marker="food-save").click()
    await user.should_see("How much?")
    food = next(f for f in db.foods() if f["name"] == "Ontbijtkoek")
    assert food["image_path"] == "fromoff.jpg"


async def test_meals_have_no_choose_photo(seeded, user: User):
    _, ids = seeded
    await user.open(f'/food/{ids["meal_wrap"]}')
    await user.should_see("Edit")
    await user.should_not_see(marker="food-choose-photo")
