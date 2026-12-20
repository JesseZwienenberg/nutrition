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
from dataclasses import dataclass, field

from .nutrients import (DISPLAY_NUTRIENTS, NUTRIENTS, REFERENCE_KCAL, THRESHOLDS,
                        Nutrient, goal_scale)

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


# Which grade formula is in use: "classic" (how it always was) or "v2".
# A setting (settings.py, key "grade_formula"); main.py applies it on every
# page. Only the 1-10 day grade listens to it: the planner's own search
# (total_penalty, suggest, compute_best_plan) always uses the classic penalty.
FORMULAS = ("classic", "v2")
_formula = "classic"


def set_formula(name: str) -> None:
    """Choose how ``day_grade`` is calculated from now on. Unknown names mean
    "classic", so an old or mistyped setting can never break the grade."""
    global _formula
    _formula = name if name in FORMULAS else "classic"


def formula() -> str:
    return _formula


# --- goals relative to energy ---------------------------------------------------
def goals_for(goals: dict[str, dict], kcal: float) -> dict[str, dict]:
    """``goals`` (from ``db.goals``) with every goal that is set relative to
    energy ("per_1000_kcal", "pct_energy") turned into the nutrient's own unit
    for a day of ``kcal``. Goals per day ("g") come back as the very same
    dicts, so for them nothing changes, classic or v2. Safe to call again on
    its own result: it always starts from the stored numbers (``stored``)."""
    if not any(g.get("unit", "g") != "g" and "stored" in g for g in goals.values()):
        return goals
    out = {}
    for key, g in goals.items():
        unit = g.get("unit", "g")
        if unit == "g" or "stored" not in g:
            out[key] = g
            continue
        factor = goal_scale(key, unit, kcal)
        values = {t: g["stored"][t] * factor for t in THRESHOLDS}
        out[key] = {**g, **values, "target": values["ideal"], "at_kcal": kcal}
    return out


def day_goals(goals: dict[str, dict], totals: dict) -> dict[str, dict]:
    """``goals_for`` the calories in ``totals`` (one day, or an average day)."""
    return goals_for(goals, totals.get("energy_kcal") or 0.0)


def _compress(units: float) -> float:
    """v2 only. A miss measured in "bands" (1 = at the unhealthy edge) counts
    in full up to that edge and logarithmically past it: 1 -> 1, 2 -> 1.69,
    4 -> 2.39, 8 -> 3.08. Classic counts it linearly, so one nutrient far past
    its edge can use up the whole scale by itself and every such day reads
    as "about 1"; compressed, a bad day and a terrible day stay apart."""
    return units if units <= 1.0 else 1.0 + math.log(units)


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
        return _miss(hl - value, hl - ul, hl) * low_weight
    if value > hh:
        return _miss(value - hh, uh - hh, hh) * high_weight
    return 0.0


def _miss(distance: float, band: float, edge: float) -> float:
    """How far past the healthy edge, in bands (1 = at the unhealthy edge).

    Normally ``distance / band``. When the healthy and unhealthy thresholds
    are the same number there is no band to measure with: leaving the healthy
    range is then unhealthy at once (1), growing by a quarter of the edge
    value per further band. (This used to divide by a millionth, so one gram
    over such a limit dropped the whole day to a 1.)"""
    if band > 0:
        return distance / band
    return 1.0 + distance / max(abs(edge) * 0.25, 1e-6)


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
    goals = day_goals(goals, totals)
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
    # (label, points) for every nutrient that cost something, worst first.
    # The points add up to ``10 - score``: each nutrient's share of the miss.
    losses: list[tuple[str, float]] = field(default_factory=list)
    # The labels in ``losses`` that are under their healthy band: eating more
    # can still bring those points in. The others are over theirs.
    short: list[str] = field(default_factory=list)
    # What the day could still end on: the score counting only what is already
    # too much for a whole day. Shown nowhere; ``ui.grade_look`` tells "the
    # food is still to come" from "already too much" by it.
    at_best: float = 10.0


def _cost(nutrient: Nutrient, value: float, goal: dict) -> float:
    """What a nutrient at ``value`` costs the day grade (its weighted penalty),
    in the formula in use."""
    if _formula != "v2":
        return _penalty(value, goal, nutrient.low_weight, nutrient.high_weight)
    weight = nutrient.low_weight if value < goal["healthy_low"] else nutrient.high_weight
    return _compress(_penalty(value, goal)) * weight


