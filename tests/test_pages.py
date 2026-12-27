"""NiceGUI smoke tests with the built-in ``user`` fixture (no browser needed).

Every page must render, on a fresh database and on the scenario from
tests/scenario.py, without raising or logging an error.
"""
from __future__ import annotations

import re

import pytest
from nicegui import ui
from nicegui.testing import User
from nicegui.testing.user_interaction import UserInteraction

from nutrition import settings
from nutrition.pages import settings as settings_page
from tests.scenario import day

# url -> a text that page shows when there is data
PAGES = {
    "/": "Healthbar",
    "/today": "Add food",
    "/library": "Chicken breast",
    "/trends": "Trends",
    "/goals": "Goals",
    "/leaderboards": "Leaderboards",
    "/compare": "Compare",
    "/patterns": "Patterns",
    "/plan": "Plan",
    "/diary": "Diary",
    "/alcohol": "Alcohol",
    "/settings": "Your days",
    "/settings/garmin": "Garmin not connected",
    "/settings/days": "Day grade",
    "/settings/body": "Date of birth",
    "/settings/assistant": "Photos for new foods",
    "/settings/cards": "Pattern of the day",
    "/settings/appearance": "Follow my device",
    "/settings/backup": "Download backup",
    "/settings/diagnostics": "Timing logs on",
    "/weight": "Weigh in",
    "/health": "Your watch, your weight and what you drink",
    "/body": "The last seven days",
    "/activities": "Garmin not connected",
    "/sleep": "Garmin not connected",
    "/month": "Month in review",
    "/week": "Weekly review",
    "/experiments": "New experiment",
}


@pytest.mark.parametrize("url", PAGES)
async def test_page_loads_on_a_fresh_database(db, user: User, url):
    await user.open(url)


@pytest.mark.parametrize("url,text", PAGES.items())
async def test_page_loads_with_data(seeded, user: User, url, text):
    await user.open(url)
    await user.should_see(text)


async def test_day_pages_load_with_data(seeded, user: User):
    for url in (f"/today/{day(4)}", f"/today/{day(4)}/insights", f"/today/{day(0)}/insights/planned",
                f"/plan/{day(0)}", f"/plan/{day(0)}/planned"):
        await user.open(url)


async def test_a_page_gets_time_to_show_and_to_lose_something(db, user: User):
    # conftest.patient_pages: NiceGUI's own wait is 0.3 s, too short for a busy runner.
    await user.open("/plan")
    with user:
        late = ui.label("On its way out")
        ui.timer(1, lambda: late.set_text("Here at last"), once=True)
    await user.should_see("Here at last")
    with user:
        ui.timer(1, late.delete, once=True)
    await user.should_not_see("Here at last")


async def test_insights_opens_its_foods_in_plan_a_day(db, user: User):
    eaten = db.upsert_food({"name": "Eaten food", "energy_kcal": 100, "serving_grams": 100})
    later = db.upsert_food({"name": "Planned food", "energy_kcal": 100, "serving_grams": 100})
    db.add_entry(day(4), eaten, 150)
    db.add_entry(day(4), later, 50, planned=True)
    # The page with the planned foods takes those along, the other only what was eaten.
    for end in ("", "/planned"):
        await user.open(f"/today/{day(4)}/insights{end}")
        user.find(marker="open-in-plan").click()
        await user.should_see("Saved plans")
        assert user.back_history[-1] == f"/plan/{day(4)}{end}"
        loaded = [e.text.split()[-1] for e in user.find(ui.label).elements
                  if e.text.startswith("From ")]                       # "From Dec 17's log"
        assert sorted(loaded) == (["log", "plan"] if end else ["log"])
        await user.should_see("Eaten food")
    assert len(db.entries_for_day(day(4), include_planned=True)) == 2      # opening logs nothing


async def test_saved_plans_are_one_row_that_unfolds_on_a_phone(seeded, user: User):
    # They stood above the plan being built: a long scroll on a phone. (The
    # stylesheet shows the row, and folds the list, only where it is narrow.)
    _, ids = seeded

    def folded() -> bool:
        toggle = next(iter(user.find(marker="saved-plans-toggle").elements))
        body = next(e for e in user.find(ui.column).elements if "ph-saved-body" in e.classes)
        opened = "ph-open" in body.classes
        assert toggle.props["aria-expanded"] == ("true" if opened else "false")
        return not opened

    await user.open(f"/plan/{day(0)}")
    await user.should_see("Saved plans (3)")
    assert folded()
    user.find(marker="saved-plans-toggle").click()
    assert not folded()
    user.find(marker="saved-plans-toggle").click()
    assert folded()
    user.find(marker="saved-plans-toggle").click()
    user.find(marker=f'load-plan-{ids["plan_a"]}').click()  # the plan is what he wants to see now
    await user.should_see("Loaded saved plan")
    assert folded()


