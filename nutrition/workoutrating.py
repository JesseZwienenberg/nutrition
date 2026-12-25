"""How a workout went, in one tap: which workouts the app asks about, and the
words of the question. Pure: no database, no UI.

Jesse's rules (21 December 2026, the Activities brainstorm): he will rate a
workout only when the app asks him and one tap answers it, never on a page he
has to go to. The question is how strong he felt, against a normal session of
that sport for him; how tough it was does not count (the watch has training
load for that), nor the result. Skipping leaves the rating empty, never a 3.
The app asks for two days and then lets it go, because by then he no longer
knows. A rating cannot be filled in later, for the same reason.

Which types of activity are asked about is his to choose (Settings, Garmin;
``garmin_sync.rating_choices``). Until he does, three are not: padel (his play
depends too much on opponents, partner and game plan, so a rating would say
nothing about him), walks, and "other" (25 December). Garmin calls his padel
"paddelball" (Jesse, 25 December), which does not have "padel" in it.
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
PADEL = ("paddelball", "padel")       # Garmin's name for it first
# Always a switch in Settings, also before the watch recorded one: the types
# that are off by themselves.
ALWAYS_LISTED = (PADEL[0], "walking", "other")


def asked_about(type_key: str | None, choices: dict[str, bool] | None = None) -> bool:
    """Whether a workout of this type gets the question: what he chose for it
    (``choices``, type -> on), else every type except padel, walks and "other"
    (also what a workout without a type is)."""
    key = type_key or "other"
    if choices and key in choices:
        return choices[key]
    key = key.lower()
    return (not any(name in key for name in PADEL)
            and key not in WALKS and key != "other")


def _start(workout: dict) -> datetime | None:
    try:
        return datetime.strptime((workout.get("start_local") or "")[:19],
                                 "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def to_ask(workouts: list[dict], now: datetime,
           choices: dict[str, bool] | None = None) -> list[dict]:
    """Of whole workouts without an answer yet, the ones to ask about now,
    oldest first: a type that is asked about (``choices``), started in the last
    ``ASK_HOURS`` and not in the future (a clock that is off)."""
    out = []
    for workout in workouts:
        start = _start(workout)
        if (start is not None and asked_about(workout.get("type_key"), choices)
                and now - timedelta(hours=ASK_HOURS) <= start <= now):
            out.append(workout)
    return sorted(out, key=lambda w: (w["start_local"], w["activity_id"]))


def since_day(now: datetime) -> str:
    """The earliest day a workout that is still asked about can have started on."""
    return (now - timedelta(hours=ASK_HOURS)).date().isoformat()


def words(rating: int | None) -> str:
    """ "4 · Better than usual"; "" for no rating."""
    return f"{rating} · {SCALE[rating]}" if rating in SCALE else ""
