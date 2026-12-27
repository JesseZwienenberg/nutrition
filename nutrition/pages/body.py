"""Body: what the watch recorded next to what was eaten. The last seven days
against his own normal (``sevendays.py``), training per sport, what he burned
and ate per day, the workouts and the nights.

Everything here is shown, nothing is judged: the watch's calories are its own
estimate, and a workout's calories are inside the day's.
"""
from __future__ import annotations

from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import clock, garmin, garmin_sync, mealtimes, sevendays
from ..db import NutritionDB
from ..nutrients import STANDARD_GLASS_G
from ..ui import workout_duration, workout_line, workout_name, workout_remove_button

WORKOUT_DAYS = 14         # the workouts list goes this far back
VERDICTS = {"higher": "Higher than usual", "lower": "Lower than usual",
            "usual": "As usual"}


def _nice(day: str, today: date) -> str:
    d = date.fromisoformat(day)
    delta = (today - d).days
    return ("Today" if delta == 0 else "Yesterday" if delta == 1
            else f"{d:%a} {d.day} {d:%b}")


def _whole(value: float) -> str:
    return f"{value:,.0f}"


def _one(value: float) -> str:
    return f"{value:.1f}"


def _span(value: float) -> str:
    """Seconds as "7 h 05" or "42 min"."""
    return workout_duration(value)


def _clock(value: float) -> str:
    return mealtimes.clock(value)


def burned(row: dict) -> float | None:
    """What the watch says a day burned: resting plus active calories; None
    when it gave neither."""
    parts = [row.get("resting_kcal"), row.get("active_kcal")]
    return sum(p for p in parts if p is not None) if any(
        p is not None for p in parts) else None


def lines(watch: dict, totals: list[dict], bites: dict[str, str],
          today: date, since: str = "") -> dict[str, list[tuple]]:
    """The seven-day comparison as rows to draw: ``{"watch": [...], "food":
    [...]}``, each row ``(key, label, text of a value, unit, Compared, "days" or
    "nights")``.
    Nights are the seven ending this morning; days the seven ending
    yesterday, because today is not over. ``since``: the day activities count
    from; a day before it is no training day and no rest day either."""
    week, normal = sevendays.periods(today - timedelta(days=1))
    nights, nights_before = sevendays.periods(today)
    days = {r["day"]: r for r in watch["days"]}
    food = {r["day"]: r for r in totals}

    def of(rows: dict, key: str, scale: float = 1.0) -> dict:
        return {day: None if row.get(key) is None else row[key] * scale
                for day, row in rows.items()}

    def day_line(key, label, unit, show, by_day):
        return (key, label, show, unit, sevendays.compare(by_day, week, normal), "days")

    def night_line(key, label, unit, show, by_day):
        return (key, label, show, unit,
                sevendays.compare(by_day, nights, nights_before), "nights")

    training = sevendays.training_seconds(watch["workouts"],
                                          [d for d in days if d >= since])
    return {
        "watch": [
            night_line("sleep", "Sleep a night", "", _span,
                       of({r["day"]: r for r in watch["sleep"]}, "sleep_s")),
            night_line("hrv", "HRV overnight", "ms", _whole,
                       of({r["day"]: r for r in watch["hrv"]}, "last_night_avg")),
            night_line("resting-hr", "Resting heart rate", "bpm", _whole,
                       of(days, "resting_hr")),
            day_line("training", "Training a day", "", _span, training),
            day_line("steps", "Steps a day", "", _whole, of(days, "steps")),
            day_line("burned", "Burned a day", "kcal", _whole,
                     {day: burned(row) for day, row in days.items()}),
        ],
        "food": [
            day_line("eaten", "Eaten a day", "kcal", _whole, of(food, "energy_kcal")),
            day_line("carbs", "Carbs a day", "g", _whole, of(food, "carbs_g")),
            day_line("protein", "Protein a day", "g", _whole, of(food, "protein_g")),
            day_line("alcohol", "Alcohol", "glasses a week", _one,
                     of(food, "alcohol_g", sevendays.WEEK / STANDARD_GLASS_G)),
            day_line("last-bite", "Last bite", "", _clock,
                     {day: clock.day_hours(at) for day, at in bites.items()}),
        ],
    }


def _section(text: str) -> None:
    ui.label(text).classes("ph-display text-xl").style("margin-top:22px")


def _small(text: str) -> ui.label:
    return ui.label(text).classes("ph-muted text-xs")


