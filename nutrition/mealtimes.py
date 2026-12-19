"""When you eat: the time of day of what was logged. Pure.

Entries carry ``eaten_at`` ("HH:MM", local) when the time is known: what was
logged on the day itself. Everything here works on the entries that have one
and says how much of the intake that covers, so a half-timed history is
visible as such instead of looking like a habit.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from . import clock as day_clock

# Parts of the day, by the hour they start at. "Late" runs past midnight.
PARTS = [("Morning", 5.0), ("Midday", 11.0), ("Afternoon", 15.0),
         ("Evening", 17.5), ("Late", 21.0)]
MIN_DAYS = 5              # fewer days with times than this: say nothing yet


def hours(eaten_at: str) -> float:
    """"17:30" -> 17.5."""
    hour, minute = eaten_at.split(":")[:2]
    return int(hour) + int(minute) / 60


def clock(value: float) -> str:
    """17.5 -> "17:30"."""
    total = int(round(value * 60)) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def part(eaten_at: str) -> str:
    """The part of the day a time falls in."""
    at = hours(eaten_at)
    name = PARTS[-1][0]                     # before the first start: still "Late"
    for label, start in PARTS:
        if at >= start:
            name = label
    return name


def in_order(entries: list[dict]) -> list[dict]:
    """A day's entries in the order they were eaten, as Today lists them: by
    ``eaten_at``, with a time after midnight but before the day's end after
    the evening (``clock.day_hours``). Entries with the same time keep the
    order they came in; those without a time come last, in that order too."""
    timed = [e for e in entries if e.get("eaten_at")]
    untimed = [e for e in entries if not e.get("eaten_at")]
    return sorted(timed, key=lambda e: day_clock.day_hours(e["eaten_at"])) + untimed


@dataclass
class Summary:
    days: int = 0                           # days with at least one timed entry
    coverage: float = 0.0                   # share of those days' amount that has a time
    by_hour: list[float] = field(default_factory=lambda: [0.0] * 24)   # per day
    by_part: dict[str, float] = field(default_factory=dict)            # per day
    first: str | None = None                # median time of the first entry
    last: str | None = None                 # median time of the last entry
    window_hours: float | None = None       # median span from first to last

    @property
    def enough(self) -> bool:
        return self.days >= MIN_DAYS


def summarize(entries: list[dict], key: str = "energy_kcal") -> Summary:
    """``entries``: rows with ``day``, ``eaten_at`` (or None) and the amount
    under ``key``. Averages are per day that has at least one timed entry.
    A time after midnight on a day that ends later (``clock.day_hours``)
    comes after that day's evening, so it is the day's last, not its first."""
    timed: dict[str, list[tuple[float, float]]] = {}
    totals: dict[str, float] = {}
    for e in entries:
        amount = e.get(key) or 0.0
        totals[e["day"]] = totals.get(e["day"], 0.0) + amount
        if e.get("eaten_at"):
            timed.setdefault(e["day"], []).append(
                (day_clock.day_hours(e["eaten_at"]), amount))
    out = Summary(days=len(timed), by_part={name: 0.0 for name, _ in PARTS})
    if not timed:
        return out
    covered = sum(a for rows in timed.values() for _, a in rows)
    whole = sum(totals[d] for d in timed)
    out.coverage = covered / whole if whole else 0.0
    firsts, lasts, spans = [], [], []
    for rows in timed.values():
        for at, amount in rows:
            out.by_hour[int(at) % 24] += amount / out.days
            out.by_part[part(clock(at))] += amount / out.days
        times = [at for at, _ in rows]
        firsts.append(min(times))
        lasts.append(max(times))
        spans.append(max(times) - min(times))
    out.first = clock(statistics.median(firsts))
    out.last = clock(statistics.median(lasts))
    out.window_hours = statistics.median(spans)
    return out
