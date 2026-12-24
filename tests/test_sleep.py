"""The Sleep page: the sums (sleep.py) and the page."""
from __future__ import annotations

import json
from datetime import datetime

import pytest
from nicegui.testing import User

from nutrition import clock, garmin, sleep
from nutrition.pages import sleep as page


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def night(day: str, asleep: str, awake: str, hours: float = 7.0, **over) -> dict:
    """``asleep``: "23:30" is the evening before ``day``, "00:30" that morning."""
    evening = f"2026-12-{int(day[8:]) - 1:02d}"
    start_day = evening if asleep >= "12:00" else day
    return {"day": day, "sleep_s": int(hours * 3600), "deep_s": 3600, "light_s": 14400,
            "rem_s": 5400, "awake_s": 1800, "score": 75, "avg_hr": 55.0,
            "awake_count": 2, "hrv": 60.0, "resting_hr": 52,
            "start_local": f"{start_day} {asleep}:00", "end_local": f"{day} {awake}:00",
            **over}


def test_clock_times_average_across_midnight():
    assert sleep.since_noon("2026-12-10 23:30:00") == 11.5
    assert sleep.since_noon("2026-12-11 00:30:00") == 12.5
    assert sleep.since_noon(None) is None and sleep.since_noon("23:30") is None
    assert sleep.clock_time(12.0) == "00:00" and sleep.clock_time(19.25) == "07:15"
    s = sleep.summary([night("2026-12-11", "23:30", "07:00"),
                       night("2026-12-12", "00:30", "08:00")])
    assert sleep.clock_time(s["asleep"]) == "00:00"          # not noon
    assert sleep.clock_time(s["awake"]) == "07:30"


def test_a_summary_leaves_out_what_a_night_does_not_have():
    nights = [night("2026-12-11", "23:00", "07:00", 7.0, score=80, hrv=None),
              night("2026-12-12", "23:30", "06:30", 6.0, score=None, resting_hr=None),
              night("2026-12-13", "23:15", "07:15", 8.0, score=70),
              {"day": "2026-12-14", "sleep_s": None, "hrv": 50.0}]     # HRV, no sleep
    s = sleep.summary(nights)
    assert s["nights"] == 3 and s["avg_sleep_s"] == 7 * 3600
    assert s["avg_score"] == 75.0                                  # of the two that have one
    assert s["avg_hrv"] == pytest.approx((60 + 60 + 50) / 3)
    assert s["avg_resting_hr"] == 52.0
    assert (s["shortest"]["day"], s["longest"]["day"]) == ("2026-12-12", "2026-12-13")
    assert s["asleep_spread_min"] is None                          # under five nights
    assert sleep.summary([])["nights"] == 0 and sleep.summary([])["asleep"] is None


def test_how_regular_from_five_nights():
    times = ["23:00", "23:30", "00:00", "23:30", "23:30"]
    s = sleep.summary([night(f"2026-12-{11 + i}", t, "07:00") for i, t in enumerate(times)])
    assert s["asleep_spread_min"] == pytest.approx(21.2, abs=0.1)
    assert s["awake_spread_min"] == 0
    assert sleep.regular(s["asleep_spread_min"]) == (
        "within about 20 minutes on two nights in three")
    assert sleep.regular(0) == "within about 5 minutes on two nights in three"
    assert sleep.regular(100) == "within about 1.7 hours on two nights in three"
    assert sleep.regular(None) == ""


def test_stages_the_range_and_the_windows():
    nights = [night("2026-12-11", "23:00", "07:00"),
              night("2026-12-12", "23:30", "06:30", deep_s=None),
              night("2026-12-13", "00:30", "08:00", deep_s=7200)]
    shares = sleep.stage_shares(nights)                # the two nights with every stage
    assert [(label, seconds) for label, seconds, _ in shares] == [
        ("Deep", 5400), ("Light", 14400), ("REM", 5400), ("Awake", 1800)]
    assert sum(share for _, _, share in shares) == pytest.approx(1.0)
    assert sleep.stage_shares([nights[1]]) == []
    assert [n["day"] for n in sleep.in_range(nights, "2026-12-12")] == [
        "2026-12-12", "2026-12-13"]
    assert sleep.windows(nights)[2] == ("2026-12-13", 12.5, 20.0)
    odd = night("2026-12-14", "23:00", "07:00", end_local="2026-12-13 22:00:00")
    assert sleep.windows([odd, {"day": "2026-12-15", "start_local": None}]) == []


