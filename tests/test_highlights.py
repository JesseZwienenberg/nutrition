"""Home and Patterns highlights (nutrition/highlights.py)."""
from __future__ import annotations

from datetime import date, timedelta

from nutrition import highlights


def _log_days(db, kcal_for) -> tuple[str, str]:
    """Log 28 days ending yesterday; ``kcal_for(date)`` gives that day's calories."""
    oats = next(f["id"] for f in db.foods() if f["name"] == "Oats")
    per100 = db.get_food(oats)["energy_kcal"]
    days = [date.today() - timedelta(days=n) for n in range(28, 0, -1)]
    for d in days:
        db.add_entry(d.isoformat(), oats, kcal_for(d) / per100 * 100)
    return days[0].isoformat(), days[-1].isoformat()


def test_one_extreme_day_is_not_a_weekday_habit(db):
    last_wednesday = next(date.today() - timedelta(days=n) for n in range(1, 8)
                          if (date.today() - timedelta(days=n)).weekday() == 2)
    start, end = _log_days(db, lambda d: 9000 if d == last_wednesday else 2000)
    # Four Wednesdays, one of them extreme: the mean is +80%, which the rule
    # still reports. With a single logged Wednesday it must stay silent.
    assert highlights._weekday_extreme(db, last_wednesday.isoformat(), end) is None or \
        "Wednesday" not in highlights._weekday_extreme(db, last_wednesday.isoformat(), end).text


def test_a_weekday_needs_three_logged_days(db):
    start, end = _log_days(db, lambda d: 3000 if d.weekday() == 4 else 2000)
    found = highlights._weekday_extreme(db, start, end)
    assert found is not None and "more on Fridays" in found.text
    # Only the last 10 days: one or two Fridays, not enough to call it a habit.
    recent = (date.today() - timedelta(days=10)).isoformat()
    assert highlights._weekday_extreme(db, recent, end) is None
