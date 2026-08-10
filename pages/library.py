"""Library: manage your food library and import from supermarkets."""
from __future__ import annotations

from nicegui import ui

from core import theme

from .. import importer
from ..db import NutritionDB
from ..nutrients import NUTRIENTS
from ..ui import fmt, subnav


def render(db: NutritionDB) -> None:
    with theme.shell("Nutrition", subtitle="Food library",
                     home_url="http://localhost:8000", accent="#e08a3c"):
        subnav("/library")

        with ui.row().classes("items-center justify-between w-full"):
            theme.section("Your foods")
            with ui.row().classes("gap-2"):
                ui.button("Import from supermarket", icon="shopping_cart",
                          on_click=lambda: _import_dialog(db, table.refresh)).props(
                    "no-caps outline color=primary")
                ui.button("Add food", icon="add",
                          on_click=lambda: _edit_dialog(db, None, table.refresh)).props(
                    "no-caps color=primary")

        @ui.refreshable
        def table() -> None:
            foods = db.foods()
            with ui.element("div").classes("ph-card p-4 w-full"):
                if not foods:
                    ui.label("No foods yet. Add one by hand or import from a "
                             "supermarket.").classes("ph-muted text-sm")
                    return
                for f in foods:
                    with ui.row().classes("items-center gap-3 w-full py-2").style(
                            "border-top:1px solid var(--ph-line)"):
                        with ui.column().classes("gap-0 grow"):
                            ui.label(f'{f["name"]}'
                                     f'{" · " + f["brand"] if f["brand"] else ""}'
                                     ).classes("text-sm")
                            ui.label(
                                f'per 100 g · {fmt(f["energy_kcal"], "kcal")} kcal · '
                                f'P {fmt(f["protein_g"], "g")} · '
                                f'C {fmt(f["carbs_g"], "g")} · '
                                f'F {fmt(f["fat_g"], "g")}'
                                + (f'  ·  {f["source"].upper()}'
                                   if f["source"] != "manual" else "")
                            ).classes("ph-muted text-xs ph-num")
                        ui.button(icon="edit",
                                  on_click=lambda fid=f["id"]: _edit_dialog(
                                      db, fid, table.refresh)).props(
                            "flat dense color=grey-7")
                        ui.button(icon="delete",
                                  on_click=lambda fid=f["id"]: (
                                      db.archive_food(fid), table.refresh(),
                                      ui.notify("Removed"))).props(
                            "flat dense color=grey-6")
        table()


def _nutrient_inputs(prefill: dict) -> dict:
    """Render the per-100g nutrient grid and return {key: input}."""
    inputs = {}
    with ui.grid(columns=2).classes("gap-2 w-full"):
        for n in NUTRIENTS:
            inputs[n.key] = ui.number(
                f"{n.label} ({n.unit})", value=prefill.get(n.key, 0),
                min=0, step=0.1).props("outlined dense")
    return inputs


def _edit_dialog(db: NutritionDB, food_id, on_saved) -> None:
    food = db.get_food(food_id) if food_id else {}
    with ui.dialog() as dialog, ui.element("div").classes("ph-card p-6").style(
            "width:560px;max-width:95vw"):
        ui.label("Edit food" if food_id else "New food").classes(
            "ph-display text-lg")
        ui.label("Values are per 100 g / 100 ml.").classes("ph-muted text-xs mb-2")
        name = ui.input("Name", value=food.get("name", "")).props(
            "outlined dense").classes("w-full")
        with ui.row().classes("gap-2 w-full"):
            brand = ui.input("Brand (optional)", value=food.get("brand", "")).props(
                "outlined dense").classes("grow")
            serving = ui.number("Default serving (g)",
                                value=food.get("serving_grams", 100),
                                min=0, step=5).props("outlined dense").classes("w-40")
        serving_label = ui.input("Serving label (e.g. slice, cup)",
                                 value=food.get("serving_label", "")).props(
            "outlined dense").classes("w-full")
        theme.section("Nutrition per 100 g")
        inputs = _nutrient_inputs(food)

        def _save():
            if not (name.value or "").strip():
                ui.notify("Give the food a name", type="warning")
                return
            data = {
                "name": name.value.strip(), "brand": brand.value or "",
                "source": food.get("source", "manual"),
                "product_id": food.get("product_id", ""),
                "serving_grams": serving.value or 100,
                "serving_label": serving_label.value or "",
                **{k: (inp.value or 0) for k, inp in inputs.items()},
            }
            db.upsert_food(data, food_id)
            ui.notify("Saved", type="positive")
            dialog.close()
            on_saved()

        with ui.row().classes("justify-end gap-2 w-full mt-4"):
            ui.button("Cancel", on_click=dialog.close).props("flat no-caps color=grey-7")
            ui.button("Save", icon="check", on_click=_save).props(
                "no-caps color=primary")
    dialog.open()


