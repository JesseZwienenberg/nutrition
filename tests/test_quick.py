"""The quick-log page (/quick/): its JSON routes and the files it is made of.
The page's own code is tested in test_quick_js.py."""
from __future__ import annotations

import re

import pytest
from nicegui.testing import User

from nutrition import clock, quick, settings
from tests.scenario import day
from tests.test_round_trips import counting


# --- what the page gets -------------------------------------------------------------
def test_the_foods_are_the_library_with_every_variation(seeded):
    db, ids = seeded
    payload = quick.foods_payload(db)
    foods = {f["id"]: f for f in payload["foods"]}
    # every variation of a product on its own, named after the product
    assert foods[ids["wit"]]["name"] == "Bier - Inedit (Wit)"
    assert foods[ids["zero"]]["name"] == "Bier - 0.0"
    # archived foods (one-off custom foods are archived too) are not offered
    assert ids["custom"] not in foods and ids["archived"] not in foods
    assert set(foods) == {f["id"] for f in db.foods(include_variations=True)}

    oats = foods[ids["oats"]]
    row = db.get_food(ids["oats"])
    assert oats["kcal"] == pytest.approx(row["energy_kcal"])
    assert oats["protein_g"] == pytest.approx(row["protein_g"], abs=0.01)
    assert (oats["serving"], oats["meal"]) == (row["serving_grams"], 0)
    porridge = foods[ids["meal_porridge"]]
    assert (porridge["meal"], porridge["portion"]) == (1, "bowl")


def test_the_amount_offered_is_the_one_you_had_last_time(seeded):
    db, ids = seeded
    foods = {f["id"]: f for f in quick.foods_payload(db)["foods"]}
    for key in ("oats", "chicken", "banana", "milk", "wrap", "pils"):
        assert foods[ids[key]]["last"] == db.last_grams(ids[key]), key
    assert foods[ids["oats"]]["last"] == 60          # today's, not day(3)'s 40
    assert foods[ids["banana"]]["last"] == 100       # the later of two that day


def test_an_earlier_version_counts_for_its_food(seeded):
    db, ids = seeded
    food = db.get_food(ids["banana"])
    db.upsert_food({**food, "energy_kcal": 95}, ids["banana"], from_day=day(0))
    assert db.get_food(ids["banana"])["energy_kcal"] == 95
    foods = {f["id"]: f for f in quick.foods_payload(db)["foods"]}
    assert foods[ids["banana"]]["last"] == 100       # logged on the version
    assert all(f["id"] != ids["banana"] or f["kcal"] == 95 for f in foods.values())
    assert not any(f["name"] == "Banana" and f["id"] != ids["banana"]
                   for f in foods.values())          # the version is not offered


def test_recent_foods_come_first_as_the_add_sheet_offers_them(seeded):
    db, ids = seeded
    payload = quick.foods_payload(db)
    recent = db.recent_foods(limit=quick.RECENT)
    assert payload["recent"] == [{"id": f["id"], "grams": f["last_grams"]} for f in recent]
    assert payload["recent"][0]["id"] in {f["id"] for f in payload["foods"]}


def test_the_page_follows_the_day_end_and_the_appearance(seeded, monkeypatch):
    db, _ = seeded
    settings.set_value(db, "day_end", "04:00")
    settings.set_value(db, "theme", "dark")
    payload = quick.foods_payload(db)
    assert (payload["day_end"], payload["theme"]) == ("04:00", "dark")
    assert clock.day_end_hours() == 4          # and the server counts days the same way


def test_today_is_what_was_eaten_without_the_planned(seeded):
    db, ids = seeded
    today = quick.today_payload(db, day(0))
    assert today["day"] == day(0)
    assert [(e["food_id"], e["grams"], e["eaten_at"]) for e in today["entries"]] == [
        (ids["oats"], 60, "12:00")]
    totals = db.totals_for_day(day(0))
    assert today["kcal"] == pytest.approx(totals["energy_kcal"], abs=0.1)
    assert today["protein_g"] == pytest.approx(totals["protein_g"], abs=0.1)
    goal = db.goals().get("energy_kcal") or {}
    assert today["goal_kcal"] == (round(goal["ideal"]) if goal.get("enabled") else None)


def test_an_entry_with_its_own_values_counts_with_them(seeded):
    db, ids = seeded
    (wit,) = [e for e in quick.today_payload(db, day(4))["entries"]
              if e["food_id"] == ids["wit"]]
    assert (wit["name"], wit["kcal"]) == ("Bier - Hoegaarden", pytest.approx(165))


@pytest.mark.parametrize("value", ["", "yesterday", "2026-13-01", None])
def test_a_day_that_is_not_a_date_means_today(db, value):
    assert quick.today_payload(db, value)["day"] == clock.today_iso()


def test_more_food_and_entries_do_not_mean_more_queries(seeded):
    db, ids = seeded

    def statements() -> int:
        with counting() as seen:
            quick.foods_payload(db)
            quick.today_payload(db, day(0))
        return seen["statements"]

    settings.get_all(db, fresh=True)
    before = statements()
    for n in range(12):
        fid = db.upsert_food({"name": f"Extra {n}", "energy_kcal": 100 + n})
        db.add_entry(day(0), fid, 50)
        db.add_entry(day(n % 5), ids["meal_wrap"], 200)
    settings.get_all(db, fresh=True)
    assert statements() == before


# --- the routes ---------------------------------------------------------------------
async def test_the_routes_answer_over_one_connection(seeded, user: User):
    db, ids = seeded
    await user.open("/settings")
    for url in ("/api/quick/foods", f"/api/quick/today?day={day(0)}"):
        with counting() as seen:
            response = await user.http_client.get(url)
        assert response.status_code == 200, url
        assert response.headers["cache-control"] == "no-store"
        assert seen["checkouts"] == 1, url
    answer = (await user.http_client.get(f"/api/quick/today?day={day(2)}")).json()
    assert answer["day"] == day(2) and len(answer["entries"]) == 3
    foods = (await user.http_client.get("/api/quick/foods")).json()
    assert ids["oats"] in {f["id"] for f in foods["foods"]}


async def test_the_page_and_its_worker_are_served(db, user: User):
    await user.open("/settings")
    from nutrition import main
    version = main.quick_version()
    assert re.fullmatch(r"[0-9a-f]{12}", version)

    moved = await user.http_client.get("/quick", follow_redirects=False)
    assert moved.status_code in (302, 307) and moved.headers["location"] == "/quick/"

    page = await user.http_client.get("/quick/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    html = page.text
    assert "{{" not in html
    for name in ("quick.css", "quick-core.js", "quick.js"):
        assert f"/static/quick/{name}?v={version}" in html
    from nutrition.core import theme
    assert theme.LIGHT["primary"] in html and theme.DARK["primary"] in html
    assert 'href="/today"' in html                         # back to the full app

    worker = await user.http_client.get("/quick/sw.js")
    assert worker.headers["content-type"].startswith("text/javascript")
    assert worker.headers["cache-control"] == "no-cache"
    assert f"var VERSION = '{version}';" in worker.text
    for name in main.QUICK_FILES:
        if name not in ("index.html", "sw.js"):
            assert (await user.http_client.get(f"/static/quick/{name}")).status_code == 200


async def test_log_food_on_the_app_icon_opens_the_quick_page(db, user: User):
    await user.open("/settings")
    from nutrition import main
    shortcuts = {s["name"]: s["url"] for s in main.MANIFEST["shortcuts"]}
    assert shortcuts["Log food"] == "/quick/"
    assert main.MANIFEST["start_url"] == "/today"          # the app itself as before
