"""His own photo of one entry (31 December): he logs a food from his library
with a photo of it, and only that entry shows it. Scripted client: no network,
no key."""
from __future__ import annotations

import asyncio

from alembic import command

from nutrition import (backup, chat_actions, chat_photos, chat_simple, quick, storage, ui)
from nutrition.core import config
from nutrition.core import db as core_db
from nutrition.core.db import Database
from nutrition.db import today_iso
from tests.test_chat import use
from tests.test_chat_photos import (_attach, _picture_of, _send, claude,  # noqa: F401
                                    PUDDING)
from tests.test_storage import picture

PLATE = {"data": "plate"}


def _usual(db, food_id: int) -> str:
    name = storage.photos.save(picture((300, 300)))
    db.set_food_photo(food_id, name)
    return name


# --- the log ------------------------------------------------------------------------------
def test_only_that_entry_shows_it(seeded):
    db, ids = seeded
    usual, his = _usual(db, ids["banana"]), storage.photos.save(picture((400, 300)))
    first, second, planned = (db.add_entry("2025-03-30", ids["banana"], 100),
                              db.add_entry("2025-03-30", ids["banana"], 120),
                              db.add_entry("2025-03-30", ids["banana"], 90, planned=True))
    db.set_entry_photo(second, his)
    db.set_entry_photo(planned, his)
    rows = {r["entry_id"]: r for r in db.entries_for_day("2025-03-30", include_planned=True)}
    assert [rows[e]["image_path"] for e in (first, second, planned)] == [usual, his, his]
    assert {r["food_photo"] for r in rows.values()} == {usual}
    assert [r["image_path"] for r in db.entries_for_range("2025-03-30", "2025-03-30")] == [
        usual, his]
    row, = db.planned_entries("2025-03-30", "2025-03-30")
    assert row["image_path"] == his
    assert db.get_food(ids["banana"])["image_path"] == usual
    # a chart shows the food, so with the food's picture
    slice_, = ui.nutrient_breakdown([rows[second], rows[first]], "energy_kcal")
    assert slice_["image_path"] == usual
    shown = quick.today_payload(db, today_iso())                 # and the quick page follows
    assert all("photo" in e for e in shown["entries"])
    db.set_entry_photo(second, "")
    assert {r["image_path"] for r in db.entries_for_day("2025-03-30")} == {usual}


def test_undo_brings_it_back_and_a_copy_is_another_time(seeded):
    db, ids = seeded
    usual, his = _usual(db, ids["banana"]), storage.photos.save(picture((400, 300)))
    entry, = db.add_entries("2025-03-30", [(ids["banana"], 100)], photos={0: his})
    db.copy_entry_to_day(entry, "2025-03-29")
    assert db.entries_for_day("2025-03-29")[-1]["image_path"] == usual
    snapshot = db.entry_snapshot(entry)
    db.delete_entry(entry)
    db.restore_entry(snapshot)
    row, = db.entries_for_day("2025-03-30")
    assert row["image_path"] == his
    db.move_entry_to_day(row["entry_id"], "2025-03-28")
    assert db.entries_for_day("2025-03-28")[-1]["image_path"] == his


def test_a_backup_holds_it(seeded, tmp_path):
    db, ids = seeded
    his = storage.photos.save(picture((400, 300)))
    db.add_entries("2025-03-30", [(ids["banana"], 100)], photos={0: his})
    path = tmp_path / "backup.db"
    assert backup.export_file(db.db, path)["photos_copied"] == 1
    copy = Database(config.sqlite_url(path))
    try:
        assert storage.DatabasePhotos(copy).exists(his)
    finally:
        copy.dispose()


def test_the_column_comes_and_goes_with_its_migration(seeded):
    db, _ = seeded
    before = db.db.query("SELECT id, day, food_id, grams FROM log_entries ORDER BY id")
    cfg = core_db.alembic_config(db.db.engine)
    command.downgrade(cfg, "0027")
    command.upgrade(cfg, "0028")
    assert db.db.query("SELECT id, day, food_id, grams FROM log_entries ORDER BY id") == before
    assert {r["photo"] or "" for r in db.db.query("SELECT photo FROM log_entries")} == {""}


# --- the card -----------------------------------------------------------------------------
def test_which_lines_get_the_photo():
    def card(*numbers):
        made = {"items": [{"food_id": n, "name": f"food {n}", "photo_number": number}
                          for n, number in enumerate(numbers, 1)]}
        chat_photos.hand_out([PLATE, {"data": "drink"}], [made])
        return [(i.get("photo") or {}).get("data") for i in made["items"]]
    assert card(1) == ["plate"] and card(None) == [None]
    assert card(1, 2) == ["plate", "drink"]
    assert card(1, 1, 2) == [None, None, "drink"]           # one plate, several of his foods


