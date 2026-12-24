"""Experiments: try a change for a while and see what it did. The numbers
come from ``experiments.py``; this page lists the experiments, makes new ones
and lays the reports out."""
from __future__ import annotations

from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import clock, experiments, levers
from .. import ui as ui_
from ..db import NutritionDB, display_name, today_iso
from ..ui import fmt, food_picker_dialog, grade_band

DEFAULT_DAYS = 14
MAX_DAYS = 120
IDEA_DAYS = 56            # ideas come from what moved the grade in the last 8 weeks
IDEA_MIN_DAYS = 14        # ...when at least this many of them were fully logged
IDEA_MIN_GAIN = 0.05      # a mean grade this much higher at half as much: worth trying
IDEAS = 3


def _short(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} {d:%b}"


def _signed(value: float, unit: str) -> str:
    text = fmt(abs(value), unit) if unit else f"{abs(value):.1f}"
    return f"{'+' if value > 0 else '−' if value < 0 else '±'}{text}"


def _number(value: float | None, unit: str) -> str:
    if value is None:
        return "–"
    return fmt(value, unit) if unit else f"{value:.1f}"


def _row(row: experiments.Row, label: str | None = None) -> None:
    """One line of a report: before, during, and the difference with its
    interval; the difference is coloured when the mean moved towards the
    healthy range (green) or away from it (red)."""
    color = {"closer": theme.GOOD, "further": theme.WARN}.get(row.moved, theme.INK)
    ui.label(label or row.label).classes("text-sm").style(
        "min-width:0;overflow-wrap:anywhere")
    ui.label(_number(row.before, row.unit)).classes("ph-num text-sm ph-muted").style(
        "text-align:right")
    ui.label(_number(row.during, row.unit)).classes("ph-num text-sm").style(
        "text-align:right")
    with ui.column().classes("gap-0 items-end"):
        if row.before is None or row.during is None:
            ui.label("–").classes("ph-num text-sm ph-muted")
            return
        ui.label(_signed(row.during - row.before, row.unit)).classes(
            "ph-num text-sm font-semibold").style(f"color:{color};white-space:nowrap")
        if row.interval is not None:
            _, low, high = row.interval
            ui.label(f"{_signed(low, row.unit)} to {_signed(high, row.unit)}").classes(
                "ph-num ph-muted").style("font-size:10.5px;white-space:nowrap")


def side(on: bool) -> str:
    return "with the change" if on else "as usual"


def _schedule(exp: dict, today: str) -> None:
    """A coin-flip experiment's days: what today and tomorrow are, and a
    square per day (filled: with the change; a ring around today)."""
    on = experiments.on_days(exp)
    tomorrow = (date.fromisoformat(today) + timedelta(days=1)).isoformat()
    words = [f"{name}: {side(on[day])}" for name, day in (("Today", today),
                                                           ("tomorrow", tomorrow))
             if day in on]
    if words:
        ui.label(" · ".join(words)).classes("text-sm font-medium").style(
            "margin-top:8px").mark(f'exp-today-{exp["id"]}')
    with ui.row().classes("w-full").style("gap:4px;margin-top:8px").props(
            f'role="img" aria-label="{sum(on.values())} of {len(on)} days with the '
            'change"'):
        for day, with_it in on.items():
            ui.element("div").style(
                f"width:14px;height:14px;border-radius:4px;box-sizing:border-box;"
                + (f"background:{theme.PRIMARY};" if with_it
                   else f"border:1.5px solid {theme.MUTED};")
                +
                f"opacity:{1 if day <= today else .45};"
                + (f"outline:2px solid {theme.INK};outline-offset:1px"
                   if day == today else "")).tooltip(f"{_short(day)}: {side(with_it)}")
    ui.label(f"{sum(on.values())} of {len(on)} days with the change (filled), "
             "picked by a coin and fixed from the start.").classes(
        "ph-muted").style("font-size:11px;margin-top:4px")


