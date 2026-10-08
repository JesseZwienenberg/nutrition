"""Trends: calorie and macro charts over a selectable range."""
from __future__ import annotations

from datetime import date, timedelta

from nicegui import ui

from core import theme

from ..db import NutritionDB
from ..nutrients import BY_KEY
from ..ui import NAV, chart_day_label, fmt_price


_HIDDEN_Y_AXIS = {"type": "value", "min": 0, "max": 1, "show": False,
                  "splitLine": {"show": False}}


def _week_shade_series(axis: list[str]) -> dict:
    """A background bar series shading every other Mon-Sun ISO week, so a
    multi-week range reads as distinct weeks at a glance instead of one flat
    run of days. Grouped by real calendar week, not just chunks of 7, so the
    bands line up with actual week boundaries regardless of where the range
    starts.

    This rides on a hidden secondary y-axis rather than a markArea: a bar's
    cell spans from the midpoint before its category to the midpoint after
    it, so the color change lands exactly between the Sunday and Monday it
    separates. markArea coordinates on a category axis snap to a whole
    category (its cell center), which put the transition visibly on a
    specific day instead of between two days."""
    colors = []
    shade, prev_key = False, None
    for d in axis:
        key = date.fromisoformat(d).isocalendar()[:2]
        if prev_key is not None and key != prev_key:
            shade = not shade
        prev_key = key
        colors.append(theme.rgba(theme.PRIMARY, .05) if shade else "transparent")
    return {"type": "bar", "yAxisIndex": 1, "silent": True,
           "tooltip": {"show": False}, "barWidth": "100%",
           "barCategoryGap": "0%", "z": 0,
           "data": [{"value": 1, "itemStyle": {"color": c}} for c in colors]}