def test_the_moving_average_is_by_the_calendar():
    points = [(f"2026-12-{d:02d}", float(d)) for d in (1, 2, 3, 4, 20, 21)]
    average = sleep.moving_average(points)
    assert average == [("2026-12-04", 2.5)]            # 4 of 7 days; the 20th has 1
    assert sleep.series([{"day": "2026-12-01", "hrv": None},
                         {"day": "2026-12-02", "hrv": 61}], "hrv") == [("2026-12-02", 61.0)]


def test_a_night_in_a_line():
    assert page.night_line(night("2026-12-11", "23:40", "07:10")) == (
        "23:40 – 07:10 · score 75 · HRV 60 ms · rest 52 bpm · awake 2×")
    assert page.night_line({"day": "2026-12-11", "hrv": 58.0}) == "HRV 58 ms"
    assert page.night_line({"day": "2026-12-11"}) == ""


# --- the page ----------------------------------------------------------------------
def nights_in(db, days: range) -> None:
    sleep_rows, hrv, daily = [], [], []
    for n in days:
        row = night(f"2026-12-{n:02d}", "23:30" if n % 2 else "00:10", "07:00",
                    7.0 + (n % 3) / 2)
        raw = {"raw": json.dumps({})}
        sleep_rows.append({k: row[k] for k in (
            "day", "sleep_s", "deep_s", "light_s", "rem_s", "awake_s", "start_local",
            "end_local", "score", "avg_hr", "awake_count")} | raw)
        hrv.append({"day": row["day"], "last_night_avg": 60.0 + n % 4,
                    "status": "BALANCED", **raw})
        daily.append({"day": row["day"], "active_kcal": 300.0, "resting_kcal": 1900.0,
                      "steps": 8000, "resting_hr": 50 + n % 3, **raw})
    db.save_garmin("garmin_sleep", sleep_rows)
    db.save_garmin("garmin_hrv", hrv)
    db.save_garmin("garmin_days", daily)


async def test_the_page_without_a_watch(db, user: User):
    await user.open("/sleep")
    await user.should_see("Garmin not connected")
    await user.should_not_see("Each night")


async def test_the_page_with_two_weeks_of_nights(db, user: User):
    nights_in(db, range(10, 25))
    await user.open("/sleep")
    for text in ("Each night", "When you slept", "Over time", "Nights",
                 "Sleep a night", "Asleep at", "Awake at", "07:00", "23:51",
                 "Last night", "Night to Wed 23 Dec",
                 "00:10 – 07:00 · score 75 · HRV 60 ms · rest 50 bpm · awake 2×",
                 "Sleep score: 15 nights.", "Show all 15"):
        await user.should_see(text)
    await user.should_see("Averages of 15 nights. You fall asleep within about 20 "
                          "minutes on two nights in three")
    user.find(marker="sleep-all").click()
    await user.should_see("Night to Thu 10 Dec")
    user.find(marker="trend-hrv").click()
    await user.should_see("Overnight HRV: 15 nights.")


async def test_a_range_and_a_few_nights(db, user: User):
    nights_in(db, range(1, 25))
    await user.open("/sleep")
    await user.should_see("Averages of 24 nights.")
    user.find(marker="range-7").click()
    await user.should_see("Averages of 7 nights.")
    await user.should_not_see("Night to Thu 17 Dec")
    await user.should_see("Night to Fri 18 Dec")


async def test_three_nights_say_what_they_cannot_yet(db, user: User):
    nights_in(db, range(22, 25))
    await user.open("/sleep")
    await user.should_see("Averages of 3 nights. How regular your times are shows "
                          "after 5 nights.")
    await user.should_see("The average line starts once 4 of 7 nights in a row have "
                          "a number.")


async def test_body_links_to_it(db, user: User):
    nights_in(db, range(22, 25))
    await user.open("/body")
    await user.should_see("Every night, and when you slept")
