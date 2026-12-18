"""Alcohol: a dedicated, out-of-the-way view of alcohol intake — grams of
pure alcohol per day/week, drinking days, and which drinks contribute.
Deliberately kept off every other page (Goals, Insights, Patterns, Trends,
Leaderboards, Compare — see nutrients.DISPLAY_NUTRIENTS) since it's not a
nutrient most days need to think about."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from nicegui import ui

from nutrition.core import theme

from .. import clock
from ..db import NutritionDB
from ..nutrients import (ALCOHOL_KCAL_PER_G, BY_KEY, DRINKING_DAY_MIN_G,
                         STANDARD_GLASS_G)
from ..ui import chart_day_label, fmt, jitter, nutrient_breakdown, nutrient_pie_chart

_RANGES = [(7, "7 days"), (30, "30 days"), (90, "90 days"), (365, "1 year"),
          (None, "All time")]
_DAILY_CHART_MAX_DAYS = 90  # beyond this, chart by week instead — a year of
                            # daily bars is unreadable

_ALCOHOL = BY_KEY["alcohol_g"]
_GLASS = SimpleNamespace(unit="glasses")
_WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _glasses(grams: float) -> float:
    return grams / STANDARD_GLASS_G


def _range_bounds(days: int | None) -> tuple[str, str]:
    end = clock.today()
    start = date(2000, 1, 1) if days is None else end - timedelta(days=days - 1)
    return start.isoformat(), end.isoformat()


def _relative_day(day: str) -> str:
    d = date.fromisoformat(day)
    delta = (clock.today() - d).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    if delta < 7:
        return f"{delta} days ago"
    return f"{d:%d %b %Y}"


def _stat_tile(label: str, value: str) -> None:
    with ui.column().classes("items-center gap-0").style(
            "flex:1 1 140px;padding:8px 4px"):
        ui.label(value).classes("ph-num text-2xl font-medium")
        ui.label(label).classes("ph-muted text-xs text-center")


def render(db: NutritionDB) -> None:
    state = {"days": 30, "start": "", "end": ""}

    with theme.page_shell("Alcohol", subtitle="Grams, glasses & drinking "
                          "days over time", active="alcohol"):
        range_chips = ui.row().classes("gap-2 w-full").style("flex-wrap:wrap")
        stats_holder = ui.row().classes("w-full gap-1").style(
            "flex-wrap:wrap;margin-top:10px")

        ui.label("Over time").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            chart_holder = ui.column().classes("w-full")

        ui.label("By day of week").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            weekday_holder = ui.column().classes("w-full")

        ui.label("Distribution").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=20, cls="w-full"):
            dist_holder = ui.column().classes("w-full")

        ui.label("Where it comes from").classes(
            "ph-display text-xl").style("margin-top:22px")
        with theme.card(pad=20, cls="w-full"):
            pie_holder = ui.column().classes("items-center w-full")

        def draw_stats() -> None:
            stats_holder.clear()
            rows = db.daily_totals_range(state["start"], state["end"])
            # A day only counts as "drinking" past DRINKING_DAY_MIN_G (e.g.
            # a single alcohol-free beer doesn't) — but total_g still sums
            # every row, so that small amount still counts toward the
            # totals/averages below, it just doesn't count the day itself.
            total_g = sum(r["alcohol_g"] or 0 for r in rows)
            drinking_days = [r for r in rows
                             if (r["alcohol_g"] or 0) >= DRINKING_DAY_MIN_G]
            drinking_g = sum(r["alcohol_g"] or 0 for r in drinking_days)
            summary = db.log_summary(state["start"], state["end"])
            avg_drinking = drinking_g / len(drinking_days) if drinking_days else 0
            avg_per_day = total_g / summary["days"] if summary["days"] else 0
            streaks = db.alcohol_streaks(state["start"], state["end"])
            with stats_holder:
                _stat_tile("Total alcohol",
                          f'{fmt(_glasses(total_g), "glass")} glasses')
                _stat_tile("Drinking days",
                          f'{len(drinking_days)} / {summary["days"]}')
                _stat_tile("Avg per drinking day",
                          f'{fmt(_glasses(avg_drinking), "glass")} glasses')
                _stat_tile("Avg per day",
                          f'{fmt(_glasses(avg_per_day), "glass")} glasses')
                _stat_tile("From alcohol",
                          f'{fmt(total_g * ALCOHOL_KCAL_PER_G, "kcal")} kcal')
                _stat_tile("Current alcohol-free streak",
                          f'{streaks["current"]} day'
                          f'{"s" if streaks["current"] != 1 else ""}')
                _stat_tile("Longest alcohol-free streak",
                          f'{streaks["best"]} day'
                          f'{"s" if streaks["best"] != 1 else ""}')

        def draw_chart() -> None:
            chart_holder.clear()
            rows = db.daily_totals_range(state["start"], state["end"])
            with chart_holder:
                if not any((r["alcohol_g"] or 0) > 0 for r in rows):
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:50px 0"):
                        ui.icon("wine_bar").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("Nothing logged with alcohol in this "
                                 "range yet").classes("ph-muted text-sm")
                    return
                if state["days"] is not None and state["days"] <= _DAILY_CHART_MAX_DAYS:
                    ui.label("Glasses per day").classes("text-xs ph-muted").style(
                        "margin-bottom:4px")
                    labels = [chart_day_label(r["day"]) for r in rows]
                    values = [round(_glasses(r["alcohol_g"] or 0), 1) for r in rows]
                else:
                    ui.label("Glasses per week").classes(
                        "text-xs ph-muted").style("margin-bottom:4px")
                    weekly: dict[str, float] = {}
                    for r in rows:
                        y, w, _ = date.fromisoformat(r["day"]).isocalendar()
                        weekly[f"{y}-W{w:02d}"] = (weekly.get(f"{y}-W{w:02d}", 0)
                                                   + (r["alcohol_g"] or 0))
                    labels = list(weekly.keys())
                    values = [round(_glasses(v), 1) for v in weekly.values()]
                ui.echart({
                    "tooltip": {"trigger": "axis",
                               "formatter": "{b}<br/>{c} glasses"},
                    "grid": {"left": 6, "right": 10, "top": 16, "bottom": 24,
                            "containLabel": True},
                    "xAxis": {"type": "category", "data": labels,
                             "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                             "axisTick": {"show": False}},
                    "yAxis": {"type": "value", "axisLabel": {"fontSize": 10}},
                    "color": [_ALCOHOL.color],
                    "series": [{"type": "bar", "data": values,
                               "itemStyle": {"borderRadius": [3, 3, 0, 0]}}],
                }).classes("w-full").style("height:280px")

        def draw_weekday() -> None:
            weekday_holder.clear()
            rows = db.daily_totals_range(state["start"], state["end"])
            buckets: list[list[float]] = [[] for _ in range(7)]
            for r in rows:
                buckets[date.fromisoformat(r["day"]).weekday()].append(
                    r["alcohol_g"] or 0)
            averages = [round(_glasses(sum(b) / len(b)), 2) if b else 0
                       for b in buckets]
            with weekday_holder:
                if not any(averages):
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:40px 0"):
                        ui.icon("bar_chart").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("No data in this range yet").classes(
                            "ph-muted")
                    return
                ui.label("Avg glasses per logged day, by weekday").classes(
                    "text-xs ph-muted").style("margin-bottom:4px")
                ui.echart({
                    "tooltip": {"trigger": "axis",
                               "formatter": "{b}<br/>{c} glasses"},
                    "grid": {"left": 6, "right": 10, "top": 16, "bottom": 24,
                            "containLabel": True},
                    "xAxis": {"type": "category", "data": _WEEKDAY_LABELS,
                             "axisLabel": {"fontSize": 11, "color": theme.MUTED},
                             "axisTick": {"show": False}},
                    "yAxis": {"type": "value", "axisLabel": {"fontSize": 10}},
                    "color": [_ALCOHOL.color],
                    "series": [{"type": "bar", "data": averages,
                               "barMaxWidth": 40,
                               "itemStyle": {"borderRadius": [4, 4, 0, 0]}}],
                }).classes("w-full").style("height:240px")

        def draw_distribution() -> None:
            dist_holder.clear()
            rows = db.daily_totals_range(state["start"], state["end"])
            with dist_holder:
                if not rows:
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:60px 0"):
                        ui.icon("scatter_plot").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("No data logged in this range yet").classes(
                            "ph-muted text-sm")
                    return
                points = [{"name": f'{_relative_day(r["day"])}: '
                                   f'{fmt(_glasses(r["alcohol_g"] or 0), "glass")} '
                                   "glasses",
                          "value": [round(_glasses(r["alcohol_g"] or 0), 2),
                                    jitter(r["day"])]}
                         for r in rows]
                values = [p["value"][0] for p in points]
                mean_v = sum(values) / len(values)
                ui.echart({
                    "tooltip": {"trigger": "item", "formatter": "{b}"},
                    "grid": {"left": 12, "right": 20, "top": 20, "bottom": 30,
                            "containLabel": True},
                    "xAxis": {"type": "value", "name": "glasses", "nameGap": 4,
                             "nameTextStyle": {"fontSize": 10, "color": theme.MUTED},
                             "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                             "splitLine": {"lineStyle": {"color": theme.LINE}}},
                    "yAxis": {"type": "value", "min": -1, "max": 1, "show": False,
                             "splitLine": {"show": False}},
                    "color": [_ALCOHOL.color],
                    "series": [{
                        "type": "scatter", "symbolSize": 11, "data": points,
                        "itemStyle": {"opacity": 0.7},
                        "markLine": {"silent": True, "symbol": "none", "data": [
                            {"xAxis": round(mean_v, 2),
                             "label": {"formatter": "Avg", "fontSize": 10,
                                      "color": theme.MUTED},
                             "lineStyle": {"color": theme.MUTED, "type": "dashed",
                                          "width": 1.5}},
                        ]},
                    }],
                }).classes("w-full").style("height:180px")
                ui.label(f'Each dot is one logged day ({len(rows)} in this '
                         "range, including 0-glass days). Vertical spread "
                         "is just to avoid overlap — only left/right "
                         "position means anything.").classes(
                    "ph-muted text-xs").style(
                    "margin-top:2px;text-align:center")

        def draw_pie() -> None:
            pie_holder.clear()
            entries = db.entries_for_range(state["start"], state["end"])
            data = nutrient_breakdown(entries, "alcohol_g")
            for d in data:
                d["value"] = _glasses(d["value"])
            with pie_holder:
                nutrient_pie_chart(data, _GLASS,
                                   empty_message="Nothing logged with "
                                                "alcohol in this range")

        def draw_all() -> None:
            start, end = _range_bounds(state["days"])
            state["start"], state["end"] = start, end
            draw_stats()
            draw_chart()
            draw_weekday()
            draw_distribution()
            draw_pie()

        def draw_range_chips() -> None:
            range_chips.clear()
            with range_chips:
                for days, label in _RANGES:
                    on = days == state["days"]
                    ui.button(label, color=None, on_click=lambda d=days: (
                        state.update(days=d), draw_range_chips(),
                        draw_all())).props("unelevated no-caps").style(
                        "border-radius:14px;padding:8px 14px;"
                        f'background:{theme.PRIMARY if on else theme.SURFACE};'
                        f'color:{theme.ON_PRIMARY if on else theme.MUTED};'
                        f'border:1px solid {theme.LINE if not on else theme.PRIMARY};'
                        f'{"font-weight:600;" if on else ""}')

        draw_range_chips()
        draw_all()
