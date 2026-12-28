"""The day's grade on Today, on the totals pages behind it and in the Diary:
one number whatever the time, the planned foods' grade when nothing is logged
yet, a look that says it is still early, and what a previewed food does to it."""
from __future__ import annotations

import pytest
from nicegui import ui
from nicegui.testing import User

from nutrition import planner, settings
from nutrition.core import theme
from nutrition.nutrients import NUTRIENT_KEYS, THRESHOLDS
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


def _score_of(db, food: int, grams: float) -> str:
    """The grade of a day with nothing but ``grams`` of ``food``."""
    row = db.get_food(food)
    return f"{planner.day_grade({k: row[k] * grams / 100 for k in NUTRIENT_KEYS}, db.goals()).score:.1f}"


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
    color = _shown(user, "day-grade").style["color"]
    await user.open("/diary")
    assert _shown(user, f"grade-{TODAY}").style["color"] == color


async def test_the_diary_has_todays_grade_in_the_same_look(db, food, user: User, at):
    # It was red there at breakfast, while Today had it in grey.
    db.add_entry(TODAY, food, 300)
    db.add_entry(day(1), food, 300)                          # yesterday: as little, and over
    for hhmm, today_color in (("08:00", theme.MUTED), ("20:00", theme.WARN)):
        at(hhmm)
        await user.open("/diary")
        assert _shown(user, f"grade-{TODAY}").style["color"] == today_color
        assert _shown(user, f"grade-{day(1)}").style["color"] == theme.WARN
        await user.should_see(_score(db))                    # the number is the same


async def test_a_previewed_food_shows_what_it_does_to_the_grade(db, food, user: User, at):
    at("08:00")
    db.add_entry(TODAY, food, 300)
    db.add_entry(TODAY, food, 200, planned=True)
    for url, counted in ((f"/today/{TODAY}/insights", 300),
                         (f"/today/{TODAY}/insights/planned", 500)):
        await user.open(url)
        await user.should_not_see(marker="preview-grade")
        _shown(user, "preview-food").set_value(food)         # comes with its portion, 100 g
        before, after = _score_of(db, food, counted), _score_of(db, food, counted + 100)
        assert _shown(user, "grade-before").text == before
        assert _shown(user, "grade-after").text == after
        assert _shown(user, "grade-delta").text == f"(+{float(after) - float(before):.1f})"
        assert _shown(user, "grade-before").style["color"] == theme.MUTED     # still early
        grams = next(e for e in user.find(ui.number).elements if e.props.get("suffix") == "g")
        grams.set_value(1000 - counted)                      # up to a whole day
        assert _shown(user, "grade-after").text == _score_of(db, food, 1000)
        assert _shown(user, "grade-after").style["color"] == theme.GOOD
        assert _shown(user, "day-grade").text == before      # the day's own grade stays as it is
        _shown(user, "preview-food").set_value(None)
        await user.should_not_see(marker="preview-grade")


async def test_a_previewed_food_on_an_empty_day_or_without_goals(db, food, user: User):
    await user.open(f"/today/{TODAY}/insights")
    _shown(user, "preview-food").set_value(food)
    assert _shown(user, "grade-after").text == _score_of(db, food, 100)
    await user.should_not_see(marker="grade-before")         # there was no grade yet
    for key, goal in db.goals().items():
        db.set_goal(key, enabled=False, **{t: goal[t] for t in THRESHOLDS})
    await user.open(f"/today/{TODAY}/insights")
    _shown(user, "preview-food").set_value(food)
    await user.should_see("No goal set")
    await user.should_not_see(marker="preview-grade")


def _grade_with(db, food: int, grams: float):
    """Today's grade with ``grams`` of ``food`` on top of what is logged."""
    rows, row = db.entries_for_day(TODAY), db.get_food(food)
    totals = {k: sum(r[k] or 0 for r in rows) + row[k] * grams / 100 for k in NUTRIENT_KEYS}
    return planner.day_grade(totals, db.goals())


