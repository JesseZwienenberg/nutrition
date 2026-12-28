"""Patterns: longer-range eating-habit insights — most-eaten foods, which
products actually drive your nutrient intake (including as meal
ingredients), and how your calories vary by day of week. Complements the
per-day Insights page and the day-by-day Trends charts with a "zoomed out"
view across a selectable window."""
from __future__ import annotations

import statistics

from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import clock, daytypes, highlights, mealtimes, planner
from ..db import NutritionDB, display_name, variation_label
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, NUTRIENT_KEYS
from ..ui import (fmt, food_thumb, grade_band, jitter, pie_responsive,
                  pie_slice_label, pie_tooltip, threshold_bar, nutrient_menu,
                  PIE_HEIGHT, pie_legend_list, range_picker, stat, stat_grid)

_RANGES = [(7, "7 days"), (30, "30 days"), (90, "90 days"), (365, "1 year"),
          (None, "All time")]
_LIMIT = 10  # rows shown in the most-eaten leaderboard
# What "Most eaten" counts, and so what it ranks by.
_MEASURES = {"times": "Times", "grams": "Grams", "portions": "Portions"}

# Same validated categorical palette as the per-day Insights breakdown —
# fixed order, never cycled; a 7th+ contributor folds into "Other".
_PIE_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
_OTHER_COLOR = "#898781"
_MAX_SLICES = 6

_WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _range_bounds(days: int | None) -> tuple[str, str]:
    end = clock.today()
    start = date(2000, 1, 1) if days is None else end - timedelta(days=days - 1)
    return start.isoformat(), end.isoformat()


def _avg_range_bounds(days: int | None) -> tuple[str, str]:
    """Like _range_bounds, but ending yesterday — today is excluded since it
    may still get more entries."""
    end = clock.today() - timedelta(days=1)
    start = date(2000, 1, 1) if days is None else end - timedelta(days=days - 1)
    return start.isoformat(), end.isoformat()


def _range_word(days: int | None) -> str:
    return "all time" if days is None else f'the last {days} days'


def _relative_day(day: str | None) -> str:
    if not day:
        return "Never"
    d = date.fromisoformat(day)
    delta = (clock.today() - d).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    if delta < 7:
        return f"{delta} days ago"
    return f"{d:%d %b %Y}"


def _dedupe_meal_products(counts: list[dict],
                          meal_pairs: list[dict]) -> list[dict]:
    """Drop a product from the leaderboard if some meal it's part of was
    eaten at least as often as the product itself in this range — the
    meal already explains that count, so listing the product too is
    redundant. A product that's ALSO eaten on its own often enough to
    outpace every meal containing it still earns its own row."""
    times_by_id = {c["id"]: c["times"] for c in counts}
    meals_by_product: dict[int, list[int]] = {}
    for pair in meal_pairs:
        meals_by_product.setdefault(pair["food_id"], []).append(pair["meal_id"])
    result = []
    for c in counts:
        if not c["is_meal"]:
            meal_times = [times_by_id[m] for m in meals_by_product.get(c["id"], [])
                         if m in times_by_id]
            if meal_times and c["times"] <= max(meal_times):
                continue
        result.append(c)
    return result


def _most_eaten(foods: list[dict], measure: str) -> list[dict]:
    """The top of the leaderboard by ``measure`` (a key of ``_MEASURES``).
    ``foods`` come ordered by times, which settles a tie. ``portions`` is
    added to each: its grams in the food's own portion (None without one)."""
    rows = [{**f, "portions": f["grams"] / f["serving_grams"]
             if f["serving_grams"] else None} for f in foods]
    return sorted(rows, key=lambda f: -(f[measure] or 0))[:_LIMIT]


def _amount_eaten(food: dict, measure: str) -> tuple[str, str]:
    """(number, small print) of one row: ("12×", ""), ("1,430", "g"), or the
    portions with what one weighs, ("5.7", "× 250 g")."""
    if measure == "times":
        return f'{food["times"]}×', ""
    if measure == "grams":
        return fmt(food["grams"], "g"), "g"
    if food["portions"] is None:
        return "–", ""
    return fmt(food["portions"], ""), f'× {fmt(food["serving_grams"], "g")} g'


