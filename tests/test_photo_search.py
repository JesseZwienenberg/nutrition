"""Finding a food's photo online: the free photo sites (Openverse, else
Wikimedia Commons), English search terms from Fast, ``photopick.find``
putting Open Food Facts and the web together for Claude's pick, the
chooser's credit line, and the chat's cards getting a photo for a new food.
No network (requests mocked), no key (scripted clients)."""
from __future__ import annotations

import asyncio

import pytest
from nicegui.elements.upload_files import SmallFileUpload
from nicegui.testing import User

from nutrition import chat, importer, photopick
from nutrition.db import today_iso
from tests.test_chat import LABEL, Scripted, response, text, use
from tests.test_chat_online import Answer
from tests.test_photopick import _until
from tests.test_plate import photo as a_photo

OPENVERSE = {"results": [
    {"id": "a1", "title": "Corn dog at the fair", "url": "https://live.staticflickr.com/1.jpg",
     "thumbnail": "https://api.openverse.org/v1/images/a1/thumb/", "creator": "Jan",
     "license": "by", "license_version": "2.0", "foreign_landing_url": "https://flickr.com/1"},
    {"id": "a2", "title": "Corndog", "url": "https://upload.wikimedia.org/2.jpg",
     "thumbnail": "https://api.openverse.org/v1/images/a2/thumb/", "creator": "",
     "license": "cc0", "license_version": "1.0"}]}
COMMONS = {"query": {"pages": {
    "11": {"pageid": 11, "index": 2, "title": "File:Corn dog 2.jpg", "imageinfo": [{
        "mime": "image/jpeg",
        "thumburl": "https://upload.wikimedia.org/thumb/c/cd/Corn_dog_2.jpg/800px-Corn_dog_2.jpg",
        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Corn_dog_2.jpg",
        "extmetadata": {"Artist": {"value": "<a href='x'>Piet</a>"},
                        "LicenseShortName": {"value": "CC BY-SA 4.0"}}}]},
    "10": {"pageid": 10, "index": 1, "title": "File:Corn dog.svg",
           "imageinfo": [{"mime": "image/svg+xml", "url": "https://x/1.svg"}]}}}}


def _sites(monkeypatch, openverse=OPENVERSE, commons=COMMONS):
    asked = []

    def get(url, params=None, **kwargs):
        asked.append((url, params))
        if "openverse" in url:
            return openverse if isinstance(openverse, Answer) else Answer(openverse)
        return Answer(commons)
    monkeypatch.setattr(importer.requests, "get", get)
    return asked


def test_openverse_photos_with_their_credit(monkeypatch):
    asked = _sites(monkeypatch)
    found = importer.openverse_photos("corn dog")
    assert asked[0][1]["license_type"] == "modification"      # we crop them
    first, second = found["photos"]
    assert first["full"] == "https://live.staticflickr.com/1.jpg"
    assert first["thumb"].endswith("/a1/thumb/") and first["source"] == "openverse"
    assert first["credit"] == "Jan · CC BY 2.0" and second["credit"] == "CC0"


@pytest.mark.photo_search
def test_commons_when_openverse_is_out_of_reach(monkeypatch):
    _sites(monkeypatch, openverse=Answer({}, status=429))
    found = importer.web_photos("corn dog")
    photo, = found["photos"]                                   # the svg is left out
    assert photo["source"] == "commons" and photo["credit"] == "Piet · CC BY-SA 4.0"
    assert photo["thumb"].endswith("/400px-Corn_dog_2.jpg") and photo["title"] == "Corn dog 2"


@pytest.mark.photo_search
async def test_english_search_terms_from_fast(db):
    client = Scripted(response(use("search_terms", {"terms": ["corn dog", "corndog"]}),
                               stop="tool_use"))
    assert await photopick.search_terms(db, "Corndog (kermis)", client=client) == [
        "corn dog", "corndog"]
    sent = client.sent[0]
    assert sent["model"] == photopick.MODEL and sent["thinking"] == {"type": "disabled"}
    assert chat.usage(db)["photos"] == 1
    broken = Scripted(RuntimeError("down"))
    assert await photopick.search_terms(db, "Stokbrood", client=broken) == ["Stokbrood"]