def _texts(element) -> list[str]:
    return [e.text for e in element.descendants() if isinstance(e, ui.label)]


def _grams_box(user: User):
    return next(e for e in user.find(ui.number).elements if e.props.get("suffix") == "g")


async def test_the_grade_card_shows_what_a_previewed_food_does(db, food, user: User, at):
    # Jesse, 19 December: the card at the top stayed as it was, so a previewed
    # food did not say which nutrients it would cost points on.
    at("21:00")
    db.add_entry(TODAY, food, 1000)                          # a whole day that is fine
    chips = db.upsert_food({"name": "Chips", "serving_grams": 50, **nutrients(
        energy_kcal=540, protein_g=6, carbs_g=50, sugar_g=1, fat_g=34, saturated_g=3,
        fiber_g=4, salt_g=8, sodium_mg=3200)})
    await user.open(f"/today/{TODAY}/insights")
    own = _shown(user, "day-grade").text
    await user.should_not_see(marker="card-preview")

    _shown(user, "preview-food").set_value(chips)            # one portion, 50 g
    after = _grade_with(db, chips, 50)
    card = _shown(user, "card-preview")
    assert _texts(card)[0] == "With 50 g Chips"
    assert _shown(user, "grade-after").text == f"{after.score:.1f}"
    assert _shown(user, "day-grade").text == own             # the day's own grade stays
    rows = [_texts(r) for r in user.find(marker="preview-loss").elements]
    assert rows == [[label, "0", "→", f"−{points:.1f}"] for label, points in after.losses
                    if points >= 0.05]
    assert "Salt" in [r[0] for r in rows]
    worse = next(r for r in user.find(marker="preview-loss").elements
                 if _texts(r)[0] == "Salt")
    assert [e for e in worse.descendants() if isinstance(e, ui.label)][-1].style[
        "color"] == theme.WARN

    _grams_box(user).set_value(150)                          # it follows the amount
    assert _texts(_shown(user, "card-preview"))[0] == "With 150 g Chips"
    assert _shown(user, "grade-after").text == f"{_grade_with(db, chips, 150).score:.1f}"
    _shown(user, "preview-food").set_value(None)
    await user.should_not_see(marker="card-preview")
    await user.should_not_see(marker="preview-loss")


async def test_the_grade_card_with_a_preview_on_an_empty_day(db, food, user: User):
    await user.open(f"/today/{TODAY}/insights")
    _shown(user, "preview-food").set_value(food)
    await user.should_see("Log some food to see your grade")
    assert _texts(_shown(user, "card-preview"))[0] == "With 100 g Balanced"
    await user.should_not_see(marker="grade-before")


async def test_a_previewed_product_can_be_another_variation(db, food, user: User):
    # Jesse, 19 December: the preview always took a product's default.
    db.add_entry(TODAY, food, 300)
    cola = db.upsert_food({"name": "Original", "serving_grams": 330, **nutrients(
        energy_kcal=42, carbs_g=10.6, sugar_g=10.6)})
    product = db.create_product("Cola", cola)
    zero = db.add_variation(product, {"name": "Zero", "serving_grams": 250,
                                      **nutrients(energy_kcal=0.3, salt_g=0.02)})
    await user.open(f"/today/{TODAY}/insights")
    picker = _shown(user, "preview-food")
    assert cola in picker.options and zero not in picker.options   # the product, once
    picker.set_value(food)                                   # a food of its own: no choice
    await user.should_not_see(marker="preview-variation")

    picker.set_value(cola)
    variation = _shown(user, "preview-variation")
    assert variation.options == {cola: "Original", zero: "Zero"}
    assert variation.value == cola                           # the default first
    assert _grams_box(user).value == 330
    _grams_box(user).set_value(660)                          # two cans
    assert _shown(user, "grade-after").text == f"{_grade_with(db, cola, 660).score:.1f}"

    variation.set_value(zero)
    assert _grams_box(user).value == 500                     # still two, of the other
    assert _shown(user, "grade-after").text == f"{_grade_with(db, zero, 500).score:.1f}"
    assert _texts(_shown(user, "card-preview"))[0] == "With 500 g Cola - Zero"
    bars_after = [e.text for e in user.find(marker="grade-after").elements]
    assert len(set(bars_after)) == 1                         # the card and the bars agree

    picker.set_value(None)
    await user.should_not_see(marker="preview-variation")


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