def render(db: NutritionDB) -> None:
    state = {"days": None, "nutrient": "protein_g", "dist_nutrient": "protein_g",
             "start": "", "end": "", "by_product": True, "group_variations": True,
             "measure": "times", "eaten": []}
    goals = db.goals()
    any_goals = any(g["enabled"] for g in goals.values())

    with theme.page_shell("Patterns", subtitle="Your eating habits, zoomed out",
                          active="patterns"):
        range_row = ui.row().classes("w-full")
        stats_holder = stat_grid().style("margin-top:18px")

        ui.label("Did you know?").classes("ph-display text-xl").style(
            "margin-top:22px")
        highlights_holder = ui.column().classes("w-full")

        ui.label("Most eaten").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            measure_row = ui.element("div").classes("ph-seg ph-seg-full").props(
                'role="group" aria-label="Count by"').style("margin-bottom:8px")
            leaderboard_holder = ui.column().classes("w-full gap-0")

        ui.label("Average vs. thresholds").classes(
            "ph-display text-xl").style("margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            avg_holder = ui.column().classes("w-full gap-4")

        ui.label("Distribution").classes(
            "ph-display text-xl").style("margin-top:22px")
        with theme.card(pad=20, cls="w-full"):
            with ui.row().classes("w-full gap-6 items-start").style(
                    "flex-wrap:wrap"):
                dist_nutrient_list = ui.column().classes("gap-1 ph-nutlist").style(
            "flex:0 0 170px;min-width:150px")
                dist_chart_holder = ui.column().classes("items-center").style(
                    "flex:1 1 400px;min-width:0")

        ui.label("Day records").classes(
            "ph-display text-xl").style("margin-top:22px")
        records_holder = ui.column().classes("w-full gap-2")

        ui.label("Closest & furthest from your goals").classes(
            "ph-display text-xl").style("margin-top:22px")
        ideal_holder = ui.column().classes("w-full gap-2")

        ui.label("Where your nutrients come from").classes(
            "ph-display text-xl").style("margin-top:22px")
        with theme.card(pad=20, cls="w-full"):
            with ui.row().classes("w-full justify-end gap-4"):
                split_checkbox = ui.checkbox(
                    "Split meals into ingredients", value=state["by_product"]
                    ).props("dense")
                group_checkbox = ui.checkbox(
                    "Group variations", value=state["group_variations"]
                    ).props("dense")
            with ui.row().classes("w-full gap-6 items-start").style(
                    "flex-wrap:wrap"):
                nutrient_list = ui.column().classes("gap-1 ph-nutlist").style(
            "flex:0 0 170px;min-width:150px")
                # min-width:0 (not 320px): on a phone the card is narrower than
                # that, and a fixed minimum made the whole page scroll sideways.
                pie_holder = ui.column().classes("items-center").style(
                    "flex:1 1 400px;min-width:0")

        ui.label("Calories by day of week").classes(
            "ph-display text-xl").style("margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            weekday_holder = ui.column().classes("w-full")

        ui.label("By kind of day").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            kinds_holder = ui.column().classes("w-full gap-2")

        ui.label("When you eat").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            when_holder = ui.column().classes("w-full gap-2")

        def draw_stats() -> None:
            stats_holder.clear()
            summary = db.log_summary(state["start"], state["end"])
            counts = db.consumption_counts(state["start"], state["end"])
            avg_start, avg_end = _avg_range_bounds(state["days"])
            avg_rows = db.daily_totals_range(avg_start, avg_end)
            avg_kcal = (sum(r["energy_kcal"] for r in avg_rows) / len(avg_rows)
                       if avg_rows else 0)
            with stats_holder:
                stat("Entries logged", fmt(summary["entries"], "count"))
                stat("Days logged", fmt(summary["days"], "count"))
                stat("Distinct foods", fmt(len(counts), "count"))
                stat("Avg per logged day", fmt(avg_kcal, "kcal"), "kcal")

        def draw_highlights() -> None:
            highlights_holder.clear()
            avg_start, avg_end = _avg_range_bounds(state["days"])
            cards = highlights.generate(db, avg_start, avg_end)
            with highlights_holder:
                if not cards:
                    with theme.card(pad=24, cls="w-full"):
                        with ui.column().classes("items-center w-full gap-2"):
                            ui.icon("auto_awesome").classes("text-4xl").style(
                                f"color:{theme.LINE}")
                            ui.label("Log a bit more and personalized "
                                     "insights will show up here").classes(
                                "ph-muted text-sm")
                    return
                with theme.auto_grid(240, gap=12):
                    for h in cards:
                        with theme.card(pad=16):
                            with ui.row().classes(
                                    "items-start gap-3 w-full no-wrap"):
                                ui.icon(h.icon).classes("text-2xl").style(
                                    f"color:{h.color};flex:0 0 auto")
                                ui.label(h.text).classes("text-sm").style(
                                    "line-height:1.4")

        def load_leaderboard() -> None:
            state["eaten"] = _dedupe_meal_products(
                db.consumption_counts(state["start"], state["end"]),
                db.meal_component_pairs())
            draw_leaderboard()

        def pick_measure(measure: str) -> None:
            state["measure"] = measure
            draw_measures()
            draw_leaderboard()

        def draw_measures() -> None:
            measure_row.clear()
            with measure_row:
                for key, label in _MEASURES.items():
                    on = key == state["measure"]
                    ui.button(label, color=None,
                              on_click=lambda k=key: pick_measure(k)).props(
                        f'flat no-caps dense aria-pressed={"true" if on else "false"}'
                        ).classes("ph-seg-btn" + (" on" if on else "")).mark(
                        f"eaten-{key}")

        def draw_leaderboard() -> None:
            leaderboard_holder.clear()
            counts = _most_eaten(state["eaten"], state["measure"])
            with leaderboard_holder:
                if not counts:
                    ui.label("Nothing logged in this range yet.").classes(
                        "ph-muted text-sm")
                    return
                for i, f in enumerate(counts, 1):
                    with ui.row().classes(
                            "items-center gap-3 w-full no-wrap").style(
                            "padding:8px 4px;"
                            f'{"border-top:1px solid var(--ph-line);" if i > 1 else ""}'
                            "cursor:pointer").on(
                            "click", lambda fid=f["id"]: ui.navigate.to(
                                f"/food/{fid}")):
                        ui.label(f"{i}").classes("ph-num text-sm ph-muted").style(
                            "width:20px;flex:0 0 auto")
                        food_thumb(f, size=36)
                        # min-width:0 lets this column shrink below the length
                        # of a long name, so the name gets an ellipsis instead
                        # of pushing the row (and the page) wider.
                        with ui.column().classes("gap-0 grow").style(
                                "min-width:0;flex:1 1 0"):
                            ui.label(variation_label(f)).classes(
                                "text-sm font-medium").style(
                                "max-width:100%;overflow:hidden;"
                                "text-overflow:ellipsis;white-space:nowrap")
                            when = _relative_day(f["last_day"])
                            ui.label(f"Meal · {when}" if f["is_meal"] else when
                                     ).classes("ph-muted text-xs")
                        number, unit = _amount_eaten(f, state["measure"])
                        with ui.row().classes("items-baseline no-wrap").style(
                                "gap:4px;flex:0 0 auto;white-space:nowrap"):
                            ui.label(number).classes(
                                "ph-num text-sm font-semibold").style(
                                f"color:{theme.PRIMARY}").mark("eaten-amount")
                            if unit:
                                ui.label(unit).classes("ph-muted text-xs")

        def draw_avg_thresholds() -> None:
            avg_holder.clear()
            avg_start, avg_end = _avg_range_bounds(state["days"])
            avg_rows = db.daily_totals_range(avg_start, avg_end)
            with avg_holder:
                if not avg_rows:
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:40px 0"):
                        ui.icon("flag").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("No complete days in this range yet").classes(
                            "ph-muted")
                    return
                n_days = len(avg_rows)
                avg = {k: sum(r[k] or 0 for r in avg_rows) / n_days
                      for k in NUTRIENT_KEYS}
                grade = planner.day_grade(avg, goals)
                if grade is not None:
                    # The headline grades the average intake of the
                    # period (a low day and a high day can cancel out, as
                    # they do in the body); the line under it gives the
                    # grades of the single days for comparison.
                    daily = [g.score for r in avg_rows
                             if (g := planner.day_grade(r, goals)) is not None]
                    label, color = grade_band(grade.score)
                    with ui.row().classes("items-baseline gap-2"):
                        ui.label(f"{grade.score:.1f}").classes(
                            "ph-display text-3xl leading-none").style(
                            f"color:{color}")
                        ui.label("/ 10").classes("ph-muted text-sm")
                        ui.label(f"{label} · your average intake").classes(
                            "text-sm font-medium").style(
                            f"color:{color};margin-left:4px")
                    ui.label(f"Daily grades: mean {statistics.fmean(daily):.1f}, "
                             f"median {statistics.median(daily):.1f} "
                             f"({len(daily)} days).").classes(
                        "ph-muted text-xs").style("margin-top:4px").mark(
                        "typical-grade")
                    ui.label(f'On average mainly held back by '
                             f'{", ".join(grade.reasons).lower()}.'
                             if grade.reasons else
                             "Every tracked goal is on the healthy side, "
                             "on average.").classes(
                        "ph-muted text-xs").style("margin-top:2px;margin-bottom:10px")
                ui.label(f'Averaged over {n_days} day{"s" if n_days != 1 else ""} '
                         f'with food logged in {_range_word(state["days"])} '
                         "(today not included).").classes(
                    "ph-muted text-xs").style("margin-bottom:6px")
                avg_goals = planner.day_goals(goals, avg)   # relative goals: average day
                for n in DISPLAY_NUTRIENTS:
                    threshold_bar(n.key, avg[n.key], avg_goals.get(n.key))

        def select_dist_nutrient(key: str) -> None:
            state["dist_nutrient"] = key
            draw_dist_nutrient_list()
            draw_distribution()

        def draw_dist_nutrient_list() -> None:
            dist_nutrient_list.clear()
            with dist_nutrient_list:
                nutrient_menu(state["dist_nutrient"], select_dist_nutrient)

        def draw_distribution() -> None:
            dist_chart_holder.clear()
            n = BY_KEY[state["dist_nutrient"]]
            avg_start, avg_end = _avg_range_bounds(state["days"])
            rows = db.daily_totals_range(avg_start, avg_end)
            with dist_chart_holder:
                if not rows:
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:60px 0"):
                        ui.icon("scatter_plot").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("No complete days in this range yet").classes(
                            "ph-muted text-sm")
                    return
                points = [{"name": f'{_relative_day(r["day"])}: '
                                   f'{fmt(r[n.key] or 0, n.unit)} {n.unit}',
                          "value": [round(r[n.key] or 0, 2), jitter(r["day"])]}
                         for r in rows]
                values = [p["value"][0] for p in points]
                mean_v = sum(values) / len(values)
                mark_lines = [{"xAxis": round(mean_v, 2),
                              "label": {"formatter": "Avg", "fontSize": 10,
                                       "color": theme.MUTED},
                              "lineStyle": {"color": theme.MUTED, "type": "dashed",
                                           "width": 1.5}}]
                mark_areas = []
                # A goal relative to energy: its lines at the period's mean kcal.
                mean_kcal = sum(r["energy_kcal"] or 0 for r in rows) / len(rows)
                goal = planner.goals_for(goals, mean_kcal).get(n.key)
                if goal and goal["enabled"]:
                    mark_lines.append({
                        "xAxis": goal["target"],
                        "label": {"formatter": "Goal", "fontSize": 10,
                                 "color": theme.GOOD},
                        "lineStyle": {"color": theme.GOOD, "type": "solid",
                                     "width": 1.5},
                    })
                    for v in (goal["healthy_low"], goal["healthy_high"]):
                        mark_lines.append({
                            "xAxis": v, "label": {"show": False},
                            "lineStyle": {"color": theme.ACCENT, "type": "solid",
                                         "width": 1.5},
                        })
                    for v in (goal["unhealthy_low"], goal["unhealthy_high"]):
                        mark_lines.append({
                            "xAxis": v, "label": {"show": False},
                            "lineStyle": {"color": theme.WARN, "type": "solid",
                                         "width": 1.5},
                        })
                    mark_areas.append([
                        {"xAxis": goal["healthy_low"],
                         "itemStyle": {"color": theme.GOOD, "opacity": 0.07}},
                        {"xAxis": goal["healthy_high"]},
                    ])
                series = {
                    "type": "scatter", "symbolSize": 11, "data": points,
                    "itemStyle": {"opacity": 0.7},
                    "markLine": {"silent": True, "symbol": "none",
                                "data": mark_lines},
                }
                if mark_areas:
                    series["markArea"] = {"silent": True, "data": mark_areas}
                ui.echart({
                    "tooltip": {"trigger": "item", "formatter": "{b}",
                               "confine": True},
                    "grid": {"left": 12, "right": 20, "top": 20, "bottom": 30,
                            "containLabel": True},
                    "xAxis": {"type": "value", "name": n.unit, "nameGap": 4,
                             "nameTextStyle": {"fontSize": 10, "color": theme.MUTED},
                             "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                             "splitLine": {"lineStyle": {"color": theme.LINE}}},
                    "yAxis": {"type": "value", "min": -1, "max": 1, "show": False,
                             "splitLine": {"show": False}},
                    "color": [n.color],
                    "series": [series],
                }).classes("w-full").style("height:180px")
                ui.label(f'Each dot is one logged day ({len(rows)} in '
                         f'{_range_word(state["days"])}). Vertical spread is '
                         "just to avoid overlap — only left/right position "
                         "means anything.").classes(
                    "ph-muted text-xs").style("margin-top:2px;text-align:center")

        def draw_records() -> None:
            records_holder.clear()
            avg_start, avg_end = _avg_range_bounds(state["days"])
            rows = db.daily_totals_range(avg_start, avg_end)
            with records_holder:
                if not rows:
                    with theme.card(pad=24, cls="w-full"):
                        with ui.column().classes("items-center w-full gap-2"):
                            ui.icon("emoji_events").classes("text-4xl").style(
                                f"color:{theme.LINE}")
                            ui.label("No complete days in this range yet").classes(
                                "ph-muted text-sm")
                    return
                ui.label(f'Best/worst day for each nutrient, over '
                         f'{len(rows)} complete day{"s" if len(rows) != 1 else ""} '
                         f'in {_range_word(state["days"])}.').classes(
                    "ph-muted text-xs").style("margin-bottom:4px")
                with theme.auto_grid(230, gap=12):
                    for n in DISPLAY_NUTRIENTS:
                        valued = [(r["day"], r[n.key] or 0) for r in rows]
                        most = max(valued, key=lambda t: t[1])
                        least = min(valued, key=lambda t: t[1])
                        with theme.card(pad=14):
                            with ui.row().classes(
                                    "items-center gap-2 w-full no-wrap"):
                                ui.element("div").style(
                                    f"width:8px;height:8px;border-radius:50%;"
                                    f"background:{n.color};flex:0 0 auto")
                                ui.label(n.label).classes(
                                    "text-sm font-medium grow")
                            for label, (day, value) in (
                                    ("Most", most), ("Least", least)):
                                with ui.row().classes(
                                        "items-baseline justify-between "
                                        "w-full no-wrap").style(
                                        "margin-top:6px;cursor:pointer").on(
                                        "click", lambda d=day: (
                                            ui.navigate.to(f"/today/{d}"))):
                                    ui.label(label).classes(
                                        "text-xs ph-muted")
                                    with ui.row().classes(
                                            "items-baseline gap-2 no-wrap"):
                                        ui.label(
                                            f'{fmt(value, n.unit)} {n.unit}'
                                            ).classes(
                                            "ph-num text-sm font-medium")
                                        ui.label(_relative_day(day)).classes(
                                            "ph-muted text-xs")

        def _off_track_text(totals: dict) -> str:
            offenders = [BY_KEY[k].label for k, p in
                        planner.nutrient_penalties(totals, goals)
                        if p > 0.01][:2]
            if not offenders:
                return "Every tracked goal was on the healthy side."
            return f'Mainly {" and ".join(offenders).lower()}.'

        def _ideal_card(title: str, row: dict, color: str, icon: str) -> None:
            with theme.card(pad=16):
                with ui.row().classes("items-center gap-2 w-full no-wrap"):
                    ui.icon(icon).classes("text-xl").style(f"color:{color}")
                    ui.label(title).classes("text-sm font-medium")
                with ui.row().classes(
                        "items-baseline justify-between w-full no-wrap"
                        ).style("margin-top:8px;cursor:pointer").on(
                        "click", lambda d=row["day"]: (
                            ui.navigate.to(f"/today/{d}"))):
                    ui.label(_relative_day(row["day"])).classes(
                        "ph-display text-xl")
                    ui.icon("chevron_right").classes("text-base").style(
                        f"color:{theme.MUTED}")
                grade = planner.day_grade(row, goals)
                if grade is not None:
                    grade_label, grade_color = grade_band(grade.score)
                    with ui.row().classes(
                            "items-baseline gap-1").style("margin-top:2px"):
                        ui.label(f"{grade.score:.1f}").classes(
                            "ph-num text-sm font-semibold").style(
                            f"color:{grade_color}")
                        ui.label(f"/ 10 · {grade_label}").classes(
                            "ph-muted text-xs")
                ui.label(_off_track_text(row)).classes(
                    "ph-muted text-xs").style("margin-top:4px")

        def draw_ideal_days() -> None:
            ideal_holder.clear()
            with ideal_holder:
                if not any_goals:
                    with theme.card(pad=24, cls="w-full"):
                        with ui.column().classes("items-center w-full gap-2"):
                            ui.icon("flag").classes("text-4xl").style(
                                f"color:{theme.LINE}")
                            ui.label("Set some goals to see this").classes(
                                "ph-muted text-sm")
                            ui.button("Go to Goals", on_click=lambda: (
                                ui.navigate.to("/goals"))).props(
                                "flat no-caps color=primary")
                    return
                avg_start, avg_end = _avg_range_bounds(state["days"])
                rows = db.daily_totals_range(avg_start, avg_end)
                if not rows:
                    with theme.card(pad=24, cls="w-full"):
                        with ui.column().classes("items-center w-full gap-2"):
                            ui.icon("flag").classes("text-4xl").style(
                                f"color:{theme.LINE}")
                            ui.label("No complete days in this range "
                                     "yet").classes("ph-muted text-sm")
                    return
                scored = [(r, planner.total_penalty(r, goals)) for r in rows]
                closest, _ = min(scored, key=lambda t: t[1])
                furthest, _ = max(scored, key=lambda t: t[1])
                with theme.auto_grid(260, gap=12):
                    _ideal_card("Closest to your goals", closest, theme.GOOD,
                               "check_circle")
                    _ideal_card("Furthest from your goals", furthest,
                               theme.WARN, "warning")

        def select_nutrient(key: str) -> None:
            state["nutrient"] = key
            draw_nutrient_list()
            draw_pie()

        def draw_nutrient_list() -> None:
            nutrient_list.clear()
            with nutrient_list:
                nutrient_menu(state["nutrient"], select_nutrient)

        def draw_pie() -> None:
            pie_holder.clear()
            n = BY_KEY[state["nutrient"]]
            group_variations = state["group_variations"]
            avg_start, avg_end = _avg_range_bounds(state["days"])
            # Days actually logged, not calendar days in the range — same
            # denominator as "Avg kcal / logged day" above, so a range with
            # gaps (nothing logged some days) doesn't drag the per-day
            # figures down below what you actually eat on a typical day.
            day_count = max(1, len(db.daily_totals_range(avg_start, avg_end)))
            if state["by_product"]:
                totals = db.product_nutrient_breakdown(
                    avg_start, avg_end, n.key)
                by_key: dict[tuple, dict] = {}
                found = db.get_foods(totals)          # one query, not one per product
                for fid, v in totals.items():
                    if v <= 0:
                        continue
                    f = found[fid]
                    if group_variations and f["group_id"]:
                        key, name = ("group", f["group_id"]), display_name(f)
                    else:
                        key, name = ("food", fid), variation_label(f)
                    entry = by_key.setdefault(
                        key, {"name": name, "value": 0.0,
                             "image_path": f["image_path"]})
                    entry["value"] += v
                items = list(by_key.values())
            else:
                by_food: dict[tuple, dict] = {}
                for r in db.entries_for_range(avg_start, avg_end):
                    v = r[n.key] or 0
                    if v <= 0:
                        continue
                    if group_variations and r["group_id"]:
                        key, name = ("group", r["group_id"]), display_name(r)
                    else:
                        key, name = ("food", r["base_id"]), variation_label(r)
                    entry = by_food.setdefault(
                        key, {"name": name, "value": 0.0,
                             "image_path": r["image_path"]})
                    entry["value"] += v
                items = list(by_food.values())
            # Per-day average, not a raw total over the whole selected range
            # — comparable across different range lengths, and directly
            # readable against a per-day goal instead of a number that keeps
            # growing the further back the range reaches.
            for it in items:
                it["value"] /= day_count
            items.sort(key=lambda x: x["value"], reverse=True)
            with pie_holder:
                if not items:
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:60px 0"):
                        ui.icon("pie_chart").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label(f'Nothing logged with {n.label.lower()} '
                                 "in this range").classes("ph-muted text-sm")
                    return
                if len(items) > _MAX_SLICES:
                    head, tail = items[:_MAX_SLICES], items[_MAX_SLICES:]
                    head.append({"name": "Other",
                                "value": sum(t["value"] for t in tail),
                                "image_path": ""})
                    items = head
                colors = _PIE_COLORS[:len(items) - (
                    1 if items[-1]["name"] == "Other" else 0)]
                if items[-1]["name"] == "Other":
                    colors = colors + [_OTHER_COLOR]
                grand_total = sum(it["value"] for it in items) or 1.0
                points = [{"name": it["name"], "value": round(it["value"], 1),
                          "label": pie_slice_label(it["value"], grand_total,
                                                   it["image_path"])}
                         for it in items]
                # Same layout as every other donut: legend on the right on a
                # wide screen, underneath the (smaller) pie on a phone.
                chart_extra, series_extra = pie_responsive()
                ui.echart({
                    "tooltip": pie_tooltip(
                        "{b}: {c}" + f' {n.unit}/day' " ({d}%)"),
                    **chart_extra,
                    "color": colors,
                    "series": [{
                        "type": "pie",
                        "avoidLabelOverlap": True,
                        "itemStyle": {"borderColor": theme.SURFACE,
                                     "borderWidth": 2},
                        "data": points,
                        **series_extra,
                    }],
                }).classes("w-full").style(
                    f"height:min(560px,{PIE_HEIGHT});max-width:1200px")
                pie_legend_list(points, colors, f"{n.unit}/day")

        def draw_weekday() -> None:
            weekday_holder.clear()
            avg_start, avg_end = _avg_range_bounds(state["days"])
            rows = db.daily_totals_range(avg_start, avg_end)
            buckets: list[list[float]] = [[] for _ in range(7)]
            for r in rows:
                if (r["energy_kcal"] or 0) <= 0:
                    continue
                buckets[date.fromisoformat(r["day"]).weekday()].append(
                    r["energy_kcal"])
            averages = [round(sum(b) / len(b), 0) if b else 0 for b in buckets]
            with weekday_holder:
                if not any(averages):
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:40px 0"):
                        ui.icon("bar_chart").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("No data in this range yet").classes(
                            "ph-muted")
                    return
                # Same "Avg kcal / logged day" figure as the stat tile above
                # (same rows), so the two agree with each other.
                overall_avg = (sum(r["energy_kcal"] for r in rows) / len(rows)
                              if rows else 0)
                mark_lines = [{
                    "yAxis": round(overall_avg, 0),
                    "label": {"formatter": f'Avg: {overall_avg:,.0f}',
                             "fontSize": 10, "color": theme.MUTED,
                             "position": "end"},
                    "lineStyle": {"color": theme.MUTED, "type": "dashed",
                                 "width": 1.5},
                }]
                goal = goals.get("energy_kcal")
                if goal and goal["enabled"]:
                    mark_lines.append({
                        "yAxis": goal["target"],
                        "label": {"formatter": f'Goal: {goal["target"]:,.0f}',
                                 "fontSize": 10, "color": theme.WARN,
                                 "position": "end"},
                        "lineStyle": {"color": theme.WARN, "type": "dashed",
                                     "width": 1.5},
                    })
                ui.echart({
                    "tooltip": {"trigger": "axis", "confine": True},
                    "grid": {"left": 6, "right": 64, "top": 16, "bottom": 24,
                            "containLabel": True},
                    "xAxis": {"type": "category", "data": _WEEKDAY_LABELS,
                             "axisLabel": {"fontSize": 11, "color": theme.MUTED},
                             "axisTick": {"show": False}},
                    "yAxis": {"type": "value", "axisLabel": {"fontSize": 10}},
                    "color": [theme.PRIMARY],
                    "series": [{"type": "bar", "data": averages,
                               "barMaxWidth": 40,
                               "label": {"show": True, "position": "top",
                                        "fontSize": 10, "color": theme.MUTED},
                               "itemStyle": {"borderRadius": [4, 4, 0, 0]},
                               "markLine": {"silent": True, "symbol": "none",
                                           "data": mark_lines}}],
                }).classes("w-full").style("height:280px")
                ui.label("Today not included — it may still get more "
                         "entries.").classes(
                    "ph-muted text-xs").style("margin-top:4px")

        def draw_kinds() -> None:
            """Averages per kind of day (his labels and the watch's)."""
            kinds_holder.clear()
            avg_start, avg_end = _avg_range_bounds(state["days"])
            totals = {r["day"]: r for r in db.daily_totals_range(avg_start, avg_end)}
            rows = daytypes.compare(totals, daytypes.by_day(db, avg_start, avg_end), goals,
                                    ["energy_kcal", "protein_g"],
                                    order=daytypes.kinds(db))
            labelled = [r for r in rows if r.kind != daytypes.UNLABELLED]
            with kinds_holder:
                if not labelled:
                    ui.label("No days have a label yet. On Today, tap Training, "
                             "Rest or Party under the date (the list is yours to "
                             "change in Settings) and this compares them."
                             ).classes("ph-muted text-sm").mark("kinds-empty")
                    return
                grid = ("display:grid;grid-template-columns:minmax(0,1.4fr) "
                        "repeat(4,minmax(0,1fr));gap:6px 8px;align-items:baseline;"
                        "width:100%")
                with ui.element("div").style(grid):
                    for head in ("", "Days", "kcal", "Protein", "Grade"):
                        ui.label(head).classes("ph-muted text-xs").style(
                            "text-align:right" if head else "")
                    for r in rows:
                        ui.label(r.kind).classes("text-sm").style(
                            "overflow:hidden;text-overflow:ellipsis;white-space:nowrap"
                            + (f";color:{theme.MUTED}"
                               if r.kind == daytypes.UNLABELLED else ""))
                        ui.label(str(r.days)).classes("ph-num text-sm").style(
                            "text-align:right")
                        ui.label(fmt(r.means["energy_kcal"], "kcal")).classes(
                            "ph-num text-sm").style("text-align:right")
                        ui.label(f'{fmt(r.means["protein_g"], "g")} g').classes(
                            "ph-num text-sm").style(
                            "text-align:right;white-space:nowrap")
                        ui.label("–" if r.grade is None else f"{r.grade:.1f}").classes(
                            "ph-num text-sm font-medium").style(
                            "text-align:right;color:" + (
                                grade_band(r.grade)[1] if r.grade is not None
                                else theme.MUTED))
                ui.label("Means per fully logged day. Grade: of the average "
                         "intake on those days. Today not included.").classes(
                    "ph-muted text-xs")

        def draw_when() -> None:
            """Calories by hour of the day, from the entries that have a time
            (what was logged on the day itself, since times are recorded)."""
            when_holder.clear()
            summary = mealtimes.summarize(
                db.entries_for_range(state["start"], state["end"]))
            with when_holder:
                if not summary.enough:
                    ui.label(
                        "Not enough to show yet. From now on, what you log on "
                        "the day itself gets the time you logged it; the time "
                        "of an entry can be changed by tapping it on Today."
                        ).classes("ph-muted text-sm")
                    ui.label(f"{summary.days} of the {mealtimes.MIN_DAYS} days "
                             "needed have times.").classes("ph-muted text-xs").mark(
                        "when-waiting")
                    return
                with ui.row().classes("w-full").style("flex-wrap:wrap;gap:6px 0"):
                    for label, value in (
                            ("First bite (median)", summary.first),
                            ("Last bite (median)", summary.last),
                            ("Eating window (median)",
                             f"{summary.window_hours:.1f} h"),
                            ("Days with times", str(summary.days))):
                        with ui.column().classes("gap-0").style(
                                "flex:1 1 130px;padding:6px 4px"):
                            ui.label(value).classes("ph-num text-xl font-medium")
                            ui.label(label).classes("ph-muted text-xs")
                ui.echart({
                    "tooltip": {"trigger": "axis"},
                    "grid": {"left": 6, "right": 10, "top": 14, "bottom": 4,
                             "containLabel": True},
                    "xAxis": {"type": "category",
                              "data": [f"{h:02d}" for h in range(24)],
                              "axisLabel": {"fontSize": 10, "color": theme.MUTED,
                                            "interval": 2}},
                    "yAxis": {"type": "value",
                              "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                              "splitLine": {"lineStyle": {"color": theme.LINE}}},
                    "series": [{"type": "bar", "name": "kcal per day",
                                "data": [round(v) for v in summary.by_hour],
                                "barMaxWidth": 18,
                                "itemStyle": {"color": theme.PRIMARY,
                                              "borderRadius": [4, 4, 0, 0]}}],
                }).classes("w-full").style("height:220px")
                total = sum(summary.by_part.values()) or 1.0
                with ui.row().classes("w-full").style("flex-wrap:wrap;gap:6px 0"):
                    for name, value in summary.by_part.items():
                        with ui.column().classes("gap-0").style(
                                "flex:1 1 90px;padding:4px"):
                            ui.label(f"{value / total * 100:.0f}%").classes(
                                "ph-num text-base font-medium")
                            ui.label(f"{name} · {fmt(value, 'kcal')} kcal").classes(
                                "ph-muted text-xs")
                starts = [mealtimes.clock(start) for _, start in mealtimes.PARTS]
                ui.label(
                    "Calories per day by hour, over the days that have times. "
                    f"Entries with a time cover {summary.coverage * 100:.0f}% of "
                    "the calories on those days. Parts of the day start at "
                    + ", ".join(starts) + ".").classes("ph-muted text-xs")

        def draw_all() -> None:
            start, end = _range_bounds(state["days"])
            state["start"], state["end"] = start, end
            draw_stats()
            draw_highlights()
            load_leaderboard()
            draw_avg_thresholds()
            draw_distribution()
            draw_records()
            draw_ideal_days()
            draw_pie()
            draw_weekday()
            draw_kinds()
            draw_when()

        def toggle_by_product(e) -> None:
            state["by_product"] = e.value
            draw_pie()
        split_checkbox.on_value_change(toggle_by_product)

        def toggle_group_variations(e) -> None:
            state["group_variations"] = e.value
            draw_pie()
        group_checkbox.on_value_change(toggle_group_variations)

        with range_row:
            range_picker(_RANGES, state["days"],
                         lambda d: (state.update(days=d), draw_all()))
        draw_measures()
        draw_nutrient_list()
        draw_dist_nutrient_list()
        draw_all()
