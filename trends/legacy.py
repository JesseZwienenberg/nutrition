"""The original cost-per-day card, ported onto TrendData. Temporary:
Composition's value-over-time chart (Phase 5) replaces it, and then this
module goes."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..ui import fmt_price
from . import charts
from .data import TrendData, iso_days


def render(td: TrendData, start: str, end: str) -> None:
    days = iso_days(start, end)
    total_cost = sum(td.cost.get(d, 0) for d in days)
    total_unknown = sum(td.unknown_cost.get(d, 0) for d in days)

    with theme.card(pad=16, cls="w-full"):
        with ui.row().classes("items-baseline justify-between w-full no-wrap"):
            ui.label("Cost per day").classes("text-sm ph-muted")
            if total_cost > 0:
                ui.label(f'{fmt_price(total_cost)} total').classes(
                    "ph-num text-xs").style(f"color:{theme.GOOD}")
        if total_cost <= 0:
            with ui.column().classes("items-center w-full gap-1").style(
                    "padding:50px 0"):
                ui.icon("payments").classes("text-4xl").style(
                    f"color:{theme.LINE}")
                ui.label("No priced foods logged in this range yet").classes(
                    "ph-muted text-sm")
            return
        ui.echart({
            "tooltip": {**charts.TOOLTIP,
                        ":valueFormatter": charts.money_formatter()},
            "grid": charts.grid(),
            "xAxis": charts.day_axis(days),
            "yAxis": [charts.value_axis(), charts.HIDDEN_Y_AXIS],
            "color": [theme.GOOD],
            "series": [charts.week_shade_series(days), {
                "name": "Cost", "type": "line", "smooth": True,
                "connectNulls": False, "symbol": "circle", "symbolSize": 4,
                "areaStyle": {"opacity": .12},
                "data": charts.rounded(td.series("cost", start, end), 2)}],
        }).classes("w-full").style("height:260px")
        if total_unknown:
            ui.label(f'{total_unknown} item'
                     f'{"s" if total_unknown != 1 else ""} in this range have '
                     "no price on file, so aren't included above.").classes(
                "ph-muted text-xs").style("margin-top:4px")