def _import_dialog(db: NutritionDB, on_saved) -> None:
    with ui.dialog() as dialog, ui.element("div").classes("ph-card p-6").style(
            "width:560px;max-width:95vw"):
        ui.label("Import from supermarket").classes("ph-display text-lg")
        ui.label("Searches Albert Heijn / Jumbo. Nutrition isn't available for "
                 "every product — you can edit anything before saving.").classes(
            "ph-muted text-xs mb-2")
        with ui.row().classes("gap-2 w-full items-end"):
            source = ui.select({"ah": "Albert Heijn", "jumbo": "Jumbo"},
                               value="ah", label="Store").props(
                "outlined dense").classes("w-40")
            query = ui.input("Search").props("outlined dense").classes("grow")
            ui.button("Search", icon="search",
                      on_click=lambda: _do_search()).props("no-caps color=primary")
        results = ui.column().classes("w-full gap-1 mt-2")

        def _do_search():
            results.clear()
            hits = importer.search(source.value, (query.value or "").strip())
            with results:
                if not hits:
                    ui.label("No results (or the store API couldn't be reached). "
                             "You can still add the food by hand.").classes(
                        "ph-muted text-sm")
                    return
                for h in hits:
                    with ui.row().classes("items-center gap-2 w-full py-1").style(
                            "border-top:1px solid var(--ph-line)"):
                        ui.label(f'{h["title"]}').classes("text-sm grow")
                        ui.button("Use", on_click=lambda hh=h: _pick(hh)).props(
                            "flat dense no-caps color=primary")

        def _pick(hit):
            res = importer.import_product(source.value, hit["id"],
                                          hit["title"], hit["brand"])
            for w in res.warnings:
                ui.notify(w, type="warning")
            dialog.close()
            # Hand off to the edit dialog, prefilled, so the user confirms/edits.
            prefill = {"name": res.name, "brand": res.brand, "source": res.source,
                       "product_id": res.product_id, "serving_grams": 100,
                       "serving_label": "", **res.values}
            _edit_prefilled(db, prefill, on_saved)

        with ui.row().classes("justify-end w-full mt-3"):
            ui.button("Close", on_click=dialog.close).props("flat no-caps color=grey-7")
    dialog.open()


def _edit_prefilled(db: NutritionDB, prefill: dict, on_saved) -> None:
    """Like the edit dialog but seeded from an import result (new food)."""
    with ui.dialog() as dialog, ui.element("div").classes("ph-card p-6").style(
            "width:560px;max-width:95vw"):
        ui.label("Confirm imported food").classes("ph-display text-lg")
        ui.label("Check the values (per 100 g) and save.").classes(
            "ph-muted text-xs mb-2")
        name = ui.input("Name", value=prefill.get("name", "")).props(
            "outlined dense").classes("w-full")
        brand = ui.input("Brand", value=prefill.get("brand", "")).props(
            "outlined dense").classes("w-full")
        theme.section("Nutrition per 100 g")
        inputs = _nutrient_inputs(prefill)

        def _save():
            if not (name.value or "").strip():
                ui.notify("Give the food a name", type="warning")
                return
            data = {"name": name.value.strip(), "brand": brand.value or "",
                    "source": prefill.get("source", "manual"),
                    "product_id": prefill.get("product_id", ""),
                    "serving_grams": 100, "serving_label": "",
                    **{k: (inp.value or 0) for k, inp in inputs.items()}}
            db.upsert_food(data, None)
            ui.notify("Saved to library", type="positive")
            dialog.close()
            on_saved()

        with ui.row().classes("justify-end gap-2 w-full mt-4"):
            ui.button("Cancel", on_click=dialog.close).props("flat no-caps color=grey-7")
            ui.button("Save", icon="check", on_click=_save).props(
                "no-caps color=primary")
    dialog.open()
