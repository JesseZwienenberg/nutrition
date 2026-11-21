"""Relationships: what moves together, and how the range's overall shape
compares with the one before it.

- Scatter: pick any two of the nutrients / day grade / cost; one dot per
  logged day in the range, coloured by that day's grade, with a
  least-squares trend line and a plain-language read of the correlation.
- Radar: each nutrient's average per day as % of its ideal, this range vs
  the previous one of the same length, against a 100% "ideal" ring."""
from __future__ import annotations

from nicegui import ui

from nutrition.core import theme

from ..nutrients import DISPLAY_NUTRIENTS
from . import stats
from .data import TrendData, shift_days
from .explorer import METRICS, _day_label, _ideal

MIN_POINTS = 10
RADAR_CAP = 200          # % of ideal; anything above is drawn on the rim

GRADE_DOTS = [(7, theme.GOOD, "Good day (7+)"), (5.5, theme.CAUTION, "Fair"),
              (0, theme.WARN, "Rough (under 5.5)")]


def _grade_color(g: float | None) -> str:
    if g is None:
        return theme.MUTED
    return next(c for lo, c, _ in GRADE_DOTS if g >= lo)


def _unit_name(key: str) -> str:
    if key == "grade":
        return "Day grade (1–10)"
    if key == "cost":
        return "Cost (€)"
    n = next(n for n in DISPLAY_NUTRIENTS if n.key == key)
    return f"{n.label} ({n.unit})"


def _describe(r: float | None, x: str, y: str) -> str:
    xl, yl = METRICS[x].label.lower(), METRICS[y].label.lower()
    label = stats.strength_label(r)
    if r is None:
        return f"{label} between {xl} and {yl}"
    rtxt = f"(r = {r:.2f})".replace("-", "−")
    if abs(r) < .2:
        return f"{label} between {xl} and {yl} {rtxt}"
    trend = "higher" if r > 0 else "lower"
    more = {"grade": "a higher day grade", "cost": "more spent"}.get(
        x, f"more {xl}")
    return f"{label}: on days with {more}, {yl} tends to be {trend} {rtxt}"


def _how_sure(r: float | None, n: int) -> str:
    """The sample size and the 95% interval of the correlation, in words."""
    span = stats.pearson_interval(r, n)
    if span is None:
        return f"{n} days"
    text = f"{n} days · with this many, r could be anywhere from {span[0]:.2f} to {span[1]:.2f}"
    return text.replace("-", "−")


def _built_in(td: TrendData, x: str, y: str) -> str | None:
    """A warning when one side is the day grade and the other is a nutrient the
    grade is calculated from: that link exists by construction."""
    if "grade" not in (x, y) or x == y:
        return None
    other = y if x == "grade" else x
    goal = td.goals.get(other)
    if not goal or not goal.get("enabled"):
        return None
    return (f"The day grade is calculated from {METRICS[other].label.lower()} "
            "(among others), so part of this link is built in.")


