""""Log today" on a food's page: the amount starts from last time (else one
portion), only Add logs it, and the page's counts follow."""
from __future__ import annotations

from datetime import date

from nicegui.testing import User

TODAY = date.today().isoformat()


def _grams_value(user: User) -> float:
    return next(iter(user.find(marker="log-today-grams").elements)).value


def _today(db, food_id: int) -> list[dict]:
    return [r for r in db.entries_for_day(TODAY) if r["food_id"] == food_id]


async def test_log_today_starts_from_last_time_and_adds_on_add(seeded, user: User):
    db, ids = seeded
    last = db.last_grams(ids["chicken"])
    before = len(_today(db, ids["chicken"]))
    await user.open(f'/food/{ids["chicken"]}')
    user.find(marker="food-log-today").click()
    await user.should_see("Log today")
    assert _grams_value(user) == last
    assert len(_today(db, ids["chicken"])) == before      # nothing yet
    user.find(marker="log-today-grams").clear().type("175")
    user.find(marker="log-today-add").click()
    await user.should_see("Added 175 g of Chicken breast to today")
    rows = _today(db, ids["chicken"])
    assert len(rows) == before + 1 and rows[-1]["grams"] == 175


async def test_a_food_never_logged_starts_at_one_portion(seeded, user: User):
    db, _ = seeded
    new = db.upsert_food({"name": "Toblerone", "serving_grams": 35, "energy_kcal": 535})
    await user.open(f"/food/{new}")
    user.find(marker="food-log-today").click()
    await user.should_see("Never")                       # never eaten yet
    await user.should_see("Log today")
    assert _grams_value(user) == 35
    await user.should_see("= 187 kcal")
    user.find(marker="log-today-add").click()
    await user.should_see("Added 35 g of Toblerone to today")
    await user.should_see("Today")                       # the tiles follow at once
    await user.should_not_see("Never")


async def test_the_amount_buttons_work_as_in_the_add_sheet(seeded, user: User):
    db, _ = seeded
    kiwi = db.upsert_food({"name": "Kiwi", "serving_grams": 75, "energy_kcal": 58})
    await user.open(f"/food/{kiwi}")
    user.find(marker="food-log-today").click()
    await user.should_see("= 44 kcal")
    user.find(marker="amount-double").click()
    assert _grams_value(user) == 150
    await user.should_see("= 87 kcal")
    user.find(marker="amount-triple").click()            # what is there, times 3
    assert _grams_value(user) == 450
    user.find(marker="amount-third").click()
    user.find(marker="amount-half").click()
    assert _grams_value(user) == 75
    user.find(marker="amount-double").click()
    user.find(marker="amount-one").click()               # back to one portion
    assert _grams_value(user) == 75
    user.find(marker="amount-double").click()
    user.find(marker="log-today-add").click()
    await user.should_see("Added 150 g of Kiwi to today")
    assert [r["grams"] for r in _today(db, kiwi)] == [150]


async def test_one_portion_more_or_less(seeded, user: User):
    db, _ = seeded
    kiwi = db.upsert_food({"name": "Kiwi", "serving_grams": 75, "energy_kcal": 58})
    await user.open(f"/food/{kiwi}")
    user.find(marker="food-log-today").click()
    await user.should_see("= 44 kcal")
    user.find(marker="portion-more").click()
    user.find(marker="portion-more").click()
    assert _grams_value(user) == 225
    user.find(marker="portion-less").click()
    assert _grams_value(user) == 150
    await user.should_see("= 87 kcal")
    for _ in range(3):
        user.find(marker="portion-less").click()
    assert _grams_value(user) == 0                       # never below nothing
    user.find(marker="log-today-add").click()
    await user.should_see("Enter an amount above 0 g")
    assert _today(db, kiwi) == []


async def test_a_slip_is_refused_and_cancel_adds_nothing(seeded, user: User):
    db, ids = seeded
    before = len(_today(db, ids["oats"]))
    await user.open(f'/food/{ids["oats"]}')
    user.find(marker="food-log-today").click()
    user.find(marker="log-today-grams").clear().type("0")
    user.find(marker="log-today-add").click()
    await user.should_see("Enter an amount above 0 g")
    user.find("Cancel").click()
    assert len(_today(db, ids["oats"])) == before


async def test_an_archived_food_has_no_log_today(seeded, user: User):
    _, ids = seeded
    await user.open(f'/food/{ids["archived"]}')
    await user.should_see("Edit")
    await user.should_not_see(marker="food-log-today")