async def test_find_puts_open_food_facts_and_the_web_together(db, monkeypatch):
    off = [{"key": f"o{i}", "thumb": f"https://off/{i}.400.jpg",
            "full": f"https://off/{i}.jpg", "title": "Corndog · Williams"} for i in range(6)]
    web = [{"key": f"w{i}", "thumb": f"https://web/{i}t.jpg", "full": f"https://web/{i}.jpg",
            "source": "openverse", "title": "Corn dog", "credit": "CC0"} for i in range(6)]
    monkeypatch.setattr(importer, "off_photo_search", lambda q: {"photos": off, "error": None})
    monkeypatch.setattr(importer, "web_photos",
                        lambda q, limit=6: {"photos": web + web[:1], "error": None})
    shown = {}

    async def fake_pick(db_, name, photos, client=None, thumbs=None):
        shown.update(name=name, n=len(photos))
        return photopick.Pick(index=5, box=(.1, .2, .9, .8), why="a clear corn dog")
    monkeypatch.setattr(photopick, "pick", fake_pick)
    found = await photopick.find(db, {"name": "Corndog", "brand": "Williams"})
    assert len(found.photos) == photopick.MAX_SHOWN == 9
    assert [p["source"] for p in found.photos] == ["off"] * 4 + ["openverse"] * 5
    assert len({p["full"] for p in found.photos}) == 9                 # no doubles
    assert shown == {"name": "Corndog Williams", "n": 9}
    assert found.photos[found.pick.index]["key"] == "w1"


async def test_find_says_why_there_are_none(db, monkeypatch):
    monkeypatch.setattr(importer, "off_photo_search",
                        lambda q: {"photos": [], "error": "timed out"})
    found = await photopick.find(db, {"name": "Corndog"})
    assert found.photos == [] and found.error == "timed out" and found.pick.index is None


async def test_the_chooser_shows_where_a_photo_is_from(seeded, user: User, monkeypatch):
    db, _ = seeded
    food = db.upsert_food({"name": "Corndog", "energy_kcal": 289})
    _sites(monkeypatch)
    monkeypatch.setattr(importer, "web_photos",
                        lambda q, limit=6: importer.openverse_photos(q, limit))
    await user.open(f"/food/{food}")
    user.find(marker="food-choose-photo").click()
    await user.should_see(marker="chooser-photo-0")
    user.find(marker="chooser-photo-0").click()
    await user.should_see("Photo: Jan · CC BY 2.0 · Openverse")


# --- a photo for a new food on a chat card ---------------------------------------------

CORNDOG = {"name": "Corndog", "grams": 100, "values_from": "him",
           "per_100g": {"energy_kcal": 289, "protein_g": 9, "carbs_g": 30, "fat_g": 15}}


def _chat(monkeypatch, item=CORNDOG, pick=None):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(use("propose_log", {"items": [item]}), stop="tool_use"),
        response(text("Klaargezet."))))
    photo = {"key": "w1", "thumb": "https://web/1t.jpg", "full": "https://web/1.jpg",
             "source": "openverse", "credit": "CC0"}
    asked = []

    async def fake_find(db, food, client=None, pick_it=True):
        asked.append(food["name"])
        await asyncio.sleep(0.05)
        return photopick.Found([photo], pick or photopick.Pick(index=0, box=(.1, .1, .9, .9)))
    monkeypatch.setattr(photopick, "find", fake_find)
    used = {}

    def fake_prepare(p, box=None):
        used.update(key=p["key"], box=box)
        return "corndog.jpg"
    monkeypatch.setattr(photopick, "prepare", fake_prepare)
    return asked, used


async def _ask_corndog(user):
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Ik had een corndog van 100 g, 289 kcal per 100 g")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-photo-0", retries=40)


async def test_a_new_food_on_a_card_gets_a_photo(seeded, user: User, monkeypatch):
    db, _ = seeded
    asked, used = _chat(monkeypatch)
    await _ask_corndog(user)
    assert asked == ["Corndog"]
    user.find(marker="ask-once-0").click()
    await user.should_see(marker="ask-once-0")
    user.find(marker="ask-add").click()
    await _until(lambda: db.entries_for_day(today_iso())[-1]["name"] == "Corndog")
    food = db.get_food(db.entries_for_day(today_iso())[-1]["food_id"])
    assert used == {"key": "w1", "box": (.1, .1, .9, .9)}            # Claude's crop
    assert food["image_path"] and food["is_custom"] == 1


