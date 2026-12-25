"""Home: a diegetic bento — click the visuals to navigate. No menu."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import autobackup, body, clock, day_notes, experiments, garmin_sync, planner, review
from .. import ui as ui_
from ..db import NutritionDB, price_per_100g, today_iso, variation_label
from ..nutrients import BY_KEY, DISPLAY_NUTRIENTS, DRINKING_DAY_MIN_G, STANDARD_GLASS_G
from ..trends import stats
from ..trends.data import TrendData, iso_days, shift_days
from ..trends.explorer import BAND_COLOR, ROLLING_DAYS
from ..trends.headlines import TONE_COLOR, headlines
from ..trends.relations import _grade_color
from ..ui import (day_is_early, fmt, fmt_price, food_square, grade_band, grade_look,
                  mini_intake_bar, open_day_picker)


NOTES_SHOWN = 4      # days with a note listed before the card is opened
NOTES_LISTED = 200   # at most this many when it is opened (the query's own default is 30)


def _experiment_links(db: NutritionDB) -> None:
    """A slim row per experiment that is running today."""
    today = today_iso()
    for exp in db.experiments():
        if not exp["start_day"] <= today <= exp["end_day"]:
            continue
        number = (date.fromisoformat(today) - date.fromisoformat(exp["start_day"])).days + 1
        length = (date.fromisoformat(exp["end_day"])
                  - date.fromisoformat(exp["start_day"])).days + 1
        with ui.link(target="/experiments").classes("w-full").style(
                "text-decoration:none;color:inherit;display:block;margin-bottom:18px"
                ).mark("link-experiment"):
            with ui.row().classes("items-center gap-3 no-wrap ph-card ph-lift").style(
                    "padding:12px 16px"):
                ui.icon("science").style(f"color:{theme.PRIMARY};font-size:22px")
                with ui.column().classes("gap-0 grow").style("min-width:0"):
                    ui.label(exp["name"]).classes("text-sm").style("font-weight:600")
                    line = f"Experiment · day {number} of {length}"
                    if experiments.is_flip(exp):     # a coin flip: what today is
                        with_it = experiments.flip(exp["seed"] or 0, exp["start_day"],
                                                   today)
                        line += f' · today: {"with the change" if with_it else "as usual"}'
                    ui.label(line).classes("ph-muted text-xs")
                ui.label(f"{number}/{length}").classes("ph-num ph-muted text-xs").style(
                    "flex:0 0 auto").props('aria-hidden="true"')
                ui.icon("chevron_right").style(f"color:{theme.MUTED}")


def week_line(r: review.Review) -> tuple[str, str]:
    """Last week in a line for Home's row: its grade (of the week's average
    intake, the number the review leads with) and how that compares with the
    week before, as ("7.8", ", up 0.4"). Two empty strings without a grade;
    no comparison when the week before has none or the grade is the same."""
    if r.whole is None:
        return "", ""
    change = ""
    if r.whole_before is not None:
        diff = round(r.whole, 1) - round(r.whole_before, 1)
        if abs(diff) >= .05:
            change = f', {"up" if diff > 0 else "down"} {abs(diff):.1f}'
    return f"{r.whole:.1f}", change


def _week_link(db: NutritionDB, goals: dict) -> None:
    """A slim row to the review of the last full week, with that week's grade
    and its change from the week before (one query: both weeks' totals)."""
    start, end = review.last_full_week(clock.today())
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    span = (f"{s.day}–{e.day} {e:%b}" if s.month == e.month
            else f"{s.day} {s:%b} – {e.day} {e:%b}")
    first = review.week_before(start)[0]
    totals = {row["day"]: row for row in db.daily_totals_range(first, end)}
    grade, change = week_line(review.build(totals, goals, start, end))
    with ui.link(target="/week").classes("w-full").style(
            "text-decoration:none;color:inherit;display:block;margin-bottom:18px"
            ).mark("link-week"):
        with ui.row().classes("items-center gap-3 no-wrap ph-card ph-lift").style(
                "padding:12px 16px"):
            ui.icon("event_note").style(f"color:{theme.PRIMARY};font-size:22px")
            with ui.column().classes("gap-0 grow").style("min-width:0"):
                ui.label("Weekly review").classes("text-sm").style("font-weight:600")
                with ui.row().classes("items-baseline ph-muted text-xs").style("gap:0"):
                    if grade:
                        ui.label(f"{span} · week grade\u00a0")
                        ui.label(grade).classes("ph-num").style(
                            f"color:{theme.INK}").mark("week-grade")
                        ui.label(change).mark("week-change")
                    else:
                        ui.label(f"Last week, {span}: what changed and what to try")
            ui.icon("chevron_right").style(f"color:{theme.MUTED}")


def _pattern_card(db: NutritionDB, day: str) -> None:
    """Pattern of the day: one finding from the app's own analyses, worded by
    Claude once a day (cards.py). Written in the background the first time
    Home opens on a day, so the page itself never waits for it. Once read it
    folds to one line, and stays folded for the rest of the day."""
    ui_.ai_card(db, "pattern", title="Pattern of the day", day=day,
                writing="Claude is looking at your last eight weeks…",
                footnote="Written by Claude from the app's own analyses of "
                         "your last eight weeks",
                style="margin-bottom:18px", foldable=True)


def _notes_card(db: NutritionDB, day: str) -> None:
    """Yesterday's note turned into entries (cards.py, "notes"): Claude
    matches it to foods in the library, the chat's check keeps only real
    foods and sensible amounts, and nothing is added until you tap Add.
    Folds to one line like the Pattern of the day (the Add buttons come back
    when you open it again)."""
    from .. import cards, chat_actions

    def offers(row: dict, hide) -> None:
        items = cards.offer(row)
        if not items:
            return
        target = cards.data(row).get("day") or day
        weekday = date.fromisoformat(target).strftime("%A")
        with ui.column().classes("gap-0 w-full").style("margin-top:6px"):
            for it in items:
                ui.label(f'{it["name"]} · {fmt(it["grams"], "g")} g · '
                         f'{fmt(it.get("energy_kcal") or 0, "kcal")} kcal').classes(
                    "text-sm")
        box = ui.row().classes("items-center gap-2").style("margin-top:6px")

        def added_note() -> None:
            box.clear()
            with box:
                ui.icon("check").style(f"color:{theme.PRIMARY}")
                ui.label(f"Added to {weekday}.").classes("text-sm").mark("notes-added")

        if cards.data(row).get("added"):
            added_note()
            return

        def add() -> None:
            checked = chat_actions.check(db, {"day": target, "items": [
                {"food_id": it["food_id"], "grams": it["grams"]} for it in items]})
            if "error" in checked:
                ui.notify("Something in it is no longer in your library", type="warning")
                return
            chat_actions.apply(db, checked["proposal"])
            cards.mark(db, "notes", day, added=True)
            ui.notify(f"Added {len(items)} to {weekday}", type="positive")
            added_note()

        def dismiss() -> None:
            cards.mark(db, "notes", day, dismissed=True)
            hide()

        with box:
            ui.button(f"Add to {weekday}", icon="add", on_click=add).props(
                "unelevated dense no-caps color=primary").mark("notes-add")
            ui.button("Not now", on_click=dismiss).props(
                "flat dense no-caps color=primary").mark("notes-dismiss")

    ui_.ai_card(db, "notes", title="Yesterday's note", day=day,
                writing="Claude is reading yesterday's note…",
                footnote="Matched by Claude to foods in your library; check the "
                         "amounts before adding",
                extra=offers, style="margin-bottom:18px", foldable=True)


def _garmin_notices(lines: list[str], *, icon: str = "watch",
                    mark: str = "garmin-notice") -> None:
    """What is wrong with the watch's sync (the key runs out soon, Garmin
    refused it, nothing came in for a day), with the way to Settings: nothing
    when all is well or no key is set. Also draws the automatic backup's
    (autobackup.notices)."""
    if not lines:
        return
    with ui.element("div").classes("w-full").style(
            f"background:{theme.rgba(theme.WARN, .1)};border:1px solid {theme.WARN};"
            "border-radius:18px;padding:12px 16px").mark(mark):
        for line in lines:
            with ui.row().classes("items-start gap-2 no-wrap w-full"):
                ui.icon(icon).style(f"color:{theme.WARN};font-size:20px")
                ui.label(line).classes("text-sm").style("min-width:0")
        ui.link("Open Settings", "/settings").classes("text-sm").style(
            f"color:{theme.PRIMARY};font-weight:600;margin-left:28px")


def _notes_reminder(noted: list[dict]) -> None:
    """Days that still have a note ("add properly later"), so they are not
    forgotten. Each links to its day; emptying the note there clears it.
    Shows the newest ``NOTES_SHOWN``; tapping the heading, its chevron or
    "Show … more" opens the card to every day in ``noted``. The rest are
    drawn at the first tap (no query: they are already in ``noted``), so
    Home itself stays as light as before."""
    if not noted:
        return
    n = len(noted)
    folds = n > NOTES_SHOWN
    with ui.element("div").classes("w-full").style(
            f"background:{theme.NOTE_SOFT};border:1px solid {theme.NOTE};"
            "border-radius:18px;padding:12px 16px;margin-bottom:18px").mark(
            "notes-reminder"):
        with ui.row().classes("items-center gap-2 no-wrap w-full"):
            heading = ui.row().classes("items-center gap-2 no-wrap grow").style(
                "min-width:0" + (";cursor:pointer" if folds else "")).mark(
                "notes-reminder-heading")
            with heading:
                ui.icon("sticky_note_2").style(f"color:{theme.NOTE};font-size:20px")
                ui.label(f"{n} day{'s' if n != 1 else ''} with a note still to enter"
                         ).classes("text-sm").style("font-weight:600")
            if folds:
                chevron = ui.button(icon="expand_more").props(
                    'flat round dense size=sm color=dark '
                    'aria-label="Show every day with a note"').style(
                    "flex:0 0 auto;margin:-4px -8px -4px 0").mark("notes-reminder-fold")
        with ui.column().classes("w-full gap-1").style("margin-top:6px"):
            for row in noted[:NOTES_SHOWN]:
                _noted_day(row)
            if not folds:
                return
            rest = ui.column().classes("w-full gap-1").mark("notes-reminder-rest")
            rest.set_visibility(False)
            more = ui.button(f"Show {n - NOTES_SHOWN} more", icon="expand_more").props(
                "flat dense no-caps color=primary").style(
                "align-self:flex-start;margin:2px 0 -4px -6px").mark(
                "notes-reminder-more")

    def toggle() -> None:
        opening = not rest.visible
        if opening and not rest.default_slot.children:
            with rest:
                for row in noted[NOTES_SHOWN:]:
                    _noted_day(row)
        rest.set_visibility(opening)
        icon = "expand_less" if opening else "expand_more"
        chevron.props(f'icon={icon} aria-label="'
                      + ("Show fewer days" if opening
                         else "Show every day with a note") + '"')
        more.set_text("Show fewer" if opening else f"Show {n - NOTES_SHOWN} more")
        more.props(f"icon={icon}")

    heading.on("click", toggle)
    chevron.on_click(toggle)
    more.on_click(toggle)


def _noted_day(row: dict) -> None:
    """One line of the notes reminder: the day, then the note's first line."""
    first = row["note"].strip().splitlines()[0]
    with ui.link(target=f'/today/{row["day"]}').classes(
            "w-full").style("text-decoration:none;color:inherit"):
        with ui.row().classes("items-baseline gap-2 no-wrap w-full"):
            ui.label(_nice_date(row["day"])).classes(
                "text-sm").style(
                f"color:{theme.PRIMARY};font-weight:600;flex:0 0 auto")
            ui.label(first).classes("ph-muted text-sm").style(
                "min-width:0;overflow:hidden;text-overflow:ellipsis;"
                "white-space:nowrap")


def _nice_date(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d:%A} {d.day} {d:%b}"


def render(db: NutritionDB) -> None:
    day = today_iso()
    totals = db.totals_for_day(day)
    all_goals = db.goals()
    goals = planner.day_goals(all_goals, totals)     # relative goals: today's kcal
    popular = db.popular_foods(limit=6) or db.foods()[:6]

    with theme.page_shell(_nice_date(day), active="home"), \
            ui.element("div").classes("ph-home w-full"):
        _notes_reminder(day_notes.days_with_notes(db, limit=NOTES_LISTED))
        _garmin_notices(garmin_sync.notices(db))
        _garmin_notices(autobackup.notices(db), icon="cloud_off", mark="backup-notice")
        _week_link(db, all_goals)
        _experiment_links(db)
        _pattern_card(db, day)
        _notes_card(db, day)
        # One set of balanced columns, each card at its own height (the cards
        # used to sit in rows, stretched to the tallest one and half empty).
        # On a phone it is one column, in this order, except that Today
        # (``ph-home-today``) moves above everything, so the ring shows without
        # scrolling (CSS in core/theme.py).
        with ui.element("div").classes("ph-masonry"):
            with theme.link_card("/today", pad=20, accent=theme.PRIMARY,
                                 cls="ph-home-today", mark="link-today"):
                with ui.row().classes("items-baseline justify-between w-full no-wrap"
                                      ).style("padding-right:22px"):
                    with ui.column().classes("gap-0"):
                        ui.label("Today").classes("ph-display text-2xl")
                        ui.label("your log · tap to open").classes("ph-muted text-xs")
                    _streak_line(db.logging_streak())
                with ui.row().classes("items-center w-full no-wrap").style(
                        "gap:18px;margin-top:14px"):
                    _calorie_ring(totals["energy_kcal"], goals.get("energy_kcal"))
                    _today_grade(day, totals, goals)
                with ui.element("div").classes("w-full").style(
                        "display:grid;grid-template-columns:repeat(3,minmax(0,1fr));"
                        f"gap:16px;margin-top:18px;padding-top:16px;"
                        f"border-top:1px solid {theme.TRACK}"):
                    for k in ("protein_g", "carbs_g", "fat_g"):
                        _macro_pill(k, totals[k], goals.get(k))
            with theme.link_card("/trends", pad=22, accent=theme.BLUE, mark="link-trends"):
                ui.label("Trends").classes("ph-display text-xl")
                ui.label(f"last {TREND_DAYS} full days · tap to explore").classes(
                    "ph-muted text-xs")
                _trends_preview(db)
            with theme.link_card("/trends", pad=20, accent=theme.PRIMARY,
                                 mark="link-week-delta"):
                ui.label("This week vs last week").classes("ph-display text-lg")
                ui.label("7-day averages · today not included").classes(
                    "ph-muted text-xs")
                _week_delta(db)
            with theme.link_card("/diary", pad=20, accent=theme.BLUE, mark="link-diary"):
                ui.label("Diary").classes("ph-display text-xl")
                ui.label("your eating history").classes("ph-muted text-xs")
                _diary_teaser(db)
            with theme.click_card(lambda: open_day_picker(db, day), pad=20,
                                  accent=theme.BERRY, icon="calendar_month",
                                  mark="link-calendar"):
                ui.label("Calendar").classes("ph-display text-xl")
                ui.label("log a different day").classes("ph-muted text-xs")
                _calendar_preview(day)
            with theme.link_card("/plan", pad=20, accent=theme.CAUTION, mark="link-plan"):
                ui.label("Plan a day").classes("ph-display text-xl")
                ui.label("build a day around your goals").classes("ph-muted text-xs")
                _plan_teaser()
            with theme.link_card("/leaderboards", pad=20, accent=theme.ACCENT,
                                 mark="link-leaderboards"):
                ui.label("Leaderboards").classes("ph-display text-xl")
                ui.label("best per nutrient & value").classes("ph-muted text-xs")
                _leaderboard_mini(db)
            with theme.link_card("/weight", pad=20, accent=theme.PRIMARY,
                                 mark="link-weight"):
                ui.label("Weight").classes("ph-display text-xl")
                ui.label("trend & energy use").classes("ph-muted text-xs")
                _weight_teaser(db)
            with theme.link_card("/month", pad=20, accent=theme.PRIMARY, mark="link-month"):
                ui.label("Month in review").classes("ph-display text-xl")
                ui.label("the month against the one before").classes("ph-muted text-xs")
            with theme.link_card("/body", pad=20, accent=theme.PRIMARY, mark="link-body"):
                ui.label("Body").classes("ph-display text-xl")
                ui.label("sleep, training & what you burned").classes("ph-muted text-xs")
            with theme.link_card("/activities", pad=20, accent=theme.PRIMARY,
                                 mark="link-activities"):
                ui.label("Activities").classes("ph-display text-xl")
                ui.label("each sport, side by side & your best sessions").classes(
                    "ph-muted text-xs")
            with theme.link_card("/sleep", pad=20, accent=theme.PRIMARY,
                                 mark="link-sleep"):
                ui.label("Sleep").classes("ph-display text-xl")
                ui.label("how long, how well & when, night by night").classes(
                    "ph-muted text-xs")
            with theme.link_card("/alcohol", pad=20, accent=BY_KEY["alcohol_g"].color,
                                 mark="link-alcohol"):
                ui.label("Alcohol").classes("ph-display text-xl")
                ui.label("grams, glasses & drinking days").classes("ph-muted text-xs")
                _alcohol_teaser(db)
            with theme.link_card("/library", pad=20, accent=theme.PRIMARY):
                ui.label("Foods").classes("ph-display text-xl")
                ui.label("your library").classes("ph-muted text-xs")
                _food_mosaic(popular)
            with theme.link_card("/patterns", pad=20, accent=theme.GOOD,
                                 mark="link-patterns"):
                ui.label("Patterns").classes("ph-display text-xl")
                ui.label("your eating habits").classes("ph-muted text-xs")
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
            "type": "pie", "radius": ["80%", "92%"], "silent": True,
            "label": {"show": False}, "startAngle": 90,
            "data": [{"value": min(total, target),
                     "itemStyle": {"color": theme.WARN if over else theme.PRIMARY}},
                    {"value": remaining, "itemStyle": {"color": theme.TRACK}}],
        })
        if over:
            # Inner ring only appears once over goal: how far over, as its
            # own 0-100% arc (capped at 2x the goal) — otherwise a big
            # overage would just look like "a full red circle" with no way
            # to tell +1 kcal over from +1000.
            over_ratio = min(over / target, 1.0)
            series.append({
                "type": "pie", "radius": ["64%", "74%"], "silent": True,
                "label": {"show": False}, "startAngle": 90,
                "data": [{"value": over_ratio, "itemStyle": {"color": theme.WARN}},
                        {"value": 1 - over_ratio,
                         "itemStyle": {"color": theme.rgba(theme.WARN, .22)}}],
            })
    else:
        subtext = "kcal today"
        series.append({
            "type": "pie", "radius": ["80%", "92%"], "silent": True,
            "label": {"show": False}, "startAngle": 90,
            "data": [{"value": max(total, 1), "itemStyle": {"color": theme.PRIMARY}}],
        })
    # The number and its caption are HTML on top of the chart, not ECharts title
    # text. Canvas content isn't touched by a phone browser's dark mode, which
    # does darken the white card behind it: the dark ink ended up on a dark
    # card. HTML text is adjusted together with the card, so it reads either way.
    with ui.element("div").style(
            "position:relative;width:140px;height:140px;flex:0 0 auto"):
        ui.echart({"series": series}).classes("ph-echart").style(
            "width:140px;height:140px")
        with ui.column().classes("items-center gap-0").style(
                "position:absolute;left:0;right:0;top:50%;transform:translateY(-50%);"
                "pointer-events:none"):
            ui.label(fmt(total, "kcal")).classes("ph-num").style(
                f"font-size:26px;line-height:1.15;color:{theme.INK}").mark("ring-kcal")
            ui.label(subtext).style(f"font-size:11px;color:{theme.MUTED}")


