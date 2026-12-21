"""How much alcohol is still in his blood, in promille, from the drinks he
logged with a time, what he ate around them, and his own body. Pure maths:
no database and no UI.

This is built to be as close to the truth as the log allows, not to be on
the safe side: it is for looking back at a night, never for deciding
anything. Where the plain Widmark formula is deliberately cautious, this
model is not, so its numbers come out **below** a Widmark worst case.

The model
---------
One body compartment, with a stomach in front of it and a liver on its way
out. Per minute:

1. **Stomach.** A drink waits there and leaves at a first-order rate
   ``ka``. What he ate sits there as calories and drains at
   ``STOMACH_KCAL_PER_H``; the fuller the stomach, the slower ``ka``
   (``KA_FASTED`` empty, towards ``KA_FED`` full). Food is the single
   biggest thing that shapes a blood-alcohol curve.
2. **Liver.** What leaves the stomach goes to the liver with the portal
   blood, so the liver sees more than the rest of the body does:
   ``C_in = C + flux / LIVER_FLOW``. A well-stirred liver with
   Michaelis-Menten kinetics (``Km``, ``Vmax``) then takes out
   ``LIVER_FLOW x (C_in - C_out)``. First-pass metabolism is not a
   correction bolted on here: it falls out of this. Slow absorption (a
   drink with dinner) means a small flux the liver can take a big share
   of, and the model gives about 40-50% of one beer eaten with a meal,
   against a few per cent for the same beer on an empty stomach, which is
   what the drinking experiments found.
3. **The rest of the body.** What the liver lets through is spread over
   ``r x weight`` litres, ``r`` being Widmark's factor from his own total
   body water (Watson), not a population 0.68.

Where the numbers come from
---------------------------
- Watson's total-body-water equations (Watson, Watson & Batt, *Am J Clin
  Nutr* 33:27-39, 1980), and ``r = TBW / (BLOOD_WATER x weight)``, blood
  being 80% water by weight. Total body water beats a fixed distribution
  volume in forensic practice.
- ``BETA`` (the saturation elimination rate) 0.15 g/L/h, the usual figure
  for a man who drinks socially. Across people it runs from about 0.10 to
  0.25 g/L/h, which is where ``BETA_LOW`` / ``BETA_HIGH`` and so the band
  around the curve come from. A heavy drinker's liver is faster; his own
  rate has never been measured, so the band is honest and the middle line
  is not a promise.
- ``KA_FASTED`` / ``KA_FED`` and ``FED_VMAX_FACTOR`` from population
  pharmacokinetics of ethanol fed and fasted (two-compartment models with
  first-order absorption and Michaelis-Menten elimination).
- ``KM`` 0.05 g/L, in the middle of the published 0.03-0.1 g/L. It only
  matters for the last half hour, where the curve bends away from a
  straight line.

Promille
--------
Dutch law measures milligrams of alcohol per millilitre of blood, so a
promille here is **grams per litre of blood** (0.5 permil = 0.5 g/L).
``per_mille_by_mass`` gives the other reading, grams per kilogram of
blood, which is about 5% lower (blood weighs ``BLOOD_DENSITY`` kg/L).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

from . import clock

# --- the person ---------------------------------------------------------------
BLOOD_WATER = 0.80           # water in whole blood, by weight
BLOOD_DENSITY = 1.055        # kg per litre of blood
MIN_HEIGHT_CM, MAX_HEIGHT_CM = 120.0, 230.0
MIN_AGE, MAX_AGE = 16, 100
SEXES = ("male", "female")

# --- the model ----------------------------------------------------------------
BETA = 0.15                  # g/L/h removed once the liver is saturated
BETA_LOW, BETA_HIGH = 0.10, 0.25          # the band: across people
TBW_SPREAD = 0.08            # Watson's own scatter, as a share of TBW
KM = 0.05                    # g/L, Michaelis-Menten
KA_FASTED, KA_FED = 4.0, 1.2              # per hour, stomach empty / full
STOMACH_KCAL_PER_H = 120.0   # about 2 kcal a minute leaves the stomach
STOMACH_HALF_KCAL = 150.0    # calories still in it where ka is halfway
FED_VMAX_FACTOR = 1.39       # food speeds the liver up too
LIVER_FLOW = 81.0            # litres of blood through the liver per hour
REFERENCE_BAC = 0.8          # g/L: where beta is calibrated (see _vmax)
STEP_MINUTES = 1.0
CLEAR_BELOW = 0.005          # g/L: "back to nothing". The tail never reaches
                             # zero (below Km it is first-order), so this is
                             # the point where it is under what the app can
                             # show: every level is written with two decimals,
                             # and 0.004 of a promille is 0.00. At 0.02 the
                             # card said "back to nothing" for a moment the
                             # chart labelled 0.02 permil (Jesse, 21 December).
NEW_NIGHT_BELOW = 0.02       # g/L: and below this he counts as having nothing
                             # left in him, so the next drink starts a night of
                             # its own (``_stretches``). Deliberately not the
                             # same number: a tenth of a glass still in the
                             # blood is nothing to read off a chart, but it is
                             # not a fresh start either.
NIGHT_FROM = 6.0             # a day whose drinking stops before this hour was
                             # the small hours of the night before, not a night
ENDS_BELOW = 0.001           # g/L: and below this, stop running the model
                             # (under CLEAR_BELOW, with room for the half hour
                             # of chart that AFTER_CLEAR keeps past it)
AFTER_CLEAR = 0.5            # hours of chart to keep past "back to nothing"
BEFORE_FIRST = 0.25          # and to keep before the night's first drink
SOBER_BELOW_G = 0.5          # grams of alcohol in a day that are no drink
DRIVING_LIMIT = 0.5          # g/L, the Dutch limit, drawn as a line


def total_body_water(weight_kg: float, height_cm: float, age: float,
                     sex: str = "male") -> float:
    """Litres of water in a body that size (Watson 1980)."""
    if sex == "female":
        return -2.097 + 0.1069 * height_cm + 0.2466 * weight_kg
    return (2.447 - 0.09516 * age + 0.1074 * height_cm + 0.3362 * weight_kg)


def widmark_r(weight_kg: float, height_cm: float, age: float,
              sex: str = "male") -> float:
    """His own distribution factor: the litres alcohol spreads through per
    kilogram of him. About 0.72 for a 29-year-old man of 1.80 m and 80 kg,
    where the textbook figure for "a man" is 0.68."""
    return total_body_water(weight_kg, height_cm, age, sex) / (
        BLOOD_WATER * weight_kg)


def age_on(birth_date: str, day: str) -> float:
    """His age in years on ``day``, both ISO dates."""
    born, then = date.fromisoformat(birth_date), date.fromisoformat(day)
    return (then - born).days / 365.2425


def per_mille_by_mass(g_per_l: float) -> float:
    """The same blood level read as grams per kilogram of blood."""
    return g_per_l / BLOOD_DENSITY


# --- what goes in ---------------------------------------------------------------
@dataclass
class Drink:
    hours: float                  # when, in hours from the start of the day
    alcohol_g: float
    name: str = ""
    on_day: bool = True           # logged on the day itself, not a neighbour's


@dataclass
class Meal:
    hours: float
    kcal: float


@dataclass
class Body:
    weight_kg: float
    height_cm: float
    age: float
    sex: str = "male"

    @property
    def r(self) -> float:
        return widmark_r(self.weight_kg, self.height_cm, self.age, self.sex)

    def volume(self, r: float | None = None) -> float:
        """Litres the alcohol is spread through."""
        return (self.r if r is None else r) * self.weight_kg


# --- what comes out -------------------------------------------------------------
@dataclass
class Curve:
    """One night, modelled. Every level is in g/L (= promille); every hour is
    hours from the start of the day the curve was asked for, so 25.5 is
    01:30 the next morning."""
    hours: list[float] = field(default_factory=list)
    level: list[float] = field(default_factory=list)
    low: list[float] = field(default_factory=list)
    high: list[float] = field(default_factory=list)
    drinks: list[Drink] = field(default_factory=list)
    alcohol_g: float = 0.0            # what went in, with a time
    untimed_g: float = 0.0            # logged that day without a time
    untimed_count: int = 0
    r: float = 0.0
    weight_kg: float = 0.0
    began: float = 0.0                # the night's first drink
    until: float = math.inf           # and where the next night starts
    peak: float = 0.0
    peak_at: float | None = None
    clears_at: float | None = None        # middle line back under CLEAR_BELOW
    clears_at_high: float | None = None   # the slowest of the band
    now: float | None = None
    now_low: float | None = None
    now_high: float | None = None
    now_at: float | None = None

    @property
    def any_drinks(self) -> bool:
        return bool(self.drinks)


def _ka(load_kcal: float) -> float:
    """How fast the stomach hands alcohol on, with that many calories still
    in it: ``KA_FASTED`` when empty, towards ``KA_FED`` when full."""
    share = STOMACH_HALF_KCAL / (STOMACH_HALF_KCAL + max(load_kcal, 0.0))
    return KA_FED + (KA_FASTED - KA_FED) * share


def _vmax_factor(load_kcal: float) -> float:
    """Food speeds the liver up by up to ``FED_VMAX_FACTOR``."""
    full = max(load_kcal, 0.0) / (STOMACH_HALF_KCAL + max(load_kcal, 0.0))
    return 1.0 + (FED_VMAX_FACTOR - 1.0) * full


def _vmax(beta: float, volume: float) -> float:
    """The liver's own ceiling, in grams an hour, that makes the whole body
    lose ``beta`` grams per litre per hour.

    ``beta`` is measured on the blood of a whole person, while ``Vmax``
    belongs to a liver that only ever sees what its own blood brings it, and
    that is less than the blood it came from (``_liver_out``). Setting
    ``Vmax = beta x volume`` would therefore make the body a tenth slower
    than every measurement of it. So it is solved the other way round: at
    ``REFERENCE_BAC`` (around where the elimination studies measured) the
    body must lose exactly ``beta`` per hour, and ``Vmax`` follows."""
    wanted = beta * volume                       # grams an hour, at the reference
    c_out = REFERENCE_BAC - wanted / LIVER_FLOW
    if c_out <= 0:                               # a liver that would have to take
        return wanted * 10                       # everything: no sane calibration
    return wanted * (KM + c_out) / c_out


def _liver_out(c_in: float, vmax_g: float) -> float:
    """What comes out of a well-stirred liver taking blood in at ``c_in``
    (g/L) and able to remove at most ``vmax_g`` grams an hour: the root of
    ``LIVER_FLOW (c_in - c_out) = vmax_g c_out / (Km + c_out)``."""
    if c_in <= 0:
        return 0.0
    b = vmax_g + LIVER_FLOW * KM - LIVER_FLOW * c_in
    root = math.sqrt(b * b + 4.0 * LIVER_FLOW * LIVER_FLOW * c_in * KM)
    return max(0.0, (-b + root) / (2.0 * LIVER_FLOW))


def run(drinks: list[Drink], meals: list[Meal], body: Body, *,
        beta: float = BETA, r: float | None = None,
        from_hours: float | None = None, until_hours: float | None = None,
        step_minutes: float = STEP_MINUTES) -> tuple[list[float], list[float]]:
    """The blood level minute by minute: ``(hours, g_per_l)``.

    Runs from the first drink (or ``from_hours``) until the blood is empty
    again, or ``until_hours`` if that comes first."""
    if not drinks:
        return [], []
    order = sorted(drinks, key=lambda d: d.hours)
    food = sorted(meals, key=lambda m: m.hours)
    volume = body.volume(r)
    vmax_g = _vmax(beta, volume)
    step = step_minutes / 60.0
    start = order[0].hours if from_hours is None else min(
        from_hours, order[0].hours)
    # Below Km the tail is first-order, so it approaches zero without ever
    # arriving: the run stops when what is left could not be drawn
    # (``ENDS_BELOW``). ``hard_stop`` is only a guard against an absurd
    # amount, generous enough never to cut a real night short.
    hard_stop = order[-1].hours + 6.0 + sum(d.alcohol_g for d in order) / max(
        vmax_g, 1e-6) * 3.0
    last = hard_stop if until_hours is None else min(until_hours, hard_stop)

    hours: list[float] = []
    level: list[float] = []
    gut = stomach = amount = 0.0
    next_drink = next_meal = 0
    t = start
    while t <= last + 1e-9:
        while next_drink < len(order) and order[next_drink].hours <= t + 1e-9:
            gut += max(order[next_drink].alcohol_g, 0.0)
            next_drink += 1
        while next_meal < len(food) and food[next_meal].hours <= t + 1e-9:
            stomach += max(food[next_meal].kcal, 0.0)
            next_meal += 1
        hours.append(t)
        level.append(amount / volume if volume > 0 else 0.0)
        if (next_drink >= len(order) and gut <= 1e-9 and t > start
                and amount / volume < ENDS_BELOW):
            break
        # the stomach drains, which is what sets the absorption rate
        absorbed = min(gut, _ka(stomach) * gut * step)
        gut -= absorbed
        stomach = max(0.0, stomach - STOMACH_KCAL_PER_H * step)
        # the liver sees the portal flux on top of the blood coming back
        flux = absorbed / step if step > 0 else 0.0
        c_in = amount / volume + flux / LIVER_FLOW
        c_out = _liver_out(c_in, vmax_g * _vmax_factor(stomach))
        removed = min(amount + absorbed,
                      max(0.0, LIVER_FLOW * (c_in - c_out)) * step)
        amount = max(0.0, amount + absorbed - removed)
        t += step
    return hours, level


def _at(hours: list[float], level: list[float], when: float) -> float | None:
    """The level at ``when``, between the two samples around it. None before
    the curve starts; 0 after it ends."""
    if not hours or when < hours[0] - 1e-9:
        return None
    if when >= hours[-1]:
        return 0.0                 # the run only ends once there is nothing
    for i in range(1, len(hours)):
        if hours[i] >= when:
            span = hours[i] - hours[i - 1]
            share = (when - hours[i - 1]) / span if span else 0.0
            return level[i - 1] + share * (level[i] - level[i - 1])
    return 0.0


def _clears(hours: list[float], level: list[float], after: float,
            began: float = -math.inf, until: float = math.inf) -> float | None:
    """When the blood comes back under ``CLEAR_BELOW`` for good within the
    night ``began``..``until``, or None while it never does. That is where it
    is too little to show rather than truly none: see ``CLEAR_BELOW``.

    Counted from that night's own peak, never from the last drink: for
    the hour before the first glass has worked through, the level is
    under that mark on the way up, which is not the same thing at all.
    And never from the peak of the whole run, which can belong to the
    night before: on 16 December that put "back to nothing" at 22:30,
    three quarters of an hour *before* the peak it reported, and cut the
    chart off while the line was still climbing (Jesse, 20 December).
    """
    window = [(t, v) for t, v in zip(hours, level) if began - 1e-9 <= t < until]
    if not window:
        return None
    top = max(range(len(window)), key=lambda i: window[i][1])
    for t, value in window[top:]:
        if t >= after and value < CLEAR_BELOW:
            return t
    return None


def _sample(hours: list[float], level: list[float],
            every_minutes: float) -> tuple[list[float], list[float]]:
    """The minute-by-minute run thinned down for a chart, on times that are
    whole multiples of ``every_minutes`` past midnight.

    Taking every nth step instead would put the points wherever the
    first drink happened to fall, and the axis then reads 22:18, 22:28,
    22:38 (Jesse, 20 December). On the clock's own grid every half hour
    is a point, so the axis can label the round ones and nothing else.
    """
    if not hours:
        return [], []
    step = every_minutes / 60.0
    first = math.ceil((hours[0] - 1e-9) / step) * step
    out: list[float] = []
    t = first
    while t <= hours[-1] + 1e-9:
        out.append(round(t, 6))
        t = first + len(out) * step          # from `first`, so no drift adds up
    if len(out) < 2:
        return list(hours), list(level)      # too short for a grid: as it is
    return out, [_at(hours, level, t) or 0.0 for t in out]


TICK_MINUTES = (30, 60, 90, 120, 180, 240, 360, 720)
MOST_TICKS = 7               # a phone is about seven "22:30"s wide


def tick_minutes(span_hours: float) -> int:
    """How often to label the hours of a chart that long: the shortest step
    in ``TICK_MINUTES`` that fits in ``MOST_TICKS`` labels.

    Every one of them is a whole number of half hours and divides a day,
    so the labels stay on the clock across midnight.
    """
    minutes = max(span_hours, 0.0) * 60
    for step in TICK_MINUTES:
        if minutes / step <= MOST_TICKS:
            return step
    return TICK_MINUTES[-1]


def midnight_in(hours: list[float]) -> float | None:
    """The midnight a chart runs through, as hours from the start of the
    day it is about (0 or 24), or None when it holds none. A night is
    never long enough to hold two.
    """
    if not hours:
        return None
    for crossing in (0.0, 24.0):
        if hours[0] < crossing <= hours[-1]:
            return crossing
    return None


def curve(drinks: list[Drink], meals: list[Meal], body: Body, *,
          now_hours: float | None = None, untimed_g: float = 0.0,
          untimed_count: int = 0, every_minutes: float = 5.0) -> Curve:
    """One night with its band. ``now_hours`` is the time of day it is now,
    when the night is today's, so the curve can say where he is on it."""
    r = body.r
    every = sorted(drinks, key=lambda d: d.hours)
    out = Curve(drinks=every, untimed_g=untimed_g, untimed_count=untimed_count,
                r=r, weight_kg=body.weight_kg)
    if not drinks:
        return out
    hours, level = run(drinks, meals, body)
    # which of them are this night's: the evening before is simulated so that
    # a drink at 23:30 carries over, but an afternoon that had worn off long
    # before is another night (``_night_from``)
    began, until = the_night(hours, level, every)
    out.drinks = [d for d in every if began - 1e-9 <= d.hours < until]
    out.alcohol_g = sum(d.alcohol_g for d in out.drinks)
    out.began, out.until = began, until
    # the band: the slowest liver in the smallest body is the highest curve.
    # Each run ends when its own blood is empty, so each keeps its own hours.
    high_hours, high = run(drinks, meals, body, beta=BETA_LOW,
                           r=r * (1 - TBW_SPREAD))
    low_hours, low = run(drinks, meals, body, beta=BETA_HIGH,
                         r=r * (1 + TBW_SPREAD))
    out.hours, out.level = _sample(hours, level, every_minutes)
    # the middle line is itself one of the runs the band stands for, so the
    # band is never drawn narrower than it
    out.low = [min(_at(low_hours, low, t) or 0.0, value)
               for t, value in zip(out.hours, out.level)]
    out.high = [max(_at(high_hours, high, t) or 0.0, value)
                for t, value in zip(out.hours, out.level)]
    # the peak of this night, not of anything the days around it held
    night = [i for i, t in enumerate(hours)
             if began - 1e-9 <= t < until] or [0]
    top = max(night, key=lambda i: level[i])
    out.peak, out.peak_at = level[top], hours[top]
    last_drink = out.drinks[-1].hours
    out.clears_at = _clears(hours, level, last_drink, began, until)
    out.clears_at_high = _clears(high_hours, high, last_drink, began, until)
    if now_hours is not None:
        out.now_at = now_hours
        out.now = _at(hours, level, now_hours)
        out.now_low = _at(low_hours, low, now_hours)
        out.now_high = _at(high_hours, high, now_hours)
    _trim(out, hours[-1], began, until)
    return out


