"""Body weight: storage (db) and the trend / energy-use maths (body.py)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from nutrition import body


def _day(n: int) -> str:
    return (date(2026, 1, 1) + timedelta(days=n)).isoformat()


def test_weights_are_stored_one_per_day(db):
    assert db.weights() == []
    db.set_weight(_day(2), 81.4)
    db.set_weight(_day(0), 82.0)
    db.set_weight(_day(2), 81.2)                       # replaces, no second row
    assert db.weights() == [{"day": _day(0), "weight_kg": 82.0},
                            {"day": _day(2), "weight_kg": 81.2}]
    assert [w["day"] for w in db.weights(start=_day(1))] == [_day(2)]
    assert [w["day"] for w in db.weights(end=_day(1))] == [_day(0)]
    db.delete_weight(_day(0))
    assert [w["day"] for w in db.weights()] == [_day(2)]


def test_the_trend_follows_slowly_and_allows_for_gaps():
    flat = [{"day": _day(i), "weight_kg": 80.0} for i in range(5)]
    assert [t["trend_kg"] for t in body.trend(flat)] == [80.0] * 5
    spike = flat + [{"day": _day(5), "weight_kg": 82.0}]
    after_a_day = body.trend(spike)[-1]["trend_kg"]
    assert 80.0 < after_a_day < 80.5                   # one heavy morning barely counts
    late = flat + [{"day": _day(25), "weight_kg": 82.0}]
    assert body.trend(late)[-1]["trend_kg"] > 81.8     # after three weeks it does
    assert body.trend([]) == []


def test_slope_and_its_error():
    line = [{"day": _day(i), "weight_kg": 80 - 0.1 * i} for i in range(10)]
    b, se = body.slope(line)
    assert b == pytest.approx(-0.1) and se == pytest.approx(0, abs=1e-9)
    assert body.slope(line[:2]) is None
    assert body.slope([{"day": _day(0), "weight_kg": 80}] * 3) is None


def test_energy_use_from_a_steady_loss():
    # losing 0.5 kg a week while eating 2,500 kcal: burning 2,500 + 550
    weights = [{"day": _day(i), "weight_kg": 80 - i * 0.5 / 7} for i in range(0, 29, 2)]
    intake = {_day(i): 2500.0 for i in range(29)}
    est = body.energy_estimate(weights, intake)
    assert est["ok"]
    assert est["kg_per_week"] == pytest.approx(-0.5)
    assert est["expenditure"] == pytest.approx(2500 + 0.5 / 7 * body.KCAL_PER_KG)
    assert est["low"] == pytest.approx(est["high"])     # a perfect line: no doubt
    assert (est["weigh_ins"], est["span_days"], est["intake_days"]) == (15, 28, 29)


def test_noisy_weigh_ins_widen_the_interval():
    wobble = [0.6, -0.5, 0.3, -0.7, 0.4, -0.2, 0.5, -0.4]
    weights = [{"day": _day(i * 3), "weight_kg": 80 + wobble[i]} for i in range(8)]
    est = body.energy_estimate(weights, {_day(i): 3000.0 for i in range(22)})
    assert est["ok"] and est["low"] < est["expenditure"] < est["high"]
    assert est["high"] - est["low"] > 500
    assert est["kg_low"] < est["kg_per_week"] < est["kg_high"]


def test_too_little_data_says_why():
    few = [{"day": _day(i), "weight_kg": 80} for i in range(3)]
    assert "3 more weigh-ins" in body.energy_estimate(few, {})["reason"]
    short = [{"day": _day(i), "weight_kg": 80} for i in range(7)]
    assert "span 14 days" in body.energy_estimate(short, {})["reason"]
    enough = [{"day": _day(i * 3), "weight_kg": 80} for i in range(7)]
    assert "fully logged" in body.energy_estimate(enough, {_day(1): 2000})["reason"]


def test_valid_weight_and_t_values():
    assert body.valid_weight(81.5) and not body.valid_weight(815)
    assert not body.valid_weight(None) and not body.valid_weight(0)
    assert body.t95(4) == 2.78 and body.t95(11) == 2.23 and body.t95(500) == 1.96
