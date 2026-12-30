"""Activities: every sport the watch recorded. Per sport how often, how long,
the heart rate and the calories; the sports side by side; the sessions that
stand out; and every session, with how he said it went.

Six queries at most (every whole workout with its details and rating, and for
"The night after" and "Food and training" the watch's nights and days, the daily
totals, the days not fully logged and the entries with a time); the sums are
``activities.py``'s, and a tap on a range or a measure asks nothing. Every sport
counts from its own first session, and all of them together from the first
workout of any sport.
It shows and does not judge: the watch's calories are its own estimate.
"""
from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import quote

from nicegui import ui

from nutrition.core import theme

from .. import (activities, clock, foodsleep, garmin, nightafter,
                trainingfood, workoutrating)
from .. import ui as app_ui
from ..db import NutritionDB
from ..nutrients import STANDARD_GLASS_G
from ..ui import workout_duration, workout_line, workout_name, workout_remove_button, workout_reps

RANGES = [(30, "30 days"), (90, "90 days"), (365, "Year"), (None, "All")]
NEW_DAYS = 7              # how long a record is a new one
SHOWN = 20                # sessions in the list before "Show all"
RECORDS = [("strongest", "Felt strongest"), ("hardest", "Hardest"),
           ("longest", "Longest"), ("highest_hr", "Highest heart rate"),
           ("high_zone", "Most time in zones 4 and 5")]
ABOUT = {
    "per_week": "How many times a week on average, counted from the first session of "
                "that sport, and how many times in all.",
    "sessions": "How many times in this period.",
    "avg_seconds": "The average session, on the watch's timer.",
    "avg_hr": "The heart rate of an average minute of the sport: a long session "
              "counts for more than a short one.",
    "avg_kcal": "An average session, as the watch counts it. That includes what "
                "you would have burned anyway in that time.",
    "active_per_min": "Calories a minute without the resting burn the watch counts "
                      "inside a workout: what the sport itself costs.",
    "avg_load": "Garmin's training load of an average session: how much it asks "
                "of your body, from heart rate and time.",
}


def _nice(day: str, today: date) -> str:
    d = date.fromisoformat(day)
    delta = (today - d).days
    return ("Today" if delta == 0 else "Yesterday" if delta == 1
            else f"{d:%a} {d.day} {d:%b}" + (f" {d.year}" if d.year != today.year else ""))


def _ago(days: int | None) -> str:
    return ("" if days is None else "today" if days == 0 else "yesterday" if days == 1
            else f"{days} days ago")


def _times(count: int) -> str:
    return f"{count} time{'s' if count != 1 else ''}"


def show(key: str, value: float | None) -> str:
    """A summary's number as text, without its unit; "–" when not known."""
    if value is None:
        return "–"
    if key == "avg_seconds":
        return workout_duration(value)
    if key == "per_week":
        return _a_week(value)
    if key == "active_per_min":
        return f"{value:.1f}"
    return f"{value:,.0f}"


def _a_week(per_week: float) -> str:
    """ "1.5"; a sport done once in a long while is "<0.1", never "0.0"."""
    return "<0.1" if 0 < per_week < 0.05 else f"{per_week:.1f}"


def often(sport: dict, start: str, today: date) -> tuple[str, str, str]:
    """How often as (number, unit, small print): ("1.5", "a week", "6 times
    since Tue 22 Dec"), or ("2", "times", "since Tue 22 Dec") while the sport is
    too new to say. "In all" when the range picked (``start``) begins later than
    the sport."""
    since = ""
    if sport["first"] >= start:
        day = _nice(sport["first"], today)
        since = f'since {day.lower() if day in ("Today", "Yesterday") else day}'
    if sport["per_week"] is None:
        number, unit = _times(sport["sessions"]).split()
        return number, unit, since
    return (_a_week(sport["per_week"]), "a week",
            f'{_times(sport["sessions"])} {since or "in all"}')


def _section(text: str) -> None:
    ui.label(text).classes("ph-display text-xl").style("margin-top:22px")


def _small(text: str) -> ui.label:
    return ui.label(text).classes("ph-muted text-xs")


