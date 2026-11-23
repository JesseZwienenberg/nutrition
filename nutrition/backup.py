"""Copying a whole nutrition database into another one, photos included.

Two users:

- ``scripts/migrate_to_cloud.py`` (local SQLite -> the hosted database, or any
  database -> any other one), through ``migrate``;
- the **Download backup** button in Settings, through ``export_file``: the
  running database as one SQLite file. That file is a complete, working
  nutrition database: every table, and every photo in its ``food_photos``
  table. README.md ("Backups") says how to put one back.

No UI in here.
"""
from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa

from . import schema, storage
from .core import config
from .core.db import Database, normalize_url, upgrade

CHUNK = 500


class MigrationError(Exception):
    """Something the user has to decide or fix; nothing was written."""


def _coerce(table: sa.Table, row: dict) -> dict:
    """A source row with every value in its column's type. SQLite stores
    whatever it is given (a number as text, 1.0 in an integer column);
    Postgres does not accept that."""
    out = {}
    for col in table.columns:
        v = row.get(col.name)
        if v is not None:
            try:
                if isinstance(col.type, sa.Float):
                    v = float(v) if v != "" else None
                elif isinstance(col.type, sa.Integer):
                    v = int(v) if v != "" else None
                elif isinstance(col.type, sa.Text):
                    v = str(v)
            except (TypeError, ValueError) as exc:
                raise MigrationError(
                    f"{table.name}: row {row} has a value in '{col.name}' that is not "
                    f"a valid {col.type}: {v!r}") from exc
        out[col.name] = v
    return out


def _pk(table: sa.Table) -> str:
    return list(table.primary_key.columns)[0].name


def _rows(conn, table: sa.Table) -> dict:
    """Every row of ``table`` by primary key."""
    pk = _pk(table)
    return {r[pk]: _coerce(table, dict(r)) for r in conn.execute(sa.select(table)).mappings()}


def _counts(conn) -> dict[str, int]:
    return {t.name: conn.execute(sa.select(sa.func.count()).select_from(t)).scalar()
            for t in schema.COPY_ORDER}


def _photo_count(conn) -> int:
    return conn.execute(sa.select(sa.func.count()).select_from(schema.food_photos)).scalar()


def _referenced_photos(conn) -> list[str]:
    """The photo names foods point at (remote URLs are not photos we hold)."""
    names = conn.execute(sa.select(schema.foods.c.image_path).distinct()).scalars()
    return sorted(n for n in names if n and not n.startswith(("http://", "https://")))


def _table(title: str, before: dict, after: dict | None, out) -> None:
    out(title)
    width = max(len(n) for n in before)
    for name, n in before.items():
        line = f"  {name:<{width}}  {n:>7}"
        if after is not None:
            line += f"  ->  {after[name]:>7}"
        out(line)


def migrate(target_url: str, source_url: str | None = None, images_dir: Path | None = None,
            overwrite: bool = False, keep_target: bool = False, dry_run: bool = False,
            out=print) -> dict:
    """Copy everything from the source database into the target. Returns a
    summary dict; raises ``MigrationError`` when nothing could safely be done."""
    source_url = normalize_url(source_url or config.sqlite_url(config.db_path("nutrition")))
    target_url = normalize_url(target_url)
    images_dir = Path(images_dir or config.IMAGES_DIR)
    if source_url == target_url:
        raise MigrationError("The source and the target are the same database.")
    if overwrite and keep_target:
        raise MigrationError("Choose either --overwrite or --keep-target, not both.")
    if source_url.startswith("sqlite:///") and not Path(source_url[len("sqlite:///"):]).is_file():
        raise MigrationError(f"No local database found at {source_url[len('sqlite:///'):]}")

    source, target = Database(source_url), Database(target_url)
    try:
        upgrade(source.engine)
        upgrade(target.engine)
        local_photos = storage.LocalPhotos()
        source_photos = storage.DatabasePhotos(source, fallback=local_photos)
        target_photos = storage.DatabasePhotos(target)
        folder = config.IMAGES_DIR
        config.IMAGES_DIR = images_dir            # where LocalPhotos looks
        try:
            return _run(source, target, source_photos, target_photos,
                        overwrite, keep_target, dry_run, out)
        finally:
            config.IMAGES_DIR = folder
    finally:
        source.dispose()
        target.dispose()


