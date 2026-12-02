"""A food logged just once (a custom entry) can get another photo, from its
entry on Today. Before, it had no way to change it."""
from __future__ import annotations

import io

from nicegui import ui
from nicegui.elements.upload_files import SmallFileUpload
from PIL import Image

from nutrition.db import today_iso


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), "orange").save(buf, "JPEG")
    return buf.getvalue()


def _custom(db) -> tuple[int, int]:
    entry = db.add_custom_entry(today_iso(), {"name": "Kapsalon", "is_custom": 1,
                                              "energy_kcal": 250}, 400)
    food_id = next(r["food_id"] for r in db.entries_for_day(today_iso())
                   if r["entry_id"] == entry)
    return entry, food_id


async def test_the_photo_of_a_food_logged_once_can_be_changed_on_today(seeded, user):
    db, _ = seeded
    entry, food_id = _custom(db)
    await user.open("/today")
    user.find(marker=f"entry-{entry}").click()
    await user.should_see(marker="entry-photo")
    user.find(marker="entry-photo").click()
    await user.should_see("Photo")
    picker = next(iter(user.find(kind=ui.upload).elements))
    await picker.handle_uploads([SmallFileUpload(name="kapsalon.jpg",
                                                 content_type="image/jpeg", _data=_jpeg())])
    await user.should_see("Remove photo", retries=20)      # the picker shows the new photo
    user.find(marker="photo-save").click()
    await user.should_see("Photo saved")
    food = db.get_food(food_id)
    assert food["image_path"].endswith(".jpg") and db.photos.exists(food["image_path"])
    assert (food["is_custom"], food["archived"], food["energy_kcal"]) == (1, 1, 250)


async def test_a_library_food_changes_its_photo_on_its_page_not_here(seeded, user):
    db, ids = seeded
    entry = db.add_entry(today_iso(), ids["chicken"], 100)
    await user.open("/today")
    user.find(marker=f"entry-{entry}").click()
    await user.should_see("Grams")
    await user.should_not_see(marker="entry-photo")


async def test_editing_a_food_logged_once_on_its_page_keeps_it_one(seeded, user):
    db, _ = seeded
    _, food_id = _custom(db)
    await user.open(f"/food/{food_id}")
    user.find("Edit").click()
    await user.should_see("Edit product")
    user.find(marker="food-save").click()
    await user.should_see("Saved")
    assert db.get_food(food_id)["is_custom"] == 1