async def test_home_shows_todays_grade_as_the_health_bar(seeded, user: User):
    """Home's health bar: the grade of what is logged, out of 100 where the
    rest of the app says it out of 10; the Today card has the calories on its ring and what is left."""
    db, _ = seeded
    from nutrition import planner
    totals = db.totals_for_day(day(0))
    grade = planner.day_grade(totals, planner.day_goals(db.goals(), totals))
    await user.open("/")
    shown, = user.find(marker="home-grade").elements
    assert shown.text == f"{grade.score * 10:.0f}"
    await user.should_see("/100")
    await user.should_see(marker="ring-kcal")
    await user.should_see(marker="home-kcal-left")


async def test_home_has_no_grade_before_anything_is_logged(db, user: User):
    await user.open("/")
    await user.should_not_see(marker="home-grade")
    await user.should_see(marker="health-unknown")
    user.find(marker="bar-health").click()
    await user.should_see("Nothing logged yet")


async def test_the_totals_page_lists_every_cost_grey_while_food_is_to_come(
        db, food, user: User, at):
    """Insights: a row per nutrient that costs points. Before 20:00 what is
    short is "still to come" in grey; from 20:00 the same points are lost."""
    db.add_entry(TODAY, food, 300)
    grade = planner.day_grade(db.totals_for_day(TODAY),
                              planner.day_goals(db.goals(), db.totals_for_day(TODAY)))
    assert grade.short
    at("10:00")
    await user.open(f"/today/{TODAY}/insights")
    await user.should_see(marker="grade-costs")
    still_open = list(user.find(marker="cost-open").elements)
    assert len(still_open) == len(grade.short)
    assert all(e.style["color"] == theme.MUTED for e in still_open)
    await user.should_see("still to come")
    assert "not a miss" in _shown(user, "day-grade-note").text
    at("20:00")
    await user.open(f"/today/{TODAY}/insights")
    await user.should_not_see(marker="cost-open")
    await user.should_not_see("still to come")
    assert len(list(user.find(marker="cost-lost").elements)) == len(grade.losses)


async def test_every_nutrient_with_a_goal_shows_its_five_bands(seeded, user: User):
    db, _ = seeded
    await user.open(f"/today/{TODAY}/insights")
    goals = db.goals()
    from nutrition.nutrients import DISPLAY_NUTRIENTS
    with_goal = [n.key for n in DISPLAY_NUTRIENTS
                 if goals.get(n.key) and goals[n.key]["enabled"]]
    assert with_goal
    for key in with_goal:
        await user.should_see(marker=f"bands-{key}")
        await user.should_see(marker=f"value-{key}")


def test_the_five_zones_of_a_goal():
    from nutrition.ui import goal_zone
    goal = {"unhealthy_low": 50, "healthy_low": 80, "ideal": 100,
            "healthy_high": 120, "unhealthy_high": 150}
    assert [goal_zone(v, goal) for v in (0, 49.9, 50, 79.9, 80, 100, 120, 120.1, 150,
                                         150.1)] == [0, 0, 1, 1, 2, 2, 2, 3, 3, 4]
    only_a_maximum = dict(goal, unhealthy_low=0, healthy_low=0)
    assert goal_zone(0, only_a_maximum) == 2


