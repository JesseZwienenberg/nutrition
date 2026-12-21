"""The blood-alcohol estimate: the body, the curve and what it does with the
log. Pure maths, no database."""
from __future__ import annotations

import math

import pytest

from nutrition import bloodalcohol as ba
from nutrition import clock


def _at_hour(out: ba.Curve, hour: float) -> float:
    """The drawn level at that hour, the way the page reads it off."""
    return ba._at(out.hours, out.level, hour)


def body(weight=80.0, height=180.0, age=29.0, sex="male") -> ba.Body:
    return ba.Body(weight_kg=weight, height_cm=height, age=age, sex=sex)


def drinks_at(*pairs) -> list[ba.Drink]:
    return [ba.Drink(hours, grams) for hours, grams in pairs]


# --- the body -------------------------------------------------------------------
def test_watson_matches_the_published_example():
    # Watson 1980 for a man of 75 kg, 180 cm, 35 years: about 43 litres
    assert ba.total_body_water(75, 180, 35) == pytest.approx(43.7, abs=0.2)


def test_women_get_their_own_equation():
    assert (ba.total_body_water(70, 170, 35, "female")
            != ba.total_body_water(70, 170, 35, "male"))


def test_r_is_near_the_textbook_figure_but_his_own():
    r = ba.widmark_r(80, 180, 29)
    assert 0.60 < r < 0.85
    # fat holds no water, so a heavier man of the same height gets a lower r
    assert ba.widmark_r(110, 180, 29) < r


def test_age_on_counts_years():
    assert ba.age_on("1997-04-23", "2026-12-20") == pytest.approx(29.7, abs=0.1)


def test_promille_by_mass_is_lower_than_by_volume():
    assert ba.per_mille_by_mass(1.0) == pytest.approx(1 / 1.055, abs=1e-6)


# --- the curve -------------------------------------------------------------------
def test_no_drinks_no_curve():
    out = ba.curve([], [], body())
    assert not out.any_drinks and out.hours == [] and out.peak == 0


def test_a_single_drink_rises_then_falls_to_nothing():
    out = ba.curve(drinks_at((20.0, 20.0)), [], body())
    assert out.peak > 0
    assert out.peak_at > 20.0                       # it takes a while to arrive
    assert out.level[-1] < ba.CLEAR_BELOW           # and it does leave again
    assert out.clears_at is not None and out.clears_at > out.peak_at


def test_back_to_nothing_is_not_read_off_the_way_up():
    """On the way up the blood is under the mark too; that is not "clear"."""
    out = ba.curve(drinks_at((20.0, 40.0)), [], body())
    assert out.clears_at > out.peak_at
    assert out.clears_at - out.peak_at > 1.0


def test_the_body_loses_about_beta_an_hour():
    """A big dose on an empty stomach, then a straight run down: the model
    has to lose what every measurement of a drinking man says it loses."""
    hours, level = ba.run(drinks_at((20.0, 80.0)), [], body())
    at = {}
    for want in (24.0, 25.0, 26.0):
        i = min(range(len(hours)), key=lambda k: abs(hours[k] - want))
        at[want] = level[i]
    assert at[24.0] - at[25.0] == pytest.approx(ba.BETA, abs=0.015)
    assert at[25.0] - at[26.0] == pytest.approx(ba.BETA, abs=0.015)


def test_more_alcohol_is_more_in_the_blood():
    one = ba.curve(drinks_at((20.0, 14.0)), [], body())
    three = ba.curve(drinks_at((20.0, 14.0), (20.5, 14.0), (21.0, 14.0)), [],
                     body())
    assert three.peak > one.peak * 2


def test_food_lowers_the_peak_and_delays_it():
    """The point of reading the food log: a drink after dinner is absorbed
    slowly, and the liver takes a bigger share of it on the way through."""
    glasses = drinks_at((20.0, 14.0), (20.75, 14.0))
    empty = ba.curve(glasses, [], body())
    after_dinner = ba.curve(glasses, [ba.Meal(19.0, 800.0)], body())
    assert after_dinner.peak < empty.peak * 0.85
    assert after_dinner.peak_at > empty.peak_at


