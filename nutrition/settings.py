"""App settings: a handful of choices kept in the database, so they are the
same on every device and survive a restart online (where the disk doesn't).

The table is ``settings`` (key, value as text; see ``schema.py``). A setting
that was never saved has its default, so an empty table means "everything as
it always was".
"""
from __future__ import annotations

import json
import time
from datetime import date

from . import bloodalcohol
from . import clock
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
    # Which total-body-water equation the blood-alcohol estimate uses
    # (bloodalcohol.total_body_water); Watson has one per sex.
    "sex": ("male", ("male", "female")),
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
             "garmin_sync",      # garmin_sync.py: when it last ran, any error
             "activities_from",  # garmin_sync.count_from
             "usual_meals_away", # Today: "Not now" on the usual meals, until when
             "auto_backup",      # autobackup.py: the last one, any error
             "training_types",   # daytypes.py: which workouts make a training day
             "rating_types",     # garmin_sync.rating_choices: which workouts to ask about
             "chat_unread",      # pages/ask.py: the conversation with an answer not seen yet
             "height_cm", "birth_date")   # his body, for bloodalcohol.py
ABOUT_ME_MAX = 1000       # characters of "About you" the assistant gets


def get_text(db: NutritionDB, key: str, default: str = "") -> str:
    if key not in TEXT_KEYS:
        raise ValueError(f"unknown text setting {key!r}")
    row = db.db.query_one("SELECT value FROM settings WHERE key = ?", (key,))
    return row["value"] if row and row["value"] is not None else default


def get_texts(db: NutritionDB, *keys: str) -> dict[str, str]:
    """Several text settings in one query; "" for one never set."""
    for key in keys:
        if key not in TEXT_KEYS:
            raise ValueError(f"unknown text setting {key!r}")
    rows = db.db.query("SELECT key, value FROM settings WHERE key IN "
                       f"({','.join('?' * len(keys))})", keys)
    found = {r["key"]: r["value"] or "" for r in rows}
    return {key: found.get(key, "") for key in keys}


def set_text(db: NutritionDB, key: str, value: str) -> None:
    if key not in TEXT_KEYS:
        raise ValueError(f"unknown text setting {key!r}")
    now = _now()
    db.db.execute(
        "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=?, updated_at=?",
        (key, value, now, value, now))


def switches(stored: str) -> dict[str, bool]:
    """A text setting that holds switches (JSON, name -> on or off); empty
    when nothing usable is stored."""
    try:
        found = json.loads(stored or "{}")
    except ValueError:
        return {}
    return {str(k): bool(v) for k, v in found.items()} if isinstance(found, dict) else {}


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


# --- his body -------------------------------------------------------------------
# Height and birth date are only used by the blood-alcohol estimate
# (bloodalcohol.py), which needs total body water and so weight, height, age
# and sex. Weight it reads from the weigh-ins; these two it cannot work out,
# so Settings asks for them. Stored as free text and validated here, because
# a number out of range is worse than none: it would quietly skew a promille.


def height_cm(db: NutritionDB) -> float | None:
    """His height in centimetres, or None when it was never filled in or
    what is stored is not a sane height."""
    try:
        value = float(get_text(db, "height_cm"))
    except ValueError:
        return None
    return value if bloodalcohol.MIN_HEIGHT_CM <= value <= bloodalcohol.MAX_HEIGHT_CM else None


def set_height_cm(db: NutritionDB, value: float | str | None) -> None:
    """Save his height. "" or None clears it; anything outside
    ``MIN_HEIGHT_CM``-``MAX_HEIGHT_CM`` raises ``ValueError`` (the page shows
    that, rather than a silently clamped number: see ui.number in the
    pitfalls)."""
    if value is None or str(value).strip() == "":
        set_text(db, "height_cm", "")
        return
    try:
        number = float(str(value).replace(",", "."))
    except ValueError:
        raise ValueError("height must be a number in centimetres")
    if not bloodalcohol.MIN_HEIGHT_CM <= number <= bloodalcohol.MAX_HEIGHT_CM:
        raise ValueError(
            f"height must be between {bloodalcohol.MIN_HEIGHT_CM:.0f} and "
            f"{bloodalcohol.MAX_HEIGHT_CM:.0f} cm")
    set_text(db, "height_cm", f"{number:g}")


def birth_date(db: NutritionDB) -> str | None:
    """His date of birth as an ISO date, or None when it was never filled in
    or does not give a sane age."""
    value = get_text(db, "birth_date").strip()
    try:
        date.fromisoformat(value)
    except ValueError:
        return None
    years = bloodalcohol.age_on(value, clock.today_iso())
    return value if bloodalcohol.MIN_AGE <= years <= bloodalcohol.MAX_AGE else None


def set_birth_date(db: NutritionDB, value: str | None) -> None:
    """Save his date of birth ("1997-04-23"). "" or None clears it; a date
    that is not a date, or that makes him younger than ``MIN_AGE`` or older
    than ``MAX_AGE``, raises ``ValueError``."""
    value = (value or "").strip()
    if not value:
        set_text(db, "birth_date", "")
        return
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError("date of birth must be a date, as 1997-04-23")
    years = bloodalcohol.age_on(value, clock.today_iso())
    if not bloodalcohol.MIN_AGE <= years <= bloodalcohol.MAX_AGE:
        raise ValueError(
            f"that date makes you {years:.0f}; it should be between "
            f"{bloodalcohol.MIN_AGE} and {bloodalcohol.MAX_AGE}")
    set_text(db, "birth_date", value)
