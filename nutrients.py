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
    goal_dir: str     # "max" (stay under), "min" (reach at least), or "target"
    default_goal: float | None = None  # pre-filled when you first open Goals


# Order here is the order shown everywhere.
NUTRIENTS: list[Nutrient] = [
    Nutrient("energy_kcal", "Calories", "kcal", "#2f4858", "target", 2000),
    Nutrient("protein_g", "Protein", "g", "#2d7dd2", "min", 120),
    Nutrient("carbs_g", "Carbs", "g", "#e0a458", "target", None),
    Nutrient("sugar_g", "Sugar", "g", "#d64550", "max", 50),
    Nutrient("fat_g", "Fat", "g", "#7768ae", "target", None),
    Nutrient("saturated_g", "Saturated fat", "g", "#9a86c4", "max", None),
    Nutrient("trans_g", "Trans fat", "g", "#c1272d", "max", 2),
    Nutrient("fiber_g", "Fiber", "g", "#4c9f70", "min", 30),
    Nutrient("sodium_mg", "Sodium", "mg", "#5a7d7c", "max", 2300),
    Nutrient("salt_g", "Salt", "g", "#8a9b9a", "max", 6),
]

NUTRIENT_KEYS = [n.key for n in NUTRIENTS]
BY_KEY = {n.key: n for n in NUTRIENTS}

CURRENCY = "€"

# The three macros used for the energy-breakdown donut (kcal per gram).
MACRO_KCAL_PER_G = {"protein_g": 4, "carbs_g": 4, "fat_g": 9}