def _score(cost: float) -> float:
    """The 1-10 score of a day whose nutrients cost this much together."""
    return round(_soften_low_grade(min(10.0, 10.0 - cost * _GRADE_SCALE)), 1)


def day_grade(totals: dict[str, float], goals: dict[str, dict]) -> DayGrade | None:
    """A single 1-10 grade for a day's totals, weighted by how much each
    nutrient actually matters for health rather than treating every goal
    miss the same — exceeding the saturated fat threshold costs far more
    than falling short on fiber (see Nutrient.low_weight/high_weight).
    None if no goal is enabled, since there'd be nothing to grade against.

    The grade is for these totals as if they are all that is eaten that day,
    whatever the time: a day still going on gets no milder number (v2 had one
    until 20:00, and the same food with two grades was confusing). What lets a
    page say that it is early is in ``short`` and ``at_best``.

    The "v2" formula (see ``set_formula``) compresses a miss past the
    unhealthy edge (``_compress``)."""
    enabled = [n for n in DISPLAY_NUTRIENTS
              if goals.get(n.key) and goals[n.key]["enabled"]]
    if not enabled:
        return None
    goals = day_goals(goals, totals)       # a goal per 1,000 kcal: for this day's kcal
    full_day = max(totals.get("energy_kcal") or 0.0,
                   (goals.get("energy_kcal") or {}).get("ideal") or REFERENCE_KCAL)
    weighted = too_much = 0.0
    parts: list[tuple[float, str]] = []
    under: set[str] = set()
    for n in enabled:
        value, goal = totals.get(n.key, 0.0), goals[n.key]
        p = _cost(n, value, goal)
        weighted += p
        if p <= 0:
            continue
        parts.append((p, n.label))
        if value < goal["healthy_low"]:
            under.add(n.label)
            continue
        # A goal per 1,000 kcal grows as the day's calories do, so what is over
        # it at breakfast may be fine by the evening.
        goal = goals_for({n.key: goal}, full_day)[n.key]
        if value > goal["healthy_high"]:
            too_much += _cost(n, value, goal)
    score = _score(weighted)
    parts.sort(key=lambda t: t[0], reverse=True)
    lost = 10.0 - score
    losses = ([(label, round(lost * p / weighted, 1)) for p, label in parts]
              if weighted > 0 else [])
    losses = [(label, pts) for label, pts in losses if pts >= 0.05]
    return DayGrade(score,
                    [label for p, label in parts if p > _GRADE_OFFENDER_MIN][:3],
                    losses,
                    [label for label, _ in losses if label in under],
                    _score(too_much))


def short_of(totals: dict[str, float], goals: dict[str, dict]) -> list[tuple[Nutrient, float]]:
    """What ``totals`` are still short of: every enabled nutrient under the
    start of its healthy range whose shortfall costs the grade (``low_weight``),
    with how much is missing, the costliest first. ``goals`` are used as given,
    not converted to this day's kcal: Today's summary passes ``db.goals()``, in
    which a goal set relative to energy is at the calorie goal, so what is
    missing is what a whole day at that goal needs (Jesse, 20 December)."""
    out = []
    for n in DISPLAY_NUTRIENTS:
        goal = goals.get(n.key)
        if not goal or not goal["enabled"] or not n.low_weight:
            continue
        value = totals.get(n.key, 0.0)
        missing = goal["healthy_low"] - value
        if missing > 0:
            out.append((_cost(n, value, goal), n, missing))
    out.sort(key=lambda t: -t[0])
    return [(n, missing) for _, n, missing in out]


def plan_totals(items: list[tuple[dict, float]]) -> dict[str, float]:
    """Summed nutrients for a list of (food, grams) pairs."""
    totals = {n.key: 0.0 for n in NUTRIENTS}
    for food, grams in items:
        for n in NUTRIENTS:
            totals[n.key] += (food[n.key] or 0) * grams / 100.0
    return totals


