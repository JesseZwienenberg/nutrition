"""Scanning a barcode: typed number -> a food from the library or a new one.
No label values at Open Food Facts: Albert Heijn's label for the same barcode,
else Claude's estimate (``scan.look_up``, 20 December). No network: fakes for
both, and a scripted client for Claude."""
from __future__ import annotations

import pytest
import requests

from nutrition import chat, importer, scan
from tests.test_chat import Scripted
from tests.test_chat_ah import ScanAH, _details, _line
from tests.test_newfood import filled_in

CODE = "8710400280507"
NO_VALUES = "No nutrition on file for this product — please fill it in."
# A beer as Albert Heijn gives its label: no alcohol in the table, no fibre.
PILS = _details("5001", "Hertog Jan Pilsener fles", [
    _line("ENER-", (172, "kJ")), _line("ENER-", (41, "kcal")), _line("FAT", (0, "g")),
    _line("FASAT", (0, "g")), _line("CHOAVL", (3.0, "g")), _line("SUGAR-", (0, "g")),
    _line("PRO-", (0.4, "g")), _line("SALTEQ", (0.01, "g"))], size="300 ml")
BEER = {"energy_kcal": 42, "protein_g": 0.4, "carbs_g": 3.2, "sugar_g": 0.1, "fat_g": 0,
        "saturated_g": 0, "fiber_g": 0, "salt_g": 0.01, "alcohol_g": 4.0}