def _run(source, target, source_photos, target_photos, overwrite, keep_target, dry_run, out) -> dict:
    with source.engine.connect() as src:
        data = {t.name: _rows(src, t) for t in schema.COPY_ORDER}
        source_counts = _counts(src)
        wanted_photos = _referenced_photos(src)
    available = {n: source_photos.exists(n) for n in wanted_photos}
    missing_photos = [n for n, ok in available.items() if not ok]

    out(f"Source: {source.engine.url.render_as_string(hide_password=True)}")
    out(f"Target: {target.engine.url.render_as_string(hide_password=True)}")
    out("")
    _table("Source rows:", source_counts, None, out)
    out(f"  photos used by foods: {len(wanted_photos)}"
        + (f" ({len(missing_photos)} not found locally)" if missing_photos else ""))
    out("")

    with target.engine.begin() as dst:
        before = _counts(dst)
        photos_before = _photo_count(dst)
        existing = {t.name: _rows(dst, t) for t in schema.COPY_ORDER}

        new, conflicts = {}, {}
        for t in schema.COPY_ORDER:
            new[t.name] = [r for pk, r in data[t.name].items() if pk not in existing[t.name]]
            conflicts[t.name] = [r for pk, r in data[t.name].items()
                                 if pk in existing[t.name] and existing[t.name][pk] != r]
        clashing = {name: len(rows) for name, rows in conflicts.items() if rows}
        if clashing and not (overwrite or keep_target):
            raise MigrationError(
                "The target already has different data under the same ids "
                f"({', '.join(f'{n}: {c}' for n, c in clashing.items())}). Nothing was "
                "changed.\nUse an empty database, or run again with --overwrite (your "
                "local copy wins) or --keep-target (those rows stay as they are).")

        for t in schema.COPY_ORDER:
            pk = _pk(t)
            inserts = new[t.name]
            updates = conflicts[t.name] if overwrite else []
            if t is schema.products:
                # products and foods refer to each other: add products without
                # their default food first, fill that in once the foods exist.
                inserts = [{**r, "default_food_id": None} for r in inserts]
                updates = [{**r, "default_food_id": None} for r in updates]
            for i in range(0, len(inserts), CHUNK):
                dst.execute(sa.insert(t), inserts[i:i + CHUNK])
            for r in updates:
                dst.execute(sa.update(t).where(t.c[pk] == r[pk]),
                            {k: v for k, v in r.items() if k != pk})
        for r in new["products"] + (conflicts["products"] if overwrite else []):
            dst.execute(sa.update(schema.products).where(schema.products.c.id == r["id"]),
                        {"default_food_id": r["default_food_id"]})

        if dst.dialect.name == "postgresql":
            # New ids must continue after the copied ones.
            for t in schema.COPY_ORDER:
                if "id" in t.c:
                    dst.execute(sa.text(
                        f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {t.name}), 1), "
                        f"(SELECT MAX(id) FROM {t.name}) IS NOT NULL)"))

        have = set(dst.execute(sa.select(schema.food_photos.c.name)).scalars())
        copied = 0
        for name in wanted_photos:
            if name in have or not available[name]:
                continue
            raw, _mime = source_photos.read(name)
            small, mime = storage.shrink(raw)
            dst.execute(sa.insert(schema.food_photos), {
                "name": name, "content_type": mime, "data": small})
            copied += 1

        after = _counts(dst)
        photos_after = _photo_count(dst)
        summary = {
            "source": source_counts, "before": before, "after": after,
            "added": {n: len(rows) for n, rows in new.items()},
            "updated": {n: (len(rows) if overwrite else 0) for n, rows in conflicts.items()},
            "kept": {n: (len(rows) if keep_target else 0) for n, rows in conflicts.items()},
            "photos_before": photos_before, "photos_after": photos_after,
            "photos_copied": copied, "photos_missing": missing_photos, "dry_run": dry_run,
        }

        _table("Target rows (before -> after):", before, after, out)
        out(f"  {'photos':<{max(len(n) for n in before)}}  {photos_before:>7}  ->  {photos_after:>7}")
        out("")
        added, updated = sum(summary["added"].values()), sum(summary["updated"].values())
        kept = sum(summary["kept"].values())
        out(f"Added {added} rows and {copied} photos"
            + (f", replaced {updated} rows" if updated else "")
            + (f", left {kept} differing rows untouched" if kept else "") + ".")
        for name in missing_photos:
            out(f"  photo not found locally, skipped: {name}")
        if dry_run:
            out("Dry run: nothing was saved.")
            dst.rollback()
        elif not (added or updated or copied):
            out("The target was already up to date.")
    return summary


def export_file(database: Database, path: Path) -> dict:
    """Write everything in ``database`` to a new SQLite file at ``path`` and
    return the summary ``migrate`` gives (row counts, ``photos_copied``,
    ``photos_missing``). Photos come from wherever the app keeps them (the
    local folder or the database). The source is only read."""
    path = Path(path)
    if path.exists():
        raise MigrationError(f"{path} already exists")
    target = Database(config.sqlite_url(path))
    try:
        upgrade(target.engine)
        return _run(database, target, storage.photos, storage.DatabasePhotos(target),
                    overwrite=False, keep_target=False, dry_run=False,
                    out=lambda *_: None)
    finally:
        target.dispose()