def _line(key: str, label: str, show, unit: str, c: sevendays.Compared,
          noun: str = "days") -> None:
    with ui.row().classes("items-center w-full no-wrap gap-3").style(
            f"padding:10px 0;border-top:1px solid {theme.LINE}").mark(f"seven-{key}"):
        with ui.column().classes("gap-0").style("flex:1;min-width:0"):
            ui.label(label).classes("text-sm")
            if c.normal is not None:
                usually = f"usually {show(c.normal)}{' ' + unit if unit else ''}"
                if c.verdict and c.verdict != "usual":
                    usually = f"{VERDICTS[c.verdict]}: {usually}"
                elif not c.verdict:
                    usually += f" · {c.days} of {sevendays.WEEK} {noun}"
                _small(usually)
            elif c.value is not None:
                _small(f"{c.days} of {sevendays.WEEK} {noun} · your normal after "
                       f"{c.days_to_go} more")
        if c.value is None:
            ui.label(f"no {noun} yet").classes("ph-muted text-sm")
            return
        with ui.row().classes("items-baseline no-wrap").style("gap:5px"):
            colour = theme.INK if c.verdict in ("", "usual") else theme.PRIMARY
            ui.label(show(c.value)).classes("ph-num text-base font-medium").style(
                f"color:{colour}")
            if unit:
                ui.label(unit).classes("ph-muted text-xs").style("white-space:nowrap")


