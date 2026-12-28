"""The tips on the pause screen (tips.py), how they get there, and the hit on
Home's health bar (pages/home_bars.py), with node against a fake browser."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, timedelta

import pytest
from nicegui.testing import User

from nutrition import tips
from nutrition.core import idle
from nutrition.pages import home_bars
from nutrition.trends.data import TrendData

NODE = shutil.which("node")
LAST = date(2026, 12, 27)                 # a Sunday
SALT = {"enabled": 1, "unit": "g", "unhealthy_low": 0, "healthy_low": 0, "ideal": 4,
        "target": 4, "healthy_high": 6, "unhealthy_high": 8}


def trend(days: int, kcal=lambda d: 2000, salt=5.0, grade=lambda d: 7.0) -> TrendData:
    every = [LAST - timedelta(days=n) for n in range(days - 1, -1, -1)]
    return TrendData(
        first_day=every[0].isoformat(), last_day=LAST.isoformat(), goals={"salt_g": SALT},
        totals={d.isoformat(): {"day": d.isoformat(), "energy_kcal": kcal(d), "salt_g": salt}
                for d in every},
        grades={d.isoformat(): grade(d) for d in every})


def test_a_weekday_that_differs():
    found = tips.tips(trend(28, kcal=lambda d: 2700 if d.weekday() == 5 else 2000))
    # 2,700 against an average of 2,100
    assert found[0] == ("in the last 90 days, you ate 29% more on Saturdays than on "
                        "your average day.")


def test_the_grade_the_ranges_and_the_high_score():
    best = "2026-12-08"                                   # a Tuesday
    td = trend(35, grade=lambda d: 9.1 if d.isoformat() == best
               else 8.0 if d.weekday() == 1 else 7.0)
    assert tips.tips(td) == [
        "in the last 90 days, Tuesdays were your best days, with an average grade of 8.2.",
        "in the last 90 days, you were in range for salt on 35 of 35 logged days.",
        "your high score is 9.1, set on 8 December 2026."]
    td = trend(35, salt=7.0)
    assert ("in the last 90 days, you were above your range for salt on 35 of 35 logged "
            "days.") in tips.tips(td)


def test_nothing_from_a_short_or_empty_log():
    assert tips.tips(trend(13, kcal=lambda d: 2700 if d.weekday() == 5 else 2000)) == []
    assert tips.tips(TrendData(first_day=None, last_day=LAST.isoformat(), goals={})) == []


def test_only_the_last_90_days():
    old = LAST - timedelta(days=90)
    td = trend(200, kcal=lambda d: 4000 if d <= old and d.weekday() == 5 else 2000)
    assert not any("you ate" in t for t in tips.tips(td))


def _node(code: str):
    done = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


STORAGE = """
const kept = {};
globalThis.localStorage = {getItem: (k) => k in kept ? kept[k] : null,
                           setItem: (k, v) => { kept[k] = v; }};
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
@pytest.mark.parametrize("found, days_later, shown", [
    (['you ate "more"'], 0, 'Tip: you ate "more"'),
    (["a tip"], 13, "Tip: a tip"),
    (["a tip"], 15, "as it was"),                         # too old
    ([], 0, "as it was"),
    (None, 0, "as it was"),                               # Home was never open here
])
def test_the_pause_screen_shows_a_kept_tip(found, days_later, shown):
    keep = "" if found is None else tips.keep_script(found)
    assert _node(STORAGE + f"""
        const tip = {{textContent: 'as it was'}};
        globalThis.document = {{getElementById: () => tip}};
        {keep}
        const now = Date.now(); Date.now = () => now + {days_later} * 86400000;
        {tips.SHOW_SCRIPT}
        console.log(JSON.stringify(tip.textContent));""") == shown


def test_the_pause_screen_has_the_tip_and_both_ways_on():
    page = idle.paused_html("/today")
    assert tips.SHOW_SCRIPT in page
    assert "Press any key to continue" in page and "Tap to continue" in page


HIT = STORAGE + """
let hidden = false, still = false; const drains = [], on = [];
globalThis.document = {get hidden() { return hidden; },
  addEventListener: (t, f) => on.push(f),
  removeEventListener: (t, f) => on.splice(on.indexOf(f), 1),
  querySelector: () => ({animate: (frames) => drains.push(frames[0].width)})};
globalThis.matchMedia = () => ({matches: still});
const show = %s;
""" % home_bars._HIT


@pytest.mark.skipif(not NODE, reason="node is not installed")
@pytest.mark.parametrize("steps, drained", [
    ("show('d1', 80);", []),                              # the first time
    ("show('d1', 80); show('d1', 67);", ["13%"]),
    ("show('d1', 80); show('d1', 67); show('d1', 67);", ["13%"]),      # once
    ("show('d1', 80); show('d1', 90);", []),
    ("show('d1', 80); show('d2', 40);", []),              # a new day
    ("show('d1', 80); still = true; show('d1', 67); still = false; show('d1', 67);", []),
    # opened out of sight: when it is looked at
    ("show('d1', 80); hidden = true; show('d1', 67);", []),
    ("show('d1', 80); hidden = true; show('d1', 67); hidden = false;"
     "on.slice().forEach((f) => f());", ["13%"]),
])
def test_the_hit_shows_once_when_health_went_down(steps, drained):
    assert _node(HIT + steps + "console.log(JSON.stringify(drains));") == drained


async def test_home_has_the_piece_that_drains(seeded, user: User):
    await user.open("/")
    head, = user.find(marker="bar-health").elements
    bar = head.parent_slot.parent
    assert any("ph-hit" in e._classes for e in bar.descendants())
