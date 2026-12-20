"""App settings (nutrition/settings.py)."""
from __future__ import annotations

import pytest

from nutrition import settings


def test_defaults_until_something_is_saved(db):
    assert settings.get_all(db) == {"theme": "auto", "grade_formula": "classic",
                                    "assistant_model": "fast", "label_model": "fast",
                                    "card_pattern": "on",
                                    "card_weekly": "on", "card_evening": "on",
                                    "card_notes": "on", "card_verdict": "on", "card_month": "on",
                                    "day_end": "00:00", "timing_logs": "on",
                                    "auto_photo": "on", "today_view": "list",
                                    "diary_view": "cards"}


def test_saving_and_reading_back(db, reopen):
    assert settings.set_value(db, "theme", "dark") == "dark"
    assert settings.get(db, "theme") == "dark"
    settings.set_value(db, "theme", "light")              # replaces, no second row
    assert settings.get(db, "theme") == "light"
    assert settings.get(reopen(), "theme") == "light"     # survives a restart
    assert settings.get(db, "grade_formula") == "classic"


def test_unknown_keys_and_values_are_refused(db):
    with pytest.raises(ValueError):
        settings.set_value(db, "theme", "purple")
    with pytest.raises(ValueError):
        settings.set_value(db, "volume", "11")


def test_a_value_from_an_older_version_falls_back_to_the_default(db):
    db.db.execute("INSERT INTO settings(key, value) VALUES(?, ?)", ("theme", "sepia"))
    db.db.execute("INSERT INTO settings(key, value) VALUES(?, ?)", ("gone", "x"))
    assert settings.get_all(db, fresh=True) == settings.DEFAULTS