async def test_insights_of_an_empty_day_has_nothing_to_plan_with(db, user: User):
    await user.open(f"/today/{day(4)}/insights")
    await user.should_not_see(marker="open-in-plan")


@pytest.mark.parametrize("key", ["chicken", "meal_wrap", "wit", "estimate"])
async def test_food_detail_pages_load(seeded, user: User, key):
    _, ids = seeded
    await user.open(f"/food/{ids[key]}")


async def test_today_shows_what_was_logged(seeded, user: User):
    await user.open(f"/today/{day(4)}")
    await user.should_see("Chicken wrap")
    await user.should_see("Hoegaarden")


async def test_another_day_has_a_button_to_today(seeded, user: User):
    # A day opened from Trends or the Diary, or browsed to with the arrows,
    # had only the arrows (one day per tap) to get back to today.
    await user.open(f"/today/{day(4)}")
    await user.should_see("4 days ago")
    await user.should_not_see("Today's totals")
    user.find(marker="go-to-today").click()
    await user.should_see("Today's totals")
    assert user.back_history[-1] == "/today"
    await user.should_not_see(marker="go-to-today")       # none on today itself
    await user.open(f"/today/{day(-2)}")                  # a day ahead has one too
    await user.should_see("In 2 days")
    await user.should_see(marker="go-to-today")


async def test_a_day_not_fully_logged_says_so_at_the_top(seeded, user: User):
    # The message and its button sat with the grade, below every entry on a
    # phone: after adding what was missing, a long scroll down to mark the
    # day complete.
    db, _ = seeded
    db.set_day_partial(day(4), True)
    await user.open(f"/today/{day(4)}")
    await user.should_see("Not fully logged")
    banner = next(iter(user.find(marker="partial-on").elements))
    add_food = next(iter(user.find(marker="add-food").elements))
    assert banner.id < add_food.id                           # above the Add food button
    await user.should_not_see(marker="partial-set")          # no second word on it lower down

    user.find(marker="partial-undo").click()                 # Mark as complete
    await user.should_not_see(marker="partial-on")
    assert not db.is_day_partial(day(4))
    await user.should_see(marker="partial-set")              # the offer is back, with the grade
    user.find(marker="partial-set").click()
    await user.should_see(marker="partial-on")
    assert db.is_day_partial(day(4))


async def test_a_day_not_fully_logged_says_so_even_with_nothing_logged(db, user: User):
    db.set_day_partial(day(4), True)
    await user.open(f"/today/{day(4)}")
    await user.should_see(marker="partial-on")
    await user.open(f"/today/{day(3)}")                     # a day not marked: no word on it
    await user.should_not_see(marker="partial-on")


async def test_the_diary_says_which_days_are_not_fully_logged(seeded, user: User):
    # Such a day looked like any other there, only with few calories and a low grade.
    db, _ = seeded
    await user.open("/diary")
    await user.should_not_see("Not fully logged")
    db.set_day_partial(day(4), True)
    await user.open("/diary")
    await user.should_see("Not fully logged")
    await user.should_see(marker=f"partial-{day(4)}")
    for n in (0, 1, 2, 3, 6, 7, 8):                          # the other logged days: no word on it
        await user.should_not_see(marker=f"partial-{day(n)}")
    db.set_day_partial(day(4), False)                        # Mark as complete
    await user.open("/diary")
    await user.should_not_see("Not fully logged")


async def test_the_diary_has_a_card_per_day(seeded, user: User):
    # With only space between them, the days ran into each other.
    await user.open("/diary")
    cards = list(user.find(marker="diary-day").elements)
    assert len(cards) == 8                                   # the logged days (see scenario.py)
    assert all("ph-card" in card.classes for card in cards)


async def test_weight_card_says_what_was_saved(db, user: User):
    # After Save the form looked exactly as before, as if nothing had happened.
    await user.open("/weight")
    user.find(marker="weight-input").type("82.4")
    user.find(marker="weight-save").click()
    await user.should_see(marker="weight-saved")
    await user.should_see("82.4 kg for today")
    await user.should_not_see(marker="weight-save")
    user.find(marker="weight-change").click()   # the form is back, with that weigh-in
    await user.should_see(marker="weight-save")
    await user.should_not_see(marker="weight-saved")
    assert next(iter(user.find(marker="weight-input").elements)).value == 82.4


