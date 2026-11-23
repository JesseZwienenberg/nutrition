"""Scanning a barcode: typed number -> a food from the library or a new one."""
from __future__ import annotations

from nutrition import importer

CODE = "8710400280507"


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
    await user.open("/library")
    user.find(marker="tile-scan").click()
    await user.should_see(marker="scan-typed")
    user.find(marker="scan-typed").type(CODE)
    user.find(marker="scan-lookup").click()
    await user.should_see("Confirm scanned food")
    assert db.food_by_product_id("off", CODE) is None       # nothing saved before you confirm
