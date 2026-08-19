"""Food detail: full nutrition, how it ranks against every other product,
and how often you've actually eaten it."""
from __future__ import annotations

from datetime import date

from nicegui import ui

from core import theme

from ..db import (NutritionDB, cheapest_ordered, density_ordered,
                  price_per_100g, rank_of, value_ordered)
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, MACRO_KCAL_PER_G, NUTRIENTS
from ..ui import (fmt, fmt_price, food_square, nutrient_breakdown,
                  nutrient_pie_chart, rank_color, serving_text)
from .library import _edit_dialog, _meal_dialog


def _last_eaten_text(last_day: str | None) -> str:
    if not last_day:
        return "Never"
    d = date.fromisoformat(last_day)
    delta = (date.today() - d).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    if delta < 7:
        return f"{delta} days ago"
    return f"{d:%d %b %Y}"


def _stat_tile(label: str, value: str) -> None:
    with ui.column().classes("items-center gap-0").style(
            "flex:1 1 90px;padding:8px 4px"):
        ui.label(value).classes("ph-num text-lg font-medium")
        ui.label(label).classes("ph-muted text-xs text-center")


def _macro_pie(food: dict) -> None:
    """A donut of protein/carbs/fat by their share of calories (grams alone
    would overweight fat, which packs more than double the energy per gram
    of protein or carbs)."""
    kcal = {k: (food[k] or 0) * per_g for k, per_g in MACRO_KCAL_PER_G.items()}
    total = sum(kcal.values())
    if total <= 0:
        ui.label("No macro data yet").classes("ph-muted text-sm")
        return
    points = [{"name": BY_KEY[k].label, "value": round(v, 1)}
             for k, v in kcal.items()]
    ui.echart({
        "tooltip": {"trigger": "item", "formatter": "{b}: {d}%"},
        "legend": {"bottom": 0, "textStyle": {"fontSize": 12}},
        "color": [BY_KEY[k].color for k in MACRO_KCAL_PER_G],
        "series": [{
            "type": "pie", "radius": ["42%", "72%"],
            "avoidLabelOverlap": True,
            "itemStyle": {"borderColor": theme.SURFACE, "borderWidth": 2},
            "label": {"formatter": "{d}%", "fontSize": 11, "color": theme.MUTED},
            "labelLine": {"length": 6, "length2": 6},
            "data": points,
        }],
    }).classes("w-full").style("height:230px")


def _ingredient_pie(db: NutritionDB, meal_id: int) -> None:
    """For a meal: a donut of one portion's ingredients, showing which
    product is responsible for how much of a selectable nutrient. Reuses the
    same breakdown pie as the Insights/Plan pages, just scaled to this
    meal's own recipe instead of a day's log."""
    rows = db.meal_portion_breakdown(meal_id)
    state = {"nutrient": "energy_kcal"}
    with ui.row().classes("w-full gap-6 items-start").style("flex-wrap:wrap"):
        nutrient_list = ui.column().classes("gap-1").style(
            "flex:0 0 170px;min-width:150px")
        chart_holder = ui.column().classes("items-center").style(
            "flex:1 1 400px;min-width:320px")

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
                        "cursor:pointer;padding:7px 10px;border-radius:10px;"
                        f"background:{theme.PRIMARY_SOFT if active else 'transparent'}"
                        ).on("click", lambda k=n.key: select_nutrient(k)):
                    ui.element("div").style(
                        f"width:8px;height:8px;border-radius:50%;"
                        f"background:{n.color};flex:0 0 auto")
                    ui.label(n.label).classes(
                        f'text-sm{" font-medium" if active else ""}').style(
                        f"color:{theme.PRIMARY if active else theme.INK}")

    def draw_chart() -> None:
        chart_holder.clear()
        n = BY_KEY[state["nutrient"]]
        data = nutrient_breakdown(rows, n.key)
        with chart_holder:
            nutrient_pie_chart(
                data, n, empty_message=f"No {n.label.lower()} in this recipe")

    draw_list()
    draw_chart()


def _rank_cell(rank: tuple[int, int] | None, style: str) -> None:
    """A rank colored green->red by how good it is, or a dash when absent."""
    if rank:
        r, total = rank
        ui.label(f"#{r} of {total}").classes(
            "ph-num text-sm font-semibold").style(
            f"{style};text-align:right;color:{rank_color(r, total)}")
    else:
        ui.label("—").classes("ph-muted text-sm").style(
            f"{style};text-align:right")


