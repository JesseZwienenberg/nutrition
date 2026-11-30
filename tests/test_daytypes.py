"""Kinds of day (nutrition/daytypes.py and the db methods behind them)."""
from __future__ import annotations

import pytest

from nutrition import daytypes

GOALS = {"energy_kcal": {"enabled": 1, "unhealthy_low": 1500, "healthy_low": 1900,
                         "ideal": 2200, "healthy_high": 2500, "unhealthy_high": 3000,
                         "weight": 1.0}}


def test_a_day_gets_a_label_and_loses_it_without_touching_the_other_flag(db):
    assert db.day_kinds() == {} and db.day_kind("2026-11-20") is None
    db.set_day_partial("2026-11-20", True)
    db.set_day_kind("2026-11-20", " Training ")
    db.set_day_kind("2026-11-21", "Rest")
    assert db.day_kinds() == {"2026-11-20": "Training", "2026-11-21": "Rest"}
    assert db.day_kinds(start="2026-11-21") == {"2026-11-21": "Rest"}
    assert db.is_day_partial("2026-11-20")                   # untouched
    db.set_day_partial("2026-11-20", False)
    assert db.day_kind("2026-11-20") == "Training"           # and the other way round
    db.set_day_kind("2026-11-20", None)
    db.set_day_kind("2026-11-21", "")
    assert db.day_kinds() == {}


def test_the_labels_on_offer_are_a_setting(db):
    assert daytypes.kinds(db) == daytypes.DEFAULT_KINDS
    saved = daytypes.set_kinds(db, ["  Padel  ", "padel", "", "Rest",
                                    "A very long label that goes on and on"])
    assert saved == ["Padel", "Rest", "A very long label th"]
    assert daytypes.kinds(db) == saved
    assert daytypes.set_kinds(db, []) == [] and daytypes.kinds(db) == daytypes.DEFAULT_KINDS
    assert len(daytypes.clean([str(i) for i in range(20)])) == daytypes.MAX_KINDS


def test_compare_groups_days_by_label():
    totals = {"d1": {"energy_kcal": 3000, "protein_g": 150},
              "d2": {"energy_kcal": 2600, "protein_g": 130},
              "d3": {"energy_kcal": 2200, "protein_g": 100},
              "d4": {"energy_kcal": 1800, "protein_g": 90},
              "d5": {"energy_kcal": 2000, "protein_g": 80}}
    kind_of = {"d1": "Training", "d2": "Training", "d3": "Rest", "d9": "Rest",
               "d5": "Old label"}
    rows = daytypes.compare(totals, kind_of, GOALS, ["energy_kcal", "protein_g"],
                            order=["Rest", "Training", "Party"])
    assert [(r.kind, r.days) for r in rows] == [
        ("Rest", 1), ("Training", 2), ("Old label", 1), (daytypes.UNLABELLED, 1)]
    training = rows[1]
    assert training.means == {"energy_kcal": 2800, "protein_g": 140}
    assert training.grade is not None and training.daily_grade is not None
    assert rows[0].grade == pytest.approx(10.0)              # 2,200 kcal: the ideal
    assert daytypes.compare({}, kind_of, GOALS, ["energy_kcal"]) == []
    assert daytypes.compare(totals, {}, {}, ["energy_kcal"])[0].grade is None
