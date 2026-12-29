"""Library: products *and* meals (combinations of products); import from stores."""
from __future__ import annotations

import asyncio
import csv
import io
import os
from uuid import uuid4

from nicegui import run, ui

from nutrition import storage
from nutrition.core import config, theme

from .. import (chat, checkup, clock, foodsearch, importer, labels, mealchoice,
               photopick, scan)
from ..photo_crop import open_crop_picked
from ..portions import portions_of
from ..db import (LABEL_LENGTH, NutritionDB, display_name, price_per_100g, recipe_differs,
                  today_iso, values_differ, variation_label)
from ..nutrients import (ALCOHOL_DENSITY_G_PER_ML, ALCOHOL_KCAL_PER_G, BY_KEY,
                         CURRENCY, NUTRIENT_KEYS, NUTRIENTS, SODIUM_MG_PER_SALT_G,
                         salt_and_sodium, salt_differs)
from ..ui import (amount_buttons, barcode_dialog, browser_copies, photo_from_browser,
                  photo_in_background, confirm_dialog, fmt, fmt_price, food_picker_dialog,
                  food_square, food_thumb, portion_inputs, room_below, to_top_on_focus)

_IMPORT_TIMEOUT = 20  # seconds; a slow store can never freeze the app now


def render(db: NutritionDB) -> None:
    state = {"only": None,   # None | "product" | "meal" | "estimate"
             "term": ""}     # what is typed in the search field

    with theme.page_shell("Foods", subtitle="Products & meals", active="foods"):

        @ui.refreshable
        def grid() -> None:
            searching = bool(state["term"].strip())
            # searching: every variation too (still one query), so one is
            # found by its own name and shown as its own tile
            rows = db.foods(only=state["only"], include_variations=searching)
            foods = foodsearch.listed(rows) if searching else rows
            if foods and searching:
                foods, _ = foodsearch.rank(foods, state["term"], variations=rows)
                if not foods:
                    ui.label(f'Nothing called “{state["term"].strip()}” here.'
                             ).classes("ph-muted text-sm").style("padding:12px 2px")
                    return
            if not foods:
                with theme.card(pad=40):
                    with ui.column().classes("items-center w-full gap-2"):
                        ui.icon("photo_library").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        if state["only"]:
                            ui.label(f'No {state["only"]}s yet').classes("ph-muted")
                        else:
                            ui.label("No foods yet").classes("ph-muted")
                            ui.label("Add a product, build a meal, or import a "
                                     "product.").classes("ph-muted text-xs")
                return
            # auto-fill (not auto-fit): a search with two results keeps normal
            # sized tiles. min(): three across on a phone, wider on a desktop.
            with ui.element("div").classes("ph-grid w-full").style(
                    "grid-template-columns:repeat(auto-fill,"
                    "minmax(min(160px,26vw),1fr));gap:clamp(10px,3vw,18px)"):
                for f in foods:
                    is_meal = bool(f["is_meal"])
                    is_estimate = bool(f["is_estimate"])
                    with ui.element("div").classes("ph-lift").style(
                            "cursor:pointer;position:relative").on(
                            "click",
                            lambda fid=f["id"]: ui.navigate.to(f"/food/{fid}")
                            ).mark(f'foodtile-{f["id"]}'):
                        food_square(f, radius=14)
                        if is_meal:
                            with ui.element("div").classes("ph-food-tag").style(
                                    f"color:{theme.PURPLE}"):
                                ui.label("MEAL")
                            if f["stale"]:
                                def _recompute(fid=f["id"]):
                                    db.recompute_meal(fid)
                                    ui.notify("Nutrition recomputed", type="positive")
                                    grid.refresh()
                                with ui.element("div").style(
                                        "position:absolute;top:8px;right:8px;"
                                        f"background:{theme.NOTE_SOFT};border-radius:14px;"
                                        "padding:3px 8px;display:flex;"
                                        "align-items:center;gap:3px;cursor:pointer;"
                                        "box-shadow:0 1px 3px rgba(0,0,0,.25)").on(
                                        "click.stop", _recompute).tooltip(
                                        "An ingredient changed — tap to recompute "
                                        "nutrition"):
                                    ui.icon("warning", color="amber-9").style(
                                        "font-size:14px")
                                    ui.icon("refresh", color="amber-9").style(
                                        "font-size:14px")
                        elif is_estimate:
                            with ui.element("div").classes("ph-food-tag").style(
                                    f"color:{theme.NOTE}").tooltip(
                                    "A rough guess — excluded from leaderboards "
                                    "and Plan a day suggestions"):
                                ui.label("ESTIMATE")
                        else:
                            verified = bool(f["verified"])
                            standalone = bool(f["standalone"]
                                             if f["standalone"] is not None else 1)

                            def _toggle_standalone(fid=f["id"], cur=standalone):
                                db.set_standalone(fid, not cur)
                                grid.refresh()
                            with ui.element("div").style(
                                    "position:absolute;top:6px;left:6px;"
                                    f"background:{theme.SURFACE};border-radius:50%;width:24px;"
                                    "height:24px;display:flex;align-items:center;"
                                    "justify-content:center;cursor:pointer;"
                                    f"border:1px solid {theme.LINE}").on(
                                    "click.stop", _toggle_standalone).tooltip(
                                    "Eaten on its own — tap to mark meal-only"
                                    if standalone else
                                    "Meal-only — tap to mark as eaten on its own"):
                                ui.icon("restaurant" if standalone else
                                       "no_meals").style(
                                    f"color:{theme.PRIMARY if standalone else theme.MUTED};"
                                    "font-size:16px")
                            with ui.element("div").style(
                                    "position:absolute;top:6px;right:6px;"
                                    f"background:{theme.SURFACE};border-radius:50%;width:24px;"
                                    "height:24px;display:flex;align-items:center;"
                                    "justify-content:center;"
                                    f"border:1px solid {theme.LINE}").tooltip(
                                    "Checked" if verified else "Not checked yet"):
                                ui.icon("check_circle" if verified else
                                       "radio_button_unchecked").style(
                                    f"color:{theme.GOOD if verified else theme.MUTED};"
                                    "font-size:18px")
                        # A long name stays inside its tile on a phone: it may
                        # break after a slash ("speculaas/" "hagelslag"), which
                        # the browser won't do by itself, and a long word anywhere.
                        ui.label(display_name(f).replace("/", "/\u200b")).classes(
                            "text-sm font-medium").style(
                            "margin-top:6px;overflow-wrap:anywhere")
                        # "177 kcal/100 g" fits a phone's tile on one line. Should
                        # it not, it splits only after the "/" ("177 kcal/"
                        # "100 g"), never "100" from "g"; the price line likewise.
                        ui.label(f'{fmt(f["energy_kcal"], "kcal")}\u00a0kcal/\u200b'
                                 '100\u00a0g').classes("ph-muted text-xs ph-num")
                        p100 = price_per_100g(f)
                        if p100 is not None:
                            ui.label(f'{fmt_price(p100)}\u00a0/ 100\u00a0g').classes(
                                "ph-muted text-xs ph-num")

        actions = [
            ("Build a meal", "lunch_dining", lambda: _meal_dialog(db, None, grid.refresh)),
            ("Import product", "shopping_cart", lambda: _import_dialog(db, grid.refresh)),
            ("Scan barcode", "qr_code_scanner", lambda: scan_flow(
                db, lambda food: ui.navigate.to(f'/food/{food["id"]}'), grid.refresh)),
            ("Add estimate", "help_outline",
             lambda: _edit_dialog(db, None, grid.refresh, kind="estimate")),
            ("Import CSV", "upload_file", lambda: _csv_import_dialog(db, grid.refresh)),
            ("Compare foods", "compare_arrows", lambda: ui.navigate.to("/compare")),
            ("Export CSV", "download", lambda: ui.download(
                _export_foods_csv(db),
                f'nutrition-foods-{clock.today().isoformat()}.csv', "text/csv")),
        ]
        # Phone: one "Add product" button and a menu, so the foods themselves
        # start on the first screen (the seven tiles below took 1,300 px).
        with ui.row().classes("w-full gap-3 items-stretch no-wrap lt-sm"):
            theme.big_button("Add product", "add",
                             lambda: _edit_dialog(db, None, grid.refresh),
                             sub="A single food", bg=theme.PRIMARY, fg=theme.ON_PRIMARY,
                             icon_color=theme.ON_PRIMARY).style("flex:1 1 auto")
            ui.button(icon="qr_code_scanner", color=None, on_click=lambda: scan_flow(
                db, lambda food: ui.navigate.to(f'/food/{food["id"]}'),
                grid.refresh)).props(
                'unelevated aria-label="Scan barcode"').classes("ph-big").style(
                f"background:{theme.SURFACE};color:{theme.PRIMARY};"
                f"border:1px solid {theme.LINE};"
                "flex:0 0 auto;min-width:56px").mark("foods-scan")
            with ui.button(icon="more_horiz", color=None).props(
                    'unelevated aria-label="More actions"').classes("ph-big").style(
                    f"background:{theme.SURFACE};color:{theme.PRIMARY};"
                    f"border:1px solid {theme.LINE};"
                    "flex:0 0 auto;min-width:56px").mark("foods-more"):
                with ui.menu():
                    for label, icon, handler in actions:
                        with ui.menu_item(on_click=handler):
                            with ui.row().classes("items-center gap-3 no-wrap"):
                                ui.icon(icon).classes("text-xl").style(
                                    f"color:{theme.PRIMARY}")
                                ui.label(label)
        with ui.row().classes("w-full gap-4 gt-xs").style("flex-wrap:wrap"):
            theme.tile("Add product", "add",
                       lambda: _edit_dialog(db, None, grid.refresh),
                       sub="A single food", bg=theme.PRIMARY, fg=theme.ON_PRIMARY).style(
                "flex:1 1 200px;min-height:120px").mark("tile-addfood")
            theme.tile("Build a meal", "lunch_dining",
                       lambda: _meal_dialog(db, None, grid.refresh),
                       sub="Combine products").style(
                "flex:1 1 200px;min-height:120px").mark("tile-meal")
            theme.tile("Import product", "shopping_cart",
                       lambda: _import_dialog(db, grid.refresh),
                       sub="From supermarkets").style(
                "flex:1 1 200px;min-height:120px").mark("tile-import")
            theme.tile("Scan barcode", "qr_code_scanner",
                       lambda: scan_flow(db, lambda food: ui.navigate.to(
                           f'/food/{food["id"]}'), grid.refresh),
                       sub="With your phone's camera").style(
                "flex:1 1 200px;min-height:120px").mark("tile-scan")
            theme.tile("Import CSV", "upload_file",
                       lambda: _csv_import_dialog(db, grid.refresh),
                       sub="Bulk add from a file").style(
                "flex:1 1 200px;min-height:120px").mark("tile-import-csv")
            theme.tile("Compare foods", "compare_arrows",
                       lambda: ui.navigate.to("/compare"),
                       sub="Side by side").style(
                "flex:1 1 200px;min-height:120px").mark("tile-compare")
            theme.tile("Add estimate", "help_outline",
                       lambda: _edit_dialog(db, None, grid.refresh, kind="estimate"),
                       sub="Rough guess, eaten elsewhere").style(
                "flex:1 1 200px;min-height:120px").mark("tile-estimate")
            theme.tile("Export CSV", "download",
                       lambda: ui.download(
                           _export_foods_csv(db),
                           f'nutrition-foods-{clock.today().isoformat()}.csv',
                           "text/csv"),
                       sub="Back up your library").style(
                "flex:1 1 200px;min-height:120px").mark("tile-export-csv")

        _checkup(db.foods(include_variations=True))
        _salt_check(db)

        # Tapping the search brings it to the top of the screen, with the
        # foods under it (on a phone: above the keyboard).
        with room_below():
            search = to_top_on_focus(ui.input(placeholder="Search your foods…").props(
                "outlined dense rounded clearable debounce=200").classes(
                "w-full").style("max-width:520px").mark("foods-search"))
            search.on_value_change(lambda e: (state.update(term=e.value or ""),
                                              grid.refresh()))
            chips = ui.row().classes("gap-2 w-full").style("margin-top:2px")

            def draw_chips() -> None:
                chips.clear()
                with chips:
                    for value, label in [(None, "All"), ("product", "Products"),
                                         ("meal", "Meals"), ("estimate", "Estimates")]:
                        on = state["only"] == value
                        # color=None drops Quasar's default bg-primary/text-white
                        # classes (!important, would otherwise mask the custom
                        # background/color below regardless of selected state).
                        ui.button(label, color=None, on_click=lambda v=value: (
                            state.update(only=v), draw_chips(), grid.refresh())).props(
                            "unelevated no-caps "
                            f'aria-pressed={"true" if on else "false"}').style(
                            f"border-radius:12px;padding:0 14px;min-height:44px;"
                            f"background:{theme.PRIMARY_SOFT if on else theme.SURFACE};"
                            f"color:{theme.INK if on else theme.MUTED};"
                            f"border:1px solid {theme.PRIMARY if on else theme.LINE};"
                            f'{"font-weight:600;" if on else ""}').mark(
                            f'foods-only-{value or "all"}')
            draw_chips()
            grid()


