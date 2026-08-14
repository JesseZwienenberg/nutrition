"""Reusable UI pieces for the nutrition app (mobile, image-forward)."""
from __future__ import annotations

from nicegui import ui

from core import theme

from .nutrients import BY_KEY, CURRENCY

# Bottom tab bar for the whole app.
NAV = [
    ("home", "Home", "space_dashboard", "/"),
    ("today", "Today", "wb_sunny", "/today"),
    ("foods", "Foods", "photo_library", "/library"),
    ("trends", "Trends", "show_chart", "/trends"),
    ("leaderboards", "Leaderboards", "leaderboard", "/leaderboards"),
]

_PLACEHOLDER_COLORS = ["#1f6f5c", "#e08a3c", "#2d7dd2", "#7768ae", "#c9603f",
                       "#4c9f70", "#5a7d7c", "#d64550"]


def fmt(value: float, unit: str) -> str:
    if unit == "kcal":
        return f"{value:,.0f}"
    if value >= 100:
        return f"{value:,.0f}"
    return f"{value:.1f}".rstrip("0").rstrip(".")


def fmt_price(value: float) -> str:
    return f"{CURRENCY}{value:,.2f}"


def image_src(image_path: str | None) -> str:
    if not image_path:
        return ""
    if image_path.startswith("http"):
        return image_path
    return f"/food-images/{image_path}"


def food_thumb(food: dict, size: int = 64, radius: int = 18) -> None:
    """A food photo, or a coloured placeholder with the first letter."""
    src = image_src(food.get("image_path", ""))
    if src:
        ui.image(src).props("fit=cover").style(
            f"width:{size}px;height:{size}px;border-radius:{radius}px;"
            "flex:0 0 auto")
        return
    name = (food.get("name") or "?").strip() or "?"
    color = _PLACEHOLDER_COLORS[sum(map(ord, name)) % len(_PLACEHOLDER_COLORS)]
    with ui.element("div").style(
            f"width:{size}px;height:{size}px;border-radius:{radius}px;flex:0 0 auto;"
            f"background:{color}22;display:flex;align-items:center;"
            "justify-content:center"):
        ui.label(name[0].upper()).classes("ph-display").style(
            f"color:{color};font-size:{size*0.42:.0f}px")


def food_square(food: dict, radius: int = 16) -> None:
    """A full-width square photo (or placeholder) for grid tiles."""
    src = image_src(food.get("image_path", ""))
    if src:
        ui.image(src).props("fit=cover").style(
            f"width:100%;aspect-ratio:1;border-radius:{radius}px")
        return
    name = (food.get("name") or "?").strip() or "?"
    color = _PLACEHOLDER_COLORS[sum(map(ord, name)) % len(_PLACEHOLDER_COLORS)]
    with ui.element("div").style(
            f"width:100%;aspect-ratio:1;border-radius:{radius}px;background:{color}22;"
            "display:flex;align-items:center;justify-content:center"):
        ui.label(name[0].upper()).classes("ph-display").style(
            f"color:{color};font-size:40px")


def portion_inputs(serving_grams: float, grams_value: float, on_grams) -> tuple:
    """A grams + portions number-input pair kept in sync with each other —
    editing either one (typing, stepper arrows, ...) updates the other right
    away. ``on_grams(new_grams)`` fires whenever a field's value changes.
    Returns (grams_input, portions_input).

    Synced via ``on_value_change`` rather than a "blur"/"change" listener: a
    deferred commit event fires at essentially the same moment as a
    subsequent button click (e.g. clicking "Add" right after typing an
    amount), which races the click and can leave the value stale when the
    click's handler reads it. ``on_value_change`` updates the value live as
    it's edited, so it's already correct well before any later click.
    """
    serving = serving_grams if serving_grams and serving_grams > 0 else 100.0
    g = ui.number(value=grams_value, min=0, step=5).props(
        "dense outlined suffix=g").classes("w-24 ph-num")
    p = ui.number(value=round(grams_value / serving, 2), min=0, step=0.25).props(
        "dense outlined suffix=×").classes("w-20 ph-num")

    def from_grams(e) -> None:
        gv = float(e.value or 0)
        p.value = round(gv / serving, 2)
        on_grams(gv)

    def from_portions(e) -> None:
        gv = round(float(e.value or 0) * serving, 1)
        g.value = gv
        on_grams(gv)

    g.on_value_change(from_grams)
    p.on_value_change(from_portions)
    return g, p


def confirm_dialog(title: str, message: str, on_confirm, *,
                   confirm_label: str = "Delete") -> None:
    """A small yes/no dialog; ``on_confirm`` only runs if the user confirms."""
    with ui.dialog() as dialog, ui.element("div").classes("ph-card").style(
            "width:90vw;max-width:360px;padding:20px"):
        ui.label(title).classes("ph-display text-xl")
        ui.label(message).classes("ph-muted text-sm").style("margin-top:4px")
        with ui.row().classes("w-full gap-2 justify-end").style("margin-top:18px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            ui.button(confirm_label, on_click=lambda: (
                dialog.close(), on_confirm())).props(
                "unelevated no-caps color=negative")
    dialog.open()


