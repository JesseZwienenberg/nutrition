"""Pure statistics behind the Trends page (nutrition/trends/stats.py)."""
from __future__ import annotations

import pytest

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


def test_the_interval_around_a_correlation():
    low, high = stats.pearson_interval(-0.58, 96)
    assert low == pytest.approx(-0.70, abs=0.01) and high == pytest.approx(-0.43, abs=0.01)
    few = stats.pearson_interval(0.4, 12)
    assert few[0] < 0 < few[1]                    # twelve days prove very little
    assert stats.pearson_interval(None, 50) is None
    assert stats.pearson_interval(0.5, 3) is None
    assert stats.pearson_interval(1.0, 50) is None


def test_median_skips_gaps():
    assert stats.median([3, None, 1, 2]) == 2
    assert stats.median([1, 2, 3, 4]) == 2.5
    assert stats.median([None]) is None