def _headline(rows: list[dict], first: str, start: str, today: date) -> None:
    days = activities.span_days(first, start, today)
    all_of_it = activities.summary(rows, days, today)
    with app_ui.stat_grid():
        if all_of_it["per_week"] is not None:
            app_ui.stat("Sessions a week", _a_week(all_of_it["per_week"]))
        app_ui.stat("Sessions", f'{all_of_it["sessions"]:,}')
        app_ui.stat("Trained", workout_duration(all_of_it["seconds"]) or "0 min")
        app_ui.stat("Sports", str(len({activities.sport_of(w) for w in rows})))
        if all_of_it["per_week"] is None and all_of_it["days_since"] is not None:
            app_ui.stat("Last session", _ago(all_of_it["days_since"]).capitalize())
    if days:
        over = f"Over {days} day{'s' if days != 1 else ''}"
        if first >= start:
            over += ", from your first recorded workout"
        if days < activities.MIN_DAYS_FOR_A_WEEK:
            over += f". How often a week shows after {activities.MIN_DAYS_FOR_A_WEEK} days"
        elif days < activities.SETTLED_DAYS:
            over += (". That is short for an average: how often a week can still "
                     "change a lot")
        _small(over + ".").style("margin-left:4px").mark("activities-over")


def _number(label: str, value: str, unit: str = "") -> None:
    with ui.column().classes("gap-0").style("min-width:0"):
        with ui.row().classes("items-baseline no-wrap").style("gap:4px"):
            ui.label(value).classes("ph-num text-base font-medium").style(
                "white-space:nowrap")
            if unit:
                ui.label(unit).classes("ph-muted text-xs")
        _small(label)


def _sport(sport: dict, rows: list[dict], start: str, today: date) -> None:
    """One sport's card; a tap opens its own page (``pages/sport.py``)."""
    with theme.link_card(f'/activities/{quote(sport["type_key"], safe="")}', pad=18,
                         cls="w-full", mark=f'open-{sport["type_key"]}'):
        with ui.column().classes("w-full gap-0").mark(f'sport-{sport["type_key"]}'):
            with ui.row().classes("items-center w-full no-wrap gap-3").style(
                    "padding-right:14px"):               # the arrow of a card that opens
                ui.icon("fitness_center").style(f"font-size:20px;color:{theme.PRIMARY}")
                ui.label(workout_name(sport)).classes("text-base font-medium").style(
                    "flex:1;min-width:0")
                _small(f'last: {_ago(sport["days_since"])}')
            number, unit, small = often(sport, start, today)
            with ui.row().classes("items-baseline w-full").style(
                    "gap:2px 6px;margin-top:10px").mark(f'often-{sport["type_key"]}'):
                ui.label(number).classes("ph-num ph-stat-value")
                ui.label(unit).classes("text-sm")
                if small:
                    ui.label(small).classes("ph-muted text-sm").style(
                        "margin-left:auto")
            with ui.element("div").classes("w-full").style(
                    "display:grid;grid-template-columns:repeat(3,minmax(0,1fr));"
                    "gap:10px;margin-top:12px"):
                _number("Duration", show("avg_seconds", sport["avg_seconds"]))
                _number("Heart rate", show("avg_hr", sport["avg_hr"]),
                        "bpm" if sport["avg_hr"] is not None else "")
                _number("Calories", show("avg_kcal", sport["avg_kcal"]),
                        "kcal" if sport["avg_kcal"] is not None else "")
            notes = [f"{label} {text}" for label, text in
                     activities.extras(sport["type_key"], rows)]
            if sport["rated"]:
                notes.append(f'felt {sport["avg_rating"]:.1f} of 5 '
                             f'({_times(sport["rated"])} asked)')
            if sport["sessions"] == 1:
                notes.append("one session: its own numbers, not an average yet")
            if notes:
                _small(" · ".join(notes)).style("margin-top:10px")
            with ui.row().classes("items-center no-wrap").style(
                    f"gap:4px;margin-top:12px;color:{theme.PRIMARY}"):
                ui.label("All its numbers").classes("text-sm font-medium")
                ui.icon("chevron_right").style("font-size:18px")


