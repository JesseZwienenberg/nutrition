"""Online, every database query is a round trip to Neon (tens of milliseconds
from a PC, about ten from Cloud Run). So a page must ask a fixed number of
questions, not one per logged entry, and ask them over one connection.
"""
from __future__ import annotations

from contextlib import contextmanager

import pytest
from nicegui.testing import User
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import Pool

from nutrition.pages import settings as settings_page
from tests.scenario import day


@contextmanager
def counting():
    """Count the SQL statements and connection checkouts made inside the block."""
    seen = {"statements": 0, "checkouts": 0}

    def statement(*_a, **_k):
        seen["statements"] += 1

    def checkout(*_a, **_k):
        seen["checkouts"] += 1

    event.listen(Engine, "before_cursor_execute", statement)
    event.listen(Pool, "checkout", checkout)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", statement)
        event.remove(Pool, "checkout", checkout)


def _calls(db, ids):
    start, end = day(30), day(0)
    return {
        "expanded_entries": lambda: db.expanded_entries(start, end),
        "product_nutrient_breakdowns": lambda: db.product_nutrient_breakdowns(
            start, end, ["energy_kcal", "protein_g", "fat_g"]),
        "food_consumption_grams": lambda: db.food_consumption_grams(ids["lettuce"], start, end),
        "food_log_stats": lambda: db.food_log_stats(ids["lettuce"]),
        "product_cost_breakdown": lambda: db.product_cost_breakdown(start, end),
    }


def _statements(fn) -> int:
    with counting() as seen:
        fn()
    return seen["statements"]


def test_more_entries_do_not_mean_more_queries(seeded):
    db, ids = seeded
    before = {name: _statements(fn) for name, fn in _calls(db, ids).items()}
    for n in range(1, 9):                       # many more entries, half of them meals
        for _ in range(3):
            db.add_entry(day(n), ids["meal_wrap"], 250)
            db.add_entry(day(n), ids["chicken"], 120)
    after = {name: _statements(fn) for name, fn in _calls(db, ids).items()}
    assert after == before


def test_get_foods_reads_several_foods_at_once(seeded):
    db, ids = seeded
    wanted = [ids["chicken"], ids["wit"], ids["meal_wrap"], 99999]
    with counting() as seen:
        found = db.get_foods(wanted)
    assert seen["statements"] == 1
    assert set(found) == {ids["chicken"], ids["wit"], ids["meal_wrap"]}
    for fid, row in found.items():
        assert row == db.get_food(fid)
    assert db.get_foods([]) == {}


def test_breakdowns_match_one_at_a_time(seeded):
    db, _ = seeded
    start, end = day(30), day(0)
    keys = ["energy_kcal", "protein_g", "sodium_mg", "alcohol_g"]
    together = db.product_nutrient_breakdowns(start, end, keys)
    for key in keys:
        assert together[key] == db.product_nutrient_breakdown(start, end, key)


PAGES = ["/", "/today", "/library", "/trends", "/goals", "/leaderboards", "/compare",
         "/patterns", "/plan", "/diary", "/alcohol", "/settings", "/weight", "/health", "/body", "/activities", "/activities/repcounter", "/sleep", "/month", "/week", "/experiments",
         *(f"/settings/{topic}" for topic in settings_page.TOPICS)]


@pytest.mark.parametrize("url", PAGES)
async def test_a_page_uses_one_connection(seeded, user: User, url):
    with counting() as seen:
        await user.open(url)
    assert seen["checkouts"] <= 1, "build pages with main.page(), not ui.page()"
    assert seen["statements"] < 60


async def test_day_and_food_pages_use_one_connection(seeded, user: User):
    _, ids = seeded
    for url in (f"/today/{day(4)}", f"/today/{day(4)}/insights", f"/plan/{day(0)}",
                f"/food/{ids['chicken']}", f"/food/{ids['meal_wrap']}"):
        with counting() as seen:
            await user.open(url)
        assert seen["checkouts"] <= 1, url
        assert seen["statements"] < 60, url
