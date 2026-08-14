"""Food detail: full nutrition, how it ranks against every other product,
and how often you've actually eaten it."""
from __future__ import annotations

from datetime import date

from nicegui import ui

from core import theme

from ..db import (NutritionDB, cheapest_ordered, density_ordered,
                  price_per_100g, rank_of)
from ..nutrients import NUTRIENTS
from ..ui import fmt, fmt_price, food_square, rank_color
from .library import _edit_dialog, _meal_dialog


def _last_eaten_text(last_day: str | None) -> str:
    if not last_day:
        return "Never"
    d = date.fromisoformat(last_day)
    delta = (date.today() - d).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    if delta < 7:
        return f"{delta} days ago"
    return f"{d:%d %b %Y}"


def _stat_tile(label: str, value: str) -> None:
    with ui.column().classes("items-center gap-0").style(
            "flex:1 1 90px;padding:8px 4px"):
        ui.label(value).classes("ph-num text-lg font-medium")
        ui.label(label).classes("ph-muted text-xs text-center")


def render(db: NutritionDB, food_id: int) -> None:
    food = db.get_food(food_id)
    if not food:
        with theme.page_shell("Not found", active="foods"):
            ui.label("This food no longer exists.").classes("ph-muted")
            ui.button("Back to Foods", icon="arrow_back", on_click=lambda: (
                ui.navigate.to("/library"))).props(
                "flat no-caps color=primary").style("margin-top:8px")
        return

    is_meal = bool(food["is_meal"])
    foods = db.foods()
    priced = [f for f in foods if price_per_100g(f) is not None]
    p100 = price_per_100g(food)
    stats = db.food_log_stats(food_id)

    with theme.page_shell(food["name"], subtitle=food.get("brand") or "",
                          active="foods"):
        ui.button("Back to Foods", icon="arrow_back", on_click=lambda: (
            ui.navigate.to("/library"))).props(
            "flat no-caps dense color=dark").style(
            "margin-bottom:6px;padding-left:0")

        with ui.row().classes("items-start gap-5 w-full").style("flex-wrap:wrap"):
            with ui.element("div").style("width:140px;flex:0 0 auto"):
                food_square(food, radius=18)

            with ui.column().classes("gap-2").style("flex:1 1 280px"):
                with ui.row().classes("items-center gap-2"):
                    if is_meal:
                        ui.label("MEAL").classes(
                            "text-xs font-semibold").style(
                            f"background:{theme.PURPLE};color:white;"
                            "border-radius:8px;padding:2px 8px")
                    ui.label(f'{fmt(food["energy_kcal"], "kcal")} kcal / 100 g'
                             ).classes("ph-num text-sm ph-muted")
                if p100 is not None:
                    ui.label(f'{fmt_price(p100)} / 100 g').classes(
                        "ph-num text-sm font-medium").style(
                        f"color:{theme.PRIMARY}")

                with ui.row().classes("w-full gap-1").style(
                        "flex-wrap:wrap;margin-top:6px"):
                    _stat_tile("Last eaten", _last_eaten_text(stats["last_day"]))
                    _stat_tile("This week", str(stats["week"]))
                    _stat_tile("This month", str(stats["month"]))
                    _stat_tile("This year", str(stats["year"]))
                    _stat_tile("All time", str(stats["total"]))

                def open_edit() -> None:
                    dialog_fn = _meal_dialog if is_meal else _edit_dialog
                    dialog_fn(db, food_id, lambda: ui.navigate.to("/library"))
                ui.button("Edit", icon="edit", on_click=open_edit).props(
                    "unelevated no-caps color=primary").style(
                    "margin-top:4px;align-self:flex-start")

        ui.label("Nutrition per 100 g").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            with ui.grid(columns=2).classes("gap-x-8 gap-y-2 w-full"):
                for n in NUTRIENTS:
                    with ui.row().classes(
                            "items-baseline justify-between w-full"):
                        ui.label(n.label).classes("text-sm ph-muted")
                        ui.label(f'{fmt(food[n.key], n.unit)} {n.unit}').classes(
                            "ph-num text-sm").style(f"color:{n.color}")

        ui.label("How it compares").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            entries = []
            if p100 is not None:
                cr = rank_of(cheapest_ordered(priced), food_id)
                if cr:
                    entries.append(("Cheapest per 100 g", cr))
            for n in NUTRIENTS:
                if (food[n.key] or 0) > 0:
                    dr = rank_of(density_ordered(foods, n.key), food_id)
                    if dr:
                        entries.append((f"Most {n.label.lower()} per 100 g", dr))
            if not entries:
                ui.label("Not enough data to rank this food yet.").classes(
                    "ph-muted text-sm")
            for label, (rank, total) in entries:
                with ui.row().classes(
                        "items-center justify-between w-full").style(
                        "border-top:1px solid var(--ph-line);padding:8px 0"):
                    ui.label(label).classes("text-sm")
                    ui.label(f"#{rank} of {total}").classes(
                        "ph-num text-sm font-semibold").style(
                        f"color:{rank_color(rank, total)}")
