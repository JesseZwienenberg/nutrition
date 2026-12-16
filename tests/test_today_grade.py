"""The day's grade on Today and on the totals pages behind it: one number
whatever the time, the planned foods' grade when nothing is logged yet, and a
look that says it is still early."""
from __future__ import annotations

import pytest
from nicegui.testing import User

from nutrition import planner, settings
from nutrition.core import theme
from nutrition.nutrients import NUTRIENT_KEYS
from tests.scenario import day, nutrients

TODAY = day(0)


@pytest.fixture()
def at(monkeypatch):
    def set_time(hhmm: str) -> None:
        from nutrition import db as db_module
        monkeypatch.setattr(db_module, "_clock", lambda: hhmm)
    return set_time


@pytest.fixture()
def food(db) -> int:
    """100 g is a tenth of a day that is fine for every default goal."""
    return db.upsert_food({"name": "Balanced", "serving_grams": 100, **nutrients(
        energy_kcal=200, protein_g=12, carbs_g=25, sugar_g=2.5, fat_g=7, saturated_g=1.5,
        fiber_g=3, salt_g=0.4, sodium_mg=160)})


def _shown(user: User, marker: str):
    return next(iter(user.find(marker=marker).elements))


def _score(db, *, planned: bool = False) -> str:
    rows = db.entries_for_day(TODAY, include_planned=planned)
    totals = {k: sum(r[k] or 0 for r in rows) for k in NUTRIENT_KEYS}
    return f"{planner.day_grade(totals, db.goals()).score:.1f}"


@pytest.mark.parametrize("formula", planner.FORMULAS)
async def test_the_grade_is_the_same_at_any_time(db, food, user: User, at, formula):
    # The new formula gave nearly every morning a 10 and dropped it at 20:00.
    settings.set_value(db, "grade_formula", formula)
    db.add_entry(TODAY, food, 300)                           # a third of a day
    shown = []
    for hhmm in ("08:00", "19:59", "20:00", "23:30"):
        at(hhmm)
        for url, marker in (("/today", "day-grade"), ("/today", "strip-grade"),
                            (f"/today/{TODAY}/insights", "day-grade")):
            await user.open(url)
            shown.append(_shown(user, marker).text)
    assert set(shown) == {_score(db)} and float(shown[0]) < 7


async def test_a_low_grade_is_calm_until_the_evening(db, food, user: User, at):
    db.add_entry(TODAY, food, 300)
    for hhmm in ("08:00", "19:59"):
        at(hhmm)
        await user.open("/today")
        assert _shown(user, "day-grade-word").text == "so far"
        assert _shown(user, "day-grade").style["color"] == theme.MUTED
        assert _shown(user, "strip-grade").style["color"] == theme.MUTED
        assert _shown(user, "strip-grade-word").text == "grade so far"
        note = _shown(user, "day-grade-note").text
        assert "as if this is all you eat today" in note and "Still to come: calories" in note
    at("20:00")
    await user.open("/today")
    assert _shown(user, "day-grade-word").text in ("Rough day", "Tough day")
    assert _shown(user, "day-grade").style["color"] == theme.WARN
    assert _shown(user, "strip-grade").style["color"] == theme.WARN
    assert _shown(user, "strip-grade-word").text == "grade"
    await user.should_not_see(marker="day-grade-note")


async def test_too_much_already_is_not_made_to_look_calm(db, food, user: User, at):
    db.add_entry(TODAY, food, 300)
    sweets = db.upsert_food({"name": "Sweets", **nutrients(
        energy_kcal=400, carbs_g=95, sugar_g=90)})
    db.add_entry(TODAY, sweets, 120)                         # over the limit for a whole day
    at("10:00")
    await user.open("/today")
    assert _shown(user, "day-grade-word").text == "so far"
    assert _shown(user, "day-grade").style["color"] in (theme.WARN, theme.CAUTION)
    await user.should_see("Sugar")                           # what it costs is listed
    assert "sugar" not in _shown(user, "day-grade-note").text


async def test_planned_foods_have_a_grade_before_anything_is_logged(db, food, user: User, at):
    at("08:00")
    entry = db.add_entry(TODAY, food, 900, planned=True)
    await user.open("/today")
    planned = _score(db, planned=True)
    assert float(planned) >= 7
    assert _shown(user, "day-grade").text == _shown(user, "strip-grade").text == planned
    assert _shown(user, "strip-grade-word").text == "planned grade"
    assert "planned foods; nothing logged yet" in _shown(user, "day-grade-note").text
    await user.should_see(marker="grade-preliminary")
    await user.should_not_see("Log some food to see your grade")
    user.find(marker="day-strip").click()                    # the grade he tapped is there too
    await user.should_see("Insights · with planned foods")
    assert _shown(user, "day-grade").text == planned

    db.add_entry(TODAY, food, 100)                           # breakfast: now it is today's grade
    await user.open("/today")
    assert _shown(user, "day-grade").text == _shown(user, "strip-grade").text == _score(db)
    await user.should_see("With planned foods:")
    db.mark_entry_actual(entry)
    await user.open("/today")
    await user.should_not_see("With planned foods:")


async def test_a_day_ahead_with_only_planned_foods_has_a_grade(db, food, user: User):
    db.add_entry(day(-1), food, 900, planned=True)
    await user.open(f"/today/{day(-1)}")
    assert float(_shown(user, "day-grade").text) >= 7
    await user.should_see(marker="grade-preliminary")


async def test_no_grade_without_any_food(db, user: User):
    await user.open("/today")
    await user.should_see("Log some food to see your grade")
    await user.should_not_see(marker="day-grade")
    await user.should_not_see(marker="strip-grade")
    await user.open(f"/today/{TODAY}/insights")
    await user.should_see("Log some food to see your grade")


async def test_the_totals_pages_show_their_grade(seeded, user: User):
    # Tapping "Today's totals" or "With planned foods" led to pages without one.
    db, _ = seeded
    await user.open("/today")
    user.find(marker="link-insights").click()
    await user.should_see("Nutrients vs. thresholds")
    assert _shown(user, "day-grade").text == _score(db)
    await user.open("/today")
    user.find(marker="link-insights-planned").click()
    await user.should_see("Insights · with planned foods")
    assert _shown(user, "day-grade").text == _score(db, planned=True)
    assert "With your planned foods." in _shown(user, "day-grade-note").text
    await user.open(f"/today/{day(4)}/insights")             # a past day: every nutrient that cost points
    await user.should_not_see(marker="grade-preliminary")
    await user.should_not_see(marker="day-grade-note")
    totals = db.totals_for_day(day(4))
    for label, _ in planner.day_grade(totals, db.goals()).losses:
        await user.should_see(label)
