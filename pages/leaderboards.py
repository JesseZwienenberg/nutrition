"""Leaderboards: rank foods by nutrient density, nutrient-per-euro value, and
price. Pure reads over the library — nothing here is stored."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..db import (NutritionDB, cheapest_ordered, density_ordered,
                  price_per_100g, value_ordered)
from ..nutrients import DISPLAY_NUTRIENTS, BY_KEY
from ..ui import fmt, fmt_price, food_thumb

_LIMIT = 10
_EDGE = 2    # top/bottom rows always shown
_RADIUS = 3  # rows shown above/below the highlighted food

_SCOPES = [("all", "All"), ("product", "Products"), ("meal", "Meals"),
          ("estimate", "Estimates")]


def _chip(label: str, on: bool, color: str, on_click) -> None:
    """A pill-shaped toggle button — used for both the scope and nutrient
    selectors below. ``color=None`` drops Quasar's default bg-primary/
    text-white classes, which are !important and would otherwise mask this
    style, making the selected chip indistinguishable from the rest."""
    ui.button(label, color=None, on_click=on_click).props(
        "unelevated no-caps").style(
        f"border-radius:14px;padding:8px 14px;"
        f"background:{color if on else theme.SURFACE};"
        f"color:{'white' if on else theme.MUTED};"
        f"border:1px solid {theme.LINE if not on else color};"
        f'{"font-weight:600;box-shadow:0 2px 6px rgba(28,45,38,.18);" if on else ""}')


def render(db: NutritionDB) -> None:
    all_foods = db.foods()
    state = {"nutrient": "protein_g", "selected": None, "scope": "all"}

    with theme.page_shell("Leaderboards", subtitle="Best foods, ranked",
                          active="leaderboards"):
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

        scope_chips = ui.row().classes("gap-2 w-full").style(
            "flex-wrap:wrap;margin-bottom:12px")

        picker = ui.select({f["id"]: f["name"] for f in all_foods},
                           label="Highlight a food", with_input=True,
                           clearable=True).props("outlined dense").classes(
            "w-full").style("max-width:420px;margin-bottom:12px")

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

        def refresh_boards() -> None:
            foods = scoped_foods()
            priced = [f for f in foods if price_per_100g(f) is not None]
            draw_cheapest(priced)
            draw_boards(foods, priced)

        def draw_chips() -> None:
            chips.clear()
            with chips:
                for n in DISPLAY_NUTRIENTS:
                    _chip(n.label, n.key == state["nutrient"], n.color,
                         lambda k=n.key: (state.update(nutrient=k),
                                          draw_chips(), refresh_boards()))

        def draw_scope() -> None:
            scope_chips.clear()
            with scope_chips:
                for key, label in _SCOPES:
                    _chip(label, state["scope"] == key, theme.PRIMARY,
                         lambda k=key: on_scope(k))

        def on_scope(key: str) -> None:
            state["scope"] = key
            foods = scoped_foods()
            ids = {f["id"] for f in foods}
            if state["selected"] not in ids:
                state["selected"] = None
            picker.set_options({f["id"]: f["name"] for f in foods},
                               value=state["selected"])
            draw_scope()
            refresh_boards()

        def on_select(e) -> None:
            state["selected"] = e.value
            refresh_boards()
        picker.on_value_change(on_select)

        draw_scope()
        draw_chips()
        refresh_boards()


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
        ui.label(food["name"]).classes(
            f'text-sm grow{" font-semibold" if highlight else ""}').style(
            "overflow:hidden;text-overflow:ellipsis;white-space:nowrap")
        ui.label(value_text).classes(
            f'ph-num text-sm{" font-semibold" if highlight else " font-medium"}'
            ).style(f"color:{value_color};white-space:nowrap")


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
