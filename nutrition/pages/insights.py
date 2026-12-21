"""Insights: the day's grade, every nutrient against its thresholds, plus a
per-nutrient breakdown of which products/meals it came from."""
from __future__ import annotations

from datetime import date, datetime

from nicegui import ui

from nutrition.core import theme

from .. import foodsearch, planner
from ..db import NutritionDB, display_name, today_iso, variation_label
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, NUTRIENT_KEYS
from ..portions import grams_of, portions_of
from ..ui import (day_is_early, fmt, grade_change, grade_preview, grade_summary,
                  nutrient_breakdown, nutrient_pie_chart, portion_inputs, preliminary_badge,
                  threshold_bar, nutrient_menu)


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


def _grade_card(day: str, grade, entries: list[dict], planned: bool,
                after=None, adding: str = "") -> None:
    """The grade of the page's totals, the same number as on Today, with every
    nutrient that cost points. ``grade`` is None without food or without goals.
    With a food previewed (``after``: the grade with it, ``adding``: what it is)
    the number stays, and the card shows what the food does to it."""
    with theme.card(pad=20, cls="w-full"):
        with ui.row().classes("items-center justify-between w-full no-wrap"):
            ui.label("Day grade").classes("ph-muted text-sm")
            if day == today_iso() or any(r["planned"] for r in entries):
                preliminary_badge(day)
        if grade is None:
            ui.label("Log some food to see your grade" if not entries else
                     "Set some goals to grade your day").classes(
                "ph-muted text-sm").style("margin-top:8px")
            if after is not None:
                grade_preview(None, after, day, adding)
            return
        grade_summary(grade, day, about="With your planned foods." if planned else "",
                      costs=True, after=after, adding=adding)


