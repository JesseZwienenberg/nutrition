"""A scanned barcode -> what the "Confirm scanned food" form is filled with.

1. Open Food Facts (``importer.barcode_lookup``), as before.
2. When that has no label values (often so for beer: in the EU a drink with
   alcohol needs no nutrition table, so nobody filled one in), Albert Heijn
   by the same barcode (``importer.ah_by_barcode``: AH's own scanner look-up,
   free). Only the product with exactly that barcode, never one found by its
   name, which could be the 0.0 of the same beer.
3. Still no values but a name: Claude estimates it (``newfood.fill_in``, the
   same request as "Let Claude fill it in" on the add sheet), and the form
   opens with "This is just an estimate" ticked (20 December, Hertog Jan).

The portion and the price come along whichever step gave the values (24
December): both from Albert Heijn when it sells that exact barcode, else the
portion from Open Food Facts and no price. A note says what is AH's.

Whichever step gave the values, the food stays the Open Food Facts food with
that barcode (``source`` "off", ``product_id`` the code), so the next scan
finds it in the library. Nothing is saved here: only the form's Save writes.
Each step has a time limit, and nothing raises: what went wrong is a note.
No UI in here; the estimate takes a client in the tests.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from . import chat_actions, importer, newfood
from .db import NutritionDB
from .nutrients import NUTRIENT_KEYS

OFF_SECONDS = 20           # Open Food Facts (its own time-out is 12 s)
AH_SECONDS = 10            # a token, the barcode and the details at AH
EXTRAS_SECONDS = 6         # only the portion and price: not worth a longer wait
ESTIMATE_SECONDS = 60      # Balanced thinks first; usually 5 to 15 s


@dataclass
class Scanned:
    """``prefill``: the form's values. ``estimate``: the values are Claude's
    estimate (the form ticks "This is just an estimate"). ``notes``: what to
    tell him, as (text, kind) for ``ui.notify``: "positive", "info" or
    "warning"."""
    prefill: dict
    estimate: bool = False
    notes: list[tuple[str, str]] = field(default_factory=list)


def has_label(values: dict) -> bool:
    """Whether values are a label at all: a label always gives the energy."""
    return (values.get("energy_kcal") or 0) > 0


def alcohol_unsaid(values: dict) -> bool:
    """A label without alcohol whose energy is well above what its protein,
    carbs, fat and fibre make: most likely a drink with alcohol, whose
    percentage is on the bottle but not in the shop's table."""
    if (values.get("alcohol_g") or 0) > 0:
        return False
    made_of = (4 * (values.get("protein_g") or 0) + 4 * (values.get("carbs_g") or 0)
               + 9 * (values.get("fat_g") or 0) + 2 * (values.get("fiber_g") or 0))
    left = (values.get("energy_kcal") or 0) - made_of
    return left > max(10.0, 0.25 * (values.get("energy_kcal") or 0))


def _portion_and_price(prefill: dict, shop: importer.ImportResult) -> str:
    """Puts Albert Heijn's portion and price in ``prefill``; what to tell him
    about it, "" when AH gave neither."""
    said = []
    if shop.serving_grams:
        prefill["serving_grams"] = shop.serving_grams
        said.append(f"portion ({shop.serving_grams:g} g)")
    if shop.price:
        prefill["price"], prefill["price_grams"] = shop.price, shop.price_grams
        said.append(f"price (€{shop.price:.2f} for {shop.price_grams:g} g)")
    return f"From Albert Heijn: {' and '.join(said)}." if said else ""


async def _in_time(seconds: float, call, *args):
    return await asyncio.wait_for(asyncio.to_thread(call, *args), seconds)


