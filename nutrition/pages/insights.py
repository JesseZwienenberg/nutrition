"""Insights: every nutrient against its thresholds, plus a per-nutrient
breakdown of which products/meals it came from."""
from __future__ import annotations

from datetime import date, datetime

from nicegui import ui

from nutrition.core import theme

from ..db import NutritionDB, display_name, today_iso
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, NUTRIENT_KEYS
from ..ui import (nutrient_breakdown, nutrient_pie_chart, portion_inputs,
                  threshold_bar)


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


def render(db: NutritionDB, day: str | None = None, *, planned: bool = False) -> None:
    day = _valid_day(day)
    totals = db.totals_for_day(day)
    goals = db.goals()
    if planned:
        planned_rows = [r for r in db.entries_for_day(day, include_planned=True)
                        if r["planned"]]
        totals = {k: totals[k] + sum(r[k] or 0 for r in planned_rows)
                  for k in NUTRIENT_KEYS}

    # Each figure below is a snap point: scrolling past the midpoint of one
    # smoothly settles on the next, and back up settles on the previous.
    # "proximity" rather than "mandatory" — the page's header (title, Back
    # button) sits above the first snap point, and mandatory snapping would
    # yank the scroll straight back down to it, making the header unreachable.
    ui.add_head_html("""<style>
        html { scroll-snap-type: y proximity; }
        .insights-snap { scroll-snap-align: center; }
    </style>""")

    subtitle = "Insights · with planned foods" if planned else "Insights"
    with theme.page_shell(_nice_date(day), subtitle=subtitle, active="today"):
        ui.button("Back", icon="arrow_back", on_click=lambda: (
            ui.navigate.to(f"/today/{day}"))).props(
            "flat no-caps dense color=dark").style(
            "margin-bottom:6px;padding-left:0")

        with ui.column().classes("w-full gap-3 insights-snap"):
            ui.label("Nutrients vs. thresholds").classes("ph-display text-xl")
            with theme.card(pad=20, cls="w-full"):
                foods = db.foods()
                by_id = {f["id"]: f for f in foods}
                food_options = {f["id"]: f'{display_name(f)}'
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
                state = {"nutrient": "energy_kcal", "by_product": False,
                         "group_variations": True}
                with ui.row().classes("w-full justify-end gap-4"):
                    split_checkbox = ui.checkbox(
                        "Split meals into ingredients").props("dense")
                    group_checkbox = ui.checkbox(
                        "Group variations", value=state["group_variations"]
                        ).props("dense")
                with ui.row().classes("w-full gap-6 items-start").style(
                        "flex-wrap:wrap"):
                    nutrient_list = ui.column().classes("gap-1").style(
                        "flex:0 0 170px;min-width:150px")
                    # min(380px, 100%): 380px wide on a desktop, but never wider
                    # than the card on a phone (that pushed the chart off-screen).
                    chart_holder = ui.column().classes("items-center").style(
                        "flex:1 1 600px;min-width:min(380px,100%)")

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
                    entries = db.entries_for_day(day, include_planned=planned)
                    rows = (db.expand_to_products(entries)
                           if state["by_product"] else entries)
                    data = nutrient_breakdown(rows, n.key,
                                              state["group_variations"])
                    with chart_holder:
                        nutrient_pie_chart(
                            data, n,
                            empty_message=f'Nothing logged with {n.label.lower()} '
                                         "today")

                def toggle_by_product(e) -> None:
                    state["by_product"] = e.value
                    draw_chart()
                split_checkbox.on_value_change(toggle_by_product)

                def toggle_group_variations(e) -> None:
                    state["group_variations"] = e.value
                    draw_chart()
                group_checkbox.on_value_change(toggle_group_variations)

                draw_list()
                draw_chart()
