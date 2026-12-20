"""Diary: a scrollable, photo-forward timeline of what you've actually
eaten, a card per day, newest first — a visual complement to Today's
single-day editing view and Patterns' zoomed-out aggregates."""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import clock, planner, settings
from ..db import NutritionDB, variation_label
from ..nutrients import DISPLAY_NUTRIENTS
from ..ui import day_is_early, fmt, food_square, food_thumb, grade_look, open_day_picker

_PAGE_DAYS = 14  # days' worth of tiles loaded per scroll batch — see load_more()
ROW_PHOTOS = 6   # small photos on a day's row; the rest is "+3"


def _export_csv(db: NutritionDB) -> str:
    """Every log entry ever recorded, oldest first — one row per entry with
    its already-computed nutrient totals (so per-instance ingredient/nutrient
    tweaks are reflected, not just the food's standard per-100g values)."""
    rows = sorted(db.entries_for_range(date(2000, 1, 1).isoformat(),
                                       clock.today().isoformat()),
                 key=lambda r: r["day"])
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["day", "food", "type", "grams",
                      *[f"{n.label} ({n.unit})" for n in DISPLAY_NUTRIENTS]])
    for r in rows:
        kind = "meal" if r["is_meal"] else ("estimate" if r["is_estimate"] else "product")
        writer.writerow([r["day"], variation_label(r), kind, round(r["grams"], 1),
                         *[round(r[n.key] or 0, 2) for n in DISPLAY_NUTRIENTS]])
    return buf.getvalue()


def _day_label(day: str, short: bool = False) -> str:
    d = date.fromisoformat(day)
    delta = (clock.today() - d).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    return f"{d:%a · %d %b}" if short else f"{d:%A · %d %b}"


