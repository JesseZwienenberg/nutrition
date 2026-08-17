"""Insights: every nutrient against its thresholds, plus a per-nutrient
breakdown of which products/meals it came from."""
from __future__ import annotations

from datetime import date, datetime

from nicegui import ui

from core import theme

from ..db import NutritionDB, today_iso
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS
from ..ui import pie_slice_label, portion_inputs, threshold_bar

# Validated categorical palette (see the dataviz skill) — fixed order, never
# cycled. A 7th+ contributor folds into "Other" (muted) rather than reusing
# or generating a new hue.
_PIE_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
_OTHER_COLOR = "#898781"
_MAX_SLICES = 6


def _nice_date(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d:%A} {d.day} {d:%b}"


def _valid_day(day: str | None) -> str:
    if day:
        try:
            return date.fromisoformat(day).isoformat()
        except ValueError:
            pass
    return today_iso()


def _breakdown(db: NutritionDB, day: str, nutrient_key: str) -> list[dict]:
    """[{name, value, image_path}, ...] for entries that day, grouped by food
    and sorted descending, with everything past the top slots folded into
    "Other" (which carries no image)."""
    rows = db.entries_for_day(day)
    by_food: dict[int, dict] = {}
    for r in rows:
        val = r.get(nutrient_key) or 0
        if val <= 0:
            continue
        entry = by_food.setdefault(r["food_id"], {"name": r["name"], "value": 0.0,
                                                   "image_path": r["image_path"]})
        entry["value"] += val
    items = sorted(by_food.values(), key=lambda x: x["value"], reverse=True)
    if len(items) <= _MAX_SLICES:
        return items
    head, tail = items[:_MAX_SLICES], items[_MAX_SLICES:]
    head.append({"name": "Other", "value": sum(t["value"] for t in tail),
                 "image_path": ""})
    return head