def _today_grade(day: str, totals: dict, goals: dict) -> None:
    """Beside the ring: today's grade with its look of the moment (a grey
    "so far" early in the day, see ``ui.grade_look``), ten segments for the
    ten points, and the calories still to go. Nothing logged: no grade."""
    kcal, goal = totals["energy_kcal"], goals.get("energy_kcal")
    with ui.column().classes("gap-1").style("flex:1 1 0;min-width:0"):
        if kcal > 0:
            grade = planner.day_grade(totals, goals)
            early = day_is_early(day)
            word, color = grade_look(grade, early)
            ui.label("Day grade" + (" · so far" if early else "")).classes(
                "ph-muted text-xs")
            with ui.row().classes("items-baseline gap-1 no-wrap"):
                ui.label(f"{grade.score:.1f}").classes(
                    "ph-display leading-none").style(
                    f"font-size:40px;color:{theme.INK if early and color == theme.MUTED else color}"
                    ).mark("home-grade")
                ui.label("/10").classes("ph-num ph-muted text-sm")
            with ui.element("div").classes("w-full").style(
                    "display:flex;gap:3px;margin-top:4px").props('aria-hidden="true"'):
                for i in range(10):
                    ui.element("div").style(
                        "flex:1;height:4px;border-radius:2px;background:"
                        f"{(theme.PRIMARY if color in (theme.MUTED, theme.GOOD) else color) if i < round(grade.score) else theme.TRACK}")
        else:
            ui.label("Day grade").classes("ph-muted text-xs")
            ui.label("Nothing logged yet").classes("text-sm")
        if goal and goal["enabled"] and goal["target"]:
            left = goal["target"] - kcal
            ui.label(f'{fmt(abs(left), "kcal")} kcal {"left" if left >= 0 else "over"}'
                     ).classes("ph-num text-sm").style("margin-top:6px")


