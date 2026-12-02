"""AI cards (nutrition/cards.py) and the Pattern of the day on Home: at most
one call per card per day, the input comes from the app's own analyses, and
nothing is called when it is off, without a key or over budget. A scripted
client: no network."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest
from nicegui.testing import User

from nutrition import cards, chat, settings
from tests.scenario import day
from tests.test_chat import Scripted, response, text

TODAY = date.today()


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def _history(db, ids, days: int = 30) -> None:
    """Enough fully logged days for a card: a different mix every day."""
    for n in range(1, days + 1):
        db.add_entry(day(n), ids["chicken"], 100 + 20 * (n % 4))
        db.add_entry(day(n), ids["oats"], 40 + 10 * (n % 3))
        if n % 2:
            db.add_entry(day(n), ids["milk"], 250)


def test_facts_need_enough_logged_days(seeded):
    db, _ = seeded
    found = cards.facts(db, TODAY)
    assert found["enough"] is False
    assert found["period"]["fully_logged_days"] < cards.MIN_DAYS


def test_facts_come_from_the_apps_own_analyses(seeded):
    db, ids = seeded
    _history(db, ids)
    found = cards.facts(db, TODAY)
    assert found["enough"] is True
    json.dumps(found)                                    # it is sent as JSON
    for key in ("last_4_weeks", "4_weeks_before", "by_weekday", "patterns_highlights",
                "trends_headlines", "what_moves_the_grade", "units"):
        assert key in found, key
    # the numbers are the app's: the mean of the last four weeks, recomputed here
    recent = [r for r in db.daily_totals_range(day(cards.HALF_DAYS), day(1))]
    mean = sum(r["energy_kcal"] for r in recent) / len(recent)
    assert found["last_4_weeks"]["days"] == len(recent)
    assert found["last_4_weeks"]["mean_per_day"]["energy_kcal"] == round(mean, 1)
    assert found["period"]["end"] == day(1)              # today is left out


async def test_a_card_is_written_once_a_day(seeded):
    db, ids = seeded
    _history(db, ids)
    client = Scripted(response(text('  "Your protein rose 12%\nover four weeks."  '),
                               tokens=(5000, 60)))
    made = await cards.make(db, "pattern", client=client)
    assert made["status"] == "done"
    assert made["text"] == "Your protein rose 12% over four weeks."
    assert made["model"] == cards.MODEL
    assert made["cost"] == pytest.approx(chat.cost(cards.MODEL, 5000, 60))
    sent = client.sent[0]
    assert sent["model"] == cards.MODEL and "tools" not in sent
    # thinking counts toward max_tokens: on, it could use them all and leave no text
    assert sent["thinking"] == {"type": "disabled"}
    assert "The app's analyses" in sent["messages"][0]["content"]
    assert chat.usage(db)["cards"] == 1 and chat.usage(db)["questions"] == 0

    again = await cards.make(db, "pattern", client=Scripted())      # no replies left
    assert again == made                                 # no second call today


def test_only_one_caller_can_claim_a_day(seeded):
    db, _ = seeded
    assert cards._claim(db, "pattern", day(0), "first")
    assert not cards._claim(db, "pattern", day(0), "second")
    assert cards._claim(db, "pattern", day(1), "second")            # another day


async def test_two_tabs_at_once_call_once(seeded):
    db, ids = seeded
    _history(db, ids)
    one, two = Scripted(response(text("One."))), Scripted(response(text("Two.")))
    rows = await asyncio.gather(cards.make(db, "pattern", client=one),
                                cards.make(db, "pattern", client=two))
    assert len(one.sent) + len(two.sent) == 1
    assert cards.get(db, "pattern", day(0))["text"] == "One."
    assert rows[1]["status"] == "pending"                # the second saw it being written


async def test_a_failed_card_is_not_tried_again_that_day(seeded):
    db, ids = seeded
    _history(db, ids)
    made = await cards.make(db, "pattern", client=Scripted(RuntimeError("no network")))
    assert made["status"] == "failed" and "no network" in made["text"]
    assert (await cards.make(db, "pattern", client=Scripted()))["status"] == "failed"
    tomorrow = await cards.make(db, "pattern", today=TODAY + timedelta(days=1),
                                client=Scripted(response(text("Fine."))))
    assert tomorrow["status"] == "done"


async def test_a_reply_without_text_says_where_it_stopped(seeded):
    """What happened to the first real card: the reply ran out of tokens
    before any text (it had spent them thinking)."""
    db, ids = seeded
    _history(db, ids)
    made = await cards.make(db, "pattern",
                            client=Scripted(response(stop="max_tokens", tokens=(5000, 300))))
    assert made["status"] == "failed"
    assert made["text"] == "Claude gave no text; its reply stopped with max_tokens"
    assert chat.usage(db)["cards"] == 1                  # it was paid for, so it counts


async def test_too_few_days_skips_without_a_call(seeded):
    db, _ = seeded
    client = Scripted()
    made = await cards.make(db, "pattern", client=client)
    assert made["status"] == "skipped" and client.sent == []
    assert chat.usage(db)["cards"] == 0


async def test_nothing_happens_when_off_without_key_or_over_budget(seeded, monkeypatch):
    db, ids = seeded
    _history(db, ids)
    assert not cards.due(db, "pattern", None)            # no key
    assert await cards.make(db, "pattern") is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert cards.due(db, "pattern", None)

    settings.set_value(db, "card_pattern", "off")
    assert not cards.due(db, "pattern", None)
    assert await cards.make(db, "pattern", client=Scripted()) is None
    settings.set_value(db, "card_pattern", "on")

    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "0.001")
    chat._add_usage(db, 10_000, 1_000, 0.002)
    assert not cards.due(db, "pattern", None)
    assert await cards.make(db, "pattern", client=Scripted()) is None
    assert cards.get(db, "pattern", day(0)) is None


async def test_earlier_cards_are_sent_along(seeded):
    db, ids = seeded
    _history(db, ids)
    for n, words in ((3, "Older card."), (1, "Yesterday's card.")):
        await cards.make(db, "pattern", today=TODAY - timedelta(days=n),
                         client=Scripted(response(text(words))))
    client = Scripted(response(text("Today's card.")))
    await cards.make(db, "pattern", client=client)
    message = client.sent[0]["messages"][0]["content"]
    assert message.index("- Older card.") < message.index("- Yesterday's card.")
    assert cards.earlier(db, "pattern", TODAY) == ["Older card.", "Yesterday's card."]


def test_a_card_left_pending_for_long_counts_as_failed():
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    row = {"status": "pending", "created_at": "2026-12-01 11:55:00", "text": None}
    assert cards.status(row, now) == "pending"
    row["created_at"] = "2026-12-01 11:45:00"
    assert cards.status(row, now) == "failed"
    assert cards.status(None) is None


def test_long_text_is_cut_on_a_word():
    cut = cards._clean("word " * 300)
    assert len(cut) <= cards.MAX_CHARS + 1 and cut.endswith("…")


# --- on Home -----------------------------------------------------------------------
async def test_home_shows_todays_card(seeded, user: User):
    db, _ = seeded
    cards._claim(db, "pattern", day(0), "t")
    cards._finish(db, "pattern", day(0), "t", "done", "Fibre is up 18% on four weeks ago.")
    await user.open("/")
    await user.should_see("Pattern of the day")
    await user.should_see("Fibre is up 18% on four weeks ago.")


async def test_home_says_when_todays_card_failed(seeded, user: User):
    db, _ = seeded
    cards._claim(db, "pattern", day(0), "t")
    cards._finish(db, "pattern", day(0), "t", "failed", "RuntimeError: offline")
    await user.open("/")
    await user.should_see(marker="pattern-failed")


async def test_home_has_no_card_without_a_key(seeded, user: User):
    db, ids = seeded
    _history(db, ids)
    await user.open("/")
    await user.should_not_see("Pattern of the day")
    assert cards.get(db, "pattern", day(0)) is None


async def test_home_writes_the_card_in_the_background(seeded, user: User, monkeypatch):
    db, ids = seeded
    _history(db, ids)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("You eat most between 17:30 and 21:00.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/")
    await user.should_see("Pattern of the day")
    await user.should_see("You eat most between 17:30 and 21:00.")
    await user.open("/")                                 # back to Home: no second call
    await user.should_see("You eat most between 17:30 and 21:00.")
    assert len(client.sent) == 1


async def test_settings_switch_the_card_off(seeded, user: User):
    db, _ = seeded
    await user.open("/settings")
    user.find(marker="setting-card_pattern-off").click()
    assert settings.get(db, "card_pattern") == "off"


# --- Try again ---------------------------------------------------------------------
async def _failed(db, ids) -> None:
    _history(db, ids)
    await cards.make(db, "pattern", client=Scripted(RuntimeError("no network")))
    assert cards.status(cards.get(db, "pattern", day(0))) == "failed"


async def test_a_failed_card_can_be_tried_again(seeded):
    db, ids = seeded
    await _failed(db, ids)
    client = Scripted(response(text("Second time lucky.")))
    made = await cards.retry(db, "pattern", client=client)
    assert made["status"] == "done" and made["text"] == "Second time lucky."
    assert len(client.sent) == 1
    assert chat.usage(db)["cards"] == 1         # the first failed before any tokens


async def test_only_a_failed_card_is_tried_again(seeded):
    db, ids = seeded
    _history(db, ids)
    assert await cards.retry(db, "pattern", client=Scripted()) is None    # no card yet
    await cards.make(db, "pattern", client=Scripted(response(text("Done."))))
    client = Scripted()
    assert (await cards.retry(db, "pattern", client=client))["text"] == "Done."
    assert client.sent == []


async def test_a_double_tap_is_one_call(seeded):
    db, ids = seeded
    await _failed(db, ids)
    one, two = Scripted(response(text("One."))), Scripted(response(text("Two.")))
    await asyncio.gather(cards.retry(db, "pattern", client=one),
                         cards.retry(db, "pattern", client=two))
    assert len(one.sent) + len(two.sent) == 1
    assert not cards._take_over(db, "pattern", day(0), "late")   # done: nothing to take


async def test_no_retry_when_off_or_over_budget(seeded, monkeypatch):
    db, ids = seeded
    await _failed(db, ids)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    row = cards.get(db, "pattern", day(0))
    assert cards.can_retry(db, "pattern", row)
    settings.set_value(db, "card_pattern", "off")
    assert not cards.can_retry(db, "pattern", row)
    assert (await cards.retry(db, "pattern", client=Scripted()))["status"] == "failed"
    settings.set_value(db, "card_pattern", "on")
    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "0.001")
    chat._add_usage(db, 10_000, 1_000, 0.002)
    assert not cards.can_retry(db, "pattern", row)


async def test_a_card_left_pending_by_a_dead_writer_can_be_tried_again(seeded):
    db, ids = seeded
    _history(db, ids)
    cards._claim(db, "pattern", day(0), "dead")
    db.db.execute("UPDATE ai_cards SET created_at = '2000-01-01 00:00:00'")
    assert cards.status(cards.get(db, "pattern", day(0))) == "failed"
    made = await cards.retry(db, "pattern", client=Scripted(response(text("Back."))))
    assert made["status"] == "done"


async def test_home_offers_try_again_on_a_failed_card(seeded, user: User, monkeypatch):
    db, ids = seeded
    await _failed(db, ids)
    await user.open("/")                                   # no key: nothing to retry with
    await user.should_see("There is a new one tomorrow")
    await user.should_not_see(marker="pattern-retry")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("Your Sundays have the most fibre.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/")
    user.find(marker="pattern-retry").click()
    await user.should_see("Your Sundays have the most fibre.")
    assert len(client.sent) == 1
