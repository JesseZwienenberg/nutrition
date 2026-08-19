"""Day-planning engine: given the foods you already intend to eat today and
your nutrition goals, suggests one more food at a time to close the gap.

The core idea is a per-nutrient "penalty" — 0 anywhere inside the healthy
band (``healthy_low``..``healthy_high``, not just at the single ``ideal``
point), growing toward 1 at the unhealthy edge and beyond, direction-aware
(``min``/``max``/``target``, from each nutrient's own goal classification).
Summing the penalty across every *enabled* goal gives a single score for
"how far this day is from your goals" — lower is better.

Picking the next food is then a greedy search: for every candidate food,
try adding 1, 2, ... up to a few whole portions of it (never an arbitrary
gram amount — "eat one portion" is a realistic ask, "eat 83g" isn't) and
keep whichever amount minimizes the resulting total penalty, then suggest
whichever food's best amount improves the score the most. Nothing is
suggested once no candidate would meaningfully help, or the plan is already
good enough.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .nutrients import DISPLAY_NUTRIENTS, NUTRIENTS

_MAX_PORTIONS = 6         # never suggest more than this many portions at once
_STOP_IMPROVEMENT = 0.02  # stop once the best candidate barely moves the needle
_MIN_EXCESS_WEIGHT = 0.3  # how harshly exceeding a "min" goal's healthy band
                          # (e.g. protein, fiber) counts, relative to falling
                          # short of it — too much just isn't as risky as too
                          # little, so it costs less rather than nothing
_MAX_COMPUTE_ITEMS = 12   # never add more than this many foods in one
                          # "compute best planning" run
_MAX_PORTION_STEPS = 30   # safety cap on how many portion amounts get tried
                          # per food, so a tiny step size can't blow up the
                          # search
_BEAM_WIDTH = 20          # partial plans "compute best planning" keeps
                          # between rounds — wide enough to meaningfully beat
                          # plain greedy on a few dozen candidate foods,
                          # narrow enough to stay fast (see compute_best_plan)


def _penalty(value: float, goal: dict) -> float:
    """0 anywhere inside the healthy band (``healthy_low``..``healthy_high``
    — being close to ``ideal`` isn't required, just healthy), then 1 at the
    unhealthy edge on that side, growing unbounded past it so a wildly bad
    value still ranks worse than a mildly bad one.

    Direction-aware: a "max" goal (e.g. saturated fat, sugar) never
    penalizes going under — less of something harmful is always fine. A
    "min" goal (e.g. protein, fiber) penalizes falling short in full, but
    going over only at ``_MIN_EXCESS_WEIGHT`` — too much just isn't as
    risky as too little. A "target" goal penalizes either side in full."""
    hl, hh = goal["healthy_low"], goal["healthy_high"]
    ul, uh = goal["unhealthy_low"], goal["unhealthy_high"]
    direction = goal["direction"]

    if value < hl and direction != "max":
        return max(0.0, (hl - value) / max(hl - ul, 1e-6))
    if value > hh and direction != "min":
        return max(0.0, (value - hh) / max(uh - hh, 1e-6))
    if value > hh and direction == "min":
        over = max(0.0, (value - hh) / max(uh - hh, 1e-6))
        return over * _MIN_EXCESS_WEIGHT
    return 0.0


def nutrient_penalties(totals: dict[str, float],
                       goals: dict[str, dict]) -> list[tuple[str, float]]:
    """[(nutrient_key, penalty), ...] for every enabled, displayed goal,
    worst first — which nutrients are driving ``total_penalty``. Sodium is
    excluded (see DISPLAY_NUTRIENTS) for the same reason as below."""
    scored = [(n.key, _penalty(totals.get(n.key, 0.0), goals[n.key]))
             for n in DISPLAY_NUTRIENTS
             if goals.get(n.key) and goals[n.key]["enabled"]]
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored


def total_penalty(totals: dict[str, float], goals: dict[str, dict],
                  weights: dict[str, float] | None = None) -> float:
    """Summed penalty across every enabled, displayed goal — lower is
    better, 0 means every tracked nutrient is on the healthy side of its
    ideal. Sodium is excluded (see DISPLAY_NUTRIENTS) so it never factors
    into scoring or suggestion reasons even if an old goal for it is still
    enabled.

    ``weights``, if given, scales each nutrient's own penalty before summing
    — e.g. a saturated-fat weight of 2.0 makes a given deviation there cost
    twice as much toward the total as the same deviation elsewhere. A
    nutrient missing from ``weights`` defaults to 1.0 (unweighted)."""
    if weights is None:
        return sum(p for _, p in nutrient_penalties(totals, goals))
    return sum(p * weights.get(k, 1.0) for k, p in nutrient_penalties(totals, goals))


_GRADE_SCALE = 1.2  # score points lost per unit of weight-adjusted penalty —
                    # tuned so one nutrient sitting right at its unhealthy
                    # edge costs roughly 2-3 points depending on how heavily
                    # it's weighted (Nutrient.grade_weight), and a day where
                    # everything enabled is simultaneously at its edge floors
                    # out near 1
_GRADE_OFFENDER_MIN = 0.15  # a nutrient penalty below this is too small to
                            # single out as a reason
_GRADE_SOFT_FLOOR = 4.0  # at/above this, the raw score is used as-is; below
                         # it, the score is rescaled (see _soften_low_grade)
                         # so 1 becomes progressively harder to reach instead
                         # of a flat floor a bad-enough day just hits
_GRADE_TAIL_K = 0.2  # decay rate of that rescaling — higher flattens the
                     # tail (i.e. approaches 1) faster


def _soften_low_grade(raw: float) -> float:
    """Identity at/above ``_GRADE_SOFT_FLOOR``. Below it, an exponential
    decay from ``_GRADE_SOFT_FLOOR`` down toward (never quite reaching) 1,
    continuous with the identity branch at the boundary — so a moderately
    rough day still reads close to its old score, while only a genuinely
    extreme one approaches the floor, rather than any sufficiently bad day
    flatly hitting 1."""
    if raw >= _GRADE_SOFT_FLOOR:
        return raw
    span = _GRADE_SOFT_FLOOR - 1.0
    return 1.0 + span * math.exp(-_GRADE_TAIL_K * (_GRADE_SOFT_FLOOR - raw))


@dataclass
class DayGrade:
    score: float          # 1.0-10.0
    reasons: list[str]    # nutrient labels driving the grade down, worst
                          # first — empty if nothing stood out


def day_grade(totals: dict[str, float], goals: dict[str, dict]) -> DayGrade | None:
    """A single 1-10 grade for a day's totals, weighted by how much each
    nutrient actually matters for health rather than treating every goal
    miss the same — exceeding the saturated/trans fat threshold costs far
    more than falling short on fiber (see Nutrient.grade_weight). None if no
    goal is enabled, since there'd be nothing to grade against."""
    enabled = [n for n in DISPLAY_NUTRIENTS
              if goals.get(n.key) and goals[n.key]["enabled"]]
    if not enabled:
        return None
    weighted = 0.0
    offenders = []
    for n in enabled:
        p = _penalty(totals.get(n.key, 0.0), goals[n.key])
        weighted += p * n.grade_weight
        if p > _GRADE_OFFENDER_MIN:
            offenders.append((p * n.grade_weight, n.label))
    raw = min(10.0, 10.0 - weighted * _GRADE_SCALE)
    score = _soften_low_grade(raw)
    offenders.sort(key=lambda t: t[0], reverse=True)
    return DayGrade(round(score, 1), [label for _, label in offenders[:3]])


def plan_totals(items: list[tuple[dict, float]]) -> dict[str, float]:
    """Summed nutrients for a list of (food, grams) pairs."""
    totals = {n.key: 0.0 for n in NUTRIENTS}
    for food, grams in items:
        for n in NUTRIENTS:
            totals[n.key] += (food[n.key] or 0) * grams / 100.0
    return totals


def _totals_with(totals: dict[str, float], food: dict, grams: float) -> dict[str, float]:
    return {n.key: totals.get(n.key, 0.0) + (food[n.key] or 0) * grams / 100.0
           for n in NUTRIENTS}


def _best_portions(totals: dict, goals: dict, food: dict,
                   serving_grams: float) -> tuple[int, float]:
    """The whole number of portions (0.._MAX_PORTIONS) of ``food`` that
    minimizes total_penalty when added to ``totals``, and the penalty at
    that amount. 0 means no amount of this food would help at all."""
    best_k, best_p = 0, total_penalty(totals, goals)
    for k in range(1, _MAX_PORTIONS + 1):
        p = total_penalty(_totals_with(totals, food, serving_grams * k), goals)
        if p < best_p:
            best_p, best_k = p, k
    return best_k, best_p


@dataclass
class Suggestion:
    food: dict
    grams: float
    improvement: float
    reason: str


def _reason(totals: dict, food: dict, grams: float, goals: dict) -> str:
    """A short, human explanation naming the 1-2 goals this amount helps
    with the most."""
    gains = []
    for n in DISPLAY_NUTRIENTS:
        g = goals.get(n.key)
        if not g or not g["enabled"]:
            continue
        before = _penalty(totals.get(n.key, 0.0), g)
        after_value = totals.get(n.key, 0.0) + (food[n.key] or 0) * grams / 100.0
        after = _penalty(after_value, g)
        if before - after > 0.01:
            gains.append((before - after, n.label))
    gains.sort(key=lambda t: t[0], reverse=True)
    names = [label for _, label in gains[:2]]
    if not names:
        return "Fits your goals without pushing anything out of range."
    return f'Helps with {" and ".join(names).lower()}.'


def _calorie_budget_left(totals: dict[str, float], goals: dict[str, dict]) -> bool:
    """False once calories are already at/past the healthy ceiling — fixing
    a lagging nutrient (e.g. fiber) is never worth blowing through the day's
    calorie budget to get there."""
    g = goals.get("energy_kcal")
    if not g or not g["enabled"]:
        return True
    return totals.get("energy_kcal", 0.0) < g["healthy_high"]


def suggest(totals: dict[str, float], goals: dict[str, dict],
           candidates: list[dict]) -> Suggestion | None:
    """The single best next food to add from ``candidates``, or None if
    nothing available would meaningfully improve the plan (including: the
    day's calorie budget is already spent)."""
    if not _calorie_budget_left(totals, goals):
        return None
    base_penalty = total_penalty(totals, goals)
    best: Suggestion | None = None
    for food in candidates:
        serving = float(food.get("serving_grams") or 100)
        if serving <= 0:
            continue
        k, penalty = _best_portions(totals, goals, food, serving)
        if k < 1:
            continue
        grams = serving * k
        improvement = base_penalty - penalty
        if best is None or improvement > best.improvement:
            best = Suggestion(food=food, grams=grams, improvement=improvement,
                              reason=_reason(totals, food, grams, goals))
    if best and best.improvement > _STOP_IMPROVEMENT:
        return best
    return None


@dataclass
class PlannedItem:
    food: dict
    grams: float
    portions: float


def _portion_range(min_portions: float | None, max_portions: float | None,
                   step: float | None) -> list[float]:
    """Portion multiples to try for one food: ``min_portions`` to
    ``max_portions`` (inclusive) in increments of ``step`` when all three are
    given — e.g. (1, 3, 0.5) -> [1, 1.5, 2, 2.5, 3] — or every whole portion
    from 1 to ``_MAX_PORTIONS`` when the range is left unset (portion size is
    optional — a food's amount can be bounded only by a calorie limit
    instead). Empty if an explicit range/step is invalid, capped at
    ``_MAX_PORTION_STEPS`` values so a tiny step can't blow up the search."""
    if min_portions is None or max_portions is None or step is None:
        return list(range(1, _MAX_PORTIONS + 1))
    if step <= 0 or min_portions <= 0 or max_portions < min_portions:
        return []
    n_steps = min(int((max_portions - min_portions) / step + 1e-9),
                  _MAX_PORTION_STEPS)
    return [round(min_portions + i * step, 4) for i in range(n_steps + 1)]


@dataclass
class _BeamState:
    totals: dict[str, float]
    items: list[PlannedItem]
    used_ids: frozenset
    kcal_left: float
    penalty: float


def compute_best_plan(totals: dict[str, float], goals: dict[str, dict],
                      candidates: list[dict],
                      min_portions: float | None, max_portions: float | None,
                      step: float | None, max_kcal: float | None = None,
                      weights: dict[str, float] | None = None
                      ) -> list[PlannedItem]:
    """Beam search over combinations of foods from ``candidates`` (each
    picked at most once) added to ``totals``, scored by ``total_penalty``
    (scaled by ``weights``, if given — see its own docstring).

    Plain greedy — repeatedly taking whichever single (food, portion)
    addition helps most right now — can lock in an early choice that blocks
    a better combination discovered only a few foods later, and with a few
    dozen candidates there's room for that to matter. This keeps the
    ``_BEAM_WIDTH`` best partial plans after each round instead of just one:
    every survivor is extended by every still-allowed (food, portion)
    addition (not already in that plan, and — with ``max_kcal`` set — still
    within what's left of the calorie budget), *and* kept unchanged as one
    of its own candidates, so a plan with nothing left worth adding just
    carries forward rather than being forced to add something anyway. Once
    two plans reach the exact same foods at the exact same amounts (however
    they got there), only the best copy is kept. The single best-scoring
    survivor across every round (not just the last) is returned.

    Each food's portion amount is drawn from ``min_portions``/
    ``max_portions``/``step`` (see ``_portion_range`` — all three are
    optional, and independent of ``max_kcal``). ``max_kcal``, if given, is a
    running budget for the *added* calories across the whole call — a
    portion is only considered if it fits what's left of that budget, so a
    food that's individually within ``max_portions`` can still be
    capped below it once calories run out (e.g. max_kcal=1000 with 400 kcal/
    portion allows at most 2.5 portions of it, never 3, whatever
    max_portions says). Stops after ``_MAX_COMPUTE_ITEMS`` rounds regardless
    (each round adds at most one food per surviving plan)."""
    portion_values = _portion_range(min_portions, max_portions, step)
    if not portion_values:
        return []

    start = _BeamState(dict(totals), [], frozenset(),
                       math.inf if max_kcal is None else max_kcal,
                       total_penalty(totals, goals, weights))
    beam = [start]
    best = start

    for _ in range(_MAX_COMPUTE_ITEMS):
        expanded = list(beam)  # a plan with nothing worth adding survives as-is
        changed = False
        for state in beam:
            if (not _calorie_budget_left(state.totals, goals)
                    or state.kcal_left <= 0):
                continue
            for food in candidates:
                fid = food["id"]
                if fid in state.used_ids:
                    continue
                serving = float(food.get("serving_grams") or 100)
                if serving <= 0:
                    continue
                kcal_per_gram = (food.get("energy_kcal") or 0) / 100.0
                for portions in portion_values:
                    grams = serving * portions
                    kcal = kcal_per_gram * grams
                    if kcal > state.kcal_left + 1e-6:
                        continue
                    new_totals = _totals_with(state.totals, food, grams)
                    new_penalty = total_penalty(new_totals, goals, weights)
                    if state.penalty - new_penalty <= _STOP_IMPROVEMENT:
                        continue
                    expanded.append(_BeamState(
                        new_totals,
                        state.items + [PlannedItem(food=food, grams=grams,
                                                   portions=portions)],
                        state.used_ids | {fid}, state.kcal_left - kcal,
                        new_penalty))
                    changed = True

        # The same foods-and-amounts reached via a different addition order
        # are the same plan — keep one.
        seen: dict[frozenset, _BeamState] = {}
        for s in expanded:
            key = frozenset((it.food["id"], it.portions) for it in s.items)
            if key not in seen or s.penalty < seen[key].penalty:
                seen[key] = s
        beam = sorted(seen.values(), key=lambda s: s.penalty)[:_BEAM_WIDTH]

        if beam[0].penalty < best.penalty:
            best = beam[0]
        if not changed:
            break

    return best.items
