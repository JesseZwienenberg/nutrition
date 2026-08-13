"""Today: a visual daily log — photo grid, tap for detail, big button to add."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from nicegui import ui

from core import theme

from ..db import NutritionDB, today_iso
from ..nutrients import BY_KEY, NUTRIENTS
from ..ui import NAV, fmt, food_square, food_thumb, macro_line, open_day_picker


def _nice_date(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d:%A} {d.day} {d:%b}"


def _valid_day(day: str | None) -> str:
    if day:
        try:
            return date.fromisoformat(day).isoformat()
        except ValueError:
            pass
    return today_iso()


def render(db: NutritionDB, day: str | None = None) -> None:
    state = {"day": _valid_day(day)}

    with theme.page_shell("", active="today", show_title=False):
        _day_header(state)

        def refresh_all():
            summary.refresh()
            eaten.refresh()

        with ui.row().classes("w-full gap-5 items-start").style("flex-wrap:wrap"):
            # main column
            with ui.column().classes("gap-5").style("flex:2 1 460px;min-width:320px"):
                theme.big_button("Add food", "add",
                                 lambda: _open_add_sheet(db, state, refresh_all),
                                 sub="Pick from your foods",
                                 bg=theme.ACCENT, fg="white",
                                 icon_color="white").mark("add-food")

                @ui.refreshable
                def eaten() -> None:
                    rows = db.entries_for_day(state["day"])
                    if not rows:
                        with theme.card(pad=40):
                            with ui.column().classes("items-center w-full gap-2"):
                                ui.icon("restaurant").classes("text-5xl").style(
                                    f"color:{theme.LINE}")
                                ui.label("Nothing logged yet").classes("ph-muted")
                                ui.label("Tap “Add food” to start your day."
                                         ).classes("ph-muted text-xs")
                        return
                    with ui.element("div").classes("ph-grid w-full").style(
                            "grid-template-columns:repeat(auto-fit,minmax(150px,1fr))"):
                        for r in rows:
                            with ui.element("div").classes("ph-card ph-lift").style(
                                    "padding:10px;cursor:pointer").on(
                                    "click",
                                    lambda rr=r: _open_detail(db, rr, refresh_all)).mark(
                                    f'entry-{r["entry_id"]}'):
                                food_square(r, radius=14)
                                ui.label(r["name"]).classes(
                                    "text-sm font-medium").style("margin-top:6px")
                                ui.label(f'{fmt(r["grams"], "g")} g · '
                                         f'{fmt(r["energy_kcal"], "kcal")} kcal').classes(
                                    "ph-muted text-xs ph-num")
                eaten()

            # summary column
            with ui.column().classes("gap-5").style("flex:1 1 300px;min-width:280px"):
                @ui.refreshable
                def summary() -> None:
                    totals = db.totals_for_day(state["day"])
                    goals = db.goals()
                    cal_goal = goals.get("energy_kcal")
                    is_today = state["day"] == today_iso()
                    with theme.card(pad=22):
                        ui.label("Today's totals" if is_today else "Totals").classes(
                            "ph-muted text-sm")
                        with ui.row().classes("items-end gap-2").style("margin-top:4px"):
                            ui.label(f'{totals["energy_kcal"]:.0f}').classes(
                                "ph-num text-4xl")
                            ui.label("kcal").classes("ph-muted text-sm").style(
                                "margin-bottom:6px")
                        if cal_goal and cal_goal["enabled"] and cal_goal["target"]:
                            pct = min(totals["energy_kcal"] / cal_goal["target"], 1.0)
                            over = totals["energy_kcal"] > cal_goal["target"]
                            with ui.element("div").classes("w-full").style(
                                    "height:10px;border-radius:6px;background:#eef0ec;"
                                    "overflow:hidden;margin:8px 0 4px"):
                                ui.element("div").style(
                                    f"height:100%;width:{pct*100:.1f}%;border-radius:6px;"
                                    f"background:{theme.WARN if over else theme.ACCENT};"
                                    "transition:width .3s ease")
                            ui.label(f'of {cal_goal["target"]:.0f} kcal goal').classes(
                                "ph-muted text-xs")
                        with ui.column().classes("gap-3 w-full").style("margin-top:14px"):
                            for k in ("protein_g", "carbs_g", "fat_g", "fiber_g"):
                                _mini_macro(k, totals[k], goals.get(k))
                summary()


def _relative_label(d: date) -> str:
    delta = (d - date.today()).days
    if delta == -1:
        return "Yesterday"
    if delta == 1:
        return "Tomorrow"
    return f"{-delta} days ago" if delta < 0 else f"In {delta} days"


def _day_header(state: dict) -> None:
    d = date.fromisoformat(state["day"])
    is_today = state["day"] == today_iso()

    def go(delta: int) -> None:
        ui.navigate.to(f"/today/{(d + timedelta(days=delta)).isoformat()}")

    with ui.column().classes("gap-0").style("margin-bottom:2px"):
        with ui.row().classes("items-center gap-1"):
            ui.button(icon="chevron_left", on_click=lambda: go(-1)).props(
                "flat round dense color=dark")
            ui.label("Today" if is_today else _nice_date(state["day"])).classes(
                "ph-display text-4xl leading-none")
            ui.button(icon="chevron_right", on_click=lambda: go(1)).props(
                "flat round dense color=dark")
            ui.button(icon="calendar_month",
                      on_click=lambda: open_day_picker(state["day"])).props(
                "flat round dense color=dark").style("margin-left:4px")
        subtitle = _nice_date(state["day"]) if is_today else _relative_label(d)
        ui.label(subtitle).classes("ph-muted text-sm").style(
            "margin-top:6px;margin-left:4px")


def _mini_macro(key, total, goal) -> None:
    n = BY_KEY[key]
    with ui.column().classes("gap-1 w-full"):
        with ui.row().classes("items-baseline justify-between w-full"):
            with ui.row().classes("items-center gap-2"):
                ui.element("div").style(
                    f"width:8px;height:8px;border-radius:50%;background:{n.color}")
                ui.label(n.label).classes("text-sm")
            g_txt = (f'/ {fmt(goal["target"], n.unit)}'
                     if goal and goal["enabled"] else "")
            ui.label(f'{fmt(total, n.unit)}{g_txt} {n.unit}').classes(
                "ph-num text-sm").style(f"color:{n.color}")
        if goal and goal["enabled"] and goal["target"]:
            pct = min(total / goal["target"], 1.0)
            over = total > goal["target"] and goal["direction"] == "max"
            with ui.element("div").classes("w-full").style(
                    "height:6px;border-radius:5px;background:#eef0ec;overflow:hidden"):
                ui.element("div").style(
                    f"height:100%;width:{pct*100:.1f}%;border-radius:5px;"
                    f"background:{theme.WARN if over else n.color}")


# --- add sheet (bottom-sheet food picker) ------------------------------------
def _open_add_sheet(db, state, refresh_all) -> None:
    foods = db.foods()
    sheet_state = {"mode": "list", "food": None, "grams": 100.0}

    with ui.dialog() as dialog, ui.element("div").classes("ph-card").style(
            "width:92vw;max-width:560px;max-height:88vh;overflow-y:auto;padding:18px"):

        @ui.refreshable
        def body() -> None:
            if sheet_state["mode"] == "list":
                _sheet_list(db, foods, sheet_state, body, dialog)
            else:
                _sheet_amount(db, state, sheet_state, body, dialog, refresh_all)
        body()
    dialog.open()


def _sheet_list(db, foods, sheet_state, body, dialog) -> None:
    with ui.row().classes("items-center justify-between w-full"):
        ui.label("Add food").classes("ph-display text-2xl")
        ui.button(icon="close", on_click=dialog.close).props(
            "flat round dense color=dark")
    if not foods:
        with ui.column().classes("items-center w-full gap-2").style("padding:24px 0"):
            ui.label("No foods yet").classes("ph-muted")
            ui.button("Add foods", icon="add",
                      on_click=lambda: (dialog.close(),
                                        ui.navigate.to("/library"))).props(
                "unelevated no-caps color=primary")
        return

    search = ui.input(placeholder="Search…").props(
        "outlined dense rounded clearable").classes("w-full")
    grid_holder = ui.element("div").classes("w-full")

    def draw(term: str = ""):
        grid_holder.clear()
        term = (term or "").lower()
        shown = [f for f in foods if term in f["name"].lower()]
        with grid_holder:
            with ui.element("div").classes("ph-grid w-full").style(
                    "grid-template-columns:repeat(auto-fit,minmax(130px,1fr));"
                    "padding-top:10px"):
                for f in shown:
                    def pick(food=f):
                        sheet_state["mode"] = "amount"
                        sheet_state["food"] = food
                        sheet_state["grams"] = float(food["serving_grams"] or 100)
                        body.refresh()
                    with ui.element("div").classes("ph-lift").style(
                            "cursor:pointer;position:relative").on("click", pick).mark(
                            f'sheettile-{f["id"]}'):
                        food_square(f)
                        if f["is_meal"]:
                            with ui.element("div").style(
                                    "position:absolute;top:6px;left:6px;"
                                    f"background:{theme.PURPLE};color:white;"
                                    "border-radius:9px;padding:1px 7px;font-size:10px;"
                                    "font-weight:600"):
                                ui.label("MEAL")
                        ui.label(f["name"]).classes("text-sm font-medium").style(
                            "margin-top:6px")
                        ui.label(f'per {fmt(f["serving_grams"], "g")} g').classes(
                            "ph-muted text-xs")
    draw()
    search.on_value_change(lambda e: draw(e.value))


def _sheet_amount(db, state, sheet_state, body, dialog, refresh_all) -> None:
    food = sheet_state["food"]
    serving = float(food["serving_grams"] or 100)

    with ui.row().classes("items-center gap-2 w-full"):
        ui.button(icon="arrow_back_ios_new",
                  on_click=lambda: (sheet_state.update(mode="list"),
                                    body.refresh())).props("flat round dense color=dark")
        ui.label("How much?").classes("ph-display text-2xl")

    with ui.row().classes("items-center gap-3 w-full no-wrap").style("margin-top:4px"):
        food_thumb(food, size=80)
        with ui.column().classes("gap-0"):
            ui.label(food["name"]).classes("text-xl font-medium")
            if food["serving_label"]:
                ui.label(f'1 {food["serving_label"]} ≈ {fmt(serving, "g")} g').classes(
                    "ph-muted text-sm")

    grams_label = ui.label().classes("ph-num text-4xl w-full text-center").style(
        "margin-top:10px")

    def set_grams(v: float):
        sheet_state["grams"] = max(0.0, round(v))
        grams_label.text = f'{sheet_state["grams"]:.0f} g'
    set_grams(sheet_state["grams"])

    with ui.row().classes("items-center justify-center gap-4 w-full"):
        ui.button(icon="remove", on_click=lambda: set_grams(
            sheet_state["grams"] - 10)).props("round outline color=primary size=lg")
        ui.button(icon="add", on_click=lambda: set_grams(
            sheet_state["grams"] + 10)).props("round outline color=primary size=lg")

    with ui.row().classes("justify-center gap-2 w-full").style("margin-top:6px"):
        for mult, lbl in [(0.5, "½"), (1, "1×"), (1.5, "1½"), (2, "2×")]:
            ui.button(lbl, on_click=lambda m=mult: set_grams(serving * m)).props(
                "flat no-caps color=primary").style(
                f"background:{theme.PRIMARY_SOFT};border-radius:12px;min-width:56px")

    def add():
        db.add_entry(state["day"], food["id"], sheet_state["grams"])
        ui.notify(f'Added {food["name"]}', type="positive")
        dialog.close()
        refresh_all()
    is_today = state["day"] == today_iso()
    theme.big_button("Add to today" if is_today else "Add", "check", add,
                     bg=theme.PRIMARY, fg="white", icon_color="white").mark(
        "confirm-add")


# --- detail dialog (tap an eaten item) ---------------------------------------
def _open_detail(db, row, refresh_all) -> None:
    grams = {"v": float(row["grams"])}
    with ui.dialog() as dialog, ui.element("div").classes("ph-card").style(
            "width:92vw;max-width:440px;padding:20px"):
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            food_thumb(row, size=80)
            with ui.column().classes("gap-0 grow"):
                ui.label(row["name"]).classes("ph-display text-2xl")
                ui.label(macro_line(row)).classes("ph-muted text-xs ph-num")

        amount = ui.label().classes("ph-num text-3xl w-full text-center").style(
            "margin-top:12px")
        detail_holder = ui.element("div").classes("w-full")

        def redraw():
            g = grams["v"]
            amount.text = f"{g:.0f} g"
            detail_holder.clear()
            scale = g / row["grams"] if row["grams"] else 0
            with detail_holder:
                with ui.grid(columns=2).classes("w-full gap-x-6 gap-y-1").style(
                        "margin-top:8px"):
                    for n in NUTRIENTS:
                        val = row[n.key] * scale
                        with ui.row().classes("items-baseline justify-between w-full"):
                            ui.label(n.label).classes("text-sm ph-muted")
                            ui.label(f'{fmt(val, n.unit)} {n.unit}').classes(
                                "ph-num text-sm")
        redraw()

        with ui.row().classes("items-center justify-center gap-4 w-full").style(
                "margin-top:8px"):
            ui.button(icon="remove", on_click=lambda: (
                grams.update(v=max(0, grams["v"] - 10)), redraw())).props(
                "round outline color=primary size=lg")
            ui.button(icon="add", on_click=lambda: (
                grams.update(v=grams["v"] + 10), redraw())).props(
                "round outline color=primary size=lg")

        with ui.row().classes("justify-between w-full no-wrap gap-2").style(
                "margin-top:14px"):
            ui.button("Remove", icon="delete",
                      on_click=lambda: (db.delete_entry(row["entry_id"]),
                                        dialog.close(), refresh_all())).props(
                "flat no-caps color=negative")
            ui.button("Save", icon="check",
                      on_click=lambda: (db.update_entry_grams(
                          row["entry_id"], grams["v"]),
                          dialog.close(), refresh_all())).props(
                "unelevated no-caps color=primary")
    dialog.open()
