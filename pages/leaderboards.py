"""Leaderboards: rank foods by nutrient density, nutrient-per-euro value, and
price. Pure reads over the library — nothing here is stored."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..db import NutritionDB, price_per_100g
from ..nutrients import NUTRIENTS, BY_KEY
from ..ui import fmt, fmt_price, food_thumb

_LIMIT = 10
_EDGE = 2    # top/bottom rows always shown
_RADIUS = 3  # rows shown above/below the highlighted food


def render(db: NutritionDB) -> None:
    foods = db.foods()
    state = {"nutrient": "protein_g", "selected": None}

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

        picker = ui.select({f["id"]: f["name"] for f in foods},
                           label="Highlight a food", with_input=True,
                           clearable=True).props("outlined dense").classes(
            "w-full").style("max-width:420px;margin-bottom:12px")

        with theme.card(pad=16, cls="w-full"):
            ui.label("Cheapest per 100 g").classes("ph-display text-lg")
            cheapest_holder = ui.column().classes("w-full")

        ui.label("By nutrient").classes("ph-display text-2xl").style(
            "margin-top:8px")
        chips = ui.row().classes("gap-2 w-full").style("flex-wrap:wrap")
        boards_holder = ui.row().classes("w-full")

        def draw_cheapest() -> None:
            cheapest_holder.clear()
            with cheapest_holder:
                _board(_cheapest_ordered(priced),
                      lambda v: f"{fmt_price(v)} / 100 g", theme.PRIMARY,
                      state["selected"], "Add a price to a food to see it "
                      "ranked here.")

        def draw_boards() -> None:
            boards_holder.clear()
            n = BY_KEY[state["nutrient"]]
            with boards_holder:
                with ui.element("div").classes("ph-grid w-full").style(
                        "grid-template-columns:repeat(auto-fit,minmax(320px,1fr))"):
                    with theme.card(pad=16):
                        ui.label(f"Most {n.label.lower()} per 100 g").classes(
                            "text-sm ph-muted")
                        _board(_density_ordered(foods, n),
                              lambda v: f"{fmt(v, n.unit)} {n.unit}", n.color,
                              state["selected"],
                              "No foods have this nutrient recorded yet.")
                    with theme.card(pad=16):
                        ui.label(f"Best value: {n.label.lower()} per €").classes(
                            "text-sm ph-muted")
                        _board(_value_ordered(priced, n),
                              lambda v: f"{fmt(v, n.unit)} {n.unit}/€", n.color,
                              state["selected"],
                              "Add prices to foods with this nutrient to "
                              "compare value.")

        def draw_chips() -> None:
            chips.clear()
            with chips:
                for n in NUTRIENTS:
                    on = n.key == state["nutrient"]
                    ui.button(n.label, on_click=lambda k=n.key: (
                        state.update(nutrient=k), draw_chips(),
                        draw_boards())).props("unelevated no-caps").style(
                        f"border-radius:14px;padding:8px 14px;"
                        f"background:{n.color if on else theme.SURFACE};"
                        f"color:{'white' if on else theme.MUTED};"
                        f"border:1px solid {theme.LINE if not on else n.color}")

        def on_select(e) -> None:
            state["selected"] = e.value
            draw_cheapest()
            draw_boards()
        picker.on_value_change(on_select)

        draw_cheapest()
        draw_chips()
        draw_boards()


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


# --- best-first ordered lists, shared by the boards above and their ranks ----
def _cheapest_ordered(priced: list[dict]) -> list[tuple[dict, float]]:
    ranked = sorted(priced, key=price_per_100g)
    return [(f, price_per_100g(f)) for f in ranked]


def _density_ordered(foods: list[dict], n) -> list[tuple[dict, float]]:
    ranked = [f for f in foods if (f[n.key] or 0) > 0]
    ranked.sort(key=lambda f: f[n.key] or 0, reverse=True)
    return [(f, f[n.key]) for f in ranked]


def _value_ordered(priced: list[dict], n) -> list[tuple[dict, float]]:
    scored = []
    for f in priced:
        p100 = price_per_100g(f)
        amount = f[n.key] or 0
        if p100 and amount > 0:
            scored.append((f, amount / p100))
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored
