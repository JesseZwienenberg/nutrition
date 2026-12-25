"""Scale jumps explained (scalejumps.py): how far a weigh-in is off the trend,
the morning after a day high or low in something, the last jump and how much
of it can be body mass, and the card on the Weight page."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from nicegui.testing import User

from nutrition import body, clock, garmin, scalejumps

TODAY = date(2026, 12, 24)


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def day(back: int) -> str:
    return (TODAY - timedelta(days=back)).isoformat()


def weigh(pairs: list[tuple[int, float]]) -> list[dict]:
    return [{"day": day(back), "weight_kg": kg} for back, kg in pairs]


def eaten(kcal: float = 2500.0, salt: float = 6.0, **over) -> dict:
    return {"energy_kcal": kcal, "salt_g": salt, "carbs_g": kcal / 8,
            "fiber_g": 30.0, "alcohol_g": 0.0, **over}


# --- off the trend -----------------------------------------------------------------
def test_off_the_trend_as_it_stood_before_the_weigh_in():
    weights = weigh([(20, 80.0), (4, 80.0), (3, 80.0), (2, 81.0), (1, 80.5)])
    found = scalejumps.surprises(weights)
    assert [s["day"] for s in found] == [day(3), day(2), day(1)]     # not after 16 days
    flat, jump, after = found
    assert flat["off_kg"] == 0 and flat["change_kg"] == 0
    assert jump["off_kg"] == pytest.approx(1.0) and jump["change_kg"] == pytest.approx(1.0)
    # the trend took a little of the jump along, so the next one is less far off
    assert 0.3 < after["off_kg"] < 0.5 and after["change_kg"] == pytest.approx(-0.5)
    assert after["previous_day"] == day(2) and after["gap_days"] == 1
    assert scalejumps.surprises(weights[:1]) == []


def test_a_morning_needs_the_day_before_fully_logged():
    weights = weigh([(4, 80.0), (3, 80.4), (2, 80.1), (1, 80.3)])
    totals = {day(4): eaten(salt=9.0, alcohol_g=30.0), day(2): eaten()}
    rows = scalejumps.mornings(weights, totals, {day(4): "training"})
    assert [(r["day"], r["salt_g"], r["glasses"], r["kind"]) for r in rows] == [
        (day(3), 9.0, 3.0, "training"), (day(1), 6.0, 0.0, None)]
    assert rows[0]["off_kg"] == pytest.approx(0.4)


# --- the morning after ----------------------------------------------------------------
def many(n: int = 30) -> list[dict]:
    """Mornings where every gram of salt above 6 puts 0.2 kg on the scale."""
    rows = []
    for i in range(n):
        salt = 4.0 + (i % 6)                         # 4 to 9 g
        rows.append({**eaten(2400.0 + 40 * (i % 5), salt), "day": day(n - i),
                     "off_kg": 0.2 * (salt - 6) + 0.05 * ((i % 3) - 1),
                     "glasses": 2.0 if i % 10 == 0 else 0.0,
                     "kind": "training" if i % 2 else "rest"})
    return rows


def test_the_top_third_against_the_bottom_third():
    found = {f.key: f for f in scalejumps.factors(many())}
    salt = found["salt_g"]
    assert (salt.high, salt.low) == ("8.0 g or more", "5.0 g or less")
    assert (salt.after_high, salt.after_low) == (10, 10)
    assert salt.clear and salt.difference[0] == pytest.approx(0.85, abs=0.01)
    assert scalejumps.verdict(salt) == ("0.85 kg heavier the morning after (95% "
                                        "interval +0.72 kg to +0.98 kg).")
    kcal = found["energy_kcal"]
    assert kcal.high == "2,520 kcal or more" and not kcal.clear
    assert scalejumps.verdict(kcal).startswith("No clear difference: ")
    assert "fiber_g" not in found                    # the same every day: no thirds
    assert (found["alcohol"].after_high, found["alcohol"].after_low) == (3, 27)
    assert (found["training"].high, found["training"].low) == ("a training day",
                                                               "a rest day")


def test_too_few_mornings_say_so():
    assert [f.key for f in scalejumps.factors(many()[:8])] == ["alcohol", "training"]
    few = scalejumps.factors(many()[:8])[0]
    assert not few.enough and scalejumps.verdict(few) == (
        "Too early to tell: 1 morning after a drink and 7 after none, and it takes at "
        "least 3 of each.")
    assert scalejumps.factors([]) == []
    assert scalejumps.kg(0.416) == "+0.42 kg" and scalejumps.kg(-0.1) == "−0.10 kg"
    assert scalejumps.kg(0.5, signed=False) == "0.50 kg"


# --- the last jump ----------------------------------------------------------------------
def a_history() -> tuple[list[dict], dict[str, dict]]:
    weights = weigh([(back, 80.0 + (0.1 if back % 2 else 0)) for back in range(30, 1, -1)]
                    + [(1, 80.1), (0, 81.0)])
    totals = {day(back): eaten(2500.0 + 10 * (back % 5), 6.0 + (back % 4) / 4)
              for back in range(60, 1, -1)}
    totals[day(1)] = eaten(3270.0, 11.0, alcohol_g=25.0)
    return weights, totals


def test_how_much_of_a_jump_can_be_body_mass():
    weights, totals = a_history()
    estimate = {"ok": True, "expenditure": 2500.0, "low": 2300.0, "high": 2700.0}
    found = scalejumps.latest(weights, totals, estimate, {day(1): "training"},
                              {day(1): ["padel"]})
    assert (found["day"], found["previous_day"], found["gap_days"]) == (day(0), day(1), 1)
    assert found["change_kg"] == pytest.approx(0.9)
    mass = found["body_mass"]                        # 770 kcal over: a tenth of a kilo
    assert mass["kg"] == pytest.approx(0.1) and mass["eaten"] == 3270
    assert (mass["low"], mass["high"]) == (pytest.approx(0.074, abs=0.001),
                                           pytest.approx(0.126, abs=0.001))
    assert found["rest_kg"] == pytest.approx(0.8)
    before = found["the_day_before"]
    salt = next(r for r in before["eaten"] if r["key"] == "salt_g")
    assert salt["value"] == 11.0 and salt["against"] == "higher"
    assert salt["usual"] == (6.0625, 6.6875)         # the middle half of 56 days
    fiber = next(r for r in before["eaten"] if r["key"] == "fiber_g")
    assert fiber["against"] == "as usual"
    assert (before["glasses"], before["kind"], before["sports"]) == (2.5, "training",
                                                                     ["padel"])


def test_what_it_cannot_say_it_leaves_out():
    weights, totals = a_history()
    no_estimate = scalejumps.latest(weights, totals, {"ok": False, "reason": "x"})
    assert no_estimate["body_mass"] is None and no_estimate["rest_kg"] is None
    del totals[day(1)]                               # yesterday not fully logged
    found = scalejumps.latest(weights, totals,
                              {"ok": True, "expenditure": 2500.0, "low": 2300.0,
                               "high": 2700.0})
    assert found["body_mass"] is None and found["the_day_before"] is None
    assert scalejumps.latest(weights[:1], totals) is None
    assert scalejumps.latest(weigh([(30, 80.0), (0, 81.0)]), totals) is None   # too long ago
    assert scalejumps.usual({day(3): eaten()}, "salt_g", day(1)) is None       # too few days


# --- the page ---------------------------------------------------------------------------
def two_months(db) -> None:
    food = db.upsert_food({"name": "Dagmenu", "energy_kcal": 100.0, "carbs_g": 12.0,
                           "salt_g": 0.25, "fiber_g": 1.2})
    for back in range(45, 0, -1):
        grams = 2400 + 150 * (back % 5)
        db.add_entry(day(back), food, grams)
        db.set_weight(day(back - 1), round(80 + (grams - 2700) / 1000, 1))


async def test_the_card_on_the_weight_page(db, user: User):
    two_months(db)
    await user.open("/weight")
    await user.should_see("Scale jumps")
    await user.should_see("since yesterday, to 79.8 kg")
    await user.should_see("Yesterday against your usual")
    await user.should_see("The morning after, over all your weigh-ins")
    await user.should_see("Salt: 7.1 g or more against 6.4 g or less")
    await user.should_see("heavier the morning after")
    await user.should_see("water and what is still in your gut")


async def test_few_weigh_ins_say_what_is_still_to_come(db, user: User):
    food = db.upsert_food({"name": "Dagmenu", "energy_kcal": 100.0, "salt_g": 0.25})
    for back in (3, 2, 1):
        db.add_entry(day(back), food, 2500)
        db.set_weight(day(back - 1), 80.0 + back / 10)
    await user.open("/weight")
    await user.should_see("Scale jumps")
    await user.should_see("After 9 weigh-ins that follow a fully logged day (now 2)")
    await user.should_see("How much of it can be body mass shows once")


async def test_no_card_on_one_weigh_in(db, user: User):
    db.set_weight(day(0), 80.0)
    await user.open("/weight")
    await user.should_see("Weigh-ins")
    await user.should_not_see("Scale jumps")
