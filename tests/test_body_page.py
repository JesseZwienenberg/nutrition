"""The Body page: the last seven days against the 30 before (sevendays.py),
what the watch recorded in a range (db.garmin_range), the last bite per day,
and the page itself with and without a watch."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from nicegui.testing import User

from nutrition import clock, garmin, garmin_sync, sevendays
from nutrition.pages import body
from tests.scenario import nutrients
from tests.test_garmin import _row, activity, hrv, night, summary

TODAY = date(2026, 12, 20)


@pytest.fixture(autouse=True)
def it_is_20_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 20, 8, 0))


def ago(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


# --- the comparison (pure) ----------------------------------------------------------
def test_the_week_and_the_30_days_before_it():
    week, normal = sevendays.periods(date(2026, 12, 19))
    assert week[0] == "2026-12-13" and week[-1] == "2026-12-19" and len(week) == 7
    assert normal[0] == "2026-11-13" and normal[-1] == "2026-12-12" and len(normal) == 30


def series(week_value: float, normal_values: list[float]) -> tuple:
    week, normal = sevendays.periods(TODAY)
    by_day = {d: week_value for d in week}
    by_day.update(dict(zip(normal, normal_values)))
    return by_day, week, normal


def test_a_week_inside_the_usual_spread_is_as_usual():
    usual = [7.0, 8.0] * 15                      # mean 7.5, sd about 0.51
    c = sevendays.compare(*series(7.7, usual))
    assert c.value == pytest.approx(7.7) and c.normal == pytest.approx(7.5)
    assert (c.days, c.normal_days, c.verdict) == (7, 30, "usual")


def test_a_week_outside_it_is_higher_or_lower():
    usual = [7.0, 8.0] * 15                      # two standard errors of 7 days: 0.38
    assert sevendays.compare(*series(8.0, usual)).verdict == "higher"
    assert sevendays.compare(*series(7.0, usual)).verdict == "lower"


def test_no_normal_before_14_days_and_no_verdict_on_3():
    by_day, week, normal = series(8.0, [7.0, 8.0] * 15)
    few = {d: v for d, v in by_day.items() if d in week or d in normal[:13]}
    c = sevendays.compare(few, week, normal)
    assert c.value == 8.0 and c.normal is None and c.verdict == "" and c.days_to_go == 1
    short = {d: v for d, v in by_day.items() if d in week[:3] or d in normal}
    c = sevendays.compare(short, week, normal)
    assert c.normal == pytest.approx(7.5) and c.days == 3 and c.verdict == ""


def test_days_without_a_number_are_left_out():
    by_day, week, normal = series(8.0, [7.0, 8.0] * 15)
    by_day[week[0]] = None
    c = sevendays.compare(by_day, week, normal)
    assert c.days == 6 and c.value == 8.0
    assert sevendays.compare({}, week, normal).value is None


def test_the_same_every_day_is_as_usual_and_any_other_week_is_not():
    assert sevendays.compare(*series(50.0, [50.0] * 30)).verdict == "usual"
    assert sevendays.compare(*series(51.0, [50.0] * 30)).verdict == "higher"


def test_training_per_sport_and_per_day():
    week = sevendays.days_back(TODAY, 7)
    workouts = [
        {"day": ago(1), "type_key": "running", "name": "x", "duration_s": 1800.0, "kcal": 300.0},
        {"day": ago(3), "type_key": "running", "name": "y", "duration_s": 2400.0, "kcal": 400.0},
        {"day": ago(2), "type_key": "padel", "name": "z", "duration_s": 5400.0, "kcal": None},
        {"day": ago(9), "type_key": "padel", "name": "z", "duration_s": 5400.0, "kcal": 1.0},
    ]
    sports = sevendays.per_sport(workouts, week)
    assert [(s["type_key"], s["sessions"], s["seconds"]) for s in sports] == [
        ("padel", 1, 5400.0), ("running", 2, 4200.0)]
    per_day = sevendays.training_seconds(workouts, [ago(1), ago(2), ago(4)])
    assert per_day == {ago(1): 1800.0, ago(2): 5400.0, ago(4): 0.0}   # a rest day is 0


# --- the queries -----------------------------------------------------------------------
def watch(db, days: int) -> None:
    """``days`` days of watch records up to today, a run every third day."""
    span = [ago(n) for n in range(days)]
    db.save_garmin("garmin_days", [_row(garmin.day_row, summary(d)) for d in span])
    db.save_garmin("garmin_sleep", [_row(garmin.sleep_row, night(d)) for d in span])
    db.save_garmin("garmin_hrv", [_row(garmin.hrv_row, hrv(d)) for d in span])
    db.save_garmin("garmin_workouts", [
        _row(garmin.workout_row, activity(100 + n, f"{d} 18:00:00"))
        for n, d in enumerate(span) if n % 3 == 0])


def test_what_the_watch_recorded_in_a_range(db):
    watch(db, 5)
    session = activity(10, f"{ago(1)} 07:20:00", "multi_sport", isParent=True)
    part = activity(11, f"{ago(1)} 07:40:00", "running", parentId=10)
    db.save_garmin("garmin_workouts", [_row(garmin.workout_row, a) for a in (session, part)])
    got = db.garmin_range(ago(2), ago(0))
    assert [r["day"] for r in got["days"]] == [ago(2), ago(1), ago(0)]
    assert got["days"][0]["steps"] == 5000 and "raw" not in got["days"][0]
    assert [r["day"] for r in got["sleep"]] == [ago(2), ago(1), ago(0)]
    assert got["hrv"][-1]["last_night_avg"] == 58
    assert [w["activity_id"] for w in got["workouts"]] == [10, 100]   # the part is inside
    assert [p["activity_id"] for p in got["workouts"][0]["parts"]] == [11]
    assert db.garmin_range("2026-01-01", "2026-01-31") == {
        "days": [], "sleep": [], "hrv": [], "workouts": []}


def food(db) -> int:
    return db.upsert_food({"name": "Rijst", **nutrients(energy_kcal=100, carbs_g=20,
                                                        protein_g=5)})


def test_the_last_bite_per_day(db):
    rice = food(db)
    for day, times in ((ago(1), ["08:10", "21:45", "13:00"]), (ago(2), ["19:00", None]),
                       (ago(3), [None]), (ago(4), ["20:00"])):
        for at in times:
            db.set_entry_time(db.add_entry(day, rice, 100), at)
    db.set_day_partial(ago(4), True)
    assert db.last_bites(ago(7), ago(0)) == {ago(1): "21:45", ago(2): "19:00"}


def test_a_bite_after_midnight_is_the_last_one(db, monkeypatch):
    monkeypatch.setattr(clock, "_day_end_hours", 4.0)
    rice = food(db)
    for at in ("23:10", "00:40", "12:00"):
        db.set_entry_time(db.add_entry(ago(1), rice, 100), at)
    assert db.last_bites(ago(1), ago(1)) == {ago(1): "00:40"}


# --- the rows of the page ---------------------------------------------------------------
def test_burned_is_resting_plus_active():
    assert body.burned({"resting_kcal": 1700.0, "active_kcal": 450.0}) == 2150.0
    assert body.burned({"resting_kcal": 1700.0, "active_kcal": None}) == 1700.0
    assert body.burned({"resting_kcal": None, "active_kcal": None}) is None


def test_nights_end_today_and_days_yesterday(db):
    watch(db, 40)
    got = db.garmin_range(ago(37), ago(0))
    rows = {r[0]: r[4] for r in body.lines(got, [], {}, TODAY)["watch"]}
    assert rows["sleep"].days == 7 and rows["sleep"].normal_days == 30
    assert rows["sleep"].value == 27000 and rows["sleep"].verdict == "usual"
    assert rows["steps"].days == 7 and rows["steps"].value == 5000
    assert rows["burned"].value == 1500
    # two runs of 40 minutes in the seven days up to yesterday (3 and 6 days
    # ago); a rest day counts as 0
    assert rows["training"].days == 7
    assert rows["training"].value == pytest.approx(2 * 2400.931884765625 / 7)


def test_alcohol_is_in_glasses_a_week_and_the_last_bite_a_time(db):
    totals = [{"day": ago(n), "energy_kcal": 2500.0, "carbs_g": 300.0, "protein_g": 150.0,
               "alcohol_g": 10.0 if n % 2 else 0.0} for n in range(1, 38)]
    bites = {ago(n): "21:30" for n in range(1, 38)}
    rows = {r[0]: r for r in body.lines(
        {"days": [], "sleep": [], "hrv": [], "workouts": []}, totals, bites, TODAY)["food"]}
    key, label, show, unit, compared, noun = rows["alcohol"]
    assert unit == "glasses a week" and show(compared.value) == "4.0"   # 4 of 7 days
    assert rows["last-bite"][2](rows["last-bite"][4].value) == "21:30"
    assert rows["eaten"][4].verdict == "usual"


# --- the page -----------------------------------------------------------------------------
async def test_without_a_watch_the_page_says_so_and_shows_the_food(db, user: User):
    rice = food(db)
    for n in range(1, 30):
        db.add_entry(ago(n), rice, 2000 if n > 7 else 3000)
    await user.open("/body")
    await user.should_see("Garmin not connected")
    await user.should_see("The last seven days")
    await user.should_see("Higher than usual: usually 2,000 kcal")
    await user.should_see("No workouts in the last seven days.")
    await user.should_see("No nights from the watch yet.")


async def test_two_days_of_watch_wait_for_a_normal(db, user: User):
    watch(db, 2)
    rice = food(db)
    db.add_entry(ago(1), rice, 2600)
    await user.open("/body")
    await user.should_not_see("Garmin not connected")
    await user.should_see("2 of 7 nights · your normal after 14 more")
    await user.should_see("1 of 7 days · your normal after 14 more")
    await user.should_see("Last night")
    await user.should_see("7 h 30")                       # the night
    await user.should_see("HRV 58 ms · resting 52 bpm")
    await user.should_see("so far")                       # today has no difference
    await user.should_see("+1,100")                       # yesterday: 2,600 eaten, 1,500 burned
    await user.should_see("512 kcal")                     # today's run in the workouts


async def test_a_day_not_fully_logged_gets_no_difference(db, user: User):
    watch(db, 3)
    rice = food(db)
    db.add_entry(ago(1), rice, 900)
    db.set_day_partial(ago(1), True)
    await user.open("/body")
    await user.should_see("not fully logged")
    await user.should_see("nothing logged")               # two days ago
    await user.should_not_see("−600")


async def test_a_month_of_watch_gives_a_verdict(db, user: User):
    watch(db, 40)
    slept_little = [night(ago(n)) | {"sleepTimeSeconds": 18000} for n in range(7)]
    db.save_garmin("garmin_sleep", [_row(garmin.sleep_row, n) for n in slept_little])
    # the normal needs some spread to be a normal
    odd = [night(ago(n)) | {"sleepTimeSeconds": 27000 + (600 if n % 2 else -600)}
           for n in range(7, 37)]
    db.save_garmin("garmin_sleep", [_row(garmin.sleep_row, n) for n in odd])
    await user.open("/body")
    await user.should_see("Lower than usual: usually 7 h 30")
    await user.should_see("Running")
    await user.should_see("2 times")


async def test_home_and_the_menu_lead_to_body(db, user: User):
    await user.open("/")
    await user.should_see(marker="link-body")


async def test_remove_a_workout_and_undo(db, user: User):
    watch(db, 2)                                          # one run, today
    await user.open("/body")
    user.find(marker="remove-workout-100").click()
    await user.should_see("Removed Running")
    await user.should_not_see(marker="workout-100")
    await user.should_see("No workouts in the last 14 days.")
    user.find(marker="undo").click()
    await user.should_see(marker="workout-100")


async def test_activities_count_from_a_day_on(db, user: User):
    watch(db, 7)                                  # runs today, 3 and 6 days ago
    got = db.garmin_range(ago(37), ago(0))

    def training(since: str) -> sevendays.Compared:
        rows = body.lines(got, [], {}, TODAY, since)["watch"]
        return next(r[4] for r in rows if r[0] == "training")

    assert training("").days == 6                 # up to yesterday, rest days as 0
    later = training(ago(3))
    assert later.days == 3                        # the days before are not rest days
    assert later.value == pytest.approx(training("").value)      # 1 run in 3, 2 in 6
    assert training(ago(0)).value is None
    steps = {r[0]: r[4].days for r in body.lines(got, [], {}, TODAY, ago(3))["watch"]}
    assert steps["steps"] == 6 and steps["sleep"] == 7           # not affected

    garmin_sync.set_count_from(db, ago(3))
    await user.open("/body")
    await user.should_see("Counted from Thu 17 Dec, the day set in Settings.")
    await user.should_see("1 time")
    await user.should_see("not counted")          # the run of six days ago still shows
    await user.should_see(marker="workout-106")
    garmin_sync.set_count_from(db, "")
    await user.open("/body")
    await user.should_see("2 times")
    await user.should_not_see("not counted")
