"""Goals: five thresholds per nutrient — unhealthy low, healthy low, ideal,
healthy high, unhealthy high — describing the whole healthy range at once.

A goal can be set per day (grams, as always) or relative to the day's energy:
per 1,000 kcal, or as a share of the calories. Then it grows and shrinks with
how much was eaten that day (nutrients.goal_scale, planner.goals_for)."""
from __future__ import annotations

from nicegui import ui

from nutrition.core import theme

from ..db import NutritionDB
from ..nutrients import DISPLAY_NUTRIENTS, REFERENCE_KCAL, goal_scale, goal_units
from ..ui import fmt

_THRESHOLDS = [
    ("unhealthy_low", "Unhealthy low"),
    ("healthy_low", "Healthy low"),
    ("ideal", "Ideal"),
    ("healthy_high", "Healthy high"),
    ("unhealthy_high", "Unhealthy high"),
]

_UNIT_TEXT = {"g": "{unit} per day", "per_1000_kcal": "{unit} per 1,000 kcal",
              "pct_energy": "% of the day's kcal"}


def _suffix(unit_of_nutrient: str, unit: str) -> str:
    """Short enough for the number boxes; the choice above them says it in full."""
    return {"per_1000_kcal": f"{unit_of_nutrient}/1000", "pct_energy": "%"}.get(
        unit, unit_of_nutrient)


def render(db: NutritionDB) -> None:
    with theme.page_shell("Goals", subtitle="What to aim for", active="goals"):
        ui.label("For each nutrient, set the range from unhealthy-low through "
                 "ideal to unhealthy-high. Switch on only what you want to "
                 "track.").classes("ph-muted text-sm")
        ui.label("A goal can also be set per 1,000 kcal or as a share of your "
                 "calories. Then it grows and shrinks with how much you eat "
                 "that day, so a big training day is not over its limits by "
                 "size alone.").classes("ph-muted text-sm")

        goals = db.goals()
        energy_ideal = (goals.get("energy_kcal") or {}).get("ideal") or 0
        reference = energy_ideal if energy_ideal > 0 else REFERENCE_KCAL
        day_words = (f"on a {fmt(reference, 'kcal')} kcal day (your calorie goal)"
                     if energy_ideal > 0 else f"on a {fmt(reference, 'kcal')} kcal day")
        grid = ui.element("div").classes("ph-grid w-full").style(
            "grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr))")
        for n in DISPLAY_NUTRIENTS:
            default = dict(zip((k for k, _ in _THRESHOLDS),
                               n.default_thresholds or (0, 0, 0, 0, 0)))
            g = goals.get(n.key, {"enabled": 0, **default})
            unit = g.get("unit", "g")
            as_set = g.get("stored") or g          # the numbers in the goal's own unit
            units = goal_units(n.key)
            state = {"unit": unit}
            with grid:
                with ui.element("div").classes("ph-card w-full").style("padding:16px"):
                    with ui.row().classes("items-center gap-3 w-full no-wrap"):
                        ui.element("div").style(
                            f"width:10px;height:28px;border-radius:4px;"
                            f"background:{n.color}")
                        ui.label(n.label).classes("text-base grow")
                        enabled = ui.switch(value=bool(g["enabled"])).props("dense")

                    unit_box = None
                    if len(units) > 1:
                        with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                                "margin-top:6px"):
                            ui.label("Set in").classes("ph-muted text-sm")
                            unit_box = ui.select(
                                {u: _UNIT_TEXT[u].format(unit=n.unit) for u in units},
                                value=unit).props(
                                'outlined dense options-dense '
                                f'aria-label="{n.label} goal set in"').classes(
                                "grow").mark(f"goal-unit-{n.key}")

                    inputs = {}
                    with ui.row().classes("gap-2 w-full").style(
                            "flex-wrap:wrap;margin-top:8px"):
                        for key, label in _THRESHOLDS:
                            inputs[key] = ui.number(
                                label, value=as_set.get(key, 0) or 0,
                                step=1 if unit == "g" else 0.5).props(
                                f'outlined dense suffix="{_suffix(n.unit, unit)}"'
                                ).classes("ph-num").style("flex:1 1 118px").mark(
                                f"goal-{n.key}-{key}")

                    in_grams = ui.label("").classes("ph-muted text-xs").style(
                        "margin-top:6px").mark(f"goal-grams-{n.key}")

                    warning = ui.row().classes("items-center gap-1 no-wrap").style(
                        "margin-top:6px;display:none")
                    with warning:
                        ui.icon("warning", color="amber-8").classes("text-sm")
                        ui.label("Thresholds work best in order: unhealthy low ≤ "
                                 "healthy low ≤ ideal ≤ healthy high ≤ unhealthy "
                                 "high.").classes("text-xs").style(f"color:{theme.NOTE}")

                    def values(inputs=inputs) -> dict[str, float]:
                        return {k: float(inp.value or 0) for k, inp in inputs.items()}

                    def show_grams(inputs=inputs, label=in_grams, state=state,
                                   key=n.key, own=n.unit) -> None:
                        if state["unit"] == "g":
                            label.set_visibility(False)
                            return
                        factor = goal_scale(key, state["unit"], reference)
                        numbers = " · ".join(fmt(v * factor, own)
                                             for v in values(inputs).values())
                        label.set_text(f"= {numbers} {own} {day_words}; more on "
                                       "bigger days, less on smaller ones.")
                        label.set_visibility(True)

                    def refresh_warning(inputs=inputs, warning=warning) -> None:
                        v = values(inputs)
                        ordered = (v["unhealthy_low"] <= v["healthy_low"] <=
                                  v["ideal"] <= v["healthy_high"] <=
                                  v["unhealthy_high"])
                        warning.style(f"display:{'none' if ordered else 'flex'}")

                    def _save(_=None, key=n.key, en=enabled, inputs=inputs,
                              warning=warning, state=state, show=show_grams) -> None:
                        refresh_warning(inputs, warning)
                        show(inputs)
                        db.set_goal(key, enabled=bool(en.value), unit=state["unit"],
                                    **values(inputs))

                    def change_unit(e, key=n.key, own=n.unit, inputs=inputs,
                                    state=state, save=_save) -> None:
                        """Keep the goal's meaning: the numbers are converted so
                        they come to the same grams on a day at the reference."""
                        old, new = state["unit"], e.value
                        if not new or new == old:
                            return
                        rate = goal_scale(key, old, reference) / goal_scale(key, new, reference)
                        for inp in inputs.values():
                            # two decimals in a relative unit, or 25 g comes back as 24.8
                            inp.value = round(float(inp.value or 0) * rate,
                                              1 if new == "g" else 2)
                            inp.props(f'suffix="{_suffix(own, new)}" '
                                      f'step={1 if new == "g" else 0.5}')
                        state["unit"] = new
                        save()

                    refresh_warning(inputs, warning)
                    show_grams(inputs)
                    enabled.on_value_change(_save)
                    if unit_box is not None:
                        unit_box.on_value_change(change_unit)
                    for inp in inputs.values():
                        inp.on("blur", _save)

        ui.label("Changes save automatically.").classes("ph-muted text-xs")
        ui.button("How the day grade is calculated", icon="tune",
                  on_click=lambda: ui.navigate.to("/settings")).props(
            "flat no-caps dense color=primary")