_COLD_FLAME = "#6ab9e8"  # streak intact but today not logged yet — flame "gone cold"


def _streak_line(streak: dict) -> None:
    if streak["current"] <= 0:
        return
    color = theme.ACCENT if streak["logged_today"] else _COLD_FLAME
    text = f'{streak["current"]}-day streak'
    if not streak["logged_today"]:
        text += " · log today to keep it"
    with ui.row().classes("items-center gap-1 no-wrap").style(
            f"flex:0 1 auto;padding:3px 10px;border-radius:999px;"
            f"border:1px solid {theme.LINE}"):
        ui.icon("local_fire_department").classes("text-sm").style(f"color:{color}")
        ui.label(text).classes("text-xs font-medium ph-num").style(f"color:{color}")


def _macro_pill(key: str, total: float, goal: dict | None) -> None:
    n = BY_KEY[key]
    has_goal = bool(goal and goal["enabled"] and goal["target"])
    with ui.column().classes("gap-1").style("min-width:0"):
        ui.label(n.label).classes("text-xs ph-muted")
        with ui.row().classes("items-baseline gap-0 no-wrap"):
            ui.label(fmt(total, n.unit)).classes("ph-num text-sm")
            if has_goal:
                ui.label(f'/{fmt(goal["target"], n.unit)}{n.unit}').classes(
                    "ph-num ph-muted text-sm")
        with ui.element("div").classes("w-full").style(
                f"height:2px;border-radius:1px;background:{theme.TRACK}"):
            share = min(total / goal["target"], 1.0) if has_goal else 0
            ui.element("div").style(
                f"height:2px;border-radius:1px;width:{share * 100:.0f}%;"
                f"background:{n.color}")