# --- shared bits -------------------------------------------------------------
def _checkup(foods: list[dict]) -> None:
    """The library check (``checkup.findings``), folded away: foods whose
    values are worth another look, each opening its page."""
    found = checkup.findings(foods)
    if not found:
        return
    n = len({f.food_id for f in found})
    with ui.expansion(f"Worth a look: {n} food{'s' if n != 1 else ''}",
                      icon="fact_check").classes("w-full").style(
            f"border:1px solid {theme.LINE};border-radius:14px;max-width:520px"
            ).props("dense").mark("checkup"):
        ui.label("Values that don't add up, or a food that is in your library "
                 "twice. Usually a typo, or a per-portion number where per 100 g "
                 "was meant.").classes("ph-muted text-xs")
        for f in found:
            with ui.row().classes("ph-lift w-full items-baseline gap-2 no-wrap").style(
                    "cursor:pointer;padding:6px 4px;border-radius:10px").on(
                    "click", lambda fid=f.food_id: ui.navigate.to(f"/food/{fid}")
                    ).mark(f"checkup-{f.food_id}"):
                ui.label(f.name).classes("text-sm font-medium").style(
                    "flex:0 1 auto;overflow-wrap:anywhere")
                ui.label(f.what).classes("ph-muted text-xs grow")


def _salt_check(db: NutritionDB) -> None:
    """The foods whose salt and sodium say something else
    (``db.salt_to_check``), folded away until none are left. Per food he says
    which of the two is right and the other follows; or salt for all of them."""
    foods = db.salt_to_check()
    if not foods:
        return
    box = ui.expansion(icon="fact_check").classes("w-full").style(
        f"border:1px solid {theme.LINE};border-radius:14px;max-width:520px").props(
        "dense").mark("salt-check")

    def settle(ids: list[int], keep: str) -> None:
        db.settle_salt(ids, keep)
        foods[:] = [f for f in foods if f["id"] not in ids]
        ui.notify("Salt and sodium match now", type="positive")
        draw()                     # last: it removes the button that was tapped

    def ask_all() -> None:
        ids = [f["id"] for f in foods]
        confirm_dialog(
            "Is salt right for all of them?",
            f"The sodium of {len(ids)} food{'s' if len(ids) != 1 else ''} becomes salt × 400, "
            "on every day you logged them.",
            lambda: settle(ids, "salt_g"), confirm_label="Change sodium")

    def draw() -> None:
        box.set_visibility(bool(foods))
        box.set_text(f"Salt and sodium differ: {len(foods)} "
                     f"food{'s' if len(foods) != 1 else ''}")
        box.clear()
        with box:
            ui.label("1 g of salt is 400 mg of sodium. Tap the value that is right; "
                     "the other follows, on earlier days too.").classes("ph-muted text-xs")
            for f in foods:
                row(f)
            ui.button("Salt is right for all", icon="done_all", on_click=ask_all).props(
                "flat no-caps dense color=primary").style("margin-top:6px").mark("salt-all")

    def row(f: dict) -> None:
        sodium_as_salt = f["sodium_mg"] / SODIUM_MG_PER_SALT_G
        what = ("Logged just once" if f["is_custom"] else
                "An earlier version, on earlier days" if f["version_of"] else
                "No longer in your library, still in your log" if f["archived"] else "")
        with ui.column().classes("w-full").style(
                f"gap:4px;padding:8px 4px;border-top:1px solid {theme.LINE}").mark(
                f'salt-check-{f["id"]}'):
            name = ui.label(variation_label(f)).classes("text-sm font-medium").style(
                "overflow-wrap:anywhere")
            if not f["archived"]:
                name.classes("ph-lift").style("cursor:pointer").on(
                    "click", lambda: ui.navigate.to(f'/food/{f["id"]}'))
            ui.label((f"{what}. " if what else "") + "Per 100 g:").classes("ph-muted text-xs")
            with ui.row().classes("w-full gap-2"):
                for key, text in (
                        ("salt_g", f'Salt {f["salt_g"]:.2f} g'),
                        ("sodium_mg", f'Sodium {f["sodium_mg"]:.0f} mg '
                                      f"(= {sodium_as_salt:.2f} g salt)")):
                    ui.button(text, on_click=lambda k=key: settle([f["id"]], k)).props(
                        "outline no-caps color=primary").classes("ph-num").style(
                        "min-height:44px").mark(f'{key}-right-{f["id"]}')
    draw()


async def _save_upload(event) -> str:
    ext = os.path.splitext(event.file.name)[1].lower() or ".jpg"
    fname = f"{uuid4().hex}{ext}"
    await event.file.save(config.IMAGES_DIR / fname)
    return fname


async def _upload_with_bytes(event) -> tuple[str, bytes]:
    """An uploaded photo saved as for the food form (``_save_upload``: its
    name can become a food's ``image_path``), and its bytes, to send along."""
    fname = await _save_upload(event)
    return fname, (config.IMAGES_DIR / fname).read_bytes()


async def _fetch_via_browser(url: str) -> str | None:
    """The web photo at ``url`` fetched by this browser and written to the
    photo folder like an upload (``_save_upload``: ``upsert_food`` keeps it),
    returning its name; None when the browser can't have it either.

    Some store sites refuse the server's download (anti-bot protection) while
    their photo shows fine in an ``<img>``; the browser can then read it when
    the site allows that (``ui.photo_from_browser``)."""
    data = await photo_from_browser(url)
    ext = storage.photo_extension(data)
    if not ext:
        return None
    fname = f"{uuid4().hex}{ext}"
    config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    (config.IMAGES_DIR / fname).write_bytes(data)
    return fname


