"""Home: a diegetic bento — click the visuals to navigate. No menu."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from nicegui import ui

from core import theme

from .. import planner
from ..db import NutritionDB, price_per_100g, today_iso, variation_label
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, DRINKING_DAY_MIN_G, STANDARD_GLASS_G
from ..ui import fmt, fmt_price, food_square, grade_band, mini_intake_bar, open_day_picker


def _nice_date(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d:%A} {d.day} {d:%b}"


def render(db: NutritionDB) -> None:
    day = today_iso()
    totals = db.totals_for_day(day)
    goals = db.goals()
    popular = db.popular_foods(limit=6) or db.foods()[:6]

    with theme.page_shell(_nice_date(day), active="home"):
        with ui.row().classes("w-full items-start gap-6").style("flex-wrap:wrap"):

            # --- left: big Today ring + diary, then calendar/plan ---
            with ui.column().classes("gap-6").style("flex:1.05 1 300px;min-width:290px"):
                with ui.row().classes("w-full gap-6 items-stretch").style(
                        "flex-wrap:wrap"):
                    with ui.element("div").style("flex:1 1 220px"):
                        with theme.link_card("/today", pad=26, accent=theme.ACCENT,
                                             cls="h-full", mark="link-today"):
                            ui.label("Today").classes("ph-display text-2xl")
                            ui.label("your log · tap to open").classes("ph-muted text-xs")
                            _streak_line(db.logging_streak())
                            _calorie_ring(totals["energy_kcal"], goals.get("energy_kcal"))
                            with ui.row().classes("justify-around w-full").style(
                                    "margin-top:6px"):
                                for k in ("protein_g", "carbs_g", "fat_g"):
                                    _macro_pill(k, totals[k], goals.get(k))
                    with ui.element("div").style("flex:1.3 1 220px"):
                        with theme.link_card("/diary", pad=20,
                                             accent=theme.BLUE, cls="h-full",
                                             mark="link-diary"):
                            ui.label("Diary").classes("ph-display text-xl")
                            ui.label("your eating history").classes(
                                "ph-muted text-xs")
                            _diary_teaser(db)

                with ui.row().classes("w-full gap-6 items-stretch").style(
                        "flex-wrap:wrap"):
                    with ui.element("div").style("flex:1 1 190px"):
                        with theme.click_card(lambda: open_day_picker(db, day), pad=20,
                                              accent=theme.BERRY, icon="calendar_month",
                                              cls="h-full", mark="link-calendar"):
                            ui.label("Calendar").classes("ph-display text-xl")
                            ui.label("log a different day").classes(
                                "ph-muted text-xs")
                            _calendar_preview(day)
                    with ui.element("div").style("flex:1 1 190px"):
                        with theme.link_card("/plan", pad=20,
                                             accent=theme.CAUTION, cls="h-full",
                                             mark="link-plan"):
                            ui.label("Plan a day").classes("ph-display text-xl")
                            ui.label("build a day around your goals").classes(
                                "ph-muted text-xs")
                            _plan_teaser()

                with ui.row().classes("w-full gap-6 items-stretch").style(
                        "flex-wrap:wrap"):
                    with ui.element("div").style("flex:1.3 1 220px"):
                        with theme.link_card("/leaderboards", pad=20,
                                             accent=theme.ACCENT, cls="h-full",
                                             mark="link-leaderboards"):
                            ui.label("Leaderboards").classes("ph-display text-xl")
                            ui.label("best per nutrient & value").classes(
                                "ph-muted text-xs")
                            _leaderboard_mini(db)
                    with ui.element("div").style("flex:1 1 190px"):
                        with theme.link_card("/alcohol", pad=20,
                                             accent=BY_KEY["alcohol_g"].color,
                                             cls="h-full", mark="link-alcohol"):
                            ui.label("Alcohol").classes("ph-display text-xl")
                            ui.label("grams, glasses & drinking days").classes(
                                "ph-muted text-xs")
                            _alcohol_teaser(db)

            # --- right: week chart + delta, then foods + patterns, then goals ---
            with ui.column().classes("gap-6").style("flex:1.5 1 380px;min-width:300px"):
                with ui.row().classes("w-full gap-6 items-stretch").style(
                        "flex-wrap:wrap"):
                    with ui.element("div").style("flex:1.3 1 240px"):
                        with theme.link_card("/trends", pad=22, accent=theme.BLUE,
                                             cls="h-full", mark="link-trends"):
                            ui.label("Last 7 days").classes("ph-display text-xl")
                            ui.label("trends · tap to explore").classes(
                                "ph-muted text-xs")
                            _week_bar(db, goals.get("energy_kcal"))
                    with ui.element("div").style("flex:1 1 200px"):
                        with theme.link_card("/trends", pad=20, accent=theme.PRIMARY,
                                             cls="h-full", mark="link-week-delta"):
                            ui.label("This week vs last week").classes(
                                "ph-display text-lg")
                            ui.label("7-day averages · today not "
                                     "included").classes("ph-muted text-xs")
                            _week_delta(db)

                with ui.row().classes("w-full gap-6 items-stretch").style(
                        "flex-wrap:wrap"):
                    with ui.element("div").style(
                            "flex:1.4 1 220px;transform:translateY(10px)"):
                        with theme.link_card("/library", pad=20, accent=theme.PRIMARY,
                                             cls="h-full"):
                            ui.label("Foods").classes("ph-display text-xl")
                            ui.label("your library").classes("ph-muted text-xs")
                            _food_mosaic(popular)
                    with ui.element("div").style("flex:1 1 190px"):
                        with theme.link_card("/patterns", pad=20, accent=theme.GOOD,
                                             cls="h-full", mark="link-patterns"):
                            ui.label("Patterns").classes("ph-display text-xl")
                            ui.label("your eating habits").classes(
                                "ph-muted text-xs")
                            _patterns_mini(db, goals)

                with theme.link_card("/goals", pad=20, accent=theme.PURPLE):
                    ui.label("Goals").classes("ph-display text-xl")
                    ui.label("what to aim for").classes("ph-muted text-xs")
                    _goal_mini(totals, goals)


def _calorie_ring(total: float, goal: dict | None) -> None:
    target = goal["target"] if goal and goal["enabled"] else 0
    series = []
    if target:
        over = max(total - target, 0)
        remaining = max(target - total, 0)
        subtext = f"of {target:.0f} kcal"
        # Outer ring: progress toward the goal, capped at a full circle once
        # reached — turns red once you're over.
        series.append({
            "type": "pie", "radius": ["72%", "90%"], "silent": True,
            "label": {"show": False}, "startAngle": 90,
            "data": [{"value": min(total, target),
                     "itemStyle": {"color": theme.WARN if over else theme.ACCENT}},
                    {"value": remaining, "itemStyle": {"color": "#edf1ea"}}],
        })
        if over:
            # Inner ring only appears once over goal: how far over, as its
            # own 0-100% arc (capped at 2x the goal) — otherwise a big
            # overage would just look like "a full red circle" with no way
            # to tell +1 kcal over from +1000.
            over_ratio = min(over / target, 1.0)
            series.append({
                "type": "pie", "radius": ["56%", "68%"], "silent": True,
                "label": {"show": False}, "startAngle": 90,
                "data": [{"value": over_ratio, "itemStyle": {"color": theme.WARN}},
                        {"value": 1 - over_ratio,
                         "itemStyle": {"color": "#f6ded4"}}],
            })
    else:
        subtext = "kcal today"
        series.append({
            "type": "pie", "radius": ["72%", "90%"], "silent": True,
            "label": {"show": False}, "startAngle": 90,
            "data": [{"value": max(total, 1), "itemStyle": {"color": theme.ACCENT}}],
        })
    ui.echart({
        "series": series,
        "title": {"text": f"{total:.0f}", "subtext": subtext, "left": "center",
                  "top": "38%",
                  "textStyle": {"fontSize": 42, "fontFamily": "IBM Plex Mono",
                                "color": theme.INK},
                  "subtextStyle": {"fontSize": 13, "color": theme.MUTED}},
    }).classes("w-full ph-echart").style("height:250px")


_COLD_FLAME = "#6ab9e8"  # streak intact but today not logged yet — flame "gone cold"


def _streak_line(streak: dict) -> None:
    if streak["current"] <= 0:
        return
    color = theme.ACCENT if streak["logged_today"] else _COLD_FLAME
    text = f'{streak["current"]}-day streak'
    if not streak["logged_today"]:
        text += " · log today to keep it"
    with ui.row().classes("items-center gap-1").style("margin-top:4px"):
        ui.icon("local_fire_department").classes("text-sm").style(f"color:{color}")
        ui.label(text).classes("text-xs font-medium").style(f"color:{color}")


def _macro_pill(key: str, total: float, goal: dict | None) -> None:
    n = BY_KEY[key]
    with ui.column().classes("items-center gap-0"):
        with ui.row().classes("items-center gap-1"):
            ui.element("div").style(
                f"width:9px;height:9px;border-radius:50%;background:{n.color}")
            ui.label(n.label).classes("text-xs ph-muted")
        gt = f'/{fmt(goal["target"], n.unit)}' if goal and goal["enabled"] else ""
        ui.label(f'{fmt(total, n.unit)}{gt}').classes("ph-num text-lg").style(
            f"color:{n.color}")


def _week_bar(db: NutritionDB, goal: dict | None) -> None:
    end = date.today()
    start = end - timedelta(days=6)
    rows = {r["day"]: r for r in
            db.daily_totals_range(start.isoformat(), end.isoformat())}
    days = [start + timedelta(days=i) for i in range(7)]
    labels = [d.strftime("%a") for d in days]
    values = [round(rows.get(d.isoformat(), {}).get("energy_kcal", 0) or 0)
              for d in days]
    mark = {}
    if goal and goal["enabled"]:
        mark = {"markLine": {"silent": True, "symbol": "none",
                             "lineStyle": {"color": theme.MUTED, "type": "dashed"},
                             "data": [{"yAxis": goal["target"]}]}}
    ui.echart({
        "grid": {"left": 6, "right": 6, "top": 14, "bottom": 22, "containLabel": True},
        "xAxis": {"type": "category", "data": labels, "axisTick": {"show": False},
                  "axisLine": {"show": False},
                  "axisLabel": {"fontSize": 11, "color": theme.MUTED}},
        "yAxis": {"type": "value", "show": False},
        "series": [{"type": "bar", "data": values, "barWidth": "58%",
                    "itemStyle": {"color": theme.PRIMARY,
                                  "borderRadius": [8, 8, 0, 0]}, **mark}],
    }).classes("w-full ph-echart").style("height:180px")


_DELTA_KEYS = ["energy_kcal", "protein_g"]
_DELTA_FLAT = 1.0  # a change smaller than this % reads as "about the same"


def _week_delta(db: NutritionDB) -> None:
    """This week's vs last week's daily average for a couple of key
    nutrients — both windows end yesterday (today's still-incomplete log
    would skew an average) and only count days that actually have food
    logged, same convention as Patterns' "Average vs. thresholds"."""
    end = date.today() - timedelta(days=1)
    this_start = end - timedelta(days=6)
    last_end = this_start - timedelta(days=1)
    last_start = last_end - timedelta(days=6)
    this_rows = db.daily_totals_range(this_start.isoformat(), end.isoformat())
    last_rows = db.daily_totals_range(last_start.isoformat(), last_end.isoformat())
    if not this_rows or not last_rows:
        ui.label("Not enough history yet for a comparison").classes(
            "ph-muted text-sm").style("margin-top:10px")
        return
    with ui.column().classes("w-full gap-3").style("margin-top:14px"):
        for key in _DELTA_KEYS:
            n = BY_KEY[key]
            this_avg = sum(r[key] or 0 for r in this_rows) / len(this_rows)
            last_avg = sum(r[key] or 0 for r in last_rows) / len(last_rows)
            delta = ((this_avg - last_avg) / last_avg * 100) if last_avg else 0.0
            up = delta > 0
            if abs(delta) < _DELTA_FLAT:
                color, icon = theme.MUTED, "remove"
            elif n.goal_dir == "target":
                color = theme.MUTED
                icon = "arrow_upward" if up else "arrow_downward"
            else:
                better = up if n.goal_dir == "min" else not up
                color = theme.GOOD if better else theme.WARN
                icon = "arrow_upward" if up else "arrow_downward"
            with ui.row().classes(
                    "items-center justify-between w-full no-wrap"):
                with ui.column().classes("gap-0"):
                    ui.label(n.label).classes("text-xs ph-muted")
                    ui.label(f'{fmt(this_avg, n.unit)} {n.unit}').classes(
                        "ph-num text-lg")
                with ui.row().classes("items-center gap-1"):
                    ui.icon(icon).classes("text-base").style(f"color:{color}")
                    ui.label(f'{abs(delta):.0f}%').classes(
                        "ph-num text-sm font-medium").style(f"color:{color}")


