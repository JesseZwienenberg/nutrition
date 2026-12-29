"""The watch in the Pattern of the day (cards.watch_facts): his nights, his
training, and only the links the app found clear."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from nutrition import cards, clock, garmin
from tests.test_nightafter import a_fortnight

TODAY = date(2026, 12, 24)


@pytest.fixture(autouse=True)
def it_is_24_december(monkeypatch):
    monkeypatch.delenv(garmin.KEY_ENV, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 24, 20, 0))


def test_no_watch_nothing_of_it(db):
    assert cards.watch_facts(db, TODAY) is None


def test_nights_training_and_the_clear_links(db):
    a_fortnight(db)                               # padel before every third night
    found = cards.watch_facts(db, TODAY)
    json.dumps(found)                             # it is sent as JSON
    assert found["sleep_last_4_weeks"]["nights"] == 15
    assert found["sleep_last_4_weeks"]["usually_awake_at"] == "07:00"
    assert "sleep_4_weeks_before" not in found    # no nights then
    assert found["training_last_4_weeks"] == {
        "sessions": 5, "per_sport": [{"sport": "padel", "sessions": 5,
                                      "mean_minutes": 90}]}
    links = found["clear_links"]
    assert all(link["clear"] for link in links)
    score = next(link for link in links if link["measure"] == "Sleep score")
    assert (score["about"], score["mean"], score["of"], score["mean_compared_with"],
            score["compared_with_of"], score["difference"]) == (
        "the_night_after_a_sport", 71, 5, 80, 8, -9)
    assert score["compared"].startswith("nights after a day with padel against")


def test_a_link_on_few_nights_is_not_offered(db):
    a_fortnight(db)
    for w in [w for w in db.all_workouts() if w["day"] < "2026-12-17"]:
        db.set_workout_removed(w["activity_id"])               # 3 padel nights left
    found = cards.watch_facts(db, TODAY)
    assert "clear_links" not in found and "sleep_last_4_weeks" in found
    assert cards.LINK_MIN == 5


def test_the_card_is_told_how_to_use_it():
    assert '"the_watch"' in cards.SYSTEM and "clear_links" in cards.SYSTEM
    assert "never a cause" in cards.SYSTEM


def test_it_is_among_the_cards_facts(seeded, monkeypatch):
    from tests.test_cards import TODAY as CARD_DAY
    from tests.test_cards import _history
    db, ids = seeded
    _history(db, ids)
    assert "the_watch" not in cards.facts(db, CARD_DAY)
    monkeypatch.setattr(cards, "watch_facts", lambda _db, _today: {"clear_links": []})
    assert cards.facts(db, CARD_DAY)["the_watch"] == {"clear_links": []}