def _photo_chooser(db, food: dict, on_pick) -> None:
    """Choose a photo found online (``photopick.find``): from Open Food Facts
    (the product's own photos when it has a barcode from there, else front
    photos of products with its name) and freely licensed photos from the
    web. Claude's pick is marked and chosen first, with a switch to crop
    it to the product (photopick.py). ``on_pick(image_path)`` (may be async)
    gets the chosen photo, stored like an upload; nothing changes before
    "Use this photo"."""
    code = str(food.get("product_id") or "") if food.get("source") == "off" else ""
    query = photopick.query(food)
    state = {"photos": [], "loading": True, "error": None, "chosen": None,
             "pick": None, "thinking": False, "crop": True}
    with ui.dialog() as dialog, ui.card().style(
            "width:min(560px,94vw);border-radius:18px;padding:16px"):
        ui.label("Choose a photo").classes("ph-display text-xl")
        ui.label(("Photos of this product on Open Food Facts" if code else
                  f"Photos of “{query}” from Open Food Facts")
                 + " and free photo sites (Openverse, Wikimedia Commons)"
                 ).classes("ph-muted text-xs")
        body = ui.column().classes("w-full gap-2").mark("chooser")
        with ui.row().classes("w-full justify-end gap-2").style("margin-top:6px"):
            ui.button("Cancel", on_click=dialog.close).props("flat no-caps color=grey-7")
            use_button = ui.button("Use this photo", icon="check", on_click=lambda: use()
                                   ).props("unelevated no-caps color=primary").mark(
                "chooser-use")

    def claudes() -> object | None:
        made = state["pick"]
        return made if made is not None and made.index is not None else None

    def choose(i: int) -> None:
        state["chosen"] = i
        draw()

    def draw() -> None:
        if body.is_deleted:
            return
        body.clear()
        use_button.set_enabled(state["chosen"] is not None)
        with body:
            if state["loading"]:
                with ui.row().classes("items-center gap-2"):
                    ui.spinner(size="sm", color="primary")
                    ui.label("Looking online…").classes("ph-muted text-sm")
                return
            if not state["photos"]:
                ui.label("The photo sites didn't answer: " + state["error"]
                         if state["error"] else
                         "No photos of this food were found online.").classes(
                    "text-sm").mark("chooser-none")
                ui.label("You can take one yourself, or leave it: the tile then "
                         "shows its emoji.").classes("ph-muted text-xs")
                return
            made = claudes()
            with ui.element("div").classes("w-full").style(
                    "display:grid;grid-template-columns:repeat(3,1fr);gap:8px"):
                for i, photo in enumerate(state["photos"]):
                    on = state["chosen"] == i
                    with ui.element("div").style(
                            "position:relative;aspect-ratio:1;border-radius:12px;"
                            f"overflow:hidden;cursor:pointer;background:{theme.TRACK};"
                            f"outline:3px solid {theme.PRIMARY if on else 'transparent'};"
                            "outline-offset:-3px").on(
                            "click", lambda i=i: choose(i)).mark(f"chooser-photo-{i}"):
                        ui.image(photo["thumb"]).props("fit=contain").style(
                            "width:100%;height:100%")
                        if made is not None and made.index == i:
                            ui.label("Claude's pick").classes(
                                "text-xs font-semibold").style(
                                f"position:absolute;left:6px;top:6px;background:{theme.PRIMARY};"
                                f"color:{theme.ON_PRIMARY};border-radius:8px;padding:1px 7px").mark(
                                "chooser-claude")
                        if photo.get("title"):
                            ui.label(photo["title"]).classes("text-xs").style(
                                "position:absolute;left:0;right:0;bottom:0;padding:2px 6px;"
                                "background:rgba(0,0,0,.55);color:white;white-space:nowrap;"
                                "overflow:hidden;text-overflow:ellipsis")
            if state["thinking"]:
                with ui.row().classes("items-center gap-2"):
                    ui.spinner(size="xs", color="primary")
                    ui.label("Claude is picking the best one…").classes("ph-muted text-xs")
            elif made is not None and made.why:
                ui.label(f"Claude: {made.why}").classes("ph-muted text-xs")
            elif state["pick"] is not None and state["pick"].error == photopick.NONE_FITS:
                ui.label("None of these looks like this food to Claude; choose one "
                         "yourself, take one, or leave it: the tile then shows its emoji."
                         ).classes("ph-muted text-xs").mark("chooser-none-fits")
            elif state["pick"] is not None and state["pick"].index is None and \
                    state["pick"].error not in ("no key", ""):
                ui.label("Claude couldn't pick one this time; choose one yourself."
                         ).classes("ph-muted text-xs").mark("chooser-no-pick")
            if state["chosen"] is not None:
                photo = state["photos"][state["chosen"]]
                where = {"off": "Open Food Facts", "openverse": "Openverse",
                         "commons": "Wikimedia Commons"}.get(photo.get("source"), "")
                credit = " · ".join(x for x in (photo.get("credit"), where) if x)
                if credit:
                    ui.label(f"Photo: {credit}").classes("ph-muted text-xs").style(
                        "overflow-wrap:anywhere").mark("chooser-credit")
            if made is not None and made.box is not None and state["chosen"] == made.index:
                ui.switch("Crop to the product", value=state["crop"],
                          on_change=lambda e: state.update(crop=bool(e.value))).props(
                    "dense color=primary").classes("text-sm").mark("chooser-crop")

    async def use() -> None:
        i = state["chosen"]
        if i is None:
            return
        made = claudes()
        box = (made.box if made is not None and made.index == i and state["crop"]
               else None)
        use_button.disable()
        try:
            path = await run.io_bound(photopick.prepare, state["photos"][i], box)
        except ValueError as problem:
            ui.notify(f"Couldn't use that photo: {problem}", type="warning")
            use_button.enable()
            return
        dialog.close()
        done = on_pick(path)
        if asyncio.iscoroutine(done):
            await done

    async def load() -> None:
        found = await photopick.find(db, food, pick_it=False)
        state.update(photos=found.photos, error=found.error, loading=False)
        state["thinking"] = bool(state["photos"]) and chat.available()
        draw()
        if not state["thinking"]:
            return
        made = await photopick.pick(db, query or "this food", state["photos"])
        state.update(pick=made, thinking=False)
        if made.index is not None and state["chosen"] is None:
            state["chosen"] = made.index
        draw()

    draw()
    dialog.open()
    with body:
        ui.timer(0.05, load, once=True)


def _photo_picker(current: dict, lookup=None, db=None):
    """The photo part of a form. ``lookup()``: the food as typed so far
    (name, brand, source, product_id); with ``db`` it offers "Find a photo
    online" (``_photo_chooser``). Tapping the photo crops it; like any choice
    here, the crop is kept only when the form is saved."""
    with ui.element("div").classes("w-full"):
        holder = ui.element("div").classes("w-full")
        # outside ``holder``: a redraw must not take an open crop dialog along
        crop_holder = ui.element("div")

    def crop() -> None:
        def cropped(name: str) -> None:
            current.update(image_path=name)
            if not holder.is_deleted:
                draw()
        crop_holder.clear()
        with crop_holder:
            open_crop_picked(current.get("image_path", ""), cropped)

    def use_url(value: str):
        value = (value or "").strip()
        if not value:
            return
        if not value.startswith(("http://", "https://")):
            ui.notify("Enter a full image URL (starting with http:// or https://)",
                      type="warning")
            return
        current.update(image_path=value)
        draw()

    tried: set[str] = set()     # web addresses this form already had the browser fetch

    async def keep_copy(url: str) -> None:
        """A photo that is a web address (an import, a pasted link) gets the
        app's own copy by itself, fetched by this browser: a store's site may
        refuse the server. If that fails too, the server tries once more when
        the food is saved."""
        if url in tried:
            return
        tried.add(url)
        fname = await _fetch_via_browser(url)
        # the form may have closed, or got another photo, during the fetch
        if fname and not holder.is_deleted and current.get("image_path") == url:
            current.update(image_path=fname)
            draw()

    def draw():
        holder.clear()
        with holder:
            shown = current.get("image_path", "")
            if (shown.startswith(("http://", "https://")) and shown not in tried
                    and browser_copies()):
                ui.timer(0.1, lambda url=shown: keep_copy(url), once=True)
            # The photo and the buttons side by side when they fit; in a
            # narrower dialog (a phone) the buttons wrap to below the photo.
            # Without that the row squeezed the photo away and pushed the
            # buttons past the dialog's edge: Quasar's uploader is 320px wide.
            with ui.row().classes("items-center gap-3 w-full"):
                with ui.element("div").style(
                        "width:96px;flex:none;position:relative") as photo:
                    food_square({"image_path": current.get("image_path", ""),
                                 "name": current.get("name", "?"),
                                 "icon": current.get("icon", "")})
                    if shown:
                        photo.style("cursor:pointer").props(
                            'role="button" tabindex="0" aria-label="Crop photo"').on(
                            "click", crop).on("keydown.enter", crop).mark("picker-crop")
                        with ui.element("div").style(
                                "position:absolute;right:4px;bottom:4px;width:24px;"
                                "height:24px;border-radius:50%;background:rgba(0,0,0,.55);"
                                "color:white;display:flex;align-items:center;"
                                "justify-content:center"):
                            ui.icon("crop").classes("text-sm")
                with ui.column().classes("gap-2").style("flex:1 1 240px;min-width:0"):
                    async def handle_photo(e):
                        current.update(image_path=await _save_upload(e))
                        draw()
                    ui.upload(auto_upload=True, max_files=1,
                              on_upload=handle_photo).props(
                        'accept="image/*" flat label="Choose photo"').style(
                        "width:100%")
                    if lookup is not None and db is not None:
                        def from_off() -> None:
                            food = lookup()
                            if not (food.get("name") or "").strip() and not (
                                    food.get("source") == "off" and food.get("product_id")):
                                ui.notify("Give it a name first", type="warning")
                                return

                            def chosen(path: str) -> None:
                                current.update(image_path=path)
                                if not holder.is_deleted:
                                    draw()
                            _photo_chooser(db, food, chosen)
                        ui.button("Find a photo online", icon="image_search",
                                  on_click=from_off).props(
                            "flat no-caps dense color=primary").style(
                            "align-self:flex-start;margin-top:-4px").mark(
                            "photo-from-off")
                    with ui.row().classes("gap-2 w-full no-wrap items-center"):
                        url_input = ui.input(
                            placeholder="or paste an image URL…").props(
                            "outlined dense").classes("grow")
                        ui.button(icon="link",
                                  on_click=lambda: use_url(url_input.value)).props(
                            "flat dense round color=grey-7").mark("photo-link")
                    if current.get("image_path"):
                        ui.button("Remove photo", icon="close",
                                  on_click=lambda: (current.update(image_path=""),
                                                    draw())).props(
                            "flat dense no-caps color=grey-7")
    draw()


def parse_decimal(text: str | None) -> float:
    """Parse a user-typed number, accepting '.' or ',' as the decimal separator."""
    text = (text or "").strip().replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return 0.0


def _sanity_warnings(v: dict[str, float]) -> list[str]:
    """Soft, non-blocking checks — a subset can't legitimately exceed its whole."""
    msgs = []
    if v["sugar_g"] > v["carbs_g"] + 0.5:
        msgs.append("Sugar is more than total carbs")
    if v["saturated_g"] > v["fat_g"] + 0.5:
        msgs.append("Saturated fat is more than total fat")
    if salt_differs(v["salt_g"], v["sodium_mg"]):
        msgs.append("Salt and sodium don't match (1 g salt = 400 mg sodium)")
    expected_kcal = (v["protein_g"] * 4 + v["carbs_g"] * 4 + v["fat_g"] * 9
                     + v.get("alcohol_g", 0) * ALCOHOL_KCAL_PER_G)
    if v["energy_kcal"] > 0 and expected_kcal > 0:
        if abs(v["energy_kcal"] - expected_kcal) > expected_kcal * 0.3 + 30:
            sources = ("protein/carbs/fat/alcohol" if v.get("alcohol_g", 0) > 0
                      else "protein/carbs/fat")
            msgs.append(f"Calories look inconsistent with {sources}")
    return msgs


def _nutrient_inputs(prefill: dict) -> dict:
    """One input per nutrient except alcohol, which has its own ABV% field
    (see _abv_input) instead of a raw grams box."""
    inputs = {}
    with ui.grid(columns=2).classes("gap-2 w-full"):
        for n in NUTRIENTS:
            if n.key == "alcohol_g":
                continue
            value = prefill.get(n.key, 0) or 0
            inputs[n.key] = ui.input(f"{n.label} ({n.unit})", value=f"{value:g}").props(
                "outlined dense inputmode=decimal").classes("ph-num")
    return inputs


