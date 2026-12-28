"""Buffs and debuffs: what of last night is with him today (a short night, a
late last bite, …), for the small labels under Home's stamina bar, and what each
usually does to him, from his own days. Pure: no database, no UI.

Each effect splits his nights in two and sets the days after them against each
other: Garmin's Body Battery at its highest that day (what the night filled it up
to), and a few numbers of the night or the day. The comparison is
``nightafter.compare``'s, so the same rules hold: nothing is said under
``experiments.MIN_DAYS`` on each side, and a difference is only one when its 95%
interval leaves zero out.

Whether an effect counts as a buff or a debuff is not decided here by what is
said to be healthy: ``Effect.direction`` is up or down only when his own stamina
after it is clearly higher or lower, with ``MIN_FOR_ARROW`` days on each side.
Until then it is neither.

A night belongs to the day he woke up; the evening is the day before. Left out of
the comparisons: today (its numbers are not in yet) and, except for the drinks
themselves, nights after a drink (alcohol moves these numbers by itself).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from . import stamina
from .alcoholcurve import SOBER_BELOW
from .foodsleep import LATE_HOURS as LATE_BITE_HOURS
from .foodsleep import SHORT_HOURS, evenings
from .nightafter import LATE_HOURS as LATE_TRAINING_HOURS
from .nightafter import Compared, amount, compare, hours_before_bed, is_training

LOOK_BACK_DAYS = 180
GOOD_SCORE = 80            # Garmin calls a sleep score from 80 on "good"
MIN_FOR_ARROW = 5          # days a side, as for a link on the Pattern card
STAMINA = ("top", "Highest stamina that day", "")
SCORE = ("score", "Sleep score", "")
HRV = ("hrv", "Overnight HRV", "ms")
KCAL = ("energy_kcal", "Calories eaten that day", "kcal")


@dataclass
class Effect:
    key: str
    label: str
    now: str                    # what it was last night: "5 h 52 of sleep"
    after: str                  # "after a short night"
    against: str                # "after a longer one"
    compared: list[Compared] = field(default_factory=list)

    @property
    def direction(self) -> int:
        """1 when his stamina is clearly higher after it, -1 when clearly
        lower, 0 when that is not known or makes no clear difference."""
        for c in self.compared:
            if (c.key == STAMINA[0] and c.clear
                    and min(c.after, c.against) >= MIN_FOR_ARROW):
                return 1 if c.difference[0] > 0 else -1
        return 0


def _rows(nights: list[dict], battery: list[dict], entries: list[dict],
          workouts: list[dict], glasses: dict[str, float], totals: dict[str, dict],
          since: str) -> list[dict]:
    """Each night with what came before it (``glasses``, ``gap_h`` from the last
    bite, ``train_h`` from the last training; None when not known) and the day
    after (``top``, ``energy_kcal``)."""
    top = {r["day"]: stamina.level(r["bb_max"]) for r in battery}
    gaps = {n["day"]: n["gap_h"] for n in evenings(nights, entries, glasses)}
    trained: dict[str, list[dict]] = {}
    for workout in workouts:
        if workout["day"] >= since and is_training(workout):
            trained.setdefault(workout["day"], []).append(workout)
    out = []
    for night in nights:
        evening = (date.fromisoformat(night["day"]) - timedelta(days=1)).isoformat()
        out.append({**night, "top": top.get(night["day"]),
                    "energy_kcal": (totals.get(night["day"]) or {}).get("energy_kcal"),
                    "glasses": glasses.get(evening), "gap_h": gaps.get(night["day"]),
                    "train_h": hours_before_bed(night, trained.get(evening, []))})
    return out


def _hours(hours: float) -> str:
    return amount("sleep_s", hours * 3600)


# key, label, the number it goes by, whether that number has the effect, what it was
# last night, after / against in words, what is compared, whether it leaves out
# nights after a drink
_EFFECTS = [
    ("short", "Short night", "sleep_s", lambda v: v < SHORT_HOURS * 3600,
     lambda v: f"{amount('sleep_s', v)} of sleep.",
     "after a short night", "after a longer one", [STAMINA, KCAL], True),
    ("good", "Good night", "score", lambda v: v >= GOOD_SCORE,
     lambda v: f"A sleep score of {v:.0f}.",
     "after a good night", "after another night", [STAMINA, KCAL], True),
    ("bite", "Late last bite", "gap_h", lambda v: v < LATE_BITE_HOURS,
     lambda v: f"You last ate {_hours(v)} before you fell asleep.",
     "after a late last bite", "after an earlier one", [STAMINA, SCORE, HRV], True),
    ("training", "Late training", "train_h", lambda v: v < LATE_TRAINING_HOURS,
     lambda v: f"Your training ended {_hours(v)} before you fell asleep.",
     "after late training", "after earlier training", [STAMINA, SCORE, HRV], True),
    ("drinks", "Drinks", "glasses", lambda v: v >= SOBER_BELOW,
     lambda v: f"{v:.1f} standard glasses last night.".replace(".0 ", " "),
     "after drinks", "after an evening without", [STAMINA, SCORE, HRV], False),
]


def active(today: str, nights: list[dict], battery: list[dict], entries: list[dict],
           workouts: list[dict], glasses: dict[str, float], totals: dict[str, dict],
           since: str = "") -> list[Effect]:
    """What of last night is with him ``today``. Nothing without last night's
    record. ``nights``: ``db.nights()``; ``battery``: ``db.battery_days``;
    ``entries``: ``db.timed_entries``; ``glasses``: standard glasses per logged
    day; ``totals``: fully logged days only; ``since``: "Count activities from"."""
    rows = _rows(nights, battery, entries, workouts, glasses, totals, since)
    last = next((r for r in rows if r["day"] == today), None)
    if last is None:
        return []
    before = [r for r in rows if r["day"] < today]
    out = []
    for key, label, by, has, now, after, against, measures, sober in _EFFECTS:
        if last[by] is None or not has(last[by]):
            continue
        if key == "good" and any(e.key == "short" for e in out):
            continue                       # one word for the night is enough
        known = [r for r in before if r[by] is not None
                 and not (sober and (r["glasses"] or 0) >= SOBER_BELOW)]
        out.append(Effect(key, label, now(last[by]), after, against,
                          compare([r for r in known if has(r[by])],
                                  [r for r in known if not has(r[by])], measures)))
    return out