TREND_DAYS = 14


def _trends_preview(db: NutritionDB) -> None:
    """A taste of the Trends page: its top headline for the last 30 days,
    then the last two weeks of calories (bars coloured by where each day
    landed against the goal, the goal's healthy zone shaded, a 7-day
    average line) above a strip of day-grade squares — a mini calendar.
    Full days only (ending yesterday), same as Trends."""
    td = TrendData.load(db)
    if td.empty:
        ui.label("Trends appear after your first full day").classes(
            "ph-muted text-sm").style("margin-top:10px")
        return

    start30 = max(td.first_day, shift_days(td.last_day, -29))
    tops = headlines(td, start30, td.last_day,
                     len(iso_days(start30, td.last_day)))
    if tops:
        h = tops[0]
        color = TONE_COLOR[h.tone]
        with ui.row().classes("items-center gap-2 no-wrap w-full").style(
                f"margin-top:10px;padding:8px 10px;border-radius:12px;"
                f"background:{theme.rgba(color, .08)}"):
            ui.icon(h.icon).classes("text-lg").style(f"color:{color}")
            with ui.column().classes("gap-0").style("min-width:0"):
                ui.label(h.title).classes("text-sm").style(
                    f"font-weight:600;color:{theme.INK};line-height:1.2")
                ui.label(h.detail).classes("text-xs ph-muted").style(
                    "white-space:nowrap;overflow:hidden;text-overflow:ellipsis")

    days = iso_days(shift_days(td.last_day, -(TREND_DAYS - 1)), td.last_day)
    goal = td.goals.get("energy_kcal")
    goal = goal if goal and goal["enabled"] else None
    # Average over all history first so the window's first days still get
    # a full 7-day window.
    all_days = td.all_days()
    roll = stats.rolling_mean([td.value("energy_kcal", d) for d in all_days],
                              ROLLING_DAYS)
    roll_by_day = dict(zip(all_days, roll))

    labels = [date.fromisoformat(d).strftime("%a")[0] for d in days]
    bars, squares = [], []
    # No tooltip: charts in a Home link card don't take the mouse
    # (.ph-link .ph-echart), so a click anywhere opens Trends.
    for i, d in enumerate(days):
        kcal = td.value("energy_kcal", d)
        b = stats.band(kcal, goal)
        g = td.grades.get(d)
        bars.append(None if kcal is None else {
            "value": round(kcal),
            "itemStyle": {"color": BAND_COLOR.get(b, theme.PRIMARY)}})
        squares.append({"value": [i, 0], "itemStyle": {
            "color": _grade_color(g) if g is not None
            else theme.rgba(theme.LINE, .6)}})

    zone = {}
    if goal:
        zone = {"markArea": {"silent": True, "data": [[
            {"yAxis": goal["healthy_low"],
             "itemStyle": {"color": theme.rgba(theme.GOOD, .08)}},
            {"yAxis": goal["healthy_high"]}]]}}
    roll_vals = [None if (v := roll_by_day.get(d)) is None else round(v)
                 for d in days]
    ui.echart({
        "animationDuration": 600,
        "grid": [{"left": 4, "right": 4, "top": 10, "bottom": 46},
                 {"left": 4, "right": 4, "height": 16, "bottom": 22}],
        "xAxis": [{"type": "category", "gridIndex": 0, "data": labels,
                   "axisLabel": {"show": False}, "axisTick": {"show": False},
                   "axisLine": {"show": False}},
                  {"type": "category", "gridIndex": 1, "data": labels,
                   "axisTick": {"show": False}, "axisLine": {"show": False},
                   "axisLabel": {"fontSize": 10, "color": theme.MUTED}}],
        "yAxis": [{"type": "value", "gridIndex": 0, "show": False, "min": 0},
                  {"type": "value", "gridIndex": 1, "show": False,
                   "min": -1, "max": 1}],
        "series": [
            {"type": "bar", "xAxisIndex": 0, "yAxisIndex": 0,
             "barWidth": "62%", "data": bars,
             "itemStyle": {"borderRadius": [6, 6, 0, 0]}, **zone},
            {"type": "line", "xAxisIndex": 0, "yAxisIndex": 0,
             "smooth": .3, "showSymbol": False, "z": 3,
             "color": theme.INK, "lineStyle": {"width": 2, "opacity": .55},
             "data": roll_vals},
            {"type": "scatter", "xAxisIndex": 1, "yAxisIndex": 1,
             "symbol": "roundRect", "symbolSize": 14, "data": squares,
             "silent": True},
        ],
    }).classes("w-full ph-echart").style("height:190px")
    with ui.row().classes("items-center gap-x-3 gap-y-1").style(
            "margin-top:2px"):
        for color, text in ((theme.GOOD, "in range"),
                            (theme.CAUTION, "a bit off"),
                            (theme.WARN, "too far")):
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.element("span").style(
                    f"width:8px;height:8px;border-radius:2px;background:{color}")
                ui.label(text).classes("text-xs ph-muted")
        with ui.row().classes("items-center gap-1 no-wrap"):
            ui.element("span").style(
                f"width:14px;height:2px;background:{theme.INK};opacity:.55")
            ui.label(f"{ROLLING_DAYS}-day avg").classes("text-xs ph-muted")
        ui.label("· squares: day grade").classes("text-xs ph-muted")