def _report(db: NutritionDB, exp: dict, totals: dict[str, dict], goals: dict,
            foods: dict[int, dict], refresh, nights: list[dict] = ()) -> None:
    food = foods.get(exp["food_id"]) if exp["food_id"] else None
    food_grams = None
    if food:
        b_start, _ = experiments.baseline(exp["start_day"], exp["end_day"])
        food_grams = db.food_grams_by_day(experiments.food_family(food, foods),
                                          b_start, exp["end_day"])
    r = experiments.report(exp, totals, goals, food_grams=food_grams)
    coin = experiments.is_flip(exp)
    state_text = {"planned": f'starts {_short(r.start)}',
                  "running": f"day {r.day_number} of {r.length}",
                  "finished": "finished"}[r.state]
    with theme.card(pad=18, cls="w-full"):
        with ui.row().classes("items-start w-full no-wrap gap-2"):
            with ui.column().classes("gap-0 grow").style("min-width:0"):
                ui.label(exp["name"]).classes("ph-display text-xl")
                ui.label(f"{_short(r.start)} to {_short(r.end)} · {state_text}"
                         + (" · coin flip" if coin else "")).classes("text-sm").style(
                    f"color:{theme.PRIMARY if r.state == 'running' else theme.MUTED}")
            with ui.button(icon="more_vert").props(
                    'flat round dense color=grey-7 aria-label="Experiment actions"'):
                with ui.menu():
                    if r.state == "running":
                        ui.menu_item("Stop today", lambda: (
                            db.end_experiment(exp["id"], today_iso()), refresh()))
                    if r.state != "planned":
                        ui.menu_item("Run a week longer", lambda: (
                            db.end_experiment(exp["id"], (
                                max(date.fromisoformat(exp["end_day"]), clock.today())
                                + timedelta(days=7)).isoformat()), refresh()))
                    ui.menu_item("Delete", lambda: (
                        db.delete_experiment(exp["id"]), refresh()))
        if exp["note"]:
            ui.label(exp["note"]).classes("ph-muted text-sm")
        if coin:
            _schedule(exp, today_iso())
        if r.state == "planned":
            ui.label("Each day the app says whether it is a day with the change; "
                     "those days are compared with the days as usual." if coin else
                     f"It will be compared with {_short(r.baseline_start)} to "
                     f"{_short(r.baseline_end)}.").classes("ph-muted text-sm")
            return
        if not (r.days_during or (coin and r.days_before)):
            ui.label("Nothing to compare yet: the first full day counts from "
                     "tomorrow.").classes("ph-muted text-sm").style("margin-top:8px")
            return
        first, second = ("As usual", "With the change") if coin else ("Before", "During")

        with ui.row().classes("w-full").style("flex-wrap:wrap;gap:6px 0;margin-top:8px"):
            for label, value in ((f"Grade {first.lower()}", r.grade_before),
                                 (f"Grade {second.lower()}", r.grade_during)):
                with ui.column().classes("gap-0").style("flex:1 1 120px;padding:4px"):
                    ui.label("–" if value is None else f"{value:.1f}").classes(
                        "ph-display text-3xl leading-none").style(
                        f"color:{grade_band(value)[1] if value is not None else theme.MUTED}")
                    ui.label(f"{label} · average intake").classes("ph-muted text-xs")

        grid = ("display:grid;grid-template-columns:minmax(0,1.3fr) repeat(2,"
                "minmax(0,.8fr)) minmax(0,1.2fr);gap:8px 8px;align-items:start;"
                "width:100%;margin-top:10px")
        with ui.element("div").style(grid):
            for head in ("", first, second, "Difference"):
                ui.label(head).classes("ph-muted text-xs").style(
                    "text-align:right" if head else "")
            if r.daily is not None:
                _row(r.daily)
            for row in r.rows:
                _row(row, f"{row.label} ({row.unit})")
            if r.food is not None and food is not None:
                _row(r.food, f"{display_name(food)} (g)")
        watch = experiments.watch_rows(exp, list(nights))
        if watch:
            ui.label("Your watch: the night after each day").classes(
                "text-sm font-medium").style("margin-top:14px")
            with ui.element("div").style(grid).mark(f'exp-watch-{exp["id"]}'):
                for head in ("", first, second, "Difference"):
                    ui.label(head).classes("ph-muted text-xs").style(
                        "text-align:right" if head else "")
                for row in watch:
                    _row(row)
            ui.label("Not coloured: the app has no healthy range for sleep or heart "
                     "rate. The sleep score is the watch's own estimate.").classes(
                "ph-muted").style("font-size:11px;margin-top:6px")
        ui.label(
            (f"Means per fully logged day: {r.days_during} with the change, "
             f"{r.days_before} as usual, all inside the experiment. " if coin else
             f"Means per fully logged day: {r.days_during} during, {r.days_before} "
             f"before ({_short(r.baseline_start)} to {_short(r.baseline_end)}). ")
            + "Under each difference its 95% interval (Welch), from "
            f"{experiments.MIN_DAYS} days a side. Days are not independent, so "
            "read it as how noisy the comparison is. Green: the mean moved "
            "towards your healthy range; red: away from it."
            ).classes("ph-muted").style("font-size:11px;margin-top:10px")
    if r.state == "finished":
        # Claude's read of the result, written once when the experiment has ended.
        ui_.ai_card(db, "verdict", title="What it did",
                    writing="Claude is reading the result…",
                    footnote="Claude's reading of the numbers above; the numbers "
                             "are the app's.",
                    subject=exp, next_time="It is written once per experiment.",
                    style="margin-top:-8px")


