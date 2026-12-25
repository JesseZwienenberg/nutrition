"""Scale jumps explained: why the scale says something else than yesterday.
Pure: no database, no UI.

Body fat moves slowly: a kilogram is about ``body.KCAL_PER_KG`` kcal, so one
day can add or take a few hundred grams at the very most. The rest of a jump
is water (salt holds it, every gram of stored carbohydrate holds about three
of water, alcohol drives it out, hard training holds it in sore muscle) and
what is still in the gut. This module shows that with his own numbers, two
ways:

- ``latest``: the last weigh-in against the one before it. How much of the
  change his food and his estimated energy use can account for as body mass
  (arithmetic on an estimate, and said to be one), and what was different
  about the day before, against his own usual.
- ``factors``: over all his weigh-ins, the mornings after a day high in
  something against the mornings after a day low in it, on how far the scale
  was off his trend (``surprises``), with a 95% interval.

How far off the trend: a weigh-in minus the trend line as it stood *before*
that weigh-in (``body.trend``). A weight that is steadily falling sits a
little under a trailing average all the time; that is the same on both sides
of a comparison, so it drops out of ``factors``. ``latest`` uses the plain
change between two weigh-ins instead.

Assumed: he weighs in the morning, before eating, so the food of the day
before lies between two weigh-ins. Only fully logged days count. Salt, carbs
and calories go together (a big day is high in all three), so their
differences overlap and must not be added up. Links in one person's days,
not causes.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date, timedelta

from . import body
from .alcoholcurve import SOBER_BELOW, real
from .experiments import MIN_DAYS, welch
from .nutrients import STANDARD_GLASS_G

MAX_GAP_DAYS = 7           # a weigh-in after a longer gap has no trend to be off
MIN_MORNINGS = 9           # mornings before thirds of them mean anything
USUAL_DAYS = 56            # "your usual" is the eight weeks before the day
MIN_USUAL = 10             # days needed for a usual
# What a day is high or low in: (key of a day's totals, label, unit).
EATEN = [("salt_g", "Salt", "g"), ("carbs_g", "Carbs", "g"),
         ("energy_kcal", "Calories", "kcal"), ("fiber_g", "Fiber", "g")]


@dataclass
class Factor:
    key: str
    label: str
    high: str                  # what the first group is: "9 g or more"
    low: str
    after_high: int            # mornings in each group
    after_low: int
    mean_high: float | None    # kg off the trend
    mean_low: float | None
    difference: tuple[float, float, float] | None   # high minus low, 95%

    @property
    def enough(self) -> bool:
        return self.difference is not None

    @property
    def clear(self) -> bool:
        return real(self.difference)


def _before(day: str, days: int = 1) -> str:
    return (date.fromisoformat(day) - timedelta(days=days)).isoformat()


def surprises(weights: list[dict]) -> list[dict]:
    """Per weigh-in after the first: ``day``, ``weight_kg``, ``previous_day``
    and ``change_kg`` (against the weigh-in before it), ``gap_days``, and
    ``off_kg``: the weigh-in minus the trend as it stood before it. A
    weigh-in more than ``MAX_GAP_DAYS`` after the one before is left out."""
    trend = body.trend(weights)
    out = []
    for i in range(1, len(weights)):
        w, earlier = weights[i], weights[i - 1]
        gap = (date.fromisoformat(w["day"]) - date.fromisoformat(earlier["day"])).days
        if gap > MAX_GAP_DAYS:
            continue
        out.append({"day": w["day"], "weight_kg": w["weight_kg"],
                    "previous_day": earlier["day"], "gap_days": gap,
                    "change_kg": w["weight_kg"] - earlier["weight_kg"],
                    "off_kg": w["weight_kg"] - trend[i - 1]["trend_kg"]})
    return out


def mornings(weights: list[dict], totals: dict[str, dict],
             kinds: dict[str, str] | None = None) -> list[dict]:
    """Each weigh-in with the day before it: ``off_kg`` plus that day's
    totals (only when it is fully logged: ``totals`` has no other days),
    ``glasses`` and ``kind`` ("training" / "rest" from the watch, else None)."""
    out = []
    for s in surprises(weights):
        yesterday = _before(s["day"])
        if yesterday not in totals:
            continue
        eaten = totals[yesterday]
        out.append({**eaten, "day": s["day"], "off_kg": s["off_kg"],
                    "glasses": (eaten.get("alcohol_g") or 0.0) / STANDARD_GLASS_G,
                    "kind": (kinds or {}).get(yesterday)})
    return out


def _thirds(values: list[float]) -> tuple[float, float]:
    """(the highest value of the bottom third, the lowest of the top third)."""
    ordered = sorted(values)
    n = len(ordered)
    return ordered[max(0, math.ceil(n / 3) - 1)], ordered[min(n - 1, (2 * n) // 3)]


def _amount(value: float, unit: str) -> str:
    return f"{value:,.0f} {unit}" if unit != "g" or value >= 20 else f"{value:.1f} g"


def _factor(key: str, label: str, high_text: str, low_text: str,
            high: list[dict], low: list[dict]) -> Factor:
    a = [r["off_kg"] for r in high]
    b = [r["off_kg"] for r in low]
    return Factor(key, label, high_text, low_text, len(a), len(b),
                  statistics.fmean(a) if a else None,
                  statistics.fmean(b) if b else None, welch(b, a))


def factors(rows: list[dict]) -> list[Factor]:
    """``mornings`` rows as findings. For salt, carbs, calories and fiber:
    the mornings after his top third of days against those after his bottom
    third (his own thirds, so no outside rule of what "a lot" is; nothing
    under ``MIN_MORNINGS`` mornings). For alcohol: after a drink against
    after none. For training (with a watch): after a training day against
    after a rest day. A factor with nobody on one side is left out."""
    out = []
    if len(rows) >= MIN_MORNINGS:
        for key, label, unit in EATEN:
            have = [r for r in rows if r.get(key) is not None]
            if len(have) < MIN_MORNINGS:
                continue
            values = [r[key] for r in have]
            bottom, top = _thirds(values)
            if top <= bottom:
                continue
            out.append(_factor(key, label, f"{_amount(top, unit)} or more",
                               f"{_amount(bottom, unit)} or less",
                               [r for r in have if r[key] >= top],
                               [r for r in have if r[key] <= bottom]))
    drank = [r for r in rows if r["glasses"] >= SOBER_BELOW]
    sober = [r for r in rows if r["glasses"] < SOBER_BELOW]
    if drank and sober:
        out.append(_factor("alcohol", "Alcohol", "a drink", "none", drank, sober))
    trained = [r for r in rows if r.get("kind") == "training"]
    rested = [r for r in rows if r.get("kind") == "rest"]
    if trained and rested:
        out.append(_factor("training", "Training", "a training day", "a rest day",
                           trained, rested))
    return out


def kg(value: float, signed: bool = True) -> str:
    """ "+0.42 kg" / "−0.10 kg"."""
    sign = ("+" if value > 0 else "−" if value < 0 else "±") if signed else ""
    return f"{sign}{abs(value):.2f} kg"


def verdict(f: Factor) -> str:
    """A factor in a sentence: too early, no clear difference, or how much
    heavier or lighter the morning after."""
    if not f.enough:
        return (f"Too early to tell: {f.after_high} morning"
                f"{'' if f.after_high == 1 else 's'} after {f.high} and "
                f"{f.after_low} after {f.low}, and it takes at least {MIN_DAYS} of each.")
    diff, low, high = f.difference
    span = f"95% interval {kg(low)} to {kg(high)}"
    if not f.clear:
        return f"No clear difference: {kg(diff)} on average ({span})."
    return (f"{kg(abs(diff), signed=False)} {'heavier' if diff > 0 else 'lighter'} "
            f"the morning after ({span}).")


def usual(totals: dict[str, dict], key: str, day: str) -> tuple[float, float] | None:
    """The middle half (first and third quartile) of ``key`` over the fully
    logged days of the ``USUAL_DAYS`` before ``day``; None under
    ``MIN_USUAL`` days."""
    start = _before(day, USUAL_DAYS)
    values = sorted(t[key] for d, t in totals.items()
                    if start <= d < day and t.get(key) is not None)
    if len(values) < MIN_USUAL:
        return None
    quarters = statistics.quantiles(values, n=4)
    return quarters[0], quarters[2]


def latest(weights: list[dict], totals: dict[str, dict],
           estimate: dict | None = None, kinds: dict[str, str] | None = None,
           workouts: dict[str, list[str]] | None = None) -> dict | None:
    """The last weigh-in against the one before it, or None without two
    within ``MAX_GAP_DAYS``:

    ``day``, ``previous_day``, ``gap_days``, ``weight_kg``, ``change_kg``;
    ``body_mass``: what his food and energy use account for as body mass over
    the days between, ``{"kg", "low", "high", "eaten", "used"}`` from
    ``estimate`` (``body.energy_estimate``), or None when that estimate is
    not there or a day between is not fully logged; ``rest_kg``: the change
    minus that (water and what is in the gut); and ``the_day_before``: per
    thing its value, his usual range and "higher" / "lower" / "as usual"
    (None without a usual), plus alcohol and training when there was any.
    ``the_day_before`` is None when that day is not fully logged."""
    found = surprises(weights)
    if not found or found[-1]["day"] != weights[-1]["day"]:
        return None
    s = found[-1]
    out = {k: s[k] for k in ("day", "previous_day", "gap_days", "weight_kg", "change_kg")}
    between = [(date.fromisoformat(s["previous_day"]) + timedelta(days=i)).isoformat()
               for i in range(s["gap_days"])]
    out["body_mass"] = None
    out["rest_kg"] = None
    if estimate and estimate.get("ok") and all(d in totals for d in between):
        eaten = sum(totals[d]["energy_kcal"] or 0.0 for d in between)

        def mass(used_a_day: float) -> float:
            return (eaten - used_a_day * len(between)) / body.KCAL_PER_KG

        middle = mass(estimate["expenditure"])
        out["body_mass"] = {"kg": middle, "low": mass(estimate["high"]),
                            "high": mass(estimate["low"]), "eaten": eaten,
                            "used": estimate["expenditure"] * len(between)}
        out["rest_kg"] = s["change_kg"] - middle
    yesterday = _before(s["day"])
    out["the_day_before"] = None
    if yesterday in totals:
        eaten = totals[yesterday]
        rows = []
        for key, label, unit in EATEN:
            if eaten.get(key) is None:
                continue
            span = usual(totals, key, yesterday)
            rows.append({"key": key, "label": label, "unit": unit, "value": eaten[key],
                         "usual": span,
                         "against": None if span is None else
                         "higher" if eaten[key] > span[1] else
                         "lower" if eaten[key] < span[0] else "as usual"})
        glasses = (eaten.get("alcohol_g") or 0.0) / STANDARD_GLASS_G
        out["the_day_before"] = {
            "day": yesterday, "eaten": rows,
            "glasses": glasses if glasses >= SOBER_BELOW else 0.0,
            "kind": (kinds or {}).get(yesterday),
            "sports": (workouts or {}).get(yesterday, [])}
    return out
