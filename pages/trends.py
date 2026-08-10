"""Trends: charts of intake over a date range."""
from __future__ import annotations

from datetime import date, timedelta

from nicegui import ui

from core import theme

from ..db import NutritionDB
from ..nutrients import BY_KEY
from ..ui import subnav


def render(db: NutritionDB) -> None:
    state = {"days": 14}

    with theme.shell("Nutrition", subtitle="Trends",
                     home_url="http://localhost:8000", accent="#e08a3c"):
        subnav("/trends")

        with ui.row().classes("items-center gap-2"):
            ui.label("Range:").classes("ph-muted text-sm")
            for days, label in [(7, "7 days"), (14, "14 days"), (30, "30 days"),
                                (90, "90 days")]:
                def _set(d=days):
                    state["days"] = d
                    charts.refresh()
                b = ui.button(label, on_click=_set).props("flat dense no-caps")
                if days == state["days"]:
                    b.props("color=primary")

        @ui.refreshable
        def charts() -> None:
            end = date.today()
            start = end - timedelta(days=state["days"] - 1)
            rows = db.daily_totals_range(start.isoformat(), end.isoformat())
            goals = db.goals()

            # Build a continuous day axis (fill gaps with 0).
            axis = [(start + timedelta(days=i)).isoformat()
                    for i in range(state["days"])]
            by_day = {r["day"]: r for r in rows}

            def series_for(key):
                return [round(by_day.get(d, {}).get(key, 0) or 0, 1) for d in axis]

            labels = [d[5:] for d in axis]  # MM-DD

            if not rows:
                with ui.element("div").classes("ph-card p-6 w-full"):
                    ui.label("No data in this range yet — log a few days and your "
                             "trends will show up here.").classes("ph-muted text-sm")
                return

            # Calories line with goal marker
            cal_goal = goals.get("energy_kcal")
            mark = {}
            if cal_goal and cal_goal["enabled"]:
                mark = {"markLine": {"silent": True, "symbol": "none",
                                     "lineStyle": {"color": "#c9603f", "type": "dashed"},
                                     "data": [{"yAxis": cal_goal["target"],
                                               "label": {"formatter": "goal"}}]}}
            with ui.element("div").classes("ph-card p-4 w-full"):
                theme.section("Calories per day")
                ui.echart({
                    "tooltip": {"trigger": "axis"},
                    "grid": {"left": 40, "right": 16, "top": 20, "bottom": 30},
                    "xAxis": {"type": "category", "data": labels,
                              "axisLabel": {"fontSize": 10}},
                    "yAxis": {"type": "value"},
                    "color": [BY_KEY["energy_kcal"].color],
                    "series": [{"type": "line", "smooth": True, "areaStyle": {"opacity": .12},
                                "data": series_for("energy_kcal"), **mark}],
                }).classes("w-full").style("height:260px")

            # Macros multi-line
            with ui.element("div").classes("ph-card p-4 w-full"):
                theme.section("Macros per day (grams)")
                macro_keys = ["protein_g", "carbs_g", "fat_g", "fiber_g"]
                ui.echart({
                    "tooltip": {"trigger": "axis"},
                    "legend": {"bottom": 0, "textStyle": {"fontSize": 11}},
                    "grid": {"left": 40, "right": 16, "top": 20, "bottom": 40},
                    "xAxis": {"type": "category", "data": labels,
                              "axisLabel": {"fontSize": 10}},
                    "yAxis": {"type": "value"},
                    "color": [BY_KEY[k].color for k in macro_keys],
                    "series": [{"name": BY_KEY[k].label, "type": "line", "smooth": True,
                                "data": series_for(k)} for k in macro_keys],
                }).classes("w-full").style("height:280px")
        charts()
