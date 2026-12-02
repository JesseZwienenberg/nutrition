"""Explorer: the big chart at the top of Trends.

One metric shows its daily values as dots coloured by goal band, a 7-day
rolling average and the goal's five thresholds as shaded zones.
Several nutrients at once switch to rolling averages as % of each one's
ideal, so grams, milligrams and kcal can share one axis.

The chart always holds all of history; the selected range is its dataZoom
window. Dragging the overview strip sets
the page-wide range, and a range set elsewhere (the preset chips) moves the
window — both without rebuilding the chart."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import date
from typing import Callable

from nicegui import ui

from nutrition.core import theme

from .. import clock
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS
from ..ui import fmt_price, grade_band
from . import charts, stats
from .data import TrendData, iso_days, shift_days

ROLLING_DAYS = 7
MAX_MULTI = 4
ZOOM_DEBOUNCE_S = .35

BAND_COLOR = {"good": theme.GOOD, "low": theme.CAUTION, "high": theme.CAUTION,
              "low_bad": theme.WARN, "high_bad": theme.WARN}
BAND_LABEL = {"good": "In range", "low": "A bit low", "high": "A bit high",
              "low_bad": "Too low", "high_bad": "Too high"}


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    color: str
    fmt: Callable[[float], str]
    single_only: bool = False   # can't share the %-of-ideal axis


def _grams(unit: str) -> Callable[[float], str]:
    def f(v: float) -> str:
        if unit == "kcal":
            return f"{v:,.0f} kcal"
        return f"{v:.1f} {unit}" if v < 10 else f"{v:,.0f} {unit}"
    return f


METRICS: dict[str, Metric] = {
    n.key: Metric(n.key, n.label, n.color, _grams(n.unit))
    for n in DISPLAY_NUTRIENTS}
METRICS["grade"] = Metric("grade", "Day grade", theme.PRIMARY,
                          lambda v: f"{v:.1f} / 10", single_only=True)
METRICS["cost"] = Metric("cost", "Cost", theme.GOOD, fmt_price,
                         single_only=True)


def _day_label(iso: str) -> str:
    d = date.fromisoformat(iso)
    s = f"{d:%a} {d.day} {d:%b}"
    return s if d.year == clock.today().year else f"{s} {d.year}"


def _ideal(td: TrendData, key: str) -> float | None:
    g = td.goals.get(key)
    if g and g["enabled"] and g["ideal"]:
        return g["ideal"]
    d = BY_KEY[key].default_thresholds
    return d[2] if d and d[2] else None


def _band(td: TrendData, key: str, v: float | None, day: str | None = None) -> str | None:
    """The band of one day's value; ``day`` lets a goal relative to energy
    use that day's calories."""
    if v is None:
        return None
    if key == "grade":
        return "good" if v >= 7 else "low" if v >= 5.5 else "low_bad"
    if key == "cost":
        return None
    return stats.band(v, td.goal_on(key, day) if day else td.goals.get(key))


def _goal_zones(td: TrendData, key: str) -> list:
    """markArea pairs shading the goal's healthy/caution/unhealthy zones on
    the y-axis (so they span the whole width at every zoom level)."""
    if key == "grade":
        edges = [(1, 5.5, theme.WARN), (5.5, 7, theme.CAUTION),
                 (7, 10, theme.GOOD)]
    else:
        g = td.goals.get(key)
        if key == "cost" or not g or not g["enabled"]:
            return []
        ul, hl, hh, uh = (g["unhealthy_low"], g["healthy_low"],
                          g["healthy_high"], g["unhealthy_high"])
        edges = []
        if ul > 0:
            edges.append((0, ul, theme.WARN))
        if hl > ul:
            edges.append((ul, hl, theme.CAUTION))
        edges += [(hl, hh, theme.GOOD), (hh, uh, theme.CAUTION),
                  (uh, uh * 100, theme.WARN)]   # clipped to the plot
    return [[{"yAxis": lo, "itemStyle": {"color": theme.rgba(c, .07)}},
             {"yAxis": hi}] for lo, hi, c in edges if hi > lo]