def render(db: NutritionDB) -> None:
    # cursor: the oldest day not yet fetched (next batch asks for days on or
    # before it). any: whether anything has ever been rendered, so an
    # empty diary and "scrolled past everything you've ever logged" don't
    # show the same message.
    state: dict = {"cursor": clock.today().isoformat(), "exhausted": False,
                   "loading": False, "goals": None, "partial": set(), "any": False,
                   "view": settings.get(db, "diary_view")}

    with theme.page_shell("Diary", subtitle="What you've eaten, day by day",
                          active="today"):
        def jump_to(day: str) -> None:
            """Restart the feed at ``day`` (newest first, as always): the way
            to a day months back without scrolling there."""
            state.update(cursor=day, start=day, exhausted=False, loading=False, any=False)
            holder.clear()
            dress()
            jump_note.set_text(f"Showing {_day_label(day)} and earlier ·")
            jump_row.set_visibility(day < clock.today().isoformat())
            load_more()

        with ui.row().classes("w-full items-center justify-between no-wrap"):
            ui.button("Go to a date", icon="calendar_month",
                      on_click=lambda: open_day_picker(
                          db, state["cursor"], on_pick=jump_to)).props(
                "flat no-caps dense color=primary").mark("diary-jump")
            ui.button("Export CSV", icon="download", on_click=lambda: ui.download(
                _export_csv(db),
                f'healthbar-log-{clock.today().isoformat()}.csv', "text/csv")).props(
                "flat no-caps dense color=primary")
        jump_row = ui.row().classes("items-center gap-0 no-wrap")
        jump_row.set_visibility(False)
        with jump_row:
            jump_note = ui.label().classes("ph-muted text-sm")
            ui.button("back to today", on_click=lambda: jump_to(
                clock.today().isoformat())).props("flat no-caps dense color=primary")

        def set_view(view: str) -> None:
            """Photo cards or one row per day; the choice is kept (the
            ``diary_view`` setting). The feed starts again at the day it
            started from."""
            if view == state["view"]:
                return
            settings.set_value(db, "diary_view", view)
            state["view"] = view
            for key, button in buttons.items():
                button.classes(remove="on", add="on" if key == view else "")
                button.props(f'aria-pressed={"true" if key == view else "false"}')
            state.update(cursor=state["start"], exhausted=False, loading=False, any=False)
            holder.clear()
            dress()
            load_more()

        buttons: dict = {}
        with ui.row().classes("w-full justify-end").style("margin-top:6px"):
            with ui.element("div").classes("ph-seg").props(
                    'role="group" aria-label="Show as"'):
                for key, icon, label in (("cards", "grid_view", "Cards"),
                                         ("days", "view_agenda", "Days")):
                    buttons[key] = ui.button(
                        label, icon=icon, color=None,
                        on_click=lambda k=key: set_view(k)).props(
                        "flat no-caps dense "
                        f'aria-pressed={"true" if key == state["view"] else "false"}'
                        ).classes("ph-seg-btn" + (" on" if key == state["view"] else "")
                                  ).mark(f"diary-view-{key}")
        holder = ui.column().classes("w-full gap-4").style("margin-top:10px")

        def dress() -> None:
            """The days view is one card with a line per day."""
            days = state["view"] == "days" and state["any"]
            holder.classes(remove="ph-card ph-diary-rows",
                           add="ph-card ph-diary-rows" if days else "")
        state["start"] = state["cursor"]
        # A 1px marker at the end of the feed. An IntersectionObserver (set
        # up once below) watches it and loads the next batch of days
        # whenever it scrolls into view — the page never has to build more
        # than one batch's worth of photo tiles at a time, however far back
        # you keep scrolling (see load_more()).
        sentinel = ui.element("div").style("height:1px")

        def load_more() -> None:
            if state["loading"] or state["exhausted"]:
                return
            state["loading"] = True
            days = db.recent_log_days(state["cursor"], _PAGE_DAYS)
            if not days:
                state["exhausted"] = True
                state["loading"] = False
                if not state["any"]:
                    with holder, theme.card(pad=40, cls="w-full"):
                        with ui.column().classes("items-center w-full gap-2"):
                            ui.icon("restaurant").classes("text-5xl").style(
                                f"color:{theme.LINE}")
                            ui.label("Nothing logged yet").classes("ph-muted")
                return
            state["any"] = True
            dress()
            # recent_log_days skips calendar gaps where nothing was logged,
            # so entries_for_range's inclusive window between the oldest and
            # newest of this batch's days never pulls in a day outside it.
            entries = db.entries_for_range(days[-1], days[0])
            by_day: dict[str, list[dict]] = {}
            for e in entries:
                by_day.setdefault(e["day"], []).append(e)
            if state["goals"] is None:
                state["goals"] = db.goals()
                state["partial"] = db.partial_days()
            if len(days) < _PAGE_DAYS:
                state["exhausted"] = True
            state["cursor"] = (date.fromisoformat(days[-1]) -
                               timedelta(days=1)).isoformat()
            with holder:
                for day in days:
                    (_draw_row if state["view"] == "days" else _draw_day)(
                        day, by_day[day], state["goals"],
                        partial=day in state["partial"])
            state["loading"] = False

        ui.on("diary_load_more", lambda _: load_more())
        ui.run_javascript(f"""
            const el = getHtmlElement({sentinel.id});
            if (el && !el.dataset.observed) {{
                el.dataset.observed = "1";
                new IntersectionObserver((entries) => {{
                    if (entries[0].isIntersecting) emitEvent('diary_load_more');
                }}, {{rootMargin: '800px'}}).observe(el);
            }}
        """)

        load_more()


def _draw_day(day: str, rows: list[dict], goals: dict, partial: bool) -> None:
    rows.sort(key=lambda r: r["energy_kcal"] or 0, reverse=True)
    day_kcal = sum(r["energy_kcal"] or 0 for r in rows)
    day_totals = {n.key: sum(r[n.key] or 0 for r in rows)
                 for n in DISPLAY_NUTRIENTS}
    grade = planner.day_grade(day_totals, goals)
    # A card per day: with only space between them, the days ran into each
    # other while scrolling past the photos.
    with ui.column().classes("ph-card ph-diary-day gap-2").mark("diary-day"):
        with ui.row().classes(
                "items-baseline justify-between w-full no-wrap"
                ).style("cursor:pointer").on(
                "click", lambda d=day: ui.navigate.to(f"/today/{d}")):
            # Beside the grade where it fits; on a phone "Not fully logged"
            # goes under the date.
            with ui.row().classes("items-baseline gap-x-2 gap-y-1"):
                with ui.row().classes("items-baseline gap-2 no-wrap"):
                    ui.label(_day_label(day)).classes("ph-display text-lg")
                    if grade is not None:
                        _grade_badge(day, grade)
                if partial:
                    _partial_badge(day)
            ui.label(f'{fmt(day_kcal, "kcal")} kcal').classes(
                "ph-num text-sm").style(
                f"color:{theme.MUTED};flex:0 0 auto;white-space:nowrap")
        with ui.element("div").classes("w-full").style(
                "display:grid;gap:10px;"
                "grid-template-columns:"
                "repeat(auto-fill,minmax(96px,1fr))"):
            for e in rows:
                _entry_tile(e)