def test_one_drink_lands_where_the_drinking_experiments_put_it():
    """About 0.12 permil for a standard drink on an empty stomach and roughly
    half that with a meal, for a man of this size."""
    one = drinks_at((20.0, 12.0))
    fasted = ba.curve(one, [], body()).peak
    fed = ba.curve(one, [ba.Meal(19.5, 700.0)], body()).peak
    assert fasted == pytest.approx(0.12, abs=0.03)
    assert 0.3 < fed / fasted < 0.7


def test_it_stays_under_a_plain_widmark_worst_case():
    """Widmark with no absorption deficit and no elimination during the
    evening is the cautious number; this is deliberately not that."""
    glasses = drinks_at(*[(20.0 + i * 0.75, 14.0) for i in range(5)])
    out = ba.curve(glasses, [ba.Meal(18.5, 700.0)], body())
    widmark = 70.0 / (out.r * 80.0)
    assert out.peak < widmark


def test_a_heavier_body_dilutes_the_same_drinks():
    glasses = drinks_at((20.0, 14.0), (21.0, 14.0))
    assert (ba.curve(glasses, [], body(weight=100.0)).peak
            < ba.curve(glasses, [], body(weight=70.0)).peak)


def test_the_band_holds_the_line_and_is_wider_than_it():
    out = ba.curve(drinks_at((20.0, 28.0)), [], body(), now_hours=22.0)
    assert len(out.low) == len(out.high) == len(out.hours)
    assert all(lo - 1e-9 <= value <= hi + 1e-9
               for lo, value, hi in zip(out.low, out.level, out.high))
    assert out.now_low < out.now < out.now_high
    # a slower liver takes longer to finish
    assert out.clears_at_high > out.clears_at


def test_the_night_before_last_is_not_this_night():
    """The evening before is always simulated, so a drink at 23:30 carries
    over; an afternoon the day before that had worn off hours earlier is a
    different night and belongs on neither the chart nor the peak (Jesse,
    20 December: a chart over thirty hours with the wrong peak on it)."""
    out = ba.curve(drinks_at((-10.0, 28.0), (-9.0, 14.0),      # yesterday noon
                             (19.0, 14.0), (19.75, 14.0)),     # tonight
                   [], body(), now_hours=20.5)
    assert [d.hours for d in out.drinks] == [19.0, 19.75]
    assert out.alcohol_g == 28.0
    assert out.peak_at > 19.0                    # tonight's peak, not yesterday's
    assert out.hours[0] >= 19.0 - ba.BEFORE_FIRST - 0.1
    assert out.hours[-1] < 30.0


def test_a_drink_before_midnight_is_part_of_this_night():
    out = ba.curve(drinks_at((-0.5, 28.0), (0.5, 14.0)), [], body())
    assert [d.hours for d in out.drinks] == [-0.5, 0.5]
    assert out.began == -0.5
    assert out.hours[0] < 0


def test_a_day_with_last_night_s_small_hours_and_an_evening_shows_the_evening():
    """Friday 18 December: the small hours of Thursday night came first,
    then a Friday evening. One chart held both, nineteen empty hours
    apart, and added their alcohol together (Jesse, 20 December).
    """
    out = ba.curve([ba.Drink(-0.2, 12.0, "", False),     # Thursday, before midnight
                    ba.Drink(0.05, 12.0),                # its small hours
                    ba.Drink(19.9, 12.8)],               # Friday evening
                   [], body())
    assert [d.hours for d in out.drinks] == [19.9]
    assert out.alcohol_g == 12.8                  # not 36.8
    assert out.hours[0] > 18.0 and out.hours[-1] < 30.0
    assert out.peak_at > 19.9