async def look_up(db: NutritionDB, code: str, *, progress=None, client=None) -> Scanned:
    """What the form for barcode ``code`` starts with (see the module's
    docstring). ``progress(text)`` is told each step as it starts."""
    say = progress or (lambda _text: None)
    try:
        found = await _in_time(OFF_SECONDS, importer.barcode_lookup, code)
    except Exception:  # noqa: BLE001 - a time-out, or anything else
        found = importer.ImportResult(source="off", product_id=code)
        found.warnings.append("Open Food Facts did not answer. Fill it in by hand.")
    prefill = {"name": importer.own_name(found.name, found.brand), "brand": found.brand, "source": "off",
               "product_id": code, "serving_grams": found.serving_grams or 100, "serving_label": "",
               "image_path": found.image, **found.values}
    if has_label(found.values):
        notes = [(w, "warning") for w in found.warnings]
        say("Asking Albert Heijn for the portion and price…")
        try:
            shop = await _in_time(EXTRAS_SECONDS, lambda: importer.ah_by_barcode(
                code, label=False))
        except Exception:  # noqa: BLE001
            shop = importer.ImportResult(source="ah", warnings=["too slow"])
        extras = _portion_and_price(prefill, shop)
        if extras:
            notes.append((extras, "info"))
        elif shop.warnings:
            notes.append(("Albert Heijn did not answer, so there is no price.", "info"))
        return Scanned(prefill, notes=notes)

    say("No values at Open Food Facts: asking Albert Heijn…")
    try:
        shop = await _in_time(AH_SECONDS, importer.ah_by_barcode, code)
    except Exception:  # noqa: BLE001
        shop = importer.ImportResult(source="ah")
        shop.warnings.append("Albert Heijn did not answer in time.")
    for key, theirs in (("name", importer.own_name(shop.name, shop.brand)), ("brand", shop.brand),
                        ("image_path", shop.image)):
        prefill[key] = prefill[key] or theirs
    extras = _portion_and_price(prefill, shop)
    also = [(extras, "info")] if extras else []
    if has_label(shop.values):
        prefill.update(shop.values)
        prefill["verified"] = int(chat_actions.from_the_shop("ah", shop.missing))
        lines = ["Not at Open Food Facts: these values are from Albert Heijn's label."]
        missing = chat_actions.missing_text({"missing": shop.missing})
        if missing:
            lines.append(missing + ".")
        if alcohol_unsaid(shop.values):
            lines.append("Its energy is more than its protein, carbs and fat make: if "
                         "it has alcohol, type the % from the bottle under Alcohol.")
        return Scanned(prefill, notes=[(" ".join(lines), "positive"), *also])

    nothing = [(w, "warning") for w in found.warnings] + also
    if not prefill["name"]:
        unknown_at_off = any("has no product" in w for w in found.warnings)
        if unknown_at_off and not shop.warnings:          # both answered: unknown
            nothing = [(f"Neither Open Food Facts nor Albert Heijn knows barcode "
                        f"{code}. Fill it in by hand.", "warning")]
        return Scanned(prefill, notes=nothing)
    if client is None and not newfood.available():
        return Scanned(prefill, notes=nothing)

    where = ("Open Food Facts or Albert Heijn" if not shop.warnings
             else "Open Food Facts (Albert Heijn did not answer)")
    say("No label found: Claude is estimating its values…")
    about = ", ".join(part for part in (
        f"brand {prefill['brand']}" if prefill["brand"] else "",
        f"a packaged product from a Dutch supermarket, barcode {code}",
        f"no label values found at {where}") if part)
    try:
        made = await asyncio.wait_for(
            newfood.fill_in(db, prefill["name"], about, client=client), ESTIMATE_SECONDS)
    except Exception:  # noqa: BLE001 - a time-out; fill_in itself never raises
        made = newfood.Filled(error="", model="too slow")
    if made.values is None:
        # Asked and failed (``model`` set): its own words ask to say more about
        # the food, which does not help here. Not asked (no key, the month's
        # budget used up): its own words say why.
        why = ("Claude took too long to estimate it." if made.model == "too slow"
               else "Claude could not estimate it." if made.model else made.error)
        return Scanned(prefill, notes=[(f"No label at {where}. {why} Fill it in by "
                                        "hand, or use Read a label.", "warning"), *also])
    values = made.values
    for key in NUTRIENT_KEYS:
        prefill[key] = values.get(key, 0.0)
    if values.get("portion_given") and not (found.serving_grams or shop.serving_grams):
        prefill["serving_grams"] = values["serving_grams"]
        prefill["serving_label"] = values.get("serving_label") or ""
    prefill["icon"] = values.get("icon") or ""
    margin = values.get("uncertainty_pct")
    return Scanned(prefill, estimate=True, notes=[(
        f"No label at {where}: these values are Claude's estimate"
        + (f" (energy ±{margin:g}%)" if margin else "")
        + ". Check them against the label before you save.", "info"), *also])
