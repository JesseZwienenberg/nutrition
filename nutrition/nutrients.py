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
    # A palette variable, not a hex: dark navy on light, pale blue on dark
    # (see core/theme.py; charts get the real colour through theme.Chart).
    Nutrient("energy_kcal", "Calories", "kcal", "var(--ph-calories)", "target",
             (1400, 1700, 2000, 2300, 2600), low_weight=1.0, high_weight=1.0),
    Nutrient("protein_g", "Protein", "g", "var(--ph-protein)", "min",
             (40, 80, 120, 180, 250), low_weight=0.6, high_weight=0.2),
    Nutrient("carbs_g", "Carbs", "g", "var(--ph-carbs)", "target",
             (100, 180, 250, 320, 400), low_weight=0.6, high_weight=0.6),
    Nutrient("sugar_g", "Sugar", "g", "var(--ph-sugar)", "max",
             (0, 0, 25, 50, 75), low_weight=0.0, high_weight=1.5),
    Nutrient("fat_g", "Fat", "g", "var(--ph-fat)", "target",
             (30, 50, 70, 90, 110), low_weight=0.6, high_weight=0.6),
    Nutrient("saturated_g", "Saturated fat", "g", "var(--ph-saturated)", "max",
             (0, 0, 15, 20, 30), low_weight=0.0, high_weight=2.0),
    Nutrient("fiber_g", "Fiber", "g", "var(--ph-fiber)", "min",
             (10, 20, 30, 40, 60), low_weight=0.4, high_weight=0.1),
    Nutrient("sodium_mg", "Sodium", "mg", "var(--ph-sodium)", "max",
             (0, 0, 1500, 2300, 3000), low_weight=0.0, high_weight=1.3),
    Nutrient("salt_g", "Salt", "g", "var(--ph-salt)", "max",
             (0, 0, 4, 6, 8), low_weight=0.0, high_weight=1.3),
    # No default_thresholds: alcohol gets no goal/threshold UI at all, and
    # is excluded from DISPLAY_NUTRIENTS below — it's tracked and totalled
    # like any other nutrient, but only ever shown on its own dedicated
    # Alcohol page, not in Goals, Insights, Patterns, Trends, Leaderboards,
    # or Compare.
    Nutrient("alcohol_g", "Alcohol", "g", "var(--ph-alcohol)", "max"),
]

NUTRIENT_KEYS = [n.key for n in NUTRIENTS]
BY_KEY = {n.key: n for n in NUTRIENTS}

# Sodium duplicates salt_g (same underlying value, different unit — the food
# form keeps them in sync) so showing both everywhere is redundant, and
# alcohol is deliberately kept off the general stats (see its Nutrient entry
# above). Charts, tables, goals, and the planner all use this instead of
# NUTRIENTS; only a food's own detail/edit page (and CSV import, part of
# that same data entry) show sodium/alcohol directly, since that's where the
# raw label value matters.
DISPLAY_NUTRIENTS = [n for n in NUTRIENTS if n.key not in ("sodium_mg", "alcohol_g")]

CURRENCY = "€"

# --- goals relative to energy ---------------------------------------------------
# A goal's five numbers can be meant per day ("g": the nutrient's own unit, as
# always), per 1,000 kcal eaten that day, or as a share of that day's energy. The
# last two scale with the day, so a 4,500 kcal training day gets a bigger
# allowance than a 2,500 kcal rest day (review I3). goals.unit says which.
GOAL_UNITS = ("g", "per_1000_kcal", "pct_energy")
THRESHOLDS = ("unhealthy_low", "healthy_low", "ideal", "healthy_high", "unhealthy_high")
# kcal per gram, for "% of energy". Only nutrients that carry energy themselves.
ENERGY_KCAL_PER_G = {"protein_g": 4.0, "carbs_g": 4.0, "sugar_g": 4.0,
                     "fat_g": 9.0, "saturated_g": 9.0}
