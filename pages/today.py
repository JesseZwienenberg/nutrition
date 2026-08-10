"""Today: the daily logging screen."""
from __future__ import annotations

from nicegui import ui

from core import ai, theme

from ..db import NutritionDB, today_iso
from ..nutrients import BY_KEY, MACRO_KCAL_PER_G, NUTRIENTS
from ..ui import fmt, goal_bar, subnav


def render(db: NutritionDB) -> None:
    state = {"day": today_iso()}

    with theme.shell("Nutrition", subtitle="Daily log",
                     home_url="http://localhost:8000", accent="#e08a3c"):
        subnav("/")

        # date control
        with ui.row().classes("items-center gap-3"):
            ui.icon("event").classes("ph-muted")
            date_in = ui.date(value=state["day"]).props("dense").style("display:none")
            with ui.input("Date").props("dense outlined").classes("w-44") as di:
                di.value = state["day"]
                with di.add_slot("append"):
                    ui.icon("edit_calendar").classes("cursor-pointer").on(
                        "click", lambda: menu.open())
                with ui.menu() as menu:
                    ui.date(value=state["day"],
                            on_change=lambda e: _change_day(e.value)).props("minimal")

            def _change_day(value):
                if value:
                    state["day"] = value
                    di.value = value
                    menu.close()
                    entries.refresh()
                    summary.refresh()

        with ui.row().classes("w-full gap-6 no-wrap items-start").style(
                "flex-wrap:wrap"):
            # ---- main column: add + entries ----
            with ui.column().classes("gap-4 grow").style("min-width:340px;flex:2"):
                _add_card(db, state, lambda: (entries.refresh(), summary.refresh()))

                @ui.refreshable
                def entries() -> None:
                    rows = db.entries_for_day(state["day"])
                    with ui.element("div").classes("ph-card p-4 w-full"):
                        theme.section(f"Logged · {len(rows)} item(s)")
                        if not rows:
                            ui.label("Nothing logged yet. Add your first food above."
                                     ).classes("ph-muted text-sm mt-2")
                            return
                        for r in rows:
                            _entry_row(db, r, lambda: (entries.refresh(), summary.refresh()))
                entries()

            # ---- side column: summary ----
            with ui.column().classes("gap-4").style("min-width:300px;flex:1"):
                @ui.refreshable
                def summary() -> None:
                    totals = db.totals_for_day(state["day"])
                    goals = db.goals()
                    with ui.element("div").classes("ph-card p-4 w-full"):
                        theme.section("Energy breakdown")
                        _macro_donut(totals)
                    with ui.element("div").classes("ph-card p-4 w-full"):
                        theme.section("Totals vs. goals")
                        with ui.column().classes("gap-3 mt-2 w-full"):
                            for n in NUTRIENTS:
                                goal_bar(n.key, totals[n.key], goals.get(n.key))
                summary()

                _claude_card(db, state)


def _add_card(db, state, on_added) -> None:
    foods = db.foods()
    options = {f["id"]: f'{f["name"]}{" · " + f["brand"] if f["brand"] else ""}'
               for f in foods}
    by_id = {f["id"]: f for f in foods}

    with ui.element("div").classes("ph-card p-4 w-full"):
        theme.section("Add food")
        with ui.row().classes("items-end gap-3 w-full mt-2").style("flex-wrap:wrap"):
            sel = ui.select(options, label="Food", with_input=True).props(
                "outlined dense").classes("grow").style("min-width:200px")
            grams = ui.number("Grams", value=100, min=0, step=5).props(
                "outlined dense").classes("w-28")
            hint = ui.label("").classes("ph-muted text-xs w-full")

            def _on_pick(e):
                food = by_id.get(e.value)
                if food:
                    grams.value = food["serving_grams"] or 100
                    label = food["serving_label"] or "serving"
                    hint.text = (f'1 {label} ≈ {fmt(food["serving_grams"], "g")} g · '
                                 f'values per 100 g stored in library')
            sel.on_value_change(_on_pick)

            def _add():
                if not sel.value or not grams.value:
                    ui.notify("Pick a food and an amount", type="warning")
                    return
                db.add_entry(state["day"], sel.value, float(grams.value))
                food = by_id.get(sel.value, {})
                ui.notify(f'Added {food.get("name", "food")}', type="positive")
                sel.value = None
                on_added()
            ui.button("Add", icon="add", on_click=_add).props("no-caps color=primary")

        if not foods:
            ui.label("Your library is empty — add foods under Library first."
                     ).classes("ph-muted text-sm")


