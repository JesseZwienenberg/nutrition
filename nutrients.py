"""Single source of truth for what we track.

Every food stores a value for each nutrient *per 100 g/ml*. Adding a new
nutrient here makes it flow automatically through the food form, the daily
totals, the goals screen and the charts.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Nutrient:
    key: str          # column name / stable id
    label: str        # display name
    unit: str         # g, mg, kcal
    color: str        # chart colour
    goal_dir: str     # "max" (stay under), "min" (reach at least), or "target" —
                       # which side of the healthy band matters most, used where a
                       # single reference line/value is shown (e.g. chart markers)
    # (unhealthy_low, healthy_low, ideal, healthy_high, unhealthy_high) — the five
    # goal thresholds, pre-filled the first time you open Goals for this nutrient.
    default_thresholds: tuple[float, float, float, float, float] | None = None
    # How much coming in on the LOW side of the healthy band (below
    # healthy_low) vs. the HIGH side (above healthy_high) should cost on the
    # 1-10 day grade (planner.day_grade) and the planner's "risk" weighting,
    # relative to the others and to each other. 1.0 is a "moderate"
    # reference weight; 0.0 means that side never costs anything — e.g.
    # saturated fat has low_weight=0.0 since eating too *little* of it is
    # never a problem, only high_weight matters, and it's set heavily since
    # excess carries real cardiovascular risk. A nutrient like protein
    # matters more when you fall short (low_weight) than when you go over
    # (high_weight), since surplus protein isn't very risky. Both editable
    # per-nutrient as "Custom nutrient weights" in Plan a day.
    low_weight: float = 1.0
    high_weight: float = 1.0


# Order here is the order shown everywhere.
NUTRIENTS: list[Nutrient] = [
    Nutrient("energy_kcal", "Calories", "kcal", "#2f4858", "target",
             (1400, 1700, 2000, 2300, 2600), low_weight=1.0, high_weight=1.0),
    Nutrient("protein_g", "Protein", "g", "#2d7dd2", "min",
             (40, 80, 120, 180, 250), low_weight=0.6, high_weight=0.2),
    Nutrient("carbs_g", "Carbs", "g", "#e0a458", "target",
             (100, 180, 250, 320, 400), low_weight=0.6, high_weight=0.6),
    Nutrient("sugar_g", "Sugar", "g", "#d64550", "max",
             (0, 0, 25, 50, 75), low_weight=0.0, high_weight=1.5),
    Nutrient("fat_g", "Fat", "g", "#7768ae", "target",
             (30, 50, 70, 90, 110), low_weight=0.6, high_weight=0.6),
    Nutrient("saturated_g", "Saturated fat", "g", "#9a86c4", "max",
             (0, 0, 15, 20, 30), low_weight=0.0, high_weight=2.0),
    Nutrient("trans_g", "Trans fat", "g", "#c1272d", "max",
             (0, 0, 0, 2, 4), low_weight=0.0, high_weight=2.5),
    Nutrient("fiber_g", "Fiber", "g", "#4c9f70", "min",
             (10, 20, 30, 40, 60), low_weight=0.4, high_weight=0.1),
    Nutrient("sodium_mg", "Sodium", "mg", "#5a7d7c", "max",
             (0, 0, 1500, 2300, 3000), low_weight=0.0, high_weight=1.3),
    Nutrient("salt_g", "Salt", "g", "#8a9b9a", "max",
             (0, 0, 4, 6, 8), low_weight=0.0, high_weight=1.3),
]

NUTRIENT_KEYS = [n.key for n in NUTRIENTS]
BY_KEY = {n.key: n for n in NUTRIENTS}

# Sodium duplicates salt_g (same underlying value, different unit — the food
# form keeps them in sync) so showing both everywhere is redundant. Charts,
# tables, goals, and the planner all use this instead of NUTRIENTS; only a
# food's own detail/edit page (and CSV import, part of that same data entry)
# show sodium directly, since that's where the raw label value matters.
DISPLAY_NUTRIENTS = [n for n in NUTRIENTS if n.key != "sodium_mg"]

CURRENCY = "€"

# The three macros used for the energy-breakdown donut (kcal per gram).
MACRO_KCAL_PER_G = {"protein_g": 4, "carbs_g": 4, "fat_g": 9}