def _seven(rows: dict[str, list[tuple]]) -> None:
    with theme.card(pad=20, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("seven-days"):
            for title, key in (("From your watch", "watch"), ("What you ate", "food")):
                ui.label(title).classes("ph-muted text-xs font-medium").style(
                    "margin:6px 0 6px" if key == "watch" else "margin:18px 0 6px")
                for row in rows[key]:
                    _line(*row)
    _small("Nights: the seven up to this morning. Days: the seven up to "
           "yesterday. Your normal is the 30 days before those. \"Higher\" or "
           "\"lower\" means outside what seven ordinary days would average; "
           "it says nothing about why.").style("margin-left:4px")


def _training(workouts: list[dict], week: list[str], since: str) -> None:
    sports = sevendays.per_sport(sevendays.counted(workouts, since), week)
    with theme.card(pad=20, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("training"):
            if not sports:
                ui.label("No workouts in the last seven days.").classes("ph-muted text-sm")
            for sport in sports:
                with ui.row().classes("items-center w-full no-wrap gap-3").style(
                        "padding:8px 0"):
                    ui.icon("fitness_center").style(f"font-size:20px;color:{theme.PRIMARY}")
                    with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                        ui.label(workout_name(sport)).classes("text-sm font-medium")
                        times = sport["sessions"]
                        _small(f"{times} time{'s' if times != 1 else ''}")
                    ui.label(_span(sport["seconds"])).classes("ph-num text-sm").style(
                        "white-space:nowrap")
    if since > week[0]:
        d = date.fromisoformat(since)
        _small(f"Counted from {d:%a} {d.day} {d:%b}, the day set in Settings.").style(
            "margin-left:4px")


def _energy(watch_days: list[dict], totals: list[dict], partial: set[str],
            today: date) -> None:
    """Per day what the watch says he burned next to what he logged, newest
    first. No difference for today (not over) or a day not fully logged."""
    eaten = {r["day"]: r["energy_kcal"] for r in totals}
    rows = [r for r in reversed(watch_days) if burned(r) is not None][:sevendays.WEEK + 1]
    with theme.card(pad=20, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("energy"):
            if not rows:
                ui.label("Nothing from the watch yet.").classes("ph-muted text-sm")
                return
            with ui.row().classes("w-full no-wrap gap-2 ph-muted text-xs"):
                ui.label("").style("flex:1")
                for head in ("Eaten", "Burned", "Difference"):
                    ui.label(head).style("width:72px;text-align:right")
            for row in rows:
                day, out = row["day"], burned(row)
                ate = eaten.get(day)
                open_day = day == today.isoformat() or day in partial
                with ui.row().classes("items-center w-full no-wrap gap-2").style(
                        f"padding:9px 0;border-top:1px solid {theme.LINE}").mark(
                        f"energy-{day}"):
                    with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                        ui.label(_nice(day, today)).classes("text-sm")
                        if day == today.isoformat():
                            _small("so far")
                        elif day in partial:
                            _small("not fully logged")
                        elif ate is None:
                            _small("nothing logged")
                    cells = [_whole(ate) if ate is not None else "–", _whole(out),
                             "–" if open_day or ate is None else
                             f"{'+' if ate > out else '−'}{_whole(abs(ate - out))}"]
                    for n, text in enumerate(cells):
                        ui.label(text).classes(
                            "ph-num text-sm" + (" ph-muted" if n == 0 and open_day else "")
                        ).style("width:72px;text-align:right;white-space:nowrap")
    _small("In kcal. Burned is the watch's estimate (resting plus active); a "
           "minus means you ate less than it says you burned. The Weight page's "
           "estimate comes from your real weight and is the firmer one.").style(
        "margin-left:4px")


def _workouts(db: NutritionDB, workouts: list[dict], today: date, counts_from: str,
              refresh) -> None:
    """The workouts of the last two weeks, newest first, each with a cross
    that removes it (``refresh`` draws the page again: training counts it too).
    One from before ``counts_from`` says that it is not counted."""
    since = (today - timedelta(days=WORKOUT_DAYS - 1)).isoformat()
    recent = [w for w in reversed(workouts) if w["day"] >= since]

    def row(workout: dict, *, part: bool = False) -> None:
        with ui.row().classes("items-center w-full no-wrap gap-3").style(
                "padding:8px 0" + (" 8px 34px" if part else "")).mark(
                f'workout-{workout["activity_id"]}'):
            if not part:
                ui.icon("fitness_center").style(f"font-size:20px;color:{theme.PRIMARY}")
            with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                ui.label(workout_name(workout)).classes(
                    "text-sm" if part else "text-sm font-medium")
                bits = [] if part else [_nice(workout["day"], today)]
                bits.append(workout_line(workout))
                if not part and workout["day"] < counts_from:
                    bits.append("not counted")
                _small(" · ".join(b for b in bits if b))
            if workout.get("kcal") is not None:
                ui.label(f'{workout["kcal"]:.0f} kcal').classes(
                    "ph-num " + ("ph-muted text-xs" if part else "text-sm")).style(
                    "white-space:nowrap")
            if not part:
                workout_remove_button(db, workout, refresh)

    with theme.card(pad=20, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("body-workouts"):
            if not recent:
                ui.label(f"No workouts in the last {WORKOUT_DAYS} days.").classes(
                    "ph-muted text-sm")
            for workout in recent:
                row(workout)
                for part in workout["parts"]:
                    row(part, part=True)
    _small("A workout's calories are part of the day's burn, not extra.").style(
        "margin-left:4px")


def _nights(watch: dict, today: date) -> None:
    hrv = {r["day"]: r for r in watch["hrv"]}
    resting = {r["day"]: r["resting_hr"] for r in watch["days"]}
    nights = [n for n in reversed(watch["sleep"]) if n.get("sleep_s")][:sevendays.WEEK]
    with theme.card(pad=20, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("nights"):
            if not nights:
                ui.label("No nights from the watch yet.").classes("ph-muted text-sm")
            for night in nights:
                day = night["day"]
                d = date.fromisoformat(day)
                stages = [f"{name} {_span(night[key])}" for name, key in
                          (("deep", "deep_s"), ("REM", "rem_s"), ("awake", "awake_s"))
                          if night.get(key) is not None]
                beats = []
                if hrv.get(day, {}).get("last_night_avg") is not None:
                    beats.append(f'HRV {hrv[day]["last_night_avg"]:.0f} ms')
                if resting.get(day) is not None:
                    beats.append(f"resting {resting[day]} bpm")
                with ui.row().classes("items-center w-full no-wrap gap-3").style(
                        f"padding:9px 0;border-top:1px solid {theme.LINE}").mark(
                        f"night-{day}"):
                    with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                        ui.label("Last night" if d == today else
                                 f"Night to {d:%a} {d.day} {d:%b}").classes("text-sm")
                        if stages:
                            _small(" · ".join(stages))
                        if beats:
                            _small(" · ".join(beats))
                    ui.label(_span(night["sleep_s"])).classes(
                        "ph-num text-base font-medium").style("white-space:nowrap")


def render(db: NutritionDB) -> None:
    today = clock.today()
    start = (today - timedelta(days=sevendays.WEEK + sevendays.NORMAL_DAYS)).isoformat()
    end = today.isoformat()
    totals = db.daily_totals_range(start, end, include_partial=True)
    partial = db.partial_days()
    bites = db.last_bites(start, end)
    since = garmin_sync.count_from(db)
    whole_days = [r for r in totals if r["day"] not in partial]
    week, _ = sevendays.periods(today - timedelta(days=1))

    with theme.page_shell("Body", subtitle="Sleep, training and what you burned, "
                          "next to what you ate", active="body"):
        @ui.refreshable
        def content() -> None:
            watch = db.garmin_range(start, end)
            if not watch["days"] and not watch["workouts"] and not watch["sleep"]:
                with theme.link_card("/settings/garmin", pad=20, mark="body-no-watch"):
                    ui.label("Nothing from your watch yet" if garmin.connected()
                             else "Garmin not connected").classes("ph-display text-lg")
                    ui.label("Settings → Garmin shows the sync and its last error."
                             if garmin.connected() else
                             "Without a Garmin key this page only has what you ate.").classes(
                        "ph-muted text-sm")
            _section("The last seven days")
            _seven(lines(watch, whole_days, bites, today, since))
            _section("Training, last seven days")
            _training(watch["workouts"], week, since)
            _section("Burned and eaten")
            _energy(watch["days"], totals, partial, today)
            _section("Workouts")
            _workouts(db, watch["workouts"], today, since, content.refresh)
            _section("Sleep")
            _nights(watch, today)
            ui.link("Every night, and when you slept", "/sleep").classes(
                "text-sm").style(f"color:{theme.PRIMARY};margin-left:4px").mark(
                "to-sleep")
        content()
