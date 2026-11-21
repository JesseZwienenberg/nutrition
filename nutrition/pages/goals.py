"""Goals: five thresholds per nutrient — unhealthy low, healthy low, ideal,
healthy high, unhealthy high — describing the whole healthy range at once."""
from __future__ import annotations

from nicegui import ui

from nutrition.core import theme

from ..db import NutritionDB
from ..nutrients import DISPLAY_NUTRIENTS

_THRESHOLDS = [
    ("unhealthy_low", "Unhealthy low"),
    ("healthy_low", "Healthy low"),
    ("ideal", "Ideal"),
    ("healthy_high", "Healthy high"),
    ("unhealthy_high", "Unhealthy high"),
]


def render(db: NutritionDB) -> None:
    with theme.page_shell("Goals", subtitle="What to aim for", active="goals"):
        ui.label("For each nutrient, set the range from unhealthy-low through "
                 "ideal to unhealthy-high. Switch on only what you want to "
                 "track.").classes("ph-muted text-sm")

        goals = db.goals()
        grid = ui.element("div").classes("ph-grid w-full").style(
            "grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr))")
        for n in DISPLAY_NUTRIENTS:
            default = dict(zip((k for k, _ in _THRESHOLDS),
                               n.default_thresholds or (0, 0, 0, 0, 0)))
            g = goals.get(n.key, {"enabled": 0, **default})
            with grid:
                with ui.element("div").classes("ph-card w-full").style("padding:16px"):
                    with ui.row().classes("items-center gap-3 w-full no-wrap"):
                        ui.element("div").style(
                            f"width:10px;height:28px;border-radius:4px;"
                            f"background:{n.color}")
                        ui.label(n.label).classes("text-base grow")
                        enabled = ui.switch(value=bool(g["enabled"])).props("dense")

                    inputs = {}
                    with ui.row().classes("gap-2 w-full").style(
                            "flex-wrap:wrap;margin-top:8px"):
                        for key, label in _THRESHOLDS:
                            inputs[key] = ui.number(
                                label, value=g.get(key, 0) or 0, step=1).props(
                                f"outlined dense suffix={n.unit}").classes(
                                "ph-num").style("flex:1 1 118px")

                    warning = ui.row().classes("items-center gap-1 no-wrap").style(
                        "margin-top:6px;display:none")
                    with warning:
                        ui.icon("warning", color="amber-8").classes("text-sm")
                        ui.label("Thresholds work best in order: unhealthy low ≤ "
                                 "healthy low ≤ ideal ≤ healthy high ≤ unhealthy "
                                 "high.").classes("text-xs").style(f"color:{theme.NOTE}")

                    def values(inputs=inputs) -> dict[str, float]:
                        return {k: float(inp.value or 0) for k, inp in inputs.items()}

                    def refresh_warning(inputs=inputs, warning=warning) -> None:
                        v = values(inputs)
                        ordered = (v["unhealthy_low"] <= v["healthy_low"] <=
                                  v["ideal"] <= v["healthy_high"] <=
                                  v["unhealthy_high"])
                        warning.style(f"display:{'none' if ordered else 'flex'}")

                    def _save(_=None, key=n.key, en=enabled, inputs=inputs,
                              warning=warning) -> None:
                        refresh_warning(inputs, warning)
                        db.set_goal(key, enabled=bool(en.value), **values(inputs))

                    refresh_warning(inputs, warning)
                    enabled.on_value_change(_save)
                    for inp in inputs.values():
                        inp.on("blur", _save)

        ui.label("Changes save automatically.").classes("ph-muted text-xs")
        ui.button("How the day grade is calculated", icon="tune",
                  on_click=lambda: ui.navigate.to("/settings")).props(
            "flat no-caps dense color=primary")
