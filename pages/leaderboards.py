"""Leaderboards: rank foods by nutrient density, nutrient-per-euro value, and
price. Pure reads over the library — nothing here is stored."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..db import NutritionDB, price_per_100g
from ..nutrients import NUTRIENTS, BY_KEY
from ..ui import fmt, fmt_price, food_thumb

_LIMIT = 10


def render(db: NutritionDB) -> None:
    foods = db.foods()
    state = {"nutrient": "protein_g"}

    with theme.page_shell("Leaderboards", subtitle="Best foods, ranked",
                          active="leaderboards"):
        if not foods:
            with theme.card(pad=40):
                with ui.column().classes("items-center w-full gap-2"):
                    ui.icon("leaderboard").classes("text-5xl").style(
                        f"color:{theme.LINE}")
                    ui.label("No foods yet").classes("ph-muted")
            return

        priced = [f for f in foods if price_per_100g(f) is not None]

        with theme.card(pad=16, cls="w-full"):
            ui.label("Cheapest per 100 g").classes("ph-display text-lg")
            _cheapest(priced)

        ui.label("By nutrient").classes("ph-display text-2xl").style(
            "margin-top:8px")
        chips = ui.row().classes("gap-2 w-full").style("flex-wrap:wrap")

        @ui.refreshable
        def boards() -> None:
            n = BY_KEY[state["nutrient"]]
            with ui.element("div").classes("ph-grid w-full").style(
                    "grid-template-columns:repeat(auto-fit,minmax(320px,1fr))"):
                with theme.card(pad=16):
                    ui.label(f"Most {n.label.lower()} per 100 g").classes(
                        "text-sm ph-muted")
                    _density_board(foods, n)
                with theme.card(pad=16):
                    ui.label(f"Best value: {n.label.lower()} per €").classes(
                        "text-sm ph-muted")
                    _value_board(priced, n)

        def draw_chips():
            chips.clear()
            with chips:
                for n in NUTRIENTS:
                    on = n.key == state["nutrient"]
                    ui.button(n.label, on_click=lambda k=n.key: (
                        state.update(nutrient=k), draw_chips(),
                        boards.refresh())).props("unelevated no-caps").style(
                        f"border-radius:14px;padding:8px 14px;"
                        f"background:{n.color if on else theme.SURFACE};"
                        f"color:{'white' if on else theme.MUTED};"
                        f"border:1px solid {theme.LINE if not on else n.color}")
        draw_chips()
        boards()

        ui.label("Where does a food rank?").classes("ph-display text-2xl").style(
            "margin-top:8px")
        with theme.card(pad=16, cls="w-full"):
            by_id = {f["id"]: f for f in foods}
            picker = ui.select({f["id"]: f["name"] for f in foods}, label="Pick a food",
                               with_input=True).props("outlined dense").classes("w-full")
            result_area = ui.column().classes("w-full gap-1").style("margin-top:10px")

            def draw_ranks() -> None:
                result_area.clear()
                food = by_id.get(picker.value)
                with result_area:
                    if not food:
                        ui.label("Pick a food above to see its rank in every "
                                 "leaderboard.").classes("ph-muted text-sm")
                        return
                    with ui.row().classes("items-center gap-3 w-full no-wrap").style(
                            "padding-bottom:6px"):
                        food_thumb(food, size=40)
                        ui.label(food["name"]).classes("text-base font-medium")

                    entries = []
                    cr = _cheapest_rank(priced, food["id"])
                    if cr:
                        entries.append(("Cheapest per 100 g", cr, theme.PRIMARY))
                    for n in NUTRIENTS:
                        dr = _density_rank(foods, n, food["id"])
                        if dr:
                            entries.append((f"Most {n.label.lower()} per 100 g",
                                           dr, n.color))
                        vr = _value_rank(priced, n, food["id"])
                        if vr:
                            entries.append((f"Best value: {n.label.lower()} per €",
                                           vr, n.color))
                    if not entries:
                        ui.label("This food doesn't have any nutrients recorded "
                                 "yet.").classes("ph-muted text-sm")
                        return
                    for label, (rank, total), color in entries:
                        with ui.row().classes(
                                "items-center justify-between w-full").style(
                                "border-top:1px solid var(--ph-line);padding:7px 0"):
                            ui.label(label).classes("text-sm")
                            ui.label(f"#{rank} of {total}").classes(
                                "ph-num text-sm font-medium").style(f"color:{color}")
            picker.on_value_change(draw_ranks)
            draw_ranks()


def _row(rank: int, food: dict, value_text: str, value_color: str) -> None:
    with ui.row().classes("items-center gap-3 w-full no-wrap").style(
            "border-top:1px solid var(--ph-line);padding:8px 0"):
        ui.label(f"{rank}").classes("ph-num text-sm ph-muted").style("width:16px")
        food_thumb(food, size=36)
        ui.label(food["name"]).classes("text-sm grow").style(
            "overflow:hidden;text-overflow:ellipsis;white-space:nowrap")
        ui.label(value_text).classes("ph-num text-sm font-medium").style(
            f"color:{value_color};white-space:nowrap")


def _cheapest(priced: list[dict]) -> None:
    if not priced:
        ui.label("Add a price to a food to see it ranked here.").classes(
            "ph-muted text-sm").style("margin-top:6px")
        return
    ranked = sorted(priced, key=price_per_100g)[:_LIMIT]
    for i, f in enumerate(ranked, 1):
        _row(i, f, f"{fmt_price(price_per_100g(f))} / 100 g", theme.PRIMARY)


def _density_board(foods: list[dict], n) -> None:
    ranked = sorted(foods, key=lambda f: f[n.key] or 0, reverse=True)
    ranked = [f for f in ranked if (f[n.key] or 0) > 0][:_LIMIT]
    if not ranked:
        ui.label("No foods have this nutrient recorded yet.").classes(
            "ph-muted text-sm").style("margin-top:6px")
        return
    for i, f in enumerate(ranked, 1):
        _row(i, f, f"{fmt(f[n.key], n.unit)} {n.unit}", n.color)


def _value_board(priced: list[dict], n) -> None:
    scored = []
    for f in priced:
        p100 = price_per_100g(f)
        amount = f[n.key] or 0
        if p100 and amount > 0:
            scored.append((amount / p100, f))
    scored.sort(key=lambda t: t[0], reverse=True)
    scored = scored[:_LIMIT]
    if not scored:
        ui.label("Add prices to foods with this nutrient to compare value."
                 ).classes("ph-muted text-sm").style("margin-top:6px")
        return
    for i, (per_euro, f) in enumerate(scored, 1):
        _row(i, f, f"{fmt(per_euro, n.unit)} {n.unit}/€", n.color)


# --- full-list ranks (not just the top _LIMIT) for "where does X rank?" ------
def _cheapest_rank(priced: list[dict], food_id: int) -> tuple[int, int] | None:
    ids = [f["id"] for f in sorted(priced, key=price_per_100g)]
    return (ids.index(food_id) + 1, len(ids)) if food_id in ids else None


def _density_rank(foods: list[dict], n, food_id: int) -> tuple[int, int] | None:
    ranked = [f for f in foods if (f[n.key] or 0) > 0]
    ranked.sort(key=lambda f: f[n.key] or 0, reverse=True)
    ids = [f["id"] for f in ranked]
    return (ids.index(food_id) + 1, len(ids)) if food_id in ids else None


def _value_rank(priced: list[dict], n, food_id: int) -> tuple[int, int] | None:
    scored = []
    for f in priced:
        p100 = price_per_100g(f)
        amount = f[n.key] or 0
        if p100 and amount > 0:
            scored.append((amount / p100, f["id"]))
    scored.sort(key=lambda t: t[0], reverse=True)
    ids = [fid for _, fid in scored]
    return (ids.index(food_id) + 1, len(ids)) if food_id in ids else None
