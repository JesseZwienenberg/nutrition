"""The quick-log page (/quick/): its JSON routes and the files it is made of.
The page's own code is tested in test_quick_js.py."""
from __future__ import annotations

import re
from pathlib import Path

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


def test_the_foods_come_as_today_draws_them(seeded):
    """The photo, the portion, tweaked or not, in Today's order and view (31 December)."""
    db, ids = seeded
    db.db.execute("UPDATE foods SET image_path = 'oats.jpg' WHERE id = ?", (ids["oats"],))
    early = db.add_entry(day(0), ids["wit"], 330)
    db.set_entry_time(early, "07:15")
    meal = db.add_entry_with_components(
        day(0), ids["meal_porridge"], [{"food_id": ids["oats"], "grams": 25}], planned=True)
    today = quick.today_payload(db, day(0))
    first, oats = today["entries"][:2]
    assert (first["id"], first["name"], first["own"]) == (
        early, "Bier - Inedit (Wit)", "Inedit (Wit)")
    serving = db.get_food(ids["oats"])["serving_grams"]
    assert (oats["photo"], oats["serving"], oats["tweaked"]) == (
        "/food-images/oats.jpg", serving, 0)
    (planned,) = [p for p in today["planned"] if p["id"] == meal]
    assert planned["tweaked"] == 1
    goals = db.goals()
    assert today["goals"] == {k: goals[k]["ideal"] if goals[k]["enabled"] else None
                              for k in quick.MACROS}
    assert today["view"] == "list"
    settings.set_value(db, "today_view", "cards")
    assert quick.today_payload(db, day(0))["view"] == "cards"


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


def test_the_search_goes_to_the_top_of_the_screen():
    # Tapped on a phone, the keyboard covered the foods it found. The search sits
    # in .q-find, a screen high, so a short result doesn't pull it back down, and
    # it stops below the status bar (the page draws under it: viewport-fit=cover).
    quick = Path(__file__).parents[1] / "nutrition" / "static" / "quick"
    html = (quick / "index.html").read_text(encoding="utf-8")
    start = html.index('<div class="q-find">')
    block = html[start:html.index("\n  </div>", start)]
    assert 'id="q-search"' in block and 'id="q-tiles"' in block
    css = (quick / "quick.css").read_text(encoding="utf-8")
    assert ".q-find { min-height: 100vh; }" in css
    assert ".q-search { scroll-margin-top: calc(8px + env(safe-area-inset-top)); }" in css
    js = (quick / "quick.js").read_text(encoding="utf-8")
    focus = js.index("$('q-search').addEventListener('focus'")
    assert "scrollIntoView({block: 'start'" in js[focus:focus + 600]


async def test_log_food_on_the_app_icon_opens_the_quick_page(db, user: User):
    await user.open("/settings")
    from nutrition import main
    shortcuts = {s["name"]: s["url"] for s in main.MANIFEST["shortcuts"]}
    assert shortcuts["Log food"] == "/quick/"
    assert main.MANIFEST["start_url"] == "/quick/"         # and so does the app itself


# --- logging from the page (POST /api/quick/entries) ---------------------------------
def _item(food_id, grams=120, n=1, **extra) -> dict:
    # Added yesterday by the phone's clock: a time today at 07:05 UTC lies in
    # the future until then, and the app rightly ignores a time ahead of its
    # own, so the test failed every night before 08:05 Amsterdam (19 December).
    return {"client_id": f"phone-0000-{n:04d}", "food_id": food_id, "grams": grams,
            "day": day(0), "eaten_at": "08:05", "added_at": f"{day(1)}T07:05:09.123Z",
            **extra}


def test_queued_adds_are_logged_with_the_phones_time(seeded):
    db, ids = seeded
    answer = quick.save_entries(db, [_item(ids["banana"]), _item(ids["wit"], 330, n=2)],
                                day(0))
    assert [r["saved"] for r in answer["results"]] == [True, True]
    rows = {e["entry_id"]: e for e in db.entries_for_day(day(0))}
    banana = rows[answer["results"][0]["entry_id"]]
    assert (banana["food_id"], banana["grams"], banana["eaten_at"]) == (ids["banana"], 120, "08:05")
    created = db.db.query_one("SELECT created_at, client_id, planned FROM log_entries "
                              "WHERE id = ?", (banana["entry_id"],))
    assert created == {"created_at": f"{day(1)} 07:05:09", "client_id": "phone-0000-0001",
                       "planned": 0}
    # the answer brings today as it is now, with both adds in it
    assert answer["today"]["day"] == day(0)
    assert {e["id"] for e in answer["today"]["entries"]} >= {
        r["entry_id"] for r in answer["results"]}
    assert answer["today"]["kcal"] == pytest.approx(db.totals_for_day(day(0))["energy_kcal"],
                                                    abs=0.1)