async def test_no_photo_on_the_card_when_none_shows_the_food(seeded, user: User,
                                                             monkeypatch):
    """Rather no photo than a house (18 December)."""
    db, _ = seeded
    asked, used = _chat(monkeypatch, pick=photopick.Pick(error=photopick.NONE_FITS))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Ik had een corndog van 100 g, 289 kcal per 100 g")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-once-0", retries=40)
    await _until(lambda: asked == ["Corndog"])
    await asyncio.sleep(0.2)
    await user.should_not_see(marker="ask-photo-0")
    user.find(marker="ask-once-0").click()
    await user.should_see(marker="ask-once-0")
    user.find(marker="ask-add").click()
    await _until(lambda: db.entries_for_day(today_iso())[-1]["name"] == "Corndog")
    assert used == {}
    assert not db.get_food(db.entries_for_day(today_iso())[-1]["food_id"])["image_path"]


async def test_the_found_photo_can_be_left_off(seeded, user: User, monkeypatch):
    db, _ = seeded
    _, used = _chat(monkeypatch)
    await _ask_corndog(user)
    user.find(marker="ask-no-photo-0").click()
    await user.should_not_see(marker="ask-photo-0")
    user.find(marker="ask-once-0").click()
    await user.should_see(marker="ask-once-0")
    user.find(marker="ask-add").click()
    await _until(lambda: db.entries_for_day(today_iso())[-1]["name"] == "Corndog")
    assert used == {}
    assert not db.get_food(db.entries_for_day(today_iso())[-1]["food_id"])["image_path"]


async def test_as_one_product_only_the_whole_gets_a_photo(seeded, user: User, monkeypatch):
    """Nine parts of a salad that he logs as one product: no photo looked up
    for each part, only for the whole, until he switches it off (18 December)."""
    db, _ = seeded
    tomaat = {"name": "Tomaat", "grams": 50, "values_from": "him",
              "per_100g": {"energy_kcal": 18, "protein_g": 1, "carbs_g": 3, "fat_g": 0}}
    asked, _ = _chat(monkeypatch)
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(use("propose_log", {"together_name": "Salade", "as_one": True,
                                     "items": [CORNDOG, tomaat]}), stop="tool_use"),
        response(text("Klaargezet."))))
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Corndog van 100 g, 289 kcal per 100 g, en tomaat "
                                     "van 50 g, 18 kcal per 100 g, als één product")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-whole-photo", retries=40)
    await asyncio.sleep(0.2)
    assert asked == ["Salade"]                                   # not its parts
    await user.should_not_see(marker="ask-finding-photo-0")
    user.find(marker="ask-as-one").click()                       # its parts after all
    await user.should_see(marker="ask-photo-1", retries=40)
    assert sorted(asked) == ["Corndog", "Salade", "Tomaat"]
    user.find(marker="ask-as-one").click()                       # and back, and off again
    await user.should_see(marker="ask-whole-photo")
    user.find(marker="ask-as-one").click()
    await user.should_see(marker="ask-photo-1")
    await asyncio.sleep(0.2)
    assert sorted(asked) == ["Corndog", "Salade", "Tomaat"]      # nothing twice


async def _send_with_photo(user, question: str) -> None:
    await user.open("/library")
    user.find(marker="ask-open").click()
    picker = next(iter(user.find(marker="ask-photo-upload").elements))
    await picker.handle_uploads([SmallFileUpload(name="label.jpg", content_type="image/jpeg",
                                                 _data=a_photo())])
    await user.should_see("Goes with your next message.", retries=50)
    user.find(marker="ask-box").type(question)
    user.find(marker="ask-send").click()


async def _log_it_once(db, user) -> dict:
    user.find(marker="ask-once-0").click()
    await user.should_see(marker="ask-once-0")
    user.find(marker="ask-add").click()
    await _until(lambda: db.entries_for_day(today_iso())[-1]["name"] == "Corndog")
    return db.get_food(db.entries_for_day(today_iso())[-1]["food_id"])


async def test_a_photo_of_just_the_label_is_not_its_picture(seeded, user: User, monkeypatch):
    """His photo shows only the label: the card finds a photo of the food
    online, as without a photo of his, and that one goes with it."""
    db, _ = seeded
    asked, used = _chat(monkeypatch, {**CORNDOG, "photo_number": 0})
    await _send_with_photo(user, "Ik had deze corndog")
    await user.should_see(marker="ask-photo-0", retries=40)
    assert asked == ["Corndog"]
    food = await _log_it_once(db, user)
    assert used == {"key": "w1", "box": (.1, .1, .9, .9)}     # the found one, not his
    assert food["image_path"]