def render(db: NutritionDB) -> None:
    state = {"days": 14}

    with theme.page_shell("Trends", subtitle="How you're doing",
                          active="trends"):

        chips = ui.row().classes("gap-2 w-full")

        @ui.refreshable
        def charts() -> None:
            # Today is excluded: it's still in progress, so its total isn't
            # a fair comparison against complete days.
            end = date.today() - timedelta(days=1)
            start = end - timedelta(days=state["days"] - 1)
            rows = db.daily_totals_range(start.isoformat(), end.isoformat())
            goals = db.goals()
            axis = [(start + timedelta(days=i)).isoformat()
                    for i in range(state["days"])]
            by_day = {r["day"]: r for r in rows}
            labels = [chart_day_label(d) for d in axis]

            def s(key):
                return [round(by_day.get(d, {}).get(key, 0) or 0, 1) for d in axis]

            if not rows:
                with theme.card(pad=40):
                    with ui.column().classes("items-center w-full gap-2"):
                        ui.icon("show_chart").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("No data in this range yet").classes("ph-muted")
                return

            cg = goals.get("energy_kcal")
            mark = {}
            if cg and cg["enabled"]:
                mark = {"markLine": {"silent": True, "symbol": "none",
                                     "lineStyle": {"color": theme.WARN,
                                                   "type": "dashed"},
                                     "label": {"formatter": f'Goal: {cg["target"]:,.0f}',
                                              "fontSize": 10, "color": theme.WARN,
                                              "position": "end"},
                                     "data": [{"yAxis": cg["target"]}]}}
            keys = ["protein_g", "carbs_g", "fat_g", "fiber_g"]
            shade = _week_shade_series(axis)

            cost_rows = db.daily_cost_range(start.isoformat(), end.isoformat())
            cost_by_day = {r["day"]: r for r in cost_rows}
            cost_series = [round(cost_by_day.get(d, {}).get("cost", 0) or 0, 2)
                          for d in axis]
            total_cost = sum(r["cost"] for r in cost_rows)
            total_unknown = sum(r["unknown"] for r in cost_rows)

            with ui.element("div").classes("ph-grid w-full").style(
                    "grid-template-columns:repeat(auto-fit,minmax(340px,1fr))"):
                with theme.card(pad=16):
                    ui.label("Calories per day").classes("text-sm ph-muted")
                    ui.echart({
                        "tooltip": {"trigger": "axis"},
                        "grid": {"left": 6, "right": 64, "top": 16, "bottom": 24,
                                 "containLabel": True},
                        "xAxis": {"type": "category", "data": labels,
                                  "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                                  "axisTick": {"show": False}},
                        "yAxis": [{"type": "value", "axisLabel": {"fontSize": 10}},
                                  _HIDDEN_Y_AXIS],
                        "color": [theme.PRIMARY],
                        "series": [shade, {"type": "line", "smooth": True,
                                    "areaStyle": {"opacity": .12},
                                    "data": s("energy_kcal"), **mark}],
                    }).classes("w-full").style("height:300px")
                with theme.card(pad=16):
                    ui.label("Macros per day (g)").classes("text-sm ph-muted")
                    ui.echart({
                        "tooltip": {"trigger": "axis"},
                        "legend": {"bottom": 0, "textStyle": {"fontSize": 11},
                                  "data": [BY_KEY[k].label for k in keys]},
                        "grid": {"left": 6, "right": 10, "top": 16, "bottom": 44,
                                 "containLabel": True},
                        "xAxis": {"type": "category", "data": labels,
                                  "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                                  "axisTick": {"show": False}},
                        "yAxis": [{"type": "value", "axisLabel": {"fontSize": 10}},
                                  _HIDDEN_Y_AXIS],
                        "color": [BY_KEY[k].color for k in keys],
                        "series": [shade] + [{"name": BY_KEY[k].label, "type": "line",
                                    "smooth": True, "data": s(k)}
                                  for k in keys],
                    }).classes("w-full").style("height:300px")
                with theme.card(pad=16):
                    with ui.row().classes(
                            "items-baseline justify-between w-full no-wrap"):
                        ui.label("Cost per day").classes("text-sm ph-muted")
                        if total_cost > 0:
                            ui.label(f'{fmt_price(total_cost)} total').classes(
                                "ph-num text-xs").style(f"color:{theme.GOOD}")
                    if total_cost <= 0:
                        with ui.column().classes(
                                "items-center w-full gap-1").style(
                                "padding:50px 0"):
                            ui.icon("payments").classes("text-4xl").style(
                                f"color:{theme.LINE}")
                            ui.label("No priced foods logged in this "
                                     "range yet").classes("ph-muted text-sm")
                    else:
                        ui.echart({
                            "tooltip": {"trigger": "axis",
                                       "formatter": "{b}<br/>€{c}"},
                            "grid": {"left": 6, "right": 10, "top": 16,
                                    "bottom": 24, "containLabel": True},
                            "xAxis": {"type": "category", "data": labels,
                                     "axisLabel": {"fontSize": 10,
                                                  "color": theme.MUTED},
                                     "axisTick": {"show": False}},
                            "yAxis": [{"type": "value",
                                      "axisLabel": {"fontSize": 10}},
                                     _HIDDEN_Y_AXIS],
                            "color": [theme.GOOD],
                            "series": [shade, {"type": "line", "smooth": True,
                                       "areaStyle": {"opacity": .12},
                                       "data": cost_series}],
                        }).classes("w-full").style("height:300px")
                        if total_unknown:
                            ui.label(f'{total_unknown} item'
                                     f'{"s" if total_unknown != 1 else ""} in '
                                     "this range have no price on file, so "
                                     "aren't included above.").classes(
                                "ph-muted text-xs").style("margin-top:4px")

        def draw_chips():
            chips.clear()
            with chips:
                for d, lbl in [(7, "7 days"), (14, "14 days"), (30, "30 days"),
                               (90, "90 days")]:
                    on = d == state["days"]
                    # color=None drops Quasar's default bg-primary/text-white
                    # classes (!important, would otherwise mask the custom
                    # background/color below regardless of selected state).
                    ui.button(lbl, color=None, on_click=lambda dd=d: (
                        state.update(days=dd), draw_chips(), charts.refresh())).props(
                        "unelevated no-caps").style(
                        f"border-radius:14px;min-width:76px;padding:8px 4px;"
                        f"background:{theme.PRIMARY if on else theme.SURFACE};"
                        f"color:{'white' if on else theme.MUTED};"
                        f"border:1px solid {theme.LINE};"
                        f'{"font-weight:600;" if on else ""}')
        draw_chips()
        charts()
