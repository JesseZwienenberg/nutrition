"""The original calories / macros / cost cards, ported onto TrendData.
Temporary: the Explorer (Phase 1) replaces the first two and Composition's
value-over-time chart (Phase 5) replaces the cost card — then this module
goes."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..nutrients import BY_KEY
from ..ui import fmt_price
from . import charts
from .data import TrendData, iso_days


def _line(data: list, **extra) -> dict:
    # Unlogged days are None, which ECharts draws as a gap; a symbol keeps
    # a lone logged day between two gaps visible.
    return {"type": "line", "smooth": True, "connectNulls": False,
            "symbol": "circle", "symbolSize": 4, "data": data, **extra}


def render(td: TrendData, start: str, end: str) -> None:
    days = iso_days(start, end)
    shade = charts.week_shade_series(days)
    axes = [charts.value_axis(), charts.HIDDEN_Y_AXIS]

    cg = td.goals.get("energy_kcal")
    mark = {}
    if cg and cg["enabled"]:
        mark = {"markLine": {"silent": True, "symbol": "none",
                             "lineStyle": {"color": theme.WARN, "type": "dashed"},
                             "label": {"formatter": f'Goal: {cg["ideal"]:,.0f}',
                                       "fontSize": 10, "color": theme.WARN,
                                       "position": "end"},
                             "data": [{"yAxis": cg["ideal"]}]}}
    keys = ["protein_g", "carbs_g", "fat_g", "fiber_g"]

    total_cost = sum(td.cost.get(d, 0) for d in days)
    total_unknown = sum(td.unknown_cost.get(d, 0) for d in days)

    with ui.element("div").classes("ph-grid w-full").style(
            "grid-template-columns:repeat(auto-fit,minmax(340px,1fr))"):
        with theme.card(pad=16):
            ui.label("Calories per day").classes("text-sm ph-muted")
            ui.echart({
                "tooltip": charts.TOOLTIP,
                "grid": charts.grid(right=64),
                "xAxis": charts.day_axis(days), "yAxis": axes,
                "color": [theme.PRIMARY],
                "series": [shade, _line(
                    charts.rounded(td.series("energy_kcal", start, end)),
                    name="Calories", areaStyle={"opacity": .12}, **mark)],
            }).classes("w-full").style("height:300px")
        with theme.card(pad=16):
            ui.label("Macros per day (g)").classes("text-sm ph-muted")
            ui.echart({
                "tooltip": charts.TOOLTIP,
                "legend": {"bottom": 0, "textStyle": {"fontSize": 11},
                           "data": [BY_KEY[k].label for k in keys]},
                "grid": charts.grid(bottom=44),
                "xAxis": charts.day_axis(days), "yAxis": axes,
                "color": [BY_KEY[k].color for k in keys],
                "series": [shade] + [
                    _line(charts.rounded(td.series(k, start, end)),
                          name=BY_KEY[k].label) for k in keys],
            }).classes("w-full").style("height:300px")
        with theme.card(pad=16):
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
            else:
                ui.echart({
                    "tooltip": {**charts.TOOLTIP, ":valueFormatter":
                                charts.money_formatter()},
                    "grid": charts.grid(),
                    "xAxis": charts.day_axis(days), "yAxis": axes,
                    "color": [theme.GOOD],
                    "series": [shade, _line(
                        charts.rounded(td.series("cost", start, end), 2),
                        name="Cost", areaStyle={"opacity": .12})],
                }).classes("w-full").style("height:300px")
                if total_unknown:
                    ui.label(f'{total_unknown} item'
                             f'{"s" if total_unknown != 1 else ""} in this '
                             "range have no price on file, so aren't "
                             "included above.").classes("ph-muted text-xs").style(
                        "margin-top:4px")