def test_a_night_that_runs_past_midnight_is_whole():
    """Thursday's night: a drink before midnight and another after it. The
    one after is logged on Friday, and the night is shown on Thursday, so
    the day after has to be loaded or the curve stops climbing early.
    """
    out = ba.curve([ba.Drink(23.8, 12.0), ba.Drink(24.05, 12.0, "", False)],
                   [], body())
    assert [d.hours for d in out.drinks] == [23.8, 24.05]
    assert out.alcohol_g == 24.0
    assert out.peak_at > 24.0                     # the peak is after midnight
    assert out.hours[-1] > out.peak_at + 1.0      # and the fall is on the chart


def test_back_to_nothing_is_never_before_the_peak():
    """16 December: a big night before and a small one of its own. "Back to
    nothing" was read from the whole run's peak, which belonged to the
    night before, so it came out at 22:30 against a peak at 23:17 and the
    chart was cut off while the line was still climbing.
    """
    out = ba.curve([ba.Drink(-4.0, 60.0), ba.Drink(22.3, 11.6)], [], body())
    assert out.clears_at > out.peak_at
    assert out.hours[-1] > out.peak_at            # the top is on the chart
    assert out.level[-1] < out.peak                # and it is falling at the end
    assert out.peak < 0.2                          # its own night, not the big one


def test_a_night_that_never_cleared_stays_one_night():
    """Drinks an hour apart all evening are one stretch, however many."""
    out = ba.curve(drinks_at(*[(19.0 + i, 14.0) for i in range(5)]), [], body())
    assert len(out.drinks) == 5 and out.began == 19.0


def test_the_drawn_curve_stops_soon_after_it_clears():
    """The model runs on past what can be seen; the chart should not."""
    out = ba.curve(drinks_at((20.0, 28.0)), [], body())
    assert out.hours[-1] <= out.clears_at + ba.AFTER_CLEAR + 0.1
    assert out.hours[-1] > out.peak_at           # the fall is still on it
    # and so is the peak, give or take where the clock's grid falls: the
    # drawn points are on whole five minutes, the peak is wherever it is
    assert max(out.level) == pytest.approx(out.peak, abs=0.001)


def test_the_curve_is_drawn_up_to_now_even_so():
    """Looking at tonight at 01:30, hours after one glass: the curve still
    reaches where he stands, flat as it is there."""
    out = ba.curve(drinks_at((20.0, 14.0)), [], body(), now_hours=25.5)
    assert out.clears_at + ba.AFTER_CLEAR < 25.5          # trimmed before now
    assert out.hours[-1] == pytest.approx(25.5, abs=0.1)  # and drawn to it


def test_now_is_read_off_the_curve():
    out = ba.curve(drinks_at((20.0, 28.0)), [], body(), now_hours=27.0)
    assert out.now == pytest.approx(0.0, abs=ba.CLEAR_BELOW)
    early = ba.curve(drinks_at((20.0, 28.0)), [], body(), now_hours=21.0)
    assert early.now > 0.1


def test_back_to_nothing_shows_as_nothing():
    """The card writes every level with two decimals, so the moment it
    calls "back to nothing" has to be one the chart does not label
    0.02 (Jesse, 21 December: it did).
    """
    out = ba.curve(drinks_at((20.0, 28.0)), [], body())
    at_clear = _at_hour(out, out.clears_at)
    assert at_clear < ba.CLEAR_BELOW
    assert f"{at_clear:.2f}" == "0.00"
    # and it is not reached before the blood has actually fallen that far
    assert _at_hour(out, out.clears_at - 0.5) > at_clear


def test_a_new_night_takes_more_than_the_eye():
    """What counts as nothing left on a chart is not what counts as a
    fresh start: a drink taken with a tenth of a glass still in him
    is the same night, and ``_stretches`` keeps its own threshold.
    """
    assert ba.NEW_NIGHT_BELOW > ba.CLEAR_BELOW
    one_night = ba.curve(drinks_at((20.0, 28.0), (23.5, 14.0)), [], body())
    assert len(one_night.drinks) == 2


