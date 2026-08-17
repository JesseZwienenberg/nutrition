"""Plan a day: pick the foods you already want to eat today, and get one
smart, interactive suggestion at a time for what else would get you close
to your nutrition goals — accept it into the plan or say "not today" and
get a different one. See apps/nutrition/planner.py for the scoring."""
from __future__ import annotations

from nicegui import ui

from core import theme

from .. import planner
from ..db import NutritionDB, today_iso
from ..nutrients import DISPLAY_NUTRIENTS
from ..ui import fmt, food_thumb, portion_inputs, threshold_bar


def render(db: NutritionDB) -> None:
    all_foods = db.foods()
    by_id = {f["id"]: f for f in all_foods}
    goals = db.goals()
    any_goals = any(g["enabled"] for g in goals.values())

    # picked: [{food_id, grams, source}], source is "picked" or "suggested"
    state: dict = {"picked": [], "declined": set(), "suggestion": None}

    with theme.page_shell("Plan a day", subtitle="Build a day around your goals",
                          active="foods"):
        if not all_foods:
            with theme.card(pad=40):
                with ui.column().classes("items-center w-full gap-2"):
                    ui.icon("restaurant_menu").classes("text-5xl").style(
                        f"color:{theme.LINE}")
                    ui.label("Add some foods first").classes("ph-muted")
                    ui.button("Go to Foods", on_click=lambda: (
                        ui.navigate.to("/library"))).props(
                        "flat no-caps color=primary")
            return

        ui.label("What do you want to eat today?").classes(
            "ph-display text-xl")
        with ui.row().classes("items-end gap-2 w-full no-wrap").style(
                "flex-wrap:wrap;margin-bottom:6px"):
            picker = ui.select(
                {f["id"]: f'{f["name"]}{" (meal)" if f["is_meal"] else ""}'
                 for f in all_foods},
                label="Add a food", with_input=True).props(
                "outlined dense").classes("grow").style("min-width:220px")

            def on_add() -> None:
                fid = picker.value
                if not fid or any(p["food_id"] == fid for p in state["picked"]):
                    picker.value = None
                    return
                add_food(fid, source="picked")
                picker.value = None
            ui.button(icon="add", on_click=on_add).props(
                "round unelevated color=primary")
            ui.button("Load today's log", icon="download",
                     on_click=lambda: load_today()).props(
                "flat no-caps dense color=primary")

        with theme.card(pad=16, cls="w-full"):
            plan_holder = ui.column().classes("w-full gap-0")

        ui.label("Suggested for you").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=20, cls="w-full"):
            suggestion_holder = ui.column().classes("w-full")

        ui.label("Progress toward your goals").classes(
            "ph-display text-xl").style("margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            progress_holder = ui.column().classes("w-full gap-4")

        def current_totals() -> dict[str, float]:
            items = [(by_id[p["food_id"]], p["grams"]) for p in state["picked"]
                     if p["food_id"] in by_id]
            return planner.plan_totals(items)

        def draw_plan() -> None:
            plan_holder.clear()
            with plan_holder:
                if not state["picked"]:
                    ui.label("Nothing yet — add a food above, or accept a "
                             "suggestion below.").classes("ph-muted text-sm")
                    return
                for i, p in enumerate(state["picked"]):
                    food = by_id.get(p["food_id"])
                    if not food:
                        continue
                    with ui.row().classes(
                            "items-center gap-3 w-full no-wrap").style(
                            "padding:8px 0;"
                            f'{"border-top:1px solid var(--ph-line);" if i else ""}'):
                        food_thumb(food, size=44)
                        with ui.column().classes("gap-0 grow"):
                            ui.label(food["name"]).classes(
                                "text-sm font-medium").style(
                                "overflow:hidden;text-overflow:ellipsis;"
                                "white-space:nowrap")
                            if p["source"] == "suggested":
                                ui.label("Suggested").classes(
                                    "text-xs").style(f"color:{theme.CAUTION}")
                        portion_inputs(
                            food["serving_grams"], p["grams"],
                            lambda gv, fid=p["food_id"]: set_grams(fid, gv))
                        ui.button(icon="close", on_click=(
                            lambda fid=p["food_id"]: remove_food(fid))).props(
                            "flat round dense size=sm color=grey-6")
                with ui.row().classes("w-full justify-between items-center").style(
                        "margin-top:10px"):
                    ui.button("Start over", icon="refresh",
                             on_click=reset_plan).props(
                        "flat no-caps color=grey-7")
                    ui.button("Add this plan to Today", icon="today",
                             on_click=log_plan).props(
                        "unelevated no-caps color=primary")

        def draw_progress() -> None:
            progress_holder.clear()
            totals = current_totals()
            with progress_holder:
                for n in DISPLAY_NUTRIENTS:
                    threshold_bar(n.key, totals[n.key], goals.get(n.key))

        def draw_suggestion() -> None:
            suggestion_holder.clear()
            with suggestion_holder:
                if not any_goals:
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:20px 0"):
                        ui.icon("flag").classes("text-4xl").style(
                            f"color:{theme.LINE}")
                        ui.label("Set some goals to get suggestions").classes(
                            "ph-muted")
                        ui.button("Go to Goals", on_click=lambda: (
                            ui.navigate.to("/goals"))).props(
                            "flat no-caps color=primary")
                    return
                s = state["suggestion"]
                if s is None:
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:20px 0"):
                        ui.icon("check_circle").classes("text-4xl").style(
                            f"color:{theme.GOOD}")
                        ui.label("You're set for today!" if state["picked"]
                                 else "Add a food above to get your first "
                                 "suggestion").classes("ph-muted")
                    return
                food = s.food
                with ui.row().classes(
                        "items-center gap-4 w-full no-wrap").style(
                        "flex-wrap:wrap"):
                    food_thumb(food, size=64)
                    with ui.column().classes("gap-0 grow").style(
                            "min-width:180px"):
                        ui.label(food["name"]).classes(
                            "text-lg font-medium")
                        ui.label(f'{fmt(s.grams, "g")} g').classes(
                            "ph-num text-sm font-medium").style(
                            f"color:{theme.PRIMARY}")
                        ui.label(s.reason).classes("ph-muted text-sm").style(
                            "margin-top:2px")
                    with ui.row().classes("gap-2 no-wrap"):
                        ui.button("Not today", on_click=decline_suggestion).props(
                            "flat no-caps color=grey-7")
                        ui.button("Add to plan", icon="check",
                                 on_click=accept_suggestion).props(
                            "unelevated no-caps color=primary")

        def refresh_suggestion() -> None:
            totals = current_totals()
            exclude = {p["food_id"] for p in state["picked"]} | state["declined"]
            # Products marked "not eaten on its own" (e.g. cooking butter,
            # pesto) are fine as meal ingredients but should never be
            # suggested by themselves — only meals are exempt from this.
            # Estimates (rough guesses at food eaten elsewhere) are never
            # suggested at all — they're not something you can reliably add
            # more of on demand.
            candidates = [f for f in all_foods if f["id"] not in exclude
                         and (f["is_meal"] or f["standalone"])
                         and not f["is_estimate"]]
            state["suggestion"] = (planner.suggest(totals, goals, candidates)
                                   if any_goals else None)
            draw_suggestion()

        def refresh_all() -> None:
            draw_plan()
            draw_progress()
            refresh_suggestion()

        def add_food(food_id: int, *, grams: float | None = None,
                    source: str = "picked") -> None:
            food = by_id[food_id]
            if grams is None:
                grams = float(food["serving_grams"] or 100)
            state["picked"].append(
                {"food_id": food_id, "grams": grams, "source": source})
            refresh_all()

        def remove_food(food_id: int) -> None:
            state["picked"] = [p for p in state["picked"]
                               if p["food_id"] != food_id]
            refresh_all()

        def set_grams(food_id: int, grams: float) -> None:
            for p in state["picked"]:
                if p["food_id"] == food_id:
                    p["grams"] = grams
            draw_progress()
            refresh_suggestion()

        def accept_suggestion() -> None:
            s = state["suggestion"]
            if s:
                add_food(s.food["id"], grams=s.grams, source="suggested")

        def decline_suggestion() -> None:
            s = state["suggestion"]
            if s:
                state["declined"].add(s.food["id"])
                refresh_suggestion()

        def reset_plan() -> None:
            state["picked"] = []
            state["declined"] = set()
            refresh_all()

        def load_today() -> None:
            entries = db.entries_for_day(today_iso())
            if not entries:
                ui.notify("Nothing logged for today yet", type="warning")
                return
            merged: dict[int, float] = {}
            for e in entries:
                merged[e["food_id"]] = merged.get(e["food_id"], 0.0) + e["grams"]
            picked_ids = {p["food_id"] for p in state["picked"]}
            added = 0
            for fid, grams in merged.items():
                if fid in picked_ids or fid not in by_id:
                    continue
                state["picked"].append(
                    {"food_id": fid, "grams": grams, "source": "picked"})
                added += 1
            if added:
                refresh_all()
            ui.notify(f'Added {added} food(s) already logged today'
                     if added else "Already in your plan", type="positive")

        def log_plan() -> None:
            day = today_iso()
            for p in state["picked"]:
                db.add_entry(day, p["food_id"], p["grams"])
            ui.notify(f'Added {len(state["picked"])} item(s) to today\'s log',
                     type="positive")
            ui.navigate.to("/today")

        refresh_all()
