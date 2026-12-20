"""The night after a drink: the watch's night against the evening's glasses."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from nicegui.testing import User

from nutrition import alcoholcurve as ac


def _days(n: int, start: str = "2026-11-01") -> list[str]:
    first = date.fromisoformat(start)
    return [(first + timedelta(days=i)).isoformat() for i in range(n)]


def test_a_night_goes_with_the_evening_before():
    glasses = {"2026-11-01": 3.0, "2026-11-03": 0.0}
    watch = [{"day": "2026-11-01", "hrv": 70.0},      # its evening was not logged
             {"day": "2026-11-02", "hrv": 55.0},      # after 3 glasses
             {"day": "2026-11-03", "hrv": 80.0},      # 2 November not logged: unknown
             {"day": "2026-11-04", "hrv": None}]      # no value that night
    assert ac.pairs(glasses, watch, "hrv") == [(3.0, 55.0)]


def test_a_clear_drop_is_called_one():
    points = [(0.0, 80.0), (0.0, 82.0), (0.0, 78.0), (0.0, 81.0),
              (2.0, 70.0), (3.0, 64.0), (4.0, 61.0), (6.0, 50.0)]
    c = ac.curve(points, "hrv", "Overnight HRV", "ms")
    assert (c.nights, c.drinking) == (8, 4)
    assert [(g.label, g.nights) for g in c.groups] == [
        ("None", 4), ("1–2", 1), ("3–4", 2), ("5+", 1)]
    assert c.groups[0].mean == pytest.approx(80.25)
    assert ac.real(c.after_drinking) and c.after_drinking[0] == pytest.approx(-19.0)
    assert ac.real(c.per_glass) and -6 < c.per_glass[0] < -4
    text = ac.verdict(c)
    assert "19.0 ms lower" in text and "Per glass: -" in text


def test_the_slope_is_least_squares():
    points = [(x, 80 - 5 * x + (0.1 if i % 2 else -0.1))
              for i, x in enumerate([0, 0, 1, 2, 3, 4, 5, 6])]
    b, low, high = ac.slope(points)
    assert b == pytest.approx(-5, abs=0.1) and low < b < high
    assert ac.slope(points[:5]) is None                      # too few nights
    assert ac.slope([(2.0, float(y)) for y in range(8)]) is None   # the same glasses


def test_too_few_nights_says_so():
    c = ac.curve([(0.0, 80.0), (0.0, 79.0), (0.0, 81.0), (3.0, 60.0)],
                 "hrv", "Overnight HRV", "ms")
    assert not c.enough and c.per_glass is None
    assert ac.verdict(c).startswith("Too early to tell: 1 night after a drink and 3 nights")


def test_noise_is_not_called_a_difference():
    points = [(0.0, 80.0), (0.0, 60.0), (0.0, 70.0), (3.0, 82.0), (2.0, 58.0), (4.0, 71.0)]
    c = ac.curve(points, "hrv", "Overnight HRV", "ms")
    assert c.enough and not ac.real(c.after_drinking)
    assert ac.verdict(c).startswith("Too small to tell")


def test_a_trace_of_alcohol_is_a_sober_night():
    c = ac.curve([(0.2, 80.0), (0.6, 70.0)], "hrv", "Overnight HRV", "ms")
    assert c.drinking == 1 and c.groups[0].nights == 1


def _watch(db, nights: dict[str, tuple[float | None, int | None]]) -> None:
    db.save_garmin("garmin_hrv", [
        {"day": d, "last_night_avg": h, "status": None, "raw": json.dumps({})}
        for d, (h, _) in nights.items() if h is not None])
    db.save_garmin("garmin_days", [
        {"day": d, "resting_hr": r, "raw": json.dumps({})}
        for d, (_, r) in nights.items() if r is not None])


def test_watch_nights_has_either_number(db):
    _watch(db, {"2026-11-02": (61.0, None), "2026-11-03": (None, 52),
                "2026-11-04": (70.0, 50)})
    db.save_garmin("garmin_days", [{"day": "2026-11-05", "steps": 9000,
                                    "raw": json.dumps({})}])     # no heart rate: left out
    assert db.watch_nights() == [
        {"day": "2026-11-02", "hrv": 61.0, "resting_hr": None},
        {"day": "2026-11-03", "hrv": None, "resting_hr": 52},
        {"day": "2026-11-04", "hrv": 70.0, "resting_hr": 50}]


async def test_the_alcohol_page_without_a_watch(db, user: User):
    await user.open("/alcohol")
    await user.should_not_see("The night after")


async def test_the_alcohol_page_shows_the_night_after(db, user: User):
    beer = db.upsert_food({"name": "Bier", "energy_kcal": 43, "alcohol_g": 4.0})
    water = db.upsert_food({"name": "Water", "energy_kcal": 0})
    days = _days(9)
    drinks = [0, 0, 0, 0, 2, 3, 4, 6]            # glasses on the first eight evenings
    for day, n in zip(days, drinks):
        db.add_entry(day, water, 250)
        if n:
            db.add_entry(day, beer, n * 250)     # 250 g of 4% is one glass
    hrv = [80.0, 82.0, 78.0, 81.0, 70.0, 64.0, 61.0, 50.0]
    _watch(db, {days[i + 1]: (hrv[i], 50 + drinks[i]) for i in range(8)})
    await user.open("/alcohol")
    await user.should_see("The night after")
    await user.should_see("Overnight HRV")
    await user.should_see("19.0 ms lower")
    await user.should_see("Resting heart rate")
    await user.should_see("No drink · 4×")