def test_nothing_is_created_or_lost():
    """What the liver took out plus what is still in him can never be more
    than he drank."""
    glasses = drinks_at((20.0, 14.0), (21.0, 14.0), (22.0, 14.0))
    out = ba.curve(glasses, [], body())
    assert max(out.level) * out.r * 80.0 <= sum(d.alcohol_g for d in glasses)


def test_hours_past_midnight_keep_counting():
    out = ba.curve(drinks_at((23.5, 28.0)), [], body())
    assert out.peak_at > 24.0
    assert ba.clock_label(out.peak_at).startswith("00:")


def test_the_drawn_points_sit_on_the_clock():
    """Whole five minutes past midnight, whenever the first drink was, so
    the axis can label the round half hours and nothing else.
    """
    out = ba.curve(drinks_at((20.31, 28.0)), [], body())
    for hour in out.hours:
        assert round(hour * 60) % 5 == 0
    assert "22:30" in [ba.clock_label(h) for h in out.hours]


def test_how_often_the_hours_are_labelled():
    """Always a whole number of half hours, and few enough to read."""
    for span in (0.5, 2.0, 3.5, 5.0, 9.0, 14.0, 30.0):
        step = ba.tick_minutes(span)
        assert step % 30 == 0
        assert 1440 % step == 0                  # so it holds across midnight
        assert span * 60 / step <= ba.MOST_TICKS or step == ba.TICK_MINUTES[-1]
    assert ba.tick_minutes(3.4) == 30            # a short night: every half hour
    assert ba.tick_minutes(5.0) == 60
    assert ba.tick_minutes(12.0) == 120


def test_which_midnight_a_night_runs_through():
    assert ba.midnight_in([20.0, 23.0]) is None          # an evening, no more
    assert ba.midnight_in([22.0, 26.0]) == 24.0          # into the next day
    assert ba.midnight_in([-1.5, 3.0]) == 0.0            # out of the one before
    assert ba.midnight_in([]) is None


def test_clock_label_wraps_the_day():
    assert ba.clock_label(20.5) == "20:30"
    assert ba.clock_label(25.25) == "01:15"


# --- from the log ------------------------------------------------------------------
def rows(*entries) -> list[dict]:
    out = []
    for day, eaten_at, alcohol, kcal in entries:
        out.append({"day": day, "eaten_at": eaten_at, "alcohol_g": alcohol,
                    "energy_kcal": kcal, "name": "Beer"})
    return out


def test_from_entries_splits_drinks_from_food():
    drinks, meals, untimed_g, untimed = ba.from_entries(
        rows(("2026-12-19", "20:00", 14.0, 140.0),
             ("2026-12-19", "18:30", 0.0, 800.0)), "2026-12-19")
    assert [(d.hours, d.alcohol_g) for d in drinks] == [(20.0, 14.0)]
    assert sorted(m.hours for m in meals) == [18.5, 20.0]   # a beer is food too
    assert (untimed_g, untimed) == (0.0, 0)


def test_the_evening_before_sits_on_negative_hours():
    drinks, _, _, _ = ba.from_entries(
        rows(("2026-12-18", "23:00", 14.0, 140.0),
             ("2026-12-19", "00:30", 14.0, 140.0)),
        "2026-12-19", "2026-12-18")
    assert sorted(d.hours for d in drinks) == [-1.0, 0.5]


def test_only_the_day_s_own_untimed_drinks_are_counted():
    """A neighbouring day's are not this day's business."""
    rows_ = rows(("2026-12-18", None, 14.0, 140.0),
                 ("2026-12-19", None, 14.0, 140.0),
                 ("2026-12-19", "21:00", 14.0, 140.0))
    _, _, untimed_g, untimed = ba.from_entries(
        rows_, "2026-12-19", "2026-12-18", "2026-12-20")
    assert (untimed_g, untimed) == (14.0, 1)


def test_the_day_after_comes_along_too():
    drinks, _, _, _ = ba.from_entries(
        rows(("2026-12-20", "00:30", 14.0, 140.0)),
        "2026-12-19", "2026-12-18", "2026-12-20")
    assert [(d.hours, d.on_day) for d in drinks] == [(24.5, False)]


