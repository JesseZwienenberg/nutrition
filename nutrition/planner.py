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

_MAX_PORTIONS = 6         # "Compute best planning": most portions of one food it tries
# The single "next food" suggestion stays near what a person would actually
# eat in one go. With 6 it suggested four dinners at once (1,740 g of one meal)
# to close a calorie gap. Set it back to _MAX_PORTIONS for the old behaviour.
_MAX_SUGGESTED_PORTIONS = 2
_STOP_IMPROVEMENT = 0.02  # stop once the best candidate barely moves the needle
_MAX_COMPUTE_ITEMS = 12   # never add more than this many foods in one
                          # "compute best planning" run
_MAX_PORTION_STEPS = 30   # safety cap on how many portion amounts get tried
                          # per food, so a tiny step size can't blow up the
                          # search
_BEAM_WIDTH = 20          # partial plans "compute best planning" keeps
                          # between rounds — wide enough to meaningfully beat
                          # plain greedy on a few dozen candidate foods,
                          # narrow enough to stay fast (see compute_best_plan)


def _penalty(value: float, goal: dict, low_weight: float = 1.0,
            high_weight: float = 1.0) -> float:
    """0 anywhere inside the healthy band (``healthy_low``..``healthy_high``
    — being close to ``ideal`` isn't required, just healthy), then 1 at the
    unhealthy edge on that side, growing unbounded past it so a wildly bad
    value still ranks worse than a mildly bad one — then scaled by
    ``low_weight`` (below ``healthy_low``) or ``high_weight`` (above
    ``healthy_high``), whichever side was missed.

    A goal with no meaningful "too little" side (e.g. saturated fat) is
    simply given low_weight=0 so that side never costs anything; one with
    no meaningful "too much" side works the same way in reverse. See
    Nutrient.low_weight/high_weight for the per-nutrient defaults."""
    hl, hh = goal["healthy_low"], goal["healthy_high"]
    ul, uh = goal["unhealthy_low"], goal["unhealthy_high"]

    if value < hl:
        return max(0.0, (hl - value) / max(hl - ul, 1e-6)) * low_weight
    if value > hh:
        return max(0.0, (value - hh) / max(uh - hh, 1e-6)) * high_weight
    return 0.0


def nutrient_penalties(totals: dict[str, float], goals: dict[str, dict],
                       weights: dict[str, tuple[float, float]] | None = None
                       ) -> list[tuple[str, float]]:
    """[(nutrient_key, penalty), ...] for every enabled, displayed goal,
    worst first — which nutrients are driving ``total_penalty``. Each
    nutrient is scaled by its own (low_weight, high_weight) by default (see
    Nutrient), so e.g. a given excess of saturated fat already costs more
    than the same excess of carbs with no extra configuration needed.
    ``weights``, if given, overrides specific nutrients' (low, high) pairs —
    used by the planner's "Custom nutrient weights" UI, including its "equal
    weight" preset, which passes (1.0, 1.0) for every nutrient to flatten
    this default risk-weighting entirely. Sodium is excluded (see
    DISPLAY_NUTRIENTS) for the same reason as below."""
    scored = []
    for n in DISPLAY_NUTRIENTS:
        g = goals.get(n.key)
        if not g or not g["enabled"]:
            continue
        low_w, high_w = ((weights or {}).get(n.key)
                         or (n.low_weight, n.high_weight))
        scored.append((n.key, _penalty(totals.get(n.key, 0.0), g, low_w, high_w)))
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored


def total_penalty(totals: dict[str, float], goals: dict[str, dict],
                  weights: dict[str, tuple[float, float]] | None = None
                  ) -> float:
    """Summed penalty across every enabled, displayed goal — lower is
    better, 0 means every tracked nutrient is on the healthy side of its
    band. Sodium is excluded (see DISPLAY_NUTRIENTS) so it never factors
    into scoring or suggestion reasons even if an old goal for it is still
    enabled. ``weights`` is passed straight through to
    ``nutrient_penalties`` — see its own docstring."""
    return sum(p for _, p in nutrient_penalties(totals, goals, weights))