async def test_his_photo_of_the_food_itself_is_its_picture(seeded, user: User, monkeypatch):
    db, _ = seeded
    asked, used = _chat(monkeypatch, {**CORNDOG, "photo_number": 1})
    await _send_with_photo(user, "Ik had deze corndog")
    await user.should_see(marker="ask-photo-0", retries=40)
    food = await _log_it_once(db, user)
    assert asked == [] and used == {}                          # nothing looked up
    from nutrition import storage
    assert food["image_path"] and storage.photos.exists(food["image_path"])


@pytest.mark.parametrize("shows_it", [False, True])
async def test_a_new_food_from_a_label_photo(seeded, user: User, monkeypatch, shows_it):
    """Adding a food to the library from a photo: a photo of just its label
    is not its picture, so the food gets one by itself once saved."""
    db, _ = seeded
    found = _auto(monkeypatch)
    monkeypatch.setattr(chat, "_client", lambda: Scripted(
        response(use("propose_food", {**LABEL, "photo_number": int(shows_it)}),
                 stop="tool_use"),
        response(text("Kijk hem even na."))))
    await _send_with_photo(user, "Voeg deze toe")
    await user.should_see("Skyr naturel · Milbona", retries=40)
    user.find(marker="ask-food-check").click()
    await user.should_see("Check the new food")
    user.find(marker="food-save").click()
    await user.should_see("Saved in your library.")
    food, = [f for f in db.foods() if f["name"] == "Skyr naturel"]
    if shows_it:                                               # his own photo
        assert food["image_path"] not in ("", "auto.jpg") and found == {}
    else:
        await _until(lambda: db.get_food(food["id"])["image_path"] == "auto.jpg")


# --- fast enough, never stuck --------------------------------------------------------------

def test_small_photos_straight_from_where_they_live():
    q = importer._quick_thumb
    assert q("https://live.staticflickr.com/65535/123_abc12_b.jpg", "x") == \
        "https://live.staticflickr.com/65535/123_abc12.jpg"
    assert q("https://upload.wikimedia.org/wikipedia/commons/a/ab/Corn_dog.jpg", "x") == \
        ("https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Corn_dog.jpg/"
         "400px-Corn_dog.jpg")
    assert q("https://example.org/photo.jpg", "slow-thumb") == "slow-thumb"


async def test_a_slow_photo_site_is_left_out(db, monkeypatch):
    import time
    monkeypatch.setattr(photopick, "SEARCH_SECONDS", 0.3)
    off = [{"key": "o1", "thumb": "https://off/1.jpg", "full": "https://off/1f.jpg"}]
    monkeypatch.setattr(importer, "off_photo_search", lambda q: {"photos": off, "error": None})
    monkeypatch.setattr(importer, "web_photos",
                        lambda q, limit=6: time.sleep(2) or {"photos": [], "error": None})
    started = time.monotonic()
    found = await photopick.find(db, {"name": "Corndog"}, pick_it=False)
    assert time.monotonic() - started < 1.5
    assert [p["key"] for p in found.photos] == ["o1"]


async def test_a_pick_that_takes_too_long_gives_up(db, monkeypatch):
    monkeypatch.setattr(photopick, "PICK_SECONDS", 0.3)

    class Slow:
        class messages:
            @staticmethod
            async def create(**kwargs):
                await asyncio.sleep(5)
    photos = [{"key": "a", "thumb": "t", "full": "f"}]
    made = await photopick.pick(db, "Corndog", photos, client=Slow(), thumbs=[b"\xff\xd8x"])
    assert made.index is None and made.error == "Claude took too long"


@pytest.mark.photo_search
async def test_search_terms_are_remembered_and_limited(db, monkeypatch):
    photopick._terms_cache.clear()
    client = Scripted(response(use("search_terms", {"terms": ["baguette"]}), stop="tool_use"))
    assert await photopick.search_terms(db, "Stokbrood", client=client) == ["baguette"]
    assert await photopick.search_terms(db, "stokbrood", client=client) == ["baguette"]
    assert len(client.sent) == 1                                    # asked once
    assert client.sent[0]["timeout"] == photopick.TERMS_SECONDS
    photopick._terms_cache.clear()