@pytest.fixture(autouse=True)
def _no_key(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def off(monkeypatch, name="Hertog Jan Pilsener", brand="Hertog Jan", values=None,
        warnings=None, image="https://off/pils.jpg", serving=0.0):
    """What Open Food Facts answers: by default the beer without values."""
    def lookup(code):
        found = importer.ImportResult(name=name, brand=brand, source="off",
                                      product_id=code, image=image, serving_grams=serving)
        found.values.update(values or {})
        found.warnings.extend([NO_VALUES] if warnings is None else warnings)
        return found
    monkeypatch.setattr(importer, "barcode_lookup", lookup)


def at_ah(monkeypatch, **kw) -> ScanAH:
    kw.setdefault("products", {CODE: {"webshopId": 5001,
                                      "title": "Hertog Jan Pilsener fles"}})
    fake = ScanAH(details={"5001": PILS}, **kw)
    monkeypatch.setitem(importer._CONNECTORS, "ah", fake)
    return fake


def ah_extras(monkeypatch, serving=0.0, price=0.0, grams=0.0) -> list:
    """The portion and price AH's app gives; returns the ids it was asked for."""
    asked = []
    monkeypatch.setattr(importer, "_ah_extras", lambda _conn, product_id: asked.append(
        product_id) or {"serving_grams": serving, "price": price, "price_grams": grams})
    return asked


# --- what the form starts with ---------------------------------------------------------
async def test_values_at_open_food_facts_get_ahs_portion_and_price(db, monkeypatch):
    """The lange vingers of 24 December: everything right but the portion and price."""
    off(monkeypatch, name="AH Lange vingers", brand="Albert Heijn", warnings=[],
        values={"energy_kcal": 399, "protein_g": 8.8})
    fake = at_ah(monkeypatch)
    assert ah_extras(monkeypatch, 6, 1.59, 200) == []
    client = Scripted()
    got = await scan.look_up(db, CODE, client=client)
    p = got.prefill
    assert (p["serving_grams"], p["price"], p["price_grams"]) == (6, 1.59, 200)
    assert (p["name"], p["energy_kcal"]) == ("AH Lange vingers", 399)   # not AH's
    assert (p["source"], p["product_id"]) == ("off", CODE)
    assert fake.asked == [] and client.sent == [] and not got.estimate  # no label needed
    assert got.notes == [("From Albert Heijn: portion (6 g) and price (€1.59 for 200 g).",
                          "info")]


async def test_a_product_ah_does_not_sell_keeps_open_food_facts_portion(db, monkeypatch):
    off(monkeypatch, values={"energy_kcal": 55}, warnings=[], serving=30)
    at_ah(monkeypatch, products={})
    got = await scan.look_up(db, CODE, client=Scripted())
    assert got.prefill["serving_grams"] == 30 and "price" not in got.prefill
    assert got.notes == []


async def test_no_answer_from_ah_leaves_the_scan_as_it_was(db, monkeypatch):
    off(monkeypatch, values={"energy_kcal": 55}, warnings=[])
    at_ah(monkeypatch, refuse=requests.HTTPError("403", response=None))
    got = await scan.look_up(db, CODE, client=Scripted())
    assert (got.prefill["energy_kcal"], got.prefill["serving_grams"]) == (55, 100)
    assert got.notes == [("Albert Heijn did not answer, so there is no price.", "info")]


async def test_no_values_at_open_food_facts_takes_ahs_label(db, monkeypatch):
    off(monkeypatch)
    fake = at_ah(monkeypatch)
    steps = []
    client = Scripted()
    got = await scan.look_up(db, CODE, progress=steps.append, client=client)
    assert fake.scanned == [CODE] and client.sent == []         # no estimate, no cost
    p = got.prefill
    assert (p["energy_kcal"], p["carbs_g"], p["protein_g"]) == (41, 3.0, 0.4)
    assert (p["name"], p["brand"], p["image_path"]) == (
        "Hertog Jan Pilsener", "Hertog Jan", "https://off/pils.jpg")   # Open Food Facts' own
    assert (p["source"], p["product_id"]) == ("off", CODE)       # found again next scan
    assert p["verified"] == 1 and not got.estimate               # the shop's own label
    assert (p["price"], p["price_grams"]) == (1.79, 300)
    (note, kind), (extras, _) = got.notes
    assert extras == "From Albert Heijn: price (€1.79 for 300 g)."
    assert kind == "positive" and "Albert Heijn's label" in note
    assert "counted as 0: fiber" in note                         # not on AH's label
    assert "type the % from the bottle" in note                  # energy beyond the macros
    assert steps == ["No values at Open Food Facts: asking Albert Heijn…"]


async def test_ah_fills_in_a_name_open_food_facts_does_not_know(db, monkeypatch):
    off(monkeypatch, name="", brand="", image="",
        warnings=[f"Open Food Facts has no product with barcode {CODE}. Fill it in by hand."])
    at_ah(monkeypatch)
    got = await scan.look_up(db, CODE, client=Scripted())
    assert got.prefill["name"] == "Hertog Jan Pilsener fles"
    assert got.prefill["image_path"].endswith("800x800_JPG")
    assert got.prefill["energy_kcal"] == 41


async def test_no_label_anywhere_claude_estimates_it(db, monkeypatch):
    off(monkeypatch)
    at_ah(monkeypatch, products={})                              # AH: a 404
    client = Scripted(filled_in(BEER, portion_g=300, portion_name="flesje", emoji="🍺",
                                uncertainty_pct=10))
    steps = []
    got = await scan.look_up(db, CODE, progress=steps.append, client=client)
    assert got.estimate and len(client.sent) == 1
    asked = str(client.sent[0]["messages"])
    assert "Hertog Jan Pilsener" in asked and "brand Hertog Jan" in asked and CODE in asked
    p = got.prefill
    assert (p["energy_kcal"], p["alcohol_g"]) == (42, 4.0)
    assert (p["serving_grams"], p["serving_label"], p["icon"]) == (300, "flesje", "🍺")
    assert (p["name"], p["source"], p["product_id"]) == ("Hertog Jan Pilsener", "off", CODE)
    (note, kind), = got.notes
    assert note.startswith("No label at Open Food Facts or Albert Heijn: these values "
                           "are Claude's estimate (energy ±10%)")
    assert steps[-1] == "No label found: Claude is estimating its values…"
    assert chat.usage(db)["cost"] > 0                            # counts toward the budget


async def test_a_known_portion_goes_before_claudes(db, monkeypatch):
    off(monkeypatch, serving=250)
    at_ah(monkeypatch, products={})
    got = await scan.look_up(db, CODE, client=Scripted(
        filled_in(BEER, portion_g=300, portion_name="flesje")))
    assert got.estimate and got.prefill["serving_grams"] == 250
    assert got.prefill["serving_label"] == ""


async def test_when_ah_does_not_answer_the_note_says_so(db, monkeypatch):
    off(monkeypatch)
    at_ah(monkeypatch, refuse=requests.HTTPError("403", response=None))
    got = await scan.look_up(db, CODE, client=Scripted(filled_in(BEER)))
    assert got.estimate
    assert "Open Food Facts (Albert Heijn did not answer)" in got.notes[0][0]


async def test_a_failed_estimate_leaves_the_form_empty_and_says_why(db, monkeypatch):
    off(monkeypatch)
    at_ah(monkeypatch, products={})
    wrong = {**BEER, "energy_kcal": 200}
    got = await scan.look_up(db, CODE, client=Scripted(filled_in(wrong),
                                                       filled_in(wrong, "est_2")))
    assert not got.estimate and got.prefill["energy_kcal"] == 0
    (note, kind), = got.notes
    assert kind == "warning" and "Claude could not estimate it. Fill it in by hand" in note


async def test_without_a_key_nothing_is_estimated(db, monkeypatch):
    off(monkeypatch)
    at_ah(monkeypatch, products={})
    got = await scan.look_up(db, CODE)                           # no key, no client
    assert not got.estimate and got.notes == [(NO_VALUES, "warning")]


async def test_a_barcode_nobody_knows_is_not_estimated(db, monkeypatch):
    off(monkeypatch, name="", brand="",
        warnings=[f"Open Food Facts has no product with barcode {CODE}. Fill it in by hand."])
    at_ah(monkeypatch, products={})
    client = Scripted()
    got = await scan.look_up(db, CODE, client=client)
    assert client.sent == [] and not got.estimate
    assert got.notes == [(f"Neither Open Food Facts nor Albert Heijn knows barcode {CODE}. "
                          "Fill it in by hand.", "warning")]


def test_a_label_without_alcohol_is_noticed_only_when_the_energy_says_so():
    assert scan.alcohol_unsaid({"energy_kcal": 41, "carbs_g": 3, "protein_g": 0.4})
    assert not scan.alcohol_unsaid({**BEER})                     # alcohol is there
    assert not scan.alcohol_unsaid({"energy_kcal": 42, "carbs_g": 10.5})   # cola
    assert not scan.alcohol_unsaid({"energy_kcal": 6, "carbs_g": 0})       # a few kcal


# --- the page ----------------------------------------------------------------------------


async def test_a_known_barcode_goes_straight_to_the_amount(seeded, user, monkeypatch):
    db, ids = seeded
    db.db.execute("UPDATE foods SET source = 'off', product_id = ? WHERE id = ?",
                  (CODE, ids["chicken"]))

    def never(*_a, **_k):
        raise AssertionError("a known barcode must not be looked up online")
    monkeypatch.setattr(importer, "barcode_lookup", never)
    await user.open("/today")
    user.find(marker="add-food").click()
    await user.should_see("Scan a barcode")               # the button in the sheet
    user.find(marker="sheet-scan").click()
    await user.should_see(marker="scan-typed")
    user.find(marker="scan-typed").type("12345")
    user.find(marker="scan-lookup").click()
    await user.should_see("That is not a product barcode")
    user.find(marker="scan-typed").clear().type(CODE)
    user.find(marker="scan-lookup").click()
    await user.should_see(marker="confirm-add")           # the amount step of that food


async def test_an_unknown_barcode_opens_the_form_filled_in(seeded, user, monkeypatch):
    db, _ = seeded

    def lookup(code):
        result = importer.ImportResult(name="Scanned kwark", brand="Milbona",
                                       source="off", product_id=code)
        result.values["energy_kcal"] = 55
        return result
    monkeypatch.setattr(importer, "barcode_lookup", lookup)
    at_ah(monkeypatch)
    ah_extras(monkeypatch, 6, 1.59, 200)
    await user.open("/library")
    user.find(marker="tile-scan").click()
    await user.should_see(marker="scan-typed")
    user.find(marker="scan-typed").type(CODE)
    user.find(marker="scan-lookup").click()
    await user.should_see("Confirm scanned food")
    assert db.food_by_product_id("off", CODE) is None       # nothing saved before you confirm
    user.find(marker="food-save").click()
    food = db.food_by_product_id("off", CODE)
    assert (food["serving_grams"], food["price"], food["price_grams"]) == (6, 1.59, 200)


async def test_the_phone_has_a_scan_button_beside_add_product(seeded, user):
    """Foods on a phone: scanning is one tap away, not only in the menu."""
    await user.open("/library")
    user.find(marker="foods-scan").click()
    await user.should_see(marker="scan-typed")


async def test_the_filter_chips_say_which_one_is_on(seeded, user):
    await user.open("/library")
    on, = user.find(marker="foods-only-all").elements
    assert on.props["aria-pressed"] == "true"
    user.find(marker="foods-only-meal").click()
    await user.should_not_see("Banana")
    on, = user.find(marker="foods-only-meal").elements
    off, = user.find(marker="foods-only-all").elements
    assert on.props["aria-pressed"] == "true" and off.props["aria-pressed"] == "false"


async def test_an_estimated_scan_opens_the_form_as_an_estimate(seeded, user, monkeypatch):
    db, _ = seeded
    off(monkeypatch)
    at_ah(monkeypatch, products={})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(chat, "_client", lambda: Scripted(filled_in(BEER)))
    await user.open("/library")
    user.find(marker="tile-scan").click()
    await user.should_see(marker="scan-typed")
    user.find(marker="scan-typed").type(CODE)
    user.find(marker="scan-lookup").click()
    await user.should_see("Confirm scanned food")
    await user.should_see("Claude's estimate")
    box, = user.find("This is just an estimate").elements
    assert box.value is True
    assert db.food_by_product_id("off", CODE) is None       # nothing saved before you confirm
    user.find(marker="food-save").click()
    food = db.food_by_product_id("off", CODE)
    assert food["is_estimate"] == 1 and food["energy_kcal"] == 42
    assert food["alcohol_g"] == pytest.approx(4.0, abs=0.01)


async def test_ahs_label_opens_the_form_checked(seeded, user, monkeypatch):
    db, _ = seeded
    off(monkeypatch)
    at_ah(monkeypatch)
    await user.open("/library")
    user.find(marker="tile-scan").click()
    await user.should_see(marker="scan-typed")
    user.find(marker="scan-typed").type(CODE)
    user.find(marker="scan-lookup").click()
    await user.should_see("Confirm scanned food")
    await user.should_see("Albert Heijn's label")
    box, = user.find("This is just an estimate").elements
    checked, = user.find("I've checked this product's data").elements
    assert box.value is False and checked.value is True