_GRADE_SCALE = 1.2  # score points lost per unit of weight-adjusted penalty —
                    # tuned so one nutrient sitting right at its unhealthy
                    # edge costs roughly 2-3 points depending on how heavily
                    # it's weighted (Nutrient.low_weight/high_weight), and a
                    # day where everything enabled is simultaneously at its
                    # edge floors out near 1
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
    miss the same — exceeding the saturated fat threshold costs far more
    than falling short on fiber (see Nutrient.low_weight/high_weight).
    None if no goal is enabled, since there'd be nothing to grade against."""
    enabled = [n for n in DISPLAY_NUTRIENTS
              if goals.get(n.key) and goals[n.key]["enabled"]]
    if not enabled:
        return None
    weighted = 0.0
    offenders = []
    for n in enabled:
        p = _penalty(totals.get(n.key, 0.0), goals[n.key],
                    n.low_weight, n.high_weight)
        weighted += p
        if p > _GRADE_OFFENDER_MIN:
            offenders.append((p, n.label))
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
    """The whole number of portions (0.._MAX_SUGGESTED_PORTIONS) of ``food``
    that minimizes total_penalty when added to ``totals``, and the penalty at
    that amount. 0 means no amount of this food would help at all."""
    best_k, best_p = 0, total_penalty(totals, goals)
    for k in range(1, _MAX_SUGGESTED_PORTIONS + 1):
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
        before = _penalty(totals.get(n.key, 0.0), g, n.low_weight, n.high_weight)
        after_value = totals.get(n.key, 0.0) + (food[n.key] or 0) * grams / 100.0
        after = _penalty(after_value, g, n.low_weight, n.high_weight)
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
    penalty: float


def compute_best_plan(totals: dict[str, float], goals: dict[str, dict],
                      candidates: list[dict],
                      min_portions: float | None, max_portions: float | None,
                      step: float | None,
                      max_kcal_per_food: float | None = None,
                      weights: dict[str, tuple[float, float]] | None = None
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
    addition (not already in that plan), *and* kept unchanged as one of its
    own candidates, so a plan with nothing left worth adding just carries
    forward rather than being forced to add something anyway. Once two
    plans reach the exact same foods at the exact same amounts (however
    they got there), only the best copy is kept. The single best-scoring
    survivor across every round (not just the last) is returned.

    Each food's portion amount is drawn from ``min_portions``/
    ``max_portions``/``step`` (see ``_portion_range`` — all three are
    optional, and independent of ``max_kcal_per_food``). ``max_kcal_per_food``,
    if given, caps how many calories any *single* food's chosen amount may
    contribute — each food is checked against this limit on its own, not
    against a shared running total, so several different foods can each
    contribute up to that much (e.g. max_kcal_per_food=1000 with 400 kcal/
    portion allows at most 2.5 portions of that one food, never 3, whatever
    max_portions says — but doesn't stop a second, different food from also
    contributing up to 1000 kcal). Stops after ``_MAX_COMPUTE_ITEMS`` rounds
    regardless (each round adds at most one food per surviving plan)."""
    portion_values = _portion_range(min_portions, max_portions, step)
    if not portion_values:
        return []
    kcal_cap = math.inf if max_kcal_per_food is None else max_kcal_per_food

    start = _BeamState(dict(totals), [], frozenset(),
                       total_penalty(totals, goals, weights))
    beam = [start]
    best = start

    for _ in range(_MAX_COMPUTE_ITEMS):
        expanded = list(beam)  # a plan with nothing worth adding survives as-is
        changed = False
        for state in beam:
            if not _calorie_budget_left(state.totals, goals):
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
                    if kcal_per_gram * grams > kcal_cap + 1e-6:
                        continue
                    new_totals = _totals_with(state.totals, food, grams)
                    new_penalty = total_penalty(new_totals, goals, weights)
                    if state.penalty - new_penalty <= _STOP_IMPROVEMENT:
                        continue
                    expanded.append(_BeamState(
                        new_totals,
                        state.items + [PlannedItem(food=food, grams=grams,
                                                   portions=portions)],
                        state.used_ids | {fid}, new_penalty))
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
