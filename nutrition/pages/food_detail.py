"""Food detail: full nutrition, how it ranks against every other product,
and how often you've actually eaten it."""
from __future__ import annotations

from datetime import date

from nicegui import run, ui

from nutrition.core import theme

from .. import clock, mealchoice, portions
from .. import ui as ui_
from ..db import (NutritionDB, cheapest_ordered, density_ordered,
                  price_per_100g, rank_of, value_ordered, variation_label)
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, MACRO_KCAL_PER_G, NUTRIENTS
from ..photo_crop import open_crop_dialog
from ..ui import (confirm_dialog, fmt, fmt_price, food_picker_dialog, food_square, food_thumb,
                  nutrient_breakdown, nutrient_pie_chart, rank_color,
                  portion_inputs, serving_text, nutrient_menu)
from .ask import where as ask_where
from .library import _edit_dialog, _meal_dialog, _photo_chooser
from .today import _amount_problem


def _last_eaten_text(last_day: str | None) -> str:
    if not last_day:
        return "Never"
    d = date.fromisoformat(last_day)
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
            "flex:1 1 90px;padding:8px 4px"):
        ui.label(value).classes("ph-num text-lg font-medium")
        ui.label(label).classes("ph-muted text-xs text-center")


# The two tables on this page have up to seven columns. On a phone they keep
# every value on one line and scroll sideways inside their card, with the row
# label pinned to the left, instead of wrapping "#19 of 40" over three lines
# or running off the edge of the card.
_TABLE_WRAP = "width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch"
_TABLE_GAP = "gap:2px clamp(10px,3vw,20px)"
_CELL = "border-top:1px solid var(--ph-line);padding:6px 0;white-space:nowrap"
_PINNED = "position:sticky;left:0;z-index:1"


def _swipe_hint() -> None:
    """Under a wide table, on a phone only (Quasar's lt-sm: below 600 px)."""
    ui.label("Swipe the table sideways for more columns").classes(
        "ph-muted text-xs lt-sm").style("margin-top:6px")


def _fmt_portions(value: float) -> str:
    """Average portions/day is usually well under 1 (most foods aren't
    eaten daily), where ``fmt``'s one-decimal rule would round everything
    below 0.05 to a blank-looking "0.0" — two decimals, trimmed, keeps a
    rarely-eaten food's portion rate visible (e.g. "0.14")."""
    if round(value, 2) == 0:
        return "0"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _period_row(label: str, times: int, total_grams: float,
               grams_per_day: float, serving_grams: float) -> None:
    total_portions = total_grams / serving_grams if serving_grams else 0.0
    portions_per_day = grams_per_day / serving_grams if serving_grams else 0.0
    style = _CELL
    ui.label(label).classes("text-sm").style(
        f"{style};{_PINNED};background:{theme.SURFACE};padding-right:8px")
    ui.label(str(times)).classes("ph-num text-sm").style(
        f"{style};text-align:right")
    ui.label(f'{fmt(total_grams, "g")} g').classes("ph-num text-sm").style(
        f"{style};text-align:right")
    ui.label(_fmt_portions(total_portions)).classes("ph-num text-sm").style(
        f"{style};text-align:right")
    ui.label(f'{fmt(grams_per_day, "g")} g').classes("ph-num text-sm").style(
        f"{style};text-align:right")
    ui.label(_fmt_portions(portions_per_day)).classes("ph-num text-sm").style(
        f"{style};text-align:right")