def items_from_log(entries: list[dict], in_plan: set[int]) -> list[dict]:
    """What loading a day's log (``db.entries_for_day`` rows) puts into Plan
    a day: ``[{food_id, grams, planned, entry_id}]``, ``entry_id`` None for a
    plain item. Plain entries of one food become one item with their grams
    added up (an entry of an earlier version counts as the food). An entry
    with its own ingredients or values (``customized``,
    ``nutrients_customized``) is an item of its own, also when its food is
    on the day more than once or as a plain entry too: two beers logged as
    one product, each with its own values and name, were one line before and
    the second was lost (20 December). A food in ``in_plan`` is left out
    altogether, as it is in the plan already. A plain item is planned only
    when every one of its entries is."""
    merged: dict[int, dict] = {}
    tweaked = []
    for e in entries:
        fid = e["base_id"]
        if fid in in_plan:
            continue
        if e["customized"] or e["nutrients_customized"]:
            tweaked.append({"food_id": fid, "grams": e["grams"],
                            "planned": bool(e["planned"]),
                            "entry_id": e["entry_id"]})
        else:
            m = merged.setdefault(fid, {"food_id": fid, "grams": 0.0,
                                        "planned": True, "entry_id": None})
            m["grams"] += e["grams"]
            m["planned"] = m["planned"] and bool(e["planned"])
    return list(merged.values()) + tweaked


def missing_from_day(items: list[dict], logged: dict[int, float]
                     ) -> list[tuple[dict, float]]:
    """``(item, grams)`` for each plan item (``{food_id, grams}``) that a
    day's log (``logged``: grams per food) does not cover yet, with the grams
    it is short. What the day has of a food covers that food's items in
    order, each gram once, so two items of one food (two beers, each with its
    own values) are not both covered by the same grams."""
    left = dict(logged)
    out = []
    for p in items:
        have = left.get(p["food_id"], 0.0)
        left[p["food_id"]] = max(0.0, have - p["grams"])
        short = p["grams"] - have
        if short > 0.01:
            out.append((p, short))
    return out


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
    before_goals = day_goals(goals, totals)
    after_goals = day_goals(goals, _totals_with(totals, food, grams))
    for n in DISPLAY_NUTRIENTS:
        g = goals.get(n.key)
        if not g or not g["enabled"]:
            continue
        before = _penalty(totals.get(n.key, 0.0), before_goals[n.key],
                          n.low_weight, n.high_weight)
        after_value = totals.get(n.key, 0.0) + (food[n.key] or 0) * grams / 100.0
        after = _penalty(after_value, after_goals[n.key], n.low_weight, n.high_weight)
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


def best_additions(totals: dict[str, float], goals: dict[str, dict],
                   candidates: list[dict], n: int = 2) -> list[Suggestion]:
    """Up to ``n`` different foods from ``candidates``, each at its best
    whole number of portions, that would improve the day most if added on
    their own (not together), best first. Empty when the calorie budget is
    spent or nothing would help enough. ``suggest`` is the one-food version."""
    if not _calorie_budget_left(totals, goals):
        return []
    base_penalty = total_penalty(totals, goals)
    found: list[Suggestion] = []
    seen: set = set()
    for food in candidates:
        if food.get("id") in seen:
            continue
        seen.add(food.get("id"))
        serving = float(food.get("serving_grams") or 100)
        if serving <= 0:
            continue
        k, penalty = _best_portions(totals, goals, food, serving)
        if k < 1 or base_penalty - penalty <= _STOP_IMPROVEMENT:
            continue
        grams = serving * k
        found.append(Suggestion(food=food, grams=grams,
                                improvement=base_penalty - penalty,
                                reason=_reason(totals, food, grams, goals)))
    found.sort(key=lambda x: -x.improvement)
    return found[:n]


def with_food(totals: dict[str, float], food: dict, grams: float) -> dict[str, float]:
    """``totals`` with ``grams`` of ``food`` added."""
    return _totals_with(totals, food, grams)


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


def looks_partial(totals: dict, goals: dict) -> bool:
    """A finished day whose calories ended under the "unhealthy low" mark of
    the calorie goal was most likely not logged completely. Used to suggest
    the "not fully logged" flag; nothing is flagged automatically."""
    goal = goals.get("energy_kcal") or {}
    floor = goal.get("unhealthy_low")
    kcal = totals.get("energy_kcal") or 0
    return bool(goal.get("enabled", 1)) and bool(floor) and 0 < kcal < floor
