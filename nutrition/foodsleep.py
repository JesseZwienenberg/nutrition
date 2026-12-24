"""Food against sleep, both ways, from his own days. Pure: no database, no UI.

**A late dinner and the night.** For every night: how long before he fell
asleep he last ate, and how much he ate in the last ``LATE_HOURS`` before
that. The nights after a last bite within ``LATE_HOURS`` of falling asleep
are set against the nights after an earlier one, on the night's own numbers
(``NIGHT_MEASURES``), and the same numbers get a slope: per hour between the
last bite and sleep, and per 100 kcal eaten late.

**A short night and the next day's food.** The days after a night under
``SHORT_HOURS`` against the days after a longer one, on what he ate that day
(``DAY_MEASURES``), with a slope per hour of sleep.

What is left out, and why:

- An entry without a time is never given one, and a day marked "not fully
  logged" is not used: the last bite may be the one that was not logged.
- A night after an evening with a drink: alcohol moves the night by itself
  (alcoholcurve.py), and a drink is often the last thing logged.
- Today, for the next day's food: it is not over.

``eaten_at`` is when he *starts* eating (his decision, 23 December 2026), so
the real gap between the end of a meal and sleep is a little shorter than the
number here; for entries before that date it is not known which it was.

One person, few days: nothing is said under ``experiments.MIN_DAYS`` on each
side, a difference is only called one when its 95% interval leaves zero out,
and a link is not a cause (a late dinner is often a late evening too).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from . import clock
from .alcoholcurve import SOBER_BELOW, real, slope
from .nightafter import Compared, amount, compare

LATE_HOURS = 2.0           # a last bite this close to falling asleep is "late"
SHORT_HOURS = 6.5          # a night under this is "short"
MAX_GAP_HOURS = 14.0       # a longer gap is a day he logged no evening of
NIGHT_MEASURES = [("sleep_s", "Sleep", ""), ("score", "Sleep score", ""),
                  ("avg_hr", "Heart rate in the night", "bpm"),
                  ("hrv", "Overnight HRV", "ms"),
                  ("resting_hr", "Resting heart rate", "bpm")]
DAY_MEASURES = [("energy_kcal", "Calories", "kcal"), ("carbs_g", "Carbs", "g"),
                ("sugar_g", "Sugar", "g"), ("fat_g", "Fat", "g")]


@dataclass
class Slope:
    key: str
    label: str
    unit: str
    points: int
    per: tuple[float, float, float] | None      # change per step, 95% interval

    @property
    def clear(self) -> bool:
        return real(self.per)


def _moment(text: str | None) -> datetime | None:
    try:
        return datetime.strptime((text or "")[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def eaten_moment(day: str, eaten_at: str) -> datetime:
    """When an entry was eaten on the calendar: ``eaten_at`` on its day, and
    on the next morning for a time before the "day ends at" hour."""
    return (datetime.combine(date.fromisoformat(day), datetime.min.time())
            + timedelta(hours=clock.day_hours(eaten_at)))


def evenings(nights: list[dict], entries: list[dict],
             glasses: dict[str, float]) -> list[dict]:
    """Each night with the evening before it: the night's row plus
    ``gap_h`` (hours from the last bite to falling asleep) and ``late_kcal``
    (eaten in the last ``LATE_HOURS`` before that). Only nights with a sleep
    start, a timed bite on the day before that is not after it and no longer
    than ``MAX_GAP_HOURS`` before, and no drink that evening."""
    by_day: dict[str, list[dict]] = {}
    for entry in entries:
        by_day.setdefault(entry["day"], []).append(entry)
    out = []
    for night in nights:
        asleep = _moment(night.get("start_local"))
        evening = (date.fromisoformat(night["day"]) - timedelta(days=1)).isoformat()
        if asleep is None or glasses.get(evening, 0.0) >= SOBER_BELOW:
            continue
        bites = [(eaten_moment(e["day"], e["eaten_at"]), e.get("energy_kcal") or 0.0)
                 for e in by_day.get(evening, [])]
        bites = [(when, kcal) for when, kcal in bites if when <= asleep]
        if not bites:
            continue
        gap = (asleep - max(when for when, _ in bites)).total_seconds() / 3600
        if gap > MAX_GAP_HOURS:
            continue
        late = sum(kcal for when, kcal in bites
                   if (asleep - when).total_seconds() / 3600 <= LATE_HOURS)
        out.append({**night, "gap_h": gap, "late_kcal": late})
    return out


def late_dinners(rows: list[dict]) -> dict:
    """``evenings`` rows as findings: ``late`` and ``early`` (how many
    nights), ``compared`` (late against early per night measure),
    ``per_hour`` (a slope per hour between the last bite and sleep: positive
    means the number is higher the earlier he stopped eating) and
    ``per_100_kcal`` (per 100 kcal eaten in the last ``LATE_HOURS``)."""
    late = [r for r in rows if r["gap_h"] < LATE_HOURS]
    early = [r for r in rows if r["gap_h"] >= LATE_HOURS]
    return {"late": len(late), "early": len(early),
            "compared": compare(late, early, NIGHT_MEASURES),
            "per_hour": _slopes(rows, "gap_h", NIGHT_MEASURES),
            "per_100_kcal": _slopes(rows, "late_kcal", NIGHT_MEASURES, step=100.0)}


def _slopes(rows: list[dict], x: str, measures: list[tuple[str, str, str]],
            step: float = 1.0) -> list[Slope]:
    out = []
    for key, label, unit in measures:
        points = [(r[x] / step, float(r[key])) for r in rows
                  if r.get(x) is not None and r.get(key) is not None]
        if points:
            out.append(Slope(key, label, unit, len(points), slope(points)))
    return out


def days_after(nights: list[dict], totals: dict[str, dict], today: str) -> list[dict]:
    """Each night with what he ate on the day he woke up: the day's totals
    plus ``sleep_h``. Only fully logged days (``totals`` has no others)
    before ``today``, and nights with a sleep time."""
    return [{**totals[n["day"]], "sleep_h": n["sleep_s"] / 3600}
            for n in nights
            if n.get("sleep_s") and n["day"] in totals and n["day"] < today]


def short_nights(rows: list[dict]) -> dict:
    """``days_after`` rows as findings: ``short`` and ``longer`` (how many
    days), ``compared`` (the days after a short night against the others)
    and ``per_hour`` (a slope per hour of sleep)."""
    short = [r for r in rows if r["sleep_h"] < SHORT_HOURS]
    longer = [r for r in rows if r["sleep_h"] >= SHORT_HOURS]
    return {"short": len(short), "longer": len(longer),
            "compared": compare(short, longer, DAY_MEASURES),
            "per_hour": _slopes(rows, "sleep_h", DAY_MEASURES)}


def _signed(key: str, value: float) -> str:
    if key == "sleep_s":
        return amount(key, value, True)
    sign = "+" if value > 0 else "−" if value < 0 else ""
    return f"{sign}{abs(value):.1f}"


def slope_text(s: Slope, per_what: str) -> str:
    """ "Per hour: −1.2 ms (−3.0 to +0.5): too small to tell." or "" when
    there are too few points for a slope."""
    if s.per is None:
        return ""
    unit = f" {s.unit}" if s.unit else ""
    b, low, high = s.per
    text = (f"{per_what}: {_signed(s.key, b)}{unit} "
            f"({_signed(s.key, low)} to {_signed(s.key, high)})")
    return text + ("." if s.clear else ": too small to tell.")


__all__ = ["Compared", "Slope", "evenings", "late_dinners", "days_after",
           "short_nights", "slope_text"]
