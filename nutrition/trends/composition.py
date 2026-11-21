"""Composition: what the selected range was made of.

- Calorie sources: the share of macro calories from protein, carbs and fat
  (4 / 4 / 9 kcal per gram), 7-day smoothed, as a 100% stacked area.
- Value: cost per day, per 1,000 kcal or per 100 g protein. Food with no
  price is estimated at your average price per kcal (see TrendData) and
  drawn as its own lighter part of each bar, so a missing price never
  reads as free and the guess stays visible.
- Food flow: a Sankey from foods (through the meals they were part of) into
  a nutrient — calories split into the macros they came from."""
from __future__ import annotations

import json
from collections import defaultdict

from nicegui import ui

from nutrition.core import theme

from ..db import NutritionDB, variation_label
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, MACRO_KCAL_PER_G
from ..ui import fmt_price
from . import charts, stats
from .data import TrendData
from .explorer import ROLLING_DAYS, _day_label

MACROS = ["protein_g", "carbs_g", "fat_g"]
TOP_FOODS = 20
TOP_MEALS = 8
FLOW_MIN_WIDTH = 680      # px
OTHER_KCAL = "Other kcal"

VALUE_MODES = {
    "day": ("€ per day", "cost per day"),
    "kcal": ("€ per 1,000 kcal", "per 1,000 kcal"),
    "protein": ("€ per 100 g protein", "per 100 g protein"),
}


def _chip(label: str, on: bool, click, color: str | None = None) -> None:
    with ui.button(color=None, on_click=click).props(
            "unelevated no-caps dense").style(
            "border-radius:12px;padding:3px 10px;"
            f"background:{theme.PRIMARY_SOFT if on else theme.SURFACE};"
            f"border:1px solid {theme.PRIMARY if on else theme.LINE};"
            f"color:{theme.INK if on else theme.MUTED};"
            f'{"font-weight:600;" if on else ""}'):
        if color:
            ui.element("span").style(
                f"width:8px;height:8px;border-radius:50%;background:{color};"
                "margin-right:6px;display:inline-block")
        ui.label(label).classes("text-xs")


def _tooltip(**extra) -> dict:
    return {"confine": True, "backgroundColor": theme.SURFACE,
            "borderColor": theme.LINE,
            "textStyle": {"color": theme.INK, "fontSize": 12}, **extra}


