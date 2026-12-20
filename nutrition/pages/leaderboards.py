"""Leaderboards. "What you ate" ranks the foods that supplied the most of a
nutrient in the last 7, 30 or 90 days, or all time, with how each moved against
the period before (``movers.py``; all time has no period before, so no arrows).
The other two modes rank the library itself: by
nutrient density, nutrient-per-euro value and price, or (in "Nutrient mix")
by a custom weighted combination of nutrients. Pure reads — nothing here is
stored, including the mix weights, which reset each time the page loads."""
from __future__ import annotations

from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import clock, movers
from ..db import (NutritionDB, cheapest_ordered, density_ordered, display_name,
                  mix_ordered, price_per_100g, value_ordered, variation_label)
from ..nutrients import DISPLAY_NUTRIENTS, BY_KEY
from ..ui import fmt, fmt_price, food_thumb, nutrient_menu, rank_color

_LIMIT = 10
_EDGE = 2    # top/bottom rows always shown
_RADIUS = 3  # rows shown above/below the highlighted food

_SCOPES = [("all", "All"), ("product", "Products"), ("meal", "Meals"),
          ("estimate", "Estimates")]

_MODES = [("eaten", "What you ate"), ("nutrient", "By nutrient"),
          ("mix", "Nutrient mix")]
_PERIODS = [(7, "7 days"), (30, "30 days"), (90, "90 days"), (None, "All time")]
_ALL_TIME_START = date(2000, 1, 1)  # as on the Alcohol page
_WEIGHT_MIN, _WEIGHT_MAX = -3, 3
_MIX_TARGET = 100.0  # the mix board scales each food so its positively-
                     # weighted nutrients sum to this, then ranks by what's
                     # left after the negatively-weighted ones bite in


def _chip(label: str, on: bool, color: str, on_click) -> None:
    """A pill-shaped toggle button — used for both the scope and nutrient
    selectors below. ``color=None`` drops Quasar's default bg-primary/
    text-white classes, which are !important and would otherwise mask this
    style, making the selected chip indistinguishable from the rest."""
    ui.button(label, color=None, on_click=on_click).props(
        "unelevated no-caps").style(
        f"border-radius:14px;padding:8px 14px;"
        f"background:{color if on else theme.SURFACE};"
        f"color:{(theme.ON_PRIMARY if color == theme.PRIMARY else theme.ON_SIGNAL) if on else theme.MUTED};"
        f"border:1px solid {theme.LINE if not on else color};"
        f'{"font-weight:600;box-shadow:0 2px 6px rgba(28,45,38,.18);" if on else ""}')