def ideas(db: NutritionDB, goals: dict, rows: list[dict]) -> list[levers.Lever]:
    """Experiments worth trying, from the Trends section "What moves your
    grade": foods whose half portion would have raised his mean daily grade
    over the last IDEA_DAYS days the most. A food that a running or coming
    experiment already follows is left out."""
    today = clock.today()
    start = (today - timedelta(days=IDEA_DAYS)).isoformat()
    end = (today - timedelta(days=1)).isoformat()
    totals = {r["day"]: r for r in db.daily_totals_range(start, end)}
    if len(totals) < IDEA_MIN_DAYS:
        return []
    found = levers.levers(totals, levers.by_food(db.expanded_entries(start, end)), goals)
    busy = {e["food_id"] for e in rows if e["food_id"] and e["end_day"] >= today.isoformat()}
    return [x for x in found if x.gain >= IDEA_MIN_GAIN and x.food_id not in busy][:IDEAS]


def _new(db: NutritionDB, foods: dict[int, dict], refresh,
         found: list[levers.Lever] = ()) -> None:
    chosen: dict = {"food": None}
    with theme.card(pad=18, cls="w-full"):
        ui.label("New experiment").classes("ph-display text-xl")
        ui.label("Name the change, pick how long. It is compared with the same "
                 "number of days before it starts, or let the app pick the days."
                 ).classes("ph-muted text-sm")

        def use(idea: levers.Lever) -> None:
            name.value = f"Half as much {idea.name}"
            note.value = (f"From your data: over the last {IDEA_DAYS // 7} weeks, half as "
                          f"much {idea.name} would have given a mean daily grade "
                          f"{idea.gain:+.2f} higher ({idea.days} days with it).")
            chosen["food"] = db.get_food(idea.food_id)
            food_line.refresh()
            ui.notify("Filled in: check it, then Start", type="positive")

        if found:
            with ui.column().classes("w-full gap-1").style("margin-top:10px").mark(
                    "exp-ideas"):
                ui.label("Ideas from your data").classes("text-sm").style(
                    "font-weight:600")
                for idea in found:
                    with ui.row().classes("w-full items-center gap-2 no-wrap"):
                        with ui.column().classes("gap-0 grow").style("min-width:0"):
                            ui.label(f"Half as much {idea.name}").classes(
                                "text-sm").style("overflow-wrap:anywhere")
                            ui.label(f"Mean daily grade {idea.gain:+.2f} at half as much "
                                     f"and the rest the same, last {IDEA_DAYS // 7} weeks "
                                     f"({idea.days} days with it)").classes(
                                "ph-muted text-xs")
                        ui.button("Use", on_click=lambda i=idea: use(i)).props(
                            "flat no-caps dense color=primary").mark(
                            f"exp-idea-{idea.food_id}")
        name = ui.input("What will you change?",
                        placeholder="No cookies on weekdays").props(
            "outlined dense").classes("w-full").style("margin-top:10px").mark("exp-name")
        with ui.row().classes("w-full gap-3").style("flex-wrap:wrap;margin-top:8px"):
            start = ui.input("First day", value=today_iso()).props(
                "outlined dense type=date").style("flex:1 1 150px").mark("exp-start")
            days = ui.number("Days", value=DEFAULT_DAYS, step=1, format="%d").props(
                "outlined dense").style("flex:1 1 90px").mark("exp-days")
        note = ui.input("Note (optional)").props("outlined dense").classes(
            "w-full").style("margin-top:8px")
        flip = ui.switch("Let the app pick the days (coin flip)").style(
            "margin-top:6px").mark("exp-flip")
        ui.label("Then each day is a day with the change or a day as usual, half "
                 "of each, and the app tells you which (also on Home). It compares "
                 "those days with each other, so a training block, a holiday or the "
                 "season is on both sides and can't pass for the effect. For a change "
                 "you can switch on and off per day; pick an even number of days, "
                 "four weeks or more if you can.").classes("ph-muted text-xs")

        @ui.refreshable
        def food_line() -> None:
            with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                    "margin-top:6px"):
                if chosen["food"]:
                    ui.label(f'Following: {display_name(chosen["food"])}').classes(
                        "text-sm grow")
                    ui.button("Clear", on_click=lambda: (
                        chosen.update(food=None), food_line.refresh())).props(
                        "flat no-caps dense color=grey-7")
                else:
                    ui.button("Follow one food in particular (optional)",
                              icon="add", on_click=lambda: food_picker_dialog(
                                  db, db.foods(), lambda f: (
                                      chosen.update(food=f), food_line.refresh()),
                                  title="Which food?")).props(
                        "flat no-caps dense color=primary").style("margin-left:-6px")
        food_line()

        def create() -> None:
            try:
                first = date.fromisoformat(start.value or "")
            except ValueError:
                ui.notify("Pick a first day", type="warning")
                return
            length = int(days.value or 0)
            if not 1 <= length <= MAX_DAYS:
                ui.notify(f"Between 1 and {MAX_DAYS} days", type="warning")
                return
            if not (name.value or "").strip():
                ui.notify("Give it a name", type="warning")
                return
            db.add_experiment(
                name.value, first.isoformat(),
                (first + timedelta(days=length - 1)).isoformat(), note.value or "",
                chosen["food"]["id"] if chosen["food"] else None,
                coin_flip=bool(flip.value))
            ui.notify("Experiment started", type="positive")
            refresh()

        ui.button("Start", icon="science", on_click=create, color=None).props(
            "unelevated no-caps").style(
            f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:14px;"
            "padding:8px 18px;margin-top:10px").mark("exp-create")


