"""Diary: a scrollable, photo-forward timeline of what you've actually
eaten, grouped by day, newest first — a visual complement to Today's
single-day editing view and Patterns' zoomed-out aggregates."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from nicegui import ui

from core import theme

from ..db import NutritionDB, variation_label
from ..ui import fmt, food_square

_RANGES = [(7, "7 days"), (14, "14 days"), (30, "30 days"), (90, "90 days")]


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
        chips = ui.row().classes("gap-2 w-full").style("flex-wrap:wrap")
        holder = ui.column().classes("w-full gap-6").style("margin-top:14px")

        def draw() -> None:
            holder.clear()
            end = date.today()
            start = end - timedelta(days=state["days"] - 1)
            entries = db.entries_for_range(start.isoformat(), end.isoformat())
            with holder:
                if not entries:
                    with theme.card(pad=40, cls="w-full"):
                        with ui.column().classes("items-center w-full gap-2"):
                            ui.icon("restaurant").classes("text-5xl").style(
                                f"color:{theme.LINE}")
                            ui.label("Nothing logged in this range yet").classes(
                                "ph-muted")
                    return
                by_day: dict[str, list[dict]] = {}
                for e in entries:
                    by_day.setdefault(e["day"], []).append(e)
                for day, rows in by_day.items():
                    rows.sort(key=lambda r: r["energy_kcal"] or 0, reverse=True)
                    day_kcal = sum(r["energy_kcal"] or 0 for r in rows)
                    with ui.column().classes("w-full gap-2"):
                        with ui.row().classes(
                                "items-baseline justify-between w-full no-wrap"
                                ).style("cursor:pointer").on(
                                "click", lambda d=day: ui.navigate.to(f"/today/{d}")):
                            ui.label(_day_label(day)).classes(
                                "ph-display text-lg")
                            ui.label(f'{fmt(day_kcal, "kcal")} kcal').classes(
                                "ph-num text-sm").style(f"color:{theme.MUTED}")
                        with ui.element("div").classes("w-full").style(
                                "display:grid;gap:10px;"
                                "grid-template-columns:"
                                "repeat(auto-fill,minmax(96px,1fr))"):
                            for e in rows:
                                _entry_tile(e)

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
        ui.label(variation_label(e)).classes("text-xs font-medium").style(
            "width:100%;overflow:hidden;text-overflow:ellipsis;"
            "white-space:nowrap")
        ui.label(f'{fmt(e["grams"], "g")} g').classes("ph-muted text-xs")


def _badge(text: str, color: str) -> None:
    ui.label(text).style(
        f"position:absolute;top:6px;left:6px;background:{color};color:white;"
        "font-size:10px;font-weight:600;padding:1px 7px;border-radius:9px")
