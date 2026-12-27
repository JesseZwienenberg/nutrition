"""Backups: the whole database as one SQLite file, and putting it back."""
from __future__ import annotations

import sqlalchemy as sa
import pytest

from nutrition import backup, schema, settings, storage
from nutrition.core import config
from nutrition.core.db import Database
from nutrition.db import NutritionDB
from tests.test_storage import picture


def _counts(database: Database) -> dict[str, int]:
    with database.engine.connect() as conn:
        return {t.name: conn.execute(sa.select(sa.func.count()).select_from(t)).scalar()
                for t in schema.COPY_ORDER}


def test_a_backup_holds_every_row_and_photo_and_can_be_put_back(seeded, tmp_path):
    db, ids = seeded
    photo = storage.photos.save(picture((900, 600)))
    db.db.execute("UPDATE foods SET image_path = ? WHERE id = ?", (photo, ids["chicken"]))
    db.set_weight("2026-11-20", 80.5)
    db.set_day_partial("2026-11-19", True)
    settings.set_value(db, "grade_formula", "v2")
    before = _counts(db.db)
    totals = db.daily_totals_range("2000-01-01", "2100-01-01", include_partial=True)

    path = tmp_path / "out" / "backup.db"
    path.parent.mkdir()
    summary = backup.export_file(db.db, path)
    assert summary["after"] == before and summary["photos_copied"] == 1
    assert path.read_bytes()[:15] == b"SQLite format 3"
    assert _counts(db.db) == before                           # the source is only read
    with pytest.raises(backup.MigrationError):
        backup.export_file(db.db, path)                       # never overwrites a file

    # The file works as a database on its own ...
    copy = Database(config.sqlite_url(path))
    try:
        assert _counts(copy) == before
        assert storage.DatabasePhotos(copy).exists(photo)
    finally:
        copy.dispose()

    # ... and can be put back into an empty database.
    restored_url = config.sqlite_url(tmp_path / "restored.db")
    result = backup.migrate(restored_url, source_url=config.sqlite_url(path),
                            out=lambda *_: None)
    assert result["after"] == before and result["photos_after"] == 1
    restored = NutritionDB(restored_url)
    try:
        again = restored.daily_totals_range("2000-01-01", "2100-01-01",
                                            include_partial=True)
        assert [r["day"] for r in again] == [r["day"] for r in totals]
        for now, was in zip(again, totals):
            assert now == pytest.approx(was)
        assert restored.weights() == [{"day": "2026-11-20", "weight_kg": 80.5}]
        assert restored.partial_days() == {"2026-11-19"}
        assert settings.get(restored, "grade_formula") == "v2"
    finally:
        restored.db.dispose()


def test_photos_in_the_database_are_copied_as_stored_a_batch_at_a_time(seeded, tmp_path,
                                                                        monkeypatch):
    """Online every photo is in food_photos, shrunk when it was stored. The
    backup copies those byte for byte and asks for them a batch at a time;
    asking twice per photo and shrinking each again took 2 minutes of the
    server's CPU (19 December). A photo only in the local folder is still
    shrunk on the way."""
    db, ids = seeded
    in_db = storage.DatabasePhotos(db.db)
    monkeypatch.setattr(storage, "photos", in_db)
    monkeypatch.setattr(backup, "PHOTO_BATCH", 2)
    foods = ["chicken", "oats", "milk", "banana", "yoghurt"]
    stored = {}
    for key in foods:
        name = in_db.save(picture((300, 200)))
        stored[name] = in_db.read(name)
        db.db.execute("UPDATE foods SET image_path = ? WHERE id = ?", (name, ids[key]))
    only_local = storage.LocalPhotos().save(picture((900, 600)))     # in the folder only
    db.db.execute("UPDATE foods SET image_path = ? WHERE id = ?",
                  (only_local, ids["wrap"]))

    shrunk = []
    real_shrink = storage.shrink
    monkeypatch.setattr(storage, "shrink",
                        lambda data, *a, **k: shrunk.append(1) or real_shrink(data, *a, **k))
    photo_queries = []
    listen = lambda conn, cursor, statement, *rest: (  # noqa: E731
        photo_queries.append(statement) if "food_photos" in statement else None)
    sa.event.listen(db.db.engine, "before_cursor_execute", listen)
    try:
        summary = backup.export_file(db.db, tmp_path / "backup.db")
    finally:
        sa.event.remove(db.db.engine, "before_cursor_execute", listen)

    assert summary["photos_copied"] == 6 and summary["photos_missing"] == []
    assert len(shrunk) == 1                          # only the photo from the folder
    assert len(photo_queries) == 3 + 3               # names, then photos: 5 in batches of 2
    copy = Database(config.sqlite_url(tmp_path / "backup.db"))
    try:
        kept = storage.DatabasePhotos(copy)
        for name, (data, mime) in stored.items():
            assert kept.read(name) == (data, mime)   # byte for byte, as stored
        assert kept.exists(only_local)
    finally:
        copy.dispose()


def test_text_settings_are_kept_apart_from_choices(db):
    assert settings.get_text(db, "last_backup") == ""
    settings.set_text(db, "last_backup", "2026-11-21")
    settings.set_text(db, "last_backup", "2026-11-22")
    assert settings.get_text(db, "last_backup") == "2026-11-22"
    assert "last_backup" not in settings.get_all(db, fresh=True)
    with pytest.raises(ValueError):
        settings.set_text(db, "theme", "dark")
    with pytest.raises(ValueError):
        settings.get_text(db, "anything")


async def test_the_download_is_a_database_file_and_is_remembered(seeded, user):
    await user.open("/settings/backup")
    await user.should_see("No backup downloaded yet.")
    from nutrition import main
    response = main.backup_download()
    assert response.filename.startswith("healthbar-backup-") and response.filename.endswith(".db")
    with open(response.path, "rb") as f:
        assert f.read(15) == b"SQLite format 3"
    await response.background()                              # the temporary folder goes
    import os
    assert not os.path.exists(response.path)
    await user.open("/settings/backup")
    await user.should_see("Last backup: today.")
