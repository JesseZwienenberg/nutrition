"""App settings: a handful of choices kept in the database, so they are the
same on every device and survive a restart online (where the disk doesn't).

The table is ``settings`` (key, value as text; see ``schema.py``). A setting
that was never saved has its default, so an empty table means "everything as
it always was".
"""
from __future__ import annotations

import time

from .clock import DAY_ENDS
from .db import NutritionDB, _now

# key -> (default, allowed values)
CHOICES: dict[str, tuple[str, tuple[str, ...]]] = {
    # Light or dark. "auto" follows the device.
    "theme": ("auto", ("auto", "light", "dark")),
    # How the 1-10 day grade is calculated; see planner.set_formula.
    "grade_formula": ("classic", ("classic", "v2")),
    # Which Claude model answers in the Ask panel; see chat.MODELS.
    "assistant_model": ("fast", ("fast", "balanced", "best")),
    # Which one reads a photo of a label in the food form; see labels.py.
    "label_model": ("fast", ("fast", "balanced", "best")),
    # The Pattern of the day on Home, written by Claude once a day; see cards.py.
    "card_pattern": ("on", ("on", "off")),
    # Weekly advice on the Weekly review page, once a week.
    "card_weekly": ("on", ("on", "off")),
    # The evening top-up on Today, once a day from 17:00.
    "card_evening": ("on", ("on", "off")),
    # Yesterday's day note turned into entries to add, on Home.
    "card_notes": ("on", ("on", "off")),
    # Claude's read of an experiment's result, once it has ended.
    "card_verdict": ("on", ("on", "off")),
    # The month in review, once a month by the Best model; see monthly.py.
    "card_month": ("on", ("on", "off")),
    # A new food saved without a photo gets Claude's pick from online photos,
    # in the background; see photopick.auto_photo.
    "auto_photo": ("on", ("on", "off")),
    # When a day ends: a snack at 00:30 still counts for the day before when
    # this is 01:00 or later. See clock.py.
    "day_end": ("00:00", DAY_ENDS),
    # Today's logged foods as a list (time, photo, name, kcal on a line) or as
    # photo cards; the switch is on Today itself.
    "today_view": ("list", ("list", "cards")),
    "diary_view": ("cards", ("cards", "days")),
    # Timing logs: how long pages, the chat and database queries take, in the
    # server's log. For finding slow spots; see core/timing.py.
    "timing_logs": ("on", ("on", "off")),
}

DEFAULTS = {key: default for key, (default, _) in CHOICES.items()}

# Read on every page, so remembered for a short while. Not forever: online
# there can be a second copy of the app that changed a setting.
_CACHE_SECONDS = 30.0


def get_all(db: NutritionDB, *, fresh: bool = False) -> dict[str, str]:
    """Every setting with its current value (the default when never saved)."""
    hit = getattr(db, "_settings_cache", None)
    if hit and not fresh and time.monotonic() - hit[0] < _CACHE_SECONDS:
        return dict(hit[1])
    values = dict(DEFAULTS)
    for row in db.db.query("SELECT key, value FROM settings"):
        default, allowed = CHOICES.get(row["key"], (None, ()))
        if row["value"] in allowed:           # ignore unknown keys and old values
            values[row["key"]] = row["value"]
    db._settings_cache = (time.monotonic(), values)
    return dict(values)


def get(db: NutritionDB, key: str) -> str:
    return get_all(db)[key]


def set_value(db: NutritionDB, key: str, value: str) -> str:
    """Save one setting. Raises ``ValueError`` for an unknown key or value."""
    if key not in CHOICES:
        raise ValueError(f"unknown setting {key!r}")
    if value not in CHOICES[key][1]:
        raise ValueError(f"{key} must be one of {CHOICES[key][1]}, not {value!r}")
    now = _now()
    db.db.execute(
        "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=?, updated_at=?",
        (key, value, now, value, now))
    db._settings_cache = None
    return value


# --- free text ----------------------------------------------------------------
# A few facts the app keeps for itself, in the same table. Not choices, so
# ``get_all`` leaves them out.
TEXT_KEYS = ("last_backup", "assistant_usage", "day_kinds", "about_me",
             "garmin_sync")      # garmin_sync.py: when it last ran, any error
ABOUT_ME_MAX = 1000       # characters of "About you" the assistant gets


def get_text(db: NutritionDB, key: str, default: str = "") -> str:
    if key not in TEXT_KEYS:
        raise ValueError(f"unknown text setting {key!r}")
    row = db.db.query_one("SELECT value FROM settings WHERE key = ?", (key,))
    return row["value"] if row and row["value"] is not None else default


def set_text(db: NutritionDB, key: str, value: str) -> None:
    if key not in TEXT_KEYS:
        raise ValueError(f"unknown text setting {key!r}")
    now = _now()
    db.db.execute(
        "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=?, updated_at=?",
        (key, value, now, value, now))


def about_me(db: NutritionDB) -> str:
    """What he wrote about himself for the assistant (Settings → Assistant):
    sent with every question in the chat. "" when there is nothing."""
    return get_text(db, "about_me").strip()


def remember(db: NutritionDB, line: str) -> bool:
    """Add a line the chat proposed and he kept to "About you", on a line of
    its own. False when it no longer fits (``ABOUT_ME_MAX``): nothing is
    stored then, never half a line."""
    line = " ".join((line or "").split())
    now = about_me(db)
    if not line or line.casefold() in now.casefold():
        return bool(line)
    text = (now + "\n" + line).strip()
    if len(text) > ABOUT_ME_MAX:
        return False
    set_text(db, "about_me", text)
    return True


def set_about_me(db: NutritionDB, text: str) -> str:
    """Save "About you", trimmed and cut at ``ABOUT_ME_MAX``; returns what was
    stored."""
    text = (text or "").strip()[:ABOUT_ME_MAX].strip()
    set_text(db, "about_me", text)
    return text