def test_a_drink_without_a_time_is_counted_apart_never_placed():
    drinks, meals, untimed_g, untimed = ba.from_entries(
        rows(("2026-12-19", None, 14.0, 140.0),
             ("2026-12-19", "21:00", 14.0, 140.0)), "2026-12-19")
    assert len(drinks) == 1 and untimed == 1 and untimed_g == 14.0
    assert all(m.hours == 21.0 for m in meals)


def test_other_days_are_ignored():
    drinks, _, _, _ = ba.from_entries(
        rows(("2026-12-01", "20:00", 14.0, 140.0)), "2026-12-19", "2026-12-18")
    assert drinks == []


def test_a_day_that_ends_later_puts_the_small_hours_last(monkeypatch):
    monkeypatch.setattr(clock, "_day_end_hours", 4)
    drinks, _, _, _ = ba.from_entries(
        rows(("2026-12-19", "00:30", 14.0, 140.0)), "2026-12-19")
    assert drinks[0].hours == 24.5


def test_weight_on_takes_the_trend_around_that_day():
    trend = [{"day": "2026-12-01", "trend_kg": 80.0},
             {"day": "2026-12-10", "trend_kg": 79.0}]
    assert ba.weight_on(trend, "2026-12-05") == 80.0
    assert ba.weight_on(trend, "2026-12-20") == 79.0
    assert ba.weight_on(trend, "2026-11-01") == 80.0     # before the first
    assert ba.weight_on([], "2026-12-20") is None


def test_body_from_needs_all_four():
    assert ba.body_from(None, "1997-04-23", "male", 80.0, "2026-12-20") is None
    assert ba.body_from(180.0, None, "male", 80.0, "2026-12-20") is None
    assert ba.body_from(180.0, "1997-04-23", "male", None, "2026-12-20") is None
    person = ba.body_from(180.0, "1997-04-23", "male", 80.0, "2026-12-20")
    assert person.weight_kg == 80.0 and person.age > 29
    # an unknown sex falls back to the equation it has always used
    assert ba.body_from(180.0, "1997-04-23", "", 80.0, "2026-12-20").sex == "male"


def test_the_untimed_count_reaches_the_curve():
    out = ba.curve(drinks_at((20.0, 14.0)), [], body(), untimed_g=28.0,
                   untimed_count=2)
    assert out.untimed_count == 2 and out.untimed_g == 28.0


# --- the data layer and the page ---------------------------------------------------
def _an_evening(db, day: str, glasses: int = 4, dinner: bool = True) -> int:
    """One beer of 4% every 45 minutes from 20:00, dinner at 18:30."""
    beer = db.upsert_food({"name": "Bier", "energy_kcal": 43, "alcohol_g": 4.0})
    food = db.upsert_food({"name": "Pasta", "energy_kcal": 160, "protein_g": 6})
    if dinner:
        db.set_entry_time(db.add_entry(day, food, 450), "18:30")
    for i in range(glasses):
        entry = db.add_entry(day, beer, 250)       # 250 g of 4% is one glass
        db.set_entry_time(entry, f"{20 + (i * 45) // 60:02d}:{(i * 45) % 60:02d}")
    return beer


def test_drinking_evenings_finds_the_nights_with_times(db):
    beer = _an_evening(db, "2026-12-18")
    db.add_entry("2026-12-10", beer, 1000)          # drunk, but no time on it
    water = db.upsert_food({"name": "Water", "energy_kcal": 0})
    db.set_entry_time(db.add_entry("2026-12-12", water, 300), "20:00")
    assert db.drinking_evenings() == ["2026-12-18"]


def test_drinking_evenings_is_newest_first_and_capped(db):
    _an_evening(db, "2026-12-18", glasses=1, dinner=False)
    _an_evening(db, "2026-12-19", glasses=1, dinner=False)
    assert db.drinking_evenings() == ["2026-12-19", "2026-12-18"]
    assert db.drinking_evenings(1) == ["2026-12-19"]


