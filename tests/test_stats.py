"""The headline numbers and the time range at the top of Alcohol and Patterns."""
from __future__ import annotations

from datetime import timedelta

from nicegui.testing import User

from nutrition import clock


async def test_alcohol_numbers_keep_their_unit_apart(db, user: User):
    beer = db.upsert_food({"name": "Pils", "energy_kcal": 42, "alcohol_g": 3.9})
    oats = db.upsert_food({"name": "Oats", "energy_kcal": 380})
    today = clock.today()
    for i in range(10):
        day = (today - timedelta(days=i)).isoformat()
        db.add_entry(day, oats, 60)
        if i % 2:
            db.add_entry(day, beer, 990)
    await user.open("/alcohol")
    grid, = user.find(marker="stats").elements
    parts = [e for e in grid.descendants() if hasattr(e, "text")]
    of = lambda cls: [e.text for e in parts if cls in e.classes]
    values, units, labels = of("ph-stat-value"), of("ph-stat-unit"), of("ph-stat-label")
    assert labels == ["Total alcohol", "Drinking days", "Avg per drinking day",
                      "Avg per day", "Alcohol-free now", "Longest alcohol-free",
                      "From alcohol"]
    assert values[1] == "5" and units[1] == "of 10"
    assert all(not any(w in v for w in ("glasses", "kcal", "days")) for v in values)
    assert units[0] == "glasses" and units[-1] == "kcal"


async def test_the_range_is_one_row_and_follows_a_tap(db, user: User):
    for page in ("/alcohol", "/patterns"):
        await user.open(page)
        on = [m for m in ("range-7", "range-30", "range-90", "range-365", "range-all")
              if "on" in next(iter(user.find(marker=m).elements)).classes]
        assert len(on) == 1
        user.find(marker="range-7").click()
        seven, = user.find(marker="range-7").elements
        assert "on" in seven.classes and seven.props["aria-pressed"] == "true"
        for m in ("range-30", "range-90", "range-365", "range-all"):
            other, = user.find(marker=m).elements
            assert "on" not in other.classes
