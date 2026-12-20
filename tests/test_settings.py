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
                                    "diary_view": "cards", "sex": "male"}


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


# --- his body (bloodalcohol.py needs height, date of birth and sex) -------------
def test_height_and_birth_date_start_empty(db):
    assert settings.height_cm(db) is None
    assert settings.birth_date(db) is None


def test_saving_his_body_and_reading_it_back(db, reopen):
    settings.set_height_cm(db, 180)
    settings.set_birth_date(db, "1997-04-23")
    assert settings.height_cm(db) == 180
    assert settings.birth_date(db) == "1997-04-23"
    assert settings.height_cm(reopen()) == 180        # survives a restart


def test_a_comma_in_a_height_is_read_as_a_point(db):
    settings.set_height_cm(db, "180,5")
    assert settings.height_cm(db) == 180.5


def test_clearing_them_again(db):
    settings.set_height_cm(db, 180)
    settings.set_height_cm(db, "")
    assert settings.height_cm(db) is None
    settings.set_birth_date(db, "1997-04-23")
    settings.set_birth_date(db, None)
    assert settings.birth_date(db) is None


@pytest.mark.parametrize("value", ["", "40", "400", "tall", "0"])
def test_a_height_that_is_not_one_is_refused(db, value):
    if value == "":
        settings.set_height_cm(db, value)             # "" clears it, no error
        return
    with pytest.raises(ValueError):
        settings.set_height_cm(db, value)


@pytest.mark.parametrize("value", ["yesterday", "1850-01-01", "2026-01-01",
                                   "23-04-1997"])
def test_a_date_of_birth_that_is_not_one_is_refused(db, value):
    with pytest.raises(ValueError):
        settings.set_birth_date(db, value)


def test_what_settings_hand_the_model(db):
    """``bloodalcohol.body_from`` wants all four; these three come from here
    and the weight from the weigh-ins."""
    from nutrition import bloodalcohol
    settings.set_height_cm(db, 180)
    settings.set_birth_date(db, "1997-04-23")
    person = bloodalcohol.body_from(
        settings.height_cm(db), settings.birth_date(db),
        settings.get(db, "sex"), 80.0, "2026-12-20")
    assert person.height_cm == 180 and person.sex == "male"
    assert person.age == pytest.approx(29.7, abs=0.1)
    assert 0.6 < person.r < 0.85


def test_the_sex_setting_picks_the_other_equation(db):
    from nutrition import bloodalcohol
    settings.set_height_cm(db, 180)
    settings.set_birth_date(db, "1997-04-23")

    def person() -> bloodalcohol.Body:
        return bloodalcohol.body_from(
            settings.height_cm(db), settings.birth_date(db),
            settings.get(db, "sex"), 80.0, "2026-12-20")

    man = person()
    settings.set_value(db, "sex", "female")
    assert person().r != man.r