def _average_intake_table(stats: dict, serving_grams: float) -> None:
    """How much of this food gets eaten, spread across each period — days
    actually eaten (already shown above as the "This week/month/..." tiles,
    repeated here for context), the total eaten across the whole period,
    and the average per *logged* day across the period (see
    ``NutritionDB.food_log_stats``) — days with nothing logged at all
    don't count against the average, so a week with only a few days
    tracked isn't diluted by the untracked rest of it."""
    with ui.element("div").style(_TABLE_WRAP), ui.element("div").style(
            "display:grid;grid-template-columns:1fr auto auto auto auto auto;"
            f"{_TABLE_GAP};align-items:end;min-width:max-content"):
        ui.label("").classes("text-xs").style(
            f"{_PINNED};background:{theme.SURFACE}")
        # short two-line headers: five numeric columns fit a phone
        for head in ("Times<br>eaten", "Total<br>g", "Total<br>portions",
                     "Avg<br>g/day", "Avg<br>portions/day"):
            ui.html(head).classes("ph-muted text-xs").style(
                "text-align:right;line-height:1.25;padding-bottom:4px")
        total, avg = stats["total_grams"], stats["avg_grams"]
        _period_row("This week", stats["week"], total["week"], avg["week"],
                    serving_grams)
        _period_row("This month", stats["month"], total["month"], avg["month"],
                    serving_grams)
        _period_row("This year", stats["year"], total["year"], avg["year"],
                    serving_grams)
        _period_row("All time", stats["total"], total["all"], avg["all"],
                    serving_grams)
    _swipe_hint()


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
        "tooltip": {"trigger": "item", "formatter": "{b}: {d}%",
                   "confine": True},
        "legend": {"bottom": 0, "textStyle": {"fontSize": 12}},
        "color": [BY_KEY[k].color for k in MACRO_KCAL_PER_G],
        "series": [{
            "type": "pie", "radius": ["42%", "72%"], "percentPrecision": 0,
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
        nutrient_list = ui.column().classes("gap-1 ph-nutlist").style(
            "flex:0 0 170px;min-width:150px")
        chart_holder = ui.column().classes("items-center").style(
            "flex:1 1 400px;min-width:0")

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
        data = nutrient_breakdown(rows, n.key)
        with chart_holder:
            nutrient_pie_chart(
                data, n, empty_message=f"No {n.label.lower()} in this recipe")

    draw_list()
    draw_chart()


def _portions_text(food: dict, grams: float) -> str:
    """An amount in the food's own portions, "2 × 35 g", as Customize
    ingredients writes it; "" when that says no more than the grams: one
    portion, no portion of its own (100 g without a name), or no whole
    number of quarter portions."""
    serving = float(food.get("serving_grams") or 100)
    if serving == 100 and not food.get("serving_label"):
        return ""
    count = portions.portions_of(grams, serving)
    if count in (0, 1) or count * portions.QUARTERS % 1:
        return ""
    return f'{count:g} × {fmt(serving, "g")} g'


def _ingredient_line(food: dict, grams: float, recipe_portions: float, *,
                     before: str = "") -> None:
    """One ingredient: its photo, name and amount in the recipe, with the
    amount per portion under it when the recipe makes more than one.
    ``before``: the word in front of what is not the recipe's own food ("or"
    a choice, "with" what comes along); such a line is smaller and indented."""
    with ui.row().classes("items-center gap-3 w-full no-wrap").style(
            "padding:4px 0 4px 52px" if before else "padding:4px 0").mark(
            f'recipe-line-{food["id"]}'):
        food_thumb(food, size=28 if before else 40, radius=8 if before else 12)
        with ui.column().classes("gap-0 grow").style("min-width:0"):
            with ui.row().classes("items-baseline no-wrap").style("gap:5px"):
                if before:
                    ui.label(before).classes("ph-muted text-xs")
                ui.label(variation_label(food)).classes("text-sm").style(
                    "min-width:0;line-height:1.25;overflow-wrap:anywhere")
            if own := _portions_text(food, grams):
                ui.label(own).classes("ph-num ph-muted text-xs")
        with ui.column().classes("gap-0 items-end").style(
                "flex:0 0 auto;white-space:nowrap"):
            ui.label(f'{fmt(grams, "g")} g').classes("ph-num text-sm")
            if recipe_portions != 1:
                ui.label(f'{fmt(grams / recipe_portions, "g")} g per portion').classes(
                    "ph-num ph-muted text-xs")


def _ingredients_section(slots: list[dict], recipe_portions: float) -> None:
    """What the meal is made of, to read without opening the meal builder:
    every ingredient with its amount as typed there (for the whole recipe),
    then what comes along with it and the choices it has when the meal is
    logged, under the name he gave them ("Beleg"), if any. ``slots``: ``NutritionDB.meal_slots``."""
    ui.label("Ingredients").classes("ph-display text-xl").style(
        "margin-top:22px").mark("meal-ingredients")
    with theme.card(pad=16, cls="w-full"):
        if recipe_portions != 1:
            # without what comes along: that is not in the meal's own portion
            total = sum(slot["grams"] for slot in slots)
            ui.label(f'The whole recipe: {recipe_portions:g} portions, '
                     f'{fmt(total, "g")} g').classes("ph-muted text-xs").style(
                "padding-bottom:6px")
        for i, slot in enumerate(slots):
            with ui.column().classes("w-full gap-0").style(
                    "padding:4px 0" + ("" if i == 0 else
                                       ";border-top:1px solid var(--ph-line)")):
                if slot["label"]:
                    ui.label(slot["label"]).classes("ph-muted text-xs").style(
                        "font-weight:600;padding-top:4px;overflow-wrap:anywhere").mark(
                        "recipe-label")
                for j, option in enumerate(mealchoice.options(slot)):
                    # one of them is picked when it is logged, or several
                    other = "and/or" if slot["multi"] else "or"
                    _ingredient_line(option["food"], option["grams"], recipe_portions,
                                     before=other if j else "")
                    for extra in option["extras"]:
                        _ingredient_line(extra["food"], float(extra["grams"]),
                                         recipe_portions, before="with")


def _rank_cell(rank: tuple[int, int] | None, style: str) -> None:
    """A rank colored green->red by how good it is, or a dash when absent."""
    if rank:
        r, total = rank
        with ui.element("div").style(f"{style};text-align:right"):
            ui.label(f"#{r}").classes("ph-num text-sm font-semibold").style(
                f"display:inline;color:{rank_color(r, total)}")
            ui.label(f"/{total}").classes("ph-num text-xs ph-muted").style(
                "display:inline")
    else:
        ui.label("—").classes("ph-muted text-sm").style(
            f"{style};text-align:right")


def _table_row(label: str, value_text: str, rank100: tuple[int, int] | None,
               per_euro_text: str | None, rank_euro: tuple[int, int] | None,
               *, bar_pct: float = 0, bar_color: str = "",
               avg_delta: tuple[str, str] | None = None,
               avg_diff: str | None = None) -> None:
    """One row of the nutrition table: label, the displayed value + rank,
    an optional per-euro value + rank (both omitted entirely when the food
    has no price), and — for a product/meal with more than one variation —
    an absolute difference from the variation average (``avg_diff``, see
    ``_signed_fmt``) and a "vs. avg" percentage (``avg_delta``, see
    ``_avg_delta``). When ``bar_pct`` > 0, the label cell gets a light
    background fill from the left edge up to that percent — a quick visual
    of this amount as a share of the highest amount any food in the
    library has for this nutrient (independent of whether the value shown
    is per 100 g or per portion, so it stays comparable across foods with
    different portion sizes)."""
    style = _CELL
    # pinned while the table scrolls sideways, so it needs a solid background
    label_style = f"{style};padding-right:10px;{_PINNED};background:{theme.SURFACE}"
    if bar_pct > 0:
        label_style += (f";background:linear-gradient(to right,"
                        f"{bar_color} 0%,{bar_color} {bar_pct:.1f}%,"
                        f"{theme.SURFACE} {bar_pct:.1f}%,{theme.SURFACE} 100%)")
    ui.label(label).classes("text-sm").style(label_style)
    ui.label(value_text).classes("ph-num text-sm").style(
        f"{style};text-align:right")
    _rank_cell(rank100, style)
    if per_euro_text is not None:
        ui.label(per_euro_text).classes("ph-num text-sm").style(
            f"{style};text-align:right")
        _rank_cell(rank_euro, style)
    if avg_diff is not None:
        ui.label(avg_diff).classes("ph-num text-sm").style(
            f"{style};text-align:right")
    if avg_delta is not None:
        text, color = avg_delta
        ui.label(text).classes("ph-num text-sm").style(
            f"{style};text-align:right;color:{color}")


def _variation_averages(
        variations: list[dict]) -> dict[str, dict[str, float | None]]:
    """The reference the "vs. avg" columns compare against — this product's
    (or meal's) own average across all its active variations (this one
    included — "the average of all variations" means literally that, not
    "the other ones"), computed two ways since variations can have very
    different portion sizes (this library has one "pizza" ranging from
    320 g to 565 g depending which variation): ``"100g"`` averages each
    variation's per-100g amount; ``"portion"`` averages each variation's own
    actual per-*portion* amount — its own amount scaled by its own serving
    size, not by whichever variation you're currently viewing. Comparing
    per-100g always reduces to the same ratio regardless of portion size,
    but comparing per-portion should reflect that "eating one" of a 320 g
    variation and one of a 565 g variation are genuinely different amounts."""
    def portion_amount(v: dict, key: str) -> float:
        return (v[key] or 0) * float(v["serving_grams"] or 100) / 100

    per100 = {n.key: sum((v[n.key] or 0) for v in variations) / len(variations)
             for n in NUTRIENTS}
    portion = {n.key: sum(portion_amount(v, n.key) for v in variations)
                     / len(variations)
              for n in NUTRIENTS}

    prices100 = [p for p in (price_per_100g(v) for v in variations)
                if p is not None]
    per100["price"] = sum(prices100) / len(prices100) if prices100 else None

    prices_portion = [price_per_100g(v) * float(v["serving_grams"] or 100) / 100
                      for v in variations if price_per_100g(v) is not None]
    portion["price"] = (sum(prices_portion) / len(prices_portion)
                        if prices_portion else None)

    return {"100g": per100, "portion": portion}


def _signed_fmt(diff: float, unit: str) -> str:
    """The raw amount by which a value differs from the group average, e.g.
    "+4 mg" or "-0.3 g" — formatted on the magnitude (not the signed value)
    so ``fmt``'s >=100 rounding rule reads the actual size of the
    difference, not a sign-skewed one. A diff that's merely too small to
    show at this precision (e.g. 0.04 g) formats as plain "0", not the
    confusing "-0"/"+0" a naive sign prefix would give it."""
    magnitude = fmt(abs(diff), unit)
    if magnitude in ("0", "0.0"):
        return magnitude
    return f'{"+" if diff > 0 else "-"}{magnitude}'


def _signed_price(diff: float) -> str:
    if round(abs(diff), 2) == 0:
        return fmt_price(0)
    return f'{"+" if diff > 0 else "-"}{fmt_price(abs(diff))}'


def _avg_delta(amount: float, avg: float | None, goal_dir: str
              ) -> tuple[str, str]:
    """(text, color) for how ``amount`` compares to the group average —
    "avg" when indistinguishable (rounds to 0%), otherwise a signed
    percentage. Colored green/amber using the nutrient's own goal_dir for
    "min"/"max" nutrients, where one direction is unambiguously better;
    left neutral for "target" nutrients (calories, carbs, fat) where
    neither more nor less is inherently an improvement."""
    if not avg:
        return "—", theme.MUTED
    pct = round((amount - avg) / avg * 100)
    if pct == 0:
        return "avg", theme.MUTED
    text = f'{"+" if pct > 0 else ""}{pct}%'
    if goal_dir == "max":
        color = theme.WARN if pct > 0 else theme.GOOD
    elif goal_dir == "min":
        color = theme.GOOD if pct > 0 else theme.WARN
    else:
        color = theme.INK
    return text, color


def _open_variation_form(db, group_id: int, is_meal: bool,
                         copy_components_from: int | None = None) -> None:
    """The form for a brand-new variation of an existing product — the
    plain-food nutrient form, or (for a meal-product) the recipe builder,
    prefilled with a copy of ``copy_components_from``'s current ingredient
    list so a variation that only swaps one ingredient ("beef instead of
    turkey") doesn't mean rebuilding the whole recipe from scratch.
    Either way, the new variation's photo also defaults to
    ``copy_components_from``'s current one."""
    on_saved = lambda: ui.navigate.reload()
    if is_meal:
        _meal_dialog(db, None, on_saved, group_id=group_id,
                    copy_components_from=copy_components_from)
    else:
        _edit_dialog(db, None, on_saved, group_id=group_id,
                     copy_image_from=copy_components_from)


def _start_product(db, food_id: int, food_name: str, is_meal: bool) -> None:
    """First step of turning a standalone food/meal into a product: name the
    overall product, then immediately open the form for its second
    variation (the current food becomes the first/default one, keeping its
    own name unchanged).

    The product-name field is left blank on purpose rather than prefilled
    with ``food_name`` — prefilling it with this food's own (often quite
    specific) name invited typing the *new variation's* name here instead
    of a general product name, since it already looked like a real answer
    worth tweaking rather than a placeholder to replace outright."""
    with ui.dialog() as dialog, ui.card().style(
            "padding:20px;min-width:320px;max-width:90vw"):
        ui.label("Add a variation").classes("ph-display text-xl")
        ui.label(f'"{food_name}" will become one variation of a new '
                 "product — its own name won't change.").classes(
            "ph-muted text-xs").style("margin-top:2px")
        name_input = ui.input(
            "Product name", placeholder='General, e.g. "Pizza" — not this '
            "specific variation").props(
            "outlined dense autofocus").classes("w-full").style("margin-top:10px")
        ui.label("You'll name this new variation itself on the next "
                 "screen.").classes("ph-muted text-xs").style("margin-top:4px")

        def confirm() -> None:
            name = (name_input.value or "").strip()
            if not name:
                ui.notify("Give the product a name", type="warning")
                return
            group_id = db.create_product(name, food_id)
            dialog.close()
            _open_variation_form(db, group_id, is_meal,
                                 copy_components_from=food_id)
        with ui.row().classes("w-full justify-end gap-2").style("margin-top:14px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            ui.button("Continue", icon="arrow_forward", on_click=confirm).props(
                "unelevated no-caps color=primary")
    dialog.open()


def _merge_into(db, food: dict) -> None:
    """"Merge into…": pick another food in the library (another meal, for a
    meal); everything logged with this one then counts as that one
    (``db.merge_into``). Every variation is a tile of its own under its full
    name, the ones of this food's own product first."""
    others = {f["id"]: f for f in db.foods(include_variations=True)
              if f["id"] != food["id"] and bool(f["is_meal"]) == bool(food["is_meal"])}
    tiles = [{**f, "name": variation_label(f), "group_id": None, "group_name": None}
             for f in sorted(others.values(), key=lambda f: not (
                 food["group_id"] and f["group_id"] == food["group_id"]))]
    food_picker_dialog(db, tiles,
                       lambda tile: _merge_dialog(db, food, others[tile["id"]]),
                       title=f"Merge {variation_label(food)} into…", whole_products=True)


def _merge_dialog(db, food: dict, other: dict) -> None:
    """Say what merging does before it is done: the days logged with this
    food count as the other from now on, their values and names stay as
    they were, and this one leaves the library. There is no undo in the app."""
    days = db.food_log_stats(food["id"])["total"]
    this, into = variation_label(food), variation_label(other)
    with ui.dialog() as dialog, ui.card().style(
            "padding:20px;min-width:320px;max-width:90vw"):
        ui.label(f"Merge into {into}").classes("ph-display text-xl")
        ui.label(f'Everything you logged as "{this}" '
                 f'({days} {"day" if days == 1 else "days"}) counts as "{into}" from '
                 "now on: on its page, in Trends, Patterns and the leaderboards."
                 ).classes("text-sm").style("margin-top:4px")
        ui.label("Those days keep exactly what they held: the same values, and "
                 f'"{this}" as the name on those days. "{this}" '
                 "leaves your library. This can't be undone in the app."
                 ).classes("ph-muted text-xs").style("margin-top:4px")
        if not food["is_meal"]:
            ui.label(f'Meals made with "{this}" are made with "{into}" from now on; '
                     "what you logged of them stays the same too.").classes(
                "ph-muted text-xs").style("margin-top:4px")

        def confirm() -> None:
            try:
                db.merge_into(food["id"], other["id"])
            except ValueError as problem:
                ui.notify(str(problem), type="warning")
                return
            dialog.close()
            ui.notify(f'Merged into {into}', type="positive")
            ui.navigate.to(f'/food/{other["id"]}')
        with ui.row().classes("w-full justify-end gap-2").style("margin-top:14px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            ui.button("Merge", icon="call_merge", on_click=confirm).props(
                "unelevated no-caps color=primary").mark("merge-confirm")
    dialog.open()


def _join_product(db, food: dict) -> None:
    """"Make it a variation of…": pick the product (or another food of its
    own) in the library that this food, one of its own, belongs with. Only
    foods with foods, meals with meals."""
    others = [f for f in db.foods() if f["id"] != food["id"]
              and bool(f["is_meal"]) == bool(food["is_meal"])]
    food_picker_dialog(db, others, lambda other: _join_dialog(db, food, other),
                       title="A variation of…", whole_products=True)


def _join_dialog(db, food: dict, other: dict) -> None:
    """Confirm, and for two foods of their own name the product that will
    hold both (left blank on purpose, see ``_start_product``). Only the
    grouping changes: its name, values, photo and log stay as they are."""
    grouped = bool(other["group_id"])
    product = other["group_name"] if grouped else ""
    with ui.dialog() as dialog, ui.card().style(
            "padding:20px;min-width:320px;max-width:90vw"):
        ui.label(f"A variation of {product}" if grouped else "One product for both"
                 ).classes("ph-display text-xl")
        ui.label(f'"{food["name"]}" becomes a variation of {product}.' if grouped else
                 f'"{food["name"]}" and "{other["name"]}" become variations of one '
                 "new product.").classes("text-sm").style("margin-top:4px")
        ui.label("Names, values, photos and what you logged stay as they are."
                 ).classes("ph-muted text-xs").style("margin-top:2px")
        name_input = None
        if not grouped:
            name_input = ui.input(
                "Product name", placeholder='General, e.g. "Eiwitreep" — not one '
                "of the two").props("outlined dense autofocus").classes(
                "w-full").style("margin-top:10px").mark("join-product-name")

        def confirm() -> None:
            try:
                db.join_product(food["id"], other["id"],
                                name_input.value if name_input else "")
            except ValueError as problem:
                ui.notify(str(problem), type="warning")
                return
            dialog.close()
            ui.navigate.reload()
        with ui.row().classes("w-full justify-end gap-2").style("margin-top:14px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            ui.button("Make it a variation", icon="call_merge", on_click=confirm).props(
                "unelevated no-caps color=primary").mark("join-product-confirm")
    dialog.open()


def _rename_product_dialog(db, group_id: int, current_name: str,
                           on_saved) -> None:
    with ui.dialog() as dialog, ui.card().style(
            "padding:20px;min-width:320px;max-width:90vw"):
        ui.label("Rename product").classes("ph-display text-xl")
        name_input = ui.input("Product name", value=current_name).props(
            "outlined dense autofocus").classes("w-full").style("margin-top:10px")

        def confirm() -> None:
            name = (name_input.value or "").strip()
            if not name:
                ui.notify("Give the product a name", type="warning")
                return
            db.rename_product(group_id, name)
            dialog.close()
            on_saved()
        with ui.row().classes("w-full justify-end gap-2").style("margin-top:14px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            ui.button("Save", icon="check", on_click=confirm).props(
                "unelevated no-caps color=primary")
    dialog.open()


def _variations_section(db, food: dict, food_id: int,
                        variations: list[dict], state: dict,
                        on_change) -> None:
    """``state["included"]`` is the set of variation ids currently counted
    toward the "vs avg" comparison in the nutrition table above — every
    variation starts checked, and (de)selecting one here calls ``on_change``
    to recompute that average and redraw both this section (so every
    checkbox reflects the same shared set, including after "Select
    all"/"Deselect all") and the table."""
    ui.label("Variations").classes("ph-display text-xl").style("margin-top:22px")
    ui.label("Other versions of this product you sometimes eat instead — "
             "different brand, different meat, different toppings — each "
             "with its own nutrients, price and photo (or, for a meal, its "
             "own recipe).").classes("ph-muted text-xs")
    with theme.card(pad=16, cls="w-full"):
        if not food["group_id"]:
            with ui.row().classes("gap-2 w-full"):
                ui.button("Add a variation", icon="add", on_click=lambda: (
                    _start_product(db, food_id, food["name"],
                                   bool(food["is_meal"])))).props(
                    "unelevated no-caps color=primary")
                # it belongs with a product (or a food) already in the library
                ui.button("Make it a variation of…", icon="call_merge",
                          on_click=lambda: _join_product(db, food)).props(
                    "outline no-caps color=primary").mark("join-product")
            return

        def toggle_included(fid: int, checked: bool) -> None:
            if checked:
                state["included"].add(fid)
            else:
                state["included"].discard(fid)
            on_change()

        def select_all() -> None:
            state["included"] = {v["id"] for v in variations}
            on_change()

        def deselect_all() -> None:
            state["included"] = set()
            on_change()

        product = db.get_product(food["group_id"])
        with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                "padding-bottom:8px;border-bottom:1px solid var(--ph-line)"):
            ui.label(f'Product name: {product["name"]}').classes(
                "text-sm grow").style("overflow:hidden;text-overflow:ellipsis;"
                                      "white-space:nowrap")
            ui.button("Rename", icon="edit", on_click=lambda: (
                _rename_product_dialog(
                    db, food["group_id"], product["name"],
                    lambda: ui.navigate.reload()))).props(
                "flat no-caps dense color=primary")
        if len(variations) > 1:
            with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                    "padding:8px 0;border-bottom:1px solid var(--ph-line)"):
                ui.label("Include in \"vs avg\" comparison").classes(
                    "ph-muted text-xs grow")
                ui.button("Select all", on_click=select_all).props(
                    "flat no-caps dense color=primary")
                ui.button("Deselect all", on_click=deselect_all).props(
                    "flat no-caps dense color=primary")
        for i, v in enumerate(variations):
            is_default = v["id"] == product["default_food_id"]
            message = (f'"{v["name"]}" will be removed'
                      + (" — it's the last one, so the product goes with it."
                         if len(variations) == 1 else
                         " and another variation will become the default."
                         if is_default else "."))
            with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                    "padding:8px 0"
                    + ("" if i == 0 else ";border-top:1px solid var(--ph-line)")):
                if len(variations) > 1:
                    ui.checkbox(value=v["id"] in state["included"]).props(
                        "dense").on_value_change(
                        lambda e, fid=v["id"]: toggle_included(fid, e.value))
                with ui.row().classes(
                        "items-center gap-3 grow no-wrap").style(
                        "cursor:pointer").on(
                        "click", lambda fid=v["id"]: ui.navigate.to(f"/food/{fid}")):
                    food_thumb(v, size=44)
                    with ui.column().classes("gap-0"):
                        ui.label(v["name"]).classes("text-sm font-medium")
                        if v.get("brand"):
                            ui.label(v["brand"]).classes("ph-muted text-xs")
                if is_default:
                    ui.label("Default").classes("text-xs font-semibold").style(
                        f"color:{theme.PRIMARY}")
                else:
                    ui.button("Set as default", on_click=lambda fid=v["id"]: (
                        db.set_default_variant(food["group_id"], fid),
                        ui.navigate.reload())).props(
                        "flat no-caps dense color=primary")
                ui.button(icon="delete", on_click=lambda msg=message, fid=v["id"]: (
                    confirm_dialog(
                        "Remove this variation?", msg,
                        lambda fid=fid: (db.archive_variation(fid),
                                         ui.navigate.reload())))).props(
                    "flat round dense color=grey-6")
        ui.button("Add another variation", icon="add", on_click=lambda: (
            _open_variation_form(db, food["group_id"], bool(food["is_meal"]),
                                 copy_components_from=food_id))).props(
            "flat no-caps color=primary").style("margin-top:8px")


