"""A free-text note per day, written on the Today page.

Meant for jotting down what you ate when there is no time to look up its
nutrition values, so it can be added properly later. One note per day; saving
an empty note removes it. The table is ``day_notes`` (see ``schema.py``).
"""
from __future__ import annotations

from .db import NutritionDB, _now

MAX_LENGTH = 2000


def get_note(db: NutritionDB, day: str) -> str:
    """The note for ``day`` (an ISO date), or '' if there is none."""
    row = db.db.query_one("SELECT note FROM day_notes WHERE day = ?", (day,))
    return row["note"] if row else ""


def set_note(db: NutritionDB, day: str, note: str) -> str:
    """Save the note for ``day``, replacing any earlier one. Surrounding
    whitespace is dropped and the text is cut at ``MAX_LENGTH``; an empty note
    deletes the row. Returns what was stored."""
    note = (note or "").strip()[:MAX_LENGTH].strip()
    if not note:
        db.db.execute("DELETE FROM day_notes WHERE day = ?", (day,))
        return ""
    now = _now()
    db.db.execute(
        "INSERT INTO day_notes(day, note, updated_at) VALUES(?,?,?) "
        "ON CONFLICT(day) DO UPDATE SET note=?, updated_at=?",
        (day, note, now, note, now))
    return note


def notes_between(db: NutritionDB, start: str, end: str, limit: int = 50) -> list[dict]:
    """The notes of the days from ``start`` to ``end`` (ISO dates, both
    included), newest first: ``{day, note}``."""
    return db.db.query(
        "SELECT day, note FROM day_notes WHERE day >= ? AND day <= ? "
        "ORDER BY day DESC LIMIT ?", (start, end, limit))


def days_with_notes(db: NutritionDB, limit: int = 30) -> list[dict]:
    """Days that still carry a note, newest first: ``{day, note}``. A note is
    a reminder to log something properly, so Home lists these until each note
    is emptied."""
    return db.db.query(
        "SELECT day, note FROM day_notes ORDER BY day DESC LIMIT ?", (limit,))