def _stretches(hours: list[float], level: list[float],
               drinks: list[Drink]) -> list[tuple[float, float]]:
    """Each stretch of drinking as (its first drink, the next stretch's
    first drink), the last one open-ended.

    A drink taken while the blood was already clear starts a new stretch.
    """
    firsts = []
    for i, drink in enumerate(drinks):
        before = _at(hours, level, drink.hours - 1.0 / 60)
        if i == 0 or (before is not None and before < NEW_NIGHT_BELOW):
            firsts.append(drink.hours)
    return [(first, firsts[i + 1] if i + 1 < len(firsts) else math.inf)
            for i, first in enumerate(firsts)]


def the_night(hours: list[float], level: list[float],
              drinks: list[Drink]) -> tuple[float, float]:
    """The stretch of drinking the day's own drinks belong to: from its
    first drink until the next stretch's (``inf`` when there is none).

    The day before and after are both simulated, because a night that
    starts at 23:30 and goes on past midnight is one night and has to be
    whole. What is shown is the stretch the day's *last* drink is part
    of: on a day that opens with the small hours of the night before and
    has an evening of its own, the evening is the night, and the small
    hours belong to the day before, where they are shown (Jesse,
    20 December: one chart held both, nineteen empty hours apart, and
    added their alcohol together).
    """
    stretches = _stretches(hours, level, drinks)
    own = [d.hours for d in drinks if d.on_day]
    last = own[-1] if own else drinks[-1].hours
    for first, until in stretches:
        if first - 1e-9 <= last < until:
            return first, until
    return stretches[-1]


