"""Goals: turn a goal on for any nutrient and set target + direction."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..db import NutritionDB
from ..nutrients import NUTRIENTS
from ..ui import NAV

_DIRECTIONS = {"min": "at least", "target": "around", "max": "at most"}


def render(db: NutritionDB) -> None:
    with theme.page_shell("Goals", subtitle="What to aim for", active="goals"):
        ui.label("Switch on a goal for anything you care about. You can track "
                 "everything and set goals for only what matters.").classes(
            "ph-muted text-sm")

        goals = db.goals()
        grid = ui.element("div").classes("ph-grid w-full").style(
            "grid-template-columns:repeat(auto-fit,minmax(300px,1fr))")
        for n in NUTRIENTS:
            g = goals.get(n.key, {"target": n.default_goal or 0,
                                  "direction": n.goal_dir, "enabled": 0})
            with grid:
              with ui.element("div").classes("ph-card w-full").style("padding:16px"):
                with ui.row().classes("items-center gap-3 w-full no-wrap"):
                    ui.element("div").style(
                        f"width:10px;height:28px;border-radius:4px;background:{n.color}")
                    ui.label(n.label).classes("text-base grow")
                    enabled = ui.switch(value=bool(g["enabled"])).props("dense")
                with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                        "margin-top:8px"):
                    direction = ui.select(_DIRECTIONS, value=g["direction"]).props(
                        "outlined dense").classes("grow")
                    target = ui.number(value=g["target"], min=0, step=1).props(
                        f"outlined dense suffix={n.unit}").classes("w-32")

                def _save(_=None, key=n.key, en=enabled, di=direction, ta=target):
                    db.set_goal(key, float(ta.value or 0), di.value, bool(en.value))
                enabled.on_value_change(_save)
                direction.on_value_change(_save)
                target.on("blur", _save)

        ui.label("Changes save automatically.").classes("ph-muted text-xs")
