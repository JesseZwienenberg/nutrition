"""A food whose values Claude read on a web page (the chat's "read by
Claude") gets that page's own photo of the product as a candidate for its
picture, first among the others (18 December). He asked for a quarter of a
small NXT Level banana shake; the values came from nxtlevel.com, but the card
showed a stock photo of another protein shake: "Er stond ook een heel
duidelijk plaatje op die site en die is niet gebruikt." ``photopick.page_photo``
reads the page with Claude's web fetch, as a shop's page; Claude's pick takes
its photo when it shows the product itself, not a logo or a banner. Scripted
client: no network, no key."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace as NS

from nicegui.testing import User

from nutrition import chat, chat_actions, importer, photopick
from nutrition.db import today_iso
from nutrition.pages import ask
from tests.test_chat import Scripted, response, text, use
from tests.test_photopick import _jpeg, _until

PAGE = "https://www.nxtlevel.com/products/protein-shake-banaan-330ml"
PHOTO = "https://www.nxtlevel.com/cdn/shop/files/shake-banaan-330.png?v=1712"
SHAKE = {"energy_kcal": 45, "protein_g": 6.1, "carbs_g": 4.0, "sugar_g": 3.6,
         "fat_g": 0.5, "saturated_g": 0.3, "salt_g": 0.12}
OFF = [{"key": f"o{i}", "thumb": f"https://off/{i}.400.jpg", "full": f"https://off/{i}.jpg",
        "title": "Protein shake"} for i in range(2)]


def page(top: str = f"meta-og:image: {PHOTO}\n") -> str:
    """The shake's page as Claude's web fetch gives it: its meta tags on top."""
    return f"""---
{top}meta-og:image:alt: NXT Level Protein Shake Banaan
meta-og:image:width: 1200
meta-og:title: Protein Shake Banaan 330 ml
title: Protein Shake Banaan 330 ml | NXT Level
---

[![NXT Level](/cdn/logo.svg)](/)

# Protein Shake Banaan 330 ml

€ 2,49

## Voedingswaarden per 100 ml

| Energie | 189 kJ / 45 kcal |
| Eiwitten | 6,1 g |
"""


def fetched(body: str | None):
    """Claude's answer with the page it fetched; None: it could not."""
    got = (NS(type="web_fetch_tool_result_error", error_code="url_not_accessible")
           if body is None else
           NS(type="web_fetch_result", url=PAGE, content=NS(type="document", source=NS(
               type="text", media_type="text/plain", data=body))))
    return NS(content=[NS(type="server_tool_use", id="srv_2", name="web_fetch",
                          input={"url": PAGE}),
                       NS(type="web_fetch_tool_result", tool_use_id="srv_2", content=got),
                       text("ok")],
              stop_reason="end_turn", usage=NS(input_tokens=5000, output_tokens=10))


