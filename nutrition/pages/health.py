"""Health: the way in to Sleep, Activities, Body, Weight and Alcohol, each with
its number of the moment. The pages themselves stay separate; a row at their
top (``theme.health_switch``) goes from one to the other."""
from __future__ import annotations

from datetime import timedelta

from nicegui import ui

from nutrition.core import theme

from .. import clock, garmin_sync, health
from ..db import NutritionDB
from ..ui import workout_name


def lines(db: NutritionDB) -> list[health.Line]:
    """Five queries, whatever there is."""
    today = clock.today()
    return health.lines(
        nights=db.nights(), workouts=db.all_workouts(),
        since=garmin_sync.count_from(db),
        weights=db.weights(start=(today - timedelta(days=health.WEIGHT_DAYS)).isoformat()),
        totals=db.daily_totals_range((today - timedelta(days=health.WEEK - 1)).isoformat(),
                                     today.isoformat(), include_partial=True),
        today=today, watch_today=clock.calendar_today(), name=workout_name)


def _value(line: health.Line, size: int) -> None:
    with ui.row().classes("items-baseline no-wrap").style("gap:4px;flex:0 0 auto"):
        ui.label(line.value or "–").classes("ph-num").style(
            f"font-size:{size}px;line-height:1.2;white-space:nowrap;"
            f"color:{theme.INK if line.value else theme.MUTED}")
        if line.value and line.unit:
            ui.label(line.unit).classes("ph-muted text-xs")


def home_rows(db: NutritionDB) -> None:
    """The five on Home's card: name, what the number is, the number. Each
    goes straight to its page."""
    by_key = {key: (icon, url, label) for key, icon, url, label in theme.HEALTH}
    with ui.column().classes("w-full gap-0").style("margin-top:8px"):
        for n, line in enumerate(lines(db)):
            icon, url, label = by_key[line.key]
            with ui.link(target=url).classes("w-full").style(
                    "text-decoration:none;color:inherit;display:block").mark(
                    f"link-{line.key}"):
                with ui.row().classes("items-center w-full no-wrap gap-3").style(
                        "min-height:44px" + (
                            f";border-top:1px solid {theme.TRACK}" if n else "")):
                    ui.icon(icon).style(f"color:{theme.PRIMARY};font-size:20px")
                    with ui.row().classes("items-baseline gap-2 no-wrap grow").style(
                            "min-width:0"):
                        ui.label(label).classes("text-sm")
                        ui.label(line.short).classes("ph-muted text-xs").style(
                            "white-space:nowrap;overflow:hidden;text-overflow:ellipsis")
                    _value(line, 15)


def render(db: NutritionDB) -> None:
    by_key = {key: (icon, url, label) for key, icon, url, label in theme.HEALTH}
    with theme.page_shell("Health", subtitle="Your watch, your weight and what you drink",
                          active="health"):
        with ui.column().classes("w-full gap-3"):
            for line in lines(db):
                icon, url, label = by_key[line.key]
                with ui.link(target=url).classes("w-full").style(
                        "text-decoration:none;color:inherit;display:block").mark(
                        f"health-{line.key}"):
                    with ui.row().classes(
                            "items-center gap-3 no-wrap ph-card ph-lift w-full").style(
                            "padding:16px"):
                        ui.icon(icon).style(f"color:{theme.PRIMARY};font-size:26px")
                        with ui.column().classes("gap-0 grow").style("min-width:0"):
                            with ui.row().classes(
                                    "items-baseline justify-between w-full no-wrap gap-3"):
                                ui.label(label).classes("ph-display text-lg")
                                _value(line, 22)
                            ui.label(line.detail).classes("ph-muted text-xs").style(
                                "margin-top:2px;line-height:1.4")
                        ui.icon("chevron_right").style(f"color:{theme.MUTED}")