def open_day_picker(current_day: str) -> None:
    """A calendar dialog; picking a date navigates to that day's log."""
    with ui.dialog() as dialog, ui.element("div").classes("ph-card").style(
            "padding:32px;width:820px;max-width:94vw;box-sizing:border-box"):
        def pick(e) -> None:
            if not e.value:
                return
            dialog.close()
            ui.navigate.to(f"/today/{e.value}")
        ui.date(value=current_day, on_change=pick).props("flat").style(
            "width:100%;font-size:2.2rem")
    dialog.open()


def macro_line(row: dict) -> str:
    return (f'{fmt(row["energy_kcal"], "kcal")} kcal · '
            f'P {fmt(row["protein_g"], "g")} · C {fmt(row["carbs_g"], "g")} · '
            f'F {fmt(row["fat_g"], "g")}')


def threshold_bar(nutrient_key: str, total: float, goal: dict | None) -> None:
    """A gauge showing where ``total`` sits across a nutrient's five goal
    thresholds: unhealthy_low -> healthy_low -> ideal -> healthy_high ->
    unhealthy_high, rendered as a red-amber-green-amber-red gradient with a
    marker at the current value."""
    n = BY_KEY[nutrient_key]
    with ui.column().classes("gap-1 w-full"):
        with ui.row().classes("items-baseline justify-between w-full gap-2"):
            ui.label(n.label).classes("text-sm")
            ui.label(f'{fmt(total, n.unit)} {n.unit}').classes(
                "ph-num text-sm").style(f"color:{n.color}")
        if not goal or not goal["enabled"]:
            ui.label("No goal set").classes("ph-muted text-xs")
            return

        ul, hl = goal["unhealthy_low"], goal["healthy_low"]
        ideal, hh, uh = goal["ideal"], goal["healthy_high"], goal["unhealthy_high"]
        dmax = max(uh, total, 1.0) * 1.15
        span = dmax or 1.0

        def pct(v: float) -> float:
            return max(0.0, min(100.0, v / span * 100))

        p_ul, p_hl, p_id, p_hh, p_uh = pct(ul), pct(hl), pct(ideal), pct(hh), pct(uh)
        gradient = (
            f"linear-gradient(to right, {theme.WARN} 0%, {theme.WARN} {p_ul:.2f}%, "
            f"{theme.ACCENT} {p_hl:.2f}%, {theme.GOOD} {p_id:.2f}%, "
            f"{theme.ACCENT} {p_hh:.2f}%, {theme.WARN} {p_uh:.2f}%, "
            f"{theme.WARN} 100%)")
        with ui.element("div").classes("w-full").style(
                f"height:14px;border-radius:8px;background:{gradient};"
                "position:relative;margin-top:2px").tooltip(
                f'Unhealthy < {fmt(hl, n.unit)} · Ideal {fmt(ideal, n.unit)} · '
                f'Unhealthy > {fmt(hh, n.unit)}'):
            ui.element("div").style(
                f"position:absolute;top:-3px;left:{pct(total):.2f}%;"
                "transform:translateX(-50%);width:4px;height:20px;"
                f"background:{theme.INK};border-radius:2px;"
                "box-shadow:0 0 0 2px white")
        with ui.row().classes("items-center justify-between w-full"):
            ui.label(fmt(hl, n.unit)).classes("ph-muted ph-num").style(
                "font-size:10px")
            ui.label(f'ideal {fmt(ideal, n.unit)}').classes(
                "ph-muted ph-num").style("font-size:10px")
            ui.label(fmt(hh, n.unit)).classes("ph-muted ph-num").style(
                "font-size:10px")


def goal_bar(nutrient_key: str, total: float, goal: dict | None) -> None:
    n = BY_KEY[nutrient_key]
    with ui.column().classes("gap-1 w-full"):
        with ui.row().classes("items-baseline justify-between w-full gap-2"):
            ui.label(n.label).classes("text-sm")
            with ui.row().classes("items-baseline gap-1"):
                ui.label(fmt(total, n.unit)).classes("ph-num text-sm").style(
                    f"color:{n.color}")
                if goal and goal["enabled"]:
                    ui.label(f'/ {fmt(goal["target"], n.unit)} {n.unit}').classes(
                        "ph-num text-xs ph-muted")
                else:
                    ui.label(n.unit).classes("text-xs ph-muted")
        if goal and goal["enabled"] and goal["target"]:
            pct = min(total / goal["target"], 1.0)
            bad = total > goal["target"] and goal["direction"] == "max"
            fill = theme.WARN if bad else n.color
            with ui.element("div").classes("w-full").style(
                    "height:8px;border-radius:6px;background:#eef0ec;overflow:hidden"):
                ui.element("div").style(
                    f"height:100%;width:{pct*100:.1f}%;background:{fill};"
                    "border-radius:6px;transition:width .3s ease")
