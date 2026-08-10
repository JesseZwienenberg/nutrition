"""Goals: turn a goal on for any nutrient and set its target + direction."""
from __future__ import annotations

from nicegui import ui

from core import theme

from ..db import NutritionDB
from ..nutrients import NUTRIENTS
from ..ui import subnav

_DIRECTIONS = {"min": "at least", "target": "around", "max": "at most"}


def render(db: NutritionDB) -> None:
    with theme.shell("Nutrition", subtitle="Goals",
                     home_url="http://localhost:8000", accent="#e08a3c"):
        subnav("/goals")
        ui.label("Switch on a goal for any nutrient you care about. You can track "
                 "everything but only set goals for what matters to you.").classes(
            "ph-muted text-sm")

        goals = db.goals()
        with ui.element("div").classes("ph-card p-4 w-full"):
            for n in NUTRIENTS:
                g = goals.get(n.key, {"target": n.default_goal or 0,
                                      "direction": n.goal_dir, "enabled": 0})
                with ui.row().classes("items-center gap-3 w-full py-2").style(
                        "border-top:1px solid var(--ph-line)"):
                    ui.element("div").style(
                        f"width:8px;height:22px;border-radius:3px;background:{n.color}")
                    ui.label(n.label).classes("text-sm").style("width:120px")

                    enabled = ui.switch(value=bool(g["enabled"])).props("dense")
                    direction = ui.select(
                        _DIRECTIONS, value=g["direction"]).props(
                        "outlined dense").classes("w-36")
                    target = ui.number(value=g["target"], min=0, step=1).props(
                        f"outlined dense suffix={n.unit}").classes("w-32")

                    def _save(_=None, key=n.key, en=enabled, di=direction, ta=target):
                        db.set_goal(key, float(ta.value or 0), di.value,
                                    bool(en.value))
                    enabled.on_value_change(_save)
                    direction.on_value_change(_save)
                    target.on("blur", _save)

        ui.label("Changes save automatically.").classes("ph-muted text-xs")
