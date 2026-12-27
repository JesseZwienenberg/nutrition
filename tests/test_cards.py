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


def card(value: str):
    """A Pattern of the day reply: the card between its tags."""
    return text(f"<card>{value}</card>")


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
    client = Scripted(response(card('  "Your protein rose 12%\nover four weeks."  '),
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
    one, two = Scripted(response(card("One."))), Scripted(response(card("Two.")))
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
                                client=Scripted(response(card("Fine."))))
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


# What Home once showed: the model weighing its options, cut off at MAX_CHARS.
REASONING = ("Kwark is off the table as an interesting pick (most common food, "
             "obvious), and Friday, grade, sugar, protein, and energy have all been "
             "covered recently. Remaining fresh angle: the eating window.")


async def test_only_the_card_is_shown_not_the_reasoning_before_it(seeded):
    db, ids = seeded
    _history(db, ids)
    client = Scripted(response(
        text(REASONING + "\n\n<card>In the last 7 days with times logged, the evening "
                         "held a mean of 907 kcal a day against 54 in the morning."
                         "</card>")))
    made = await cards.make(db, "pattern", client=client)
    assert made["status"] == "done"
    assert made["text"] == ("In the last 7 days with times logged, the evening held a "
                            "mean of 907 kcal a day against 54 in the morning.")
    sent = client.sent[0]
    assert "<card>" in sent["system"]
    assert sent["max_tokens"] == cards.PATTERN_MAX_TOKENS  # room to weigh, then the card


@pytest.mark.parametrize("reply, stop", [
    (REASONING, "end_turn"),                              # no tags at all
    (REASONING + " <card>The evening held a mean of", "max_tokens"),  # cut off
])
async def test_a_reply_without_a_closed_card_is_never_shown(seeded, reply, stop):
    db, ids = seeded
    _history(db, ids)
    made = await cards.make(db, "pattern",
                            client=Scripted(response(text(reply), stop=stop)))
    assert made["status"] == "failed"
    assert made["text"] == f"Claude's reply held no card; it stopped with {stop}"
    assert "Kwark" not in made["text"]
    assert chat.usage(db)["cards"] == 1                  # paid for, so it counts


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
                         client=Scripted(response(card(words))))
    client = Scripted(response(card("Today's card.")))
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
    client = Scripted(response(card("You eat most between 17:30 and 21:00.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/")
    await user.should_see("Pattern of the day")
    await user.should_see("You eat most between 17:30 and 21:00.", retries=30)
    await user.open("/")                                 # back to Home: no second call
    await user.should_see("You eat most between 17:30 and 21:00.")
    assert len(client.sent) == 1


class Slow(Scripted):
    """A client whose answer takes a moment, to close the page meanwhile."""

    def __init__(self, *replies):
        super().__init__(*replies)
        self.asked = asyncio.Event()
        self.answer = asyncio.Event()

    async def create(self, **kwargs):
        self.asked.set()
        await self.answer.wait()
        return await super().create(**kwargs)


async def test_closing_the_page_does_not_stop_the_card(seeded, user: User, monkeypatch):
    """The app was closed while the card was being written: it used to stay
    "pending" and then show as "Could not be written"."""
    from nutrition import ui as ui_
    db, ids = seeded
    _history(db, ids)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Slow(response(card("Fibre is up on four weeks ago.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    page = asyncio.create_task(ui_._card_apart_from_page(db, "pattern", None))
    await asyncio.wait_for(client.asked.wait(), 5)
    page.cancel()                                        # the page goes away
    with pytest.raises(asyncio.CancelledError):
        await page
    client.answer.set()
    for _ in range(100):                                 # the writing goes on
        if cards.status(cards.get(db, "pattern", day(0))) != "pending":
            break
        await asyncio.sleep(0.02)
    row = cards.get(db, "pattern", day(0))
    assert row["status"] == "done" and row["text"] == "Fibre is up on four weeks ago."
    await user.open("/")                                 # there when you come back
    await user.should_see("Fibre is up on four weeks ago.")
    assert len(client.sent) == 1


async def test_settings_switch_the_card_off(seeded, user: User):
    db, _ = seeded
    await user.open("/settings/cards")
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
    client = Scripted(response(card("Second time lucky.")))
    made = await cards.retry(db, "pattern", client=client)
    assert made["status"] == "done" and made["text"] == "Second time lucky."
    assert len(client.sent) == 1
    assert chat.usage(db)["cards"] == 1         # the first failed before any tokens


async def test_only_a_failed_card_is_tried_again(seeded):
    db, ids = seeded
    _history(db, ids)
    assert await cards.retry(db, "pattern", client=Scripted()) is None    # no card yet
    await cards.make(db, "pattern", client=Scripted(response(card("Done."))))
    client = Scripted()
    assert (await cards.retry(db, "pattern", client=client))["text"] == "Done."
    assert client.sent == []


async def test_a_double_tap_is_one_call(seeded):
    db, ids = seeded
    await _failed(db, ids)
    one, two = Scripted(response(card("One."))), Scripted(response(card("Two.")))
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
    made = await cards.retry(db, "pattern", client=Scripted(response(card("Back."))))
    assert made["status"] == "done"


async def test_home_offers_try_again_on_a_failed_card(seeded, user: User, monkeypatch):
    db, ids = seeded
    await _failed(db, ids)
    await user.open("/")                                   # no key: nothing to retry with
    await user.should_see("There is a new one tomorrow")
    await user.should_not_see(marker="pattern-retry")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(card("Your Sundays have the most fibre.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/")
    user.find(marker="pattern-retry").click()
    await user.should_see("Your Sundays have the most fibre.")
    assert len(client.sent) == 1


# --- weekly advice -----------------------------------------------------------------
from nutrition import db as db_module, planner, review   # noqa: E402


def _week_logged(db, ids) -> tuple[str, str]:
    """Log every day of the last full week (and the one before)."""
    start, end = review.last_full_week(TODAY)
    first = date.fromisoformat(review.week_before(start)[0])
    d = first
    while d.isoformat() <= end:
        db.add_entry(d.isoformat(), ids["chicken"], 150)
        db.add_entry(d.isoformat(), ids["oats"], 60 + 10 * (d.day % 3))
        db.add_entry(d.isoformat(), ids["milk"], 300)
        d += timedelta(days=1)
    return start, end


def test_weekly_facts_are_the_reviews_numbers(seeded):
    db, ids = seeded
    start, end = _week_logged(db, ids)
    found = cards.weekly_facts(db, TODAY)
    assert found["enough"] and found["week"]["start"] == start
    goals = db.goals()
    first = review.week_before(start)[0]
    totals = {r["day"]: r for r in db.daily_totals_range(first, end)}
    r = review.build(totals, goals, start, end)
    assert found["mean_daily_grade"] == round(r.grade, 1)
    assert found["week"]["fully_logged_days"] == r.days == 7
    json.dumps(found)
    for item in found["planner_additions_for_an_average_day"]:
        assert set(item) >= {"food", "grams", "helps"}


def test_weekly_needs_four_logged_days(seeded):
    db, ids = seeded
    db.db.execute("DELETE FROM log_entries")
    start, _ = review.last_full_week(TODAY)
    for n in range(3):
        db.add_entry((date.fromisoformat(start) + timedelta(days=n)).isoformat(),
                     ids["oats"], 60)
    found = cards.weekly_facts(db, TODAY)
    assert not found["enough"]
    assert found["why"] == "Needs 4 fully logged days in the week; there are 3."


async def test_weekly_advice_once_a_week_as_bullets(seeded):
    db, ids = seeded
    start, _ = _week_logged(db, ids)
    client = Scripted(response(text("Here is my advice:\n• Swap the milk for kwark: "
                                    "protein.\n- Eat oats daily: fibre.\nGood luck!")))
    made = await cards.make(db, "weekly", client=client)
    assert made["day"] == start and made["status"] == "done"
    assert made["text"] == "• Swap the milk for kwark: protein.\n• Eat oats daily: fibre."
    later = TODAY + timedelta(days=(6 - TODAY.weekday()))   # a later day, same week
    if cards.key("weekly", later) == start:
        again = await cards.make(db, "weekly", today=later, client=Scripted())
        assert again["text"] == made["text"]


# --- evening top-up ----------------------------------------------------------------
def _evenings(db, ids) -> None:
    """Dinners on earlier evenings, and a light day so far today."""
    for n in range(1, 15):
        eid = db.add_entry(day(n), ids["meal_wrap"], 210)
        db.set_entry_time(eid, "19:00")
        eid = db.add_entry(day(n), ids["yoghurt"], 150)
        db.set_entry_time(eid, "21:30")
        db.add_entry(day(n), ids["banana"], 120)          # no time: not an evening food
    db.add_entry(day(0), ids["oats"], 60)


def test_evening_foods_are_the_ones_eaten_in_the_evening(seeded):
    db, ids = seeded
    _evenings(db, ids)
    found = db.evening_foods(day(30), day(1))
    assert {f["id"] for f in found} == {ids["meal_wrap"], ids["yoghurt"]}
    assert all(f["times"] == 14 for f in found)
    assert db.evening_foods(day(30), day(1), from_time="20:00")[0]["id"] == ids["yoghurt"]
    db.archive_food(ids["yoghurt"])
    assert ids["yoghurt"] not in {f["id"] for f in db.evening_foods(day(30), day(1))}


def test_best_additions_are_distinct_and_best_first(seeded):
    db, ids = seeded
    goals = db.goals()
    totals = db.totals_for_day(day(0))
    foods = list(db.get_foods([ids["chicken"], ids["oats"], ids["yoghurt"],
                               ids["chicken"]]).values())
    found = planner.best_additions(totals, goals, foods + foods, n=3)
    assert len({a.food["id"] for a in found}) == len(found)
    assert [a.improvement for a in found] == sorted((a.improvement for a in found),
                                                    reverse=True)
    one = planner.suggest(totals, goals, foods)
    assert (found[0].food["id"] if found else None) == (one.food["id"] if one else None)


def test_the_evening_card_waits_for_the_evening(seeded, monkeypatch):
    db, ids = seeded
    _evenings(db, ids)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert not cards.due(db, "evening", None)                # the clock says 12:00
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    assert cards.due(db, "evening", None)


async def test_evening_card_offers_the_planners_picks(seeded, monkeypatch):
    db, ids = seeded
    _evenings(db, ids)
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    found = cards.evening_facts(db, TODAY)
    assert found["enough"] and 1 <= len(found["offer"]) <= cards.EVENING_OPTIONS
    client = Scripted(response(text("Protein is 80 g short; the Chicken wrap fills most of it.")))
    made = await cards.make(db, "evening", client=client)
    assert made["status"] == "done"
    offered = cards.offer(made)
    assert offered == found["offer"]
    assert {o["food_id"] for o in offered} <= {ids["meal_wrap"], ids["yoghurt"]}
    message = client.sent[0]["messages"][0]["content"]
    assert "food_id" not in message and "options_from_his_evenings" in message


def test_the_evening_card_counts_the_planned_foods(seeded, monkeypatch):
    db, ids = seeded                        # today has a Chicken wrap planned
    _evenings(db, ids)
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    rows = db.entries_for_day(day(0), include_planned=True)
    eaten = sum(r["energy_kcal"] for r in rows if not r["planned"])
    planned = sum(r["energy_kcal"] for r in rows if r["planned"])
    assert planned > 0
    found = cards.evening_facts(db, TODAY)
    assert found["eaten_so_far"]["kcal"] == round(eaten)
    assert [p["food"] for p in found["planned_for_later_today"]] == ["Chicken wrap"]
    assert found["with_the_planned_foods"]["kcal"] == round(eaten + planned)
    kcal = next(s for s in found["still_short"] if s["nutrient"] == "Calories")
    assert kcal["eaten_and_planned"] == round(eaten + planned)
    # What is planned already is not offered again; the rest is on top of it.
    assert ids["meal_wrap"] not in {o["food_id"] for o in found["offer"]}
    assert found["offer"]

    db.db.execute("DELETE FROM log_entries WHERE day = ? AND planned = 1", (day(0),))
    without = cards.evening_facts(db, TODAY)
    assert "planned_for_later_today" not in without
    assert "with_the_planned_foods" not in without
    kcal = next(s for s in without["still_short"] if s["nutrient"] == "Calories")
    assert kcal["eaten"] == round(eaten)


async def test_no_evening_card_when_the_plan_already_fills_the_day(seeded, monkeypatch):
    db, ids = seeded
    _evenings(db, ids)
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    db.add_entry(day(0), ids["oats"], 1000, planned=True)       # far past the calorie goal
    client = Scripted()
    made = await cards.make(db, "evening", client=client)
    assert made["status"] == "skipped" and client.sent == []
    assert "planned" in made["text"]


async def test_no_evening_card_on_an_empty_day(seeded, monkeypatch):
    db, _ = seeded
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    db.db.execute("DELETE FROM log_entries WHERE day = ?", (day(0),))
    client = Scripted()
    made = await cards.make(db, "evening", client=client)
    assert made["status"] == "skipped" and client.sent == []


async def test_today_adds_an_offered_food_with_one_tap(seeded, user: User, monkeypatch):
    db, ids = seeded
    _evenings(db, ids)
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    await cards.make(db, "evening", client=Scripted(response(text("Have the wrap."))))
    first = cards.offer(cards.get(db, "evening", day(0)))[0]
    before = db.entries_for_day(day(0))
    await user.open("/today")
    await user.should_see("Have the wrap.")
    user.find(marker=f'evening-add-{first["food_id"]}').click()
    after = db.entries_for_day(day(0))
    assert len(after) == len(before) + 1
    new = next(e for e in after if e["entry_id"] not in {b["entry_id"] for b in before})
    assert (new["food_id"], new["grams"]) == (first["food_id"], first["grams"])
    await user.should_see("Added")
    user.find(marker=f'evening-add-{first["food_id"]}').click()   # a second tap: nothing
    assert len(db.entries_for_day(day(0))) == len(before) + 1


async def test_no_evening_card_on_another_day(seeded, user: User, monkeypatch):
    db, ids = seeded
    _evenings(db, ids)
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    await cards.make(db, "evening", client=Scripted(response(text("Have the wrap."))))
    await user.open(f"/today/{day(1)}")
    await user.should_not_see("Evening top-up")


async def test_week_page_shows_the_weekly_card(seeded, user: User):
    db, ids = seeded
    start, _ = _week_logged(db, ids)
    await cards.make(db, "weekly", client=Scripted(response(text("• Eat more oats."))))
    await user.open("/week")
    await user.should_see("For the coming week")
    await user.should_see("• Eat more oats.")
    older = review.week_before(start)[0]
    await user.open(f"/week/{older}")
    await user.should_not_see("For the coming week")


# --- yesterday's note into entries -------------------------------------------------
from nutrition import day_notes   # noqa: E402


def _note(db, text_: str) -> None:
    day_notes.set_note(db, day(1), text_)


def test_notes_facts_offer_only_matching_library_foods(seeded):
    db, ids = seeded
    assert cards.notes_facts(db, TODAY) == {"enough": False, "why": "No note for yesterday."}
    _note(db, "Chicken with oats, and a glass of something odd")
    found = cards.notes_facts(db, TODAY)
    assert found["enough"] and found["day"] == day(1)
    offered = {f["id"] for f in found["library_foods_that_may_match"]}
    assert {ids["chicken"], ids["oats"]} <= offered
    assert ids["banana"] not in offered
    json.dumps(found)



def test_a_note_finds_a_variation_by_its_own_name(seeded):
    # "Inedit" is a variation of Bier: that one is offered, not the others.
    db, ids = seeded
    _note(db, "Inedit at the party")
    offered = {f["id"]: f["name"] for f in
               cards.notes_facts(db, TODAY)["library_foods_that_may_match"]}
    assert offered == {ids["wit"]: "Bier - Inedit (Wit)"}
    _note(db, "Bier at the party")                  # the product's name: every one
    offered = {f["id"] for f in
               cards.notes_facts(db, TODAY)["library_foods_that_may_match"]}
    assert offered == {ids["pils"], ids["wit"], ids["zero"]}

async def test_a_note_becomes_checked_entries(seeded):
    db, ids = seeded
    _note(db, "200 g chicken and oats")
    answer = json.dumps({"items": [{"food_id": ids["chicken"], "grams": 200},
                                   {"food_id": ids["oats"], "grams": 60},
                                   {"food_id": 999_999, "grams": 50},          # invented
                                   {"food_id": ids["banana"], "grams": 120},   # not offered
                                   {"food_id": ids["oats"], "grams": -5}],     # nonsense
                         "unmatched": ["something odd"],
                         "text": "Found chicken and oats."})
    client = Scripted(response(text("```json\n" + answer + "\n```")))
    made = await cards.make(db, "notes", client=client)
    assert made["status"] == "done"
    assert made["text"] == "Found chicken and oats. Not matched: something odd."
    items = cards.offer(made)
    assert [(i["food_id"], i["grams"]) for i in items] == [(ids["chicken"], 200.0),
                                                          (ids["oats"], 60.0)]
    assert cards.data(made)["day"] == day(1)
    assert client.sent[0]["max_tokens"] == 900


async def test_an_unreadable_answer_offers_nothing(seeded):
    db, ids = seeded
    _note(db, "chicken")
    made = await cards.make(db, "notes", client=Scripted(response(text("Sorry, no idea."))))
    assert made["status"] == "done" and cards.offer(made) == []
    assert made["text"] == "Nothing in the note matched your library."


async def test_home_adds_the_note_with_one_tap(seeded, user: User):
    db, ids = seeded
    _note(db, "chicken and oats")
    answer = json.dumps({"items": [{"food_id": ids["chicken"], "grams": 150},
                                   {"food_id": ids["oats"], "grams": 50}],
                         "unmatched": [], "text": "Found two foods."})
    await cards.make(db, "notes", client=Scripted(response(text(answer))))
    before = len(db.entries_for_day(day(1)))
    await user.open("/")
    await user.should_see("Yesterday's note")
    await user.should_see("Found two foods.")
    user.find(marker="notes-add").click()
    assert len(db.entries_for_day(day(1))) == before + 2
    await user.open("/")                                     # remembered: no second Add
    await user.should_see(marker="notes-added")
    await user.should_not_see(marker="notes-add")


async def test_not_now_puts_the_card_away(seeded, user: User):
    db, ids = seeded
    _note(db, "chicken")
    answer = json.dumps({"items": [{"food_id": ids["chicken"], "grams": 150}],
                         "text": "Found chicken."})
    await cards.make(db, "notes", client=Scripted(response(text(answer))))
    await user.open("/")
    user.find(marker="notes-dismiss").click()
    await user.open("/")
    await user.should_not_see("Yesterday's note")
    assert cards.data(cards.get(db, "notes", day(0)))["dismissed"] is True


async def test_the_evening_card_remembers_what_was_added(seeded, user: User, monkeypatch):
    db, ids = seeded
    _evenings(db, ids)
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    await cards.make(db, "evening", client=Scripted(response(text("Have the wrap."))))
    first = cards.offer(cards.get(db, "evening", day(0)))[0]
    await user.open("/today")
    user.find(marker=f'evening-add-{first["food_id"]}').click()
    await user.open("/today")                                # after a reload
    count = len(db.entries_for_day(day(0)))
    user.find(marker=f'evening-add-{first["food_id"]}').click()
    assert len(db.entries_for_day(day(0))) == count            # still disabled
    assert first["food_id"] in cards.data(cards.get(db, "evening", day(0)))["added"]


async def test_the_evening_card_can_be_hidden_for_the_day(seeded, user: User, monkeypatch):
    db, ids = seeded
    _evenings(db, ids)
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    await cards.make(db, "evening", client=Scripted(response(text("Have the wrap."))))
    await user.open("/today")
    await user.should_see("Have the wrap.")
    user.find(marker="evening-hide").click()
    assert cards.data(cards.get(db, "evening", day(0)))["dismissed"] is True
    await user.open("/today")                                # after a reload
    await user.should_not_see("Evening top-up")
    assert len(cards.offer(cards.get(db, "evening", day(0)))) >= 1   # its data is kept


async def test_a_failed_evening_card_can_be_hidden_too(seeded, user: User, monkeypatch):
    db, ids = seeded
    _evenings(db, ids)
    monkeypatch.setattr(db_module, "_clock", lambda: "18:30")
    await cards.make(db, "evening", client=Scripted(RuntimeError("overloaded")))
    await user.open("/today")
    await user.should_see(marker="evening-failed")
    user.find(marker="evening-hide").click()
    await user.open("/today")
    await user.should_not_see("Evening top-up")


# --- an experiment's verdict --------------------------------------------------------
def _experiment(db, *, during_days: int = 5, name: str = "No stroopwafels",
                weeks_ago: int = 0) -> dict:
    """Days without a sugary snack (the last ended three days ago) against
    the five days before them with one every day. An empty database: only
    these days are logged. ``weeks_ago`` moves the whole thing back."""
    back = 7 * weeks_ago
    snack = db.upsert_food({"name": "Stroopwafel", "energy_kcal": 450, "sugar_g": 35,
                            "fat_g": 18, "carbs_g": 65})
    meal = db.upsert_food({"name": "Rice and chicken", "energy_kcal": 150,
                           "protein_g": 12, "carbs_g": 18, "fat_g": 3})
    for n in range(8, 13):                               # the baseline: days 8 to 12
        db.add_entry(day(n + back), meal, 700)
        db.add_entry(day(n + back), snack, 60 + 5 * (n % 2))
    for n in range(3, 3 + during_days):                  # during: days 3 to 7
        db.add_entry(day(n + back), meal, 700 + 50 * (n % 2))
    exp_id = db.add_experiment(name, day(7 + back), day(3 + back), "", snack)
    return next(e for e in db.experiments() if e["id"] == exp_id)


def test_the_verdict_gets_the_reports_numbers(db):
    exp = _experiment(db)
    found = cards.verdict_facts(db, TODAY, exp)
    assert found["enough"] is True
    json.dumps(found)
    assert found["experiment"]["name"] == "No stroopwafels"
    assert found["experiment"]["followed_food"] == "Stroopwafel"
    assert found["fully_logged_days"] == {"before": 5, "during": 5}
    sugar = next(n for n in found["nutrients"] if n["what"] == "Sugar")
    assert sugar["during"] < sugar["before"] and sugar["clear"] is True
    assert len(sugar["interval_95"]) == 2
    grams = found["followed_food_grams_per_day"]
    assert grams["before"] == pytest.approx(62.0) and grams["during"] == 0
    few = cards.verdict_facts(db, TODAY, {**exp, "start_day": day(4), "end_day": day(3)})
    assert few["enough"] is False and "Needs 3" in few["why"]


async def test_one_verdict_per_experiment(db):
    exp = _experiment(db)
    client = Scripted(response(text("• It worked: no stroopwafels, and sugar fell "
                                    "by about 21 g a day.")))
    row = await cards.make(db, "verdict", client=client, subject=exp)
    assert row["status"] == "done" and row["day"] == f'{exp["end_day"]}/{exp["id"]}'
    assert row["text"].startswith("• It worked")
    sent = client.sent[0]
    assert "experiment" in sent["system"] and "No stroopwafels" in sent["messages"][0]["content"]
    again = await cards.make(db, "verdict", client=client, subject=exp)
    assert again["text"] == row["text"] and len(client.sent) == 1      # no second call
    longer = {**exp, "end_day": day(1)}                  # run longer: a new verdict later
    assert cards.key("verdict", subject=longer) != row["day"]


async def test_no_verdict_call_with_too_few_days_or_when_off(db):
    exp = _experiment(db, during_days=2)
    client = Scripted(response(text("• Should not be asked.")))
    row = await cards.make(db, "verdict", client=client, subject=exp)
    assert row["status"] == "skipped" and client.sent == []
    other = _experiment(db, name="Again", weeks_ago=3)
    settings.set_value(db, "card_verdict", "off")
    assert await cards.make(db, "verdict", client=client, subject=other) is None
    assert client.sent == []


async def test_experiments_page_shows_the_verdict_of_a_finished_one(db, user, monkeypatch):
    exp = _experiment(db)
    db.add_experiment("Protein at breakfast", day(2), day(-5))          # still running
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    clients = []
    monkeypatch.setattr(chat, "_client", lambda: clients.append(
        Scripted(response(text("• Sugar fell clearly.")))) or clients[-1])
    await user.open("/experiments")
    await user.should_see("What it did")
    await user.should_see("• Sugar fell clearly.", retries=30)
    assert len(clients) == 1                             # the running one has none
    assert cards.get(db, "verdict", f'{exp["end_day"]}/{exp["id"]}')["status"] == "done"


async def test_the_pattern_card_folds_once_read_and_stays_folded(seeded, user: User):
    db, _ = seeded
    cards._claim(db, "pattern", day(0), "t")
    cards._finish(db, "pattern", day(0), "t", "done",
                  "Fibre is up 18% on four weeks ago.\nMost of it came from oats.")
    await user.open("/")
    await user.should_see("Most of it came from oats.")
    user.find(marker="pattern-fold").click()
    await user.should_see(marker="pattern-folded")
    await user.should_not_see("Most of it came from oats.")
    assert cards.data(cards.get(db, "pattern", day(0)))["folded"] is True
    await user.open("/")                                   # a reload keeps it folded
    await user.should_see(marker="pattern-folded")
    await user.should_see("Pattern of the day")
    await user.should_not_see("Most of it came from oats.")
    user.find(marker="pattern-folded").click()             # tap the line to open it
    await user.should_see("Most of it came from oats.")
    assert cards.data(cards.get(db, "pattern", day(0)))["folded"] is False


async def test_tomorrows_card_opens_unfolded(seeded, user: User):
    db, _ = seeded
    cards._claim(db, "pattern", day(1), "t")
    cards._finish(db, "pattern", day(1), "t", "done", "Yesterday's finding.")
    cards.mark(db, "pattern", day(1), folded=True)
    cards._claim(db, "pattern", day(0), "t")
    cards._finish(db, "pattern", day(0), "t", "done", "Today's finding.")
    await user.open("/")
    await user.should_see("Today's finding.")
    await user.should_not_see(marker="pattern-folded")


async def test_yesterdays_note_folds_and_stays_folded(seeded, user: User):
    db, ids = seeded
    _note(db, "chicken")
    answer = json.dumps({"items": [{"food_id": ids["chicken"], "grams": 150}],
                         "text": "Found chicken.\nNothing else matched."})
    await cards.make(db, "notes", client=Scripted(response(text(answer))))
    await user.open("/")
    await user.should_see(marker="notes-add")
    user.find(marker="notes-fold").click()
    await user.should_see(marker="notes-folded")
    await user.should_not_see(marker="notes-add")
    assert cards.data(cards.get(db, "notes", day(0)))["folded"] is True
    await user.open("/")                                   # a reload keeps it folded
    await user.should_see(marker="notes-folded")
    await user.should_see("Yesterday's note")
    user.find(marker="notes-folded").click()               # open it: Add is back
    await user.should_see(marker="notes-add")
    assert cards.data(cards.get(db, "notes", day(0)))["folded"] is False


async def test_only_the_pattern_and_notes_cards_fold(seeded, user: User):
    db, _ = seeded
    cards._claim(db, "evening", day(0), "t")
    cards._finish(db, "evening", day(0), "t", "done", "Some kwark would help.")
    await user.open("/today")
    await user.should_not_see(marker="evening-fold")
