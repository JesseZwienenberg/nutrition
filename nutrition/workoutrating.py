"""How a workout went, in one tap: which workouts the app asks about, and the
words of the question. Pure: no database, no UI.

Jesse's rules (21 December 2026, the Activities brainstorm): he will rate a
workout only when the app asks him and one tap answers it, never on a page he
has to go to. The question is how strong he felt, against a normal session of
that sport for him; how tough it was does not count (the watch has training
load for that), nor the result. Skipping leaves the rating empty, never a 3.
The app asks for two days and then lets it go, because by then he no longer
knows. A rating cannot be filled in later, for the same reason.

Not asked: padel (his play depends too much on opponents, partner and game
plan, so a rating would say nothing about him) and walks.
"""
from __future__ import annotations

from datetime import datetime, timedelta

QUESTION = "How strong did you feel?"
GUIDE = ("Against a normal session of this sport for you. How tough it was "
         "doesn't count, nor the result. When in doubt: 3.")
SCALE = {1: "Terrible", 2: "Worse than usual", 3: "Normal",
         4: "Better than usual", 5: "Great"}
ASK_HOURS = 48
WALKS = {"walking", "casual_walking", "speed_walking", "indoor_walking"}


def asked_about(type_key: str | None) -> bool:
    """Whether a workout of this type gets the question: every sport except
    padel and walks. A type Garmin did not give ("other") is asked about."""
    key = (type_key or "").lower()
    return "padel" not in key and key not in WALKS


def _start(workout: dict) -> datetime | None:
    try:
        return datetime.strptime((workout.get("start_local") or "")[:19],
                                 "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def to_ask(workouts: list[dict], now: datetime) -> list[dict]:
    """Of whole workouts without an answer yet, the ones to ask about now,
    oldest first: a sport that is asked about, started in the last
    ``ASK_HOURS`` and not in the future (a clock that is off)."""
    out = []
    for workout in workouts:
        start = _start(workout)
        if (start is not None and asked_about(workout.get("type_key"))
                and now - timedelta(hours=ASK_HOURS) <= start <= now):
            out.append(workout)
    return sorted(out, key=lambda w: (w["start_local"], w["activity_id"]))


def since_day(now: datetime) -> str:
    """The earliest day a workout that is still asked about can have started on."""
    return (now - timedelta(hours=ASK_HOURS)).date().isoformat()


def words(rating: int | None) -> str:
    """ "4 · Better than usual"; "" for no rating."""
    return f"{rating} · {SCALE[rating]}" if rating in SCALE else ""
