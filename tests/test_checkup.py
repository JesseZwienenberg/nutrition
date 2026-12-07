"""The library check (nutrition/checkup.py) and the experiment ideas on the
Experiments page: plain arithmetic on the app's own data, no Claude."""
from __future__ import annotations

from nicegui.testing import User

from nutrition import checkup, levers
from nutrition.pages import experiments as exp_page
from tests.scenario import day, nutrients


def _food(id_, name, **values) -> dict:
    return {"id": id_, "name": name, "brand": "", "is_meal": 0, "is_custom": 0,
            "archived": 0, **nutrients(**values)}


def test_findings_are_values_that_do_not_add_up():
    foods = [
        _food(1, "Kwark", energy_kcal=60, protein_g=10, carbs_g=4, fat_g=0.2),     # fine
        _food(2, "Brood", energy_kcal=2500, protein_g=9, carbs_g=45, fat_g=3),      # kJ
        _food(3, "Cola", energy_kcal=42, carbs_g=10.6, sugar_g=12),                 # sugar
        _food(4, "Kaas", energy_kcal=350, protein_g=25, fat_g=27, saturated_g=30),  # sat fat
        _food(5, "Nonsense", energy_kcal=500, protein_g=60, carbs_g=60, fat_g=0),   # > 100 g
        _food(6, "kwark", energy_kcal=60, protein_g=10, carbs_g=4, fat_g=0.2),      # twice
        {**_food(7, "Meal", energy_kcal=9999), "is_meal": 1},                       # skipped
        {**_food(8, "Once", energy_kcal=9999), "is_custom": 1},                     # skipped
    ]
    found = checkup.findings(foods)
    by_food = {}
    for f in found:
        by_food.setdefault(f.food_id, []).append(f.what)
    assert set(by_food) == {2, 3, 4, 5, 6}
    assert "2500 kcal per 100 g" in by_food[2][0]
    assert "sugar" in by_food[3][0] and "saturated" in by_food[4][0]
    assert any("120 g of nutrients" in w for w in by_food[5])
    assert "same name" in by_food[6][0]


def test_a_rounded_label_is_not_flagged():
    # 4*8 + 4*50 + 9*3 = 259, label says 285: within 20 %
    assert checkup.findings([_food(1, "Wrap", energy_kcal=285, protein_g=8,
                                   carbs_g=50, fat_g=3)]) == []


async def test_the_foods_page_shows_what_to_look_at(seeded, user: User):
    db, ids = seeded
    bad = db.upsert_food({"name": "Bad bread", **nutrients(energy_kcal=1046, protein_g=9,
                                                            carbs_g=45, fat_g=3)})
    await user.open("/library")
    await user.should_see(marker="checkup")
    await user.should_see(marker=f"checkup-{bad}")


async def test_no_check_when_everything_adds_up(db, user: User):
    await user.open("/library")
    await user.should_not_see(marker="checkup")


def _history(db, ids, days: int = 30) -> None:
    for n in range(1, days + 1):
        db.add_entry(day(n), ids["chicken"], 100 + 20 * (n % 4))
        db.add_entry(day(n), ids["oats"], 40 + 10 * (n % 3))
        if n % 2:
            db.add_entry(day(n), ids["milk"], 250)


def test_ideas_are_the_biggest_levers(seeded):
    db, ids = seeded
    goals = db.goals()
    assert exp_page.ideas(db, goals, []) == []           # too few logged days
    _history(db, ids)
    chips = db.upsert_food({"name": "Chips", **nutrients(
        energy_kcal=540, carbs_g=50, fat_g=35, saturated_g=3, salt_g=1.5)})
    for n in range(1, 21):                                # far too much, most days
        db.add_entry(day(n), chips, 400)
    found = exp_page.ideas(db, goals, [])
    assert found and found[0].name == "Chips" and found[0].gain > 0
    start, end = day(exp_page.IDEA_DAYS), day(1)
    totals = {r["day"]: r for r in db.daily_totals_range(start, end)}
    expected = [x for x in levers.levers(totals, levers.by_food(
        db.expanded_entries(start, end)), goals) if x.gain >= exp_page.IDEA_MIN_GAIN]
    assert [x.name for x in found] == [x.name for x in expected][:exp_page.IDEAS]
    busy = [{"food_id": chips, "end_day": day(-5)}]       # already being tried
    assert chips not in {x.food_id for x in exp_page.ideas(db, goals, busy)}
    done = [{"food_id": chips, "end_day": day(3)}]         # tried before: fine again
    assert chips in {x.food_id for x in exp_page.ideas(db, goals, done)}


async def test_an_idea_fills_in_the_form(seeded, user: User, monkeypatch):
    db, ids = seeded
    idea = levers.Lever("Oats", ids["oats"], 20, 0.31)
    monkeypatch.setattr(exp_page, "ideas", lambda *a: [idea])
    await user.open("/experiments")
    await user.should_see(marker="exp-ideas")
    await user.should_see("Half as much Oats")
    user.find(marker=f'exp-idea-{ids["oats"]}').click()
    await user.should_see("Following: Oats")
    assert next(iter(user.find(marker="exp-name").elements)).value == "Half as much Oats"
    assert db.experiments() == []                         # nothing started yet
    user.find(marker="exp-create").click()
    await user.should_see("Experiment started")
    (made,) = db.experiments()
    assert made["name"] == "Half as much Oats" and made["food_id"] == ids["oats"]