def _photos(monkeypatch, data: bytes | None = None) -> list[str]:
    """Open Food Facts has two photos; every photo fetched is ``data``."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(importer, "off_photo_search", lambda q: {"photos": OFF, "error": None})
    fetched_urls = []

    def fetch(url):
        fetched_urls.append(url)
        return _jpeg() if data is None else data
    monkeypatch.setattr(photopick, "_fetch", fetch)
    return fetched_urls


# --- the photo on a page ----------------------------------------------------------------
def test_the_photo_on_a_page():
    assert photopick.photo_on(page(), PAGE) == PHOTO
    # og:image:alt and :width alone are no photo; twitter:image is one
    assert photopick.photo_on(page(top=""), PAGE) == ""
    assert photopick.photo_on(page(top="meta-twitter:image: https://cdn.x/t.jpg\n"),
                              PAGE) == "https://cdn.x/t.jpg"
    # where the page has no tag: the picture named after its heading, not its logo
    named = page(top="") + "\n![Protein Shake Banaan 330 ml voorkant](/img/front.webp)\n"
    assert photopick.photo_on(named, PAGE) == "https://www.nxtlevel.com/img/front.webp"
    assert photopick.photo_on(page(top="meta-og:image: //cdn.x/a.jpg?w=800&amp;h=800\n"),
                              PAGE) == "https://cdn.x/a.jpg?w=800&h=800"
    assert photopick.photo_on(page(top="meta-og:image: http://x/a.jpg\n"), PAGE) == ""
    assert photopick.photo_on("", PAGE) == ""


async def test_the_pages_own_photo_comes_first_and_says_where_it_is_from(db, monkeypatch):
    fetched_urls = _photos(monkeypatch)
    client = Scripted(fetched(page()), response(use("pick_photo", {"number": 1}),
                                                stop="tool_use"))
    found = await photopick.find(db, {"name": "Eiwitshake banaan", "brand": "NXT Level",
                                      "page": PAGE}, client=client)
    first = found.photos[0]
    assert [p["source"] for p in found.photos] == ["page", "off", "off"]
    assert (first["full"], first["thumb"], first["page"]) == (PHOTO, PHOTO, PAGE)
    assert found.pick.index == 0 and PHOTO in fetched_urls
    fetch, pick = client.sent
    # read like a shop's page: Claude's web fetch on Fast
    assert fetch["model"] == chat.MODELS["fast"] and fetch["tools"] == [chat.WEB_FETCH]
    assert PAGE in fetch["messages"][0]["content"]
    # Claude's pick is told which photo is the page's own, and when to take it
    said = [part["text"] for part in pick["messages"][0]["content"] if part["type"] == "text"]
    assert said[0] == "Photo 1 (from nxtlevel.com, the page the food's values come from):"
    assert "values come from" in pick["system"] and "logo" in pick["system"]
    spent = chat.usage(db)
    assert spent["photos"] == 2 and spent["cost"] > 0              # the page and the pick


async def test_a_logo_on_the_page_is_left_to_the_pick(db, monkeypatch):
    """The page's photo is only a candidate: when it shows no product, Claude
    picks another one, and that one is the picture."""
    _photos(monkeypatch)
    client = Scripted(fetched(page()), response(use("pick_photo", {"number": 2}),
                                                stop="tool_use"))
    found = await photopick.find(db, {"name": "Eiwitshake banaan", "page": PAGE},
                                 client=client)
    assert found.photos[found.pick.index]["key"] == "o0"


AH_PAGE = "https://www.ah.nl/producten/product/wi165099/ah-zoute-stengels-naturel"
AH_PHOTO = ("https://static.ah.nl/dam/product/AHI_3550372d46646b7654464f5559314977306252743741"
            "?revLabel=1&rendition=800x800_JPG_Q90&fileType=binary")


async def test_a_supermarkets_page_claude_read_gives_its_photo_too(db, monkeypatch):
    """AH's app did not answer, so the chat read his link to AH's zoute
    stengels itself ("read by Claude"): no shop's photo on the card, and the
    page's own photo comes first, not a stock photo of zoute sticks (18
    December)."""
    fetched_urls = _photos(monkeypatch)
    body = page(top=f"meta-og:image: {AH_PHOTO.replace('&', '&amp;')}\n")
    client = Scripted(fetched(body), response(use("pick_photo", {"number": 1}),
                                              stop="tool_use"))
    found = await photopick.find(db, {"name": "Zoute stengels naturel", "brand": "AH",
                                      "page": AH_PAGE}, client=client)
    first = found.photos[0]
    assert (first["source"], first["full"], first["page"]) == ("page", AH_PHOTO, AH_PAGE)
    assert found.pick.index == 0 and AH_PHOTO in fetched_urls
    assert AH_PAGE in client.sent[0]["messages"][0]["content"]
    said = [part["text"] for part in client.sent[1]["messages"][0]["content"]
            if part["type"] == "text"]
    assert said[0] == "Photo 1 (from ah.nl, the page the food's values come from):"


async def test_no_page_photo_when_there_is_none_or_it_is_no_picture(db, monkeypatch):
    fetched_urls = _photos(monkeypatch)
    assert await photopick.page_photo(db, "", client=Scripted()) is None
    # the page has no photo, or could not be fetched: the fetch still counts
    assert await photopick.page_photo(db, PAGE, client=Scripted(fetched(page(top="")))) is None
    assert await photopick.page_photo(db, PAGE, client=Scripted(fetched(None))) is None
    assert chat.usage(db)["photos"] == 2 and fetched_urls == []
    # its "photo" is an svg logo or an error page, which Claude could not look at
    _photos(monkeypatch, data=b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
    assert await photopick.page_photo(db, PAGE, client=Scripted(fetched(page()))) is None
    # trouble with Claude, or too slow: the other photos as before
    assert await photopick.page_photo(db, PAGE, client=Scripted(RuntimeError("down"))) is None
    monkeypatch.setattr(photopick, "PAGE_SECONDS", 0.2)

    class Slow:
        class messages:
            @staticmethod
            async def create(**kwargs):
                await asyncio.sleep(5)
    assert await photopick.page_photo(db, PAGE, client=Slow()) is None
    # no key: nothing is asked
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert await photopick.page_photo(db, PAGE) is None


async def test_without_a_page_nothing_is_fetched(db, monkeypatch):
    _photos(monkeypatch)
    client = Scripted(response(use("pick_photo", {"number": 1}), stop="tool_use"))
    found = await photopick.find(db, {"name": "Eiwitshake banaan"}, client=client)
    assert [p["source"] for p in found.photos] == ["off", "off"]
    assert len(client.sent) == 1                                     # the pick alone


# --- the chat's card ----------------------------------------------------------------------
def read_on_the_page():
    """A reply in which web search found the shake's page and the chat made a
    card with the values it read there."""
    item = {"name": "Eiwitshake banaan", "brand": "NXT Level", "grams": 83,
            "values_from": "web", "source_url": PAGE, "per_100g": SHAKE}
    return NS(content=[
        NS(type="server_tool_use", id="srv_1", name="web_search",
           input={"query": "Next Level eiwitshake banaan voedingswaarden per 100 ml"}),
        NS(type="web_search_tool_result", tool_use_id="srv_1",
           content=[NS(type="web_search_result", url=PAGE, title="Protein Shake Banaan")]),
        use("propose_log", {"items": [item]})],
        stop_reason="tool_use",
        usage=NS(input_tokens=2000, output_tokens=100,
                 server_tool_use=NS(web_search_requests=1)))


def test_which_values_come_from_a_page():
    assert ask._values_page({"values_from": "web", "source": PAGE}) == PAGE
    for other in ("him", "off", "jumbo", "earlier", None):
        assert ask._values_page({"values_from": other, "source": PAGE}) == ""


async def test_a_card_with_values_from_a_page_looks_for_its_photo_there(
        seeded, user: User, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setitem(chat._web, "off", False)
    monkeypatch.setattr(chat, "_client", lambda: Scripted(read_on_the_page(),
                                                          response(text("Klaargezet."))))
    asked = []
    photo = {"key": f"page:{PHOTO}", "thumb": PHOTO, "full": PHOTO, "source": "page"}

    async def fake_find(db_, food, client=None, pick_it=True):
        asked.append(food)
        return photopick.Found([photo], photopick.Pick(index=0))
    monkeypatch.setattr(photopick, "find", fake_find)
    used = {}

    def fake_prepare(p, box=None):
        used.update(key=p["key"], box=box)
        return "shake.jpg"
    monkeypatch.setattr(photopick, "prepare", fake_prepare)

    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Een kwart van een kleine eiwitshake banaan van Next Level")
    user.find(marker="ask-send").click()
    await user.should_see(marker="ask-photo-0", retries=40)
    await user.should_see("values from nxtlevel.com (read by Claude)")
    food, = asked
    assert (food["name"], food["page"]) == ("Eiwitshake banaan", PAGE)
    user.find(marker="ask-once-0").click()
    await user.should_see(marker="ask-once-0")
    user.find(marker="ask-add").click()
    await _until(lambda: db.entries_for_day(today_iso())[-1]["name"] == "Eiwitshake banaan")
    assert used == {"key": f"page:{PHOTO}", "box": None}
    logged = db.get_food(db.entries_for_day(today_iso())[-1]["food_id"])
    assert logged["image_path"]


def test_added_before_its_photo_was_found_the_page_still_counts(seeded, monkeypatch):
    db, _ = seeded
    asked = []
    monkeypatch.setattr(photopick, "auto_photo",
                        lambda db, food_id, once=False, page="": asked.append(page))
    monkeypatch.setattr(ask.background_tasks, "create", lambda job, name="": None)
    values = chat_actions.check_food(db, {"name": "x", "estimate": False,
                                          "per_100g": SHAKE}, for_form=True)["proposal"]
    card = {"day": today_iso(), "planned": False, "items": [
        {"food_id": None, "name": "Eiwitshake banaan", "grams": 83, "new": values,
         "choice": "once", "values_from": "web", "source": PAGE},
        {"food_id": None, "name": "Kapsalon", "grams": 450, "new": values,
         "choice": "once"}]}
    ask._photos_after_add(db, card, chat_actions.apply(db, card))
    assert asked == [PAGE, ""]