class Relations:
    def __init__(self, td: TrendData, rs) -> None:
        self._animate = True
        self.td, self.rs = td, rs
        # Two things that are measured separately. (The old default, sugar
        # against the day grade, is circular: sugar is part of the grade.)
        self.x, self.y = "energy_kcal", "saturated_g"

    def render(self) -> None:
        with ui.element("div").classes("ph-grid w-full").style(
                "grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr))"):
            with theme.card(pad=16, cls="w-full"):
                ui.label("What moves together").classes("ph-display text-xl")
                self._scatter_controls()
                self._scatter()
            with theme.card(pad=16, cls="w-full"):
                ui.label("Your nutrient shape").classes("ph-display text-xl")
                ui.label("average per day as % of your ideal — the dashed "
                         "ring is 100%").classes("ph-muted text-xs")
                self._radar()

    def on_range(self) -> None:
        # Redraw for a new range without replaying each chart's grow-in
        # animation (which would flash on every slider drag).
        self._animate = False
        self._scatter.refresh()
        self._radar.refresh()
        self._animate = True

    # ----------------------------------------------------------- scatter

    def _scatter_controls(self) -> None:
        options = {k: m.label for k, m in METRICS.items()}
        with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                "margin:4px 0"):
            xs = ui.select(options, value=self.x, label="Across").props(
                "dense outlined options-dense").classes("text-sm").style(
                "min-width:130px")
            swap = ui.button(icon="swap_horiz", color=None).props(
                "flat round dense").style(f"color:{theme.MUTED}").tooltip(
                "Swap axes")
            ys = ui.select(options, value=self.y, label="Up").props(
                "dense outlined options-dense").classes("text-sm").style(
                "min-width:130px")

        def changed() -> None:
            self.x, self.y = xs.value, ys.value
            self._scatter.refresh()

        def do_swap() -> None:
            # Setting both values fires changed() twice; the second call
            # sees the final pair.
            x, y = self.y, self.x
            xs.value, ys.value = x, y

        xs.on_value_change(changed)
        ys.on_value_change(changed)
        swap.on_click(do_swap)

    @ui.refreshable_method
    def _scatter(self) -> None:
        td, x, y = self.td, self.x, self.y
        days = [d for d in td.logged_days(self.rs.start, self.rs.end)
                if td.value(x, d) is not None and td.value(y, d) is not None]
        if len(days) < MIN_POINTS:
            with ui.column().classes("items-center w-full gap-1").style(
                    "padding:80px 0"):
                ui.icon("scatter_plot").classes("text-4xl").style(
                    f"color:{theme.LINE}")
                ui.label(f"Needs at least {MIN_POINTS} logged days with both "
                         f"values in the range — {len(days)} so far").classes(
                    "ph-muted text-sm")
            return
        xv = [td.value(x, d) for d in days]
        yv = [td.value(y, d) for d in days]
        r = stats.pearson(xv, yv)
        fit = stats.linear_fit(xv, yv)
        mx, my = METRICS[x], METRICS[y]

        ui.label(_describe(r, x, y)).classes("text-sm").style(
            f"color:{theme.INK};font-weight:600;margin:2px 0")
        ui.label(_how_sure(r, len(days))).classes("text-xs ph-muted")
        built_in = _built_in(td, x, y)
        if built_in:
            ui.label(built_in).classes("text-xs").style(f"color:{theme.NOTE}")
        with ui.row().classes("items-center gap-x-4 gap-y-1"):
            for _, color, label in GRADE_DOTS:
                with ui.row().classes("items-center gap-1 no-wrap"):
                    ui.element("span").style(
                        f"width:8px;height:8px;border-radius:50%;background:{color}")
                    ui.label(label).classes("text-xs ph-muted")
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.element("span").style(
                    f"width:16px;height:2px;background:{theme.INK};opacity:.6")
                ui.label("trend").classes("text-xs ph-muted")

        points = [{"value": [round(a, 2), round(b, 2)], "d": d,
                   "itemStyle": {"color": _grade_color(td.grades.get(d))},
                   "t": (f'<div style="font-weight:600;margin-bottom:2px">'
                         f"{_day_label(d)}</div>{mx.label}: <b>{mx.fmt(a)}</b>"
                         f"<br>{my.label}: <b>{my.fmt(b)}</b>"
                         f'<div style="color:{theme.MUTED};font-size:11px;'
                         'margin-top:3px">click to open the day</div>')}
                  for d, a, b in zip(days, xv, yv)]
        series = [{"type": "scatter", "symbolSize": 10, "data": points,
                   "itemStyle": {"borderColor": theme.SURFACE,
                                 "borderWidth": 1.5, "opacity": .9},
                   "emphasis": {"scale": 1.4}}]
        if fit:
            slope, icpt = fit
            lo, hi = min(xv), max(xv)
            series.append({"type": "line", "silent": True, "symbol": "none",
                           "tooltip": {"show": False}, "z": 1,
                           "lineStyle": {"color": theme.INK, "width": 2,
                                         "opacity": .6},
                           "data": [[lo, round(slope * lo + icpt, 2)],
                                    [hi, round(slope * hi + icpt, 2)]]})

        def axis(key: str, pos: str) -> dict:
            a = {"type": "value", "scale": True, "name": _unit_name(key),
                 "nameLocation": "middle", "nameGap": 30 if pos == "x" else 36,
                 "nameTextStyle": {"color": theme.MUTED, "fontSize": 11},
                 "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                 "splitLine": {"lineStyle": {"color": theme.LINE}}}
            if key == "grade":
                a.update(min=1, max=10, scale=False)
            return a

        ui.echart({
            "animation": self._animate,
            "tooltip": {"trigger": "item", "confine": True,
                        "backgroundColor": theme.SURFACE,
                        "borderColor": theme.LINE,
                        "textStyle": {"color": theme.INK, "fontSize": 12},
                        ":formatter": "p => p.data && p.data.t"},
            "grid": {"left": 34, "right": 16, "top": 16, "bottom": 36,
                     "containLabel": True},
            "xAxis": axis(x, "x"), "yAxis": axis(y, "y"),
            "series": series,
        }, on_point_click=self._open).classes("w-full").style("height:340px")

    def _open(self, e) -> None:
        day = (e.data or {}).get("d")
        if day and self.td.logged(day):
            ui.navigate.to(f"/today/{day}")

    # ------------------------------------------------------------- radar

    @ui.refreshable_method
    def _radar(self) -> None:
        td, rs = self.td, self.rs
        prev_start, prev_end = shift_days(rs.start, -rs.length), shift_days(rs.start, -1)
        nutrients = [n for n in DISPLAY_NUTRIENTS if _ideal(td, n.key)]

        def profile(start: str, end: str) -> dict | None:
            if not td.logged_days(start, end):
                return None
            vals, lines = [], []
            for n in nutrients:
                avg = stats.mean(td.series(n.key, start, end)) or 0
                pct = avg / _ideal(td, n.key) * 100
                vals.append(round(min(pct, RADAR_CAP), 1))
                lines.append(f"{n.label}: <b>{METRICS[n.key].fmt(avg)}</b>"
                             f" ({pct:.0f}%)")
            return {"value": vals, "lines": lines}

        now = profile(rs.start, rs.end)
        prev = (profile(prev_start, prev_end)
                if td.first_day and prev_end >= td.first_day else None)
        if now is None:
            ui.label("Nothing logged in this range").classes("ph-muted text-sm")
            return

        def item(p: dict, name: str, color: str, area: float,
                 dashed: bool = False) -> dict:
            return {"name": name, "value": p["value"],
                    "t": (f'<div style="font-weight:600;margin-bottom:2px">'
                          f"{name}</div>" + "<br>".join(p["lines"])),
                    "symbol": "circle", "symbolSize": 5,
                    "itemStyle": {"color": color},
                    "lineStyle": {"color": color, "width": 2,
                                  "type": "dashed" if dashed else "solid"},
                    "areaStyle": {"color": theme.rgba(color, area)}}

        data = [item(now, f"Last {rs.length} days", theme.PRIMARY, .18)]
        if prev is not None:
            data.insert(0, item(prev, f"The {rs.length} days before",
                                theme.ACCENT, .08))
        ideal = {"name": "Ideal", "value": [100] * len(nutrients),
                 "symbol": "none", "silent": True,
                 "lineStyle": {"color": theme.MUTED, "type": "dashed",
                               "width": 1}, "areaStyle": {"opacity": 0},
                 "tooltip": {"show": False}}
        ui.echart({
            "animation": self._animate,
            "tooltip": {"trigger": "item", "confine": True,
                        "backgroundColor": theme.SURFACE,
                        "borderColor": theme.LINE,
                        "textStyle": {"color": theme.INK, "fontSize": 12},
                        ":formatter": "p => p.data && p.data.t"},
            "legend": {"bottom": 0, "icon": "roundRect", "itemWidth": 12,
                       "itemHeight": 4,
                       "textStyle": {"color": theme.MUTED, "fontSize": 11},
                       "data": [d["name"] for d in data]},
            "radar": {"center": ["50%", "48%"], "radius": "74%",
                      "indicator": [{"name": n.label, "max": RADAR_CAP}
                                    for n in nutrients],
                      "splitNumber": 4,
                      "axisName": {"color": theme.INK, "fontSize": 11},
                      "splitLine": {"lineStyle": {"color": theme.LINE}},
                      "splitArea": {"show": False},
                      "axisLine": {"lineStyle": {"color": theme.LINE}}},
            "series": [{"type": "radar", "data": [ideal] + data}],
            # Narrow card: shrink the web so the outer labels still fit.
            "media": [{"query": {"maxWidth": 420}, "option": {
                "radar": {"radius": "52%",
                          "axisName": {"fontSize": 10}}}}],
        }).classes("w-full").style("height:380px")
