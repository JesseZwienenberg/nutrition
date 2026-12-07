"""The library check: foods whose values are worth another look.

Pure arithmetic on the food rows, no Claude: the calories that do not go
with the protein, carbs, fat, fibre and alcohol (4, 4, 9, 2 and 7 kcal per
gram); parts of a nutrient larger than the whole (more sugar than carbs,
more saturated fat than fat); more than 100 g of nutrients per 100 g; and the
same name and brand twice. The Foods page shows what it finds, folded away;
nothing is changed here.

Meals are left out (their values are the sum of their ingredients) and so
are foods logged just once. A label rounds, so the calories get more room
here (``TOLERANCE``) than a fresh estimate does in ``chat_actions``.
"""
from __future__ import annotations

from dataclasses import dataclass

from .chat_actions import energy_mismatch
from .db import _nocase, variation_label

TOLERANCE = 0.2          # calories this far from the macros: worth a look
SLACK_G = 0.5            # rounding on a label


@dataclass(frozen=True)
class Finding:
    food_id: int
    name: str
    what: str


def findings(foods: list[dict]) -> list[Finding]:
    """What is worth a look in ``foods`` (rows as ``db.foods`` gives them,
    variations included), in the order of ``foods``."""
    out: list[Finding] = []
    seen: dict[tuple[str, str], dict] = {}
    for f in foods:
        if f.get("is_meal") or f.get("is_custom") or f.get("archived"):
            continue
        name = variation_label(f)
        v = {k: float(f.get(k) or 0) for k in (
            "energy_kcal", "protein_g", "carbs_g", "sugar_g", "fat_g",
            "saturated_g", "fiber_g", "alcohol_g")}
        made_of = (4 * v["protein_g"] + 4 * v["carbs_g"] + 9 * v["fat_g"]
                   + 2 * v["fiber_g"] + 7 * v["alcohol_g"])
        if energy_mismatch(v, tolerance=TOLERANCE):
            out.append(Finding(f["id"], name,
                               f'{v["energy_kcal"]:.0f} kcal per 100 g, but its protein, '
                               f"carbs, fat, fibre and alcohol make {made_of:.0f} kcal"))
        if v["sugar_g"] > v["carbs_g"] + SLACK_G:
            out.append(Finding(f["id"], name, "more sugar than carbs (sugar is part "
                                              "of the carbs)"))
        if v["saturated_g"] > v["fat_g"] + SLACK_G:
            out.append(Finding(f["id"], name, "more saturated fat than fat"))
        grams = sum(v[k] for k in ("protein_g", "carbs_g", "fat_g", "fiber_g",
                                   "alcohol_g"))
        if grams > 100 + 2 * SLACK_G:
            out.append(Finding(f["id"], name, f"{grams:.0f} g of nutrients in 100 g"))
        key = (_nocase(name), _nocase(f.get("brand") or ""))
        if key in seen:
            out.append(Finding(f["id"], name, "the same name and brand as another "
                                              "food in your library"))
        else:
            seen[key] = f
    return out
