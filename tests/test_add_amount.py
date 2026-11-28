"""The amount step of the add sheet: it starts at what you had last time, and
+ counts in whole portions."""
from __future__ import annotations

from datetime import date


async def _open_amount(user, db, name: str) -> None:
    await user.open("/today")
    user.find(marker="add-food").click()
    await user.should_see("Browse all")
    user.find(marker="sheet-search").type(name)
    await user.should_see(name)


async def test_plus_adds_exactly_one_portion(seeded, user):
    db, ids = seeded
    # a biscuit of 8.33 g: 2 of them are 16.66 g, stored as 16.7
    db.db.execute("UPDATE foods SET serving_grams = 8.33, name = 'Speculaasje' "
                  "WHERE id = ?", (ids["chicken"],))
    for entry in db.entries_for_range("2000-01-01", "2100-01-01"):
        if entry["food_id"] == ids["chicken"]:
            db.delete_entry(entry["entry_id"])
    await _open_amount(user, db, "Speculaasje")
    user.find(marker=f'sheettile-{ids["chicken"]}').click()
    await user.should_see("How much?")
    for _ in range(4):
        user.find(marker="portion-more").click()
    user.find(marker="confirm-add").click()
    rows = [r for r in db.entries_for_day(date.today().isoformat())
            if r["food_id"] == ids["chicken"]]
    assert [r["grams"] for r in rows] == [41.6]            # 5 x 8.33, not 5.01 portions


async def test_the_amount_starts_at_what_it_was_last_time(seeded, user):
    db, ids = seeded
    db.db.execute("UPDATE foods SET name = 'Speculaasje' WHERE id = ?", (ids["chicken"],))
    db.add_entry("2031-09-01", ids["chicken"], 77)
    await _open_amount(user, db, "Speculaasje")
    user.find(marker=f'sheettile-{ids["chicken"]}').click()
    await user.should_see("How much?")
    user.find(marker="confirm-add").click()
    rows = [r for r in db.entries_for_day(date.today().isoformat())
            if r["food_id"] == ids["chicken"] and r["grams"] == 77]
    assert len(rows) == 1
