"""Top-foods race: an animated bar chart of which foods brought in the most
of a nutrient, one frame per week (or per month once there's more than
half a year of history), either per period or as a running total. Always
covers all of history — it's a replay, not a view of the selected range.

Plays fully client-side through the ECharts timeline (play button and
scrubber); bars re-sort themselves as foods overtake each other. Food
photos sit in the axis labels; foods without one show their name only."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from ..db import NutritionDB, variation_label
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS
from ..ui import image_src
from .composition import _chip, _tooltip
from .data import TrendData

TOP_N = 10
MIN_FRAMES = 3
WEEKLY_UNTIL_DAYS = 183      # longer histories step by month
FRAME_MS = 1600
PHOTO = 26                   # px, the axis-label photo
NAME_CHARS = 24
NARROW = 560                 # px; below this the chart goes compact


def _week_start(d: str) -> str:
    x = date.fromisoformat(d)
    return (x - timedelta(days=x.weekday())).isoformat()


def _short(name: str) -> str:
    return name if len(name) <= NAME_CHARS else name[:NAME_CHARS - 1] + "…"


class Race:
    def __init__(self, td: TrendData, db: NutritionDB) -> None:
        self.td, self.db = td, db
        self.key = "energy_kcal"
        self.mode = "total"
        self.weekly = (date.fromisoformat(td.last_day) -
                       date.fromisoformat(td.first_day)).days < WEEKLY_UNTIL_DAYS
        self._entries: list[dict] | None = None

    # ------------------------------------------------------------ data

    def _period(self, day: str) -> str:
        return _week_start(day) if self.weekly else day[:7]

    def periods(self) -> list[str]:
        """Every week/month from the first logged day to yesterday, gaps
        included (a quiet week is still a frame)."""
        out, d = [], date.fromisoformat(self.td.first_day)
        end = date.fromisoformat(self.td.last_day)
        while d <= end:
            p = self._period(d.isoformat())
            if not out or out[-1] != p:
                out.append(p)
            d += timedelta(days=1)
        return out

    def entries(self) -> list[dict]:
        if self._entries is None:
            self._entries = self.db.expanded_entries(self.td.first_day,
                                                     self.td.last_day)
        return self._entries

    def frames(self) -> tuple[list[str], dict[str, dict], list[dict[str, float]]]:
        """(periods, foods by label, one {label: amount} per period)."""
        periods = self.periods()
        index = {p: i for i, p in enumerate(periods)}
        foods: dict[str, dict] = {}
        per = [defaultdict(float) for _ in periods]
        for x in self.entries():
            v = (x["per100"][self.key] or 0) * x["grams"] / 100.0
            i = index.get(self._period(x["day"]))
            if v <= 0 or i is None:
                continue
            label = variation_label(x["food"])
            foods.setdefault(label, x["food"])
            per[i][label] += v
        if self.mode == "total":
            run: dict[str, float] = defaultdict(float)
            out = []
            for f in per:
                for k, v in f.items():
                    run[k] += v
                out.append(dict(run))
            per = out
        return periods, foods, [dict(f) for f in per]

    def _frame_label(self, p: str) -> str:
        if self.weekly:
            d = date.fromisoformat(p)
            return f"Week of {d.day} {d:%b %Y}"
        d = date.fromisoformat(p + "-01")
        return f"{d:%B %Y}"

    # ------------------------------------------------------------- view

    def render(self) -> None:
        if len(self.periods()) < MIN_FRAMES:
            return      # too little history for a race to mean anything
        step = "week" if self.weekly else "month"
        with theme.card(pad=16, cls="w-full"):
            with ui.row().classes("w-full items-baseline justify-between"):
                ui.label("Top-foods race").classes("ph-display text-xl")
                ui.label(f"all of history, one {step} per frame · press play "
                         "or drag the timeline · click a bar to open the food"
                         ).classes("ph-muted text-xs")
            self._chips()
            self._chart()

    @ui.refreshable_method
    def _chips(self) -> None:
        step = "week" if self.weekly else "month"
        with ui.row().classes("gap-2 w-full items-center").style(
                "margin:6px 0 2px"):
            for mode, label in (("total", "Running total"),
                                ("period", f"Each {step} on its own")):
                _chip(label, mode == self.mode,
                      lambda m=mode: self._set(mode=m))
            ui.element("span").style(
                f"width:1px;height:18px;background:{theme.LINE};margin:0 4px")
            for n in DISPLAY_NUTRIENTS:
                _chip(n.label, n.key == self.key,
                      lambda k=n.key: self._set(key=k), n.color)

    def _set(self, mode: str | None = None, key: str | None = None) -> None:
        self.mode = mode or self.mode
        self.key = key or self.key
        self._chips.refresh()
        self._chart.refresh()

    @ui.refreshable_method
    def _chart(self) -> None:
        periods, foods, frames = self.frames()
        if not any(frames):
            ui.label("Nothing to race for this nutrient yet").classes(
                "ph-muted text-sm").style("padding:40px 0")
            return
        # Only foods that ever make a frame's top N get a category; the rest
        # would never be drawn anyway.
        shown: list[str] = []
        for f in frames:
            for name in sorted(f, key=f.get, reverse=True)[:TOP_N]:
                if name not in shown:
                    shown.append(name)
        n = BY_KEY[self.key]
        digits = 1 if n.unit not in ("kcal", "mg", "µg") and max(
            max(f.values(), default=0) for f in frames) < 100 else 0

        photos = {name: src for name in shown
                  if (src := image_src(foods[name].get("image_path")))}
        rich_key = {name: f"p{i}" for i, name in enumerate(shown)
                    if name in photos}
        rich = {"n": {"color": theme.INK, "fontSize": 11, "padding": [0, 0, 0, 6]}}
        for name, k in rich_key.items():
            rich[k] = {"height": PHOTO, "width": PHOTO,
                       "borderRadius": 6,
                       "backgroundColor": {"image": photos[name]}}
        labels = json.dumps({name: [rich_key.get(name), _short(name)]
                             for name in shown})
        bar_color = n.color
        step_note = ("so far" if self.mode == "total" else
                     ("that week" if self.weekly else "that month"))

        def data(f: dict[str, float]) -> list[dict]:
            return [{"value": round(f.get(name, 0), digits),
                     "fid": foods[name]["id"]} for name in shown]

        options = []
        # The last week/month usually isn't over yet.
        last_open = (self._period((date.fromisoformat(self.td.last_day)
                                   + timedelta(days=1)).isoformat())
                     == periods[-1])
        for i, (p, f) in enumerate(zip(periods, frames)):
            total = sum(f.values())
            note = step_note
            if self.mode == "period" and last_open and i == len(periods) - 1:
                note += " so far"
            options.append({
                "series": [{"data": data(f)}],
                # Text only: position and font live in the base option
                # (and its phone-width media override).
                "title": {"text": self._frame_label(p),
                          "subtext": (f"{total:,.{digits}f} {n.unit} of "
                                      f"{n.label.lower()} {note}")},
            })

        fmt = (f"v => v.toLocaleString(undefined, {{maximumFractionDigits: "
               f"{digits}}}) + ' {n.unit}'")
        height = 72 + TOP_N * 40 + 110
        self.chart = ui.echart({
            "baseOption": {
                "animationDuration": 0,
                "animationDurationUpdate": FRAME_MS - 200,
                "animationEasing": "linear",
                "animationEasingUpdate": "linear",
                "timeline": {
                    "axisType": "category", "autoPlay": False, "loop": False,
                    "playInterval": FRAME_MS, "bottom": 4, "left": 24,
                    "right": 24, "symbol": "circle", "symbolSize": 8,
                    "data": [self._frame_label(p) for p in periods],
                    "currentIndex": len(periods) - 1,
                    "label": {"color": theme.MUTED, "fontSize": 10,
                              ":formatter": "(v, i) => ''"},
                    "lineStyle": {"color": theme.LINE},
                    "itemStyle": {"color": theme.LINE},
                    "checkpointStyle": {"color": bar_color,
                                        "borderColor": theme.SURFACE,
                                        "borderWidth": 2, "symbolSize": 12,
                                        "animationDuration": FRAME_MS - 200},
                    "controlStyle": {"color": theme.MUTED,
                                     "borderColor": theme.MUTED,
                                     "itemSize": 20},
                    "progress": {"lineStyle": {"color": bar_color},
                                 "itemStyle": {"color": bar_color}},
                    "emphasis": {"label": {"show": False},
                                 "itemStyle": {"color": bar_color},
                                 "controlStyle": {"color": theme.INK,
                                                  "borderColor": theme.INK}},
                },
                # The frame's big label, in its own strip between the value
                # axis and the timeline (beside the bars it would collide
                # whenever the bottom ones run long). A title rather than
                # graphic text: its fields merge per frame instead of
                # replacing the whole style.
                "title": {"right": 24, "bottom": 62, "itemGap": 2,
                          "textStyle": {"fontSize": 24, "fontWeight": 700,
                                        "color": theme.rgba(theme.MUTED, .55)},
                          "subtextStyle": {"fontSize": 12,
                                           "color": theme.MUTED}},
                "tooltip": _tooltip(trigger="item", **{
                    ":formatter": f"p => '<b>' + p.name + '</b><br>' + "
                                  f"({fmt})(p.value)"}),
                "grid": {"left": 8, "right": 90, "top": 8, "bottom": 128,
                         "containLabel": True},
                "xAxis": {"type": "value", "max": "dataMax",
                          "splitLine": {"lineStyle": {"color": theme.LINE}},
                          "axisLabel": {"color": theme.MUTED, "fontSize": 10,
                                        # dataMax's own tick would crowd
                                        # the last round one
                                        "showMaxLabel": False}},
                "yAxis": {"type": "category", "inverse": True,
                          "max": TOP_N - 1, "data": shown,
                          "animationDuration": 300,
                          "animationDurationUpdate": 300,
                          "axisLine": {"show": False},
                          "axisTick": {"show": False},
                          # On a phone a food with a photo shows only the
                          # photo, so the bars keep most of the width.
                          "axisLabel": {"rich": rich, ":formatter": f"""v => {{
                              const L = {labels}[v];
                              if (!L) return v;
                              const narrow = window.innerWidth < {NARROW};
                              if (L[0] && narrow) return '{{' + L[0] + '|}}';
                              const name = narrow && L[1].length > 12
                                  ? L[1].slice(0, 11) + '…' : L[1];
                              return (L[0] ? '{{' + L[0] + '|}}' : '')
                                     + '{{n|' + name + '}}';
                          }}"""}},
                "series": [{
                    "type": "bar", "realtimeSort": True,
                    "barMaxWidth": 26, "color": bar_color,
                    "itemStyle": {"borderRadius": [0, 4, 4, 0]},
                    "label": {"show": True, "position": "right",
                              "valueAnimation": True, "color": theme.INK,
                              "fontSize": 11, ":formatter": f"p => ({fmt})(p.value)"},
                    "emphasis": {"itemStyle": {"color": theme.rgba(bar_color, .8)}},
                }],
            },
            "options": options,
            "media": [{"query": {"maxWidth": NARROW - 40}, "option": {
                "grid": {"right": 74},
                "title": {"textStyle": {"fontSize": 17},
                          "subtextStyle": {"fontSize": 10}}}}],
        }, on_point_click=self._open).classes("w-full").style(
            f"height:{height}px")
        self._preload(list(photos.values()))

    def _preload(self, urls: list[str]) -> None:
        """ECharts draws a label's background image only if it has loaded
        by then and doesn't repaint when it arrives later; load the photos
        in the browser and nudge a redraw once they're all in."""
        if not urls:
            return
        ui.run_javascript(f"""
            const urls = {json.dumps(urls)};
            Promise.all(urls.map(u => new Promise(r => {{
                const i = new Image(); i.onload = i.onerror = r; i.src = u;
            }}))).then(() => {{
                const el = getElement({self.chart.id});
                if (el && el.chart) el.chart.resize({{animation: {{duration: 0}}}});
            }});
        """)

    def _open(self, e) -> None:
        fid = (e.data or {}).get("fid")
        if fid:
            ui.navigate.to(f"/food/{fid}")