def _side_by_side(sports: list[dict], state: dict) -> None:
    @ui.refreshable
    def bars() -> None:
        key, _, unit = next(m for m in activities.MEASURES if m[0] == state["measure"])
        if key == "per_week" and all(s["per_week"] is None for s in sports):
            key, unit = "sessions", ""             # too few days to say "a week"
        rows = activities.compared(sports, key)
        with ui.column().classes("w-full gap-0").mark("side-by-side"):
            if not rows:
                ui.label("The watch gave no such number for these sessions.").classes(
                    "ph-muted text-sm")
            for row in rows:
                with ui.column().classes("w-full gap-0").style("padding:7px 0").mark(
                        f'bar-{row["type_key"]}'):
                    with ui.row().classes("items-baseline w-full no-wrap gap-2"):
                        ui.label(workout_name(row)).classes("text-sm").style(
                            "flex:1;min-width:0")
                        ui.label(show(key, row["value"])).classes(
                            "ph-num text-sm font-medium").style("white-space:nowrap")
                        if unit:
                            ui.label(unit).classes("ph-muted text-xs")
                        if key == "per_week":
                            ui.label(f'· {_times(row["sessions"])}').classes(
                                "ph-muted text-xs").style("white-space:nowrap")
                    with ui.element("div").classes("w-full").style(
                            f"height:6px;border-radius:3px;background:{theme.TRACK};"
                            "margin-top:5px"):
                        ui.element("div").style(
                            f'height:6px;border-radius:3px;background:{theme.PRIMARY};'
                            f'width:{max(2.0, row["share"] * 100):.1f}%')
            new = [s for s in sports if s["per_week"] is None] if key == "per_week" else []
            if new:
                _small("Less than a week old, so not here yet: " + ", ".join(
                    f'{workout_name(s)} ({_times(s["sessions"])})' for s in new) + ".").style(
                    "margin-top:8px").mark("too-new")
            _small(ABOUT[key]).style("margin-top:8px")

    def pick(key: str) -> None:
        state["measure"] = key
        for k, button in buttons.items():
            button.classes(remove="on", add="on" if k == key else "")
            button.props(f'aria-pressed={"true" if k == key else "false"}')
        bars.refresh()

    buttons: dict = {}
    with theme.card(pad=18, cls="w-full"):
        with ui.row().classes("w-full").style("gap:6px;margin-bottom:8px").props(
                'role="group" aria-label="What to compare"'):
            for key, label, _ in activities.MEASURES:
                on = key == state["measure"]
                buttons[key] = ui.button(
                    label, color=None, on_click=lambda k=key: pick(k)).props(
                    f'flat no-caps dense aria-pressed={"true" if on else "false"}'
                    ).classes("ph-seg-btn" + (" on" if on else "")).style(
                    f"min-height:44px;border:1px solid {theme.LINE}").mark(f"measure-{key}")
        bars()


def _record_value(kind: str, workout: dict) -> str:
    if kind == "strongest":
        return f'felt {workout["rating"]} of 5'
    if kind == "hardest":
        return f'load {workout["training_load"]:.0f}'
    if kind == "longest":
        return workout_duration(workout["duration_s"])
    if kind == "highest_hr":
        return f'{workout["max_hr"]:.0f} bpm'
    return workout_duration(activities.high_seconds(workout))