def _trim(out: Curve, ends: float, began: float, until: float) -> None:
    """Cut the drawn curve a little after the blood is back to nothing.

    The model runs on down to a level too small to see (``ENDS_BELOW``),
    which would otherwise be two flat hours of chart at the end of every
    night. What the curve says about the night (the peak, when it cleared,
    where he is now) is worked out first, on the whole run, so trimming it
    costs nothing.
    """
    stop = min(ends, until - 1e-9)       # never into the next night
    end = stop if out.clears_at is None else min(out.clears_at + AFTER_CLEAR, stop)
    if out.now_at is not None and out.now_at < until:
        end = max(end, min(out.now_at, stop))
    first = began - BEFORE_FIRST
    keep = [i for i, t in enumerate(out.hours) if first - 1e-9 <= t <= end + 1e-9]
    if len(keep) < 2:
        return
    out.hours = [out.hours[i] for i in keep]
    out.level = [out.level[i] for i in keep]
    out.low = [out.low[i] for i in keep]
    out.high = [out.high[i] for i in keep]


def body_from(height_cm: float | None, birth_date: str | None, sex: str,
              weight_kg: float | None, day: str) -> Body | None:
    """Him on ``day``, or None when one of the four is missing. Weight comes
    from the weigh-ins, the other three from Settings; without any one of
    them there is no honest estimate to show, because body water needs all
    of them."""
    if height_cm is None or not birth_date or not weight_kg:
        return None
    return Body(weight_kg=weight_kg, height_cm=height_cm,
                age=age_on(birth_date, day),
                sex=sex if sex in SEXES else "male")