def _entry_row(db, r, on_change) -> None:
    with ui.row().classes("items-center gap-3 w-full py-2").style(
            "border-top:1px solid var(--ph-line)"):
        with ui.column().classes("gap-0 grow").style("min-width:120px"):
            ui.label(r["name"]).classes("text-sm")
            ui.label(f'{fmt(r["energy_kcal"], "kcal")} kcal · '
                     f'P {fmt(r["protein_g"], "g")} · C {fmt(r["carbs_g"], "g")} · '
                     f'F {fmt(r["fat_g"], "g")}').classes("ph-muted text-xs ph-num")
        g = ui.number(value=r["grams"], min=0, step=5).props(
            "dense outlined suffix=g").classes("w-24")

        def _save(e, entry_id=r["entry_id"]):
            if e.value:
                db.update_entry_grams(entry_id, float(e.value))
                on_change()
        g.on("blur", lambda e, eid=r["entry_id"], inp=g: (
            db.update_entry_grams(eid, float(inp.value)), on_change()))
        ui.button(icon="delete", on_click=lambda eid=r["entry_id"]: (
            db.delete_entry(eid), on_change())).props("flat dense color=grey-6")


def _macro_donut(totals: dict) -> None:
    kcal = {BY_KEY[k].label: round(v * MACRO_KCAL_PER_G[k])
            for k, v in totals.items() if k in MACRO_KCAL_PER_G}
    total_kcal = sum(kcal.values())
    if total_kcal == 0:
        ui.label("Log something to see your macro split.").classes(
            "ph-muted text-sm mt-2")
        return
    colors = [BY_KEY["protein_g"].color, BY_KEY["carbs_g"].color, BY_KEY["fat_g"].color]
    ui.echart({
        "tooltip": {"trigger": "item", "formatter": "{b}: {c} kcal ({d}%)"},
        "legend": {"bottom": 0, "textStyle": {"fontSize": 11}},
        "color": colors,
        "series": [{
            "type": "pie", "radius": ["52%", "72%"], "avoidLabelOverlap": True,
            "label": {"show": True, "formatter": "{d}%", "fontSize": 11},
            "data": [{"name": name, "value": val} for name, val in kcal.items()],
        }],
    }).classes("w-full").style("height:220px")


def _claude_card(db, state) -> None:
    with ui.element("div").classes("ph-card p-4 w-full"):
        theme.section("Ask Claude")
        available = ai.is_available()
        box = ui.textarea(
            placeholder="e.g. Am I low on protein this week? What could I add?"
        ).props("outlined dense autogrow").classes("w-full mt-2")
        answer = ui.markdown("").classes("text-sm mt-2")

        def _ask():
            question = (box.value or "").strip()
            if not question:
                return
            totals = db.totals_for_day(state["day"])
            context = "Today's totals: " + ", ".join(
                f'{BY_KEY[k].label} {v:.0f}{BY_KEY[k].unit}'
                for k, v in totals.items())
            answer.content = "_Thinking…_"
            try:
                reply = ai.ask(f"{context}\n\nQuestion: {question}",
                               system="You are a concise, practical nutrition "
                                      "assistant. Answer in a few sentences.")
                answer.content = reply
            except Exception as exc:  # noqa: BLE001
                answer.content = f"⚠️ {exc}"

        btn = ui.button("Ask", icon="auto_awesome", on_click=_ask).props(
            "no-caps color=primary")
        if not available:
            box.disable()
            btn.disable()
            ui.label("Add an Anthropic API key in the hub Settings to enable this "
                     "(uses the paid API, separate from Claude Pro).").classes(
                "ph-muted text-xs mt-1")