async def test_add_sheet_keeps_its_height_for_a_few_search_results(seeded, user: User):
    # A centred sheet that shrank around one result slid under a phone's keyboard.
    _, ids = seeded
    await user.open(f"/today/{day(0)}")
    user.find(marker="add-food").click()
    sheet = next(iter(user.find(marker="add-sheet").elements))
    assert sheet.style["height"] == "88vh"
    user.find(marker="sheet-search").type("pasta")
    await user.should_see(marker=f'sheettile-{ids["estimate"]}')
    assert sheet.style["height"] == "88vh"
    user.find(marker=f'sheettile-{ids["estimate"]}').click()   # the amount step fits its content
    await user.should_not_see(marker="sheet-search")
    assert sheet.style["height"] == "auto"


def _goes_to_the_top(box) -> bool:
    """``box`` brings itself to the top of the screen when it gets the focus, on
    a computer too, 8 px from the edge."""
    from nutrition.core import theme
    return ("ph-to-top" in box.classes
            and ".ph-to-top { scroll-margin-top:8px; }" in theme._CSS
            and any(listener.type == "focus"
                    and "scrollIntoView" in (listener.js_handler or "")
                    and "pointer: coarse" not in listener.js_handler
                    for listener in box._event_listeners.values()))


async def test_the_foods_search_goes_to_the_top_of_the_screen(seeded, user: User):
    # Tapped on a phone, the keyboard covered the foods it found. (The test user
    # runs no JavaScript: this checks that the box carries the script, and that
    # the page goes on far enough below it with just one food found.)
    await user.open("/library")
    box = next(iter(user.find(marker="foods-search").elements))
    assert _goes_to_the_top(box)
    room = box.parent_slot.parent
    assert room.style["min-height"] == "100vh"
    _, ids = seeded
    user.find(marker="foods-search").type("chicken")
    await user.should_see("Chicken breast")
    tile = next(iter(user.find(marker=f'foodtile-{ids["chicken"]}').elements))
    assert room in tile.ancestors()                # what it found is in there too


async def test_settings_is_a_list_of_topics(db, user: User):
    await user.open("/settings")
    for key, topic in settings_page.TOPICS.items():
        link = next(iter(user.find(marker=f"settings-{key}").elements))
        assert link.props["href"] == f"/settings/{key}"
        await user.should_see(topic.title)
    await user.should_not_see(marker="settings-back")
    await user.open("/settings/nothing-here")          # an old or mistyped address
    await user.should_see(marker="settings-garmin")


async def test_every_choice_is_on_one_of_the_topics(db, user: User):
    found = []
    for key in settings_page.TOPICS:
        await user.open(f"/settings/{key}")
        await user.should_see(marker="settings-back")
        marks = {m for e in user.client.elements.values() for m in e._markers}
        found += [c for c in settings.CHOICES
                  if any(m == f"setting-{c}" or m.startswith(f"setting-{c}-") for m in marks)]
    # the two views are switched on their own pages
    assert sorted(found) == sorted(set(settings.CHOICES) - {"today_view", "diary_view"})


async def test_about_you_goes_to_the_top_of_the_screen(db, user: User):
    # On a phone the keyboard covered what was being written, and Save under it.
    await user.open("/settings/assistant")
    assert _goes_to_the_top(next(iter(user.find(marker="about-me").elements)))


async def test_add_sheet_finds_a_variation_by_its_own_name(seeded, user: User):
    # "Inedit" is a variation of Bier: it shows as itself and needs no "Which Bier?".
    _, ids = seeded
    await user.open(f"/today/{day(0)}")
    user.find(marker="add-food").click()
    user.find(marker="sheet-search").type("inedit")
    await user.should_see(marker=f'sheettile-{ids["wit"]}')
    await user.should_see("Bier - Inedit (Wit)")
    await user.should_not_see(marker=f'sheettile-{ids["pils"]}')
    user.find(marker=f'sheettile-{ids["wit"]}').click()
    await user.should_see("How much?")
    await user.should_not_see("Which Bier?")


async def test_add_sheet_shows_a_product_found_by_its_name_once(seeded, user: User):
    _, ids = seeded
    await user.open(f"/today/{day(0)}")
    user.find(marker="add-food").click()
    user.find(marker="sheet-search").type("bier")
    await user.should_see(marker=f'sheettile-{ids["pils"]}')
    await user.should_not_see(marker=f'sheettile-{ids["wit"]}')
    user.find(marker=f'sheettile-{ids["pils"]}').click()
    await user.should_see("Which Bier?")


async def test_foods_page_finds_a_variation_by_its_own_name(seeded, user: User):
    _, ids = seeded
    await user.open("/library")
    user.find(marker="foods-search").type("inedit")
    await user.should_see(marker=f'foodtile-{ids["wit"]}')
    await user.should_see("Bier - Inedit (Wit)")
    await user.should_not_see(marker=f'foodtile-{ids["pils"]}')
    user.find(marker="foods-search").clear()
    user.find(marker="foods-search").type("bier")
    await user.should_see(marker=f'foodtile-{ids["pils"]}')
    await user.should_not_see(marker=f'foodtile-{ids["wit"]}')