def test_an_add_sent_twice_is_logged_once(seeded):
    db, ids = seeded
    first = quick.save_entries(db, [_item(ids["banana"])])
    before = len(db.entries_for_day(day(0)))
    again = quick.save_entries(db, [_item(ids["banana"]), _item(ids["oats"], 40, n=2)])
    assert again["results"][0] == first["results"][0]          # the same entry
    assert again["results"][1]["saved"] and len(db.entries_for_day(day(0))) == before + 1


def test_two_requests_with_the_same_add_at_once_log_it_once(seeded, monkeypatch):
    """The phone tried again while its first request was still on its way:
    the second one doesn't see the first one's entry yet, and the unique
    index stops it; it runs again and finds it."""
    db, ids = seeded
    quick.save_entries(db, [_item(ids["banana"])])
    real = db.db.query
    blind = {"times": 0}

    def not_yet(sql, params=()):
        if "client_id IN" in sql and not blind["times"]:
            blind["times"] += 1
            return []
        return real(sql, params)
    monkeypatch.setattr(db.db, "query", not_yet)
    answer = quick.save_entries(db, [_item(ids["banana"]), _item(ids["oats"], 40, n=2)])
    assert blind["times"] == 1 and [r["saved"] for r in answer["results"]] == [True, True]
    rows = db.db.query("SELECT client_id FROM log_entries WHERE client_id IS NOT NULL "
                       "ORDER BY client_id")
    assert [r["client_id"] for r in rows] == ["phone-0000-0001", "phone-0000-0002"]


@pytest.mark.parametrize("change, why", [
    ({"grams": 0}, "above 0 g"), ({"grams": 10_001}, "at most 10 kg"),
    ({"grams": "lots"}, "no food or amount"), ({"food_id": None}, "no food or amount"),
    ({"food_id": 99_999}, "no longer in your library"), ({"day": "today"}, "no day"),
    ({"day": day(40)}, "too far from today"), ({"day": day(-3)}, "too far from today"),
])
def test_a_bad_add_is_refused_with_the_reason(seeded, change, why):
    db, ids = seeded
    before = len(db.entries_for_day(day(0)))
    answer = quick.save_entries(db, [{**_item(ids["banana"]), **change},
                                     _item(ids["oats"], 40, n=2)])
    refused, saved = answer["results"]
    assert refused["client_id"] == "phone-0000-0001" and not refused["saved"]
    assert why in refused["reason"]
    assert saved["saved"] and len(db.entries_for_day(day(0))) == before + 1


def test_a_food_archived_in_the_meantime_is_refused(seeded):
    db, ids = seeded
    db.archive_food(ids["banana"])
    (result,) = quick.save_entries(db, [_item(ids["banana"])])["results"]
    assert not result["saved"] and "no longer in your library" in result["reason"]


def test_a_time_that_is_not_a_time_is_left_out(seeded):
    db, ids = seeded
    answer = quick.save_entries(db, [_item(ids["banana"], eaten_at="25:99",
                                           added_at=f"{day(-1)}T07:00:00Z")])
    (entry,) = [e for e in answer["today"]["entries"]
                if e["id"] == answer["results"][0]["entry_id"]]
    assert entry["eaten_at"] is None                 # not known, never invented
    created = db.db.query_one("SELECT created_at FROM log_entries WHERE id = ?",
                              (entry["id"],))["created_at"]
    assert created <= quick.datetime.now(quick.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@pytest.mark.parametrize("items", [None, "x", [None, 3], [{"client_id": "a"}],
                                   [{"client_id": "../../etc", "food_id": 1}]])
def test_nonsense_is_ignored(db, items):
    answer = quick.save_entries(db, items)
    assert answer["results"] == [] and answer["today"]["day"] == clock.today_iso()


def test_the_limit_is_the_add_sheets():
    from nutrition.pages import today
    assert quick.MAX_GRAMS == today.MAX_ENTRY_GRAMS


async def test_the_entries_route_logs_over_one_connection(seeded, user: User):
    db, ids = seeded
    await user.open("/settings")
    with counting() as seen:
        response = await user.http_client.post(
            "/api/quick/entries", json={"entries": [_item(ids["banana"])], "day": day(0)})
    assert response.status_code == 200 and seen["checkouts"] == 1
    answer = response.json()
    assert answer["results"][0]["saved"] and answer["today"]["day"] == day(0)
    assert (await user.http_client.post("/api/quick/entries", json=[1])).status_code == 422