async def test_each_nutrient_says_its_zone_and_lights_one_band(db, food, user: User, at):
    """The thresholds on a day's totals: a word beside the name and one lit
    band. Before 20:00 what is short is "Still to come", from 20:00 it is low."""
    from nutrition.nutrients import DISPLAY_NUTRIENTS
    from nutrition.ui import ZONE_WORDS, goal_zone
    db.add_entry(TODAY, food, 300)
    totals = db.totals_for_day(TODAY)
    goals = planner.day_goals(db.goals(), totals)
    with_goal = [n.key for n in DISPLAY_NUTRIENTS
                 if goals.get(n.key) and goals[n.key]["enabled"]]
    zones = {k: goal_zone(totals[k], goals[k]) for k in with_goal}
    assert any(z < 2 for z in zones.values()) and any(z == 2 for z in zones.values())

    def word(key: str) -> str:
        chip = _shown(user, f"zone-{key}")
        return [c.text for c in chip.descendants() if getattr(c, "text", "")
                and c.tag != "q-icon"][-1]

    at("10:00")
    await user.open(f"/today/{TODAY}/insights")
    for key, zone in zones.items():
        assert word(key) == ("Still to come" if zone < 2 else ZONE_WORDS[zone]), key
        await user.should_see(marker=f"band-{key}-{zone}-lit")
    at("20:00")
    await user.open(f"/today/{TODAY}/insights")
    for key, zone in zones.items():
        assert word(key) == ZONE_WORDS[zone], key
    out = next(k for k, z in zones.items() if z < 2)
    fine = next(k for k, z in zones.items() if z == 2)
    assert _shown(user, f"value-{out}").style["color"] in (theme.WARN, theme.CAUTION)
    assert _shown(user, f"value-{fine}").style["color"] == theme.INK


def test_still_to_come_names_what_is_short_with_how_much():
    from nutrition.pages.today import still_to_come
    goal = {"enabled": 1, "unhealthy_low": 50, "healthy_low": 80, "ideal": 100,
            "healthy_high": 120, "unhealthy_high": 150}
    totals = {"energy_kcal": 500, "protein_g": 52, "fiber_g": 71.5, "fat_g": 90}
    goals = {k: goal for k in totals}
    # calories are "left" on the card already; fat is within its range by now
    assert still_to_come(totals, goals) == ["protein 28 g", "fiber 8.5 g"]
    assert still_to_come(totals, goals, most=1) == ["protein 28 g"]


async def test_the_summary_on_today_has_kcal_macros_and_what_is_to_come(
        db, food, user: User, at):
    from nutrition.ui import fmt as ui_fmt
    db.add_entry(TODAY, food, 300)
    totals = db.totals_for_day(TODAY)
    goals = planner.day_goals(db.goals(), totals)
    at("10:00")
    await user.open("/today")
    assert _shown(user, "strip-kcal").text == ui_fmt(totals["energy_kcal"], "kcal")
    left = goals["energy_kcal"]["ideal"] - totals["energy_kcal"]
    assert _shown(user, "strip-left").text == ui_fmt(abs(left), "kcal")
    assert _shown(user, "strip-left-word").text == "kcal left"
    for key in ("protein_g", "carbs_g", "fat_g"):        # each against its own goal
        assert _shown(user, f"strip-{key}").text == ui_fmt(totals[key], "g")
        assert _shown(user, f"strip-{key}-goal").text == f'/{ui_fmt(goals[key]["ideal"], "g")} g'
    from nutrition.pages.today import still_to_come
    expected = still_to_come(totals, goals)
    assert expected and _shown(user, "strip-to-come").text == ", ".join(expected)
    at("20:00")                              # from then on it is no longer "to come"
    await user.open("/today")
    await user.should_not_see(marker="strip-to-come")