def _log_today(db: NutritionDB, food: dict, on_added) -> None:
    """"Log today": how much (what you had of it last time, else one
    portion; grams and portions kept in step), then Add. Nothing is logged
    before Add. A meal with choices first asks which kind of each ingredient
    (last time's kinds to start with); a portion is then what those weigh."""
    choice = ui_.meal_choice(db, food)
    size = {"serving": (mealchoice.serving(choice["slots"], choice["picks"],
                                           food["recipe_portions"] or 1)
                        if choice else float(food["serving_grams"] or 100))}
    amount = {"grams": float(db.last_grams(food["id"]) or size["serving"])}

    def kcal_100() -> float:
        if choice:
            return float(mealchoice.per_100g(choice["slots"], choice["picks"])["energy_kcal"])
        return float(food["energy_kcal"] or 0)

    with ui.dialog() as dialog, ui.card().style(
            "width:min(360px,92vw);border-radius:18px;padding:18px"):
        ui.label("Log today").classes("ph-display text-xl")
        with ui.row().classes("items-center gap-3 no-wrap w-full"):
            food_thumb(food, size=48)
            ui.label(variation_label(food)).classes("text-sm font-medium").style(
                "overflow-wrap:anywhere")

        def picked_kind() -> None:
            """Another kind picked: as many portions as before, of the new
            kinds (the grams follow, and the portions field with them)."""
            count = portions.portions_of(amount["grams"], size["serving"])
            size["serving"] = mealchoice.serving(choice["slots"], choice["picks"],
                                                 food["recipe_portions"] or 1)
            grams_input.value = portions.grams_of(count, size["serving"])
            show()

        if choice:
            with ui.element("div").classes("w-full").style("margin-top:6px"):
                ui_.meal_picks(choice["slots"], choice["picks"], picked_kind)

        def step(by: int) -> None:
            grams_input.set_value(
                portions.step(amount["grams"], size["serving"], by)[1])

        # the same buttons as in the add sheet (Jesse, 29 December): − and + a
        # portion, and the amounts; without a wrap, so that each row fits on
        # one line of a phone's dialog
        with ui.row().classes("items-center gap-2 no-wrap").style("margin-top:6px"):
            grams_input, _ = portion_inputs(lambda: size["serving"], amount["grams"],
                                            lambda g: (amount.update(grams=g), show()))
            for icon, by, name, mark in (
                    ("remove", -1, "One portion less", "portion-less"),
                    ("add", +1, "One portion more", "portion-more")):
                ui.button(icon=icon, on_click=lambda by=by: step(by)).props(
                    f'round outline dense color=primary aria-label="{name}"').mark(mark)
        grams_input.mark("log-today-grams")
        with ui.row().classes("gap-2 no-wrap").style("margin-top:4px"):
            ui_.amount_buttons(lambda: amount["grams"], lambda: size["serving"],
                               grams_input.set_value, dense=True)
        line = ui.label().classes("ph-num text-sm ph-muted")

        def show() -> None:
            line.set_text(f'= {fmt(kcal_100() * amount["grams"] / 100, "kcal")} kcal')
        show()

        def add() -> None:
            if problem := _amount_problem(amount["grams"]):
                ui.notify(problem, type="warning")
                return
            day = clock.today_iso()
            if choice and not mealchoice.is_recipe(choice["slots"], choice["picks"]):
                db.add_entry_with_components(
                    day, food["id"],
                    mealchoice.components(choice["slots"], choice["picks"],
                                          amount["grams"]))
            else:
                db.add_entry(day, food["id"], amount["grams"])
            kinds = f" ({ui_.picked_names(choice)})" if choice else ""
            ui_.notify_day(f'Added {fmt(amount["grams"], "g")} g of '
                           f"{variation_label(food)}{kinds} to today", day)
            dialog.close()
            on_added()

        with ui.row().classes("w-full justify-end gap-2").style("margin-top:8px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            ui.button("Add", icon="add", on_click=add).props(
                "unelevated no-caps color=primary").mark("log-today-add")
    dialog.open()