# --- a photo for a new food, in the background --------------------------------------------

def _auto(monkeypatch, photo_key="w1", pick=None):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    photo = {"key": photo_key, "thumb": "https://web/1t.jpg", "full": "https://web/1.jpg"}

    async def fake_find(db, food, client=None, pick_it=True):
        return photopick.Found([photo], pick or photopick.Pick(index=0, box=(.1, .1, .9, .9)))
    monkeypatch.setattr(photopick, "find", fake_find)
    used = {}

    def fake_prepare(p, box=None):
        from nutrition.core import config
        config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        (config.IMAGES_DIR / "auto.jpg").write_bytes(b"\xff\xd8\xff\xe0 photo")
        used.update(key=p["key"], box=box)
        return "auto.jpg"
    monkeypatch.setattr(photopick, "prepare", fake_prepare)
    return used


async def test_a_new_food_gets_a_photo_by_itself(db, monkeypatch, data_dir):
    used = _auto(monkeypatch)
    food = db.upsert_food({"name": "Corndog", "energy_kcal": 289})
    assert await photopick.auto_photo(db, food) == "auto.jpg"
    assert db.get_food(food)["image_path"] and used["box"] == (.1, .1, .9, .9)


async def test_no_photo_by_itself_when_none_shows_the_food(db, monkeypatch, data_dir):
    used = _auto(monkeypatch, pick=photopick.Pick(error=photopick.NONE_FITS))
    food = db.upsert_food({"name": "Corndog", "energy_kcal": 289})
    assert await photopick.auto_photo(db, food) is None
    assert not db.get_food(food)["image_path"] and used == {}


async def test_a_photo_chosen_meanwhile_is_kept(db, monkeypatch, data_dir):
    _auto(monkeypatch)
    food = db.upsert_food({"name": "Corndog", "energy_kcal": 289})
    real_find = photopick.find

    async def chosen_meanwhile(db_, f, client=None, pick_it=True):
        db.set_food_photo(food, "mine.jpg")
        return await real_find(db_, f, client=client, pick_it=pick_it)
    monkeypatch.setattr(photopick, "find", chosen_meanwhile)
    assert await photopick.auto_photo(db, food) is None
    assert db.get_food(food)["image_path"] == "mine.jpg"


async def test_no_photo_by_itself_when_switched_off_or_not_wanted(seeded, monkeypatch):
    from nutrition import settings
    db, ids = seeded
    _auto(monkeypatch)
    food = db.upsert_food({"name": "Corndog", "energy_kcal": 289})
    settings.set_value(db, "auto_photo", "off")
    assert await photopick.auto_photo(db, food) is None
    settings.set_value(db, "auto_photo", "on")
    assert await photopick.auto_photo(db, ids["meal_wrap"]) is None        # a meal
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert await photopick.auto_photo(db, food) is None                     # no key
    assert not db.get_food(food)["image_path"]


async def test_saving_a_new_food_starts_it(seeded, user: User, monkeypatch):
    db, _ = seeded
    _auto(monkeypatch)
    await user.open("/today")
    user.find(marker="add-food").click()
    await user.should_see("Browse all")
    user.find(marker="sheet-search").type("Corndog")
    user.find(marker="sheet-new-form").click()
    await user.should_see(marker="food-save")
    user.find(marker="food-save").click()
    await user.should_see("How much?")
    food = next(f for f in db.foods() if f["name"] == "Corndog")
    await _until(lambda: db.get_food(food["id"])["image_path"])


async def test_the_chooser_says_when_claude_could_not_pick(seeded, user: User, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    food = db.upsert_food({"name": "Corndog", "energy_kcal": 289, "image_path": "x.jpg"})
    off = [{"key": "o1", "thumb": "https://off/1.jpg", "full": "https://off/1f.jpg"}]
    monkeypatch.setattr(importer, "off_photo_search", lambda q: {"photos": off, "error": None})

    async def no_pick(db_, name, photos, client=None, thumbs=None):
        return photopick.Pick(error="Claude took too long")
    monkeypatch.setattr(photopick, "pick", no_pick)
    await user.open(f"/food/{food}")
    user.find(marker="food-choose-photo").click()
    await user.should_see(marker="chooser-no-pick")