def _food_mosaic(foods: list[dict]) -> None:
    picks = foods[:6]
    if not picks:
        ui.label("No foods yet").classes("ph-muted text-sm").style("margin-top:10px")
        return
    with ui.element("div").classes("w-full").style(
            "display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:12px"):
        for f in picks:
            food_square(f, radius=12)


def _calendar_preview(day: str) -> None:
    d = datetime.fromisoformat(day)
    with ui.column().classes("items-center w-full gap-0").style("margin-top:10px"):
        ui.label(f"{d:%A}").classes("ph-muted text-xs")
        ui.label(f"{d.day}").classes("ph-display text-5xl leading-none").style(
            f"color:{theme.BERRY}")
        ui.label(f"{d:%B %Y}").classes("ph-muted text-xs")


def _leaderboard_mini(db: NutritionDB) -> None:
    foods = [f for f in db.foods() if not f["is_estimate"]]
    priced = [f for f in foods if price_per_100g(f) is not None]
    protein_foods = [f for f in foods if (f["protein_g"] or 0) > 0]

    entries = []
    if protein_foods:
        top = max(protein_foods, key=lambda f: f["protein_g"])
        entries.append(("Most protein", variation_label(top),
                        f'{fmt(top["protein_g"], "g")} g/100g', BY_KEY["protein_g"].color))
    if priced:
        cheap = min(priced, key=price_per_100g)
        entries.append(("Cheapest", variation_label(cheap),
                        f'{fmt_price(price_per_100g(cheap))}/100g', theme.PRIMARY))

    if not entries:
        ui.label("Add foods to see leaderboards").classes(
            "ph-muted text-sm").style("margin-top:10px")
        return
    with ui.column().classes("w-full gap-3").style("margin-top:14px"):
        for label, name, value, color in entries:
            with ui.column().classes("gap-1 w-full"):
                ui.label(label).classes("text-xs ph-muted")
                with ui.row().classes("items-baseline justify-between w-full no-wrap"):
                    ui.label(name).classes("text-sm font-medium").style(
                        "overflow:hidden;text-overflow:ellipsis;white-space:nowrap")
                    ui.label(value).classes("ph-num text-xs").style(
                        f"color:{color};white-space:nowrap")