class Composition:
    def __init__(self, td: TrendData, rs, db: NutritionDB) -> None:
        self._animate = True
        self.td, self.rs, self.db = td, rs, db
        self.value_mode = "day"
        self.flow_key = "energy_kcal"
        self._expanded: dict[tuple[str, str], list[dict]] = {}

    def render(self) -> None:
        with ui.element("div").classes("ph-grid w-full").style(
                "grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr))"):
            with theme.card(pad=16, cls="w-full"):
                ui.label("Where your calories come from").classes(
                    "ph-display text-xl")
                self._macros()
            with theme.card(pad=16, cls="w-full"):
                ui.label("What it costs").classes("ph-display text-xl")
                self._value_chips()
                self._value()
        with theme.card(pad=16, cls="w-full"):
            with ui.row().classes("w-full items-baseline justify-between"):
                ui.label("Food flow").classes("ph-display text-xl")
                ui.label("totals over the selected range · click a food to "
                         "open it").classes("ph-muted text-xs")
            self._flow_chips()
            self._flow()

    def on_range(self) -> None:
        # Redraw for a new range without replaying each chart's grow-in
        # animation (which would flash on every slider drag).
        self._animate = False
        self._macros.refresh()
        self._value.refresh()
        self._flow.refresh()
        self._animate = True

    # ------------------------------------------------------ macro share

    @ui.refreshable_method
    def _macros(self) -> None:
        td, rs = self.td, self.rs
        all_days = td.all_days()
        i0 = all_days.index(rs.start)
        days = all_days[i0:i0 + rs.length]
        # Smooth over all history first so the window's first days still
        # get a full 7-day average.
        kcal = {k: stats.rolling_mean(
            [None if (v := td.value(k, d)) is None else v * MACRO_KCAL_PER_G[k]
             for d in all_days], ROLLING_DAYS)[i0:i0 + rs.length]
            for k in MACROS}

        # Range-level split as plain text, from the raw (unsmoothed) totals.
        tot = {k: sum((td.value(k, d) or 0) * MACRO_KCAL_PER_G[k]
                      for d in days) for k in MACROS}
        grand = sum(tot.values())
        if not grand:
            ui.label("Nothing logged in this range").classes("ph-muted text-sm")
            return
        with ui.row().classes("items-baseline gap-x-4 gap-y-1").style(
                "margin:2px 0 4px"):
            ui.label("range average").classes("text-xs ph-muted")
            for k in MACROS:
                with ui.row().classes("items-center gap-1 no-wrap"):
                    ui.element("span").style(
                        f"width:8px;height:8px;border-radius:50%;"
                        f"background:{BY_KEY[k].color}")
                    ui.label(f"{BY_KEY[k].label} {tot[k] / grand * 100:.0f}%"
                             ).classes("ph-num text-sm").style(
                        f"color:{theme.INK}")

        series = []
        for k in MACROS:
            data = []
            for i in range(len(days)):
                parts = [kcal[m][i] for m in MACROS]
                if any(p is None for p in parts) or not sum(parts):
                    data.append(None)
                    continue
                share = kcal[k][i] / sum(parts) * 100
                data.append({"value": round(share, 1),
                             "t": f"{share:.0f}% · {kcal[k][i]:,.0f} kcal"})
            series.append({"name": BY_KEY[k].label, "type": "line",
                           "stack": "macro", "smooth": .3, "showSymbol": False,
                           "connectNulls": False, "color": BY_KEY[k].color,
                           "lineStyle": {"width": 1.5,
                                         "color": theme.SURFACE},
                           "areaStyle": {"opacity": .85}, "data": data})
        series.append(charts.week_shade_series(days))
        labels = json.dumps([_day_label(d) for d in days])
        ui.echart({
            "animation": self._animate,
            "tooltip": _tooltip(trigger="axis", **{":formatter": f"""ps => {{
                const L = {labels};
                let h = '<div style="font-weight:600;margin-bottom:2px">'
                        + L[ps[0].dataIndex] + '</div>';
                let any = false;
                for (const p of ps) {{
                    if (!p.data || p.data.t === undefined) continue;
                    any = true;
                    h += '<div>' + p.marker + p.seriesName + ': <b>'
                         + p.data.t + '</b></div>';
                }}
                if (!any) h += '<div style="color:{theme.MUTED}">Not enough '
                               + 'days logged around here</div>';
                return h + '<div style="color:{theme.MUTED};font-size:11px;'
                         + 'margin-top:3px">{ROLLING_DAYS}-day averages</div>';
            }}"""}),
            "grid": charts.grid(top=10, bottom=24),
            "xAxis": {**charts.day_axis(days), "boundaryGap": False},
            "yAxis": [charts.value_axis(min=0, max=100, interval=25,
                                        axisLabel={"fontSize": 10,
                                                   "color": theme.MUTED,
                                                   "formatter": "{value}%"}),
                      charts.HIDDEN_Y_AXIS],
            "series": series,
        }).classes("w-full").style("height:280px")

    # ------------------------------------------------------------- value

    @ui.refreshable_method
    def _value_chips(self) -> None:
        with ui.row().classes("gap-2").style("margin:4px 0"):
            for mode, (label, _) in VALUE_MODES.items():
                _chip(label, mode == self.value_mode,
                      lambda m=mode: self._set_value_mode(m))

    def _set_value_mode(self, mode: str) -> None:
        self.value_mode = mode
        self._value_chips.refresh()
        self._value.refresh()

    def _ratio(self, days: list[str],
               costs: dict[str, float] | None = None) -> float | None:
        """The selected value mode over ``days`` as a ratio of sums (so a
        day with lots of food weighs more than a sparse one), from
        ``costs`` (default: known + estimated)."""
        td = self.td
        costs = td.cost if costs is None else costs
        cost = sum(costs.get(d, 0) for d in days)
        if not cost:
            return None
        if self.value_mode == "day":
            n = sum(1 for d in days if td.cost.get(d))
            return cost / n if n else None
        if self.value_mode == "kcal":
            base = sum(td.value("energy_kcal", d) or 0 for d in days)
            return cost / base * 1000 if base else None
        base = sum(td.value("protein_g", d) or 0 for d in days)
        return cost / base * 100 if base else None

    @ui.refreshable_method
    def _value(self) -> None:
        td, rs = self.td, self.rs
        all_days = td.all_days()
        i0 = all_days.index(rs.start)
        days = all_days[i0:i0 + rs.length]
        total = sum(td.cost.get(d, 0) for d in days)
        est = sum(td.cost_est.get(d, 0) for d in days)
        unpriced = set().union(*(td.unpriced_foods.get(d, set())
                                 for d in days))
        if total <= 0:
            with ui.column().classes("items-center w-full gap-1").style(
                    "padding:60px 0"):
                ui.icon("payments").classes("text-4xl").style(
                    f"color:{theme.LINE}")
                ui.label("No priced foods logged yet").classes(
                    "ph-muted text-sm")
            return
        daily = [self._ratio([d]) for d in all_days]
        roll = stats.rolling_mean(daily, ROLLING_DAYS)[i0:i0 + rs.length]
        daily = daily[i0:i0 + rs.length]
        known = [self._ratio([d], td.cost_known) for d in days]
        avg = self._ratio(days)
        label, unit_note = VALUE_MODES[self.value_mode]
        with ui.row().classes("items-baseline gap-x-4 gap-y-1").style(
                "margin:2px 0 4px"):
            ui.label(f"{fmt_price(total)} spent").classes(
                "ph-num text-sm").style(f"color:{theme.INK}")
            if est >= .005:
                ui.label(f"of which ~{fmt_price(est)} estimated").classes(
                    "ph-num text-sm ph-muted")
            if avg is not None:
                ui.label(f"avg {fmt_price(avg)} {unit_note}").classes(
                    "ph-num text-sm").style(f"color:{theme.INK}")

        def part(v, of):
            return None if v is None else {"value": round(v, 2),
                                           "t": fmt_price(v),
                                           "of": fmt_price(of)}
        # Split each day's bar into its priced and estimated parts.
        priced, guessed = [], []
        for v, k in zip(daily, known):
            if v is None:
                priced.append(None)
                guessed.append(None)
                continue
            k = min(k or 0, v)
            priced.append(part(k, v) if k >= .005 else None)
            guessed.append(part(v - k, v) if v - k >= .005 else None)
        labels = json.dumps([_day_label(d) for d in days])
        est_name, known_name = "Estimated (no price)", "Priced foods"
        avg_name = f"{ROLLING_DAYS}-day average"
        ui.echart({
            "animation": self._animate,
            "tooltip": _tooltip(trigger="axis", **{":formatter": f"""ps => {{
                const L = {labels};
                let h = '<div style="font-weight:600;margin-bottom:2px">'
                        + L[ps[0].dataIndex] + '</div>';
                let total = null, parts = 0;
                for (const p of ps) {{
                    if (!p.data || p.data.t === undefined) continue;
                    if (p.seriesName !== '{avg_name}') {{
                        total = p.data.of; parts += 1;
                    }}
                    h += '<div>' + p.marker + p.seriesName + ': <b>'
                         + p.data.t + '</b></div>';
                }}
                if (parts > 1) h += '<div style="margin-top:2px">Total: <b>'
                                    + total + '</b></div>';
                return h;
            }}"""}),
            "legend": {"bottom": 0, "icon": "roundRect", "itemWidth": 12,
                       "itemHeight": 6,
                       "textStyle": {"color": theme.MUTED, "fontSize": 11},
                       "data": [known_name, est_name, avg_name]},
            "grid": charts.grid(top=10, bottom=40),
            "xAxis": charts.day_axis(days),
            "yAxis": charts.value_axis(min=0, axisLabel={
                "fontSize": 10, "color": theme.MUTED, "formatter": "€{value}"}),
            "series": [
                {"name": known_name, "type": "bar", "stack": "cost",
                 "barMaxWidth": 14, "color": theme.rgba(theme.GOOD, .45),
                 "data": priced},
                # Lighter and striped: the guessed part must never read as
                # just as certain as the priced part.
                {"name": est_name, "type": "bar", "stack": "cost",
                 "barMaxWidth": 14, "color": theme.rgba(theme.GOOD, .16),
                 "itemStyle": {"borderRadius": [4, 4, 0, 0],
                               "decal": {"symbol": "rect", "rotation": .785,
                                         "dashArrayX": [1, 0],
                                         "dashArrayY": [2, 3],
                                         "color": theme.rgba(theme.GOOD, .4)}},
                 "data": guessed},
                {"name": avg_name, "type": "line",
                 "smooth": .3, "showSymbol": False, "connectNulls": False,
                 "color": theme.GOOD, "lineStyle": {"width": 2.5},
                 "data": [part(v, v) for v in roll]},
            ],
        }).classes("w-full").style("height:270px")
        if unpriced and td.price_per_kcal:
            n = len(unpriced)
            many = n != 1
            ui.label(
                f"{n} food{'s' if many else ''} in this range "
                f"{'have' if many else 'has'} no price, so "
                f"{'they are' if many else 'it is'} estimated at your "
                f"average {fmt_price(td.price_per_kcal * 1000)} per 1,000 kcal "
                "(from all your priced food so far). The foods themselves "
                "still show no price.").classes("ph-muted text-xs").style(
                "margin-top:4px")

    # -------------------------------------------------------- food flow

    @ui.refreshable_method
    def _flow_chips(self) -> None:
        with ui.row().classes("gap-2 w-full").style("margin:6px 0 2px"):
            for n in DISPLAY_NUTRIENTS:
                _chip(n.label, n.key == self.flow_key,
                      lambda k=n.key: self._set_flow(k), n.color)

    def _set_flow(self, key: str) -> None:
        self.flow_key = key
        self._flow_chips.refresh()
        self._flow.refresh()

    def _entries(self) -> list[dict]:
        k = (self.rs.start, self.rs.end)
        if k not in self._expanded:
            self._expanded[k] = self.db.expanded_entries(*k)
        return self._expanded[k]

    def _sinks(self, x: dict) -> dict[str, float]:
        """How much of the selected nutrient one expanded entry carries,
        split across the right-hand nodes."""
        k, p, g = self.flow_key, x["per100"], x["grams"] / 100.0
        if k != "energy_kcal":
            return {BY_KEY[k].label: (p[k] or 0) * g}
        total = (p["energy_kcal"] or 0) * g
        parts = {BY_KEY[m].label: (p[m] or 0) * MACRO_KCAL_PER_G[m] * g
                 for m in MACROS}
        s = sum(parts.values())
        if s > total > 0:
            # Label rounding can make the macros add up to a bit more
            # than the stated calories; scale them to fit.
            parts = {n: v * total / s for n, v in parts.items()}
        elif total > s:
            parts[OTHER_KCAL] = total - s     # alcohol, fibre, polyols…
        return parts

    @ui.refreshable_method
    def _flow(self) -> None:
        flows: dict[tuple, float] = defaultdict(float)  # (food, meal, sink)
        food_ids: dict[str, int] = {}
        for x in self._entries():
            fl = variation_label(x["food"])
            food_ids[fl] = x["food"]["id"]
            ml = variation_label(x["meal"]) if x["meal"] else None
            for sink, v in self._sinks(x).items():
                if v > 0:
                    flows[(fl, ml, sink)] += v
        total = sum(flows.values())
        if total <= 0:
            ui.label("Nothing to show for this nutrient in this range").classes(
                "ph-muted text-sm").style("padding:40px 0")
            return

        def top(index: int, n: int, other: str) -> dict[str, str]:
            sums: dict[str, float] = defaultdict(float)
            for key, v in flows.items():
                if key[index] is not None:
                    sums[key[index]] += v
            keep = sorted(sums, key=sums.get, reverse=True)[:n]
            return {name: (name if name in keep else other) for name in sums}

        food_map = top(0, TOP_FOODS, "Other foods")
        meal_map = top(1, TOP_MEALS, "Other meals")
        # A meal and a food can share a name; keep node names unique.
        meal_map = {m: (f"{v} (meal)" if v in food_map.values() else v)
                    for m, v in meal_map.items()}

        links: dict[tuple[str, str], float] = defaultdict(float)
        for (fl, ml, sink), v in flows.items():
            f = food_map[fl]
            if ml is None:
                links[(f, sink)] += v
            else:
                m = meal_map[ml]
                links[(f, m)] += v
                links[(m, sink)] += v

        sink_color = {BY_KEY[m].label: BY_KEY[m].color for m in MACROS}
        sink_color[OTHER_KCAL] = theme.MUTED
        sink_color.setdefault(BY_KEY[self.flow_key].label,
                              BY_KEY[self.flow_key].color)
        names = set()
        for a, b in links:
            names.update((a, b))
        meals = set(meal_map.values())
        rev_food = {food_map[k]: food_ids[k] for k in food_map
                    if food_map[k] == k}

        def node(name: str) -> dict:
            color = sink_color.get(name) or (
                theme.ACCENT if name in meals else theme.PRIMARY)
            d = {"name": name, "itemStyle": {"color": color,
                                             "borderColor": color}}
            if name in rev_food:
                d["fid"] = rev_food[name]
            return d

        n_left = len(set(food_map.values()))
        unit = BY_KEY[self.flow_key].unit
        digits = 1 if total / max(1, self.rs.length) < 100 else 0
        # Three labelled columns need room: on a phone, scroll sideways
        # inside the card rather than letting the labels collide.
        with ui.element("div").style("overflow-x:auto;width:100%"):
            ui.echart({
                "animation": self._animate,
                "tooltip": _tooltip(trigger="item", **{":formatter": f"""p => {{
                    const T = {total};
                    const f = v => v.toLocaleString(undefined, {{
                        maximumFractionDigits: {digits}}}) + ' {unit}';
                    const pct = v => (v / T * 100).toFixed(1) + '%';
                    if (p.dataType === 'edge')
                        return p.data.source + ' → ' + p.data.target
                               + '<br><b>' + f(p.value) + '</b> (' + pct(p.value) + ')';
                    return '<b>' + p.name + '</b><br>' + f(p.value)
                           + ' (' + pct(p.value) + ')';
                }}"""}),
                "series": [{
                    "type": "sankey", "left": 8, "right": 150, "top": 10,
                    "bottom": 10, "nodeGap": 10, "nodeWidth": 12,
                    "draggable": False, "layoutIterations": 64,
                    "emphasis": {"focus": "adjacency"},
                    # a long food name is cut, not drawn across the links
                    "label": {"color": theme.INK, "fontSize": 11,
                              "width": 140, "overflow": "truncate"},
                    "lineStyle": {"color": "source", "opacity": .25,
                                  "curveness": .5},
                    "data": [node(n) for n in sorted(names)],
                    "links": [{"source": a, "target": b, "value": round(v, 2)}
                              for (a, b), v in links.items()],
                }],
            }, on_point_click=self._open_food).classes("w-full").style(
                f"min-width:{FLOW_MIN_WIDTH}px;height:{max(360, n_left * 30)}px")
        ui.label("Swipe sideways to follow the flow to meals and nutrients"
                 ).classes("ph-muted text-xs lt-sm").style("margin-top:4px")

    def _open_food(self, e) -> None:
        fid = (e.data or {}).get("fid")
        if fid:
            ui.navigate.to(f"/food/{fid}")