def _link_salt_and_sodium(inputs: dict, then=None) -> None:
    """Salt and sodium are one value in two units: change either box and the
    other follows when he leaves it. Leaving a box he did not change changes
    nothing. The boxes may be per any amount, the ratio is the same.
    ``then()`` runs after either is left."""
    keys = ("salt_g", "sodium_mg")

    def typed() -> dict[str, float]:
        return {k: parse_decimal(inputs[k].value) for k in keys}
    seen = typed()

    def follow(key: str) -> None:
        now = typed()
        if now[key] != seen[key]:
            other = keys[1 - keys.index(key)]
            now = salt_and_sodium(**{**now, other: 0.0})
            inputs[other].value = f"{now[other]:g}"
        seen.update(now)
        if then:
            then()

    for key in keys:
        inputs[key].on("blur", lambda _e, k=key: follow(k))


def _abv_input(prefill: dict):
    """The sole way alcohol is entered: ABV%, straight off the label —
    converted to the grams-of-pure-alcohol-per-100ml the app actually
    stores and totals (ethanol's density ≈ 0.789 g/ml) via ``abv_grams``
    below, so nobody has to do that math or see a raw grams field."""
    alcohol_prefill = prefill.get("alcohol_g", 0) or 0
    ui.label("Alcohol").classes("ph-muted text-xs").style("margin-top:6px")
    return ui.number(
        value=(round(alcohol_prefill / ALCOHOL_DENSITY_G_PER_ML, 2)
              if alcohol_prefill else None),
        placeholder="ABV %, e.g. 5", min=0, step=0.1).props(
        "outlined dense suffix=%").classes("w-32 ph-num")


def abv_grams(abv_input) -> float:
    return float(abv_input.value or 0) * ALCOHOL_DENSITY_G_PER_ML


def _label_reader(db, on_reading):
    """The "Read a label" button of the food form: take or choose a photo of
    the nutrition table, have Claude read it (``labels.read``), and hand a
    good ``labels.Reading`` to ``on_reading``. Only shown when there is an
    API key. Returns the note under it, which the form fills in afterwards."""
    if not chat.available():
        return ui.label().classes("hidden")

    async def read(event) -> None:
        data = await event.file.read()
        picker.reset()                      # so the same photo can be picked again
        note = ui.notification("Reading the label…", spinner=True, timeout=None)
        try:
            reading = await labels.read(db, data)
        finally:
            note.dismiss()
        if reading.error or not reading.values:
            ui.notify(reading.error or "Nothing could be read from the photo.",
                      type="warning", multi_line=True)
            return
        on_reading(reading)
        ui.notify("Read. Check the values before you save.", type="positive")

    # The picker itself stays hidden; the button opens it in the browser, so
    # the phone still counts it as your tap and shows the camera.
    picker = ui.upload(auto_upload=True, max_files=1, on_upload=read,
                       max_file_size=25_000_000).props(
        'accept="image/*"').classes("hidden").mark("label-upload")
    with ui.row().classes("items-center gap-2 w-full no-wrap").style("margin-top:2px"):
        ui.button("Read a label", icon="photo_camera").props(
            "outline no-caps dense color=primary").style(
            "flex:0 0 auto;padding:2px 10px").on(
            "click", js_handler=f"() => runMethod({picker.id}, 'pickFiles', [])").mark(
            "label-read")
        ui.label("A photo of the nutrition table: Claude fills in the values "
                 "below, for you to check.").classes("ph-muted text-xs")
    note = ui.label().classes("text-xs").style(f"color:{theme.NOTE}").mark("label-note")
    note.set_visibility(False)
    return note


# --- product form ------------------------------------------------------------
def _food_form(db, dialog, food_id, prefill, on_saved, title, *,
               kind: str = "product", group_id: int | None = None,
               on_id=None) -> None:
    """The form for one food: ``food_id`` None makes a new one from
    ``prefill``. ``on_saved()`` runs after a save; ``on_id(food_id)`` too,
    with the saved food's id, when given."""
    is_estimate = kind == "estimate"
    with ui.element("div").classes("ph-card").style(
            "width:94vw;max-width:460px;max-height:88vh;overflow-y:auto;padding:20px"):
        with ui.row().classes("items-center justify-between w-full"):
            ui.label(title).classes("ph-display text-2xl")
            ui.button(icon="close", on_click=dialog.close).props(
                "flat round dense color=dark")
        estimate_hint = ui.label().classes("ph-muted text-xs").style(
            "margin-top:-4px")

        current = {"image_path": prefill.get("image_path", ""),
                   "name": prefill.get("name", ""), "icon": prefill.get("icon") or ""}
        _photo_picker(current, db=db, lookup=lambda: {
            # as typed so far: name and brand are filled in below
            "name": name.value, "brand": brand.value,
            "source": prefill.get("source", "manual"),
            "product_id": prefill.get("product_id", "")})

        name = ui.input("Name", value=prefill.get("name", "")).props(
            "outlined dense").classes("w-full")
        icon = ui.input("Emoji (shown when there is no photo)",
                        value=prefill.get("icon") or "").props(
            "outlined dense maxlength=16").classes("w-full").mark("food-icon")
        name.on_value_change(lambda e: current.update(name=e.value))
        with ui.row().classes("gap-2 w-full no-wrap"):
            brand = ui.input("Brand", value=prefill.get("brand", "")).props(
                "outlined dense").classes("grow")
            serving = ui.number("Serving (g)",
                                value=prefill.get("serving_grams", 100), min=0,
                                step=5).props("outlined dense").classes("w-32")
        serving_label = ui.input("Serving name (slice, cup…)",
                                 value=prefill.get("serving_label", "")).props(
            "outlined dense").classes("w-full")

        ui.label("Price paid (optional)").classes("ph-muted text-xs").style(
            "margin-top:6px")
        with ui.row().classes("items-center gap-2 w-full no-wrap"):
            price = ui.number("Price", value=prefill.get("price", 0) or 0, min=0,
                              step=0.01).props(
                f"outlined dense prefix={CURRENCY}").classes("grow")
            ui.label("for").classes("ph-muted text-xs")
            price_grams = ui.number(value=prefill.get("price_grams", 0) or
                                    prefill.get("serving_grams", 100), min=0,
                                    step=5).props("outlined dense suffix=g").classes(
                "w-28")
        price_hint = ui.label().classes("ph-muted text-xs")

        def refresh_price_hint() -> None:
            p100 = price_per_100g({"price": price.value or 0,
                                   "price_grams": price_grams.value or 0})
            price_hint.set_text(f"= {fmt_price(p100)} / 100 g" if p100 else "")
        price.on("blur", lambda _e: refresh_price_hint())
        price_grams.on("blur", lambda _e: refresh_price_hint())
        refresh_price_hint()

        ui.label("Nutrients").classes("ph-muted text-xs").style("margin-top:6px")
        label_note = _label_reader(db, lambda reading: fill_from_label(reading))
        with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                "margin-top:2px"):
            ui.label("Amounts below are per").classes("ph-muted text-sm")
            basis_input = ui.number(value=100, min=1, step=10).props(
                "outlined dense").classes("w-24 ph-num")
            ui.label("g / ml").classes("ph-muted text-sm")
        ui.label("So you can type a label's numbers straight in, even if it's "
                 "not per 100 g — e.g. switch this to 120 for a label that "
                 "only gives amounts per 120 g.").classes("ph-muted text-xs")
        inputs = _nutrient_inputs(prefill)
        warnings_box = ui.column().classes("w-full gap-1").style("margin-top:4px")

        def basis() -> float:
            return float(basis_input.value or 0) or 100.0

        def raw(key: str) -> float:
            """The value as typed, in per-``basis()`` units."""
            return parse_decimal(inputs[key].value)

        def value(key: str) -> float:
            """The value converted to the food's stored per-100g/ml basis."""
            return raw(key) / basis() * 100.0

        abv_input = _abv_input(prefill)

        def refresh_warnings() -> None:
            warnings_box.clear()
            msgs = _sanity_warnings({**{k: value(k) for k in inputs},
                                    "alcohol_g": abv_grams(abv_input)})
            with warnings_box:
                for msg in msgs:
                    with ui.row().classes("items-center gap-1 no-wrap"):
                        ui.icon("warning", color="amber-8").classes("text-sm")
                        ui.label(msg).classes("text-xs").style(f"color:{theme.NOTE}")
        abv_input.on("blur", lambda _e: refresh_warnings())

        _link_salt_and_sodium(inputs, refresh_warnings)
        for key, inp in inputs.items():
            if key not in ("salt_g", "sodium_mg"):
                inp.on("blur", lambda _e: refresh_warnings())
        basis_input.on("blur", lambda _e: refresh_warnings())
        refresh_warnings()

        def fill_from_label(reading: labels.Reading) -> None:
            """The values read from a photo of the label, into this form.
            Name, brand and portion only where the form has none yet; the
            nutrients always (per 100 g). Nothing is saved."""
            v = reading.values
            if v["name"] and not (name.value or "").strip():
                name.value = v["name"]
            if v["brand"] and not (brand.value or "").strip():
                brand.value = v["brand"]
            if reading.serving_given:
                serving.value = v["serving_grams"]
                if v["serving_label"] and not (serving_label.value or "").strip():
                    serving_label.value = v["serving_label"]
            basis_input.value = 100
            for key, box in inputs.items():
                box.value = f'{v[key]:g}'
            alcohol = v.get("alcohol_g") or 0
            abv_input.value = round(alcohol / ALCOHOL_DENSITY_G_PER_ML, 2) if alcohol else None
            refresh_warnings()
            missing = [BY_KEY[k].label.lower() for k in reading.missing]
            label_note.set_text(
                "Filled in from the photo. Check every value against the label "
                "before you save."
                + (f" Not on the label, or not readable: {', '.join(missing)} "
                   "(set to 0)." if missing else ""))
            label_note.set_visibility(True)

        estimate_cb = ui.checkbox("This is just an estimate",
                                  value=is_estimate).style("margin-top:6px")
        verified_cb = ui.checkbox("I've checked this product's data",
                                  value=bool(prefill.get("verified", 0)))
        standalone_cb = ui.checkbox(
            "I eat this on its own (not just as part of a meal)",
            value=bool(prefill.get("standalone", 1)))

        def refresh_estimate() -> None:
            now_estimate = bool(estimate_cb.value)
            verified_cb.visible = not now_estimate
            standalone_cb.visible = not now_estimate
            estimate_hint.set_text(
                "A rough guess at something you ate elsewhere — won't "
                "appear in leaderboards or be suggested in Plan a day."
                if now_estimate else "")
        estimate_cb.on_value_change(lambda _e: refresh_estimate())
        refresh_estimate()

        def save():
            if not (name.value or "").strip():
                ui.notify("Give the food a name", type="warning")
                return
            data = {"name": name.value.strip(), "brand": brand.value or "",
                    "source": prefill.get("source", "manual"),
                    "product_id": prefill.get("product_id", ""),
                    "serving_grams": serving.value or 100,
                    "serving_label": serving_label.value or "",
                    "image_path": current["image_path"], "is_meal": 0,
                    "icon": icon.value or "",
                    "is_estimate": int(estimate_cb.value),
                    "verified": 0 if estimate_cb.value else int(verified_cb.value),
                    "standalone": 1 if estimate_cb.value else int(standalone_cb.value),
                    "price": price.value or 0, "price_grams": price_grams.value or 0,
                    # A food logged just once stays one when edited on its page.
                    "is_custom": int(prefill.get("is_custom") or 0),
                    # A grouped food's group_id stays whatever it already
                    # was (editing a variation's nutrients never un-groups
                    # it); a brand-new food joins ``group_id`` if that was
                    # passed in (adding a variation to a product), else None.
                    "group_id": prefill.get("group_id") if food_id else group_id,
                    **{k: value(k) for k in inputs},
                    "alcohol_g": abv_grams(abv_input)}

            def write(from_day: str | None = None) -> None:
                saved_id = db.upsert_food(data, food_id, from_day=from_day)
                if not food_id and not data.get("image_path"):
                    photo_in_background(db, saved_id)        # a new food, no photo
                ui.notify("Saved", type="positive")
                dialog.close()
                on_saved()
                if on_id:
                    on_id(saved_id)

            if food_id and values_differ(prefill, data):
                today = today_iso()
                days = db.earlier_days(food_id, today)
                if days:
                    _ask_which_days(data["name"], days, write, today, meal=False)
                    return
            write()

        theme.big_button("Save", "check", save,
                         bg=theme.PRIMARY, fg=theme.ON_PRIMARY, icon_color=theme.ON_PRIMARY).mark("food-save")
        if food_id:
            def do_delete() -> None:
                db.archive_variation(food_id)
                dialog.close()
                on_saved()
                ui.notify("Removed")

            def confirm_delete() -> None:
                word = "estimate" if estimate_cb.value else "product"
                confirm_dialog(f"Delete this {word}?",
                               f'"{name.value or "This " + word}" will be '
                               "removed from your library.", do_delete)
            ui.button("Delete", icon="delete", on_click=confirm_delete).props(
                "flat no-caps color=negative").classes("w-full")