async def test_the_summary_counts_a_goal_in_percent_at_the_calorie_goal(
        db, food, user: User, at):
    """A protein goal of 15-20 % of calories: on the bar and under "Still to
    come" it is grams at the calorie goal, not at what was eaten so far."""
    from nutrition.ui import fmt as ui_fmt
    from nutrition.nutrients import goal_scale
    db.set_goal("protein_g", unhealthy_low=10, healthy_low=15, ideal=20,
                healthy_high=30, unhealthy_high=35, enabled=True, unit="pct_energy")
    db.add_entry(TODAY, food, 300)
    totals = db.totals_for_day(TODAY)
    kcal_goal = db.goals()["energy_kcal"]["ideal"]
    assert totals["energy_kcal"] < kcal_goal
    per_pct = goal_scale("protein_g", "pct_energy", kcal_goal)   # grams per 1 %
    ideal, healthy_low = 20 * per_pct, 15 * per_pct
    at_this_day = planner.day_goals(db.goals(), totals)["protein_g"]
    assert at_this_day["healthy_low"] <= totals["protein_g"] < healthy_low
    at("10:00")
    await user.open("/today")
    assert _shown(user, "strip-protein_g-goal").text == f'/{ui_fmt(ideal, "g")} g'
    missing = healthy_low - totals["protein_g"]
    assert f"protein {missing:.0f} g" in _shown(user, "strip-to-come").text


async def test_the_summary_says_how_far_over_and_a_macro_without_a_goal(
        db, food, user: User):
    from nutrition.ui import fmt as ui_fmt
    db.add_entry(TODAY, food, 1200)                      # 2,400 of 2,000 kcal
    db.set_goal("fat_g", unhealthy_low=0, healthy_low=0, ideal=70, healthy_high=0,
                unhealthy_high=0, enabled=False)
    totals = db.totals_for_day(TODAY)
    goals = planner.day_goals(db.goals(), totals)
    await user.open("/today")
    over = totals["energy_kcal"] - goals["energy_kcal"]["ideal"]
    assert over > 0
    assert _shown(user, "strip-left").text == ui_fmt(over, "kcal")
    assert _shown(user, "strip-left-word").text == "kcal over"
    assert _shown(user, "strip-carbs_g-goal").text == f'/{ui_fmt(goals["carbs_g"]["ideal"], "g")} g'
    assert _shown(user, "strip-fat_g").text == ui_fmt(totals["fat_g"], "g")
    assert _shown(user, "strip-fat_g-goal").text.strip() == "g"   # no goal to show

def test_week_line_gives_the_grade_and_its_change():
    from nutrition import review
    from nutrition.pages.home import week_line

    def r(whole, before):
        return review.Review(start="2026-12-07", end="2026-12-13", days=7, days_before=7,
                             grade=None, grade_before=None, whole=whole,
                             whole_before=before)
    assert week_line(r(7.8, 7.4)) == ("7.8", ", up 0.4")
    assert week_line(r(6.1, 7.0)) == ("6.1", ", down 0.9")
    assert week_line(r(7.82, 7.78)) == ("7.8", "")        # the same number as shown
    assert week_line(r(7.8, None)) == ("7.8", "")
    assert week_line(r(None, 7.0)) == ("", "")


async def test_home_names_last_weeks_grade_on_the_review_row(db, food, user: User):
    from datetime import date, timedelta
    from nutrition import clock, review
    from nutrition.pages.home import week_line
    await user.open("/")                                   # nothing logged last week
    await user.should_see("what changed and what to try")
    await user.should_not_see(marker="week-grade")
    start, end = review.last_full_week(clock.today())
    first = review.week_before(start)[0]
    monday = date.fromisoformat(first)
    for i in range(14):                                    # two weeks, the later one fuller
        db.add_entry((monday + timedelta(days=i)).isoformat(), food, 300 + 40 * (i // 7))
    totals = {row["day"]: row for row in db.daily_totals_range(first, end)}
    grade, change = week_line(review.build(totals, db.goals(), start, end))
    assert grade and change
    await user.open("/")
    assert _shown(user, "week-grade").text == grade
    assert _shown(user, "week-change").text == change


async def test_home_shows_how_far_a_running_experiment_is(db, user: User):
    from datetime import timedelta
    from nutrition import clock
    today = clock.today()
    db.add_experiment("No cookies on weekdays", (today - timedelta(days=8)).isoformat(),
                      (today + timedelta(days=5)).isoformat())
    await user.open("/")
    await user.should_see("Experiment · day 9 of 14")
    await user.should_see("9/14")