class Explorer:
    def __init__(self, td: TrendData, rs) -> None:
        self.td, self.rs = td, rs
        self.days = td.all_days()
        self.selected: list[str] = ["energy_kcal"]
        self.chart: ui.echart | None = None
        self._zoom_gen = 0
        # One page-level listener for clicks anywhere on the plot (see
        # _hook_plot_click): the payload is a day's index into self.days.
        ui.on("trends_explorer_day", self._open_day)

    # ---------------------------------------------------------- building

    def render(self) -> None:
        with theme.card(pad=16, cls="w-full"):
            self._chips()
            self._summary()
            self._build_chart()

    @ui.refreshable_method
    def _chips(self) -> None:
        with ui.row().classes("gap-2 w-full items-center").style(
                "margin-bottom:6px"):
            for m in METRICS.values():
                on = m.key in self.selected
                with ui.button(color=None,
                               on_click=lambda k=m.key: self._toggle(k)).props(
                        "unelevated no-caps dense").style(
                        "border-radius:12px;padding:3px 10px;"
                        f"background:{theme.PRIMARY_SOFT if on else theme.SURFACE};"
                        f"border:1px solid {theme.PRIMARY if on else theme.LINE};"
                        f"color:{theme.INK if on else theme.MUTED};"
                        f'{"font-weight:600;" if on else ""}'):
                    ui.element("span").style(
                        f"width:8px;height:8px;border-radius:50%;"
                        f"background:{m.color};margin-right:6px;"
                        "display:inline-block")
                    ui.label(m.label).classes("text-xs")
            if len(self.selected) == 1 and not METRICS[self.selected[0]].single_only:
                ui.label(f"tip: pick up to {MAX_MULTI} nutrients to compare").classes(
                    "ph-muted text-xs")

    def _toggle(self, key: str) -> None:
        sel = self.selected
        if METRICS[key].single_only or any(METRICS[k].single_only for k in sel):
            self.selected = [key]
        elif key in sel:
            if len(sel) > 1:
                sel.remove(key)
        else:
            sel.append(key)
            if len(sel) > MAX_MULTI:
                sel.pop(0)
        self._chips.refresh()
        self._summary.refresh()
        self._build_chart.refresh()

    @property
    def multi(self) -> bool:
        return len(self.selected) > 1

    # ----------------------------------------------------------- summary

    @ui.refreshable_method
    def _summary(self) -> None:
        rs, td = self.rs, self.td
        prev_end = shift_days(rs.start, -1)
        prev_start = shift_days(rs.start, -rs.length)
        has_prev = td.first_day is not None and prev_start >= td.first_day
        logged = len(td.logged_days(rs.start, rs.end))
        parts: list[tuple[str, str]] = []   # (text, colour)

        def change(key: str) -> str | None:
            if not has_prev:
                return None
            _, _, pct = stats.period_compare(td.series(key, rs.start, rs.end),
                                             td.series(key, prev_start, prev_end))
            if pct is None:
                return None
            arrow = "▲" if pct > 0.5 else "▼" if pct < -0.5 else "■"
            return f"{arrow} {abs(pct):.0f}%"

        if self.multi:
            for k in self.selected:
                avg = stats.mean(td.series(k, rs.start, rs.end))
                if avg is None:
                    continue
                c = change(k)
                parts.append((f"{METRICS[k].label} {METRICS[k].fmt(avg)}/day"
                              + (f" {c}" if c else ""), theme.INK))
        else:
            k = self.selected[0]
            m = METRICS[k]
            vals = td.series(k, rs.start, rs.end)
            avg = stats.mean(vals)
            if avg is not None:
                if k == "cost":
                    parts.append((f"{fmt_price(sum(v for v in vals if v))} total",
                                  theme.INK))
                parts.append((f"avg {m.fmt(avg)}"
                              + ("/day" if k != "grade" else ""), theme.INK))
                bands = [_band(td, k, v, d) for d, v in
                         zip(iso_days(rs.start, rs.end), vals) if v is not None]
                if bands and any(b is not None for b in bands):
                    good = sum(b == "good" for b in bands) / len(bands) * 100
                    parts.append((f"{good:.0f}% of days "
                                  + ("graded 7+" if k == "grade" else "in range"),
                                  theme.GOOD if good >= 50 else theme.WARN))
                c = change(k)
                if c:
                    parts.append((f"{c} vs previous {rs.length} days", theme.MUTED))
        parts.append((f"{logged} of {rs.length} days logged", theme.MUTED))

        with ui.row().classes("w-full items-baseline gap-x-4 gap-y-1").style(
                "margin:2px 0 4px"):
            for text, color in parts:
                ui.label(text).classes("ph-num text-sm").style(f"color:{color}")

    # ------------------------------------------------------------- chart

    @ui.refreshable_method
    def _build_chart(self) -> None:
        if not self.multi:
            self._legend()
        self.chart = ui.echart(self._options()).classes("w-full").style(
            "height:400px")
        self.chart.on("chart:datazoom", self._on_zoom,
                      ["start", "end", "batch"])
        ui.timer(0, lambda c=self.chart: self._hook_plot_click(c), once=True)

    def _legend(self) -> None:
        """What the single-metric view's marks mean. The dots take their
        colour from the goal band, which one ECharts legend entry per
        series can't show — so this is plain HTML."""
        k = self.selected[0]
        m = METRICS[k]
        goal = self.td.goals.get(k)
        if k == "grade":
            dots = [(theme.GOOD, "Good day (7+)"), (theme.CAUTION, "Fair"),
                    (theme.WARN, "Rough (under 5.5)")]
        elif k != "cost" and goal and goal["enabled"]:
            dots = [(theme.GOOD, "In range"), (theme.CAUTION, "A bit off"),
                    (theme.WARN, "Too high / too low")]
        else:
            dots = [(m.color, "One day")]
        with ui.row().classes("w-full justify-end items-center gap-x-4 gap-y-1"
                              ).style("margin-bottom:2px"):
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.element("span").style(
                    f"width:16px;height:3px;border-radius:2px;background:{m.color}")
                ui.label(f"{ROLLING_DAYS}-day average").classes(
                    "text-xs ph-muted")
            for color, label in dots:
                with ui.row().classes("items-center gap-1 no-wrap"):
                    ui.element("span").style(
                        f"width:8px;height:8px;border-radius:50%;"
                        f"background:{color}")
                    ui.label(label).classes("text-xs ph-muted")

    def _window(self) -> tuple[int, int]:
        first = self.days.index(self.rs.start)
        return first, first + self.rs.length - 1

    def _options(self) -> dict:
        start_i, end_i = self._window()
        series = (self._multi_series() if self.multi
                  else self._single_series())
        series.append(charts.week_shade_series(self.days))
        y = charts.value_axis(min=0)
        if self.multi:
            y["axisLabel"] = {**y["axisLabel"], "formatter": "{value}%"}
        elif self.selected[0] == "grade":
            y.update(min=1, max=10, interval=1)
        elif (cap := self._cap()) is not None:
            y.update(max=round(cap))
        zoom = {"startValue": start_i, "endValue": end_i,
                "minValueSpan": min(6, len(self.days) - 1)}
        return {
            "animationDurationUpdate": 300,
            "tooltip": {**charts.TOOLTIP,
                        ":formatter": self._tooltip_js()},
            "legend": {"show": self.multi, "top": 0, "right": 0,
                       "icon": "roundRect",
                       "itemWidth": 12, "itemHeight": 4,
                       "textStyle": {"fontSize": 11, "color": theme.MUTED},
                       "data": [s["name"] for s in series if s.get("name")]},
            "grid": charts.grid(top=34 if self.multi else 16, bottom=72),
            "xAxis": charts.day_axis(self.days),
            "yAxis": [y, charts.HIDDEN_Y_AXIS],
            "dataZoom": [
                # Slider only, deliberately no "inside" dataZoom: an inside
                # zoom swallows the mouse wheel over the plot (even with
                # wheel-zoom switched off), so the page wouldn't scroll.
                {"type": "slider", **zoom, "height": 34, "bottom": 8,
                 "borderColor": theme.LINE,
                 "fillerColor": theme.rgba(theme.PRIMARY, .12),
                 "handleStyle": {"color": theme.SURFACE,
                                 "borderColor": theme.PRIMARY},
                 "moveHandleStyle": {"color": theme.rgba(theme.PRIMARY, .35)},
                 "dataBackground": {
                     "lineStyle": {"color": theme.MUTED, "width": 1},
                     "areaStyle": {"color": theme.rgba(theme.MUTED, .12)}},
                 "selectedDataBackground": {
                     "lineStyle": {"color": theme.PRIMARY, "width": 1},
                     "areaStyle": {"color": theme.rgba(theme.PRIMARY, .18)}},
                 "showDetail": False,
                 "textStyle": {"color": theme.MUTED, "fontSize": 10}},
            ],
            "series": series,
        }

    def _cap(self) -> float | None:
        """The top of the value axis when one day is far above the rest (see
        ``stats.axis_cap``); None for the usual automatic axis."""
        k = self.selected[0]
        goal = self.td.goals.get(k) or {}
        edge = goal.get("unhealthy_high", 0) if goal.get("enabled") else 0
        return stats.axis_cap([self.td.value(k, d) for d in self.days],
                              at_least=(edge or 0) * 1.1)

    def _single_series(self) -> list[dict]:
        k = self.selected[0]
        m = METRICS[k]
        raw = [self.td.value(k, d) for d in self.days]
        roll = stats.rolling_mean(raw, ROLLING_DAYS)
        cap = None if k == "grade" else self._cap()
        dots = []
        for d, v in zip(self.days, raw):
            if v is None:
                dots.append(None)
                continue
            b = _band(self.td, k, v, d)
            dot = {"value": round(v, 2), "t": m.fmt(v) + (
                f" · {BAND_LABEL[b] if k != 'grade' else grade_band(v)[0]}"
                if b else ""),
                "itemStyle": {"color": BAND_COLOR.get(b, m.color)}}
            if cap is not None and v > cap:
                # Off the scale: pinned to the top edge as an arrow; the
                # tooltip still gives the real number.
                dot.update(value=round(cap, 2), symbol="triangle", symbolSize=11,
                           t=dot["t"] + " · off the scale")
            dots.append(dot)
        line = {"name": f"{ROLLING_DAYS}-day average", "type": "line",
                "smooth": .3, "showSymbol": False, "connectNulls": False,
                "z": 3, "color": m.color, "lineStyle": {"width": 2.5},
                "data": [None if v is None else {"value": round(v, 2),
                                                  "t": m.fmt(v)} for v in roll],
                "markArea": {"silent": True, "data": _goal_zones(self.td, k)}}
        ideal = _ideal(self.td, k) if k not in ("grade", "cost") else None
        if ideal and self.td.goals.get(k, {}).get("enabled"):
            line["markLine"] = {
                "silent": True, "symbol": "none",
                "lineStyle": {"color": theme.MUTED, "type": "dashed", "width": 1},
                "label": {"formatter": "Ideal", "position": "insideEndTop",
                          "fontSize": 10, "color": theme.MUTED},
                "data": [{"yAxis": ideal}]}
        return [line, {
            "name": "Daily", "type": "scatter", "z": 4, "symbolSize": 7,
            "color": m.color,
            "itemStyle": {"borderColor": theme.SURFACE, "borderWidth": 1.5,
                          "opacity": .9},
            "data": dots}]

    def _multi_series(self) -> list[dict]:
        out = []
        for k in self.selected:
            m = METRICS[k]
            ideal = _ideal(self.td, k) or 1
            roll = stats.rolling_mean([self.td.value(k, d) for d in self.days],
                                      ROLLING_DAYS)
            out.append({
                "name": m.label, "type": "line", "smooth": .3,
                "showSymbol": False, "connectNulls": False, "color": m.color,
                "lineStyle": {"width": 2.5},
                "data": [None if v is None else {
                    "value": round(v / ideal * 100, 1),
                    "t": f"{m.fmt(v)} ({v / ideal * 100:.0f}% of ideal)"}
                    for v in roll]})
        out[0]["markLine"] = {
            "silent": True, "symbol": "none",
            "lineStyle": {"color": theme.MUTED, "type": "dashed", "width": 1},
            "label": {"formatter": "Ideal", "position": "insideEndTop",
                      "fontSize": 10, "color": theme.MUTED},
            "data": [{"yAxis": 100}]}
        return out

    def _tooltip_js(self) -> str:
        labels = json.dumps([_day_label(d) for d in self.days])
        hint = (f"{ROLLING_DAYS}-day averages · click to open the day"
                if self.multi else "click to open the day")
        return f"""ps => {{
            const L = {labels};
            let h = '<div style="font-weight:600;margin-bottom:4px">'
                    + L[ps[0].dataIndex] + '</div>';
            let any = false;
            for (const p of ps) {{
                if (!p.data || p.data.t === undefined) continue;
                any = true;
                h += '<div>' + p.marker + p.seriesName + ': <b>'
                     + p.data.t + '</b></div>';
            }}
            if (!any) h += '<div style="color:{theme.MUTED}">Nothing logged</div>';
            return h + '<div style="color:{theme.MUTED};font-size:11px;'
                     + 'margin-top:4px">{hint}</div>';
        }}"""

    # ------------------------------------------------------ interaction

    def _hook_plot_click(self, chart: ui.echart) -> None:
        """Clicking anywhere inside the plot opens the day under the
        cursor — not just a dot, so it also works for the line-only
        multi-nutrient view. zrender only fires ``click`` without a drag in
        between, so panning the plot doesn't navigate."""
        ui.run_javascript(f"""
            const t = setInterval(() => {{
                const c = getElement({chart.id})?.chart;
                if (!c) return;
                clearInterval(t);
                c.getZr().on('click', e => {{
                    const p = [e.offsetX, e.offsetY];
                    if (!c.containPixel({{gridIndex: 0}}, p)) return;
                    const i = c.convertFromPixel({{xAxisIndex: 0}}, p[0]);
                    if (i != null && i >= 0) emitEvent('trends_explorer_day', i);
                }});
                c.getZr().on('mousemove', e => {{
                    c.getZr().setCursorStyle(
                        c.containPixel({{gridIndex: 0}}, [e.offsetX, e.offsetY])
                        ? 'pointer' : 'default');
                }});
            }}, 50);
        """)

    def _open_day(self, e) -> None:
        i = e.args
        if isinstance(i, int) and 0 <= i < len(self.days):
            day = self.days[i]
            if self.td.logged(day):
                ui.navigate.to(f"/today/{day}")

    async def _on_zoom(self, e) -> None:
        args = e.args or {}
        z = (args.get("batch") or [args])[0]
        if z.get("start") is None or z.get("end") is None:
            return
        self._zoom_gen += 1
        gen = self._zoom_gen
        await asyncio.sleep(ZOOM_DEBOUNCE_S)
        if gen != self._zoom_gen:
            return                      # a newer drag event superseded this
        n = len(self.days) - 1
        lo = round(z["start"] / 100 * n)
        hi = max(lo, round(z["end"] / 100 * n))
        self.rs.set(self.days[lo], self.days[hi])

    def on_range(self) -> None:
        """The page range changed: move the zoom window in place (no
        rebuild, so a drag in progress isn't lost)."""
        self._summary.refresh()
        if self.chart is None:
            return
        start_i, end_i = self._window()
        for dz in self.chart.options["dataZoom"]:
            dz.update(startValue=start_i, endValue=end_i)
            dz.pop("start", None)
            dz.pop("end", None)
        self.chart.update()
