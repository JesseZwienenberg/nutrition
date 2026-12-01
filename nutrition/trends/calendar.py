"""Calendar: every logged day as one square, GitHub-contribution style,
coloured by its day grade or by where one nutrient landed against its goal.
Always covers all of history (one block per calendar year, newest first);
the page's selected range stays at full strength while the rest dims, so
it shows where the range sits in the bigger picture. Click a day to open
it."""
from __future__ import annotations

from datetime import date

from nicegui import ui

from nutrition.core import theme

from ..nutrients import DISPLAY_NUTRIENTS
from ..ui import grade_band
from . import stats
from .data import TrendData
from .explorer import METRICS, _day_label

MIN_CELL, MAX_CELL = 20, 34   # px per day square, incl. its 2px border gap
TARGET_WIDTH = 1000     # px the squares aim to fill (short histories get
                        # bigger squares; a full year gets the minimum)
BLOCK_GAP = 46          # px between year blocks (room for month labels)
TOP = 8                 # px above the first block (the colours are explained
                        # by the breakdown beside or under the chart, which
                        # doesn't scroll away with the squares on a phone)
OUT_OF_RANGE_OPACITY = .3

# Grade pieces mirror ui._GRADE_BANDS, light → dark within each status hue
# so "how good" still reads without relying on hue alone.
GRADE_PIECES = [
    {"gte": 8.5, "color": theme.GOOD, "label": "Excellent 8.5+"},
    {"gte": 7, "lt": 8.5, "color": theme.GOOD_LIGHT, "label": "Good 7+"},
    {"gte": 5.5, "lt": 7, "color": theme.CAUTION, "label": "Fair"},
    {"gte": 3.5, "lt": 5.5, "color": theme.rgba(theme.WARN, .6), "label": "Rough"},
    {"lt": 3.5, "color": theme.WARN, "label": "Tough < 3.5"},
]
# Nutrient mode encodes the day's band as 0-4 (see _BAND_CODE).
_BAND_CODE = {"good": 4, "low": 3, "high": 2, "low_bad": 1, "high_bad": 0}
BAND_PIECES = [
    {"value": 4, "color": theme.GOOD, "label": "In range"},
    {"value": 3, "color": theme.rgba(theme.CAUTION, .75), "label": "A bit low"},
    {"value": 2, "color": theme.CAUTION, "label": "A bit high"},
    {"value": 1, "color": theme.rgba(theme.WARN, .6), "label": "Too low"},
    {"value": 0, "color": theme.WARN, "label": "Too high"},
]


def _years(td: TrendData) -> list[tuple[str, str]]:
    """(start, end) per calendar year of history, newest first, clipped to
    the logged span so a first partial year stays compact."""
    out = []
    for y in range(int(td.last_day[:4]), int(td.first_day[:4]) - 1, -1):
        out.append((max(f"{y}-01-01", td.first_day),
                    min(f"{y}-12-31", td.last_day)))
    return out