def test_a_new_amount_without_ai_keeps_the_photo(seeded):
    db, ids = seeded
    proposal = chat_actions.check(db, {"items": [{"food_id": ids["banana"], "grams": 100}]}
                                  )["proposal"]
    proposal["items"][0]["photo"] = PLATE
    messages = [{"role": "assistant", "text": "", "proposal": proposal}]
    name = db.get_food(ids["banana"])["name"]
    reply = chat_simple.answer(db, f"250 gram {name}", messages, "/")
    item, = reply.proposal["items"]
    assert (item["grams"], item["photo"]) == (250, PLATE)


async def _add(db, user) -> dict:
    """Add; the entry."""
    before = len(db.entries_for_day(today_iso()))
    user.find(marker="ask-add").click()
    for _ in range(100):
        rows = db.entries_for_day(today_iso())
        if len(rows) > before:
            return rows[-1]
        await asyncio.sleep(0.02)
    raise AssertionError("nothing was added")


def _banana(ids, number=1) -> dict:
    return use("propose_log", {"items": [
        {"food_id": ids["banana"], "grams": 1061, "photo_number": number}]})


async def test_his_photo_goes_with_this_one_log(seeded, user, claude):  # noqa: F811
    db, ids = seeded
    usual = _usual(db, ids["banana"])
    claude(_banana(ids))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _attach(user, "product")
    await _send(user, "1061 gram banaan")
    await user.should_see("With your photo, just this once", retries=30)
    await user.should_see(marker="ask-photo-0")
    entry = await _add(db, user)
    assert entry["grams"] == 1061 and entry["food_id"] == ids["banana"]
    assert entry["image_path"] not in ("", usual) and entry["food_photo"] == usual
    assert storage.photos.exists(entry["image_path"])
    assert db.get_food(ids["banana"])["image_path"] == usual
    # and it can go again, on the entry itself
    await user.open(f"/today/{today_iso()}")
    user.find(marker=f"entry-{entry['entry_id']}").click()
    user.find(marker="entry-usual-photo").click()
    assert db.entries_for_day(today_iso())[-1]["image_path"] == usual


async def test_the_cross_leaves_it_off(seeded, user, claude):  # noqa: F811
    db, ids = seeded
    usual = _usual(db, ids["banana"])
    claude(_banana(ids))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _attach(user, "product")
    await _send(user, "1061 gram banaan")
    await user.should_see(marker="ask-no-photo-0", retries=30)
    user.find(marker="ask-no-photo-0").click()
    await user.should_not_see(marker="ask-photo-0")
    assert (await _add(db, user))["image_path"] == usual


async def _photo_after_add(db, ids, user, claude) -> dict:  # noqa: F811
    claude(_banana(ids, 0),
           use("propose_photo", {"name": db.get_food(ids["banana"])["name"],
                                 "photo_number": 1}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _send(user, "Hoeveel is 1061 gram banaan? Log het")
    await user.should_see(marker="ask-add", retries=30)
    entry = await _add(db, user)
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _attach(user, "product")
    await _send(user, "Dit was het")
    await user.should_see(marker="ask-picture-use", retries=30)
    return entry


async def test_a_photo_after_add_just_this_once(seeded, user, claude):  # noqa: F811
    db, ids = seeded
    usual = _usual(db, ids["banana"])
    await _photo_after_add(db, ids, user, claude)
    user.find(marker="ask-picture-use").click()
    row = db.entries_for_day(today_iso())[-1]
    assert row["image_path"] != usual == row["food_photo"]


async def test_a_photo_after_add_always(seeded, user, claude):  # noqa: F811
    db, ids = seeded
    usual = _usual(db, ids["banana"])
    await _photo_after_add(db, ids, user, claude)
    user.find(marker="ask-picture-always").click()
    row = db.entries_for_day(today_iso())[-1]
    assert row["image_path"] == row["food_photo"] != usual
    assert _picture_of(db, ids["banana"]) == "product"


async def test_a_photo_for_an_open_card_goes_straight_on(seeded, user, claude):  # noqa: F811
    db, ids = seeded
    claude(use("propose_log", {"items": [{"food_id": ids["banana"], "grams": 100},
                                         PUDDING]}),
           use("propose_photo", {"name": db.get_food(ids["banana"])["name"],
                                 "photo_number": 1}))
    await user.open("/library")
    user.find(marker="ask-open").click()
    await _send(user, "Banaan en pudding: 76 kcal per 100 g, 10 g eiwit, 5.6 g "
                      "koolhydraten, 4.3 suiker, 1.5 vet, 1 verzadigd, 0.13 zout")
    await user.should_see(marker="ask-add", retries=30)
    await user.should_not_see(marker="ask-own-photo-0")
    await _attach(user, "product")
    await _send(user, "Dit is de banaan")
    await user.should_see(marker="ask-own-photo-0", retries=30)
