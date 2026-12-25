"""Usual meals: the foods he logs together again and again, offered in one tap
around the time of day he has them. Pure.

It works on entries that have a time (``eaten_at``): foods started within
``GAP_HOURS`` of each other are one sitting. A usual meal is a set of two or
more foods that comes back in sittings around the same time (``NEAR_HOURS``
either side of now) on enough days. "Enough" is ``MIN_DAYS`` and
``MIN_SHARE`` of the days he logged something at that time, so a pair that
happened three times among forty different dinners is not called usual. Days of
the other kind (weekend against weekdays) count half: a weekday breakfast is
only offered on a Saturday when it is a habit there or very common otherwise.

The variations of a product count as one food, as in the add sheet. The
amounts and the variation are those of the last sitting that had all of it, so
adding is copying those entries, with their own ingredient amounts. Nothing is
guessed: an entry without a time is not used, and nothing is logged without
his tap.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import combinations

from . import clock

LOOK_BACK_DAYS = 28
GAP_HOURS = 0.75          # between one food and the next of the same sitting
NEAR_HOURS = 1.5          # around this time of day
MIN_DAYS = 3
MIN_SHARE = 0.15
STILL_DAYS = 14           # had at least once in these days, or it is over
OTHER_KIND = 0.5          # what a weekend day counts for on a weekday, and back
MOST = 2                  # meals offered at a time
LOGGED_ENOUGH = 2         # foods logged around now: he has had this meal


def key_of(row: dict) -> tuple[str, int]:
    """What counts as the same food: its product, else the food itself
    (``base_id``: an earlier version is the food)."""
    if row.get("group_id"):
        return ("product", row["group_id"])
    return ("food", row["base_id"])


@dataclass
class Sitting:
    day: str
    start: float                                   # hours, clock.day_hours
    rows: list[dict] = field(default_factory=list)

    @property
    def keys(self) -> frozenset:
        return frozenset(key_of(r) for r in self.rows)


@dataclass
class Usual:
    rows: list[dict]          # the entries to log again (the last time's), in order
    days: int                 # days on which he had all of it around this time
    of_days: int              # days on which he logged anything around this time
    last_day: str

    @property
    def keys(self) -> frozenset:
        return frozenset(key_of(r) for r in self.rows)


def sittings(rows: list[dict]) -> list[Sitting]:
    """The timed entries as sittings, oldest first."""
    timed = sorted((r for r in rows if r.get("eaten_at")),
                   key=lambda r: (r["day"], clock.day_hours(r["eaten_at"]),
                                  r["entry_id"]))
    out: list[Sitting] = []
    before = 0.0
    for row in timed:
        at = clock.day_hours(row["eaten_at"])
        if not out or out[-1].day != row["day"] or at - before > GAP_HOURS:
            out.append(Sitting(row["day"], at))
        out[-1].rows.append(row)
        before = at
    return out


def _weekend(day: str) -> bool:
    return date.fromisoformat(day).weekday() >= 5


def usual(rows: list[dict], today: str, at: float) -> list[Usual]:
    """At most ``MOST`` usual meals for ``at`` (hours, ``clock.day_hours``) on
    ``today``, the best first. ``rows``: entries of the days before, each with
    ``day``, ``entry_id``, ``eaten_at``, ``base_id`` and ``group_id``; those of
    today and of longer than ``LOOK_BACK_DAYS`` ago are left out."""
    now = date.fromisoformat(today)
    first = (now - timedelta(days=LOOK_BACK_DAYS)).isoformat()
    still = (now - timedelta(days=STILL_DAYS)).isoformat()
    near = [s for s in sittings([r for r in rows if first <= r["day"] < today])
            if abs(s.start - at) <= NEAR_HOURS]
    weekend = _weekend(today)
    weight = {s.day: 1.0 if _weekend(s.day) == weekend else OTHER_KIND for s in near}
    enough = max(MIN_DAYS, MIN_SHARE * sum(weight.values()))

    sets = [(s, s.keys) for s in near]
    found = []
    # what two sittings have in common is the only way a set can come back
    for keys in {a & b for (_s, a), (_t, b) in combinations(sets, 2) if len(a & b) >= 2}:
        had = [s for s, theirs in sets if keys <= theirs]
        days = {s.day for s in had}
        worth = sum(weight[d] for d in days)
        if worth < enough or max(days) < still:
            continue
        found.append((worth * (len(keys) - 1), len(keys), max(days), sorted(keys),
                      keys, had, days))
    found.sort(key=lambda f: f[:4], reverse=True)

    out: list[Usual] = []
    for *_order, keys, had, days in found:
        if any(2 * len(keys & u.keys) >= min(len(keys), len(u.keys)) for u in out):
            continue                       # the same meal, a little different
        last = had[-1]
        out.append(Usual([r for r in last.rows if key_of(r) in keys], len(days),
                         len(weight), last.day))
        if len(out) == MOST:
            break
    return out


def to_offer(rows: list[dict], logged: list[dict], today: str, at: float) -> list[Usual]:
    """``usual``, against what is ``logged`` today already (planned entries
    too): nothing once ``LOGGED_ENOUGH`` foods are logged around now, and a meal
    without the food he had logged or planned of it."""
    planned = {key_of(r) for r in logged if r.get("planned")}
    eaten = {key_of(r) for r in logged if not r.get("planned") and r.get("eaten_at")
             and abs(clock.day_hours(r["eaten_at"]) - at) <= NEAR_HOURS}
    if len(eaten) >= LOGGED_ENOUGH:
        return []
    out = []
    for meal in usual(rows, today, at):
        left = [r for r in meal.rows if key_of(r) not in planned | eaten]
        if left:
            out.append(Usual(left, meal.days, meal.of_days, meal.last_day))
    return out