def render(db: NutritionDB) -> None:
    with theme.page_shell("Experiments", subtitle="Try a change, see what it did",
                          active="experiments"):
        @ui.refreshable
        def content() -> None:
            rows = db.experiments()
            goals = db.goals()
            totals: dict[str, dict] = {}
            foods: dict[int, dict] = {}
            nights = db.nights() if rows else []
            if rows:
                first = min(experiments.baseline(e["start_day"], e["end_day"])[0]
                            for e in rows)
                last = max(e["end_day"] for e in rows)
                totals = {r["day"]: r for r in db.daily_totals_range(first, last)}
                if any(e["food_id"] for e in rows):
                    foods = {f["id"]: f for f in db.foods(
                        include_variations=True, include_archived=True)}
            with ui.element("div").classes("ph-grid w-full").style(
                    "grid-template-columns:repeat(auto-fit,minmax(min(400px,100%),1fr));"
                    "align-items:start"):
                with ui.column().classes("w-full gap-5"):
                    if not rows:
                        with theme.card(pad=18, cls="w-full"):
                            ui.label("No experiments yet").classes("ph-display text-xl")
                            ui.label("An experiment answers one question with your "
                                     "own data: did this change do anything? For "
                                     "example two weeks without cookies, or protein "
                                     "at every breakfast.").classes("ph-muted text-sm")
                    for exp in rows:
                        _report(db, exp, totals, goals, foods, content.refresh, nights)
                with ui.column().classes("w-full gap-5"):
                    _new(db, foods, content.refresh, ideas(db, goals, rows))
        content()
