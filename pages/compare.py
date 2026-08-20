"""Compare: nutrition (and price) for two or more foods, side by side, each
at whatever amount you set for it."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..db import NutritionDB, display_name, price_per_100g, variation_label
from ..nutrients import DISPLAY_NUTRIENTS
from ..ui import fmt, fmt_price, food_square, portion_inputs, serving_text


def render(db: NutritionDB) -> None:
    with theme.page_shell("Compare", subtitle="Foods, side by side", active="foods"):
        foods = db.foods()
        by_id = {f["id"]: f for f in foods}
        options = {f["id"]: f'{display_name(f)}{" (meal)" if f["is_meal"] else ""}'
                  for f in foods}
        state: dict = {"ids": [], "amounts": {}}
        # The currently-mounted "refresh just the numbers" closure — amount
        # edits call this instead of a full re-render, so the grams/portions
        # inputs in the header row never get torn down (and lose focus)
        # while you're mid-keystroke.
        refresh: dict = {}

        with ui.row().classes("items-end gap-2 w-full no-wrap").style(
                "flex-wrap:wrap"):
            picker = ui.select(options, label="Add a food to compare",
                               with_input=True).props("outlined dense").classes(
                "grow").style("min-width:220px")

            def add_food() -> None:
                if not picker.value or picker.value in state["ids"]:
                    picker.value = None
                    return
                food = by_id[picker.value]
                state["ids"].append(picker.value)
                state["amounts"][picker.value] = float(food["serving_grams"] or 100)
                picker.value = None
                draw()
            ui.button(icon="add", on_click=add_food).props(
                "round unelevated color=primary")

        table_area = ui.column().classes("w-full").style("margin-top:16px")

        def remove_food(food_id: int) -> None:
            state["ids"].remove(food_id)
            state["amounts"].pop(food_id, None)
            draw()

        def set_amount(food_id: int, grams: float) -> None:
            state["amounts"][food_id] = grams
            if "values" in refresh:
                refresh["values"]()

        def cell(*, best: bool = False):
            return ui.element("div").style(
                "padding:9px 12px;display:flex;align-items:center;"
                f'background:{theme.PRIMARY_SOFT if best else theme.SURFACE}')

        def value_label(text: str, best: bool) -> None:
            ui.label(text).classes(
                f'ph-num text-sm{" font-medium" if best else ""}').style(
                f'color:{theme.PRIMARY if best else theme.INK}')

        def draw() -> None:
            table_area.clear()
            refresh.clear()
            with table_area:
                if not state["ids"]:
                    with theme.card(pad=40):
                        with ui.column().classes("items-center w-full gap-2"):
                            ui.icon("compare_arrows").classes("text-5xl").style(
                                f"color:{theme.LINE}")
                            ui.label("Add a food to compare").classes("ph-muted")
                            ui.label("Add a second one to see the best value "
                                     "in each row highlighted.").classes(
                                "ph-muted text-xs")
                    return
                sel = [by_id[i] for i in state["ids"] if i in by_id]
                cols = len(sel)
                grid_cols = f"170px repeat({cols},1fr)"

                with ui.element("div").classes("w-full").style("overflow-x:auto"):
                    with ui.element("div").style(
                            "border-radius:14px;overflow:hidden;"
                            f"min-width:{170 + cols * 180}px"):

                        # header row: photo/name/remove + an editable amount
                        # (grams and portions, kept in sync) per food. Kept
                        # out of the refreshable values section below so
                        # editing an amount never rebuilds the input you're
                        # typing into.
                        with ui.element("div").style(
                                "display:grid;gap:1px;background:var(--ph-line);"
                                f"grid-template-columns:{grid_cols}"):
                            with cell():
                                pass
                            for f in sel:
                                with cell():
                                    with ui.column().classes(
                                            "items-center gap-1 w-full"):
                                        with ui.element("div").style("width:52px"):
                                            food_square(f, radius=12)
                                        ui.label(variation_label(f)).classes(
                                            "text-xs font-medium text-center"
                                            ).style("line-height:1.2")
                                        ui.label(serving_text(f)).classes(
                                            "ph-muted text-xs text-center")
                                        ui.button(icon="close", on_click=(
                                            lambda fid=f["id"]: remove_food(fid))
                                            ).props(
                                            "flat round dense size=sm color=grey-6")
                                        portion_inputs(
                                            f["serving_grams"],
                                            state["amounts"][f["id"]],
                                            lambda gv, fid=f["id"]: set_amount(
                                                fid, gv))

                        values_holder = ui.column().classes("w-full gap-0")

                        def draw_values() -> None:
                            values_holder.clear()
                            with values_holder:
                                # ui.column() doesn't stretch children to its
                                # full width by default, so without "w-full"
                                # here this grid shrink-wraps to its (much
                                # narrower) text content instead of matching
                                # the header row's columns above.
                                with ui.element("div").classes("w-full").style(
                                        "display:grid;gap:1px;"
                                        "background:var(--ph-line);"
                                        f"grid-template-columns:{grid_cols}"):
                                    # cost for the amount set above — cheaper
                                    # is better
                                    costs = {}
                                    for f in sel:
                                        p100 = price_per_100g(f)
                                        costs[f["id"]] = (
                                            p100 * state["amounts"][f["id"]] / 100
                                            if p100 is not None else None)
                                    known = [c for c in costs.values()
                                            if c is not None]
                                    best_cost = (min(known)
                                                if len(set(known)) > 1 else None)
                                    with cell():
                                        ui.label("Cost").classes("text-sm ph-muted")
                                    for f in sel:
                                        c = costs[f["id"]]
                                        is_best = (c is not None and
                                                  best_cost is not None and
                                                  abs(c - best_cost) < 1e-9)
                                        with cell(best=is_best):
                                            if c is None:
                                                ui.label("—").classes(
                                                    "ph-muted text-sm")
                                            else:
                                                value_label(fmt_price(c), is_best)

                                    # every nutrient, scaled to each food's
                                    # chosen amount — best per row highlighted
                                    # using the nutrient's own "more is
                                    # better"/"less is better" direction;
                                    # skipped when every food ties or the
                                    # direction is neutral ("target")
                                    for n in DISPLAY_NUTRIENTS:
                                        values = {
                                            f["id"]: (f[n.key] or 0) *
                                            state["amounts"][f["id"]] / 100
                                            for f in sel}
                                        distinct = len(set(
                                            round(v, 6) for v in values.values()))
                                        best_val = None
                                        if distinct > 1:
                                            if n.goal_dir == "min":
                                                best_val = max(values.values())
                                            elif n.goal_dir == "max":
                                                best_val = min(values.values())
                                        with cell():
                                            ui.label(n.label).classes(
                                                "text-sm ph-muted")
                                        for f in sel:
                                            v = values[f["id"]]
                                            is_best = (best_val is not None and
                                                      abs(v - best_val) < 1e-9)
                                            with cell(best=is_best):
                                                value_label(
                                                    f'{fmt(v, n.unit)} {n.unit}',
                                                    is_best)
                        refresh["values"] = draw_values
                        draw_values()
        draw()