def _alcohol_teaser(db: NutritionDB) -> None:
    end = date.today()
    start = end - timedelta(days=29)
    rows = db.daily_totals_range(start.isoformat(), end.isoformat())
    if not any((r["alcohol_g"] or 0) > 0 for r in rows):
        ui.label("Nothing logged in the last 30 days").classes(
            "ph-muted text-sm").style("margin-top:10px")
        return
    # A day only counts as "drinking" past DRINKING_DAY_MIN_G (e.g. a single
    # alcohol-free beer doesn't) — but total_g still sums every row, so that
    # small amount still counts toward the average below, it just doesn't
    # count the day itself.
    total_g = sum(r["alcohol_g"] or 0 for r in rows)
    drinking_days = [r for r in rows
                     if (r["alcohol_g"] or 0) >= DRINKING_DAY_MIN_G]
    # "days" here is days with any food logged, same denominator the
    # dedicated Alcohol page's own "Avg per day" stat uses — a non-drinking
    # logged day still counts (as 0 glasses), a day with nothing logged at
    # all doesn't.
    logged_days = db.log_summary(start.isoformat(), end.isoformat())["days"]
    avg_per_day = total_g / logged_days / STANDARD_GLASS_G if logged_days else 0
    color = BY_KEY["alcohol_g"].color
    n = len(drinking_days)
    with ui.column().classes("w-full gap-3").style("margin-top:14px"):
        ui.label("Last 30 days").classes("text-xs ph-muted")
        with ui.column().classes("gap-1 w-full"):
            ui.label("Avg per day").classes("text-xs ph-muted")
            with ui.row().classes("items-baseline justify-between w-full no-wrap"):
                ui.label(f'{fmt(avg_per_day, "glass")} glasses').classes(
                    "ph-num text-sm font-medium").style("white-space:nowrap")
        with ui.column().classes("gap-1 w-full"):
            ui.label("Drinking days").classes("text-xs ph-muted")
            with ui.row().classes("items-baseline justify-between w-full no-wrap"):
                ui.label(f'{n}/{logged_days}').classes(
                    "ph-num text-sm font-medium").style(
                    f"color:{color};white-space:nowrap")