def _cell(years: list[tuple[str, str]]) -> int:
    weeks = max(_weeks(s, e) for s, e in years)
    return max(MIN_CELL, min(MAX_CELL, TARGET_WIDTH // weeks))


def _weeks(start: str, end: str) -> int:
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    return ((e - s).days + s.weekday()) // 7 + 1


class Calendar:
    def __init__(self, td: TrendData, rs) -> None:
        self.td, self.rs = td, rs
        self.metric = "grade"
        self.chart: ui.echart | None = None

    def keys(self) -> list[str]:
        """Grade plus every nutrient with an enabled goal (a nutrient with
        no goal has no band to colour by)."""
        return ["grade"] + [n.key for n in DISPLAY_NUTRIENTS
                            if (g := self.td.goals.get(n.key)) and g["enabled"]]

    def render(self) -> None:
        with theme.card(pad=16, cls="w-full"):
            with ui.row().classes("w-full items-baseline justify-between"):
                ui.label("Every day at a glance").classes("ph-display text-xl")
                ui.label("faded days are outside the selected range · "
                         "click a day to open it").classes("ph-muted text-xs")
            self._chips()
            self._build()

    @ui.refreshable_method
    def _chips(self) -> None:
        with ui.row().classes("gap-2 w-full").style("margin:6px 0 2px"):
            for k in self.keys():
                m = METRICS[k]
                on = k == self.metric
                with ui.button(color=None,
                               on_click=lambda k=k: self._pick(k)).props(
                        "unelevated no-caps dense").style(
                        "border-radius:12px;padding:3px 10px;"
                        f"background:{theme.PRIMARY_SOFT if on else theme.SURFACE};"
                        f"border:1px solid {theme.PRIMARY if on else theme.LINE};"
                        f"color:{theme.INK if on else theme.MUTED};"
                        f'{"font-weight:600;" if on else ""}'):
                    ui.label(m.label).classes("text-xs")

    def _pick(self, key: str) -> None:
        self.metric = key
        self._chips.refresh()
        self._build.refresh()

    @ui.refreshable_method
    def _build(self) -> None:
        years = _years(self.td)
        cell = _cell(years)
        width = max(_weeks(s, e) for s, e in years) * cell + 60
        height = TOP + len(years) * (7 * cell + BLOCK_GAP)
        with ui.row().classes("w-full gap-6 items-start"):
            # A full year is ~53 weeks wide: on a narrow screen scroll
            # inside the card rather than squashing the squares or the page.
            with ui.element("div").style(
                    f"overflow-x:auto;max-width:100%;flex:0 1 {width}px"
                    ) as scroller:
                self.chart = ui.echart(self._options(years, cell),
                                       on_point_click=self._open).style(
                    f"width:{width}px;height:{height}px")
            # Start scrolled to the newest weeks (the right-hand end), once
            # the chart has its width.
            ui.run_javascript(
                "setTimeout(() => {"
                f" const s = getHtmlElement({scroller.id});"
                " if (s) s.scrollLeft = s.scrollWidth; }, 250);")
            if width > 330:      # wider than a phone's card: it scrolls there
                ui.label("Newest weeks shown · swipe right for earlier ones"
                         ).classes("ph-muted text-xs lt-sm w-full").style(
                    "margin-top:-14px")
            with ui.column().classes("gap-2").style(
                    "flex:1 1 220px;min-width:220px;max-width:340px;"
                    "padding-top:18px"):
                self._breakdown()

    def _pieces(self) -> list[dict]:
        if self.metric == "grade":
            return GRADE_PIECES
        g = self.td.goals[self.metric]
        if g["healthy_low"] <= 0 and g["unhealthy_low"] <= 0:
            # A stay-under nutrient (sugar, salt...) can't be "too low".
            return [p for p in BAND_PIECES
                    if p["value"] not in (_BAND_CODE["low"], _BAND_CODE["low_bad"])]
        return BAND_PIECES

    def _value(self, d: str) -> float | None:
        """The number the colour scale reads for one day (grade, or the
        band code in nutrient mode)."""
        if self.metric == "grade":
            return self.td.grades.get(d)
        b = stats.band(self.td.value(self.metric, d),
                       self.td.goal_on(self.metric, d))
        return None if b is None else _BAND_CODE[b]

    @staticmethod
    def _matches(p: dict, v: float) -> bool:
        if "value" in p:
            return v == p["value"]
        return v >= p.get("gte", float("-inf")) and v < p.get("lt", float("inf"))

    @ui.refreshable_method
    def _breakdown(self) -> None:
        """How the selected range's days split across the colours — the
        calendar's numbers in readable form, best first."""
        vals = [v for d in self.td.logged_days(self.rs.start, self.rs.end)
                if (v := self._value(d)) is not None]
        ui.label(f"Selected range · {len(vals)} days").classes(
            "text-xs ph-muted").style("font-weight:600")
        if not vals:
            ui.label("Nothing logged in this range").classes("text-xs ph-muted")
            return
        pieces = self._pieces()
        order = pieces if self.metric == "grade" else sorted(
            pieces, key=lambda p: -p["value"])
        for p in order:
            n = sum(self._matches(p, v) for v in vals)
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                ui.element("span").style(
                    f"flex:none;width:12px;height:12px;border-radius:3px;"
                    f"background:{p['color']}")
                ui.label(p["label"]).classes("text-xs").style(
                    f"width:96px;color:{theme.INK}")
                with ui.element("div").style(
                        "flex:1;height:6px;border-radius:3px;"
                        f"background:{theme.rgba(theme.LINE, .7)}"):
                    ui.element("div").style(
                        f"height:6px;border-radius:3px;background:{p['color']};"
                        f"width:{n / len(vals) * 100:.1f}%")
                ui.label(str(n)).classes("ph-num text-xs").style(
                    f"width:24px;text-align:right;color:{theme.INK}")

    def _options(self, years: list[tuple[str, str]], cell: int) -> dict:
        calendars, series = [], []
        for i, (s, e) in enumerate(years):
            calendars.append({
                "range": [s, e], "orient": "horizontal",
                "top": TOP + i * (7 * cell + BLOCK_GAP) + 18, "left": 40,
                "cellSize": [cell, cell],
                "itemStyle": {"color": theme.rgba(theme.LINE, .55),
                              "borderColor": theme.SURFACE, "borderWidth": 2},
                "splitLine": {"show": False},
                "dayLabel": {"firstDay": 1, "nameMap": ["", "Mon", "", "Wed",
                                                        "", "Fri", ""],
                             "color": theme.MUTED, "fontSize": 10},
                "monthLabel": {"color": theme.MUTED, "fontSize": 10,
                               "align": "left"},
                "yearLabel": {"show": len(years) > 1, "position": "left",
                              "color": theme.MUTED, "fontSize": 12},
            })
            series.append({"type": "heatmap", "coordinateSystem": "calendar",
                           "calendarIndex": i,
                           "itemStyle": {"borderColor": theme.SURFACE,
                                         "borderWidth": 2, "borderRadius": 4},
                           "emphasis": {"itemStyle": {"borderColor": theme.INK,
                                                      "borderWidth": 1.5}},
                           "data": self._data(s, e)})
        return {
            "tooltip": {"trigger": "item", "confine": True,
                        "backgroundColor": theme.SURFACE,
                        "borderColor": theme.LINE,
                        "textStyle": {"color": theme.INK, "fontSize": 12},
                        ":formatter": "p => p.data && p.data.t"},
            # inverse: list best-first, matching the breakdown panel.
            # Not drawn: it only maps values to colours. The breakdown panel
            # is the legend.
            "visualMap": {"type": "piecewise", "orient": "horizontal",
                          "inverse": True, "show": False,
                          "top": 0, "left": 36, "itemWidth": 12,
                          "itemHeight": 12, "itemGap": 14,
                          "textStyle": {"color": theme.MUTED, "fontSize": 11},
                          "pieces": self._pieces()},
            "calendar": calendars,
            "series": series,
        }

    def _data(self, start: str, end: str) -> list[dict]:
        td, k = self.td, self.metric
        out = []
        for d in td.logged_days(start, end):
            in_range = self.rs.start <= d <= self.rs.end
            if k == "grade":
                v = td.grades.get(d)
                if v is None:
                    continue
                label = grade_band(v)[0]
                lines = [f"Grade <b>{v:.1f}</b> / 10 · {label}"]
                reasons = td.grade_reasons.get(d) or []
                if reasons:
                    lines.append("held back by " + ", ".join(reasons).lower())
                kcal = td.value("energy_kcal", d)
                lines.append(METRICS["energy_kcal"].fmt(kcal))
            else:
                v_raw = td.value(k, d)
                b = stats.band(v_raw, td.goal_on(k, d))
                if b is None:
                    continue
                v = _BAND_CODE[b]
                lines = [f"{METRICS[k].label} <b>{METRICS[k].fmt(v_raw)}</b>",
                         next(p["label"] for p in BAND_PIECES if p["value"] == v)]
            t = (f'<div style="font-weight:600;margin-bottom:2px">'
                 f"{_day_label(d)}</div>" + "<br>".join(lines))
            item = {"value": [d, round(v, 2)], "t": t}
            if not in_range:
                item["itemStyle"] = {"opacity": OUT_OF_RANGE_OPACITY}
            out.append(item)
        return out

    def _open(self, e) -> None:
        day = (e.data or {}).get("value", [None])[0]
        if day and self.td.logged(day):
            ui.navigate.to(f"/today/{day}")

    def on_range(self) -> None:
        """Re-dim for the new range in place (no rebuild)."""
        self._breakdown.refresh()
        if self.chart is None:
            return
        for s, (start, end) in zip(self.chart.options["series"], _years(self.td)):
            s["data"] = self._data(start, end)
        self.chart.update()