def test_a_trace_of_alcohol_is_no_evening(db):
    kombucha = db.upsert_food({"name": "Kombucha", "energy_kcal": 20,
                               "alcohol_g": 0.03})
    db.set_entry_time(db.add_entry("2026-12-18", kombucha, 330), "20:00")
    assert db.drinking_evenings() == []


def test_the_small_hours_of_a_night_are_not_a_night_of_their_own(db):
    """A day whose drinking is over before NIGHT_FROM, after a day that had
    drinks, is the tail of that night: it is shown there, not twice."""
    beer = db.upsert_food({"name": "Bier", "energy_kcal": 43, "alcohol_g": 4.0})
    db.set_entry_time(db.add_entry("2026-12-17", beer, 300), "23:40")
    db.set_entry_time(db.add_entry("2026-12-18", beer, 300), "00:20")
    assert db.drinking_evenings() == ["2026-12-17"]


def test_the_small_hours_alone_are_still_a_night(db):
    """With no drink the day before, there is no night to show them on."""
    beer = db.upsert_food({"name": "Bier", "energy_kcal": 43, "alcohol_g": 4.0})
    db.set_entry_time(db.add_entry("2026-12-18", beer, 300), "01:30")
    assert db.drinking_evenings() == ["2026-12-18"]


def test_a_day_with_an_evening_of_its_own_is_listed(db):
    beer = db.upsert_food({"name": "Bier", "energy_kcal": 43, "alcohol_g": 4.0})
    db.set_entry_time(db.add_entry("2026-12-17", beer, 300), "23:40")
    db.set_entry_time(db.add_entry("2026-12-18", beer, 300), "00:20")
    db.set_entry_time(db.add_entry("2026-12-18", beer, 300), "21:00")
    assert db.drinking_evenings() == ["2026-12-18", "2026-12-17"]


async def test_the_page_asks_for_his_body_first(db, user):
    _an_evening(db, "2026-12-18")
    await user.open("/alcohol")
    await user.should_see("In your blood")
    await user.should_see(marker="blood-settings-link")


async def test_a_night_without_a_weigh_in_says_so(db, user):
    from nutrition import settings
    settings.set_height_cm(db, 180)
    settings.set_birth_date(db, "1997-04-23")
    _an_evening(db, "2026-12-18")
    await user.open("/alcohol")
    await user.should_see(marker="blood-no-weight")


async def test_the_page_draws_the_night(db, user):
    from nutrition import settings
    settings.set_height_cm(db, 180)
    settings.set_birth_date(db, "1997-04-23")
    db.set_weight("2026-12-15", 80.0)
    _an_evening(db, "2026-12-18")
    await user.open("/alcohol")
    await user.should_see("In your blood")
    await user.should_see(marker="blood-day")
    await user.should_see("Peak")
    await user.should_see("Back to nothing")
    await user.should_see("How this is worked out")


async def test_the_page_says_which_drinks_had_no_time(db, user):
    from nutrition import settings
    settings.set_height_cm(db, 180)
    settings.set_birth_date(db, "1997-04-23")
    db.set_weight("2026-12-15", 80.0)
    beer = _an_evening(db, "2026-12-18", glasses=2)
    db.add_entry("2026-12-18", beer, 500)           # two more, without a time
    await user.open("/alcohol")
    await user.should_see(marker="blood-untimed")


async def test_without_a_drink_with_a_time_it_says_so(db, user):
    from nutrition import settings
    settings.set_height_cm(db, 180)
    settings.set_birth_date(db, "1997-04-23")
    db.set_weight("2026-12-15", 80.0)
    beer = db.upsert_food({"name": "Bier", "energy_kcal": 43, "alcohol_g": 4.0})
    db.add_entry("2026-12-18", beer, 500)
    await user.open("/alcohol")
    await user.should_see("No drink logged with a time yet")