def _edit_dialog(db, food_id, on_saved, kind: str | None = None,
                 group_id: int | None = None,
                 copy_image_from: int | None = None) -> None:
    """``copy_image_from`` defaults a brand-new variation's photo to
    another food's current one (typically the food it's a new variation
    of) — nutrients/name/etc. still start blank, only the photo carries
    over, on the assumption a new variation more often than not looks the
    same until you've got a real photo of it."""
    prefill = db.get_food(food_id) if food_id else {}
    if food_id is None and copy_image_from is not None:
        source = db.get_food(copy_image_from)
        if source:
            prefill = {**prefill, "image_path": source["image_path"]}
    if kind is None:
        kind = "estimate" if (prefill or {}).get("is_estimate") else "product"
    word = "estimate" if kind == "estimate" else "product"
    if food_id is None and group_id is not None:
        title = f'New variation of {db.get_product(group_id)["name"]}'
    else:
        title = f'{"Edit" if food_id else "New"} {word}'
    with ui.dialog().props("persistent") as dialog:
        _food_form(db, dialog, food_id, prefill or {}, on_saved, title,
                   kind=kind, group_id=group_id)
    dialog.open()


def _ask_which_days(name: str, days: int, write, today: str, *, meal: bool) -> None:
    """Saving a change to a food or meal that is already in the log: ask
    whether the earlier days change too. ``write(from_day)`` saves; with
    ``today`` the days before it keep what they had. For a food, fixing a
    mistake comes first; for a meal, a new recipe does."""
    what = "recipe" if meal else "values"
    with ui.dialog() as ask, ui.element("div").classes("ph-card").style(
            "width:90vw;max-width:400px;padding:20px"):
        ui.label("Change earlier days too?").classes("ph-display text-xl")
        ui.label(f'{name} is in your log on {days} '
                 f'{"day" if days == 1 else "days"} before today.').classes(
            "ph-muted text-sm").style("margin-top:4px")

        def option(label: str, note: str, from_day: str | None, marker: str,
                   first: bool) -> None:
            with ui.column().classes("w-full gap-1").style("margin-top:14px"):
                ui.button(label, on_click=lambda: (ask.close(), write(from_day))).props(
                    ("unelevated" if first else "outline")
                    + " no-caps color=primary").classes("w-full").mark(marker)
                ui.label(note).classes("ph-muted text-xs")

        fix = ("Fix a mistake",
               f"Every day uses the new {what}, the earlier days too.",
               None, "change-every-day")
        new = (("The recipe changed" if meal else "The product changed"),
               f"From today on. The earlier days keep the old {what}"
               + ("." if meal else ", also the price."),
               today, "change-from-today")
        for i, (label, note, from_day, marker) in enumerate(
                (new, fix) if meal else (fix, new)):
            option(label, note, from_day, marker, first=i == 0)
        with ui.row().classes("w-full justify-end").style("margin-top:12px"):
            ui.button("Cancel", on_click=ask.close).props("flat no-caps color=grey-7")
    ask.open()


# --- meal builder ------------------------------------------------------------
def _part_row(label: str, part: dict, food_for, on_remove, *, remove_label: str,
              remove_mark: str, grams_mark: str, size: int, before=None) -> None:
    """One food under an ingredient in the meal builder (a choice, or what
    comes along with an option): a line with its name and a cross, and under
    it its amount for the whole recipe in grams and portions. ``before``
    draws something at the start of that second line."""
    with ui.row().classes("items-center gap-2 w-full no-wrap"):
        ui.label(label).classes("ph-muted text-xs")
        food_thumb(part, size=size, radius=10)
        ui.label(variation_label(part)).classes("text-sm grow").style(
            "overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0")
        ui.button(icon="close", on_click=on_remove).props(
            f'flat round dense color=grey-6 aria-label="{remove_label}"').mark(remove_mark)
    # wraps on a narrow phone rather than squeezing "With…" or the amounts
    with ui.row().classes("items-end gap-2 w-full justify-end").style("flex-wrap:wrap"):
        if before:
            before()
            ui.element("div").classes("grow")
        serving = float(part.get("serving_grams")
                        or (food_for(part["food_id"]) or {}).get("serving_grams") or 100)
        grams_input, _ = portion_inputs(serving, part["grams"],
                                        lambda g: part.update(grams=g))
        grams_input.mark(grams_mark)


def _with_button(db, option: dict, food_for, redraw, *, mark: str) -> None:
    """"With…": add a food that comes along whenever this option (an
    ingredient's own food, or one of its choices) is picked, boter with
    hagelslag. It starts at as many of its portions as the option has of its
    own."""
    extras = option.setdefault("extras", [])
    name = variation_label(option)

    def picked(food: dict) -> None:
        if food["id"] in {option["food_id"], *(x["food_id"] for x in extras)}:
            ui.notify("That one is already there", type="warning")
            return
        own = food_for(option["food_id"]) or {}
        extras.append({
            "food_id": food["id"], "name": food["name"],
            "group_name": food.get("group_name"),
            "image_path": food.get("image_path", ""),
            "serving_grams": food.get("serving_grams"),
            "grams": mealchoice.default_choice_grams(
                float(option["grams"] or 0),
                float(option.get("serving_grams") or own.get("serving_grams") or 0),
                float(food.get("serving_grams") or 0))})
        redraw()

    ui.button("+ With…", on_click=lambda: food_picker_dialog(
        db, db.foods(only="product"), picked, title=f"Always with {name}")).props(
        f'flat no-caps dense no-wrap color=primary aria-label="Add what comes with {name}"'
        ).classes("text-xs").style("flex-shrink:0").mark(f"add-extra-{mark}")


def _extra_rows(option: dict, food_for, redraw, *, mark: str) -> None:
    """What comes along with an option, each with its amount and a cross."""
    extras = option.setdefault("extras", [])
    with ui.column().classes("w-full").style("gap:2px;padding-left:24px"):
        for x, extra in enumerate(extras):
            _part_row("with", extra, food_for,
                      lambda x=x: (extras.pop(x), redraw()),
                      remove_label=f'Remove {variation_label(extra)}',
                      remove_mark=f"remove-extra-{mark}-{x}",
                      grams_mark=f"extra-grams-{mark}-{x}", size=24)


def _choice_rows(db, comp: dict, food_for, redraw, *, mark: str) -> None:
    """Under an ingredient in the meal builder: its choices, other foods it
    can be when the meal is logged (see ``mealchoice``), each with its own
    amount for the whole recipe and a cross, and "Add a choice". A new choice
    starts at as many of its portions as the ingredient has of its own. Once
    it has choices: a name for them all together ("Beleg"; ``label``, may stay
    empty), "Pick one or more" (``multi``: kaas, tomaat and kip
    together) and, for the ingredient and each choice, "With…": what always
    comes along with it (boter with hagelslag)."""
    choices = comp.setdefault("choices", [])
    with ui.column().classes("w-full").style(
            "gap:2px;padding:0 0 6px 32px").mark(f"choices-{mark}"):
        if choices:
            ui.input("Name of these choices", value=comp.get("label") or "",
                     placeholder='e.g. "Brood", "Beleg"',
                     on_change=lambda e: comp.update(label=e.value or "")).props(
                f"outlined dense maxlength={LABEL_LENGTH}").classes("w-full").mark(
                f"label-{mark}")
            with ui.row().classes("items-center w-full no-wrap justify-between"):
                ui.switch("Pick one or more", value=bool(comp.get("multi")),
                          on_change=lambda e: comp.update(multi=bool(e.value))).props(
                    "dense").classes("text-xs").mark(f"multi-{mark}")
                _with_button(db, comp, food_for, redraw, mark=f"{mark}-own")
            _extra_rows(comp, food_for, redraw, mark=f"{mark}-own")
        for k, ch in enumerate(choices):
            _part_row("or", ch, food_for, lambda k=k: (choices.pop(k), redraw()),
                      remove_label="Remove this choice",
                      remove_mark=f"remove-choice-{mark}-{k}",
                      grams_mark=f"choice-grams-{mark}-{k}", size=28,
                      before=lambda ch=ch, k=k: _with_button(
                          db, ch, food_for, redraw, mark=f"{mark}-{k}"))
            _extra_rows(ch, food_for, redraw, mark=f"{mark}-{k}")

        def picked(food: dict) -> None:
            taken = {comp["food_id"], *(x["food_id"] for x in choices)}
            if food["id"] in taken:
                ui.notify("That one is already there", type="warning")
                return
            part = food_for(comp["food_id"]) or {}
            choices.append({
                "food_id": food["id"], "name": food["name"],
                "group_name": food.get("group_name"),
                "image_path": food.get("image_path", ""),
                "serving_grams": food.get("serving_grams"),
                "grams": mealchoice.default_choice_grams(
                    float(comp["grams"] or 0), float(part.get("serving_grams") or 0),
                    float(food.get("serving_grams") or 0)),
                "extras": []})
            redraw()

        ui.button("Add a choice", icon="add", on_click=lambda: food_picker_dialog(
            db, db.foods(only="product"), picked,
            title=f"Instead of {variation_label(comp)}")).props(
            "flat no-caps dense color=primary").classes("text-xs").style(
            "align-self:flex-start").mark(f"add-choice-{mark}")


