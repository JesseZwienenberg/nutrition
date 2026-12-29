"""The night after a sport: sleep, Garmin's sleep score, overnight HRV and
resting heart rate after a day with a sport, against the nights after a day
without one; and after training that ended close to bed against earlier in
the day. Pure: no database, no UI.

A night belongs to the day before it: the watch files a night under the day
he wakes up, so the workouts of day D go with the night filed under D + 1.

What is compared with what:

- **A sport** (padel too: Jesse wants to see what padel does to him, 21
  December): the nights after a day with that sport against the nights after
  a rest day. A rest day has no workout that counts as training (walks and
  "other" do not, ``daytypes.NOT_TRAINING``); a day with only such a workout
  is in neither group.
- **Late against early**: nights after training whose last session ended
  less than ``LATE_HOURS`` before he fell asleep, against nights after
  training that ended earlier. Four hours is where Leota et al. (Nature
  Communications 2025, doi 10.1038/s41467-025-58271-x) stopped seeing a link
  between evening exercise and sleep.

Left out everywhere: a night after an evening with a drink (alcohol moves
these numbers by itself, see alcoholcurve.py) and days before the first
workout the watch recorded (a day without one is not known to be a rest day
then).

One person, few nights: a difference is only called one when its 95% interval
leaves zero out, and nothing is said before ``experiments.MIN_DAYS`` nights on
each side. A link in his own nights, not proof: a day with sport differs from
a rest day in more than the sport.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .activities import first_day
from .alcoholcurve import SOBER_BELOW, real
from .daytypes import NOT_TRAINING
from .experiments import MIN_DAYS, welch

LATE_HOURS = 4.0
ONE_DECIMAL = {"rating"}          # measures written with a decimal (1 to 5)
# (key of a night, label, unit)
MEASURES = [("sleep_s", "Sleep", ""), ("score", "Sleep score", ""),
            ("hrv", "Overnight HRV", "ms"), ("resting_hr", "Resting heart rate", "bpm")]


@dataclass
class Compared:
    key: str
    label: str
    unit: str
    after: int                 # nights in the group that have the measure
    against: int               # nights it is compared with
    mean_after: float | None
    mean_against: float | None
    difference: tuple[float, float, float] | None     # after minus against, 95%

    @property
    def enough(self) -> bool:
        return self.difference is not None

    @property
    def clear(self) -> bool:
        return real(self.difference)


def _moment(text: str | None) -> datetime | None:
    try:
        return datetime.strptime((text or "")[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def is_training(workout: dict) -> bool:
    return (workout.get("type_key") or "other") not in NOT_TRAINING


def ended(workout: dict) -> datetime | None:
    """When a workout ended on his clock: its start plus the time that went
    by (``elapsed_s``, pauses included), else its timer."""
    start = _moment(workout.get("start_local"))
    seconds = workout.get("elapsed_s") or workout.get("duration_s")
    return start + timedelta(seconds=seconds) if start and seconds else None


def hours_before_bed(night: dict, workouts: list[dict]) -> float | None:
    """Hours between the end of the day's last training and falling asleep;
    None when either moment is not known or the session ended after that."""
    asleep = _moment(night.get("start_local"))
    ends = [e for e in (ended(w) for w in workouts) if e is not None]
    if asleep is None or not ends:
        return None
    gap = (asleep - max(ends)).total_seconds() / 3600
    return gap if gap >= 0 else None


def split(nights: list[dict], workouts: list[dict],
          glasses: dict[str, float]) -> dict:
    """The nights in groups: ``rest`` (after a day without training),
    ``sports`` (type -> nights after a day with that sport; a day with two
    sports is in both), ``late`` and ``early`` (by ``hours_before_bed``), and
    ``with_a_drink``: how many nights were left out for the evening's drink.
    ``nights``: ``db.nights()``; ``workouts``: every whole workout, because the
    first says where the rest days begin; ``glasses``: standard glasses per
    logged day."""
    by_day: dict[str, list[dict]] = {}
    for workout in workouts:
        by_day.setdefault(workout["day"], []).append(workout)
    out = {"rest": [], "sports": {}, "late": [], "early": [], "with_a_drink": 0}
    first = first_day(workouts)
    for night in nights if first else []:
        evening = (date.fromisoformat(night["day"]) - timedelta(days=1)).isoformat()
        if evening < first:
            continue
        if glasses.get(evening, 0.0) >= SOBER_BELOW:
            out["with_a_drink"] += 1
            continue
        day = by_day.get(evening, [])
        training = [w for w in day if is_training(w)]
        if not day:
            out["rest"].append(night)
        for sport in {w.get("type_key") or "other" for w in training}:
            out["sports"].setdefault(sport, []).append(night)
        gap = hours_before_bed(night, training)
        if gap is not None:
            out["late" if gap < LATE_HOURS else "early"].append(night)
    return out


def compare(after: list[dict], against: list[dict],
            measures: list[tuple[str, str, str]] | None = None) -> list[Compared]:
    """Each measure of the nights ``after`` against the nights ``against``;
    a measure neither side has a night of is left out. ``measures``: other
    (key, label, unit) to compare rows on, for the analyses that compare days
    (foodsleep.py, afterhard.py)."""
    out = []
    for key, label, unit in measures or MEASURES:
        a = [float(n[key]) for n in after if n.get(key) is not None]
        b = [float(n[key]) for n in against if n.get(key) is not None]
        if not a and not b:
            continue
        out.append(Compared(key, label, unit, len(a), len(b),
                            statistics.fmean(a) if a else None,
                            statistics.fmean(b) if b else None, welch(b, a)))
    return out


def amount(key: str, value: float, signed: bool = False) -> str:
    """A measure's number as text: sleep as hours and minutes, the rest as is."""
    sign = ("+" if value > 0 else "−" if value < 0 else "") if signed else ""
    if key == "sleep_s":
        minutes = int(round(abs(value) / 60))
        text = f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d}"
        return sign + text
    if key in ONE_DECIMAL:
        return sign + (f"{abs(value):.1f}" if signed else f"{value:.1f}")
    return sign + (f"{abs(value):,.0f}" if signed else f"{value:,.0f}")


def verdict(c: Compared, after_what: str, against_what: str,
            of: str = "night") -> str:
    """One measure in a sentence: too early, no clear difference, or the
    difference with its interval. ``after_what``: "after padel";
    ``against_what``: "after a rest day"; ``of``: what is counted ("day")."""
    if not c.enough:
        count = lambda n: f"{n} {of}" + ("" if n == 1 else "s")       # noqa: E731
        return (f"Too early to tell: {count(c.after)} {after_what} and "
                f"{count(c.against)} {against_what} so far, and it takes at "
                f"least {MIN_DAYS} of each.")
    diff, low, high = c.difference
    unit = f" {c.unit}" if c.unit else ""
    span = f"{amount(c.key, low, True)} to {amount(c.key, high, True)}{unit}"
    if not c.clear:
        return (f"No clear difference: {amount(c.key, diff, True)}{unit} on average "
                f"(95% interval {span}).")
    word = ("longer" if diff > 0 else "shorter") if c.key == "sleep_s" else (
        "higher" if diff > 0 else "lower")
    return (f"{amount(c.key, abs(diff))}{unit} {word} {after_what} than "
            f"{against_what} (95% interval {span}).")