# A relative goal shown in grams without a day to go by (Goals, chart bands)
# is shown at the calorie goal's ideal, or at this when there is none.
REFERENCE_KCAL = 2000.0


def goal_units(key: str) -> tuple[str, ...]:
    """The units a goal for ``key`` can be set in. Calories only per day."""
    if key == "energy_kcal":
        return ("g",)
    if key in ENERGY_KCAL_PER_G:
        return GOAL_UNITS
    return ("g", "per_1000_kcal")


def goal_scale(key: str, unit: str, kcal: float) -> float:
    """What one of ``unit`` is in the nutrient's own unit, on a day of
    ``kcal``: grams = stored value x this. 1 for "g" and for a unit the
    nutrient cannot have (so a stray value never breaks a page)."""
    if unit not in goal_units(key) or unit == "g":
        return 1.0
    kcal = max(kcal or 0.0, 0.0)
    if unit == "per_1000_kcal":
        return kcal / 1000.0
    return kcal / 100.0 / ENERGY_KCAL_PER_G[key]          # pct_energy


def goal_unit_label(key: str, unit: str) -> str:
    """The suffix for a goal's numbers: "g", "g per 1,000 kcal", "% of kcal"."""
    own = BY_KEY[key].unit
    if unit == "per_1000_kcal" and unit in goal_units(key):
        return f"{own} per 1,000 kcal"
    if unit == "pct_energy" and unit in goal_units(key):
        return "% of kcal"
    return own


# The three macros used for the energy-breakdown donut (kcal per gram).
MACRO_KCAL_PER_G = {"protein_g": 4, "carbs_g": 4, "fat_g": 9}

# Pure alcohol packs ~7 kcal/g — not one of the three macros above, but real
# energy that a calorie/macro consistency check still needs to account for.
ALCOHOL_KCAL_PER_G = 7.0

# Salt and sodium are two ways of labelling the same thing: table salt (NaCl)
# is ~39.3% sodium by mass, which regulators round to a fixed EU/Codex factor —
# salt (g) = sodium (mg) / 1000 * 2.5, i.e. sodium (mg) = salt (g) * 400.
SODIUM_MG_PER_SALT_G = 400

# How far apart the two may be and still be the same number, rounded on a label.
SALT_SLACK_MG = 10.0
SALT_SLACK = 0.05


def salt_and_sodium(salt_g: float, sodium_mg: float) -> dict[str, float]:
    """The two as one value: sodium follows salt, and only where there is no
    salt does salt follow sodium."""
    if salt_g > 0:
        return {"salt_g": salt_g, "sodium_mg": salt_g * SODIUM_MG_PER_SALT_G}
    return {"salt_g": sodium_mg / SODIUM_MG_PER_SALT_G, "sodium_mg": sodium_mg}


def salt_differs(salt_g: float, sodium_mg: float) -> bool:
    """Whether the two say something else, more than rounding explains."""
    expected = salt_g * SODIUM_MG_PER_SALT_G
    return abs(sodium_mg - expected) > max(SALT_SLACK_MG,
                                           SALT_SLACK * max(expected, sodium_mg))

# Ethanol's density, for converting a label's ABV% into grams of pure
# alcohol per 100 ml (the form the app actually stores and totals):
# g/100ml = ABV% * ALCOHOL_DENSITY_G_PER_ML.
ALCOHOL_DENSITY_G_PER_ML = 0.789

# EU/NL "standaard glas" — one standard drink is 10 g of pure alcohol.
# Used only for display on the Alcohol page; storage stays in grams.
STANDARD_GLASS_G = 10.0

# A day only counts as a "drinking day" (and breaks an alcohol-free streak)
# once it crosses this many grams — below it, e.g. a single 0.4%-ABV
# alcohol-free beer, the alcohol still counts toward every gram/glass total,
# it just doesn't make the day itself count as drinking.
DRINKING_DAY_MIN_G = 0.5 * STANDARD_GLASS_G