def _meal_dialog(db, meal_id, on_saved, *, group_id: int | None = None,
                 copy_components_from: int | None = None,
                 prefill: dict | None = None, on_id=None) -> None:
    """``group_id`` tags a brand-new meal (``meal_id`` is None) as another
    variation of an existing meal-product. ``copy_components_from``
    prefills the ingredient list from another meal's current recipe —
    used when starting that new variation, so a recipe that only swaps
    one ingredient ("beef instead of turkey") doesn't mean rebuilding the
    whole thing from scratch; you just edit or replace the one row.
    ``prefill``: a new meal as the assistant proposed it (``name``,
    ``serving_label``, ``recipe_portions``, ``components`` [{food_id,
    grams}]); nothing is saved until Save. ``on_id`` is called with the
    saved meal's id."""
    meal = db.get_food(meal_id) if meal_id else dict(prefill or {})
    # working list of components: {food_id, grams, name, image_path}
    comps = []
    copy_source = None
    if meal_id:
        comps = [{**c, **opts} for c, opts in
                 zip(db.meal_components(meal_id), db.meal_choices(meal_id))]
    elif copy_components_from:
        comps = [{**c, **opts} for c, opts in
                 zip(db.meal_components(copy_components_from),
                     db.meal_choices(copy_components_from))]
        copy_source = db.get_food(copy_components_from)
    elif prefill:
        found = db.get_foods([c["food_id"] for c in prefill.get("components", [])])
        comps = [{**found[c["food_id"]], "food_id": c["food_id"],
                  "grams": float(c["grams"])}
                 for c in prefill.get("components", []) if c["food_id"] in found]
    # The recipe as saved, to tell on Save whether it changed.
    saved_recipe = [dict(c) for c in comps] if meal_id else []
    # A brand-new variation defaults to the source meal's current photo
    # (until you set your own) — same reasoning as _edit_dialog's
    # copy_image_from.
    current = {"image_path": meal.get("image_path")
                            or (copy_source or {}).get("image_path", ""),
               "name": meal.get("name", "")}

    products = db.foods(only="product")
    prod_options = {p["id"]: display_name(p) for p in products}
    prod_by_id = {p["id"]: p for p in products}
    _variant_cache: dict[int, dict | None] = {}

    def food_for(fid: int) -> dict | None:
        """A food by id — ``prod_by_id`` only knows about products' default
        variants; a specific non-default variation already added as an
        ingredient falls back to a direct lookup here."""
        if fid in prod_by_id:
            return prod_by_id[fid]
        if fid not in _variant_cache:
            _variant_cache[fid] = db.get_food(fid)
        return _variant_cache[fid]

    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style(
            "width:94vw;max-width:480px;max-height:90vh;overflow-y:auto;padding:20px"):
        if meal_id is None and group_id is not None:
            title = f'New variation of {db.get_product(group_id)["name"]}'
        else:
            title = "Edit meal" if meal_id else "New meal"
        with ui.row().classes("items-center justify-between w-full"):
            ui.label(title).classes("ph-display text-2xl")
            ui.button(icon="close", on_click=dialog.close).props(
                "flat round dense color=dark")
        ui.label("A meal is a combination of products. Its nutrition is the sum "
                 "of its parts.").classes("ph-muted text-xs")

        if meal.get("stale"):
            with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                    f"background:{theme.NOTE_SOFT};border-radius:12px;padding:8px 10px;"
                    "margin-top:6px"):
                ui.icon("warning", color="amber-9").classes("text-lg")
                ui.label("An ingredient has changed since this meal's nutrition "
                         "was last calculated.").classes("text-xs grow").style(
                    f"color:{theme.NOTE}")
                ui.button("Recompute", icon="refresh", on_click=lambda: (
                    db.recompute_meal(meal_id),
                    ui.notify("Nutrition recomputed", type="positive"),
                    dialog.close(), on_saved())).props(
                    "unelevated no-caps dense color=amber-9")

        _photo_picker(current)
        name = ui.input("Meal name", value=meal.get("name", "")).props(
            "outlined dense").classes("w-full")
        name.on_value_change(lambda e: current.update(name=e.value))

        # "portion" is just the internal fallback when nothing's been typed —
        # don't show that literal word back to the user as if it were a
        # real answer.
        _label_val = meal.get("serving_label") or ""
        if _label_val == "portion":
            _label_val = ""
        with ui.row().classes("items-end gap-2 w-full no-wrap"):
            serving_label = ui.input(
                "What's one portion called?", value=_label_val,
                placeholder='e.g. "plate", "bowl", "wrap"').props(
                "outlined dense").classes("grow")
            portions_count = ui.number(
                "Portions this makes", value=float(meal.get("recipe_portions")
                                                   or 1),
                min=1, step=1).props("outlined dense").classes("w-36")
            portions_count.on_value_change(lambda e: preview.refresh())
        ui.label('However much this recipe makes — e.g. if the ingredients '
                 'below are for 3 plates, set this to 3 so "1 portion" means '
                 "one plate, not the whole batch.").classes(
            "ph-muted text-xs")

        ui.label("Ingredients").classes("ph-muted text-xs").style("margin-top:8px")

        @ui.refreshable
        def comp_list() -> None:
            if not comps:
                ui.label("No ingredients yet — add some below.").classes(
                    "ph-muted text-sm")
                return
            for i, c in enumerate(comps):
                with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                        "border-top:1px solid var(--ph-line);padding:6px 0"):
                    food_thumb(c, size=40)
                    ui.label(variation_label(c)).classes("text-sm grow").style(
                        "overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
                        "min-width:0")

                    def _on_grams(gv: float, idx=i) -> None:
                        comps[idx].update(grams=gv)
                        preview.refresh()
                    serving = (food_for(c["food_id"]) or {}).get(
                        "serving_grams", 100)
                    portion_inputs(serving, c["grams"], _on_grams)

                    ui.button(icon="close", on_click=lambda idx=i: (
                        comps.pop(idx), comp_list.refresh(), preview.refresh())).props(
                        "flat round dense color=grey-6")
                _choice_rows(db, c, food_for, comp_list.refresh, mark=str(i))
            ui.label("A choice is another food an ingredient can be: when you log "
                     "the meal, you pick which one you had (or several, with "
                     "Pick one or more). With… adds what always comes along with "
                     "one, like butter with sprinkles.").classes(
                "ph-muted text-xs").style("margin-top:2px")
        comp_list()

        with ui.column().classes("w-full gap-2").style("margin-top:6px"):
            sel = ui.select(prod_options, label="Product", with_input=True).props(
                "outlined dense").classes("w-full")
            variant_sel = ui.select({}, label="Variation").props(
                "outlined dense").classes("w-full")
            variant_sel.style("display:none")

            def chosen_food_id() -> int | None:
                """The specific variation to use as the ingredient — the
                variation picker's choice when it's showing, else whichever
                product is picked in ``sel`` (its default variant)."""
                if variant_sel.value is not None:
                    return variant_sel.value
                return sel.value

            def cur_serving() -> float:
                p = food_for(chosen_food_id())
                return float((p or {}).get("serving_grams") or 100)

            with ui.row().classes("items-end gap-2 w-full no-wrap"):
                grams = ui.number("Grams", value=100, min=0, step=5).props(
                    "outlined dense suffix=g").classes("w-24 ph-num")
                portions = ui.number("Portions", value=1, min=0, step=0.25).props(
                    "outlined dense").classes("w-24 ph-num")

                def set_amount(*, g: float | None = None,
                               p: float | None = None) -> None:
                    serving = cur_serving()
                    if p is not None:
                        g = round(p * serving, 1)
                    grams.value = g
                    portions.value = portions_of(g or 0, serving)

                # Synced live (on_value_change), not on "blur"/"change": a
                # deferred commit event fires at essentially the same moment
                # as clicking "+" right after typing an amount, which can
                # race the click and add the ingredient with a stale grams
                # value (needing a second click to pick up the real one).
                grams.on_value_change(lambda e: set_amount(g=float(e.value or 0)))
                portions.on_value_change(lambda e: set_amount(p=float(e.value or 0)))

                def pending_comp() -> dict | None:
                    """The chosen ingredient — the picked product, or the
                    picked variation of it — with whatever amount is
                    currently set, if it hasn't been added to ``comps`` yet."""
                    p = food_for(chosen_food_id())
                    if not p:
                        return None
                    return {"food_id": p["id"], "grams": float(grams.value or 0),
                            "name": p["name"], "group_name": p.get("group_name"),
                            "image_path": p["image_path"]}

                def add_comp():
                    comp = pending_comp()
                    if not comp:
                        ui.notify("Pick a product", type="warning")
                        return
                    comps.append(comp)
                    sel.value = None
                    variant_sel.set_options({}, value=None)
                    variant_sel.style("display:none")
                    comp_list.refresh()
                    preview.refresh()
                ui.button(icon="add", on_click=add_comp).props(
                    "round unelevated color=primary")

            quick_row = ui.row().classes("gap-2 w-full").style(
                "display:none;flex-wrap:wrap")
            with quick_row:
                amount_buttons(lambda: float(grams.value or 0), cur_serving,
                               lambda g: set_amount(g=g), dense=True)

            def on_sel_change(e):
                p = prod_by_id.get(e.value)
                if p:
                    variants = db.product_variations(p["group_id"]) if p["group_id"] else []
                    if len(variants) > 1:
                        variant_sel.set_options(
                            {v["id"]: v["name"] for v in variants}, value=p["id"])
                        variant_sel.style("display:block")
                    else:
                        variant_sel.set_options({}, value=None)
                        variant_sel.style("display:none")
                    set_amount(p=1)
                    quick_row.style("display:flex")
                else:
                    variant_sel.set_options({}, value=None)
                    variant_sel.style("display:none")
                    quick_row.style("display:none")
            sel.on_value_change(on_sel_change)
            variant_sel.on_value_change(lambda e: set_amount(p=1))

        @ui.refreshable
        def preview() -> None:
            total_g = sum(c["grams"] for c in comps)
            tot = {k: 0.0 for k in NUTRIENT_KEYS}
            cost = 0.0
            cost_known = bool(comps)
            for c in comps:
                p = food_for(c["food_id"])
                if not p:
                    cost_known = False
                    continue
                f = c["grams"] / 100.0
                for k in NUTRIENT_KEYS:
                    tot[k] += (p[k] or 0) * f
                p100 = price_per_100g(p)
                if p100 is None:
                    cost_known = False
                else:
                    cost += p100 * f
            with theme.card(pad=14, cls="w-full"):
                ui.label("Meal total").classes("ph-muted text-xs")
                ui.label(f'{tot["energy_kcal"]:.0f} kcal · {total_g:.0f} g').classes(
                    "ph-num text-lg")
                ui.label(f'P {fmt(tot["protein_g"], "g")} · '
                         f'C {fmt(tot["carbs_g"], "g")} · '
                         f'F {fmt(tot["fat_g"], "g")} · '
                         f'Fiber {fmt(tot["fiber_g"], "g")}').classes(
                    "ph-muted text-xs ph-num")
                if cost_known:
                    ui.label(f'≈ {fmt_price(cost)} total').classes(
                        "ph-muted text-xs ph-num")
                portions_val = portions_count.value or 1
                if portions_val > 1:
                    ui.label(f'= {tot["energy_kcal"] / portions_val:.0f} kcal · '
                             f'{total_g / portions_val:.0f} g per portion '
                             f'({portions_val:g} portions)').classes(
                        "ph-num text-xs").style(f"color:{theme.PRIMARY}")
                elif comps:
                    ui.label("Add prices to ingredients to see a meal cost"
                             ).classes("ph-muted text-xs")
        with ui.column().classes("w-full").style("margin-top:10px"):
            preview()

        def save():
            if not (name.value or "").strip():
                ui.notify("Give the meal a name", type="warning")
                return
            # A product picked but never explicitly added with "+" (e.g. you
            # set its amount and went straight for Save) still counts.
            comp = pending_comp()
            if comp:
                comps.append(comp)
                sel.value = None
            if not comps:
                ui.notify("Add at least one ingredient", type="warning")
                return

            def write(from_day: str | None = None) -> None:
                saved_id = db.save_meal(name.value.strip(), current["image_path"], comps,
                                        meal_id, (serving_label.value or "").strip(),
                                        portions=portions_count.value or 1,
                                        group_id=group_id, from_day=from_day)
                ui.notify("Meal saved", type="positive")
                dialog.close()
                on_saved()
                if on_id:
                    on_id(saved_id)

            if meal_id and recipe_differs(saved_recipe, comps):
                today = today_iso()
                days = db.earlier_days(meal_id, today)
                if days:
                    _ask_which_days(name.value.strip(), days, write, today, meal=True)
                    return
            write()

        theme.big_button("Save meal", "check", save,
                         bg=theme.PURPLE, fg=theme.ON_SIGNAL, icon_color=theme.ON_SIGNAL).mark("meal-save")
        if meal_id:
            def do_delete() -> None:
                db.archive_variation(meal_id)
                dialog.close()
                on_saved()
                ui.notify("Removed")
            ui.button("Delete meal", icon="delete",
                      on_click=lambda: confirm_dialog(
                          "Delete this meal?",
                          f'"{meal.get("name", "This meal")}" will be removed from '
                          "your library.", do_delete)).props(
                "flat no-caps color=negative").classes("w-full")
    dialog.open()