def render(db: NutritionDB) -> None:
    all_foods = db.foods()
    state = {"nutrient": "protein_g", "selected": None, "scope": "all",
            "mode": "eaten", "eaten_nutrient": "energy_kcal", "eaten_days": 30, "weights": {n.key: 0 for n in DISPLAY_NUTRIENTS},
            "mix_page": 0}

    with theme.page_shell("Leaderboards", subtitle="What you ate, and the best "
                          "foods in your library", active="leaderboards"):
        if not all_foods:
            with theme.card(pad=40):
                with ui.column().classes("items-center w-full gap-2"):
                    ui.icon("leaderboard").classes("text-5xl").style(
                        f"color:{theme.LINE}")
                    ui.label("No foods yet").classes("ph-muted")
            return

        def scoped_foods() -> list[dict]:
            if state["scope"] == "all":
                return all_foods
            if state["scope"] == "meal":
                return [f for f in all_foods if f["is_meal"]]
            if state["scope"] == "estimate":
                return [f for f in all_foods if f["is_estimate"]]
            # "product": a real, precisely tracked ingredient — not a meal,
            # not a rough guess.
            return [f for f in all_foods
                   if not f["is_meal"] and not f["is_estimate"]]

        def picker_label(f: dict) -> str:
            # With every variation shown separately, the picker needs to
            # tell them apart too ("Bier - Inedit (Wit)"), not just show
            # the product name twice.
            return variation_label(f) if variations_cb.value else display_name(f)

        mode_chips = ui.row().classes("gap-2 w-full").style(
            "flex-wrap:wrap;margin-bottom:12px")

        eaten_section = ui.column().classes("w-full gap-4")
        with eaten_section:
            period_chips = ui.row().classes("gap-2 w-full").style("flex-wrap:wrap")
            with ui.row().classes("w-full gap-5 items-start").style(
                    "flex-wrap:wrap"):
                eaten_menu = ui.column().classes("gap-0 ph-nutlist").style(
                    "flex:0 0 auto")
                eaten_holder = ui.column().classes("gap-4").style(
                    "flex:1 1 320px;min-width:0")

        # the three controls below only apply to the library rankings
        library_controls = ui.column().classes("w-full gap-0")
        library_controls.__enter__()
        scope_chips = ui.row().classes("gap-2 w-full").style(
            "flex-wrap:wrap;margin-bottom:12px")

        variations_cb = ui.checkbox(
            "Show every variation separately", value=False).props(
            "dense").style("margin-bottom:12px").tooltip(
            "Off: each product with variations counts once, using its "
            "default variation. On: every variation ranks on its own.")

        picker = ui.select({f["id"]: picker_label(f) for f in all_foods},
                           label="Highlight a food", with_input=True,
                           clearable=True).props("outlined dense").classes(
            "w-full").style("max-width:420px;margin-bottom:12px")
        library_controls.__exit__(None, None, None)

        nutrient_section = ui.column().classes("w-full gap-4")
        with nutrient_section:
            ui.label("By nutrient").classes("ph-display text-2xl")
            chips = ui.row().classes("gap-2 w-full").style("flex-wrap:wrap")

            with theme.auto_grid(300):
                with theme.card(pad=16):
                    ui.label("Cheapest per 100 g").classes("ph-display text-lg")
                    cheapest_holder = ui.column().classes("w-full")
                with theme.card(pad=16):
                    density_label = ui.label().classes("text-sm ph-muted")
                    density_holder = ui.column().classes("w-full")
                with theme.card(pad=16):
                    value_label = ui.label().classes("text-sm ph-muted")
                    value_holder = ui.column().classes("w-full")

        mix_section = ui.column().classes("w-full gap-4")
        with mix_section:
            with ui.row().classes("items-baseline justify-between w-full"):
                ui.label("Nutrient mix").classes("ph-display text-2xl")
                ui.button("Reset weights", icon="refresh",
                         on_click=lambda: reset_weights()).props(
                    "flat no-caps dense color=grey-7")
            ui.label("Weight each nutrient — positive for what you want "
                     "more of, negative for what you want less of. Each "
                     f"food is scaled to the portion where its positive "
                     f"nutrients add up to {_MIX_TARGET:.0f}, so you can "
                     "see exactly what that portion also brings.").classes(
                "ph-muted text-sm")
            with theme.card(pad=16, cls="w-full"):
                weights_holder = ui.element("div").classes("w-full").style(
                    "display:grid;grid-template-columns:"
                    "repeat(auto-fit,minmax(190px,1fr));gap:12px 32px")
            with theme.card(pad=16, cls="w-full"):
                mix_label = ui.label("Best match for your mix").classes(
                    "ph-display text-lg")
                mix_holder = ui.column().classes("w-full")

        def draw_cheapest(priced: list[dict]) -> None:
            cheapest_holder.clear()
            with cheapest_holder:
                _board(cheapest_ordered(priced),
                      lambda v: f"{fmt_price(v)} / 100 g", theme.PRIMARY,
                      state["selected"], "Add a price to a food to see it "
                      "ranked here.")

        def draw_boards(foods: list[dict], priced: list[dict]) -> None:
            n = BY_KEY[state["nutrient"]]
            density_label.set_text(f"Most {n.label.lower()} per 100 g")
            density_holder.clear()
            with density_holder:
                _board(density_ordered(foods, n.key),
                      lambda v: f"{fmt(v, n.unit)} {n.unit}", n.color,
                      state["selected"],
                      "No foods have this nutrient recorded yet.")
            value_label.set_text(f"Best value: {n.label.lower()} per €")
            value_holder.clear()
            with value_holder:
                _board(value_ordered(priced, n.key),
                      lambda v: f"{fmt(v, n.unit)} {n.unit}/€", n.color,
                      state["selected"],
                      "Add prices to foods with this nutrient to "
                      "compare value.")

        def refresh_nutrient_boards() -> None:
            foods = scoped_foods()
            priced = [f for f in foods if price_per_100g(f) is not None]
            draw_cheapest(priced)
            draw_boards(foods, priced)

        def set_mix_page(page: int) -> None:
            state["mix_page"] = page
            draw_mix_board()

        def draw_mix_board() -> None:
            mix_holder.clear()
            with mix_holder:
                if not any(w > 0 for w in state["weights"].values()):
                    ui.label("Set at least one positive weight below — "
                             "that's what the portion size below gets "
                             "scaled to.").classes(
                        "ph-muted text-sm").style("margin-top:6px")
                    return
                ranked = mix_ordered(scoped_foods(), state["weights"],
                                     _MIX_TARGET)
                if not ranked:
                    ui.label("No foods have any of your positively-weighted "
                             "nutrients.").classes(
                        "ph-muted text-sm").style("margin-top:6px")
                    return
                total_pages = max(1, -(-len(ranked) // _LIMIT))
                state["mix_page"] = max(0, min(state["mix_page"],
                                               total_pages - 1))
                highlighted = _mix_board(ranked, state["selected"],
                                         state["mix_page"])
                if not highlighted and total_pages > 1:
                    _mix_pagination(state["mix_page"], total_pages,
                                    set_mix_page)

        def refresh_mix() -> None:
            has_positive = any(w > 0 for w in state["weights"].values())
            mix_label.set_text(
                "Best match for your mix" if has_positive
                else "Best match for your mix (set a positive weight)")
            draw_mix_board()

        def refresh_active() -> None:
            if state["mode"] == "mix":
                refresh_mix()
            else:
                refresh_nutrient_boards()

        def draw_chips() -> None:
            chips.clear()
            with chips:
                for n in DISPLAY_NUTRIENTS:
                    _chip(n.label, n.key == state["nutrient"], n.color,
                         lambda k=n.key: (state.update(nutrient=k),
                                          draw_chips(),
                                          refresh_nutrient_boards()))

        def draw_scope() -> None:
            scope_chips.clear()
            with scope_chips:
                for key, label in _SCOPES:
                    _chip(label, state["scope"] == key, theme.PRIMARY,
                         lambda k=key: on_scope(k))

        def draw_modes() -> None:
            mode_chips.clear()
            with mode_chips:
                for key, label in _MODES:
                    _chip(label, state["mode"] == key, theme.PRIMARY,
                         lambda k=key: on_mode(k))

        def show_sections() -> None:
            key = state["mode"]
            eaten_section.set_visibility(key == "eaten")
            library_controls.set_visibility(key != "eaten")
            nutrient_section.set_visibility(key == "nutrient")
            mix_section.set_visibility(key == "mix")

        def on_mode(key: str) -> None:
            state["mode"] = key
            show_sections()
            draw_modes()
            if key == "eaten":
                draw_eaten()
            else:
                refresh_active()

        def draw_eaten() -> None:
            """Who supplied the most of one nutrient in the period, and how
            each moved against the same number of days before."""
            days, key = state["eaten_days"], state["eaten_nutrient"]
            n = BY_KEY[key]
            all_time = days is None         # nothing before it to compare with
            end = clock.today()
            start = (_ALL_TIME_START if all_time
                     else end - timedelta(days=days - 1))
            cache = state.setdefault("eaten_cache", {})
            if days not in cache:           # two reads per period, kept while
                keys = [x.key for x in DISPLAY_NUTRIENTS]      # the page is open
                if all_time:                # (one for all time)
                    cache[days] = (
                        db.product_nutrient_breakdowns(
                            start.isoformat(), end.isoformat(), keys),
                        {k: {} for k in keys})
                else:
                    prev_end = start - timedelta(days=1)
                    prev_start = prev_end - timedelta(days=days - 1)
                    cache[days] = (
                        db.product_nutrient_breakdowns(
                            start.isoformat(), end.isoformat(), keys),
                        db.product_nutrient_breakdowns(
                            prev_start.isoformat(), prev_end.isoformat(), keys))
            now, before = cache[days]
            # every food of both periods, read once, to add variations together
            foods = cache.setdefault(("foods", days), None) or db.get_foods(
                sorted(set(now[key]) | set(before[key])))
            cache[("foods", days)] = foods
            top, dropped = movers.ranking(movers.by_product(now[key], foods),
                                          movers.by_product(before[key], foods),
                                          _LIMIT)

            period_chips.clear()
            with period_chips:
                for value, label in _PERIODS:
                    _chip(label, value == days, theme.PRIMARY,
                          lambda v=value: (state.update(eaten_days=v), draw_eaten()))
            eaten_menu.clear()
            with eaten_menu:
                nutrient_menu(key, lambda k: (state.update(eaten_nutrient=k),
                                              draw_eaten()))
            eaten_holder.clear()
            with eaten_holder:
                with theme.card(pad=16, cls="w-full"):
                    ui.label(f"Most {n.label.lower()}, "
                             + ("all time" if all_time
                                else f"last {days} days")).classes(
                        "ph-display text-lg")
                    ui.label("meals split into their ingredients"
                             + ("" if all_time else
                                f" · arrows: places against the {days} days "
                                "before")).classes("ph-muted text-xs")
                    if not top:
                        ui.label("Nothing logged in this period.").classes(
                            "ph-muted text-sm").style("padding:18px 0")
                    for m in top:
                        if m.food_id in foods:
                            _mover_row(m, foods[m.food_id], n,
                                       compared=not all_time)
                if dropped:
                    with theme.card(pad=16, cls="w-full"):
                        ui.label(f"Left the top {_LIMIT}").classes(
                            "ph-display text-lg")
                        for m in dropped:
                            if m.food_id not in foods:
                                continue
                            now_text = (f"now #{m.rank}, {fmt(m.amount, n.unit)} "
                                        f"{n.unit}" if m.rank else "not eaten now")
                            _plain_row(foods[m.food_id],
                                       f"was #{m.previous_rank} · {now_text}")

        def on_scope(key: str) -> None:
            state["scope"] = key
            foods = scoped_foods()
            ids = {f["id"] for f in foods}
            if state["selected"] not in ids:
                state["selected"] = None
            state["mix_page"] = 0
            picker.set_options({f["id"]: picker_label(f) for f in foods},
                               value=state["selected"])
            draw_scope()
            refresh_active()

        def on_select(e) -> None:
            state["selected"] = e.value
            state["mix_page"] = 0
            refresh_active()
        picker.on_value_change(on_select)

        def on_toggle_variations(e) -> None:
            nonlocal all_foods
            all_foods = db.foods(include_variations=e.value)
            on_scope(state["scope"])
        variations_cb.on_value_change(on_toggle_variations)

        def set_weight(key: str, value: float) -> None:
            state["weights"][key] = value
            state["mix_page"] = 0
            refresh_mix()

        def draw_weights() -> None:
            weights_holder.clear()
            with weights_holder:
                for n in DISPLAY_NUTRIENTS:
                    with ui.row().classes(
                            "items-center gap-2 w-full no-wrap"):
                        ui.element("div").style(
                            f"width:9px;height:9px;border-radius:50%;"
                            f"background:{n.color};flex:0 0 auto")
                        ui.label(n.label).classes("text-sm grow").style(
                            "overflow:hidden;text-overflow:ellipsis;"
                            "white-space:nowrap;text-align:right")
                        ui.number(value=state["weights"][n.key],
                                 min=_WEIGHT_MIN, max=_WEIGHT_MAX,
                                 step=1, on_change=(
                                     lambda e, k=n.key: set_weight(
                                         k, e.value or 0))).props(
                            "outlined dense").classes("ph-num").style(
                            "width:76px;flex:0 0 auto;margin-left:4px")

        def reset_weights() -> None:
            state["weights"] = {n.key: 0 for n in DISPLAY_NUTRIENTS}
            state["mix_page"] = 0
            draw_weights()
            refresh_mix()

        draw_scope()
        draw_modes()
        draw_chips()
        draw_weights()
        show_sections()
        refresh_nutrient_boards()
        refresh_mix()
        draw_eaten()


def _row(rank: int, food: dict, value_text: str, value_color: str, *,
        highlight: bool = False) -> None:
    style = "padding:8px 8px;border-radius:10px;"
    style += (f"background:{theme.PRIMARY_SOFT}" if highlight
             else "border-top:1px solid var(--ph-line);border-radius:0")
    with ui.row().classes("items-center gap-3 w-full no-wrap").style(style):
        ui.label(f"{rank}").classes(
            f'ph-num text-sm{"" if highlight else " ph-muted"}').style(
            f"width:22px;{'font-weight:700;' if highlight else ''}")
        food_thumb(food, size=36)
        ui.label(variation_label(food)).classes(
            f'text-sm grow{" font-semibold" if highlight else ""}').style(
            "overflow:hidden;text-overflow:ellipsis;white-space:nowrap")
        ui.label(value_text).classes(
            f'ph-num text-sm{" font-semibold" if highlight else " font-medium"}'
            ).style(f"color:{value_color};white-space:nowrap")


def _mover_row(m: movers.Mover, food: dict, n, *, compared: bool = True) -> None:
    """One row of "What you ate": place, movement, food, amount and share.
    ``compared`` False (all time): no movement, there is no period before."""
    if not compared:
        move, color = "", theme.MUTED
    elif m.previous_rank is None:
        move, color = "NEW", theme.BLUE
    elif m.climbed > 0:
        move, color = f"▲{m.climbed}", theme.GOOD
    elif m.climbed < 0:
        move, color = f"▼{-m.climbed}", theme.WARN
    else:
        move, color = "–", theme.MUTED
    with ui.row().classes("items-center gap-3 w-full no-wrap ph-lift").style(
            "padding:8px 4px;border-top:1px solid var(--ph-line);cursor:pointer"
            ).on("click", lambda: ui.navigate.to(f'/food/{food["id"]}')):
        ui.label(f"{m.rank}").classes("ph-num text-sm ph-muted").style(
            "width:20px;flex:0 0 auto")
        if compared:
            ui.label(move).classes("ph-num text-xs font-semibold").style(
                f"color:{color};width:30px;flex:0 0 auto")
        food_thumb(food, size=36)
        ui.label(display_name(food)).classes("text-sm grow").style(
            "overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0")
        with ui.column().classes("gap-0 items-end").style("flex:0 0 auto"):
            ui.label(f"{fmt(m.amount, n.unit)} {n.unit}").classes(
                "ph-num text-sm font-medium").style("white-space:nowrap")
            ui.label(f"{m.share * 100:.0f}%").classes("ph-num text-xs ph-muted")


def _plain_row(food: dict, note: str) -> None:
    with ui.row().classes("items-center gap-3 w-full no-wrap ph-lift").style(
            "padding:8px 4px;border-top:1px solid var(--ph-line);cursor:pointer"
            ).on("click", lambda: ui.navigate.to(f'/food/{food["id"]}')):
        food_thumb(food, size=36)
        with ui.column().classes("gap-0 grow").style("min-width:0"):
            ui.label(display_name(food)).classes("text-sm").style(
                "overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
                "max-width:100%")
            ui.label(note).classes("ph-muted text-xs")


def _gap_row() -> None:
    with ui.row().classes("items-center justify-center w-full"):
        ui.label("···").classes("ph-muted text-sm").style("padding:2px 0")


def _windowed_segments(count: int, pos: int) -> list[list[int] | None]:
    """Indices (0-based) to show for a list of length ``count`` highlighting
    position ``pos``: the top _EDGE, a window of _RADIUS rows either side of
    ``pos``, and the bottom _EDGE — merging any that touch/overlap, and
    inserting a ``None`` gap marker only where a real gap remains."""
    top = list(range(0, min(_EDGE, count)))
    window = list(range(max(pos - _RADIUS, 0), min(pos + _RADIUS + 1, count)))
    bottom = list(range(max(count - _EDGE, 0), count))

    segments: list[list[int] | None] = []

    def add(seg: list[int]) -> None:
        if not seg:
            return
        if segments and segments[-1] is not None and seg[0] <= segments[-1][-1] + 1:
            segments[-1] = sorted(set(segments[-1]) | set(seg))
            return
        if segments:
            segments.append(None)
        segments.append(seg)

    add(top)
    add(window)
    add(bottom)
    return segments


def _board(entries: list[tuple[dict, float]], value_fmt, color: str,
          selected_id: int | None, empty_msg: str) -> None:
    """``entries``: [(food, value), ...] already sorted best-first."""
    if not entries:
        ui.label(empty_msg).classes("ph-muted text-sm").style("margin-top:6px")
        return

    ids = [f["id"] for f, _ in entries]
    pos = ids.index(selected_id) if selected_id in ids else None

    if pos is None:
        for i, (f, v) in enumerate(entries[:_LIMIT], 1):
            _row(i, f, value_fmt(v), color)
        return

    for seg in _windowed_segments(len(entries), pos):
        if seg is None:
            _gap_row()
            continue
        for idx in seg:
            f, v = entries[idx]
            _row(idx + 1, f, value_fmt(v), color, highlight=idx == pos)


def _nutrient_chip(key: str, amount: float, color: str) -> None:
    n = BY_KEY[key]
    with ui.row().classes("items-center gap-1 no-wrap"):
        ui.element("div").style(
            f"width:6px;height:6px;border-radius:50%;background:{n.color};"
            "flex:0 0 auto")
        ui.label(f"{n.label} {fmt(amount, n.unit)} {n.unit}").classes(
            "text-xs font-medium").style(f"color:{color}")


def _mix_row(rank: int, entry: dict, total: int, *,
            highlight: bool = False) -> None:
    food = entry["food"]
    style = "padding:9px 8px;border-radius:10px;"
    style += (f"background:{theme.PRIMARY_SOFT}" if highlight
             else "border-top:1px solid var(--ph-line);border-radius:0")
    with ui.column().classes("w-full gap-2").style(style):
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            ui.label(f"{rank}").classes(
                f'ph-num text-sm{"" if highlight else " ph-muted"}').style(
                f"width:22px;{'font-weight:700;' if highlight else ''}")
            food_thumb(food, size=36)
            with ui.column().classes("gap-0 grow").style("min-width:0"):
                ui.label(variation_label(food)).classes(
                    f'text-sm{" font-semibold" if highlight else ""}').style(
                    "overflow:hidden;text-overflow:ellipsis;"
                    "white-space:nowrap")
                serving = food.get("serving_grams") or 0
                portion = f'{fmt(entry["grams"], "g")} g'
                if serving > 0:
                    portion += f' (~{entry["grams"] / serving:.1f}×)'
                ui.label(portion).classes("text-xs ph-muted")
            ui.label(f'{entry["net"]:+.1f}').classes(
                f'ph-num text-sm{" font-semibold" if highlight else " font-medium"}'
                ).style(f"color:{rank_color(rank, total)};white-space:nowrap")
        with ui.row().classes("gap-x-3 gap-y-1 items-center w-full").style(
                "flex-wrap:wrap;padding-left:47px"):
            for key, amount in entry["positive"]:
                _nutrient_chip(key, amount, theme.GOOD)
            for key, amount in entry["negative"]:
                _nutrient_chip(key, amount, theme.WARN)


def _mix_board(ranked: list[dict], selected_id: int | None, page: int) -> bool:
    """``ranked``: as returned by ``db.mix_ordered``, already sorted
    best-first (non-empty — the caller handles the empty case). Renders a
    windowed view around ``selected_id`` if it's in the list — pagination
    doesn't apply then, a highlighted food is always visible — otherwise a
    single ``page`` of ``_LIMIT`` rows. Returns whether the windowed view
    was used, so the caller knows whether to show pagination controls."""
    total = len(ranked)
    ids = [r["food"]["id"] for r in ranked]
    pos = ids.index(selected_id) if selected_id in ids else None

    if pos is not None:
        for seg in _windowed_segments(total, pos):
            if seg is None:
                _gap_row()
                continue
            for idx in seg:
                _mix_row(idx + 1, ranked[idx], total, highlight=idx == pos)
        return True

    start = page * _LIMIT
    for i, r in enumerate(ranked[start:start + _LIMIT], start + 1):
        _mix_row(i, r, total)
    return False


def _mix_pagination(page: int, total_pages: int, on_change) -> None:
    with ui.row().classes("items-center justify-center gap-3 w-full").style(
            "padding-top:8px"):
        ui.button(icon="chevron_left",
                 on_click=lambda: on_change(page - 1)).props(
            "flat round dense size=sm color=grey-7").set_enabled(page > 0)
        ui.label(f"Page {page + 1} of {total_pages}").classes(
            "text-xs ph-muted ph-num")
        ui.button(icon="chevron_right",
                 on_click=lambda: on_change(page + 1)).props(
            "flat round dense size=sm color=grey-7").set_enabled(
            page < total_pages - 1)
