"""Where food photos are kept.

A photo is identified by a short name (e.g. ``3f2a…c1.webp``); that name is
what ``foods.image_path`` holds and what ``/food-images/<name>`` serves. Two
backends, chosen with the ``NUTRITION_PHOTOS`` environment variable:

- ``local`` (default): files in ``data/food_images/``, stored as uploaded.
- ``database``: rows in the ``food_photos`` table, shrunk first (longest side
  at most 800 px, WebP, about 100 KB) so a hosted database stays small. Names
  it doesn't know are looked up in the local folder, so photos saved before
  the switch keep working wherever that folder exists.

Code that reads a photo, or downloads one, goes through ``storage.photos``.
An upload in the food form is first written to the local folder (so the form
can preview it); when the food is saved, ``adopt`` moves it into the backend.
"""
from __future__ import annotations

import io
import mimetypes
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from nutrition.core import config

MAX_SIDE = 800            # px, longest side of a photo kept in the database
TARGET_BYTES = 100_000    # aim for photos of about this size or smaller

_MAGIC = [(b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
          (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif")]


def sniff_mime(data: bytes) -> str | None:
    """The image type according to the first bytes, or None if unknown."""
    for magic, mime in _MAGIC:
        if data.startswith(magic):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def photo_extension(data: bytes | None) -> str | None:
    """The file extension for ``data`` when it is a picture that can be read
    (".jpg", ".png", ".webp" or ".gif"), else None: an error page or a broken
    download is never kept as a food's photo."""
    from PIL import Image, UnidentifiedImageError

    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            kind = (img.format or "").upper()
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    return {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif"}.get(kind)


def _safe(name: str) -> bool:
    """A plain file name: never a path that could leave the photo folder."""
    return bool(name) and name == Path(name).name and name not in (".", "..") and "\\" not in name


def _extension(mime: str, fallback: str = ".jpg") -> str:
    ext = mimetypes.guess_extension(mime or "") or fallback
    return ".jpg" if ext == ".jpe" else ext


def shrink(data: bytes, max_side: int = MAX_SIDE,
           target_bytes: int = TARGET_BYTES) -> tuple[bytes, str]:
    """``data`` re-encoded as a WebP no larger than ``max_side`` px and, where
    possible, ``target_bytes``. Returns ``(bytes, content_type)``. Something
    Pillow can't read (or an animation) is returned as it came."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    original = (data, sniff_mime(data) or "application/octet-stream")
    try:
        img = Image.open(io.BytesIO(data))
        if getattr(img, "is_animated", False):
            return original
        img = ImageOps.exif_transpose(img)           # phone photos: apply the rotation
        img = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        return original

    side = max_side
    best = b""
    while True:
        small = img.copy()
        small.thumbnail((side, side), Image.LANCZOS)
        for quality in (80, 70, 60, 50):
            buf = io.BytesIO()
            small.save(buf, "WEBP", quality=quality, method=6)
            best = buf.getvalue()
            if len(best) <= target_bytes:
                return best, "image/webp"
        if side <= 320:
            return best, "image/webp"                # as small as it sensibly gets
        side = int(side * 0.8)


class LocalPhotos:
    """Photos as files in the data folder, kept exactly as uploaded."""
    name = "local"

    @property
    def folder(self) -> Path:
        return config.IMAGES_DIR

    def save(self, data: bytes, ext: str = ".jpg") -> str:
        fname = f"{uuid4().hex}{ext if ext.startswith('.') else '.' + ext}"
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / fname).write_bytes(data)
        return fname

    def read(self, name: str) -> tuple[bytes, str] | None:
        if not _safe(name):
            return None
        path = self.folder / name
        try:
            if not path.is_file():
                return None
            data = path.read_bytes()
        except OSError as exc:
            print(f"[nutrition] couldn't read photo {name}: {exc}")
            return None
        return data, sniff_mime(data) or mimetypes.guess_type(name)[0] or "image/jpeg"

    def exists(self, name: str) -> bool:
        return _safe(name) and (self.folder / name).is_file()

    def adopt(self, name: str) -> None:
        """Take in a photo that was just written to the local folder. Nothing
        to do here: the local folder is this backend."""

    def names(self) -> list[str]:
        return sorted(p.name for p in self.folder.iterdir() if p.is_file()) \
            if self.folder.is_dir() else []


class DatabasePhotos:
    """Photos as rows in ``food_photos``, shrunk before they are stored."""
    name = "database"

    def __init__(self, database, fallback: LocalPhotos | None = None):
        self.db = database
        self.fallback = fallback or LocalPhotos()

    def save(self, data: bytes, ext: str = ".jpg") -> str:
        small, mime = shrink(data)
        fname = f"{uuid4().hex}{_extension(mime, ext)}"
        self.put(fname, small, mime)
        return fname

    def put(self, name: str, data: bytes, content_type: str) -> None:
        """Store already-prepared bytes under a given name (no-op if taken)."""
        if not _safe(name):
            raise ValueError(f"not a valid photo name: {name!r}")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        self.db.execute(
            "INSERT INTO food_photos(name, content_type, data, created_at) VALUES(?,?,?,?) "
            "ON CONFLICT(name) DO NOTHING", (name, content_type, data, now))

    def adopt(self, name: str) -> None:
        """Take in a photo that was just written to the local folder (a fresh
        upload): store a shrunk copy under the same name. The local file is
        left alone. Does nothing if the database already has it."""
        if not _safe(name) or self.db.query_one(
                "SELECT 1 AS x FROM food_photos WHERE name = ?", (name,)):
            return
        found = self.fallback.read(name)
        if found:
            self.put(name, *shrink(found[0]))

    def read(self, name: str) -> tuple[bytes, str] | None:
        if not _safe(name):
            return None
        row = self.db.query_one(
            "SELECT data, content_type FROM food_photos WHERE name = ?", (name,))
        if row:
            return bytes(row["data"]), row["content_type"]
        return self.fallback.read(name)

    def exists(self, name: str) -> bool:
        if not _safe(name):
            return False
        return bool(self.db.query_one("SELECT 1 AS x FROM food_photos WHERE name = ?", (name,))) \
            or self.fallback.exists(name)

    def names(self) -> list[str]:
        return [r["name"] for r in self.db.query("SELECT name FROM food_photos ORDER BY name")]

    def count(self) -> int:
        return self.db.query_one("SELECT COUNT(*) AS n FROM food_photos")["n"]


# The backend in use. NutritionDB sets it at startup (see ``configure``).
photos: LocalPhotos | DatabasePhotos = LocalPhotos()


def configure(database) -> LocalPhotos | DatabasePhotos:
    """Pick the backend named by ``NUTRITION_PHOTOS`` for this database."""
    global photos
    photos = DatabasePhotos(database) if config.photo_backend() == "database" else LocalPhotos()
    return photos