# --- supermarket import (runs off the event loop; never freezes the UI) ------
def scan_flow(db, on_food, on_saved=None) -> None:
    """Scan (or type) a barcode and end up with a food: ``on_food(food)`` gets
    the food from your library when the code is already there, or the new one
    after you confirmed what was found about it (``scan.look_up``: Open Food
    Facts, else Albert Heijn's label, else Claude's estimate). ``on_saved`` is
    called when a food was added."""
    async def found(code: str) -> None:
        existing = db.food_by_product_id("off", code)
        if existing:
            on_food(existing)
            return
        note = ui.notification(f"Looking up {code}…", spinner=True, timeout=None)

        def progress(text: str) -> None:
            note.message = text
        try:
            got = await scan.look_up(db, code, progress=progress)
        finally:
            note.dismiss()
        for text, kind in got.notes:
            ui.notify(text, type=kind, multi_line=True, timeout=12000, close_button=True)
        prefill = got.prefill

        def saved() -> None:
            if on_saved:
                on_saved()
            new = db.food_by_product_id("off", code)
            if new:
                on_food(new)

        with ui.dialog().props("persistent") as form:
            _food_form(db, form, None, prefill, saved, "Confirm scanned food",
                       kind="estimate" if got.estimate else "product")
        form.open()

    barcode_dialog(found)


def _import_dialog(db, on_saved, *, search: str = "", on_id=None) -> None:
    """Search a store and import a product into the food form. ``search``:
    start with this already searched for (from the add sheet). ``on_id``:
    called with the new food's id once its form is saved."""
    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style(
            "width:94vw;max-width:520px;max-height:88vh;overflow-y:auto;padding:20px"):
        with ui.row().classes("items-center justify-between w-full"):
            ui.label("Import product").classes("ph-display text-2xl")
            ui.button(icon="close", on_click=dialog.close).props(
                "flat round dense color=dark")
        with ui.row().classes("gap-2 w-full no-wrap items-center"):
            source = ui.select({"off": "Lidl",
                                "ah": "Albert Heijn", "jumbo": "Jumbo"},
                               value="off").props("outlined dense").classes("w-52")
            query = ui.input(placeholder="Search a product…", value=search).props(
                "outlined dense rounded").classes("grow")
        results = ui.element("div").classes("w-full")

        async def do_search():
            store = {"off": "Lidl", "ah": "Albert Heijn",
                     "jumbo": "Jumbo"}.get(source.value, source.value.upper())
            results.clear()
            with results:
                spinner_row = ui.row().classes("items-center gap-2").style(
                    "padding:10px 0")
                with spinner_row:
                    ui.spinner(size="sm")
                    ui.label(f"Searching {store}…").classes(
                        "ph-muted text-sm")
            try:
                res = await asyncio.wait_for(
                    run.io_bound(importer.search, source.value,
                                 (query.value or "").strip()),
                    timeout=_IMPORT_TIMEOUT)
            except asyncio.TimeoutError:
                res = None
            except Exception as exc:  # noqa: BLE001
                res = {"hits": [], "error": f"{type(exc).__name__}: {exc}"}
            results.clear()
            with results:
                if res is None:
                    ui.label(f"{store} didn’t respond in time. Try again, switch "
                             "stores, or add the food by hand.").classes(
                        "ph-muted text-sm").style("padding:8px 0")
                    return
                if res["error"]:
                    ui.label(f"{store} couldn’t be searched — {res['error']}. "
                             "Try again, switch stores, or add the food by hand."
                             ).classes("text-sm").style(
                        f"color:{theme.WARN};padding:8px 0")
                    return
                hits = res["hits"]
                if not hits:
                    ui.label(f"No matches on {store}. You can still add the food "
                             "by hand.").classes("ph-muted text-sm").style(
                        "padding:8px 0")
                    return
                for h in hits:
                    with ui.element("div").classes("ph-card ph-lift w-full").style(
                            "padding:8px;cursor:pointer;margin-top:8px").on(
                            "click", lambda hh=h: pick(hh)):
                        with ui.row().classes("items-center gap-3 no-wrap w-full"):
                            food_thumb({"image_path": h.get("image", ""),
                                        "name": h["title"]}, size=48)
                            ui.label(h["title"]).classes("text-sm grow")
                            ui.icon("add_circle").style(f"color:{theme.PRIMARY}")

        query.on("keydown.enter", do_search)
        theme.big_button("Search", "search", do_search)

        async def pick(hit):
            note = ui.notification(f'Fetching {hit["title"]}…', spinner=True,
                                   timeout=None)
            try:
                res = await asyncio.wait_for(
                    run.io_bound(importer.import_product, source.value, hit["id"],
                                 hit["title"], hit["brand"], hit.get("image", "")),
                    timeout=_IMPORT_TIMEOUT)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                note.dismiss()
                ui.notify("Couldn’t fetch that product — add it by hand instead.",
                          type="warning")
                return
            note.dismiss()
            for w in res.warnings:
                ui.notify(w, type="warning")
            dialog.close()
            prefill = {"name": importer.own_name(res.name, res.brand),
                       "brand": res.brand, "source": res.source,
                       "product_id": res.product_id, "serving_grams": 100,
                       "serving_label": "", "image_path": res.image, **res.values,
                       **({"price": res.price, "price_grams": res.price_grams}
                          if res.price else {})}
            with ui.dialog().props("persistent") as d2:
                _food_form(db, d2, None, prefill, on_saved, "Confirm imported food",
                           on_id=on_id)
            d2.open()
    dialog.open()
    if search.strip():
        ui.timer(0.1, do_search, once=True)


# --- CSV import ----------------------------------------------------------------
# Column headers are matched case-insensitively; several common spellings map to
# the same field so exports from other trackers/spreadsheets tend to just work.
_CSV_META_ALIASES = {
    "name": "name", "product": "name", "product name": "name",
    "food": "name", "food name": "name",
    "brand": "brand", "manufacturer": "brand",
    "serving_grams": "serving_grams", "serving": "serving_grams",
    "serving_g": "serving_grams", "serving (g)": "serving_grams",
    "serving size": "serving_grams", "portion": "serving_grams",
    "serving_label": "serving_label", "serving name": "serving_label",
    "portion name": "serving_label",
    "image_path": "image_path", "image": "image_path", "image_url": "image_path",
    "image url": "image_path", "photo": "image_path", "photo url": "image_path",
    "price": "price", "price_grams": "price_grams", "price (g)": "price_grams",
    "price for (g)": "price_grams", "price grams": "price_grams",
}
_CSV_NUTRIENT_SYNONYMS = {
    "energy_kcal": ["calories", "kcal", "energy"],
    "protein_g": ["protein"],
    "carbs_g": ["carbs", "carbohydrates", "carbohydrate"],
    "sugar_g": ["sugar", "sugars"],
    "fat_g": ["fat"],
    "saturated_g": ["saturated fat", "saturated", "sat fat"],
    "fiber_g": ["fiber", "fibre"],
    "sodium_mg": ["sodium"],
    "salt_g": ["salt"],
}