def _records(rows: list[dict], today: date) -> None:
    found = activities.records(rows)
    with theme.card(pad=18, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("records"):
            if not found:
                ui.label("No sessions yet.").classes("ph-muted text-sm")
            for n, (kind, title) in enumerate(k for k in RECORDS if k[0] in found):
                ui.label(title).classes("ph-muted text-xs font-medium").style(
                    "margin:14px 0 2px" if n else "margin:0 0 2px")
                for workout in found[kind]:
                    with ui.row().classes("items-baseline w-full no-wrap gap-3").style(
                            "padding:5px 0").mark(f"record-{kind}"):
                        ui.label(f'{workout_name(workout)} · '
                                 f'{_nice(workout["day"], today)}').classes(
                            "text-sm").style("flex:1;min-width:0")
                        ui.label(_record_value(kind, workout)).classes(
                            "ph-num text-sm").style("white-space:nowrap")
    _small("A watch on the wrist can read a heart rate too high for a moment. "
           "Training load and time in the high zones are the firmer signs of a "
           "hard session. \"Felt strongest\" is your own answer after a "
           "workout (4 or 5).").style("margin-left:4px")


def _night_after(nights: list[dict], workouts: list[dict], glasses: dict[str, float]
                 ) -> None:
    """Sleep, sleep score, HRV and resting heart rate the night after each
    sport against the nights after a rest day, and after late against early
    training. Over every night since the first workout, not the range picked above."""
    groups = nightafter.split(nights, workouts, glasses)
    if not groups["sports"] and not groups["rest"]:
        return
    _section("The night after")
    state = {"sport": None}
    sports = sorted(groups["sports"], key=lambda k: (-len(groups["sports"][k]), k))
    rest = len(groups["rest"])

    @ui.refreshable
    def one_sport() -> None:
        key = state["sport"]
        name = workout_name({"type_key": key}).lower()
        _small(f'{len(groups["sports"][key])} night'
               f'{"s" if len(groups["sports"][key]) != 1 else ""} after {name}, '
               f'{rest} after a rest day. The number is the average after {name}.'
               ).style("margin-bottom:6px")
        app_ui.compared_rows(nightafter.compare(groups["sports"][key], groups["rest"]),
                  f"after {name}", "after a rest day", "night-after-sport")

    def pick(key: str) -> None:
        state["sport"] = key
        for k, button in buttons.items():
            button.classes(remove="on", add="on" if k == key else "")
            button.props(f'aria-pressed={"true" if k == key else "false"}')
        one_sport.refresh()

    buttons: dict = {}
    with theme.card(pad=18, cls="w-full"):
        if sports:
            state["sport"] = sports[0]
            with ui.row().classes("w-full").style("gap:6px;margin-bottom:10px").props(
                    'role="group" aria-label="Which sport"'):
                for key in sports:
                    on = key == state["sport"]
                    buttons[key] = ui.button(
                        workout_name({"type_key": key}), color=None,
                        on_click=lambda k=key: pick(k)).props(
                        f'flat no-caps dense aria-pressed={"true" if on else "false"}'
                        ).classes("ph-seg-btn" + (" on" if on else "")).style(
                        f"min-height:44px;border:1px solid {theme.LINE}").mark(
                        f"night-{key}")
            one_sport()
        else:
            ui.label("No night after a day with sport yet.").classes("ph-muted text-sm")
    if groups["late"] or groups["early"]:
        with theme.card(pad=18, cls="w-full"):
            ui.label("Training close to bed").classes("text-sm font-medium")
            hours = f"{nightafter.LATE_HOURS:.0f}"
            _small(f'{len(groups["late"])} night'
                   f'{"s" if len(groups["late"]) != 1 else ""} after training that '
                   f'ended less than {hours} hours before you fell asleep, '
                   f'{len(groups["early"])} after training that ended earlier. The '
                   'number is the average after late training.').style(
                "margin:2px 0 6px")
            app_ui.compared_rows(nightafter.compare(groups["late"], groups["early"]),
                      "after late training", "after earlier training", "night-after-late")
    left_out = groups["with_a_drink"]
    _small("Over every night since your first recorded workout, not the period picked "
           "above. A night is set against the day before it. "
           + (f"{left_out} night{'s' if left_out != 1 else ''} after an evening with "
              "a drink left out: alcohol moves these numbers by itself. "
              if left_out else "Nights after an evening with a drink are left out. ")
           + "A link in your own nights, not proof: a day with sport differs from a "
             "rest day in more than the sport.").style("margin-left:4px")


def _n(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _too_early(one: str, other: str) -> str:
    from ..experiments import MIN_DAYS
    return (f"Too early to tell: {one} and {other} so far, and it takes at least "
            f"{MIN_DAYS} of each.")


def _eaten_back(s: foodsleep.Slope | None, when: str) -> str:
    """ "That day you ate 35 kcal more per 100 kcal the watch counted as
    active (95% interval 5 to 65)." or that it is not clear, or ""."""
    if s is None or s.per is None:
        return ""
    b, low, high = s.per
    span = f"{low:+.0f} to {high:+.0f}".replace("-", "−")
    if not s.clear:
        return (f"{when}: no clear link with how much you burned "
                f"({b:+.0f} kcal eaten per 100 kcal active, 95% interval {span})."
                ).replace("-", "−")
    return (f"{when} you ate {abs(b):.0f} kcal {'more' if b > 0 else 'less'} per "
            f"100 kcal the watch counted as active (95% interval {span}).")


def _food_and_training(state: dict, workouts: list[dict], today: date) -> None:
    """Eating back, moving less the day after, and fuel before a session:
    over every day since the first workout, not the range picked above."""
    days = state["watch_days"]
    if not days:
        return
    kind = trainingfood.kinds(days, workouts, today.isoformat())
    totals = state["totals"]
    back = trainingfood.eating_back(days, kind, totals, today.isoformat())
    moved = trainingfood.moving_after(days, kind)
    fuel = trainingfood.fuel(trainingfood.sessions(workouts, state["entries"]))
    if not (back["training"] or back["rest"] or moved["compared"] or fuel["compared"]):
        return
    _section("Food and training")
    if back["training"] or back["rest"]:
        with theme.card(pad=18, cls="w-full"):
            ui.label("Eating back").classes("text-sm font-medium")
            _small(f'{_n(back["training"], "training day")} and '
                   f'{_n(back["rest"], "rest day")} that you logged in full. The '
                   'number is the average on a training day.').style("margin:2px 0 6px")
            app_ui.compared_rows(
                back["compared"], "on a training day", "on a rest day", "eating-back",
                of="day", too_early=_too_early(
                    _n(back["training"], "training day"), _n(back["rest"], "rest day")))
            for line in (_eaten_back(back["same_day"], "That day"),
                         _eaten_back(back["next_day"], "The day after")):
                if line:
                    _small(line).style("margin-top:6px")
    if moved["compared"]:
        with theme.card(pad=18, cls="w-full"):
            ui.label("A rest day after training").classes("text-sm font-medium")
            _small(f'{_n(moved["after_training"], "rest day")} after a training day, '
                   f'{moved["after_rest"]} after another rest day. The number is the '
                   'average after a training day.').style("margin:2px 0 6px")
            app_ui.compared_rows(
                moved["compared"], "after a training day", "after a rest day",
                "moving-after", of="day", too_early=_too_early(
                    _n(moved["after_training"], "rest day") + " after training",
                    f'{moved["after_rest"]} after a rest day'))
    if fuel["compared"]:
        hours = f"{trainingfood.FED_HOURS:.0f}"
        note = {}
        if fuel["per_carbs"] is not None and fuel["per_carbs"].clear:
            note = {"rating": [foodsleep.slope_text(
                fuel["per_carbs"],
                f"Per {trainingfood.CARB_STEP:.0f} g of carbs in the "
                f"{trainingfood.FUEL_HOURS:.0f} hours before")]}
        with theme.card(pad=18, cls="w-full"):
            ui.label("Fuel before a session").classes("text-sm font-medium")
            _small(f'{_n(fuel["fed"], "rated session")} with your last bite within '
                   f'{hours} hours before the start, {fuel["fasted"]} with a longer '
                   'gap. The number is the average with a recent bite.').style(
                "margin:2px 0 6px")
            app_ui.compared_rows(fuel["compared"], "with a bite shortly before",
                                 "with a longer gap", "fuel", of="session", notes=note)
    _small("Over every day since your first recorded workout, not the period picked "
           "above. A rest day has no workout at all; a day with only a walk is neither. "
           "Food counts on fully logged days, a bite only with a time (when you started eating), and "
           "never today. \"Active\" calories are the watch's estimate. Links in your "
           "own days, not proof.").style("margin-left:4px")


def _record_tag(words: list[str], day: str, today: date) -> None:
    new = (today - date.fromisoformat(day)).days < NEW_DAYS
    color = theme.PRIMARY if new else theme.MUTED
    ui.label(f'{"New record" if new else "Record"}: {", ".join(words)}').classes(
        "text-xs font-medium").style(
        f"color:{color};border:1px solid {theme.LINE};border-radius:999px;"
        "padding:1px 9px").mark("record-tag")


def _split(seconds: float, gap: float | None) -> None:
    """A swim's fastest 100 m, with the gap to the best before it."""
    with ui.row().classes("items-baseline gap-1"):
        _small("Fastest 100 m")
        _small(activities.clock_time(seconds)).classes("ph-num")
        if gap is not None:
            ui.label(activities.split_text(gap)).classes("ph-num text-xs").style(
                f"color:{theme.GOOD if gap < 0 else theme.MUTED}").mark("split")


def _sessions(db: NutritionDB, rows: list[dict], today: date, state: dict, refresh) -> None:
    newest = list(reversed(rows))
    shown = newest if state["all"] else newest[:SHOWN]

    def more() -> None:
        state["all"] = True
        refresh()

    best = activities.best_of_sport(state["rows"])         # over all time, not the range
    splits = activities.splits(state["rows"])
    with theme.card(pad=18, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("sessions"):
            for workout in shown:
                with ui.row().classes("items-center w-full no-wrap gap-3").style(
                        "padding:8px 0").mark(f'session-{workout["activity_id"]}'):
                    with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                        with ui.row().classes("items-center").style("gap:2px 8px"):
                            ui.label(workout_name(workout)).classes("text-sm font-medium")
                            if words := best.get(workout["activity_id"]):
                                _record_tag(words, workout["day"], today)
                        bits = [_nice(workout["day"], today), workout_line(workout)]
                        _small(" · ".join(b for b in bits if b))
                        workout_reps(db, workout)
                        if workout["activity_id"] in splits:
                            _split(workout["fastest_100_s"], splits[workout["activity_id"]])
                        if workout.get("rating") is not None:
                            _small(f'Felt: {workoutrating.words(workout["rating"])}')
                    if workout.get("kcal") is not None:
                        ui.label(f'{workout["kcal"]:.0f} kcal').classes(
                            "ph-num text-sm").style("white-space:nowrap")
                    workout_remove_button(db, workout, refresh)
            if len(newest) > len(shown):
                ui.button(f"Show all {len(newest)}", on_click=more).props(
                    "flat no-caps").style("margin-top:6px").mark("sessions-all")
    _small("A workout's calories are part of the day's burn, not extra. The "
           "cross takes a session out of the app; Garmin keeps it. A record is "
           "within its own sport and beats at least "
           f"{activities.MIN_BEFORE_RECORD} earlier sessions; hardest goes by "
           "training load."
           + (" Beside a swim's fastest 100 m is the gap to your best before it."
              if splits else "")).style(
        "margin-left:4px")


def render(db: NutritionDB) -> None:
    today = clock.today()
    state = {"days": None, "measure": "per_week", "all": False,
             "rows": db.all_workouts(), "nights": [], "glasses": {},
             "watch_days": [], "totals": {}, "entries": []}
    if state["rows"]:
        state["nights"] = db.nights()
        state["watch_days"] = db.watch_days()
        # from the day before the first workout or night: its evening counts.
        # A day without a log has no glasses; a day not fully logged has
        # glasses (a night out is often that day) but no totals to compare.
        first = (date.fromisoformat(min(
            [state["rows"][0]["day"]] + [n["day"] for n in state["nights"][:1]]))
            - timedelta(days=1)).isoformat()
        logged = db.daily_totals_range(first, today.isoformat(), include_partial=True)
        partial = db.partial_days()
        state["glasses"] = {r["day"]: (r["alcohol_g"] or 0.0) / STANDARD_GLASS_G
                            for r in logged}
        state["totals"] = {r["day"]: r for r in logged if r["day"] not in partial}
        state["entries"] = db.timed_entries(first, today.isoformat())

    with theme.page_shell("Activities", subtitle="Each sport: how often, how long, "
                          "how hard, and how it went", active="activities"):
        if not state["rows"]:
            with theme.link_card("/settings/garmin", pad=20, mark="activities-none"):
                ui.label("No workouts from your watch yet" if garmin.connected()
                         else "Garmin not connected").classes("ph-display text-lg")
                ui.label("A workout shows here after the watch has synced. Settings "
                         "→ Garmin shows the sync and its last error."
                         if garmin.connected() else
                         "This page shows the workouts your Garmin watch records.").classes(
                    "ph-muted text-sm")
            return

        def pick(days: int | None) -> None:
            state["days"] = days
            content.refresh()

        def reload() -> None:           # a session was removed or put back
            state["rows"] = db.all_workouts()
            content.refresh()

        app_ui.range_picker(RANGES, state["days"], pick)

        @ui.refreshable
        def content() -> None:
            start = activities.range_start(state["days"], today)
            rows = activities.in_range(state["rows"], start)
            workouts = activities.counted(rows)         # RepCounter is none
            every = activities.per_sport(rows, activities.first_days(state["rows"]),
                                         start, today)
            sports = [s for s in every if s["type_key"] != activities.REPCOUNTER]
            _headline(workouts, activities.first_day(state["rows"]), start, today)
            if not workouts:
                ui.label("No workouts in this period.").classes(
                    "ph-muted text-sm").style("margin-top:12px")
            else:
                _section("Per sport")
                for sport in sports:
                    _sport(sport, [w for w in workouts
                                   if activities.sport_of(w) == sport["type_key"]],
                           start, today)
                _section("Side by side")
                _side_by_side(sports, state)
                _section("Sessions that stand out")
                _records(workouts, today)
            for sport in every:
                if sport not in sports:
                    _section("Not counted as a workout")
                    _sport(sport, [w for w in rows if not activities.counts(w)],
                           start, today)
            _night_after(state["nights"], state["rows"], state["glasses"])
            _food_and_training(state, state["rows"], today)
            if rows:
                _section("Every session")
                _sessions(db, rows, today, state, reload)
        content()
