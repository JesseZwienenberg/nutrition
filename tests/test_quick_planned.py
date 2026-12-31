"""Planned foods on the quick-log page (30 December 2026): what the phone gets
of the plan, and a tap on Eaten that makes a real entry of the planned one."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from nicegui.testing import User

from nutrition import clock, quick
from tests.scenario import day


def _ahead(n: int) -> str:
    return (date.fromisoformat(day(0)) + timedelta(days=n)).isoformat()


def _plan(db, food_id, grams=100, on=None) -> int:
    return db.add_entry(on or day(0), food_id, grams, planned=True)


def _eaten(entry_id, n=1, **extra) -> dict:
    return {"client_id": f"phone-plan-{n:04d}", "planned_id": entry_id, "day": day(0),
            "eaten_at": "08:05", "added_at": f"{day(1)}T07:05:09.123Z", **extra}


def _row(db, entry_id) -> dict | None:
    return db.db.query_one("SELECT day, grams, planned, eaten_at FROM log_entries WHERE id = ?",
                           (entry_id,))


def _planned(db, on=None) -> dict:
    return {p["id"]: p for p in quick.today_payload(db, on or day(0))["planned"]}


def test_the_phone_gets_the_plan_of_today_and_the_days_after(seeded):
    db, ids = seeded
    today, tomorrow = _plan(db, ids["wit"], 330), _plan(db, ids["oats"], 40, _ahead(1))
    late, past = _plan(db, ids["oats"], 40, _ahead(8)), _plan(db, ids["oats"], 40, day(1))
    before = quick.today_payload(db, day(0))
    plan = _planned(db)
    assert {today, tomorrow} <= set(plan) and not {late, past} & set(plan)
    assert (plan[today]["name"], plan[today]["day"]) == ("Bier - Inedit (Wit)", day(0))
    assert plan[tomorrow]["day"] == _ahead(1)
    oats = db.get_food(ids["oats"])
    assert plan[tomorrow]["kcal"] == pytest.approx(oats["energy_kcal"] * .4, abs=0.1)
    # and it counts nowhere until it is eaten
    assert today not in {e["id"] for e in before["entries"]}
    assert before["kcal"] == pytest.approx(db.totals_for_day(day(0))["energy_kcal"], abs=0.1)


def test_eaten_makes_a_real_entry_of_the_planned_one(seeded):
    db, ids = seeded
    # a meal with its own ingredient amounts: they stay
    entry = db.add_entry_with_components(
        day(0), ids["meal_porridge"], [{"food_id": ids["oats"], "grams": 25}], planned=True)
    kcal = _planned(db)[entry]["kcal"]
    count = db.db.query_one("SELECT COUNT(*) AS n FROM log_entries")["n"]
    answer = quick.save_entries(db, [_eaten(entry)], day(0))
    assert answer["results"] == [{"client_id": "phone-plan-0001", "saved": True,
                                  "entry_id": entry}]
    assert _row(db, entry) == {"day": day(0), "grams": 25, "planned": 0, "eaten_at": "08:05"}
    assert db.db.query_one("SELECT COUNT(*) AS n FROM log_entries")["n"] == count
    (mine,) = [e for e in answer["today"]["entries"] if e["id"] == entry]
    assert mine["kcal"] == pytest.approx(kcal)
    assert entry not in {p["id"] for p in answer["today"]["planned"]}


def test_a_tap_sent_twice_counts_once(seeded):
    db, ids = seeded
    entry = _plan(db, ids["banana"])
    for _ in range(2):
        assert quick.save_entries(db, [_eaten(entry)])["results"][0]["saved"]
    # put back in the plan in the full app: the old tap does not undo that
    db.mark_entry_planned(entry)
    quick.save_entries(db, [_eaten(entry)])
    assert _row(db, entry)["planned"] == 1
    # a new tap does count
    quick.save_entries(db, [_eaten(entry, n=2, eaten_at="13:00")])
    assert _row(db, entry)["planned"] == 0


def test_eaten_in_the_full_app_meanwhile_stays_as_it_is(seeded):
    db, ids = seeded
    entry = _plan(db, ids["banana"])
    db.mark_entry_actual(entry)
    db.set_entry_time(entry, "07:30")
    assert quick.save_entries(db, [_eaten(entry)])["results"][0]["saved"]
    assert _row(db, entry)["eaten_at"] == "07:30"


def test_one_that_left_the_plan_is_refused_and_the_rest_is_logged(seeded):
    db, ids = seeded
    gone, moved, fine = (_plan(db, ids["banana"]) for _ in range(3))
    db.delete_entry(gone)
    db.db.execute("UPDATE log_entries SET day = ? WHERE id = ?", (_ahead(2), moved))
    results = quick.save_entries(db, [
        _eaten(gone), _eaten(moved, n=2), _eaten(fine, n=3), _eaten("x", n=4),
        {"client_id": "phone-plan-0005", "food_id": ids["oats"], "grams": 40, "day": day(0),
         "eaten_at": "08:05"}])["results"]
    saved = {r["client_id"][-1]: r["saved"] for r in results}
    assert saved == {"1": False, "2": False, "3": True, "4": False, "5": True}
    assert {r["reason"] for r in results if not r["saved"]} == {quick.NOT_PLANNED}
    assert _row(db, moved)["planned"] == 1


async def test_the_apps_pages_keep_the_foods_and_the_plan_on_the_phone(db, user: User):
    page = (await user.http_client.get("/today")).text
    assert "localStorage.setItem('quick.' + what" in page
    assert "keep('today', 'day')" in page and "keep('foods', 'foods')" in page
    script = (await user.http_client.get("/static/quick/quick.js")).text
    assert "foods: 'quick.foods', today: 'quick.today'" in script
    assert "foods" in (await user.http_client.get("/api/quick/foods")).json()
    assert clock.today_iso() == (await user.http_client.get("/api/quick/today")).json()["day"]
