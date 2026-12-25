"""Usual meals: which sets of foods come back around a time of day
(usualmeals.py), and the card on Today that logs one in a tap."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from nicegui.testing import User

from nutrition import clock, settings, usualmeals

FRIDAY = date(2026, 12, 18)
YOGHURT, GRANOLA, BANANA, BREAD, CHEESE, SOUP = range(1, 7)


class Log(list):
    def eat(self, day: date, at: str, *foods, group=None, planned=0) -> None:
        for food in foods:
            self.append({"entry_id": len(self) + 1, "day": day.isoformat(),
                         "eaten_at": at, "base_id": food, "group_id": group,
                         "planned": planned})


def ago(days: int) -> date:
    return FRIDAY - timedelta(days=days)


def foods(meals: list) -> list[list[int]]:
    return [[r["base_id"] for r in m.rows] for m in meals]


def offered(log, at=8.0, today=FRIDAY):
    return usualmeals.usual(log, today.isoformat(), at)


WEEKDAYS = [d for d in range(1, 28) if ago(d).weekday() < 5]
WEEKEND = [d for d in range(1, 28) if ago(d).weekday() >= 5]


def test_foods_that_come_back_together_with_the_last_times_entries():
    log = Log()
    for d in (3, 2, 1):
        log.eat(ago(d), "08:05", YOGHURT, GRANOLA)
    meal, = offered(log)
    assert foods([meal]) == [[YOGHURT, GRANOLA]]
    assert (meal.days, meal.of_days, meal.last_day) == (3, 3, ago(1).isoformat())
    assert [r["entry_id"] for r in meal.rows] == [5, 6]


def test_two_days_are_not_a_habit_and_one_food_is_not_a_meal():
    log = Log()
    for d in (2, 1):
        log.eat(ago(d), "08:05", YOGHURT, GRANOLA)
    for d in (4, 5, 7):
        log.eat(ago(d), "08:05", YOGHURT)
    assert offered(log) == []


def test_logged_one_by_one_is_still_one_sitting():
    log = Log()
    for d in (3, 2, 1):
        log.eat(ago(d), "08:00", YOGHURT)
        log.eat(ago(d), "08:30", GRANOLA)
        log.eat(ago(d), "09:30", BANANA)          # an hour later: something else
    assert foods(offered(log)) == [[YOGHURT, GRANOLA]]


def test_only_around_the_time_he_has_it():
    log = Log()
    for d in (3, 2, 1):
        log.eat(ago(d), "08:00", YOGHURT, GRANOLA)
        log.eat(ago(d), "12:30", BREAD, CHEESE)
    assert foods(offered(log, 9.4)) == [[YOGHURT, GRANOLA]]
    assert offered(log, 10.0) == []
    assert foods(offered(log, 12.0)) == [[BREAD, CHEESE]]


def test_the_whole_meal_rather_than_a_part_of_it():
    log = Log()
    for d in (4, 3, 2, 1):
        log.eat(ago(d), "08:00", YOGHURT, GRANOLA, *([BANANA] if d != 4 else []))
    assert foods(offered(log)) == [[YOGHURT, GRANOLA, BANANA]]


def test_two_different_meals_are_both_offered():
    log = Log()
    for d in (7, 8, 9, 10):
        log.eat(ago(d), "08:00", YOGHURT, GRANOLA)
    for d in (2, 3, 4):
        log.eat(ago(d), "08:00", BREAD, CHEESE)
    assert foods(offered(log)) == [[YOGHURT, GRANOLA], [BREAD, CHEESE]]


def test_a_pair_that_happened_now_and_then_is_not_usual():
    log = Log()
    for d in range(1, 28):
        log.eat(ago(d), "18:00", SOUP, 100 + d)        # always something else with it
    for d in (4, 11, 18):
        log.eat(ago(d), "18:00", BREAD, CHEESE)
    assert offered(log, 18.0) == []


def test_weekdays_and_the_weekend():
    log = Log()
    for d in WEEKDAYS[:5]:
        log.eat(ago(d), "08:00", YOGHURT, GRANOLA)
    for d in WEEKEND[:4]:
        log.eat(ago(d), "08:30", BREAD, CHEESE)
    saturday = FRIDAY + timedelta(days=1)
    assert foods(offered(log)) == [[YOGHURT, GRANOLA]]
    assert foods(offered(log, today=saturday)) == [[BREAD, CHEESE]]


def test_a_habit_that_is_over_is_not_offered():
    log = Log()
    for d in range(16, 24):
        log.eat(ago(d), "08:00", YOGHURT, GRANOLA)
    assert offered(log) == []


def test_variations_of_a_product_are_one_food():
    log = Log()
    for d, kind in ((3, 11), (2, 12), (1, 13)):
        log.eat(ago(d), "08:00", kind, group=7)
        log.eat(ago(d), "08:00", GRANOLA)
    assert foods(offered(log)) == [[13, GRANOLA]]      # the last kind


def test_entries_without_a_time_are_left_out():
    log = Log()
    for d in (3, 2, 1):
        log.eat(ago(d), None, YOGHURT, GRANOLA)
    assert offered(log) == []


def test_after_midnight_belongs_to_the_evening(monkeypatch):
    monkeypatch.setattr(clock, "_day_end_hours", 4)
    log = Log()
    for d in (3, 2, 1):
        log.eat(ago(d), "23:50", BREAD)
        log.eat(ago(d), "00:20", CHEESE)
    assert foods(offered(log, 24.0)) == [[BREAD, CHEESE]]


def test_against_what_is_logged_already():
    log = Log()
    for d in (3, 2, 1):
        log.eat(ago(d), "08:00", YOGHURT, GRANOLA, BANANA)

    def left(*eaten, at="08:10", planned=0):
        now = Log()
        now.eat(FRIDAY, at, *eaten, planned=planned)
        return foods(usualmeals.to_offer(log, now, FRIDAY.isoformat(), 8.5))
    assert left() == [[YOGHURT, GRANOLA, BANANA]]
    assert left(YOGHURT) == [[GRANOLA, BANANA]]               # the rest of it
    assert left(SOUP) == [[YOGHURT, GRANOLA, BANANA]]
    assert left(SOUP, BREAD) == []                            # he has had breakfast
    assert left(SOUP, BREAD, at="02:00") == [[YOGHURT, GRANOLA, BANANA]]
    assert left(YOGHURT, GRANOLA, BANANA, at=None, planned=1) == []


# --- on Today -----------------------------------------------------------------------
@pytest.fixture()
def breakfasts(db, monkeypatch):
    """Three mornings of bread and cheese; it is now Friday 08:20."""
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 18, 8, 20))
    ids = [db.upsert_food({"name": name, "energy_kcal": kcal, "serving_grams": 35})
           for name, kcal in (("Volkorenbrood", 240), ("Jonge kaas", 380))]
    for d in (3, 2, 1):
        for food, grams in zip(ids, (70.0, 20.0 + d)):
            entry = db.add_entry(ago(d).isoformat(), food, grams)
            db.set_entry_time(entry, "08:10")
    return ids


def logged_today(db) -> list[tuple[str, float]]:
    return [(r["name"], r["grams"]) for r in db.entries_for_day(FRIDAY.isoformat())]


async def test_one_tap_logs_the_meal_and_undo_takes_it_out(db, breakfasts, user: User):
    await user.open("/today")
    await user.should_see("Often together around this time")
    await user.should_see("3 of 3 days")
    await user.should_see("Volkorenbrood 70\u00a0g, Jonge kaas 21\u00a0g")
    user.find(marker="usual-add").click()
    await user.should_see("Added 2 lines")
    assert logged_today(db) == [("Volkorenbrood", 70.0), ("Jonge kaas", 21.0)]
    await user.should_not_see(marker="usual-meal")
    user.find(marker="undo").click()
    await user.should_see(marker="usual-meal")
    assert logged_today(db) == []


async def test_not_now_keeps_it_away_for_this_meal(db, breakfasts, monkeypatch, user: User):
    await user.open("/today")
    user.find(marker="usual-away").click()
    await user.should_not_see(marker="usual-meal")
    await user.open("/today")
    await user.should_not_see(marker="usual-meal")
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 19, 8, 20))
    for food in breakfasts:            # Friday too, so that Saturday knows it as well
        db.set_entry_time(db.add_entry(FRIDAY.isoformat(), food, 50), "08:10")
        for d in (4, 7, 8):
            db.set_entry_time(db.add_entry(ago(d).isoformat(), food, 50), "08:10")
    await user.open("/today")
    await user.should_see(marker="usual-meal")


async def test_only_on_today_itself(db, breakfasts, user: User):
    await user.open(f"/today/{ago(1).isoformat()}")
    await user.should_see("Volkorenbrood")
    await user.should_not_see(marker="usual-meal")


def test_the_query_skips_what_he_took_out_of_his_library(db, breakfasts):
    def names():
        return [r["name"] for r in db.eaten_with_time(ago(9).isoformat(),
                                                      ago(1).isoformat())]
    assert len(names()) == 6
    db.archive_food(breakfasts[1])
    assert names() == ["Volkorenbrood"] * 3


def test_a_strange_note_of_not_now_is_nothing():
    from nutrition.pages.today import _away_until
    assert _away_until("", "2026-12-18") == 0
    assert _away_until("2026-12-18 x", "2026-12-18") == 0
    assert _away_until("2026-12-17 11.50", "2026-12-18") == 0
    assert _away_until("2026-12-18 11.50", "2026-12-18") == 11.5