def _csv_header_map() -> dict[str, str]:
    """Lowercase, stripped header text -> canonical field key."""
    m = dict(_CSV_META_ALIASES)
    for n in NUTRIENTS:
        m[n.key.lower()] = n.key
        m[n.label.lower()] = n.key
        m[f"{n.label.lower()} ({n.unit})"] = n.key
    for key, synonyms in _CSV_NUTRIENT_SYNONYMS.items():
        for s in synonyms:
            m[s] = key
    return m


def _export_foods_csv(db: NutritionDB) -> str:
    """Every active food — every product variation, every meal, every
    estimate — as a CSV backup/export, one row per food."""
    foods = db.foods(include_variations=True)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["name", "brand", "type", "serving_grams", "serving_label",
                      "price", "price_grams", *NUTRIENT_KEYS])
    for f in foods:
        kind = "meal" if f["is_meal"] else ("estimate" if f["is_estimate"] else "product")
        writer.writerow([variation_label(f), f["brand"], kind, f["serving_grams"],
                         f["serving_label"], f["price"], f["price_grams"],
                         *[f[k] for k in NUTRIENT_KEYS]])
    return buf.getvalue()


def _csv_template() -> str:
    header = ["name", "brand", "serving_grams", "serving_label", "image_url",
              "price", "price_grams", *NUTRIENT_KEYS]
    example = ["Peanut butter", "Calvé", 15, "tbsp",
               "https://example.com/peanut-butter.jpg", 2.49, 350,
               588, 22, 20, 6, 50, 10, 0, 6, 400, 1.0]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerow(example)
    return buf.getvalue()


def _parse_csv(text: str) -> tuple[list[dict], list[str]]:
    """Return (rows ready for db.upsert_food, notes about skipped/ignored bits)."""
    header_map = _csv_header_map()
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["The file has no header row."]

    resolved, unknown = {}, []
    for h in reader.fieldnames:
        key = header_map.get((h or "").strip().lower())
        if key:
            resolved[h] = key
        elif (h or "").strip():
            unknown.append(h)
    if "name" not in resolved.values():
        return [], ['No "name" column found — add one so each row has a product name.']

    rows: list[dict] = []
    notes: list[str] = []
    for i, raw in enumerate(reader, start=2):  # header is row 1
        row = {resolved[h]: v for h, v in raw.items() if h in resolved}
        name = (row.get("name") or "").strip()
        if not name:
            notes.append(f"Row {i}: skipped — no name")
            continue
        image = (row.get("image_path") or "").strip()
        if image and not image.startswith(("http://", "https://")):
            notes.append(f'Row {i} ("{name}"): image URL ignored — must start '
                        "with http:// or https://")
            image = ""
        data = {
            "name": name,
            "brand": (row.get("brand") or "").strip(),
            "serving_grams": parse_decimal(row.get("serving_grams")) or 100,
            "serving_label": (row.get("serving_label") or "").strip(),
            "image_path": image, "source": "csv", "is_meal": 0,
            "price": parse_decimal(row.get("price")),
            "price_grams": parse_decimal(row.get("price_grams")),
            **{k: parse_decimal(row.get(k)) for k in NUTRIENT_KEYS},
        }
        rows.append(data)
    if unknown:
        label = "column" if len(unknown) == 1 else "columns"
        notes.append(f"Ignored unrecognised {label}: {', '.join(unknown)}")
    return rows, notes


def _csv_import_dialog(db, on_saved) -> None:
    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style(
            "width:94vw;max-width:520px;max-height:88vh;overflow-y:auto;padding:20px"):
        with ui.row().classes("items-center justify-between w-full"):
            ui.label("Import from CSV").classes("ph-display text-2xl")
            ui.button(icon="close", on_click=dialog.close).props(
                "flat round dense color=dark")
        ui.label("One row per product, nutrients per 100 g / 100 ml. An "
                 "image_url column is optional.").classes("ph-muted text-sm")
        with ui.row().classes("items-center gap-1 no-wrap"):
            ui.button("Download template", icon="download",
                      on_click=lambda: ui.download(
                          _csv_template(), "food_template.csv", "text/csv")).props(
                "flat no-caps dense color=primary").style("padding-left:0")
            ui.button("Generate one with AI", icon="auto_awesome",
                      on_click=_prompt_generator_dialog).props(
                "flat no-caps dense color=primary")

        state: dict = {"rows": []}
        result_box = ui.column().classes("w-full gap-2").style("margin-top:8px")

        def do_import() -> None:
            for row in state["rows"]:
                db.upsert_food(row)
            ui.notify(f'Imported {len(state["rows"])} product'
                      f'{"s" if len(state["rows"]) != 1 else ""}', type="positive")
            dialog.close()
            on_saved()

        async def handle_upload(e) -> None:
            result_box.clear()
            try:
                text = await e.file.text("utf-8-sig")
            except UnicodeDecodeError:
                with result_box:
                    ui.label("Couldn’t read that file as text — is it a .csv?"
                             ).classes("text-sm").style(f"color:{theme.WARN}")
                return
            rows, notes = _parse_csv(text)
            state["rows"] = rows
            with result_box:
                if rows:
                    plural = "s" if len(rows) != 1 else ""
                    ui.label(f"{len(rows)} product{plural} ready to import."
                             ).classes("text-sm font-medium")
                    preview = ", ".join(r["name"] for r in rows[:5])
                    if len(rows) > 5:
                        preview += f" … and {len(rows) - 5} more"
                    ui.label(preview).classes("ph-muted text-xs")
                for note in notes:
                    ui.label(note).classes("text-xs").style(f"color:{theme.WARN}")
                if rows:
                    plural = "s" if len(rows) != 1 else ""
                    theme.big_button(f"Import {len(rows)} product{plural}", "check",
                                     do_import, bg=theme.PRIMARY, fg=theme.ON_PRIMARY,
                                     icon_color=theme.ON_PRIMARY)

        ui.upload(auto_upload=True, max_files=1, on_upload=handle_upload).props(
            'accept=".csv" flat label="Choose CSV file"').classes(
            "w-full").style("margin-top:8px")
    dialog.open()


# --- AI prompt generator (writes a CSV-import prompt, no AI call happens here) --
def _prompt_csv_columns() -> list[tuple[str, str]]:
    """(column, description) pairs, in the exact order the CSV importer expects."""
    cols = [
        ("name", "product name, in Dutch"),
        ("brand", "brand/manufacturer — leave empty unless the brand meaningfully "
                  "changes the product (see rule below)"),
        ("serving_grams", "a typical single serving/portion size, in grams"),
        ("serving_label", 'a short label for that serving, e.g. "stuk", "plak", '
                          '"glas"'),
        ("image_url", "a direct link to as simple an image as possible — ideally a "
                      "plain icon/illustration on a transparent background (PNG), "
                      "not a photo. Leave empty if you can't find one."),
    ]
    cols += [(n.key, f"{n.label.lower()} per 100 g / 100 ml, in {n.unit}")
             for n in NUTRIENTS]
    return cols


def _build_import_prompt(products_text: str) -> str:
    items = [p.strip() for p in products_text.split(",") if p.strip()]
    columns = _prompt_csv_columns()
    header = ",".join(c for c, _ in columns)
    col_lines = "\n".join(f"- {c}: {desc}" for c, desc in columns)
    product_lines = "\n".join(f"- {p}" for p in items)
    return f"""Generate a CSV file for importing groceries into a nutrition-tracking app.

Output ONLY the CSV (no explanation, no markdown code fence). One row per \
product. The header row must be exactly:
{header}

Column meanings:
{col_lines}

Naming: rewrite each product name into "Base (Modifier)" style — the main \
product first, a distinguishing type/variety in parentheses after it, both \
capitalized. For example "scharrel ei" becomes "Ei (Scharrel)". Keep names \
in Dutch.

Brand: some items below are written as "Product - Store/brand". Only put \
that in the brand column if the brand genuinely matters for the product \
(e.g. a specific branded item, or a variety like free-range/organic that \
varies meaningfully by seller). If the product is generic and would be \
essentially the same regardless of where it's bought (e.g. a bell pepper, \
a banana), leave brand empty even though a store was mentioned — that's \
just where I happened to buy it.

Nutrition values: use realistic, typical values per 100 g / 100 ml for \
each product (Dutch food composition data such as NEVO/Voedingscentrum, or \
general nutrition knowledge). Use 0 only where a nutrient genuinely \
doesn't apply — not as a placeholder for "unknown".

Products to include:
{product_lines}
"""


def _prompt_generator_dialog() -> None:
    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style(
            "width:94vw;max-width:560px;max-height:88vh;overflow-y:auto;padding:20px"):
        with ui.row().classes("items-center justify-between w-full"):
            ui.label("Generate a CSV with AI").classes("ph-display text-2xl")
            ui.button(icon="close", on_click=dialog.close).props(
                "flat round dense color=dark")
        ui.label('List your products, separated by commas. Add "- store" after '
                 "one only when the brand actually matters, e.g. "
                 '"Paprika, Ei (Scharrel) - Albert Heijn".').classes(
            "ph-muted text-sm")
        products = ui.textarea(
            placeholder="Paprika - Jumbo, Druiven, Ei (Scharrel) - Albert Heijn"
        ).props("outlined").classes("w-full").style("margin-top:6px")

        preview = ui.textarea().props("outlined readonly").classes(
            "w-full ph-num text-xs").style(
            "margin-top:10px;display:none;font-family:monospace")

        def generate() -> None:
            text = (products.value or "").strip()
            if not text:
                ui.notify("List at least one product first", type="warning")
                return
            prompt = _build_import_prompt(text)
            preview.value = prompt
            preview.style("display:block")
            ui.clipboard.write(prompt)
            ui.notify("Prompt copied — paste it into your AI of choice, then "
                      "import the CSV it gives you back.", type="positive")

        theme.big_button("Copy prompt to clipboard", "content_copy", generate,
                         bg=theme.ACCENT, fg=theme.ON_SIGNAL, icon_color=theme.ON_SIGNAL)
    dialog.open()