def _table_row(label: str, value_text: str, rank100: tuple[int, int] | None,
               per_euro_text: str | None, rank_euro: tuple[int, int] | None,
               *, bar_pct: float = 0, bar_color: str = "") -> None:
    """One row of the nutrition table: label, the displayed value + rank,
    and an optional per-euro value + rank (both omitted entirely when the
    food has no price). When ``bar_pct`` > 0, the label cell gets a light
    background fill from the left edge up to that percent — a quick visual
    of this amount as a share of the highest amount any food in the
    library has for this nutrient (independent of whether the value shown
    is per 100 g or per portion, so it stays comparable across foods with
    different portion sizes)."""
    style = "border-top:1px solid var(--ph-line);padding:6px 0"
    label_style = f"{style};padding-right:10px"
    if bar_pct > 0:
        label_style += (f";background:linear-gradient(to right,"
                        f"{bar_color} 0%,{bar_color} {bar_pct:.1f}%,"
                        f"transparent {bar_pct:.1f}%,transparent 100%)")
    ui.label(label).classes("text-sm").style(label_style)
    ui.label(value_text).classes("ph-num text-sm").style(
        f"{style};text-align:right")
    _rank_cell(rank100, style)
    if per_euro_text is not None:
        ui.label(per_euro_text).classes("ph-num text-sm").style(
            f"{style};text-align:right")
        _rank_cell(rank_euro, style)


