"""scripts/migrate_to_cloud.py: local SQLite + photos -> another database.

The target is a second SQLite file, and Postgres too when TEST_POSTGRES_URL is set.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

from nutrition.core import config
from nutrition.db import NutritionDB
from tests import scenario
from tests.test_snapshot import snapshot
from tests.test_storage import picture

_spec = importlib.util.spec_from_file_location(
    "migrate_to_cloud", Path(__file__).resolve().parents[1] / "scripts" / "migrate_to_cloud.py")
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


@pytest.fixture()
def target_url(data_dir) -> str:
    """An empty target database (data_dir wiped it if it is Postgres)."""
    return os.environ.get("DATABASE_URL") or config.sqlite_url(data_dir / "target.db")


@pytest.fixture()
def local(data_dir, target_url, monkeypatch):
    """The local SQLite database with the scenario and two photos."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db = NutritionDB(config.sqlite_url(config.db_path("nutrition")))
    ids = scenario.build(db)
    (config.IMAGES_DIR / "chicken.jpg").write_bytes(picture((1400, 1000)))
    (config.IMAGES_DIR / "unused.jpg").write_bytes(picture((50, 50), noisy=False))
    for key, image in (("chicken", "chicken.jpg"), ("oats", "lost.jpg"),
                       ("milk", "https://shop.example/milk.jpg")):
        db.db.execute("UPDATE foods SET image_path = ? WHERE id = ?", (image, ids[key]))
    yield db, ids
    db.db.dispose()


def open_target(url, monkeypatch):
    monkeypatch.setenv("NUTRITION_PHOTOS", "database")
    return NutritionDB(url)


def quiet(*_args):
    pass


def test_everything_arrives_and_queries_answer_the_same(local, target_url, monkeypatch):
    db, ids = local
    result = script.migrate(target_url, out=quiet)
    assert result["after"] == result["source"]
    assert sum(result["before"].values()) == 0
    assert result["after"]["foods"] == 15 and result["after"]["log_entries"] == 19

    target = open_target(target_url, monkeypatch)
    try:
        assert snapshot(target, ids) == snapshot(db, ids)
        # ids keep counting after the copied rows (Postgres sequences are moved up)
        assert target.upsert_food({"name": "New in the cloud"}) == 16
        assert target.add_entry("2026-01-01", 16, 10) == 20
    finally:
        target.db.dispose()


def test_running_twice_changes_nothing(local, target_url):
    first = script.migrate(target_url, out=quiet)
    second = script.migrate(target_url, out=quiet)
    assert second["before"] == first["after"] == second["after"]
    assert sum(second["added"].values()) == 0 and second["photos_copied"] == 0
    assert second["photos_before"] == second["photos_after"] == 1


def test_a_later_run_only_adds_what_is_new(local, target_url):
    db, ids = local
    script.migrate(target_url, out=quiet)
    db.add_entry(scenario.day(0), ids["banana"], 99)
    again = script.migrate(target_url, out=quiet)
    assert again["added"]["log_entries"] == 1 and sum(again["added"].values()) == 1


def test_photos_are_copied_shrunk_and_missing_ones_reported(local, target_url, monkeypatch):
    import io

    from PIL import Image
    result = script.migrate(target_url, out=quiet)
    assert (result["photos_before"], result["photos_after"], result["photos_copied"]) == (0, 1, 1)
    assert result["photos_missing"] == ["lost.jpg"]

    target = open_target(target_url, monkeypatch)
    try:
        data, mime = target.photos.read("chicken.jpg")          # same name: foods still point at it
        assert mime == "image/webp" and max(Image.open(io.BytesIO(data)).size) <= 800
        assert len(data) < (config.IMAGES_DIR / "chicken.jpg").stat().st_size
        assert target.photos.names() == ["chicken.jpg"]         # unused/remote ones aren't copied
        assert target.get_food(local[1]["milk"])["image_path"] == "https://shop.example/milk.jpg"
    finally:
        target.db.dispose()


def test_target_with_other_data_is_left_alone_until_told(local, target_url, monkeypatch):
    db, ids = local
    started_first = open_target(target_url, monkeypatch)       # seeds its own examples + goals
    started_first.db.dispose()
    monkeypatch.delenv("NUTRITION_PHOTOS")

    with pytest.raises(script.MigrationError, match="different data under the same ids"):
        script.migrate(target_url, out=quiet)
    check = NutritionDB(target_url)
    assert len(check.foods(include_archived=True)) == 5         # untouched
    check.db.dispose()

    kept = script.migrate(target_url, keep_target=True, out=quiet)
    assert sum(kept["kept"].values()) > 0 and kept["after"]["foods"] == 15
    check = NutritionDB(target_url)
    assert check.get_food(ids["chicken"])["price"] == 0         # the target's own row stayed
    assert check.goals()["fiber_g"]["ideal"] == 30
    check.db.dispose()

    replaced = script.migrate(target_url, overwrite=True, out=quiet)
    assert sum(replaced["updated"].values()) > 0
    check = NutritionDB(target_url)
    assert check.get_food(ids["chicken"])["price"] == 6         # the local copy won
    assert check.goals()["fiber_g"]["ideal"] == 32
    assert snapshot(check, ids) == snapshot(db, ids)
    check.db.dispose()


def test_dry_run_saves_nothing(local, target_url):
    result = script.migrate(target_url, dry_run=True, out=quiet)
    assert result["after"]["foods"] == 15                       # what it would be
    real = script.migrate(target_url, out=quiet)
    assert sum(real["before"].values()) == 0 and real["photos_before"] == 0


def test_refuses_nonsense(local, target_url, data_dir):
    with pytest.raises(script.MigrationError, match="same database"):
        script.migrate(config.sqlite_url(config.db_path("nutrition")), out=quiet)
    with pytest.raises(script.MigrationError, match="either"):
        script.migrate(target_url, overwrite=True, keep_target=True, out=quiet)
    with pytest.raises(script.MigrationError, match="No local database"):
        script.migrate(target_url, source_url=config.sqlite_url(data_dir / "nope.db"), out=quiet)


def test_command_line_prints_counts_before_and_after(local, target_url, capsys):
    assert script.main(["--target", target_url]) == 0
    out = capsys.readouterr().out
    assert "Source rows:" in out and "Target rows (before -> after):" in out
    assert "log_entries" in out and "->       19" in out
    assert "photos used by foods: 2 (1 not found locally)" in out
    assert "Added" in out and "1 photos" in out
    assert "password" not in out

    assert script.main(["--target", target_url]) == 0
    assert "The target was already up to date." in capsys.readouterr().out

    assert script.main(["--target", target_url, "--overwrite", "--keep-target"]) == 1
    assert "Stopped:" in capsys.readouterr().err
