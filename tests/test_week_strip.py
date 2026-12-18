"""The week strip on Today: seven days, a dot per graded day."""
from __future__ import annotations

from datetime import date, timedelta

from nicegui.testing import User

from nutrition.pages.today import week_days
from tests.scenario import day


def _iso(d: date) -> str:
    return d.isoformat()


def test_today_is_the_last_of_its_seven():
    t = date(2026, 12, 18)
    days = week_days(_iso(t), _iso(t))
    assert days == [_iso(t - timedelta(days=n)) for n in range(6, -1, -1)]


def test_a_recent_day_keeps_today_in_sight():
    t = date(2026, 12, 18)
    days = week_days(_iso(t - timedelta(days=2)), _iso(t))
    assert days[-1] == _iso(t) and _iso(t - timedelta(days=2)) in days


def test_an_older_day_sits_in_the_middle():
    t = date(2026, 12, 18)
    d = t - timedelta(days=30)
    days = week_days(_iso(d), _iso(t))
    assert days[3] == _iso(d) and len(days) == 7


def test_a_day_ahead_is_the_last_one():
    t = date(2026, 12, 18)
    d = t + timedelta(days=2)
    assert week_days(_iso(d), _iso(t))[-1] == _iso(d)


async def test_today_shows_the_week_with_this_day_marked(seeded, user: User):
    await user.open(f"/today/{day(0)}")
    for n in range(7):
        await user.should_see(marker=f"week-{day(n)}")
    on, = user.find(marker=f"week-{day(0)}").elements
    assert "on" in on.classes and on.props["aria-current"] == "date"
    other, = user.find(marker=f"week-{day(1)}").elements
    assert "on" not in other.classes and "aria-current" not in other.props


async def test_a_tap_on_a_day_opens_it(seeded, user: User):
    await user.open(f"/today/{day(0)}")
    user.find(marker=f"week-{day(4)}").click()
    await user.should_see("Hoegaarden")            # what day(4) holds (test_pages)
    assert user.back_history[-1] == f"/today/{day(4)}"
    on, = user.find(marker=f"week-{day(4)}").elements
    assert "on" in on.classes


async def test_a_day_not_fully_logged_has_no_grade_dot(seeded, user: User):
    db, _ = seeded
    db.set_day_partial(day(4), True)
    await user.open(f"/today/{day(0)}")
    cell, = user.find(marker=f"week-{day(4)}").elements
    dot = [c for c in cell.descendants() if "ph-week-dot" in c.classes][0]
    assert "background:transparent" in dot.style.get("background", "transparent") \
        or dot.style.get("background") == "transparent"