def render(db: NutritionDB, food_id: int) -> None:
    food = db.get_food(food_id)
    if not food:
        with theme.page_shell("Not found", active="foods"):
            ui.label("This food no longer exists.").classes("ph-muted")
            ui.button("Back", icon="arrow_back",
                     on_click=ui.navigate.back).props(
                "flat no-caps color=primary").style("margin-top:8px")
        return

    is_meal = bool(food["is_meal"])
    is_estimate = bool(food["is_estimate"])
    # Estimates are rough guesses, so they're excluded from the ranking pool
    # entirely — both so they never appear in another food's rank, and so
    # this food (if it's the estimate) correctly shows no rank of its own.
    foods = [f for f in db.foods() if not f["is_estimate"]]
    priced = [f for f in foods if price_per_100g(f) is not None]
    p100 = price_per_100g(food)
    stats = db.food_log_stats(food_id)

    with theme.page_shell(food["name"], subtitle=food.get("brand") or "",
                          active="foods"):
        ui.button("Back", icon="arrow_back", on_click=ui.navigate.back).props(
            "flat no-caps dense color=dark").style(
            "margin-bottom:6px;padding-left:0")

        with ui.row().classes("items-start gap-5 w-full").style("flex-wrap:wrap"):
            with ui.element("div").style("width:140px;flex:0 0 auto"):
                food_square(food, radius=18)

            with ui.column().classes("gap-2").style("flex:1 1 280px"):
                with ui.row().classes("items-center gap-2"):
                    if is_meal:
                        ui.label("MEAL").classes(
                            "text-xs font-semibold").style(
                            f"background:{theme.PURPLE};color:white;"
                            "border-radius:8px;padding:2px 8px")
                    if is_estimate:
                        ui.label("ESTIMATE").classes(
                            "text-xs font-semibold").style(
                            f"background:{theme.CAUTION};color:white;"
                            "border-radius:8px;padding:2px 8px")
                    ui.label(f'{fmt(food["energy_kcal"], "kcal")} kcal / 100 g'
                             ).classes("ph-num text-sm ph-muted")
                if p100 is not None:
                    ui.label(f'{fmt_price(p100)} / 100 g').classes(
                        "ph-num text-sm font-medium").style(
                        f"color:{theme.PRIMARY}")
                ui.label(serving_text(food)).classes("ph-muted text-sm")

                with ui.row().classes("w-full gap-1").style(
                        "flex-wrap:wrap;margin-top:6px"):
                    _stat_tile("Last eaten", _last_eaten_text(stats["last_day"]))
                    _stat_tile("This week", str(stats["week"]))
                    _stat_tile("This month", str(stats["month"]))
                    _stat_tile("This year", str(stats["year"]))
                    _stat_tile("All time", str(stats["total"]))

                def open_edit() -> None:
                    dialog_fn = _meal_dialog if is_meal else _edit_dialog
                    dialog_fn(db, food_id, lambda: ui.navigate.to("/library"))
                ui.button("Edit", icon="edit", on_click=open_edit).props(
                    "unelevated no-caps color=primary").style(
                    "margin-top:4px;align-self:flex-start")

            with ui.column().classes("gap-1").style("flex:1 1 220px;min-width:200px"):
                ui.label("Macros").classes("ph-muted text-xs")
                _macro_pie(food)

        state = {"unit": "100g"}
        serving_grams = float(food["serving_grams"] or 100)
        factor = serving_grams / 100.0

        with ui.row().classes("items-baseline justify-between w-full").style(
                "margin-top:22px;flex-wrap:wrap;gap:8px"):
            ui.label("Nutrition & rankings").classes("ph-display text-xl")
            unit_chips = ui.row().classes("gap-2")
        if is_estimate:
            ui.label("A rough guess, so it's excluded from rankings — the "
                     "figures below are just what you entered.").classes(
                "ph-muted text-xs").style("margin-top:-8px")
        with theme.card(pad=16, cls="w-full"):
            table_holder = ui.column().classes("w-full")

        def draw_unit_chips() -> None:
            unit_chips.clear()
            options = [("100g", "Per 100 g"),
                      ("portion", f'Per portion ({fmt(serving_grams, "g")} g)')]
            with unit_chips:
                for key, label in options:
                    on = state["unit"] == key
                    ui.button(label, color=None, on_click=lambda k=key: (
                        state.update(unit=k), draw_unit_chips(),
                        draw_table())).props("unelevated no-caps dense").style(
                        "border-radius:14px;padding:6px 12px;font-size:12px;"
                        f'background:{theme.PRIMARY if on else theme.SURFACE};'
                        f'color:{"white" if on else theme.MUTED};'
                        f'border:1px solid {theme.LINE if not on else theme.PRIMARY};'
                        f'{"font-weight:600;" if on else ""}')

        def draw_table() -> None:
            table_holder.clear()
            portion = state["unit"] == "portion"
            with table_holder:
                has_price = p100 is not None
                cols = "1fr auto auto auto auto" if has_price else "1fr auto auto"
                with ui.element("div").style(
                        f"display:grid;grid-template-columns:{cols};"
                        "gap:2px 20px;align-items:baseline"):
                    ui.label("").classes("text-xs")
                    ui.label(f'Per {fmt(serving_grams, "g")} g' if portion
                             else "Per 100 g").classes(
                        "ph-muted text-xs").style("text-align:right")
                    ui.label("Rank").classes("ph-muted text-xs").style(
                        "text-align:right")
                    if has_price:
                        ui.label("Per €").classes("ph-muted text-xs").style(
                            "text-align:right")
                        ui.label("Rank").classes("ph-muted text-xs").style(
                            "text-align:right")

                    if has_price:
                        price_shown = p100 * factor if portion else p100
                        _table_row("Price", fmt_price(price_shown),
                                  rank_of(cheapest_ordered(priced), food_id),
                                  "—", None)
                    for n in NUTRIENTS:
                        amount = food[n.key] or 0
                        ordered = density_ordered(foods, n.key)
                        rank100 = rank_of(ordered, food_id) if amount > 0 else None
                        max_amount = ordered[0][1] if ordered else 0
                        bar_pct = (min(amount / max_amount * 100, 100)
                                  if max_amount > 0 else 0)
                        bar_color = (f"color-mix(in srgb,{n.color} 22%,white)"
                                    if bar_pct > 0 else "")
                        shown = amount * factor if portion else amount
                        per_euro = None
                        rank_euro = None
                        if has_price:
                            if amount > 0:
                                per_euro = f'{fmt(amount / p100, n.unit)} {n.unit}/€'
                                rank_euro = rank_of(
                                    value_ordered(priced, n.key), food_id)
                            else:
                                per_euro = "—"
                        _table_row(n.label, f'{fmt(shown, n.unit)} {n.unit}',
                                  rank100, per_euro, rank_euro,
                                  bar_pct=bar_pct, bar_color=bar_color)

        draw_unit_chips()
        draw_table()

        if is_meal:
            ui.label("Where this portion comes from").classes(
                "ph-display text-xl").style("margin-top:22px")
            with theme.card(pad=20, cls="w-full"):
                _ingredient_pie(db, food_id)