def render(db: NutritionDB, day: str | None = None) -> None:
    day = _valid_day(day)
    totals = db.totals_for_day(day)
    goals = db.goals()

    # Each figure below is a snap point: scrolling past the midpoint of one
    # smoothly settles on the next, and back up settles on the previous.
    # "proximity" rather than "mandatory" — the page's header (title, Back
    # button) sits above the first snap point, and mandatory snapping would
    # yank the scroll straight back down to it, making the header unreachable.
    ui.add_head_html("""<style>
        html { scroll-snap-type: y proximity; }
        .insights-snap { scroll-snap-align: center; }
    </style>""")

    with theme.page_shell(_nice_date(day), subtitle="Insights", active="today"):
        ui.button("Back", icon="arrow_back", on_click=lambda: (
            ui.navigate.to(f"/today/{day}"))).props(
            "flat no-caps dense color=dark").style(
            "margin-bottom:6px;padding-left:0")

        with ui.column().classes("w-full gap-3 insights-snap"):
            ui.label("Nutrients vs. thresholds").classes("ph-display text-xl")
            with theme.card(pad=20, cls="w-full"):
                foods = db.foods()
                by_id = {f["id"]: f for f in foods}
                food_options = {f["id"]: f'{f["name"]}'
                                f'{" (meal)" if f["is_meal"] else ""}'
                               for f in foods}
                preview = {"food_id": None, "grams": 100.0}

                def preview_for(key: str) -> float | None:
                    food = by_id.get(preview["food_id"])
                    if not food:
                        return None
                    return totals[key] + food[key] * preview["grams"] / 100.0

                def draw_bars() -> None:
                    bars.clear()
                    with bars:
                        for n in DISPLAY_NUTRIENTS:
                            threshold_bar(n.key, totals[n.key], goals.get(n.key),
                                         preview_total=preview_for(n.key))

                def draw_amount() -> None:
                    amount_holder.clear()
                    food = by_id.get(preview["food_id"])
                    if not food:
                        return
                    with amount_holder:
                        def on_grams(v: float) -> None:
                            preview["grams"] = v
                            draw_bars()
                        portion_inputs(food["serving_grams"], preview["grams"],
                                       on_grams)

                def on_pick(e) -> None:
                    preview["food_id"] = e.value
                    food = by_id.get(e.value)
                    preview["grams"] = float(food["serving_grams"] or 100) \
                        if food else 100.0
                    draw_amount()
                    draw_bars()

                with ui.row().classes("items-end gap-2 w-full").style(
                        "flex-wrap:wrap;margin-bottom:14px"):
                    picker = ui.select(
                        food_options, label="Preview adding a food",
                        with_input=True, clearable=True).props(
                        "outlined dense").classes("grow").style(
                        "min-width:200px")
                    picker.on_value_change(on_pick)
                    amount_holder = ui.row().classes("items-end gap-2")

                bars = ui.column().classes("w-full gap-4")
                draw_bars()

        with ui.column().classes("w-full gap-3 insights-snap").style(
                "margin-top:22px"):
            ui.label("Where it came from").classes("ph-display text-xl")
            with theme.card(pad=20, cls="w-full"):
                state = {"nutrient": "energy_kcal"}
                with ui.row().classes("w-full gap-6 items-start").style(
                        "flex-wrap:wrap"):
                    nutrient_list = ui.column().classes("gap-1").style(
                        "flex:0 0 170px;min-width:150px")
                    chart_holder = ui.column().classes("items-center").style(
                        "flex:1 1 600px;min-width:380px")

                def select_nutrient(key: str) -> None:
                    state["nutrient"] = key
                    draw_list()
                    draw_chart()

                def draw_list() -> None:
                    nutrient_list.clear()
                    with nutrient_list:
                        for n in DISPLAY_NUTRIENTS:
                            active = n.key == state["nutrient"]
                            with ui.row().classes(
                                    "items-center gap-2 w-full no-wrap").style(
                                    "cursor:pointer;padding:7px 10px;"
                                    "border-radius:10px;"
                                    f"background:{theme.PRIMARY_SOFT if active else 'transparent'}"
                                    ).on("click", lambda k=n.key: select_nutrient(k)):
                                ui.element("div").style(
                                    f"width:8px;height:8px;border-radius:50%;"
                                    f"background:{n.color};flex:0 0 auto")
                                ui.label(n.label).classes(
                                    f'text-sm{" font-medium" if active else ""}'
                                    ).style(
                                    f"color:{theme.PRIMARY if active else theme.INK}")

                def draw_chart() -> None:
                    chart_holder.clear()
                    n = BY_KEY[state["nutrient"]]
                    data = _breakdown(db, day, n.key)
                    with chart_holder:
                        if not data:
                            with ui.column().classes(
                                    "items-center w-full gap-2").style(
                                    "padding:60px 0"):
                                ui.icon("pie_chart").classes("text-5xl").style(
                                    f"color:{theme.LINE}")
                                ui.label(f'Nothing logged with {n.label.lower()} '
                                         "today").classes("ph-muted text-sm")
                            return
                        colors = _PIE_COLORS[:max(0, len(data) - (
                            1 if data[-1]["name"] == "Other" else 0))]
                        if data[-1]["name"] == "Other":
                            colors = colors + [_OTHER_COLOR]
                        grand_total = sum(d["value"] for d in data) or 1.0
                        points = [{"name": d["name"], "value": round(d["value"], 1),
                                  "label": pie_slice_label(d["value"], grand_total,
                                                           d["image_path"])}
                                 for d in data]
                        ui.echart({
                            "tooltip": {"trigger": "item",
                                       "formatter": "{b}: " + "{c}" + f' {n.unit}'
                                                     " ({d}%)"},
                            "legend": {"orient": "vertical", "right": 8,
                                      "top": "middle", "type": "scroll",
                                      "textStyle": {"fontSize": 12}},
                            "color": colors,
                            "series": [{
                                "type": "pie", "radius": ["20%", "62%"],
                                "center": ["42%", "50%"],
                                "avoidLabelOverlap": True,
                                "itemStyle": {"borderColor": theme.SURFACE,
                                             "borderWidth": 2},
                                "labelLine": {"length": 10, "length2": 8},
                                "data": points,
                            }],
                        }).classes("w-full").style(
                            "height:750px;max-width:1200px")
                draw_list()
                draw_chart()
