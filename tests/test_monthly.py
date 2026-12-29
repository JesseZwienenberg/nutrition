"""The month in review: the facts the app works out for a month and the one
before (monthly.py), the check that every number in the review is one of
them, the card kind "month" (once per month, the Best model) and the page.
A scripted client: no network."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest
from nicegui.testing import User

from nutrition import cards, chat, clock, day_notes, garmin, monthly, settings
from tests.scenario import nutrients
from tests.test_chat import NS, Scripted, response, text

TODAY = date(2026, 12, 20)
REVIEW = """Here is the review.
## Better
- Sugar fell to 40 g a day from 62.5 g; the difference is clear.
## Worse
• Nothing clear.
## Could improve
* Keep the stroopwafels for the weekend."""


@pytest.fixture(autouse=True)
def it_is_20_december(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 12, 20, 8, 0))


def two_months(db, *, october: int = 20, november: int = 20) -> dict:
    """October with a stroopwafel every day, November with fewer and smaller
    ones; rice and chicken every day, a little different each day."""
    snack = db.upsert_food({"name": "Stroopwafel", **nutrients(
        energy_kcal=450, sugar_g=35, fat_g=18, carbs_g=65)})
    meal = db.upsert_food({"name": "Rijst met kip", **nutrients(
        energy_kcal=150, protein_g=12, carbs_g=18, fat_g=3)})
    beer = db.upsert_food({"name": "Bier", **nutrients(energy_kcal=43, alcohol_g=4)})
    for n in range(1, october + 1):
        d = f"2026-10-{n:02d}"
        db.add_entry(d, meal, 1400 + 50 * (n % 3))
        db.add_entry(d, snack, 170 + 20 * (n % 2))
    for n in range(1, november + 1):
        d = f"2026-11-{n:02d}"
        db.add_entry(d, meal, 1400 + 50 * (n % 3))
        db.add_entry(d, snack, 110 + 10 * (n % 2))
        if n in (7, 14):
            db.add_entry(d, beer, 500 * (n // 7))
    return {"snack": snack, "meal": meal, "beer": beer}


def a_watch(db, month: str, days: range, *, hours: float = 7.5, hrv: float = 60.0,
            sport_every: int = 3) -> None:
    """Nights, days and (every ``sport_every``-th day) a run in ``month``."""
    raw = {"raw": json.dumps({})}
    sleep, hrv_rows, daily, sport = [], [], [], []
    for n in days:
        day = f"{month}-{n:02d}"
        before = f"{month}-{n - 1:02d}" if n > 1 else day
        sleep.append({"day": day, "sleep_s": int((hours + (n % 3) / 4) * 3600),
                      "deep_s": 3600, "light_s": 14400, "rem_s": 5400, "awake_s": 900,
                      "start_local": f"{before} 23:{30 + n % 2 * 20:02d}:00",
                      "end_local": f"{day} 07:15:00", "score": 70 + n % 5,
                      "avg_hr": 55.0, "awake_count": 2, **raw})
        hrv_rows.append({"day": day, "last_night_avg": hrv + n % 4, "status": "BALANCED",
                         **raw})
        daily.append({"day": day, "active_kcal": 300.0 + 10 * (n % 4),
                      "resting_kcal": 1900.0, "steps": 8000 + 100 * (n % 5),
                      "resting_hr": 50 + n % 3, **raw})
        if n % sport_every == 0:
            details = {c: None for c in garmin.WORKOUT_DETAILS}
            sport.append({"activity_id": int(month[5:]) * 100 + n, "parent_id": None,
                          "day": day, "start_local": f"{day} 18:00:00",
                          "type_key": "running" if n % 2 else "lap_swimming",
                          "name": "x", "duration_s": 2700.0, "kcal": 500.0,
                          "avg_hr": 150.0 if n % 2 else 125.0, **details, **raw})
    db.save_garmin("garmin_sleep", sleep)
    db.save_garmin("garmin_hrv", hrv_rows)
    db.save_garmin("garmin_days", daily)
    db.save_garmin("garmin_workouts", sport)


# --- months -----------------------------------------------------------------------------
def test_a_months_days_its_name_and_the_one_before():
    assert monthly.span("2026-11") == ("2026-11-01", "2026-11-30")
    assert monthly.span("2028-02") == ("2028-02-01", "2028-02-29")
    assert monthly.previous("2026-01") == "2025-12"
    assert monthly.label("2026-11") == "November 2026"
    assert monthly.over("2026-11", TODAY) and not monthly.over("2026-12", TODAY)
    assert monthly.is_month("2026-11") and not monthly.is_month("2026-13")


def test_the_months_that_have_ended_newest_first(db):
    two_months(db)
    rice = db.upsert_food({"name": "Rijst", **nutrients(energy_kcal=100)})
    db.add_entry("2026-12-03", rice, 100)                 # December is still going
    db.add_entry("2026-09-30", rice, 100, planned=True)   # a plan is not a log
    assert db.logged_months() == ["2026-12", "2026-11", "2026-10"]
    assert monthly.months(db, TODAY) == ["2026-11", "2026-10"]


# --- the facts --------------------------------------------------------------------------
def test_the_facts_are_the_apps_own_sums(db):
    two_months(db)
    db.set_day_partial("2026-11-20", True)
    found = monthly.facts(db, TODAY, {"month": "2026-11"})
    assert found["enough"] is True
    json.dumps(found)                                     # it is sent as JSON
    this, before = found["this_month"], found["the_month_before"]
    assert this["month"] == "November 2026" and before["month"] == "October 2026"
    assert this["the_log"] == {
        "days_in_the_month": 30, "days_with_food": 20, "fully_logged_days": 19,
        "days_not_fully_logged": 1, "entries": 42, "entries_with_a_time_pct": 0,
        "kcal_from_estimated_foods_pct": 0}
    # the mean is the app's: recomputed here from the day totals
    rows = [r for r in db.daily_totals_range("2026-11-01", "2026-11-30")]
    assert len(rows) == 19
    assert this["nutrients"]["sugar_g"]["mean_per_day"] == pytest.approx(
        sum(r["sugar_g"] for r in rows) / 19, abs=0.05)
    assert this["nutrients"]["energy_kcal"]["unit"] == "kcal"
    sugar = found["change_from_the_month_before"]["sugar_g"]
    assert sugar["difference"] < 0 and sugar["clear"] is True
    assert sugar["interval_95"][0] < sugar["difference"] < sugar["interval_95"][1]
    protein = found["change_from_the_month_before"]["protein_g"]
    assert protein["clear"] is False                      # the same meals both months
    assert this["alcohol"]["drinking_days"] == 2
    assert this["alcohol"]["glasses_in_the_month"] == 6.0
    assert this["alcohol"]["heaviest_days"][0] == {"day": "2026-11-14", "glasses": 4.0}
    assert before["alcohol"]["drinking_days"] == 0
    assert [f["food"] for f in this["foods"]["top_by_kcal"]] == [
        "Rijst met kip", "Stroopwafel", "Bier"]
    assert this["foods"]["new_this_month"] == [{"food": "Bier", "days_eaten": 2}]
    assert this["foods"]["not_eaten_this_month"] == []
    weekend = this["weekdays_and_weekend"]
    assert weekend["weekend"]["days"] + weekend["monday_to_friday"]["days"] == 19


def test_goal_bands_weight_notes_and_about_him(db):
    two_months(db)
    db.set_goal("sugar_g", unhealthy_low=0, healthy_low=0, ideal=30, healthy_high=40,
                unhealthy_high=60, enabled=True)
    db.set_goal("protein_g", unhealthy_low=90, healthy_low=120, ideal=150,
                healthy_high=190, unhealthy_high=250, enabled=False)
    for n, kg in ((2, 80.0), (9, 79.6), (16, 79.5), (23, 79.1), (30, 78.8)):
        db.set_weight(f"2026-11-{n:02d}", kg)
    for n, kg in ((5, 80.6), (12, 80.4), (19, 80.3), (26, 80.1)):
        db.set_weight(f"2026-10-{n:02d}", kg)
    day_notes.set_note(db, "2026-11-07", "Verjaardag Anna, taart niet gelogd")
    settings.set_text(db, "about_me", "Ik train 4 keer per week.")
    found = monthly.facts(db, TODAY, {"month": "2026-11"})
    this = found["this_month"]
    bands = this["nutrients"]["sugar_g"]["days_per_goal_band"]
    # 110 g of stroopwafel is 38.5 g of sugar (in range), 120 g is 42 (high)
    assert bands == {"too_low": 0, "low": 0, "in_range": 10, "high": 10, "too_high": 0}
    assert "days_per_goal_band" not in this["nutrients"]["protein_g"]   # its goal is off
    assert this["mean_daily_grade"] is not None
    assert found["change_from_the_month_before"]["daily_grade"] is not None
    assert this["weight"]["weigh_ins"] == 5
    assert this["weight"]["first_weigh_in"] == "2026-11-02"
    estimate = this["weight"]["energy_use_estimate"]
    assert estimate["interval_95"][0] < estimate["kcal_per_day"] < estimate["interval_95"][1]
    assert this["day_notes"] == [{"day": "2026-11-07",
                                  "note": "Verjaardag Anna, taart niet gelogd"}]
    assert found["about_him_in_his_words"] == "Ik train 4 keer per week."
    assert found["his_goals"]["sugar_g"]["healthy_high"] == 40


def test_too_few_days_no_review_and_no_month_before_no_comparison(db):
    two_months(db, october=5, november=20)
    found = monthly.facts(db, TODAY, {"month": "2026-11"})
    assert found["enough"] is True
    assert found["the_month_before"].startswith("Not compared: October 2026 has 5")
    assert "change_from_the_month_before" not in found
    assert "new_this_month" not in found["this_month"]["foods"]
    few = monthly.facts(db, TODAY, {"month": "2026-10"})
    assert few == {"enough": False,
                   "why": "Needs 10 fully logged days in October 2026; there are 5."}
    assert monthly.facts(db, TODAY, {"month": "2026-12"})["enough"] is False


def test_an_experiment_of_the_month_comes_with_its_verdict(db):
    two_months(db)
    exp = db.add_experiment("Minder stroopwafels", "2026-11-01", "2026-11-14")
    db.add_experiment("In oktober", "2026-10-01", "2026-10-07")
    db.db.execute("INSERT INTO ai_cards(kind, day, status, text, cost) "
                  "VALUES('verdict', ?, 'done', '• Het werkte.', 0)",
                  (f"2026-11-14/{exp}",))
    found = monthly.facts(db, TODAY, {"month": "2026-11"})["this_month"]["experiments"]
    assert found == [{"name": "Minder stroopwafels", "note": "",
                      "first_day": "2026-11-01", "last_day": "2026-11-14",
                      "verdict_written_then": "• Het werkte."}]


# --- the watch --------------------------------------------------------------------------
def test_no_watch_no_word_of_it(db):
    two_months(db)
    found = monthly.facts(db, date(2026, 12, 20), {"month": "2026-11"})
    assert "the_watch" not in found["this_month"]
    assert "the_watch" not in found["the_month_before"]
    assert "the_watch" not in found["change_from_the_month_before"]


def test_a_month_of_the_watch_in_the_facts(db):
    two_months(db)
    a_watch(db, "2026-11", range(1, 31))
    db.rate_workout(1103, 4)
    db.rate_workout(1109, 5)
    db.rate_workout(1106, None)                                   # skipped
    watch = monthly.facts(db, date(2026, 12, 20), {"month": "2026-11"})[
        "this_month"]["the_watch"]
    assert watch["covers"] == {"nights": 30, "days": 30,
                               "the_watch_first_recorded_on": "2026-11-01"}
    assert watch["sleep"] == {
        "mean_hours": 7.8, "shortest_hours": 7.5, "longest_hours": 8.0,
        "mean_sleep_score": 72, "usually_asleep_at": "23:40",
        "usually_awake_at": "07:15",
        "falls_asleep_within_minutes_of_that_on_two_nights_in_three": 10}
    assert (watch["mean_overnight_hrv_ms"], watch["mean_resting_heart_rate"]) == (62, 51)
    assert watch["movement"] == {"mean_steps": 8200, "mean_active_kcal": 315}
    training = watch["training"]
    assert (training["sessions"], training["hours"]) == (10, 7.5)
    assert (training["training_days"], training["rest_days"]) == (10, 18)     # from the 3rd
    assert training["per_sport"] == [
        {"sport": "lap swimming", "first_session_ever": "2026-11-06",
         "sessions": 5, "hours": 3.8, "mean_heart_rate": 125,
         "how_he_felt_1_to_5": None, "sessions_he_rated": 0},
        {"sport": "running", "first_session_ever": "2026-11-03",
         "sessions": 5, "hours": 3.8, "mean_heart_rate": 150,
         "how_he_felt_1_to_5": 4.5, "sessions_he_rated": 2}]


def test_the_watch_against_the_month_before(db):
    two_months(db)
    a_watch(db, "2026-10", range(1, 21), hours=7.5, hrv=60.0)
    a_watch(db, "2026-11", range(1, 31), hours=6.5, hrv=60.0)
    found = monthly.facts(db, date(2026, 12, 20), {"month": "2026-11"})
    assert found["the_month_before"]["the_watch"]["covers"]["nights"] == 20
    moved = found["change_from_the_month_before"]["the_watch"]
    assert moved["sleep_hours"]["difference"] == -1.0 and moved["sleep_hours"]["clear"]
    assert not moved["overnight_hrv_ms"]["clear"]
    assert set(moved) == {"sleep_hours", "sleep_score", "overnight_hrv_ms",
                          "resting_heart_rate", "steps"}


def test_a_watch_that_started_this_month_is_not_compared(db):
    two_months(db)
    a_watch(db, "2026-10", range(30, 32))                         # two nights: too few
    a_watch(db, "2026-11", range(19, 31))
    found = monthly.facts(db, date(2026, 12, 20), {"month": "2026-11"})
    assert found["this_month"]["the_watch"]["covers"]["nights"] == 12
    assert found["the_month_before"]["the_watch"]["covers"]["nights"] == 2
    assert "the_watch" not in found["change_from_the_month_before"]


def test_training_counts_from_the_first_workout(db):
    two_months(db)
    a_watch(db, "2026-11", range(1, 31))
    for w in [w for w in db.all_workouts() if w["day"] < "2026-11-22"]:
        db.set_workout_removed(w["activity_id"])
    training = monthly.facts(db, date(2026, 12, 20), {"month": "2026-11"})[
        "this_month"]["the_watch"]["training"]
    assert training["counted_from"] == "2026-11-24"
    assert (training["sessions"], training["training_days"], training["rest_days"]) == (
        3, 3, 4)


def test_the_review_is_told_about_the_watch():
    assert '"the_watch"' in cards.MONTH_SYSTEM and "first look" in cards.MONTH_SYSTEM


# --- every number is one of the facts ------------------------------------------------------
FACTS = {"mean": 2449.3, "sugar": {"mean_per_day": 62.5, "difference": -22.47},
         "days": 19, "heaviest": [{"day": "2026-11-14", "glasses": 4.0}],
         "note": "at 0,82 of the goal", "clear": True}


def test_numbers_from_the_facts_pass_also_rounded():
    ok = ("Sugar was 62.5 g, down by 22.5 (about 22); 19 days; 2,449 kcal, or "
          "about 2,450 or 2,400. On 14 November 2026 it was 4 glasses, at 0.82 "
          "of the goal. The 95% interval says so.")
    assert monthly.unknown_numbers(ok, FACTS) == []


def test_a_number_that_is_not_a_fact_is_named_once():
    text_ = "Sugar was 63.5 g on 21 days, and again 63.5 g; 2,500 kcal; grade 7.1."
    assert monthly.unknown_numbers(text_, FACTS) == ["63.5", "21", "2,500", "7.1"]
    assert monthly.unknown_numbers("True is not 7.", FACTS) == ["7"]   # a flag is no number
    assert monthly.unknown_numbers("", FACTS) == []


# --- the card -------------------------------------------------------------------------------
def test_the_review_is_tidied_to_headings_and_lines():
    text_, keep = cards.month_parse(None, REVIEW, {"a": 40, "b": 62.5})
    assert text_.splitlines() == [
        "## Better", "• Sugar fell to 40 g a day from 62.5 g; the difference is clear.",
        "## Worse", "• Nothing clear.",
        "## Could improve", "• Keep the stroopwafels for the weekend."]
    assert keep is None
    _, keep = cards.month_parse(None, REVIEW, {"a": 40})
    assert keep == {"unchecked": ["62.5"]}
    assert cards.month_parse(None, "I cannot write this.", {}) == ("", None)


async def test_one_review_per_month_by_the_best_model(db):
    two_months(db)
    client = Scripted(response(NS(type="thinking", thinking="…"), text(REVIEW),
                               tokens=(30_000, 8_000)))
    row = await cards.make(db, "month", today=TODAY, client=client,
                           subject={"month": "2026-11"})
    assert (row["status"], row["day"], row["model"]) == ("done", "2026-11", chat.MODELS["best"])
    assert row["text"].startswith("## Better\n• Sugar fell")
    assert cards.data(row)["unchecked"] == ["62.5"]         # not one of this month's facts
    assert row["cost"] == pytest.approx(chat.cost(chat.MODELS["best"], 30_000, 8_000))
    sent = client.sent[0]
    assert sent["model"] == chat.MODELS["best"] and "thinking" not in sent   # it may think
    assert sent["max_tokens"] == cards.MONTH_MAX_TOKENS
    assert "November 2026" in sent["messages"][0]["content"]
    assert "month in review" in sent["system"]
    again = await cards.make(db, "month", today=TODAY, client=client,
                             subject={"month": "2026-11"})
    assert again["text"] == row["text"] and len(client.sent) == 1      # paid for once
    assert chat.usage(db)["cost"] == pytest.approx(row["cost"])


async def test_the_next_review_gets_the_last_one(db):
    two_months(db)
    db.db.execute("INSERT INTO ai_cards(kind, day, status, text, cost) "
                  "VALUES('month', '2026-10', 'done', '## Could improve\n• Minder suiker.', 0)")
    client = Scripted(response(text(REVIEW)))
    await cards.make(db, "month", today=TODAY, client=client, subject={"month": "2026-11"})
    assert "Minder suiker." in client.sent[0]["messages"][0]["content"]


async def test_no_call_for_a_thin_month_or_when_off(db):
    two_months(db, october=5)
    client = Scripted(response(text(REVIEW)))
    row = await cards.make(db, "month", today=TODAY, client=client,
                           subject={"month": "2026-10"})
    assert row["status"] == "skipped" and "Needs 10" in row["text"] and client.sent == []
    settings.set_value(db, "card_month", "off")
    assert await cards.make(db, "month", today=TODAY, client=client,
                            subject={"month": "2026-11"}) is None
    assert client.sent == []


async def test_a_reply_without_a_review_is_a_failed_card(db):
    two_months(db)
    client = Scripted(response(text("I cannot do that.")))
    row = await cards.make(db, "month", today=TODAY, client=client,
                           subject={"month": "2026-11"})
    assert row["status"] == "failed"


def test_the_other_cards_still_run_fast_without_thinking():
    assert cards.KINDS["pattern"].model == cards.MODEL == chat.MODELS["fast"]
    assert cards.KINDS["weekly"].thinking == {"type": "disabled"}


# --- the page -------------------------------------------------------------------------------
async def test_without_a_key_the_page_says_so_and_writes_nothing(db, user: User):
    two_months(db)
    await user.open("/month")
    await user.should_see("There is no Claude key, so no review can be written.")
    await user.should_see("November 2026")
    await user.should_see("October 2026")
    await user.should_not_see("Write it")
    assert cards.get(db, "month", "2026-11") is None


async def test_no_month_has_ended(db, user: User):
    rice = db.upsert_food({"name": "Rijst", **nutrients(energy_kcal=100)})
    db.add_entry("2026-12-03", rice, 100)
    await user.open("/month")
    await user.should_see("No month has ended yet")


async def test_a_written_review_shows_with_its_sections_and_unchecked_numbers(db, user: User):
    two_months(db)
    client = Scripted(response(text(REVIEW)))
    await cards.make(db, "month", today=TODAY, client=client, subject={"month": "2026-11"})
    db.db.execute("INSERT INTO ai_cards(kind, day, status, text, cost) VALUES("
                  "'month', '2026-10', 'skipped', 'Needs 10 fully logged days.', 0)")
    await user.open("/month")
    await user.should_see("November 2026")
    await user.should_see("Better")                        # the heading, without its ##
    await user.should_not_see("## Better")
    await user.should_see("• Keep the stroopwafels for the weekend.")
    await user.should_see("Not among the app's numbers, so not checked: 62.5.")
    await user.should_see("No review: Needs 10 fully logged days.")


async def test_an_earlier_month_is_written_only_at_a_tap(db, user: User, monkeypatch):
    two_months(db)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    client = Scripted(response(text(REVIEW)), response(text(REVIEW)))
    monkeypatch.setattr(chat, "_client", lambda: client)
    db.db.execute("INSERT INTO ai_cards(kind, day, status, text, cost) VALUES("
                  "'month', '2026-11', 'done', '## Better\n• Al geschreven.', 0)")
    await user.open("/month")
    await user.should_see("• Al geschreven.")
    await user.should_see(marker="month-write-2026-10")
    assert client.sent == []                               # opening the page wrote nothing
    user.find(marker="month-write-2026-10").click()
    await user.should_see("• Keep the stroopwafels for the weekend.")
    assert len(client.sent) == 1 and "October 2026" in client.sent[0]["messages"][0]["content"]
    assert cards.get(db, "month", "2026-10")["status"] == "done"


async def test_the_latest_month_is_written_when_the_page_opens(db, user: User, monkeypatch):
    two_months(db)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    client = Scripted(response(text(REVIEW)))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/month")
    await user.should_see("• Keep the stroopwafels for the weekend.")
    assert len(client.sent) == 1 and "November 2026" in client.sent[0]["messages"][0]["content"]
    await user.should_see(marker="month-write-2026-10")    # the earlier one still waits


async def test_home_leads_to_the_month_in_review(db, user: User):
    await user.open("/")
    await user.should_see(marker="link-month")
