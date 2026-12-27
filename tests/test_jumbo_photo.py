"""A scanned product that Open Food Facts has no photo of gets Jumbo's own
photo, when its file name has the scanned barcode; else a web photo as before
(27 December: Jumbo's Sportdrank got a photo of another drink, "even though
the correct image is just on the site of the Jumbo"). Scripted client and
list: no network, no key."""
from __future__ import annotations

import pytest

from nutrition import chat, photopick, shops
from tests.test_chat import Scripted
from tests.test_shops import fetched

CODE = "8718452712144"
BLUE, ORANGE = (f"https://www.jumbo.com/producten/{end}" for end in (
    "jumbo-sport-drank-isotonic-bosbessensmaak-500-ml-572936FLS",
    "jumbo-sportdrank-hyper-tonic-sinaasappelsmaak-500ml-697186FLS"))
DAM = "https://www.jumbo.com/dam-images/fit-in/360x360/Products/"
BLUE_PHOTO = DAM + "14022024_1707872893740_1707872897673_8718452712144_1.png"
ORANGE_PHOTO = DAM + "15072025_1752582809734_1752582813237_8718452904617_1.png"
DRINK = {"name": "Sport drank", "brand": "JUMBO", "source": "off", "product_id": CODE,
         "energy_kcal": 25}


def page(url: str, photo: str) -> str:
    return (f"---\ncanonical: {url}\nmeta-og:image: {photo}\n---\n\n"
            "# Jumbo Sport Drank 500 ml\n\nPrijs: € 0,69\n\n## Voedingswaarden\n")


@pytest.fixture(autouse=True)
def looked(monkeypatch):
    """Jumbo sells the two drinks; the web's photos end in "web.jpg". What was
    asked: ``shop`` (the list) and ``web`` (the photo sites)."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    asked = {"shop": [], "web": 0, "prepared": []}

    def listed(shop, query, limit=8):
        asked["shop"].append((shop, query))
        return {"hits": [{"id": "1", "name": "Sport Drank", "size": "", "page": url}
                         for url in (ORANGE, BLUE)], "error": None}

    async def web(db, food, client=None, pick_it=True):
        asked["web"] += 1
        return photopick.Found([{"key": "w", "thumb": "t", "full": "web"}],
                               photopick.Pick(index=0))

    def prepare(photo, box=None):
        asked["prepared"].append(photo["full"])
        return "web.jpg" if photo["full"] == "web" else "jumbo.png"
    monkeypatch.setattr(shops, "find", listed)
    monkeypatch.setattr(photopick, "find", web)
    monkeypatch.setattr(photopick, "prepare", prepare)
    return asked


async def test_a_scanned_drink_gets_jumbos_photo_of_that_barcode(db, looked):
    food = db.upsert_food(DRINK)
    client = Scripted(fetched(page(ORANGE, ORANGE_PHOTO)), fetched(page(BLUE, BLUE_PHOTO)))
    assert await photopick.auto_photo(db, food, client=client) == "jumbo.png"
    assert db.get_food(food)["image_path"] == "jumbo.png"
    assert looked["shop"] == [("jumbo", "Sport drank JUMBO")]
    assert looked["prepared"] == [BLUE_PHOTO] and looked["web"] == 0
    assert chat.usage(db)["photos"] >= 1                         # the pages are counted


@pytest.mark.parametrize("answers", [
    [fetched(page(ORANGE, ORANGE_PHOTO)), fetched(None)],        # another flavour; no page
    [RuntimeError("down"), RuntimeError("down")]])
async def test_without_that_barcode_at_jumbo_it_is_a_web_photo(db, looked, answers):
    food = db.upsert_food(DRINK)
    assert await photopick.auto_photo(db, food, client=Scripted(*answers)) == "web.jpg"
    assert looked["web"] == 1


async def test_a_product_jumbo_does_not_have_costs_no_page(db, looked, monkeypatch):
    monkeypatch.setattr(shops, "find", lambda *a: {"hits": [], "error": "no route"})
    client = Scripted()
    food = db.upsert_food(DRINK)
    assert await photopick.auto_photo(db, food, client=client) == "web.jpg"
    assert client.sent == []


async def test_only_a_scanned_food_is_looked_up_at_jumbo(db, looked):
    food = db.upsert_food({"name": "Sport drank", "energy_kcal": 25})
    assert await photopick.auto_photo(db, food, client=Scripted()) == "web.jpg"
    assert looked["shop"] == []


async def test_a_photo_refused_to_the_server_is_left_to_the_browser(db, looked, monkeypatch):
    def refused(photo, box=None):
        raise ValueError("the photo could not be fetched")
    monkeypatch.setattr(photopick, "prepare", refused)
    food = db.upsert_food(DRINK)
    client = Scripted(fetched(page(ORANGE, ORANGE_PHOTO)), fetched(page(BLUE, BLUE_PHOTO)))
    assert await photopick.auto_photo(db, food, client=client) == BLUE_PHOTO
    assert db.web_photos() == [BLUE_PHOTO]                       # the browser fetches these


def test_the_barcode_must_be_a_whole_part_of_the_file_name():
    assert photopick._of_barcode(BLUE_PHOTO, CODE)
    assert photopick._of_barcode(DAM + "1_2_0012345678905_1.png", "012345678905")
    assert not photopick._of_barcode(ORANGE_PHOTO, CODE)
    assert not photopick._of_barcode(BLUE_PHOTO, "871845271214")
    assert not photopick._of_barcode(BLUE_PHOTO, "1") and not photopick._of_barcode("", CODE)
