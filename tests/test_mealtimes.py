"""When you eat (nutrition/mealtimes.py)."""
from __future__ import annotations

import pytest

from nutrition import mealtimes


def test_times_and_parts_of_the_day():
    assert mealtimes.hours("17:30") == 17.5 and mealtimes.clock(17.5) == "17:30"
    assert mealtimes.clock(7.999) == "08:00" and mealtimes.clock(24.0) == "00:00"
    for at, name in [("05:00", "Morning"), ("10:59", "Morning"), ("11:00", "Midday"),
                     ("15:00", "Afternoon"), ("17:30", "Evening"), ("20:59", "Evening"),
                     ("21:00", "Late"), ("23:59", "Late"), ("00:30", "Late"),
                     ("04:59", "Late")]:
        assert mealtimes.part(at) == name, at


def _e(day: str, at: str | None, kcal: float) -> dict:
    return {"day": day, "eaten_at": at, "energy_kcal": kcal, "protein_g": kcal / 20}


def test_summary_is_per_day_with_times_and_says_what_it_covers():
    entries = [
        _e("d1", "08:00", 500), _e("d1", "13:00", 700), _e("d1", "19:30", 800),
        _e("d2", "09:00", 300), _e("d2", "22:00", 500), _e("d2", None, 200),
        _e("d3", None, 2000),                           # no times: not a day here
    ]
    s = mealtimes.summarize(entries)
    assert s.days == 2 and not s.enough
    assert s.coverage == pytest.approx(2800 / 3000)
    assert s.by_part == pytest.approx({"Morning": 400, "Midday": 350, "Afternoon": 0,
                                       "Evening": 400, "Late": 250})
    assert s.by_hour[8] == 250 and s.by_hour[22] == 250 and sum(s.by_hour) == 1400
    assert (s.first, s.last) == ("08:30", "20:45")       # medians of two days
    assert s.window_hours == pytest.approx(12.25)
    protein = mealtimes.summarize(entries, "protein_g")
    assert protein.by_part["Midday"] == pytest.approx(17.5)


def test_nothing_timed_and_enough_days():
    empty = mealtimes.summarize([_e("d1", None, 100)])
    assert empty.days == 0 and empty.first is None and not empty.enough
    assert mealtimes.summarize([]).by_part == {n: 0.0 for n, _ in mealtimes.PARTS}
    many = mealtimes.summarize([_e(f"d{i}", "12:00", 100)
                                for i in range(mealtimes.MIN_DAYS)])
    assert many.enough and many.window_hours == 0


def test_a_day_in_the_order_it_was_eaten():
    from nutrition import clock
    rows = [{"id": 1, "eaten_at": "13:00"}, {"id": 2, "eaten_at": None},
            {"id": 3, "eaten_at": "08:15"}, {"id": 4, "eaten_at": "13:00"},
            {"id": 5}, {"id": 6, "eaten_at": "00:30"}]
    assert [r["id"] for r in mealtimes.in_order(rows)] == [6, 3, 1, 4, 2, 5]
    try:
        clock.set_day_end("04:00")              # 00:30 still belongs to this day
        assert [r["id"] for r in mealtimes.in_order(rows)] == [3, 1, 4, 6, 2, 5]
    finally:
        clock.set_day_end("00:00")
    assert mealtimes.in_order([]) == []
