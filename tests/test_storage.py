"""Photo storage: the local folder (default) and the database backend."""
from __future__ import annotations

import io

import pytest
from nicegui.testing import User
from PIL import Image

from nutrition import storage, ui as kit
from nutrition.core import config


def picture(size=(1600, 1200), fmt="JPEG", noisy=True) -> bytes:
    """A photo-like image: random noise compresses badly, like a real photo."""
    if noisy:
        import os
        img = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    else:
        img = Image.new("RGB", size, (200, 80, 40))
    buf = io.BytesIO()
    img.save(buf, fmt, quality=95)
    return buf.getvalue()


@pytest.fixture()
def database_photos(monkeypatch, data_dir):
    monkeypatch.setenv("NUTRITION_PHOTOS", "database")


# --- local (default) ----------------------------------------------------------------
def test_local_is_the_default_and_keeps_the_file_as_uploaded(db):
    assert db.photos.name == "local" and storage.photos is db.photos
    raw = picture((1000, 500))
    name = db.photos.save(raw, ".jpg")
    assert name.endswith(".jpg")
    assert (config.IMAGES_DIR / name).read_bytes() == raw
    assert db.photos.read(name) == (raw, "image/jpeg")
    assert db.photos.exists(name) and not db.photos.exists("nope.jpg")
    assert db.photos.read("nope.jpg") is None


def test_existing_local_photos_keep_working(db):
    (config.IMAGES_DIR / "old-photo.png").write_bytes(picture((40, 40), "PNG", noisy=False))
    fid = db.upsert_food({"name": "Old", "image_path": "old-photo.png"})
    assert kit.image_src(db.get_food(fid)["image_path"]) == "/food-images/old-photo.png"
    assert kit.icon_data_uri("old-photo.png").startswith("data:image/png;base64,")


async def test_local_photos_are_served(db, user: User):
    (config.IMAGES_DIR / "served.png").write_bytes(picture((40, 40), "PNG", noisy=False))
    await user.open("/")
    response = await user.http_client.get("/food-images/served.png")
    assert response.status_code == 200 and response.content.startswith(b"\x89PNG")


@pytest.mark.parametrize("name", ["../nutrition.db", "..", "a/b.jpg", "a\\b.jpg", ""])
def test_names_cannot_leave_the_photo_folder(db, name):
    assert db.photos.read(name) is None and not db.photos.exists(name)


def test_unknown_backend_is_rejected(monkeypatch, data_dir, reopen):
    monkeypatch.setenv("NUTRITION_PHOTOS", "s3")
    with pytest.raises(ValueError, match="NUTRITION_PHOTOS"):
        reopen()


# --- shrink -------------------------------------------------------------------------
def test_shrink_limits_size_and_weight():
    raw = picture((2400, 1800))
    small, mime = storage.shrink(raw)
    assert mime == "image/webp" and len(small) < len(raw)
    img = Image.open(io.BytesIO(small))
    assert max(img.size) <= storage.MAX_SIDE
    assert img.size[0] > img.size[1]                       # proportions kept
    # Pure noise is the worst case for a compressor; it still ends up small.
    assert len(small) <= storage.TARGET_BYTES * 1.5


def test_shrink_leaves_a_small_picture_small_and_keeps_transparency():
    img = Image.new("RGBA", (300, 200), (10, 200, 30, 0))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    small, mime = storage.shrink(buf.getvalue())
    out = Image.open(io.BytesIO(small))
    assert mime == "image/webp" and out.size == (300, 200) and out.mode == "RGBA"
    assert len(small) < storage.TARGET_BYTES


def test_shrink_returns_unreadable_data_untouched():
    assert storage.shrink(b"<svg xmlns='http://www.w3.org/2000/svg'/>") == (
        b"<svg xmlns='http://www.w3.org/2000/svg'/>", "application/octet-stream")


# --- database -----------------------------------------------------------------------
def test_database_backend_stores_shrunk_photos_in_the_database(database_photos, db):
    assert db.photos.name == "database"
    raw = picture((2000, 1500))
    name = db.photos.save(raw, ".jpg")
    assert name.endswith(".webp")
    assert list(config.IMAGES_DIR.iterdir()) == []         # nothing written to disk
    data, mime = db.photos.read(name)
    assert mime == "image/webp" and max(Image.open(io.BytesIO(data)).size) <= 800
    assert db.photos.exists(name) and db.photos.count() == 1
    assert kit.icon_data_uri(name).startswith("data:image/webp;base64,")