def render(db: NutritionDB, food_id: int) -> None:
    food = db.get_food(food_id)
    if food and food.get("version_of"):
        # An earlier version (an entry from before a change links here):
        # show the food itself.
        food = db.get_food(food["version_of"])
        food_id = food["id"] if food else food_id
    if not food:
        with theme.page_shell("Not found", active="foods"):
            ui.label("This food no longer exists.").classes("ph-muted")
            ui.button("Back", icon="arrow_back",
                     on_click=ui.navigate.back).props(
                "flat no-caps color=primary").style("margin-top:8px")
        return

    # for the chat: "this food" is this one
    ask_where(f'{variation_label(food)}, food_id {food["id"]}')
    is_meal = bool(food["is_meal"])
    is_estimate = bool(food["is_estimate"])
    # Estimates are rough guesses, so they're excluded from the ranking pool
    # entirely — both so they never appear in another food's rank, and so
    # this food (if it's the estimate) correctly shows no rank of its own.
    foods = [f for f in db.foods() if not f["is_estimate"]]
    priced = [f for f in foods if price_per_100g(f) is not None]
    p100 = price_per_100g(food)
    stats = db.food_log_stats(food_id)
    serving_grams = float(food["serving_grams"] or 100)
    product = db.get_product(food["group_id"]) if food["group_id"] else None
    page_title = product["name"] if product else food["name"]
    variations = db.product_variations(food["group_id"]) if food["group_id"] else []
    # ``variations`` already includes this food itself when grouped (see
    # NutritionDB.product_variations) — falls back to just this food when
    # ungrouped, so either way "all variants" means the same thing here.
    has_alcohol = any((v["alcohol_g"] or 0) > 0 for v in (variations or [food]))

    with theme.page_shell(page_title, subtitle=food.get("brand") or "",
                          active="foods"):
        ui.button("Back", icon="arrow_back", on_click=ui.navigate.back).props(
            "flat no-caps dense color=dark").style(
            "margin-bottom:6px;padding-left:0")

        async def picked(path: str) -> None:
            await run.io_bound(db.set_food_photo, food_id, path)
            ui.navigate.reload()

        with ui.row().classes("items-start gap-5 w-full").style("flex-wrap:wrap"):
            with ui.column().classes("gap-1").style("width:140px;flex:0 0 auto"):
                if food.get("image_path"):
                    # Tap the picture to crop it.
                    with ui.element("div").style(
                            "width:140px;flex:0 0 auto;position:relative;"
                            "cursor:pointer").on(
                            "click", lambda: open_crop_dialog(
                                db, food, lambda: ui.navigate.reload())).mark(
                            "food-photo"):
                        food_square(food, radius=18)
                        with ui.element("div").style(
                                "position:absolute;right:6px;bottom:6px;width:28px;"
                                "height:28px;border-radius:50%;background:rgba(0,0,0,.55);"
                                "color:#fff;display:flex;align-items:center;"
                                "justify-content:center"):
                            ui.icon("crop").classes("text-base")
                else:
                    with ui.element("div").style("width:140px;flex:0 0 auto"):
                        food_square(food, radius=18)
                if not is_meal and not food.get("archived"):
                    ui.button("Choose photo", icon="image_search",
                              on_click=lambda: _photo_chooser(db, food, picked)).props(
                        "flat no-caps dense color=primary").style(
                        "align-self:center").mark("food-choose-photo")

            with ui.column().classes("gap-2").style("flex:1 1 280px"):
                with ui.row().classes("items-center gap-2"):
                    if product:
                        ui.label(food["name"]).classes(
                            "text-xs font-semibold").style(
                            f"background:{theme.PRIMARY_SOFT};color:{theme.PRIMARY};"
                            "border-radius:8px;padding:2px 8px")
                    if is_meal:
                        ui.label("MEAL").classes(
                            "text-xs font-semibold").style(
                            f"background:{theme.PURPLE};color:{theme.ON_SIGNAL};"
                            "border-radius:8px;padding:2px 8px")
                    if is_estimate:
                        ui.label("ESTIMATE").classes(
                            "text-xs font-semibold").style(
                            f"background:{theme.CAUTION};color:{theme.ON_CAUTION};"
                            "border-radius:8px;padding:2px 8px")
                    ui.label(f'{fmt(food["energy_kcal"], "kcal")} kcal / 100 g'
                             ).classes("ph-num text-sm ph-muted")
                if p100 is not None:
                    ui.label(f'{fmt_price(p100)} / 100 g').classes(
                        "ph-num text-sm font-medium").style(
                        f"color:{theme.PRIMARY}")
                ui.label(serving_text(food)).classes("ph-muted text-sm")

                shown = {"stats": stats}

                @ui.refreshable
                def stat_tiles() -> None:
                    st = shown["stats"]
                    with ui.row().classes("w-full gap-1").style(
                            "flex-wrap:wrap;margin-top:6px"):
                        _stat_tile("Last eaten", _last_eaten_text(st["last_day"]))
                        _stat_tile("This week", str(st["week"]))
                        _stat_tile("This month", str(st["month"]))
                        _stat_tile("This year", str(st["year"]))
                        _stat_tile("All time", str(st["total"]))
                stat_tiles()

                def logged() -> None:
                    shown["stats"] = db.food_log_stats(food_id)
                    stat_tiles.refresh()

                def open_edit() -> None:
                    dialog_fn = _meal_dialog if is_meal else _edit_dialog
                    dialog_fn(db, food_id, lambda: ui.navigate.reload())
                with ui.row().classes("gap-2").style("margin-top:4px;flex-wrap:wrap"):
                    if not food.get("archived"):
                        ui.button("Log today", icon="add",
                                  on_click=lambda: _log_today(db, food, logged)).props(
                            "unelevated no-caps color=primary").mark("food-log-today")
                    ui.button("Edit", icon="edit", on_click=open_edit).props(
                        "unelevated no-caps color=primary")
                    if not food.get("archived"):
                        ui.button("Merge into…", icon="call_merge",
                                  on_click=lambda: _merge_into(db, food)).props(
                            "outline no-caps color=primary").mark("merge-into")

            with ui.column().classes("gap-1").style("flex:1 1 220px;min-width:200px"):
                ui.label("Macros").classes("ph-muted text-xs")
                _macro_pie(food)

        if is_meal and (slots := db.meal_slots(food_id)):
            _ingredients_section(slots, float(food["recipe_portions"] or 1))

        if stats["total"]:
            ui.label("Average intake").classes(
                "ph-display text-xl").style("margin-top:22px")
            with theme.card(pad=16, cls="w-full"):
                _average_intake_table(stats, serving_grams)

        state = {"unit": "100g",
                 "included": {v["id"] for v in variations}}
        factor = serving_grams / 100.0

        def current_averages() -> dict[str, dict[str, float | None]] | None:
            """The variation average, recomputed from whichever variations
            are currently checked in the Variations section below — everyone
            starts checked, so this is "the average of all variations" by
            default, but any of them can be excluded (e.g. a variation
            that's an outlier, or one you rarely actually eat)."""
            included = [v for v in variations if v["id"] in state["included"]]
            return _variation_averages(included) if len(included) > 1 else None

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
                        f'color:{theme.ON_PRIMARY if on else theme.MUTED};'
                        f'border:1px solid {theme.LINE if not on else theme.PRIMARY};'
                        f'{"font-weight:600;" if on else ""}')

        def draw_table() -> None:
            table_holder.clear()
            portion = state["unit"] == "portion"
            # Per-100g and per-portion each need their own average (see
            # _variation_averages) — averaging per-100g amounts and then
            # scaling by *this* variation's serving size would silently
            # compare against "the average nutrient profile, in the amount
            # you'd get from your own portion size" instead of "the average
            # of what everyone's own portion actually contains", which
            # collapses to the exact same ratio as per-100g and hides real
            # portion-size differences between variations.
            averages = current_averages()
            avg_set = averages[
                "portion" if portion else "100g"] if averages is not None else None
            comparing = avg_set is not None
            with table_holder:
                has_price = p100 is not None
                col_list = ["1fr", "auto", "auto"]
                if has_price:
                    col_list += ["auto", "auto"]
                if comparing:
                    col_list += ["auto", "auto"]
                cols = " ".join(col_list)
                with ui.element("div").style(_TABLE_WRAP), ui.element(
                        "div").style(
                        f"display:grid;grid-template-columns:{cols};"
                        f"{_TABLE_GAP};align-items:baseline;"
                        "min-width:max-content"):
                    ui.label("").classes("text-xs").style(
                        f"{_PINNED};background:{theme.SURFACE}")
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
                    if comparing:
                        ui.label("Δ avg").classes("ph-muted text-xs").style(
                            "text-align:right")
                        ui.label("vs avg").classes("ph-muted text-xs").style(
                            "text-align:right")

                    if has_price:
                        price_shown = p100 * factor if portion else p100
                        avg_diff = avg_delta = None
                        if comparing and avg_set["price"] is not None:
                            avg_diff = _signed_price(price_shown - avg_set["price"])
                            avg_delta = _avg_delta(price_shown, avg_set["price"],
                                                   "max")
                        elif comparing:
                            avg_diff = "—"
                            avg_delta = ("—", theme.MUTED)
                        _table_row("Price", fmt_price(price_shown),
                                  rank_of(cheapest_ordered(priced), food_id),
                                  "—", None, avg_diff=avg_diff, avg_delta=avg_delta)
                    for n in NUTRIENTS:
                        if n.key == "alcohol_g" and not has_alcohol:
                            continue
                        amount = food[n.key] or 0
                        ordered = density_ordered(foods, n.key)
                        rank100 = rank_of(ordered, food_id) if amount > 0 else None
                        max_amount = ordered[0][1] if ordered else 0
                        bar_pct = (min(amount / max_amount * 100, 100)
                                  if max_amount > 0 else 0)
                        bar_color = (f"color-mix(in srgb,{n.color} 22%,{theme.SURFACE})"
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
                        avg_diff = avg_delta = None
                        if comparing:
                            avg_diff = _signed_fmt(shown - avg_set[n.key], n.unit)
                            avg_delta = _avg_delta(shown, avg_set[n.key],
                                                   n.goal_dir)
                        _table_row(n.label, f'{fmt(shown, n.unit)} {n.unit}',
                                  rank100, per_euro, rank_euro,
                                  bar_pct=bar_pct, bar_color=bar_color,
                                  avg_diff=avg_diff, avg_delta=avg_delta)
                if has_price or comparing:
                    _swipe_hint()

        draw_unit_chips()
        draw_table()

        if not is_estimate:
            variations_holder = ui.column().classes("w-full gap-0")

            def draw_variations() -> None:
                variations_holder.clear()
                with variations_holder:
                    _variations_section(
                        db, food, food_id, variations, state,
                        on_change=lambda: (draw_table(), draw_variations()))
            draw_variations()

        if is_meal:
            ui.label("Where this portion comes from").classes(
                "ph-display text-xl").style("margin-top:22px")
            with theme.card(pad=20, cls="w-full"):
                _ingredient_pie(db, food_id)
