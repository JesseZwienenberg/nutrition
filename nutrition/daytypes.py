"""Kinds of day: a label per day ("Training", "Rest", ...) to compare by.

A label only: it does not change goals or the grade. Which labels are on
offer is a setting (a JSON list in the settings table); a day keeps its label
even when the label is later taken off the list.

With a watch a day gets "Training" or "Rest" by itself (``watch_kind``): worked
out when it is asked for and never stored, so a workout that is removed or a
type that is switched off changes the days at once. His own label always wins,
also "" (he took the watch's label off). ``by_day`` and ``of_day`` give the
labels to use; ``db.day_kinds`` only has his own.

``compare`` and ``watch_kind`` are pure; ``kinds`` / ``set_kinds`` and
``counts`` / ``set_counts`` read and write the settings.
"""
from __future__ import annotations

import json
import statistics
from dataclasses import dataclass

from . import clock, planner, settings
from .db import NutritionDB

DEFAULT_KINDS = ["Training", "Rest", "Party"]
MAX_KINDS = 8
MAX_LENGTH = 20
UNLABELLED = "No label"
TRAINING, REST = "Training", "Rest"      # what the watch can say, when on offer
# Types that make no training day unless he switches them on (Garmin's keys).
# Any other type counts until he switches it off.
NOT_TRAINING = {"other", "walking", "casual_walking", "speed_walking", "indoor_walking"}


def clean(names: list[str]) -> list[str]:
    """Trimmed, shortened, without empties and repeats (case ignored), at
    most ``MAX_KINDS``."""
    out: list[str] = []
    for name in names:
        name = " ".join(str(name).split())[:MAX_LENGTH]
        if name and name.casefold() not in {n.casefold() for n in out}:
            out.append(name)
    return out[:MAX_KINDS]


def kinds(db: NutritionDB) -> list[str]:
    """The labels on offer, in the order to show them (the defaults when
    none were chosen, or the list was emptied)."""
    return _kinds(settings.get_text(db, "day_kinds"))


def _kinds(stored: str) -> list[str]:
    if not stored:
        return list(DEFAULT_KINDS)
    try:
        return clean(json.loads(stored)) or list(DEFAULT_KINDS)
    except (ValueError, TypeError):
        return list(DEFAULT_KINDS)


def set_kinds(db: NutritionDB, names: list[str]) -> list[str]:
    names = clean(names)
    settings.set_text(db, "day_kinds", json.dumps(names))
    return names


# --- from the watch -------------------------------------------------------------
def _choices(stored: str) -> dict[str, bool]:
    try:
        found = json.loads(stored or "{}")
    except ValueError:
        return {}
    return {str(k): bool(v) for k, v in found.items()} if isinstance(found, dict) else {}


def _counts(type_key: str, choices: dict[str, bool]) -> bool:
    return choices.get(type_key, type_key not in NOT_TRAINING)


def counts(db: NutritionDB, types: list[str]) -> dict[str, bool]:
    """Per type of workout whether it makes a day a training day."""
    choices = _choices(settings.get_text(db, "training_types"))
    return {t: _counts(t, choices) for t in types}


def set_counts(db: NutritionDB, type_key: str, on: bool) -> None:
    choices = _choices(settings.get_text(db, "training_types"))
    settings.set_text(db, "training_types", json.dumps({**choices, type_key: bool(on)}))


def watch_kind(types: list[str], choices: dict[str, bool], *, over: bool) -> str | None:
    """What the watch makes of a day: training with a workout of a type that
    counts, rest when the day is ``over`` without one, else nothing yet."""
    if any(_counts(t, choices) for t in types):
        return TRAINING
    return REST if over else None


def from_watch(db: NutritionDB, start: str, end: str) -> dict[str, str]:
    """``{day: label}`` from the watch, in three queries. None before the day
    activities count from, and none for a label he took off the list. A day is
    only rest when the watch was worn on it and has data of a later day: until
    then a late workout may still have to come in with a sync."""
    text = settings.get_texts(db, "day_kinds", "training_types", "activities_from")
    names = {n.casefold(): n for n in _kinds(text["day_kinds"])}
    choices = _choices(text["training_types"])
    start = max(start, text["activities_from"])
    workouts = db.workout_types_by_day(start, end)
    worn = db.worn_days(start)
    last = min(worn[-1], clock.today_iso()) if worn else ""
    rest = {d for d in worn if d <= end and d < last}
    out = {}
    for day in sorted(rest | set(workouts)):
        kind = watch_kind(workouts.get(day, []), choices, over=day in rest)
        if kind and kind.casefold() in names:
            out[day] = names[kind.casefold()]
    return out


def by_day(db: NutritionDB, start: str, end: str) -> dict[str, str]:
    """``{day: label}`` for every day with one: his own, else the watch's."""
    labels = {**from_watch(db, start, end), **db.day_kinds(start, end)}
    return {day: kind for day, kind in labels.items() if kind}


def of_day(db: NutritionDB, day: str) -> str | None:
    return by_day(db, day, day).get(day)


def after_tap(tapped: str, own: str | None, watch: str | None) -> str | None:
    """What to store (``db.set_day_kind``) when he taps a label. Another one
    than the day has: that one. The one it has: off. That leaves the watch's
    label, or no label at all ("") when it is the watch's he tapped."""
    current = watch if own is None else own
    if tapped != current:
        return tapped
    return "" if tapped == watch else None


@dataclass
class KindStats:
    kind: str
    days: int
    means: dict[str, float]            # nutrient -> mean per day
    grade: float | None                # grade of the average intake on these days
    daily_grade: float | None          # mean of the daily grades


def compare(totals: dict[str, dict], kind_of: dict[str, str], goals: dict,
            keys: list[str], order: list[str] | None = None) -> list[KindStats]:
    """One row per kind of day that occurs in ``totals`` (day -> totals of a
    fully logged day), the days without a label last as ``UNLABELLED``. Rows
    follow ``order`` (the labels on offer), then any other label by name."""
    groups: dict[str, list[dict]] = {}
    for day, row in totals.items():
        groups.setdefault(kind_of.get(day) or UNLABELLED, []).append(row)
    order = list(order or [])
    names = ([k for k in order if k in groups]
             + sorted(k for k in groups if k not in order and k != UNLABELLED)
             + ([UNLABELLED] if UNLABELLED in groups else []))
    out = []
    for name in names:
        rows = groups[name]
        means = {k: sum(r.get(k) or 0 for r in rows) / len(rows) for k in keys}
        every = {k: sum(r.get(k) or 0 for r in rows) / len(rows)
                 for k in set(keys) | set(goals)}
        whole = planner.day_grade(every, goals)
        daily = [g.score for r in rows if (g := planner.day_grade(r, goals)) is not None]
        out.append(KindStats(name, len(rows), means,
                             None if whole is None else whole.score,
                             statistics.fmean(daily) if daily else None))
    return out