def test_database_backend_survives_a_restart(database_photos, db, reopen):
    name = db.photos.save(picture((300, 300)), ".jpg")
    again = reopen()
    assert again.photos.name == "database" and again.photos.read(name) is not None


def test_database_backend_still_finds_photos_in_the_local_folder(database_photos, db):
    (config.IMAGES_DIR / "before-switch.png").write_bytes(picture((40, 40), "PNG", noisy=False))
    assert db.photos.exists("before-switch.png")
    assert db.photos.read("before-switch.png")[1] == "image/png"


def test_uploaded_photo_moves_into_the_database_when_the_food_is_saved(database_photos, db, reopen):
    """The food form writes an upload to the local folder; saving the food
    (or a meal) takes it into the database under the same name."""
    raw = picture((1500, 1100))
    (config.IMAGES_DIR / "upload.jpg").write_bytes(raw)
    (config.IMAGES_DIR / "meal.jpg").write_bytes(picture((60, 60), noisy=False))
    fid = db.upsert_food({"name": "With photo", "image_path": "upload.jpg"})
    db.save_meal("Meal", "meal.jpg", [{"food_id": fid, "grams": 100}])
    assert db.photos.names() == ["meal.jpg", "upload.jpg"]
    (config.IMAGES_DIR / "upload.jpg").unlink()            # e.g. the server's disk was reset
    data, mime = reopen().photos.read("upload.jpg")
    assert mime == "image/webp" and len(data) < len(raw)
    db.upsert_food({**db.get_food(fid), "name": "Renamed"}, fid)      # saving again: no duplicate
    assert db.photos.count() == 2


def test_a_food_logged_once_can_get_another_photo(database_photos, db):
    """It has no form in the library; only its photo changes."""
    entry = db.add_custom_entry("2026-11-30", {"name": "Kapsalon", "is_custom": 1,
                                               "energy_kcal": 250}, 400)
    food_id = db.entries_for_day("2026-11-30")[0]["food_id"]
    before = db.get_food(food_id)
    (config.IMAGES_DIR / "plate.jpg").write_bytes(picture((900, 700)))
    db.set_food_photo(food_id, "plate.jpg")
    after = db.get_food(food_id)
    assert after["image_path"] == "plate.jpg" and db.photos.exists("plate.jpg")
    assert db.photos.names() == ["plate.jpg"]                  # into the database
    assert {k: v for k, v in after.items() if k != "image_path"} == {
        k: v for k, v in before.items() if k != "image_path"}
    assert (after["is_custom"], after["archived"]) == (1, 1)
    db.set_food_photo(food_id, "")
    assert db.get_food(food_id)["image_path"] == ""
    assert entry


def test_remote_photo_is_downloaded_into_storage(database_photos, db, monkeypatch):
    import requests

    class Reply:
        headers = {"content-type": "image/jpeg"}
        content = picture((900, 900))

        def raise_for_status(self):
            pass

    monkeypatch.setattr(requests, "get", lambda *a, **k: Reply())
    fid = db.upsert_food({"name": "Imported", "image_path": "https://shop.example/p.jpg"})
    name = db.get_food(fid)["image_path"]
    assert name.endswith(".webp") and db.photos.exists(name)


def test_remote_photo_url_is_kept_when_the_download_fails(db):
    fid = db.upsert_food({"name": "Offline", "image_path": "https://shop.example/p.jpg"})
    assert db.get_food(fid)["image_path"] == "https://shop.example/p.jpg"


async def test_database_photos_are_served(database_photos, db, user: User):
    name = db.photos.save(picture((300, 300)), ".jpg")
    await user.open("/")
    response = await user.http_client.get(f"/food-images/{name}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert "immutable" in response.headers["cache-control"]
    assert response.content == db.photos.read(name)[0]
    assert (await user.http_client.get("/food-images/missing.webp")).status_code == 404
