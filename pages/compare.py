"""Compare: nutrition (and price) for two or more foods, side by side."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..db import NutritionDB, price_per_100g
from ..nutrients import NUTRIENTS
from ..ui import fmt, fmt_price, food_square


def render(db: NutritionDB) -> None:
    with theme.page_shell("Compare", subtitle="Foods, side by side", active="foods"):
        foods = db.foods()
        by_id = {f["id"]: f for f in foods}
        options = {f["id"]: f'{f["name"]}{" (meal)" if f["is_meal"] else ""}'
                  for f in foods}
        state: dict = {"ids": []}

        with ui.row().classes("items-end gap-2 w-full no-wrap").style(
                "flex-wrap:wrap"):
            picker = ui.select(options, label="Add a food to compare",
                               with_input=True).props("outlined dense").classes(
                "grow").style("min-width:220px")

            def add_food() -> None:
                if not picker.value or picker.value in state["ids"]:
                    picker.value = None
                    return
                state["ids"].append(picker.value)
                picker.value = None
                draw()
            ui.button(icon="add", on_click=add_food).props(
                "round unelevated color=primary")

        table_area = ui.column().classes("w-full").style("margin-top:16px")

        def remove_food(food_id: int) -> None:
            state["ids"].remove(food_id)
            draw()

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
            with table_area:
                if len(state["ids"]) < 2:
                    with theme.card(pad=40):
                        with ui.column().classes("items-center w-full gap-2"):
                            ui.icon("compare_arrows").classes("text-5xl").style(
                                f"color:{theme.LINE}")
                            ui.label("Add at least two foods to compare").classes(
                                "ph-muted")
                            ui.label("The best value in each row is highlighted."
                                     ).classes("ph-muted text-xs")
                    return
                sel = [by_id[i] for i in state["ids"] if i in by_id]
                cols = len(sel)

                with ui.element("div").classes("w-full").style("overflow-x:auto"):
                    with ui.element("div").style(
                            "display:grid;gap:1px;background:var(--ph-line);"
                            "border-radius:14px;overflow:hidden;"
                            f"min-width:{170 + cols * 150}px;"
                            f"grid-template-columns:170px repeat({cols},1fr)"):

                        # header row: empty corner + one card per food
                        with cell():
                            pass
                        for f in sel:
                            with cell():
                                with ui.column().classes("items-center gap-1 w-full"):
                                    with ui.element("div").style("width:52px"):
                                        food_square(f, radius=12)
                                    ui.label(f["name"]).classes(
                                        "text-xs font-medium text-center").style(
                                        "line-height:1.2")
                                    ui.button(icon="close", on_click=(
                                        lambda fid=f["id"]: remove_food(fid))).props(
                                        "flat round dense size=sm color=grey-6")

                        # kcal per (each food's own) serving — informational, no highlight
                        with cell():
                            ui.label("kcal / serving").classes("text-sm ph-muted")
                        for f in sel:
                            kcal = f["energy_kcal"] * (f["serving_grams"] or 100) / 100
                            with cell():
                                value_label(f'{fmt(kcal, "kcal")} kcal', False)

                        # price per 100g — cheaper is better
                        prices = {f["id"]: price_per_100g(f) for f in sel}
                        known = [p for p in prices.values() if p is not None]
                        best_price = min(known) if len(set(known)) > 1 else None
                        with cell():
                            ui.label("Price / 100g").classes("text-sm ph-muted")
                        for f in sel:
                            p = prices[f["id"]]
                            is_best = (p is not None and best_price is not None
                                      and abs(p - best_price) < 1e-9)
                            with cell(best=is_best):
                                if p is None:
                                    ui.label("—").classes("ph-muted text-sm")
                                else:
                                    value_label(fmt_price(p), is_best)

                        # every nutrient, per 100g — best per row highlighted using
                        # the nutrient's own "more is better" / "less is better"
                        # direction; skipped when every food ties (nothing to
                        # highlight) or the direction is neutral ("target").
                        for n in NUTRIENTS:
                            values = {f["id"]: (f[n.key] or 0) for f in sel}
                            distinct = len(set(round(v, 6) for v in values.values()))
                            best_val = None
                            if distinct > 1:
                                if n.goal_dir == "min":
                                    best_val = max(values.values())
                                elif n.goal_dir == "max":
                                    best_val = min(values.values())
                            with cell():
                                ui.label(n.label).classes("text-sm ph-muted")
                            for f in sel:
                                v = values[f["id"]]
                                is_best = (best_val is not None
                                          and abs(v - best_val) < 1e-9)
                                with cell(best=is_best):
                                    value_label(f'{fmt(v, n.unit)} {n.unit}', is_best)
        draw()