def _patterns_mini(db: NutritionDB, goals: dict) -> None:
    # Matches Patterns' own 30-day average window: today is excluded since
    # it may still get more entries and would skew the average low.
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=29)
    rows = db.daily_totals_range(start.isoformat(), end.isoformat())
    if not rows:
        ui.label("Log a few days to see patterns").classes(
            "ph-muted text-sm").style("margin-top:10px")
        return
    avg = {n.key: sum(r[n.key] or 0 for r in rows) / len(rows)
          for n in DISPLAY_NUTRIENTS}
    grade = planner.day_grade(avg, goals)
    with ui.column().classes("w-full gap-3").style("margin-top:14px"):
        with ui.row().classes("items-baseline justify-between w-full gap-2"):
            ui.label("Avg vs. thresholds · 30 days").classes("text-xs ph-muted")
            if grade is not None:
                label, color = grade_band(grade.score)
                ui.label(f'{grade.score:.1f}/10 · {label}').classes(
                    "ph-num text-xs font-medium").style(
                    f"color:{color};white-space:nowrap")
        for n in DISPLAY_NUTRIENTS:
            mini_intake_bar(n.key, avg[n.key], goals.get(n.key))


def _diary_teaser(db: NutritionDB) -> None:
    end = date.today()
    start = end - timedelta(days=6)
    entries = db.entries_for_range(start.isoformat(), end.isoformat())[:6]
    if not entries:
        ui.label("Log a few meals to build your diary").classes(
            "ph-muted text-sm").style("margin-top:10px")
        return
    with ui.element("div").classes("w-full").style(
            "display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:12px"):
        for e in entries:
            food_square(e, radius=12)