def _draw_row(day: str, rows: list[dict], goals: dict, partial: bool) -> None:
    """A day on one row: the date, its grade and calories, and its foods as
    a strip of small photos (most calories first, the rest as "+3"). A tap
    opens the day."""
    rows.sort(key=lambda r: r["energy_kcal"] or 0, reverse=True)
    day_kcal = sum(r["energy_kcal"] or 0 for r in rows)
    day_totals = {n.key: sum(r[n.key] or 0 for r in rows)
                  for n in DISPLAY_NUTRIENTS}
    grade = planner.day_grade(day_totals, goals)
    with ui.column().classes("ph-diary-row").mark("diary-row").on(
            "click", lambda d=day: ui.navigate.to(f"/today/{d}")):
        with ui.row().classes("items-center justify-between w-full no-wrap"):
            with ui.row().classes("items-baseline gap-x-2 gap-y-1"):
                with ui.row().classes("items-baseline gap-2 no-wrap"):
                    ui.label(_day_label(day, short=True)).classes("text-base").style(
                        "font-weight:600")
                    if grade is not None:
                        _grade_badge(day, grade)
                if partial:
                    _partial_badge(day)
            with ui.row().classes("items-center no-wrap").style("gap:2px;flex:0 0 auto"):
                ui.label(f'{fmt(day_kcal, "kcal")} kcal').classes(
                    "ph-num text-sm ph-muted").style("white-space:nowrap")
                ui.icon("chevron_right").style(f"color:{theme.MUTED};font-size:18px")
        with ui.row().classes("items-center no-wrap w-full").style(
                "gap:6px;overflow:hidden"):
            for e in rows[:ROW_PHOTOS]:
                food_thumb(e, size=36, radius=10)
            if len(rows) > ROW_PHOTOS:
                ui.label(f"+{len(rows) - ROW_PHOTOS}").classes(
                    "ph-num ph-muted text-xs").mark(f"more-{day}")


def _entry_tile(e: dict) -> None:
    with ui.column().classes("gap-1").style(
            "cursor:pointer;width:100%;min-width:0").on(
            "click", lambda fid=e["food_id"]: ui.navigate.to(f"/food/{fid}")):
        with ui.element("div").style("position:relative;width:100%"):
            food_square(e, radius=12)
            if e["is_meal"]:
                _badge("MEAL", theme.PURPLE)
            elif e["is_estimate"]:
                _badge("ESTIMATE", theme.CAUTION)
            elif e["is_custom"]:
                _badge("CUSTOM", theme.BLUE)
        ui.label(variation_label(e)).classes("text-xs font-medium").style(
            "width:100%;overflow:hidden;text-overflow:ellipsis;"
            "white-space:nowrap")
        ui.label(f'{fmt(e["energy_kcal"] or 0, "kcal")} kcal').classes(
            "ph-muted text-xs")


def _grade_badge(day: str, grade) -> None:
    _, color = grade_look(grade, day_is_early(day))     # today's as on Today: calm while early
    with ui.row().classes("items-center no-wrap").style(
            f"background:{theme.rgba(color, .13)};color:{color};border-radius:9px;"
            "padding:2px 8px;flex:0 0 auto").tooltip(
            f'Day grade: {grade.score:.1f} / 10').mark(f"grade-{day}"):
        ui.label(f'{grade.score:.1f}').classes(
            "ph-num text-xs font-semibold")


def _partial_badge(day: str) -> None:
    """The day is marked "not fully logged"; without this it looks like a day
    of few calories and a bad grade. Same words and colours as the message on
    the day itself (``today._partial_banner``), which a tap on the date opens
    and which has the button to mark the day complete."""
    # baseline: the text lines up with the date and the grade, not the icon
    with ui.row().classes("items-baseline gap-1 no-wrap").style(
            f"background:{theme.NOTE_SOFT};color:{theme.NOTE};"
            f"border:1px solid {theme.NOTE};border-radius:9px;"
            "padding:1px 8px;flex:0 0 auto").mark(f"partial-{day}"):
        ui.icon("hourglass_bottom").style("font-size:14px;align-self:center")
        ui.label("Not fully logged").classes("text-xs font-semibold")


def _badge(text: str, color: str) -> None:
    ui.label(text).style(
        f"position:absolute;top:6px;left:6px;background:{color};"
        f"color:{theme.ON_CAUTION if color == theme.CAUTION else theme.ON_SIGNAL};"
        "font-size:10px;font-weight:600;padding:1px 7px;border-radius:9px")
