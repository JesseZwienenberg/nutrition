"""Kinds of day: a label per day ("Training", "Rest", ...) to compare by.

A label only: it does not change goals or the grade. Which labels are on
offer is a setting (a JSON list in the settings table); a day keeps its label
even when the label is later taken off the list.

``compare`` is pure; ``kinds`` / ``set_kinds`` read and write the setting.
"""
from __future__ import annotations

import json
import statistics
from dataclasses import dataclass

from . import planner, settings
from .db import NutritionDB

DEFAULT_KINDS = ["Training", "Rest", "Party"]
MAX_KINDS = 8
MAX_LENGTH = 20
UNLABELLED = "No label"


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
    stored = settings.get_text(db, "day_kinds")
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