_DELTA_KEYS = ["energy_kcal", "protein_g", "sugar_g", "fiber_g"]
_DELTA_FLAT = 1.0  # a change smaller than this % reads as "about the same"


def _week_delta(db: NutritionDB) -> None:
    """This week's vs last week's daily average for a couple of key
    nutrients — both windows end yesterday (today's still-incomplete log
    would skew an average) and only count days that actually have food
    logged, same convention as Patterns' "Average vs. thresholds"."""
    end = clock.today() - timedelta(days=1)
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


def _weight_teaser(db: NutritionDB) -> None:
    start = (clock.today() - timedelta(days=60)).isoformat()
    weights = db.weights(start=start)
    if not weights:
        ui.label("Weigh in to see what your intake does").classes(
            "ph-muted text-sm").style("margin-top:10px")
        return
    trend = body.trend(weights)
    now = trend[-1]["trend_kg"]
    week_ago = (date.fromisoformat(weights[-1]["day"])
                - timedelta(days=7)).isoformat()
    earlier = [t["trend_kg"] for t in trend if t["day"] <= week_ago]
    with ui.column().classes("w-full gap-0").style("margin-top:14px"):
        ui.label(f"{now:.1f} kg").classes("ph-num text-2xl font-medium")
        if earlier:
            delta = now - earlier[-1]
            ui.label(f"{'+' if delta > 0 else '−' if delta < 0 else ''}"
                     f"{abs(delta):.1f} kg in 7 days · trend").classes(
                "ph-muted text-xs")
        else:
            ui.label("trend").classes("ph-muted text-xs")
        days = (clock.today() - date.fromisoformat(weights[-1]["day"])).days
        if days >= 3:
            ui.label(f"last weigh-in {days} days ago").classes("ph-muted text-xs")


def _alcohol_teaser(db: NutritionDB) -> None:
    end = clock.today()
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
    end = clock.today() - timedelta(days=1)
    start = end - timedelta(days=29)
    rows = db.daily_totals_range(start.isoformat(), end.isoformat())
    if not rows:
        ui.label("Log a few days to see patterns").classes(
            "ph-muted text-sm").style("margin-top:10px")
        return
    avg = {n.key: sum(r[n.key] or 0 for r in rows) / len(rows)
          for n in DISPLAY_NUTRIENTS}
    goals = planner.day_goals(goals, avg)            # relative goals: the average day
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
    end = clock.today()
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
    # Every goal that is on, but not calories: the Today card's ring has them.
    active = [n.key for n in DISPLAY_NUTRIENTS
              if n.key != "energy_kcal" and goals.get(n.key, {}).get("enabled")]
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
                        f"height:7px;border-radius:5px;background:{theme.TRACK};overflow:hidden"):
                    ui.element("div").style(
                        f"height:100%;width:{pct*100:.0f}%;border-radius:5px;"
                        f"background:{theme.WARN if over else n.color}")
