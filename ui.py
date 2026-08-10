"""Small reusable UI pieces for the nutrition app."""
from __future__ import annotations

from nicegui import ui

from core import theme

from .nutrients import BY_KEY

_TABS = [
    ("Today", "/", "today"),
    ("Library", "/library", "menu_book"),
    ("Trends", "/trends", "insights"),
    ("Goals", "/goals", "flag"),
]


def fmt(value: float, unit: str) -> str:
    """Human number: no trailing .0 for whole values."""
    if unit == "kcal":
        return f"{value:,.0f}"
    if value >= 100:
        return f"{value:,.0f}"
    return f"{value:.1f}".rstrip("0").rstrip(".")


def subnav(active_path: str) -> None:
    with ui.row().classes("gap-1 w-full"):
        for label, path, icon in _TABS:
            is_active = path == active_path
            btn = ui.button(label, icon=icon,
                            on_click=lambda p=path: ui.navigate.to(p))
            btn.props(f'flat no-caps {"color=primary" if is_active else "color=grey-7"}')
            if is_active:
                btn.style(f"background:{theme.PRIMARY_SOFT};border-radius:10px")


def goal_bar(nutrient_key: str, total: float, goal: dict | None) -> None:
    """A labelled progress bar of today's total against its goal (if set)."""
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
            over = total > goal["target"]
            # For "max" goals, exceeding is bad -> warn colour.
            bad = over and goal["direction"] == "max"
            short = (total < goal["target"]) and goal["direction"] == "min"
            fill = theme.WARN if bad else (n.color if not short else n.color)
            with ui.element("div").classes("w-full").style(
                "height:8px;border-radius:6px;background:#eef0ec;overflow:hidden"):
                ui.element("div").style(
                    f"height:100%;width:{pct*100:.1f}%;background:{fill};"
                    "border-radius:6px;transition:width .3s ease")
