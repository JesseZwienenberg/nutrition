"""The Health page: a line for each of the five health pages (health.py), the
switch between them, and the way there on Home and in the bars."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from nicegui.testing import User

from nutrition import clock, health
from nutrition.core import theme

TODAY = date(2026, 12, 25)
KEYS = ["sleep", "activities", "body", "weight", "alcohol"]


def night(day, sleep_s=None, **more):
    return {"day": f"2026-12-{day:02d}", "sleep_s": sleep_s, **more}


def workout(day, kind="running", seconds=1800):
    return {"day": f"2026-12-{day:02d}", "type_key": kind, "duration_s": seconds}


def named(w):
    return w["type_key"].title()


def test_last_night_and_the_average():
    line = health.sleep_line([night(18, 1), night(24, 6 * 3600),
                              night(25, 7 * 3600 + 720, score=81)], TODAY)
    assert (line.value, line.short) == ("7 h 12", "last night")
    assert line.detail == "Last night · score 81 · 6 h 36 on average over 2 nights"


def test_last_night_not_there_yet():
    line = health.sleep_line([night(23, 6 * 3600), night(24, 7 * 3600)], TODAY)
    assert (line.value, line.short) == ("6 h 30", "average, 7 days")
    assert line.detail == "Average of 2 nights in the last 7 days"
    assert health.sleep_line([night(10, 7 * 3600)], TODAY).value is None
    assert health.sleep_line([], TODAY).detail == health.NOTHING


def test_workouts_of_the_week_from_where_he_counts():
    rows = [workout(2), workout(19), workout(20), workout(24, "padel", 5400)]
    line = health.activities_line(rows, "", TODAY, named)
    assert (line.value, line.unit) == ("3", "workouts")
    assert line.detail == "Last 7 days, 2 h 30 · last: Padel, yesterday"
    assert health.activities_line(rows, "2026-12-20", TODAY, named).value == "2"
    line = health.activities_line(rows[:1], "", TODAY, named)
    assert (line.value, line.detail) == ("0", "Last 7 days · last: Running, 2 Dec")
    assert health.activities_line(rows, "2026-12-25", TODAY, named).value is None


def test_the_resting_heart_rate_of_the_week():
    rows = [night(1, resting_hr=90), night(24, resting_hr=50, hrv=44),
            night(25, resting_hr=53, hrv=None)]
    line = health.body_line(rows, TODAY)
    assert (line.value, line.unit) == ("52", "bpm")
    assert line.detail == "Resting heart rate, 7 days · HRV 44 ms"
    assert health.body_line(rows[:1], TODAY).value is None      # not an old one


def test_the_weight_is_the_trend():
    rows = [{"day": "2026-12-10", "weight_kg": 80.0}, {"day": "2026-12-22", "weight_kg": 78.0}]
    line = health.weight_line(rows, TODAY)
    assert 78.0 < float(line.value) < 80.0
    assert line.detail.startswith("Trend · −")
    assert line.detail.endswith("weighed 3 days ago")
    assert health.weight_line(rows[:1], TODAY).detail == "Trend · weighed 10 Dec"
    assert health.weight_line([], TODAY).value is None


def test_glasses_and_the_days_he_logged():
    line = health.alcohol_line([{"alcohol_g": g} for g in (0, 25.0, None, 0.5)])
    assert (line.value, line.unit) == ("2.5", "glasses")
    assert line.detail == "Last 7 days, on 1 of 4 logged days"
    assert health.alcohol_line([{"alcohol_g": 0}]).value == "0"
    assert health.alcohol_line([]).value is None               # not a dry week


def test_every_health_page_is_in_no_other_menu():
    assert [key for key, *_ in theme.HEALTH] == KEYS
    urls = {url for _key, _icon, url, _label in theme.HEALTH}
    assert not urls & {url for _icon, _label, url in theme._MORE}
    assert "health" in theme._TABS and "trends" not in theme._TABS
    assert "/trends" in {url for _icon, _label, url in theme._MORE}


@pytest.mark.parametrize("key", KEYS)
async def test_each_page_has_the_switch_and_lights_health(db, user: User, key):
    await user.open(f"/{key}")
    for other in KEYS:
        await user.should_see(marker=f"switch-{other}")
    on = {k for k in KEYS if "on" in next(iter(
        user.find(marker=f"switch-{k}").elements)).classes}
    assert on == {key}
    assert "on" in next(iter(user.find(marker="tab-health").elements)).classes
    assert "on" not in next(iter(user.find(marker="tab-more").elements)).classes


async def test_the_page_and_home_lead_to_all_five(db, monkeypatch, user: User):
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 25, 9, 0))
    db.set_weight("2026-12-24", 78.4)
    await user.open("/health")
    for key in KEYS:
        await user.should_see(marker=f"health-{key}")
    await user.should_see("78.4")
    await user.should_see("Trend · weighed yesterday")
    await user.should_see(health.NOTHING)
    await user.should_not_see(marker="switch-sleep")
    await user.open("/")
    await user.should_see(marker="link-health")
    for key in KEYS:
        await user.should_see(marker=f"link-{key}")
    await user.should_see("78.4")
