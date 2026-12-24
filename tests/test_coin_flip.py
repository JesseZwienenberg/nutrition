"""A coin-flip experiment: which days get the change (experiments.flip), the
days with it against the days as usual, the watch's nights, the store, the
page, Home and the verdict's facts."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from nicegui.testing import User

from nutrition import cards, clock, experiments, garmin
from tests.test_sleep import night, nights_in

TODAY = date(2026, 12, 24)


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def coin(start: str = "2026-12-01", end: str = "2026-12-28", seed: int = 7) -> dict:
    return {"id": 1, "name": "No late snack", "start_day": start, "end_day": end,
            "note": "", "food_id": None, "design": "coin_flip", "seed": seed}


# --- which days ------------------------------------------------------------------------
@pytest.mark.parametrize("seed", [0, 1, 7, 12345, 2 ** 31 - 1])
def test_half_the_days_in_pairs_and_never_three_in_a_row(seed):
    on = list(experiments.on_days(coin(seed=seed)).values())
    assert len(on) == 28 and sum(on) == 14
    assert all(on[i] != on[i + 1] for i in range(0, 28, 2))       # one of each pair
    assert all(not (on[i] == on[i + 1] == on[i + 2]) for i in range(26))


def test_a_days_side_never_changes():
    exp = coin()
    first = experiments.on_days(exp)
    longer = experiments.on_days({**exp, "end_day": "2027-01-04"})    # run a week longer
    assert all(longer[d] == side for d, side in first.items())
    assert experiments.on_days(exp) == first                          # the same each time
    assert experiments.flip(7, "2026-12-01", "2026-12-01") == first["2026-12-01"]
    assert len(experiments.on_days(coin(end="2026-12-05"))) == 5      # an odd one out
    # another seed, another order
    assert experiments.on_days(coin(seed=8)) != first


def test_the_other_kind_has_no_such_days():
    plain = {**coin(), "design": "before_after", "seed": None}
    assert not experiments.is_flip(plain) and experiments.on_days(plain) == {}
    assert not experiments.is_flip({"start_day": "2026-12-01"})       # an old row


# --- the comparison --------------------------------------------------------------------
def test_days_with_the_change_against_days_as_usual():
    exp = coin(end="2026-12-20")
    on = experiments.on_days(exp)
    # 300 kcal less on a day with the change; the baseline (before 1 December)
    # is wildly different and must not count
    totals = {d: {"day": d, "energy_kcal": 2500.0 - (300 if with_it else 0) + i % 3}
              for i, (d, with_it) in enumerate(on.items())}
    totals["2026-11-25"] = {"day": "2026-11-25", "energy_kcal": 9000.0}
    goals = {"energy_kcal": {"enabled": 1, "unit": "g", "unhealthy_low": 1500,
                             "healthy_low": 2200, "ideal": 2500, "healthy_high": 2800,
                             "unhealthy_high": 3500}}
    r = experiments.report(exp, totals, goals, today=TODAY)
    assert r.design == "coin_flip" and (r.days_before, r.days_during) == (10, 10)
    kcal = next(row for row in r.rows if row.key == "energy_kcal")
    assert kcal.during - kcal.before == pytest.approx(-300, abs=1.5) and kcal.clear
    running = experiments.report(coin(end="2027-01-11"), totals, goals, today=TODAY)
    assert running.days_before + running.days_during == 20            # up to yesterday


def test_the_night_after_a_day_with_the_change():
    exp = coin(end="2026-12-20")
    on = experiments.on_days(exp)
    nights = []
    for d, with_it in on.items():
        woke = date.fromisoformat(d).toordinal() + 1
        nights.append(night(date.fromordinal(woke).isoformat(), "23:30", "07:00",
                            7.5 if with_it else 6.5))
    rows = experiments.watch_rows(exp, nights, TODAY)
    sleep = rows[0]
    assert (sleep.before, sleep.during) == (6.5, 7.5) and sleep.clear


# --- stored, shown, told ---------------------------------------------------------------
def test_the_seed_is_drawn_once_and_old_experiments_stay_as_they_were(db):
    db.add_experiment("Before and after", "2026-12-01", "2026-12-14")
    db.add_experiment("Coin", "2026-12-15", "2026-12-28", coin_flip=True)
    flipped, plain = db.experiments()
    assert (plain["design"], plain["seed"]) == ("before_after", None)
    assert flipped["design"] == "coin_flip" and 0 <= flipped["seed"] < 2 ** 31
    db.end_experiment(flipped["id"], "2027-01-04")
    assert db.experiments()[0]["seed"] == flipped["seed"]
    db.db.execute("UPDATE experiments SET design = NULL WHERE id = ?", (plain["id"],))
    assert db.experiments()[1]["design"] == "before_after"


def logged(db, first: int, last: int) -> None:
    food = db.upsert_food({"name": "Pasta", "energy_kcal": 150.0, "carbs_g": 30.0})
    for n in range(first, last + 1):
        db.add_entry(f"2026-12-{n:02d}", food, 1500 + 10 * (n % 4))


async def test_the_page_starts_one_and_says_what_today_is(db, user: User):
    await user.open("/experiments")
    user.find(marker="exp-name").type("No late snack")
    user.find(marker="exp-flip").click()
    user.find(marker="exp-create").click()
    await user.should_see("Experiment started")
    exp = db.experiments()[0]
    assert exp["design"] == "coin_flip" and exp["start_day"] == "2026-12-24"
    today = experiments.flip(exp["seed"], "2026-12-24", "2026-12-24")
    await user.should_see(f"Today: {'with the change' if today else 'as usual'} · "
                          f"tomorrow: {'as usual' if today else 'with the change'}")
    await user.should_see("7 of 14 days with the change (filled), picked by a coin "
                          "and fixed from the start.")
    await user.open("/")
    await user.should_see("Experiment · day 1 of 14 · today: "
                          + ("with the change" if today else "as usual"))


async def test_a_finished_one_compares_inside_itself(db, user: User):
    logged(db, 1, 20)
    nights_in(db, range(2, 22))
    db.add_experiment("No late snack", "2026-12-01", "2026-12-20", coin_flip=True)
    await user.open("/experiments")
    await user.should_see("1 Dec to 20 Dec · finished · coin flip")
    await user.should_see("As usual")
    await user.should_see("With the change")
    await user.should_see("Means per fully logged day: 10 with the change, 10 as "
                          "usual, all inside the experiment.")
    await user.should_not_see("Before")
    await user.should_see("Your watch: the night after each day")


def test_the_verdict_is_told_which_days_are_which(db):
    logged(db, 1, 20)
    db.add_experiment("No late snack", "2026-12-01", "2026-12-20", coin_flip=True)
    found = cards.verdict_facts(db, TODAY, db.experiments()[0])
    assert found["enough"] and "baseline" not in found
    assert found["design"]["kind"] == "coin flip"
    assert (found["design"]["days_with_the_change"],
            found["design"]["days_as_usual"]) == (10, 10)
    assert found["fully_logged_days"] == {"as_usual": 10, "with_the_change": 10}
    assert "coin flip" in cards.VERDICT_SYSTEM
    plain = {**db.experiments()[0], "design": "before_after", "seed": None}
    assert "design" not in cards.verdict_facts(db, TODAY, plain)