def render(db: NutritionDB, day: str | None = None, *, planned: bool = False) -> None:
    day = _valid_day(day)
    totals = db.totals_for_day(day)
    goals = db.goals()
    entries = db.entries_for_day(day, include_planned=planned)
    if planned:
        planned_rows = [r for r in entries if r["planned"]]
        totals = {k: totals[k] + sum(r[k] or 0 for r in planned_rows)
                  for k in NUTRIENT_KEYS}
    goals = planner.day_goals(goals, totals)        # relative goals: this day's kcal
    grade = planner.day_grade(totals, goals) if entries else None
    early = day_is_early(day) and not planned   # with the plan the day is all there

    subtitle = "Insights · with planned foods" if planned else "Insights"
    with theme.page_shell(_nice_date(day), subtitle=subtitle, active="today"):
        with ui.row().classes("items-center justify-between w-full gap-2 no-wrap").style(
                "margin-bottom:6px"):
            ui.button("Back", icon="arrow_back", on_click=lambda: (
                ui.navigate.to(f"/today/{day}"))).props(
                "flat no-caps dense color=dark").style("padding-left:0")
            if entries:         # the foods this page counts, loaded into Plan a day
                ui.button("Open in Plan a day", icon="edit_calendar",
                          on_click=lambda: ui.navigate.to(
                              f"/plan/{day}" + ("/planned" if planned else ""))).props(
                    "flat no-caps color=primary").style("min-height:44px").mark(
                    "open-in-plan")

        # Every variation as a row of its own, so that a product's other
        # variations can be previewed too; the picker lists the usual rows.
        rows = db.foods(include_variations=True)
        foods = foodsearch.listed(rows)
        by_id = {f["id"]: f for f in rows}
        preview = {"food_id": None, "grams": 100.0}

        def preview_for(key: str) -> float | None:
            food = by_id.get(preview["food_id"])
            if not food:
                return None
            return totals[key] + food[key] * preview["grams"] / 100.0

        def preview_grade():
            """The day's grade with the previewed food; None without one (or
            without goals)."""
            if preview["food_id"] not in by_id:
                return None
            return planner.day_grade(
                {n.key: preview_for(n.key) for n in DISPLAY_NUTRIENTS}, goals)

        card_holder = ui.element("div").classes("w-full").style("max-width:480px")

        def draw_card(after) -> None:
            card_holder.clear()
            food = by_id.get(preview["food_id"])
            adding = (f'{fmt(preview["grams"], "g")} g {variation_label(food)}'
                      if food else "")
            with card_holder:
                _grade_card(day, grade, entries, planned, after, adding)

        draw_card(None)

        with ui.column().classes("w-full gap-3"):
            ui.label("Nutrients vs. thresholds").classes("ph-display text-xl")
            with theme.card(pad=20, cls="w-full"):
                food_options = {f["id"]: f'{display_name(f)}'
                                f'{" (meal)" if f["is_meal"] else ""}'
                               for f in foods}

                def draw_grade(after) -> None:
                    """What the previewed food does to the day's grade, above
                    what it does to each nutrient."""
                    if after is None:                   # no goals
                        return
                    with ui.row().classes("items-center justify-between w-full "
                                          "gap-2 no-wrap").mark("preview-grade"):
                        ui.label("Day grade").classes("text-sm")
                        with ui.row().classes("items-center gap-2 no-wrap"):
                            grade_change(grade, after, day)

                def draw_bars(after) -> None:
                    bars.clear()
                    with bars:
                        if preview["food_id"] in by_id:
                            draw_grade(after)
                        for n in DISPLAY_NUTRIENTS:
                            threshold_bar(n.key, totals[n.key], goals.get(n.key),
                                         preview_total=preview_for(n.key),
                                         early=early)

                def redraw() -> None:
                    """The grade card and the bars, for the food and amount now
                    previewed."""
                    after = preview_grade()
                    draw_card(after)
                    draw_bars(after)

                def draw_amount() -> None:
                    amount_holder.clear()
                    food = by_id.get(preview["food_id"])
                    if not food:
                        return
                    with amount_holder:
                        def on_grams(v: float) -> None:
                            preview["grams"] = v
                            redraw()
                        portion_inputs(food["serving_grams"], preview["grams"],
                                       on_grams)

                def on_variation(e) -> None:
                    """Another variation of the product: the same number of
                    portions of it (a can of another flavour is still a can)."""
                    new, old = by_id.get(e.value), by_id.get(preview["food_id"])
                    if not new or not old or new["id"] == old["id"]:
                        return
                    count = portions_of(preview["grams"], old["serving_grams"] or 100)
                    preview["food_id"] = new["id"]
                    preview["grams"] = grams_of(count, new["serving_grams"] or 100)
                    draw_amount()
                    redraw()

                def draw_variation() -> None:
                    """A choice of the product's variations, when the food picked
                    is a product that has more than one; its default first chosen."""
                    variation_holder.clear()
                    food = by_id.get(preview["food_id"])
                    variations = [r for r in rows if food and food["group_id"]
                                  and r["group_id"] == food["group_id"]]
                    variation_holder.set_visibility(len(variations) > 1)
                    if len(variations) < 2:
                        return
                    with variation_holder:
                        ui.select({v["id"]: v["name"] for v in variations},
                                  value=food["id"], label="Variation",
                                  on_change=on_variation).props(
                            "outlined dense").classes("grow").style(
                            "min-width:160px").mark("preview-variation")

                def on_pick(e) -> None:
                    preview["food_id"] = e.value
                    food = by_id.get(e.value)
                    preview["grams"] = float(food["serving_grams"] or 100) \
                        if food else 100.0
                    draw_variation()
                    draw_amount()
                    redraw()

                with ui.row().classes("items-end gap-2 w-full").style(
                        "flex-wrap:wrap;margin-bottom:14px"):
                    picker = ui.select(
                        food_options, label="Preview adding a food",
                        with_input=True, clearable=True).props(
                        "outlined dense").classes("grow").style(
                        "min-width:200px").mark("preview-food")
                    picker.on_value_change(on_pick)
                    variation_holder = ui.row().classes("items-end gap-2 grow")
                    variation_holder.set_visibility(False)
                    amount_holder = ui.row().classes("items-end gap-2")

                bars = ui.column().classes("w-full gap-4")
                draw_bars(None)

        with ui.column().classes("w-full gap-3").style(
                "margin-top:22px"):
            ui.label("Where it came from").classes("ph-display text-xl")
            with theme.card(pad=20, cls="w-full"):
                state = {"nutrient": "energy_kcal", "by_product": False,
                         "group_variations": True}
                with ui.row().classes("w-full gap-4").style("margin-bottom:10px"):
                    split_checkbox = ui.checkbox(
                        "Split meals into ingredients").props("dense")
                    group_checkbox = ui.checkbox(
                        "Group variations", value=state["group_variations"]
                        ).props("dense")
                with ui.row().classes("w-full gap-6 items-start").style(
                        "flex-wrap:wrap"):
                    nutrient_list = ui.column().classes("gap-1 ph-nutlist").style(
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
                        nutrient_menu(state["nutrient"], select_nutrient)

                def draw_chart() -> None:
                    chart_holder.clear()
                    n = BY_KEY[state["nutrient"]]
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