# --- from the log ---------------------------------------------------------------
def weight_on(trend: list[dict], day: str) -> float | None:
    """His weight on ``day`` from ``body.trend`` rows (``day``,
    ``trend_kg``): the last trend point on or before it, else the first
    after it. None without any weigh-in. The smoothed trend, not one
    morning's reading: a kilogram of water should not move a promille."""
    if not trend:
        return None
    before = [row for row in trend if row["day"] <= day]
    return (before[-1] if before else trend[0])["trend_kg"]


def from_entries(entries: list[dict], day: str,
                 previous_day: str | None = None,
                 next_day: str | None = None) -> tuple[
                     list[Drink], list[Meal], float, int]:
    """Pick the drinks and the food out of log rows (``entries_for_range``
    over ``previous_day``..``next_day``) around the night of ``day``:
    ``(drinks, meals, untimed alcohol in grams, how many such entries)``.

    Hours are counted from the start of ``day``, so the evening before is
    negative and the small hours after it go past 24. Both neighbours are
    taken because a night does not stop at midnight: it has to be whole
    at either end before ``the_night`` can pick out the one to show.

    An entry without a time cannot be placed on the curve at all and is
    never given one (see ``log_entries.eaten_at``): the day's own are
    counted separately so the page can say what it is leaving out. A
    neighbour's are not his day's business and are left alone.
    """
    drinks: list[Drink] = []
    meals: list[Meal] = []
    untimed_g = 0.0
    untimed = 0
    for row in entries:
        if row["day"] not in (day, previous_day, next_day):
            continue
        alcohol = row.get("alcohol_g") or 0.0
        if not row.get("eaten_at"):
            if alcohol > 0 and row["day"] == day:
                untimed_g += alcohol
                untimed += 1
            continue
        hours = clock.day_hours(row["eaten_at"])
        if row["day"] == previous_day:
            hours -= 24.0
        elif row["day"] == next_day:
            hours += 24.0
        if alcohol > 0:
            drinks.append(Drink(hours, alcohol, row.get("name") or "",
                                row["day"] == day))
        kcal = row.get("energy_kcal") or 0.0
        if kcal > 0:
            meals.append(Meal(hours, kcal))
    return drinks, meals, untimed_g, untimed


def clock_label(hours: float) -> str:
    """Hours from the start of a day as a clock time: 25.5 is "01:30"."""
    total = int(round(hours * 60))
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"
