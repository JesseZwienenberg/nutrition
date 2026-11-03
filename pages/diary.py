"""Diary: a scrollable, photo-forward timeline of what you've actually
eaten, grouped by day, newest first — a visual complement to Today's
single-day editing view and Patterns' zoomed-out aggregates."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta

from nicegui import ui

from core import theme

from .. import planner
from ..db import NutritionDB, variation_label
from ..nutrients import DISPLAY_NUTRIENTS
from ..ui import fmt, food_square, grade_band

_RANGES = [(7, "7 days"), (14, "14 days"), (30, "30 days"), (90, "90 days")]
_PAGE_DAYS = 14  # days' worth of tiles rendered per batch — see render_more()


def _export_csv(db: NutritionDB) -> str:
    """Every log entry ever recorded, oldest first — one row per entry with
    its already-computed nutrient totals (so per-instance ingredient/nutrient
    tweaks are reflected, not just the food's standard per-100g values)."""
    rows = sorted(db.entries_for_range(date(2000, 1, 1).isoformat(),
                                       date.today().isoformat()),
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


def _day_label(day: str) -> str:
    d = date.fromisoformat(day)
    delta = (date.today() - d).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    return f"{d:%A · %d %b}"


def render(db: NutritionDB) -> None:
    state = {"days": 14}

    with theme.page_shell("Diary", subtitle="What you've eaten, day by day",
                          active="today"):
        with ui.row().classes("w-full items-center justify-between").style(
                "flex-wrap:wrap;gap:8px"):
            chips = ui.row().classes("gap-2").style("flex-wrap:wrap")
            ui.button("Export CSV", icon="download", on_click=lambda: ui.download(
                _export_csv(db),
                f'nutrition-log-{date.today().isoformat()}.csv', "text/csv")).props(
                "flat no-caps dense color=primary")
        holder = ui.column().classes("w-full gap-6").style("margin-top:14px")
        load_more_row = ui.row().classes("w-full justify-center").style(
            "margin-top:16px")

        def draw() -> None:
            holder.clear()
            load_more_row.clear()
            end = date.today()
            start = end - timedelta(days=state["days"] - 1)
            entries = db.entries_for_range(start.isoformat(), end.isoformat())
            if not entries:
                with holder, theme.card(pad=40, cls="w-full"):
                    with ui.column().classes("items-center w-full gap-2"):
                        ui.icon("restaurant").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("Nothing logged in this range yet").classes(
                            "ph-muted")
                return
            by_day: dict[str, list[dict]] = {}
            for e in entries:
                by_day.setdefault(e["day"], []).append(e)
            # Newest first — entries_for_range already sorts by day DESC, so
            # this just mirrors that for the day *keys* now that rendering
            # them is split across batches instead of one straight loop.
            state["days_sorted"] = sorted(by_day.keys(), reverse=True)
            state["by_day"] = by_day
            state["goals"] = db.goals()
            state["rendered"] = 0
            render_more()

        def render_more() -> None:
            """Renders the next batch of days' tiles. A 90-day diary is
            easily 700+ photo tiles across 80+ day groups — building them
            all into the page in one shot is what was crashing the tab, so
            a day's tiles only get built once that day is actually about to
            be shown, with the rest a click away."""
            days_sorted = state["days_sorted"]
            chunk = days_sorted[state["rendered"]:state["rendered"] + _PAGE_DAYS]
            with holder:
                for day in chunk:
                    _draw_day(day, state["by_day"][day], state["goals"])
            state["rendered"] += len(chunk)
            load_more_row.clear()
            remaining = len(days_sorted) - state["rendered"]
            if remaining > 0:
                with load_more_row:
                    n = min(_PAGE_DAYS, remaining)
                    ui.button(f'Load {n} more day{"s" if n != 1 else ""}',
                             icon="expand_more", on_click=render_more).props(
                        "flat no-caps color=primary")

        def draw_chips() -> None:
            chips.clear()
            with chips:
                for d, lbl in _RANGES:
                    on = d == state["days"]
                    ui.button(lbl, color=None, on_click=lambda dd=d: (
                        state.update(days=dd), draw_chips(), draw())).props(
                        "unelevated no-caps").style(
                        "border-radius:14px;padding:8px 14px;"
                        f'background:{theme.PRIMARY if on else theme.SURFACE};'
                        f'color:{"white" if on else theme.MUTED};'
                        f'border:1px solid {theme.LINE if not on else theme.PRIMARY};'
                        f'{"font-weight:600;" if on else ""}')

        draw_chips()
        draw()


def _draw_day(day: str, rows: list[dict], goals: dict) -> None:
    rows.sort(key=lambda r: r["energy_kcal"] or 0, reverse=True)
    day_kcal = sum(r["energy_kcal"] or 0 for r in rows)
    day_totals = {n.key: sum(r[n.key] or 0 for r in rows)
                 for n in DISPLAY_NUTRIENTS}
    grade = planner.day_grade(day_totals, goals)
    with ui.column().classes("w-full gap-2"):
        with ui.row().classes(
                "items-baseline justify-between w-full no-wrap"
                ).style("cursor:pointer").on(
                "click", lambda d=day: ui.navigate.to(f"/today/{d}")):
            with ui.row().classes("items-baseline gap-2 no-wrap"):
                ui.label(_day_label(day)).classes("ph-display text-lg")
                if grade is not None:
                    _grade_badge(grade)
            ui.label(f'{fmt(day_kcal, "kcal")} kcal').classes(
                "ph-num text-sm").style(f"color:{theme.MUTED}")
        with ui.element("div").classes("w-full").style(
                "display:grid;gap:10px;"
                "grid-template-columns:"
                "repeat(auto-fill,minmax(96px,1fr))"):
            for e in rows:
                _entry_tile(e)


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


def _grade_badge(grade) -> None:
    _, color = grade_band(grade.score)
    with ui.row().classes("items-center no-wrap").style(
            f"background:{color}22;color:{color};border-radius:9px;"
            "padding:2px 8px;flex:0 0 auto").tooltip(f'Day grade: {grade.score:.1f} / 10'):
        ui.label(f'{grade.score:.1f}').classes(
            "ph-num text-xs font-semibold")


def _badge(text: str, color: str) -> None:
    ui.label(text).style(
        f"position:absolute;top:6px;left:6px;background:{color};color:white;"
        "font-size:10px;font-weight:600;padding:1px 7px;border-radius:9px")
