"""Import foods from Albert Heijn / Jumbo via their mobile APIs.

Uses the `supermarktconnector` package. These are *unofficial* endpoints: they
can change, they rate-limit, and not every product exposes full nutrition. So
everything here is defensive — a failed lookup or a missing field never breaks
the app, it just leaves those values at 0 for you to fill in by hand. Whatever
comes back is always editable in the food form before you save.

Note: this reaches out to ah.nl / jumbo.com, so it only works when run on your
own machine with internet access.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .nutrients import NUTRIENT_KEYS

# Maps substrings found in Dutch/English nutrient labels to our keys. Checked in
# order, so more specific labels ("verzadigd") must come before general ("vet").
_LABEL_MAP: list[tuple[str, str]] = [
    ("energie", "energy_kcal"),
    ("kcal", "energy_kcal"),
    ("eiwit", "protein_g"),
    ("protein", "protein_g"),
    ("waarvan verzadigd", "saturated_g"),
    ("verzadigd", "saturated_g"),
    ("saturate", "saturated_g"),
    ("waarvan transvet", "trans_g"),
    ("transvet", "trans_g"),
    ("trans", "trans_g"),
    ("vet", "fat_g"),
    ("fat", "fat_g"),
    ("waarvan suiker", "sugar_g"),
    ("suiker", "sugar_g"),
    ("sugar", "sugar_g"),
    ("koolhydra", "carbs_g"),
    ("carbohydra", "carbs_g"),
    ("vezel", "fiber_g"),
    ("fibre", "fiber_g"),
    ("fiber", "fiber_g"),
    ("natrium", "sodium_mg"),
    ("sodium", "sodium_mg"),
    ("zout", "salt_g"),
    ("salt", "salt_g"),
]


@dataclass
class ImportResult:
    name: str = ""
    brand: str = ""
    source: str = "manual"
    product_id: str = ""
    values: dict = field(default_factory=lambda: {k: 0.0 for k in NUTRIENT_KEYS})
    warnings: list[str] = field(default_factory=list)


def _connector(source: str):
    if source == "ah":
        from supermarktconnector.ah import AHConnector
        return AHConnector()
    from supermarktconnector.jumbo import JumboConnector
    return JumboConnector()


def _num(text) -> float | None:
    """Pull the first number out of something like '1131 kJ / 271 kcal' or '3,5 g'."""
    if text is None:
        return None
    s = str(text).replace(",", ".")
    m = re.search(r"-?\d+(\.\d+)?", s)
    return float(m.group()) if m else None


def search(source: str, query: str, limit: int = 8) -> list[dict]:
    """Return a light list of {id, title, brand} candidates. Never raises."""
    try:
        conn = _connector(source)
        raw = conn.search_products(query=query, size=limit, page=0)
    except Exception:
        return []
    products = (raw or {}).get("products", {})
    items = products.get("data") if isinstance(products, dict) else raw.get("products")
    out = []
    for p in items or []:
        out.append({
            "id": str(p.get("id") or p.get("webshopId") or ""),
            "title": p.get("title") or p.get("name") or "Unknown",
            "brand": p.get("brand") or "",
        })
    return out


def _extract_nutrition(details: dict) -> dict[str, float]:
    """Walk a product-details blob and map any nutrient rows we recognise."""
    values = {k: 0.0 for k in NUTRIENT_KEYS}

    def visit(node):
        if isinstance(node, dict):
            label = str(node.get("name") or node.get("label") or "").lower()
            val = node.get("value") or node.get("valuePer100g") or node.get("amount")
            if label and val is not None:
                for needle, key in _LABEL_MAP:
                    if needle in label:
                        num = _num(val)
                        if num is not None:
                            values[key] = num
                        break
            for v in node.values():
                visit(v)
        elif isinstance(node, list):
            for v in node:
                visit(v)

    visit(details)
    return values


def import_product(source: str, product_id: str, title: str = "", brand: str = "") -> ImportResult:
    """Fetch details for a product and best-effort extract per-100g nutrition."""
    result = ImportResult(name=title, brand=brand, source=source, product_id=product_id)
    try:
        conn = _connector(source)
        details = conn.get_product_details(product_id)
    except Exception as exc:  # noqa: BLE001 - importer must never crash the app
        result.warnings.append(f"Could not fetch details ({exc}). Enter values manually.")
        return result

    result.values.update(_extract_nutrition(details or {}))
    if not any(result.values.values()):
        result.warnings.append(
            "No nutrition fields were found for this product — please fill them in.")
    return result
