"""Pure statistics behind the Trends page (nutrition/trends/stats.py)."""
from __future__ import annotations

from nutrition.trends import stats


def test_one_freak_day_caps_the_axis():
    ordinary = [1900 + 10 * i for i in range(30)]           # 1,900 .. 2,190
    assert stats.axis_cap(ordinary) is None
    assert stats.axis_cap(ordinary + [2600]) is None         # a busy day is not a freak
    cap = stats.axis_cap(ordinary + [8249])
    assert cap is not None and 2190 < cap < 3000


def test_the_cap_never_hides_the_goal_bands():
    ordinary = [1900 + 10 * i for i in range(30)] + [9000]
    assert stats.axis_cap(ordinary, at_least=3300) == 3300


def test_short_histories_and_gaps():
    assert stats.axis_cap([100, 5000]) is None               # too little to judge
    assert stats.axis_cap([None] * 20) is None
    assert stats.axis_cap([None, *([50] * 12), None, 400]) is not None
