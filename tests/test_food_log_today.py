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
