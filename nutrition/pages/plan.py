"""Plan a day: pick the foods you already want to eat today, and get one
smart, interactive suggestion at a time for what else would get you close
to your nutrition goals — accept it into the plan or say "not today" and
get a different one. See nutrition/planner.py for the scoring."""
from __future__ import annotations

import itertools
from datetime import date, datetime

from nicegui import ui

from nutrition.core import theme

from .. import planner
from ..db import NutritionDB, today_iso, variation_label
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, NUTRIENT_KEYS
from ..ui import (base_comps_for, confirm_dialog, fmt, food_picker_dialog,
                  food_thumb, grade_band, ingredient_rows, nutrient_breakdown,
                  nutrient_pie_chart, open_day_picker, portion_inputs,
                  sync_comps, threshold_bar, nutrient_menu)


def _saved_plan_date(created_at: str) -> str:
    try:
        d = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return created_at
    return f"{d:%b %d, %Y}"


def _day_label(day: str) -> str:
    return "today's" if day == today_iso() else f'{date.fromisoformat(day):%b %d}\'s'


def render(db: NutritionDB, day: str | None = None,
          include_planned: bool = False) -> None:
    all_foods = db.foods()
    by_id = {f["id"]: f for f in all_foods}
    _variant_cache: dict[int, dict | None] = {}

    def food_for(fid: int) -> dict | None:
        """A food by id — ``by_id`` only knows about products' default
        variants (all ``db.foods()`` returns), so a specific non-default
        variation someone picked, or that a saved plan/today's log
        references directly, falls back to a direct lookup here."""
        if fid in by_id:
            return by_id[fid]
        if fid not in _variant_cache:
            _variant_cache[fid] = db.get_food(fid)
        return _variant_cache[fid]

    def effective_food(p: dict) -> dict | None:
        """The nutrient profile to actually use for a picked item's totals —
        the canonical food, unless a per-item ingredient tweak (``comps``,
        meals only) or nutrient tweak (``nutrients``, products only) is set
        on it, in which case a synthesized per-100g profile reflecting that
        tweak is used instead. Mirrors how ``entries_for_day`` totals a
        tweaked log entry from its override rather than the food's own
        stored values."""
        food = food_for(p["food_id"])
        if not food:
            return None
        if p.get("comps"):
            total_grams = sum(c["grams"] for c in p["comps"]) or 1.0
            totals = {k: 0.0 for k in NUTRIENT_KEYS}
            for c in p["comps"]:
                cf = food_for(c["food_id"])
                if not cf:
                    continue
                for k in NUTRIENT_KEYS:
                    totals[k] += (cf[k] or 0) * c["grams"] / 100.0
            per100 = {k: totals[k] / total_grams * 100.0 for k in NUTRIENT_KEYS}
            return {**food, **per100}
        if p.get("nutrients"):
            return {**food, **p["nutrients"]}
        return food

    def expand_picked_to_products(items: list[dict]) -> list[dict]:
        """Like ``db.expand_to_products``, but honors each picked item's own
        in-memory ingredient tweak (``comps``) instead of looking one up by
        entry_id — picked plan items aren't logged entries, so a tweak made
        here only exists in ``state`` until the plan is saved/logged."""
        rows = []
        for p in items:
            food = food_for(p["food_id"])
            if not food:
                continue
            if food["is_meal"]:
                if p.get("comps"):
                    comps = [(c["food_id"], c["grams"]) for c in p["comps"]]
                else:
                    recipe = db.meal_components(p["food_id"])
                    recipe_total = sum(c["grams"] for c in recipe) or 1.0
                    scale = p["grams"] / recipe_total
                    comps = [(c["food_id"], c["grams"] * scale) for c in recipe]
            else:
                comps = [(p["food_id"], p["grams"])]
            for cid, cgrams in comps:
                cf = food_for(cid)
                if not cf:
                    continue
                row = {"food_id": cid, "name": variation_label(cf),
                      "image_path": cf["image_path"], "group_id": cf["group_id"],
                      "group_name": cf.get("group_name")}
                for k in NUTRIENT_KEYS:
                    row[k] = (cf[k] or 0) * cgrams / 100.0
                rows.append(row)
        return rows

    def item_label(p: dict, food: dict) -> str:
        """A plan line's name: the food's, or the one its log entry was
        given (one product logged as different beers, each named)."""
        return variation_label({**food, "name": p["name"]} if p.get("name")
                               else food)

    goals = db.goals()
    any_goals = any(g["enabled"] for g in goals.values())

    # picked: [{key, food_id, grams, source}], source is "picked", "suggested",
    # "computed" (added by "Compute best planning") or "loaded". A food can be
    # on more than one line (two entries of one product, each with its own
    # values), so a line is found by its ``key``, never by its food_id.
    # declined: food_ids the
    # single-suggestion "Not today" button skipped, plus any "computed" food
    # removed from the plan — both keep it from being offered again.
    # checked: the keys of picked lines (and ``suggestion_key`` of the current
    # suggestion) whose
    # contribution should be highlighted as the "added food" on the goal
    # bars below — see draw_progress. nutrient: which one the breakdown pie
    # is currently showing. compute: last-used "Compute best planning"
    # dialog settings, kept so reopening it remembers your choices.
    state: dict = {"picked": [], "declined": set(), "suggestion": None,
                   "checked": set(), "nutrient": "energy_kcal",
                   "by_product": False,
                   "compute": {
                       "limit_portions": True, "min": 1.0, "max": 3.0,
                       "step": 0.5, "limit_kcal": False, "kcal": 800.0,
                       "weight_preset": "risk",
                       # Starting point if "Custom…" is opened before ever
                       # saving custom weights — the risk-preset (low, high)
                       # pairs, so there's something sensible to tweak from
                       # rather than every nutrient starting flat at 1.0/1.0.
                       "custom_weights": {n.key: (n.low_weight, n.high_weight)
                                         for n in DISPLAY_NUTRIENTS},
                   }}
    next_key = itertools.count(1)

    def suggestion_key(food_id: int) -> tuple:
        return ("suggestion", food_id)

    with theme.page_shell("Plan a day", subtitle="Build a day around your goals",
                          active="today"):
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

        with ui.row().classes("w-full gap-5 items-start").style(
                "flex-wrap:wrap"):
            # left: saved plans, a persistent sidebar rather than a section
            # you have to scroll all the way down to reach. Where the two
            # columns don't fit side by side (a phone) it comes first, so there
            # it is one row that unfolds at a tap (.ph-saved in core/theme.py):
            # the plan you are building is what you came for.
            with ui.column().classes("ph-saved gap-2").style(
                    "flex:1 1 280px;min-width:min(260px,100%)"):
                saved_toggle = ui.button(
                    "Saved plans", icon="bookmark", color=None,
                    on_click=lambda: unfold_saved_plans(
                        "ph-open" not in saved_body.classes)).props(
                    "flat no-caps align=between icon-right=expand_more "
                    "aria-expanded=false").classes("ph-saved-toggle").mark(
                    "saved-plans-toggle")
                with ui.column().classes("ph-saved-body w-full gap-2") as saved_body:
                    ui.label("Saved plans").classes(
                        "ph-saved-title ph-display text-xl")
                    ui.label("Best-graded first, so your best-planned days are "
                             "easy to find again.").classes("ph-muted text-sm")
                    with theme.card(pad=16, cls="w-full"):
                        saved_plans_holder = ui.column().classes("w-full gap-0")

            def unfold_saved_plans(unfold: bool) -> None:
                """Shows or folds away the saved plans; only to be seen where
                they are a row above the plan."""
                saved_body.classes(add="ph-open" if unfold else None,
                                   remove=None if unfold else "ph-open")
                saved_toggle.props(
                    f'icon-right={"expand_less" if unfold else "expand_more"} '
                    f'aria-expanded={"true" if unfold else "false"}')

            # right: everything about the plan you're currently building
            with ui.column().classes("gap-5").style(
                    "flex:2 1 600px;min-width:min(380px,100%)"):
                ui.label("What do you want to eat today?").classes(
                    "ph-display text-xl")
                with ui.row().classes(
                        "items-end gap-2 w-full no-wrap").style(
                        "flex-wrap:wrap;margin-bottom:6px"):
                    def on_pick(food: dict) -> None:
                        if any(p["food_id"] == food["id"]
                              for p in state["picked"]):
                            ui.notify("Already in your plan", type="warning")
                            return
                        add_food(food["id"], source="picked")
                    ui.button("Add a food", icon="add", on_click=lambda: (
                        food_picker_dialog(db, all_foods, on_pick,
                                          title="Add a food"))).props(
                        "unelevated no-caps color=primary")
                    ui.button("Load today's log", icon="download",
                             on_click=lambda: load_today()).props(
                        "flat no-caps dense color=primary")
                    ui.button("Compute best planning", icon="auto_fix_high",
                             on_click=lambda: open_compute_dialog()).props(
                        "flat no-caps dense color=primary")

                with theme.card(pad=16, cls="w-full"):
                    plan_holder = ui.column().classes("w-full gap-0")

                ui.label("Plan grade").classes("ph-display text-xl").style(
                    "margin-top:22px")
                with theme.card(pad=20, cls="w-full"):
                    grade_holder = ui.column().classes("w-full")

                ui.label("Suggested for you").classes(
                    "ph-display text-xl").style("margin-top:22px")
                with theme.card(pad=20, cls="w-full"):
                    suggestion_holder = ui.column().classes("w-full")

                ui.label("Progress toward your goals").classes(
                    "ph-display text-xl").style("margin-top:22px")
                ui.label('Check foods below to highlight what they add — '
                         "unchecked foods fall back to grey.").classes(
                    "ph-muted text-sm")
                with theme.card(pad=16, cls="w-full"):
                    progress_holder = ui.column().classes("w-full gap-4")

                ui.label("Where it came from").classes(
                    "ph-display text-xl").style("margin-top:22px")
                with theme.card(pad=20, cls="w-full"):
                    with ui.row().classes("w-full justify-end"):
                        split_checkbox = ui.checkbox(
                            "Split meals into ingredients").props("dense")
                    with ui.row().classes("w-full gap-6 items-start").style(
                            "flex-wrap:wrap"):
                        nutrient_list = ui.column().classes("gap-1 ph-nutlist").style(
            "flex:0 0 170px;min-width:150px")
                        chart_holder = ui.column().classes(
                            "items-center").style(
                            "flex:1 1 600px;min-width:min(380px,100%)")

        def current_totals() -> dict[str, float]:
            items = []
            for p in state["picked"]:
                food = effective_food(p)
                if food:
                    items.append((food, p["grams"]))
            return planner.plan_totals(items)

        def checked_split() -> tuple[list, list]:
            """(checked, unchecked) (food, grams) pairs from state['picked'],
            split by state['checked'] — the basis for previewing how much
            of the plan's grade/goal-progress the checked foods account
            for."""
            checked, unchecked = [], []
            for p in state["picked"]:
                food = effective_food(p)
                if not food:
                    continue
                target = checked if p["key"] in state["checked"] else unchecked
                target.append((food, p["grams"]))
            return checked, unchecked

        def open_customize_dialog(p: dict) -> None:
            """Tweak a picked meal's ingredients for just this plan — mirrors
            the Today page's own ingredient customization, but edits
            ``p["comps"]`` in memory rather than a logged entry."""
            food = food_for(p["food_id"])
            if not food:
                return
            if p.get("comps"):
                # Re-scale to the row's current total (it may have drifted
                # from the comps' own sum via the grams/portions inputs)
                # so the dialog opens showing amounts consistent with what
                # the plan row displays.
                base_total = sum(c["grams"] for c in p["comps"]) or 1.0
                scale = p["grams"] / base_total
                comps = [{**c, "grams": round(c["grams"] * scale, 1)}
                        for c in p["comps"]]
            else:
                comps = base_comps_for(db, p["food_id"], p["grams"])
            refs: list = []

            with ui.dialog().props("persistent") as dialog, ui.element(
                    "div").classes("ph-card").style(
                    "width:92vw;max-width:440px;max-height:88vh;"
                    "overflow-y:auto;padding:20px"):
                with ui.row().classes("items-center gap-3 w-full no-wrap"):
                    food_thumb(food, size=64)
                    with ui.column().classes("gap-0 grow"):
                        ui.label(variation_label(food)).classes(
                            "ph-display text-xl")
                        ui.label("Ingredients for this plan").classes(
                            "ph-muted text-xs")
                    ui.button(icon="close", on_click=dialog.close).props(
                        "flat round dense color=dark")

                rows_area = ui.column().classes("w-full gap-1").style(
                    "margin-top:6px")

                def redraw() -> None:
                    rows_area.clear()
                    with rows_area:
                        # redraw only when a row went: an amount is kept
                        # as it is typed, and a redraw would end the typing
                        refs[:] = ingredient_rows(
                            comps, lambda rebuild: redraw() if rebuild else None)
                redraw()

                def do_reset() -> None:
                    comps[:] = base_comps_for(db, p["food_id"], p["grams"])
                    redraw()

                def do_save() -> None:
                    sync_comps(refs)
                    kept = [c for c in comps if c["grams"] > 0]
                    if not kept:
                        ui.notify("Add at least one ingredient, or remove "
                                 "this food instead", type="warning")
                        return
                    p["comps"] = kept
                    p["as_picked"] = db.servings_as_picked(
                        {0: (p["food_id"], kept)}).get(0)
                    p["grams"] = sum(c["grams"] for c in kept)
                    dialog.close()
                    refresh_all()

                with ui.row().classes("w-full justify-between gap-2").style(
                        "margin-top:14px"):
                    ui.button("Reset to recipe", on_click=do_reset).props(
                        "flat no-caps color=grey-7")
                    ui.button("Save", icon="check", on_click=do_save).props(
                        "unelevated no-caps color=primary")
            dialog.open()

        def draw_plan() -> None:
            plan_holder.clear()
            with plan_holder:
                if not state["picked"]:
                    ui.label("Nothing yet — add a food above, or accept a "
                             "suggestion below.").classes("ph-muted text-sm")
                    return
                for i, p in enumerate(state["picked"]):
                    food = food_for(p["food_id"])
                    if not food:
                        continue
                    # One line on a wide screen; on a phone the amounts get a
                    # line of their own under the name (.ph-plan-item in
                    # core/theme.py), so they always have room to be read.
                    with ui.row().classes(
                            "ph-plan-item items-center gap-3 w-full no-wrap").style(
                            "padding:8px 0;"
                            f'{"border-top:1px solid var(--ph-line);" if i else ""}'):
                        with ui.row().classes(
                                "ph-plan-lead items-center gap-3 no-wrap"):
                            ui.checkbox(value=p["key"] in state["checked"],
                                       on_change=(lambda e, key=p["key"]:
                                                 toggle_checked(key, e.value))).props(
                                "dense").tooltip(
                                "Highlight this food's contribution on the "
                                "goal bars below")
                            food_thumb(food, size=44)
                        with ui.column().classes("ph-plan-name gap-0 grow"):
                            ui.label(item_label(p, food)).classes(
                                "ph-plan-title text-sm font-medium")
                            if p["source"] == "suggested":
                                ui.label("Suggested").classes(
                                    "text-xs").style(f"color:{theme.CAUTION}")
                            elif p["source"] == "computed":
                                ui.label("Computed").classes(
                                    "text-xs").style(f"color:{theme.PRIMARY}")
                            elif p["source"] == "loaded":
                                kind = ("plan" if p.get("loaded_planned")
                                       else "log")
                                color = (theme.PURPLE if kind == "plan"
                                        else theme.BLUE)
                                ui.label(f'From {_day_label(p["loaded_day"])} '
                                        f'{kind}').classes(
                                    "text-xs").style(f"color:{color}")
                            if p.get("comps") and not p.get("as_picked"):
                                ui.label("Ingredients tweaked").classes(
                                    "text-xs").style(f"color:{theme.ACCENT}")
                            elif p.get("nutrients"):
                                ui.label("Nutrients tweaked").classes(
                                    "text-xs").style(f"color:{theme.ACCENT}")
                        with ui.row().classes(
                                "ph-plan-amount items-center gap-3 no-wrap"):
                            portion_inputs(
                                p.get("as_picked") or food["serving_grams"], p["grams"],
                                lambda gv, key=p["key"]: set_grams(key, gv))
                        with ui.row().classes(
                                "ph-plan-actions items-center gap-3 no-wrap"):
                            if food["is_meal"]:
                                ui.button(icon="tune", on_click=(
                                    lambda pp=p: open_customize_dialog(pp))).props(
                                    "flat round dense size=sm color=grey-6").tooltip(
                                    "Customize ingredients")
                            ui.button(icon="close", on_click=(
                                lambda key=p["key"]: remove_food(key))).props(
                                "flat round dense size=sm color=grey-6")
                with ui.row().classes("w-full justify-between items-center").style(
                        "margin-top:10px;flex-wrap:wrap;gap:8px"):
                    ui.button("Start over", icon="refresh",
                             on_click=reset_plan).props(
                        "flat no-caps color=grey-7")
                    with ui.row().classes("gap-2"):
                        ui.button("Save plan", icon="bookmark_add",
                                 on_click=open_save_dialog).props(
                            "flat no-caps color=primary")
                        ui.button("Add to another day", icon="event",
                                 on_click=log_plan_to_other_day).props(
                            "flat no-caps color=primary").tooltip(
                            "Pick a day to add this plan to, as planned "
                            "(faded) items you can tap to confirm")
                        ui.button("Add this plan to Today", icon="today",
                                 on_click=log_plan).props(
                            "unelevated no-caps color=primary").tooltip(
                            "Adds only what today's log is missing "
                            "compared to this plan, as planned (faded) "
                            "items you can tap to confirm")

        def draw_grade() -> None:
            grade_holder.clear()
            with grade_holder:
                if not state["picked"]:
                    ui.label("Add foods to see your plan's grade").classes(
                        "ph-muted text-sm")
                    return
                if not any_goals:
                    ui.label("Set some goals to grade your plan").classes(
                        "ph-muted text-sm")
                    ui.button("Go to Goals", on_click=lambda: (
                        ui.navigate.to("/goals"))).props(
                        "flat no-caps dense color=primary").style(
                        "margin-top:2px")
                    return
                grade = planner.day_grade(current_totals(), goals)
                if grade is None:
                    return
                label, color = grade_band(grade.score)
                with ui.row().classes("items-baseline gap-2"):
                    ui.label(f"{grade.score:.1f}").classes(
                        "ph-display text-4xl leading-none").style(
                        f"color:{color}")
                    ui.label("/ 10").classes("ph-muted text-sm")
                    ui.label(label).classes("text-sm font-medium").style(
                        f"color:{color};margin-left:4px")
                if grade.reasons:
                    ui.label(f'Mainly held back by '
                             f'{", ".join(grade.reasons).lower()}.').classes(
                        "ph-muted text-xs").style("margin-top:6px")

                checked_items, unchecked_items = checked_split()
                if checked_items:
                    without_grade = planner.day_grade(
                        planner.plan_totals(unchecked_items), goals)
                    if without_grade is not None:
                        delta = grade.score - without_grade.score
                        _, without_color = grade_band(without_grade.score)
                        dcolor = (theme.GOOD if delta > 0.05 else
                                 theme.WARN if delta < -0.05 else theme.MUTED)
                        with ui.row().classes(
                                "items-center gap-2 no-wrap").style(
                                "margin-top:12px;padding-top:12px;"
                                "border-top:1px solid var(--ph-line)"):
                            ui.label("Without checked foods:").classes(
                                "ph-muted text-xs")
                            ui.label(f'{without_grade.score:.1f}').classes(
                                "ph-num text-sm").style(
                                f"color:{without_color}")
                            ui.icon("arrow_forward").classes(
                                "text-xs").style(f"color:{theme.MUTED}")
                            ui.label(f'{grade.score:.1f}').classes(
                                "ph-num text-sm font-medium").style(
                                f"color:{color}")
                            ui.label(f'({"+" if delta >= 0 else ""}'
                                     f'{delta:.1f})').classes(
                                "text-xs font-medium").style(
                                f"color:{dcolor}")

        def draw_progress() -> None:
            progress_holder.clear()
            checked_items, unchecked_items = checked_split()
            s = state["suggestion"]
            if s and suggestion_key(s.food["id"]) in state["checked"]:
                checked_items.append((s.food, s.grams))
            any_checked = bool(checked_items)
            checked_totals = planner.plan_totals(checked_items)
            base_totals = planner.plan_totals(unchecked_items)
            # A goal relative to energy, at the calories of the whole plan.
            plan_goals = planner.day_goals(goals, {
                k: base_totals[k] + checked_totals[k] for k in base_totals})
            with progress_holder:
                for n in DISPLAY_NUTRIENTS:
                    if any_checked:
                        threshold_bar(
                            n.key, base_totals[n.key], plan_goals.get(n.key),
                            preview_total=base_totals[n.key] + checked_totals[n.key])
                    else:
                        threshold_bar(n.key, base_totals[n.key], plan_goals.get(n.key))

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
                    ui.checkbox(value=suggestion_key(food["id"]) in state["checked"],
                               on_change=(lambda e, key=suggestion_key(food["id"]):
                                         toggle_checked(key, e.value))).props(
                        "dense").tooltip(
                        "Highlight this food's contribution on the goal "
                        "bars below")
                    food_thumb(food, size=64)
                    with ui.column().classes("gap-0 grow").style(
                            "min-width:180px"):
                        ui.label(variation_label(food)).classes(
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

        def candidate_foods() -> list[dict]:
            # Products marked "not eaten on its own" (e.g. cooking butter,
            # pesto) are fine as meal ingredients but should never be
            # suggested by themselves — only meals are exempt from this.
            # Estimates (rough guesses at food eaten elsewhere) are never
            # suggested at all — they're not something you can reliably add
            # more of on demand. Anything already picked, or previously
            # declined/removed, is excluded too.
            exclude = {p["food_id"] for p in state["picked"]} | state["declined"]
            return [f for f in all_foods if f["id"] not in exclude
                   and (f["is_meal"] or f["standalone"])
                   and not f["is_estimate"]]

        def refresh_suggestion() -> None:
            totals = current_totals()
            candidates = candidate_foods()
            state["suggestion"] = (planner.suggest(totals, goals, candidates)
                                   if any_goals else None)
            draw_suggestion()

        def _plan_rows() -> list[dict]:
            rows = []
            for p in state["picked"]:
                food = effective_food(p)
                if not food:
                    continue
                row = {"food_id": p["food_id"], "name": item_label(p, food),
                      "image_path": food["image_path"]}
                for n in DISPLAY_NUTRIENTS:
                    row[n.key] = (food[n.key] or 0) * p["grams"] / 100.0
                rows.append(row)
            return rows

        def select_nutrient(key: str) -> None:
            state["nutrient"] = key
            draw_breakdown_list()
            draw_breakdown_chart()

        def draw_breakdown_list() -> None:
            nutrient_list.clear()
            with nutrient_list:
                nutrient_menu(state["nutrient"], select_nutrient)

        def draw_breakdown_chart() -> None:
            chart_holder.clear()
            n = BY_KEY[state["nutrient"]]
            if state["by_product"]:
                rows = expand_picked_to_products(state["picked"])
            else:
                rows = _plan_rows()
            data = nutrient_breakdown(rows, n.key)
            with chart_holder:
                nutrient_pie_chart(
                    data, n,
                    empty_message=f'Nothing in your plan with {n.label.lower()}')

        def toggle_by_product(e) -> None:
            state["by_product"] = e.value
            draw_breakdown_chart()

        def refresh_all() -> None:
            draw_plan()
            draw_grade()
            draw_progress()
            refresh_suggestion()
            draw_breakdown_chart()

        def add_food(food_id: int, *, grams: float | None = None,
                    source: str = "picked", checked: bool = False) -> None:
            food = food_for(food_id)
            if grams is None:
                grams = float(food["serving_grams"] or 100)
            key = next(next_key)
            state["picked"].append(
                {"key": key, "food_id": food_id, "grams": grams, "source": source})
            if checked:
                state["checked"].add(key)
            refresh_all()

        def run_compute(min_portions: float | None, max_portions: float | None,
                        step: float | None, max_kcal_per_food: float | None,
                        weights: dict[str, float] | None) -> None:
            items = planner.compute_best_plan(
                current_totals(), goals, candidate_foods(),
                min_portions, max_portions, step,
                max_kcal_per_food=max_kcal_per_food, weights=weights)
            if not items:
                ui.notify("Nothing found that would improve your plan",
                         type="warning")
                return
            for it in items:
                state["picked"].append(
                    {"key": next(next_key), "food_id": it.food["id"],
                     "grams": it.grams, "source": "computed"})
            refresh_all()
            ui.notify(f'Added {len(items)} food(s) to get as close as '
                     "possible to your goals", type="positive")

        def compute_weights() -> dict[str, tuple[float, float]] | None:
            preset = state["compute"]["weight_preset"]
            if preset == "equal":
                return {n.key: (1.0, 1.0) for n in DISPLAY_NUTRIENTS}
            if preset == "risk":
                return None  # each nutrient's own (low_weight, high_weight)
            return dict(state["compute"]["custom_weights"])

        def open_weights_dialog() -> None:
            weights = state["compute"]["custom_weights"]
            with ui.dialog() as wdialog, ui.card().style(
                    "padding:20px;min-width:min(360px,90vw);max-width:90vw;"
                    "max-height:85vh;overflow-y:auto"):
                ui.label("Custom nutrient weights").classes(
                    "ph-display text-xl")
                ui.label("How much a deviation from the healthy range for "
                         "each nutrient counts toward the total — 1.0 is "
                         "normal. Set the two sides separately, e.g. punish "
                         "too much saturated fat heavily while leaving too "
                         "little at 0 since it isn't a problem.").classes(
                    "ph-muted text-sm").style(
                    "margin-top:4px;margin-bottom:12px")
                with ui.row().classes("items-center justify-end gap-2 w-full"):
                    ui.label("").classes("grow")
                    ui.label("Too low").classes("ph-muted text-xs").style(
                        "width:72px;text-align:center")
                    ui.label("Too high").classes("ph-muted text-xs").style(
                        "width:72px;text-align:center")
                low_inputs: dict[str, ui.number] = {}
                high_inputs: dict[str, ui.number] = {}
                for n in DISPLAY_NUTRIENTS:
                    low_w, high_w = weights.get(
                        n.key, (n.low_weight, n.high_weight))
                    with ui.row().classes(
                            "items-center justify-between w-full gap-2"):
                        ui.label(n.label).classes("text-sm grow")
                        low_inputs[n.key] = ui.number(
                            value=low_w, min=0, step=0.1).props(
                            "outlined dense").style("width:72px")
                        high_inputs[n.key] = ui.number(
                            value=high_w, min=0, step=0.1).props(
                            "outlined dense").style("width:72px")

                def do_save() -> None:
                    state["compute"]["custom_weights"] = {
                        k: (float(low_inputs[k].value or 0),
                            float(high_inputs[k].value or 0))
                        for k in low_inputs}
                    state["compute"]["weight_preset"] = "custom"
                    wdialog.close()
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:16px"):
                    ui.button("Cancel", on_click=wdialog.close).props(
                        "flat no-caps color=grey-7")
                    ui.button("Save", icon="check", on_click=do_save).props(
                        "unelevated no-caps color=primary")
            wdialog.open()

        weight_presets = {"equal": "Equal weight",
                         "risk": "Prioritize risk (default)",
                         "custom": "Custom…"}

        def open_compute_dialog() -> None:
            if not any_goals:
                ui.notify("Set some goals first", type="warning")
                return
            cs = state["compute"]
            with ui.dialog() as dialog, ui.card().style(
                    "padding:20px;min-width:min(400px,90vw);max-width:90vw"):
                ui.label("Compute best planning").classes("ph-display text-xl")
                ui.label("Adds foods to your plan, choosing whichever amount "
                         "gets you as close as possible to every goal.").classes(
                    "ph-muted text-sm").style("margin-top:4px;margin-bottom:12px")

                portion_cb = ui.checkbox(
                    "Limit portion size", value=cs["limit_portions"]).props(
                    "dense")
                with ui.element("div").style(
                        "display:grid;grid-template-columns:1fr 1fr 1fr;"
                        "gap:12px;margin:2px 0 12px 28px"):
                    min_input = ui.number(
                        "Min portion", value=cs["min"], min=0.1, step=0.1
                        ).props("outlined dense")
                    max_input = ui.number(
                        "Max portion", value=cs["max"], min=0.1, step=0.1
                        ).props("outlined dense")
                    step_input = ui.number(
                        "Step", value=cs["step"], min=0.05, step=0.05
                        ).props("outlined dense")
                min_input.bind_enabled_from(portion_cb, "value")
                max_input.bind_enabled_from(portion_cb, "value")
                step_input.bind_enabled_from(portion_cb, "value")

                kcal_cb = ui.checkbox(
                    "Limit calories per food", value=cs["limit_kcal"]
                    ).props("dense")
                with ui.row().classes("w-full").style(
                        "margin:2px 0 12px 28px"):
                    kcal_input = ui.number(
                        "Max kcal per food", value=cs["kcal"], min=1, step=50
                        ).props("outlined dense").classes("grow")
                kcal_input.bind_enabled_from(kcal_cb, "value")
                ui.label("Caps what any single added food may contribute — "
                         "each food gets its own budget, it isn't shared "
                         "across everything added.").classes(
                    "ph-muted text-xs").style("margin:-8px 0 12px 28px")

                ui.label("Nutrient weighting").classes(
                    "text-sm font-medium").style("margin-top:4px")
                ui.label('How much an excess or shortfall of a nutrient '
                         'counts toward "closest to your goals" — e.g. '
                         "punish too much saturated fat more than too "
                         "little protein.").classes(
                    "ph-muted text-xs").style("margin-bottom:4px")
                with ui.row().classes("items-center gap-2 w-full no-wrap"):
                    preset_select = ui.select(
                        weight_presets, value=cs["weight_preset"]).props(
                        "outlined dense").classes("grow")
                    edit_weights_btn = ui.button(
                        "Edit weights", icon="tune",
                        on_click=open_weights_dialog).props(
                        "flat no-caps dense color=primary")
                edit_weights_btn.bind_visibility_from(
                    preset_select, "value", backward=lambda v: v == "custom")
                preset_select.on_value_change(
                    lambda e: cs.update(weight_preset=e.value))

                def do_compute() -> None:
                    cs.update(limit_portions=portion_cb.value,
                             limit_kcal=kcal_cb.value)
                    if min_input.value is not None:
                        cs["min"] = min_input.value
                    if max_input.value is not None:
                        cs["max"] = max_input.value
                    if step_input.value is not None:
                        cs["step"] = step_input.value
                    if kcal_input.value is not None:
                        cs["kcal"] = kcal_input.value

                    if portion_cb.value:
                        mn, mx, st = cs["min"], cs["max"], cs["step"]
                        if not mn or not mx or not st or mn <= 0 or st <= 0 \
                                or mx < mn:
                            ui.notify("Enter a valid min ≤ max and a "
                                     "positive step", type="warning")
                            return
                        mn, mx, st = float(mn), float(mx), float(st)
                    else:
                        mn = mx = st = None

                    if kcal_cb.value:
                        if not cs["kcal"] or cs["kcal"] <= 0:
                            ui.notify("Enter a positive calorie limit",
                                     type="warning")
                            return
                        max_kcal_per_food = float(cs["kcal"])
                    else:
                        max_kcal_per_food = None

                    weights = compute_weights()
                    dialog.close()
                    run_compute(mn, mx, st, max_kcal_per_food, weights)
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:16px"):
                    ui.button("Cancel", on_click=dialog.close).props(
                        "flat no-caps color=grey-7")
                    ui.button("Compute", icon="auto_fix_high",
                             on_click=do_compute).props(
                        "unelevated no-caps color=primary")
            dialog.open()

        def remove_food(key: int) -> None:
            removed = next((p for p in state["picked"] if p["key"] == key), None)
            state["picked"] = [p for p in state["picked"] if p["key"] != key]
            state["checked"].discard(key)
            if removed and removed["source"] == "computed":
                # Don't offer it back next time "Compute best planning" runs.
                state["declined"].add(removed["food_id"])
            refresh_all()

        def set_grams(key: int, grams: float) -> None:
            for p in state["picked"]:
                if p["key"] == key:
                    p["grams"] = grams
            draw_grade()
            draw_progress()
            refresh_suggestion()
            draw_breakdown_chart()

        def toggle_checked(key, checked: bool) -> None:
            if checked:
                state["checked"].add(key)
            else:
                state["checked"].discard(key)
            draw_grade()
            draw_progress()

        def accept_suggestion() -> None:
            s = state["suggestion"]
            if s:
                # A ticked suggestion stays ticked as a line of the plan.
                key = suggestion_key(s.food["id"])
                was_checked = key in state["checked"]
                state["checked"].discard(key)
                add_food(s.food["id"], grams=s.grams, source="suggested",
                         checked=was_checked)

        def decline_suggestion() -> None:
            s = state["suggestion"]
            if s:
                state["declined"].add(s.food["id"])
                state["checked"].discard(suggestion_key(s.food["id"]))
                draw_progress()
                refresh_suggestion()

        def reset_plan() -> None:
            state["picked"] = []
            state["declined"] = set()
            state["checked"] = set()
            refresh_all()

        def load_into_plan(load_day: str, load_planned: bool) -> int | None:
            """Merges a day's log into the plan, returning how many foods
            were added, or None if that day has nothing logged at all (vs.
            0 — logged, but already all in the plan). An entry with a
            per-instance tweak (ingredients for a meal, nutrients for a
            product) is a line of its own, carrying that tweak and its own
            name along, also when its food is on the day more than once
            (``planner.items_from_log``) — otherwise its actual (tweaked)
            nutrition would be lost, and the plan would silently fall back
            to the food's standard recipe/nutrients instead, or leave the
            entry out. A food already in the plan is not loaded again.
            One query per tweaked entry for its tweak, and two for which
            of them are only kinds picked from a meal's choices
            (``as_picked``: one portion of those, in grams). Shared by the "Load today's log"
            button and by opening /plan/<day> straight from a day's Today
            page."""
            entries = db.entries_for_day(load_day, include_planned=load_planned)
            if not entries:
                return None
            by_entry = {e["entry_id"]: e for e in entries}
            as_picked = db.picked_servings(entries)
            in_plan = {p["food_id"] for p in state["picked"]}
            added = 0
            # A plan uses foods as they are now, also for an entry of an
            # earlier version (from before a change).
            for it in planner.items_from_log(entries, in_plan):
                if food_for(it["food_id"]) is None:
                    continue
                item = {"key": next(next_key), "food_id": it["food_id"],
                        "grams": it["grams"], "source": "loaded",
                        "loaded_day": load_day, "loaded_planned": it["planned"]}
                e = by_entry.get(it["entry_id"])
                if e is not None and e["customized"]:
                    item["comps"] = [dict(c) for c in
                                     db.entry_components(e["entry_id"])]
                    item["as_picked"] = as_picked.get(e["entry_id"])
                elif e is not None:
                    existing = db.entry_nutrients(e["entry_id"])
                    if existing:
                        item["nutrients"] = {k: existing[k] for k in NUTRIENT_KEYS}
                        if (existing.get("name") or "").strip():
                            item["name"] = existing["name"].strip()
                state["picked"].append(item)
                added += 1
            return added

        def load_today() -> None:
            added = load_into_plan(today_iso(), False)
            if added is None:
                ui.notify("Nothing logged for today yet", type="warning")
                return
            if added:
                refresh_all()
            ui.notify(f'Added {added} food(s) already logged today'
                     if added else "Already in your plan", type="positive")

        def _log_plan_to_day(day: str) -> int:
            """Adds only what ``day``'s log is missing compared to this
            plan, as planned (faded) items — shared by both "Add to Today"
            and "Add to another day". A tweaked item logs its tweak too
            (scaled down to just the missing ``diff``, for an ingredient
            tweak) rather than silently reverting to the plain food.
            ``include_planned=True`` so foods already planned (not yet
            eaten) for that day count as covered too, not just logged
            ones — otherwise re-adding the same plan piles up duplicate
            planned entries."""
            already: dict[int, float] = {}
            for r in db.entries_for_day(day, include_planned=True):
                already[r["base_id"]] = already.get(r["base_id"], 0.0) + r["grams"]
            added = 0
            for p, diff in planner.missing_from_day(state["picked"], already):
                if p.get("comps"):
                    scale = diff / p["grams"] if p["grams"] else 1.0
                    comps = [{"food_id": c["food_id"], "grams": c["grams"] * scale}
                            for c in p["comps"]]
                    db.add_entry_with_components(day, p["food_id"], comps,
                                                 planned=True)
                elif p.get("nutrients"):
                    db.add_entry_with_nutrients(day, p["food_id"], diff,
                                                p["nutrients"],
                                                name=p.get("name", ""),
                                                planned=True)
                else:
                    db.add_entry(day, p["food_id"], diff, planned=True)
                added += 1
            when = "today" if day == today_iso() else f'{date.fromisoformat(day):%b %d}'
            if added:
                ui.notify(f'Added {added} item(s) to {when} in a planned '
                         "state — tap one there to mark it as eaten",
                         type="positive")
            else:
                ui.notify(f"{when.capitalize()}'s log already covers this plan",
                         type="positive")
            return added

        def log_plan() -> None:
            _log_plan_to_day(today_iso())
            ui.navigate.to("/today")

        def log_plan_to_other_day() -> None:
            def on_pick(day: str) -> None:
                _log_plan_to_day(day)
                ui.navigate.to(f"/today/{day}")
            open_day_picker(db, today_iso(), on_pick=on_pick)

        def open_save_dialog() -> None:
            grade = (planner.day_grade(current_totals(), goals)
                    if any_goals else None)
            with ui.dialog() as dialog, ui.card().style(
                    "padding:20px;min-width:min(320px,90vw);max-width:90vw"):
                ui.label("Save this plan").classes("ph-display text-xl")
                name_input = ui.input(
                    "Name", placeholder="e.g. High-protein day").props(
                    "outlined dense autofocus").classes("w-full").style(
                    "margin-top:10px")

                def do_save() -> None:
                    name = (name_input.value or "").strip() or "Untitled plan"
                    items = []
                    for p in state["picked"]:
                        it = {"food_id": p["food_id"], "grams": p["grams"]}
                        if p.get("comps"):
                            it["comps"] = p["comps"]
                        elif p.get("nutrients"):
                            it["nutrients"] = p["nutrients"]
                        items.append(it)
                    db.save_plan(name, items, grade.score if grade else None)
                    dialog.close()
                    draw_saved_plans()
                    ui.notify(f'Saved "{name}"', type="positive")
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:14px"):
                    ui.button("Cancel", on_click=dialog.close).props(
                        "flat no-caps color=grey-7")
                    ui.button("Save", icon="check", on_click=do_save).props(
                        "unelevated no-caps color=primary")
            dialog.open()

        def load_saved_plan(plan_id: int) -> None:
            items = db.saved_plan_items(plan_id)
            picked = []
            for it in items:
                if food_for(it["food_id"]) is None:
                    continue
                p = {"key": next(next_key), "food_id": it["food_id"],
                     "grams": it["grams"], "source": "picked"}
                if it["customized"]:
                    p["comps"] = [dict(c) for c in
                                 db.saved_plan_item_components(it["item_id"])]
                elif it["nutrients_customized"]:
                    existing = db.saved_plan_item_nutrients(it["item_id"])
                    if existing:
                        p["nutrients"] = {k: existing[k] for k in NUTRIENT_KEYS}
                picked.append(p)
            as_picked = db.servings_as_picked(
                {p["key"]: (p["food_id"], p["comps"]) for p in picked if p.get("comps")})
            for p in picked:
                p["as_picked"] = as_picked.get(p["key"])
            state["picked"] = picked
            state["declined"] = set()
            state["checked"] = set()
            unfold_saved_plans(False)       # on a phone the plan is under them
            refresh_all()
            ui.notify("Loaded saved plan", type="positive")

        def delete_saved_plan(plan_id: int) -> None:
            db.delete_saved_plan(plan_id)
            draw_saved_plans()

        def confirm_delete_saved_plan(plan_id: int, name: str) -> None:
            confirm_dialog(
                "Delete this saved plan?",
                f'"{name}" will be removed from your saved plans.',
                lambda: delete_saved_plan(plan_id))

        def draw_saved_plans() -> None:
            saved_plans_holder.clear()
            plans = db.saved_plans()
            saved_toggle.text = f"Saved plans ({len(plans)})" if plans else "Saved plans"
            with saved_plans_holder:
                if not plans:
                    ui.label("Nothing saved yet — save a plan above to look "
                             "at it later.").classes("ph-muted text-sm")
                    return
                for i, sp in enumerate(plans):
                    with ui.column().classes("w-full gap-2").style(
                            "padding:12px 0;"
                            f'{"border-top:1px solid var(--ph-line);" if i else ""}'):
                        with ui.row().classes(
                                "items-start justify-between w-full no-wrap"):
                            with ui.column().classes("gap-0"):
                                ui.label(sp["name"]).classes(
                                    "text-sm font-medium")
                                ui.label(
                                    _saved_plan_date(sp["created_at"])).classes(
                                    "ph-muted text-xs")
                            if sp["grade"] is not None:
                                label, color = grade_band(sp["grade"])
                                with ui.column().classes(
                                        "items-end gap-0").style(
                                        "flex:0 0 auto"):
                                    ui.label(f'{sp["grade"]:.1f}').classes(
                                        "ph-num text-lg font-semibold").style(
                                        f"color:{color}")
                                    ui.label(label).classes(
                                        "ph-muted text-xs")
                            else:
                                ui.label("Ungraded").classes(
                                    "ph-muted text-xs")
                        top_foods = db.saved_plan_top_kcal(sp["id"], 5)
                        if top_foods:
                            with ui.row().classes("gap-1").style(
                                    "flex-wrap:wrap"):
                                for tf in top_foods:
                                    with ui.element("div").tooltip(
                                            f'{variation_label(tf)} · '
                                            f'{fmt(tf["kcal"], "kcal")} kcal'):
                                        food_thumb(tf, size=30, radius=8)
                        with ui.row().classes(
                                "w-full justify-end gap-1 no-wrap"):
                            ui.button("Load", on_click=(
                                lambda pid=sp["id"]: load_saved_plan(pid))).props(
                                "flat no-caps dense color=primary").mark(
                                f'load-plan-{sp["id"]}')
                            ui.button(icon="delete", on_click=(
                                lambda pid=sp["id"], name=sp["name"]:
                                confirm_delete_saved_plan(pid, name))).props(
                                "flat round dense size=sm color=grey-6")

        split_checkbox.on_value_change(toggle_by_product)

        draw_breakdown_list()
        draw_saved_plans()
        if day:
            added = load_into_plan(day, include_planned)
            if added:
                ui.notify(f'Loaded {added} food(s) from '
                         f'{_day_label(day)} log', type="positive")
        refresh_all()
