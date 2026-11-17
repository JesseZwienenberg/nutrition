"""Central configuration for the nutrition app.

By default everything personal (the SQLite database, your settings, food
photos) lives in one ``data/`` folder at the repo root. That folder is
git-ignored, so nothing private is ever committed, and backing everything up
is just copying that one folder.

Environment variables (all optional):

- ``NUTRITION_DATA``    the data folder (default ``data/`` in the repo root)
- ``DATABASE_URL``      a SQLAlchemy URL; default is SQLite in the data folder.
                        A hosted ``postgres://...`` URL works as is.
- ``NUTRITION_PHOTOS``  where new food photos go: ``local`` (the data folder,
                        default) or ``database``
- ``NUTRITION_PORT``    the web server port (default 8080)
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# Repo root = three levels up (nutrition/core/config.py -> core -> nutrition -> root).
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.environ.get("NUTRITION_DATA", REPO_ROOT / "data"))
CONFIG_PATH = DATA_DIR / "config.json"
# Uploaded food photos live here and are served as static files.
IMAGES_DIR = DATA_DIR / "food_images"

DATA_DIR.mkdir(parents=True, exist_ok=True)
IMAGES_DIR.mkdir(parents=True, exist_ok=True)

_DEFAULTS: dict[str, Any] = {}


def load_config() -> dict[str, Any]:
    """Load config.json, falling back to defaults for any missing key."""
    data = dict(_DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            data.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    return data


def save_config(updates: dict[str, Any]) -> dict[str, Any]:
    """Merge ``updates`` into config.json and return the full config."""
    config = load_config()
    config.update(updates)
    CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return config


def get(key: str, default: Any = None) -> Any:
    return load_config().get(key, default)


def db_path(app_name: str) -> Path:
    """Path to a given app's SQLite file (one file per app)."""
    return DATA_DIR / f"{app_name}.db"


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{Path(path).as_posix()}"


def database_url() -> str:
    """``DATABASE_URL`` if set, otherwise the local SQLite file in the data folder."""
    return os.environ.get("DATABASE_URL") or sqlite_url(db_path("nutrition"))


PHOTO_BACKENDS = ("local", "database")


def photo_backend() -> str:
    """``NUTRITION_PHOTOS``: ``local`` (default) or ``database``."""
    name = (os.environ.get("NUTRITION_PHOTOS") or "local").strip().lower()
    if name not in PHOTO_BACKENDS:
        raise ValueError(
            f"NUTRITION_PHOTOS must be one of {PHOTO_BACKENDS}, not {name!r}")
    return name