def _plan_teaser() -> None:
    with ui.column().classes("items-center w-full gap-1").style(
            "margin-top:16px;padding:6px 0"):
        ui.icon("restaurant_menu").classes("text-4xl").style(
            f"color:{theme.CAUTION}")
        ui.label("Pick a few foods, get smart suggestions "
                 "for the rest").classes(
            "ph-muted text-xs text-center").style("margin-top:6px")


def _goal_mini(totals: dict, goals: dict) -> None:
    active = [k for k in ("energy_kcal", "protein_g", "fiber_g", "sugar_g")
              if goals.get(k, {}).get("enabled")]
    active = active[:3]
    if not active:
        ui.label("No goals set").classes("ph-muted text-sm").style("margin-top:10px")
        return
    with ui.column().classes("w-full gap-3").style("margin-top:14px"):
        for k in active:
            n = BY_KEY[k]
            g = goals[k]
            pct = min((totals[k] / g["target"]) if g["target"] else 0, 1.0)
            over = totals[k] > g["target"] and g["direction"] == "max"
            with ui.column().classes("gap-1 w-full"):
                with ui.row().classes("items-baseline justify-between w-full"):
                    ui.label(n.label).classes("text-xs")
                    ui.label(f'{fmt(totals[k], n.unit)}/{fmt(g["target"], n.unit)}'
                             ).classes("ph-num text-xs ph-muted")
                with ui.element("div").classes("w-full").style(
                        "height:7px;border-radius:5px;background:#edf1ea;overflow:hidden"):
                    ui.element("div").style(
                        f"height:100%;width:{pct*100:.0f}%;border-radius:5px;"
                        f"background:{theme.WARN if over else n.color}")