async def _scripts_with(user: User, url: str) -> set[str]:
    """The kinds of NiceGUI element whose script comes with a page."""
    html = (await user.http_client.get(url)).text
    return set(re.findall(r'/components/\w+/(\w+)\.js"', html))


@pytest.mark.parametrize("url", PAGES)
async def test_every_page_comes_with_the_script_of_a_pop_up(db, user: User, url):
    # It was fetched at the first tap that opened one. When it didn't arrive
    # then, Add food opened at the bottom of the page instead of over it.
    assert "dialog" in await _scripts_with(user, url)


async def test_add_food_fetches_no_script_at_the_tap(seeded, user: User):
    # On a day without food too: nothing on that page shows a photo yet.
    db, ids = seeded
    db.db.execute("UPDATE foods SET image_path = 'chicken.jpg' WHERE id = ?",
                  (ids["chicken"],))
    url = f"/today/{day(-2)}"
    with_the_page = await _scripts_with(user, url)
    await user.open(url)
    user.find(marker="add-food").click()
    await user.should_see(marker=f'sheettile-{ids["chicken"]}')
    needed = {e.component.name for e in user.client.elements.values() if e.component}
    assert {"dialog", "image"} <= needed
    assert needed <= with_the_page


async def test_a_food_picker_finds_a_variation_by_its_own_name(seeded, user: User):
    _, ids = seeded
    await user.open("/compare")
    user.find("Add a food to compare").click()
    user.find(marker="picker-search").type("inedit")
    await user.should_see(marker=f'pickertile-{ids["wit"]}')
    await user.should_not_see(marker=f'pickertile-{ids["pils"]}')
    user.find(marker=f'pickertile-{ids["wit"]}').click()
    await user.should_not_see("Which Bier?")
    await user.should_see("Bier - Inedit (Wit)")


async def test_leaderboards_what_you_ate_has_all_time(seeded, user: User):
    # 7, 30 and 90 days were all there was. All time has no period before it,
    # so no arrows and no "Left the top".
    await user.open("/leaderboards")
    await user.should_see("last 30 days")
    await user.should_see("places against the 30 days before")
    user.find("All time").click()
    await user.should_see("all time")
    await user.should_not_see("last 30 days")
    await user.should_not_see("places against")
    await user.should_not_see("Left the top")
    user.find("7 days").click()                              # and back again
    await user.should_see("last 7 days")
    await user.should_see("places against the 7 days before")


def _two_beers(db, ids, on: str) -> None:
    """Two beers logged as one product, each with its own values and name, as
    Jesse logs them (20 December: the plan lost the second)."""
    from tests.scenario import nutrients
    db.add_entry_with_nutrients(on, ids["pils"], 330, nutrients(energy_kcal=40, alcohol_g=5),
                                name="Pindapils")
    db.add_entry_with_nutrients(on, ids["pils"], 500, nutrients(energy_kcal=40, alcohol_g=5),
                                name="Hollandse pilsener")


async def test_plan_a_day_loads_every_entry_of_a_food(seeded, user: User):
    db, ids = seeded
    _two_beers(db, ids, day(9))
    await user.open(f"/plan/{day(9)}")
    await user.should_see("Bier - Pindapils")
    await user.should_see("Bier - Hollandse pilsener")
    # put on another day, each comes along with its values and name
    user.find("Add this plan to Today").click()
    beers = sorted((r["name"], r["grams"], r["energy_kcal"], r["planned"])
                   for r in db.entries_for_day(day(0), include_planned=True)
                   if r["base_id"] == ids["pils"])
    assert beers == [("Hollandse pilsener", 500, 200, 1), ("Pindapils", 330, 132, 1)]


async def test_a_line_of_the_plan_goes_alone(seeded, user: User):
    # Two lines of one food: the cross takes out the one it is on.
    from nicegui import ui
    db, ids = seeded
    _two_beers(db, ids, day(9))
    await user.open(f"/plan/{day(9)}")
    # the name is on the pie chart too: take the plan's line
    (line,) = {a for el in user.find("Bier - Hollandse pilsener").elements
               for a in el.ancestors() if "ph-plan-item" in a.classes}
    cross = [b for b in line.descendants()
             if isinstance(b, ui.button) and b.props.get("icon") == "close"]
    UserInteraction(user, set(cross), None).click()
    await user.should_not_see("Bier - Hollandse pilsener")
    await user.should_see("Bier - Pindapils")
