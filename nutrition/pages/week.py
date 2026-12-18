"""Weekly review: the last full week against the week before, on one page.
The facts come from ``review.py`` and ``levers.py``; this only lays them out."""
from __future__ import annotations

from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import body, clock, day_notes, levers, review
from .. import ui as ui_
from ..db import NutritionDB
from ..ui import fmt, grade_band

LEVERS_SHOWN = 3
_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _span(start: str, end: str) -> str:
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    if s.month == e.month:
        return f"{s.day} to {e.day} {e:%B}"
    return f"{s.day} {s:%b} to {e.day} {e:%b}"


def _day_name(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d:%A} {d.day}"


def _delta(now: float | None, before: float | None, digits: int = 1) -> str | None:
    if now is None or before is None:
        return None
    change = now - before
    if abs(change) < 0.5 * 10 ** -digits:
        return "the same as the week before"
    return (f"{abs(change):.{digits}f} {'up' if change > 0 else 'down'} "
            "on the week before")


def _valid_monday(value: str | None) -> tuple[str, str]:
    latest = review.last_full_week(clock.today())
    try:
        chosen = review.week_of(date.fromisoformat(value or ""))
    except ValueError:
        return latest
    return chosen if chosen[0] <= latest[0] else latest


def _headline(r: review.Review) -> None:
    """The week as a whole (its average intake, graded) leads; the grades of
    the single days are the line under it."""
    with theme.card(pad=22, cls="w-full"):
        if r.whole is None:
            ui.label("Nothing fully logged this week." if not r.days else
                     "Set some goals to grade the week.").classes("ph-muted")
            return
        label, color = grade_band(r.whole)
        with ui.row().classes("items-baseline gap-2"):
            ui.label(f"{r.whole:.1f}").classes(
                "ph-display text-5xl leading-none").style(f"color:{color}").mark(
                "week-grade")
            ui.label("/ 10 · the week's average intake").classes("ph-muted text-sm")
        note = _delta(r.whole, r.whole_before)
        ui.label((note[0].upper() + note[1:] + ".") if note else
                 "No week before to compare with.").classes("text-sm")
        if r.grade is not None:
            before = (f" (week before: {r.grade_before:.1f})"
                      if r.grade_before is not None else "")
            ui.label(f"Daily grades: mean {r.grade:.1f}{before}, "
                     f"median {r.median:.1f}.").classes("text-sm").mark("week-daily")
        ui.label(f"{r.days} of 7 days fully logged" +
                 (f" · {r.days_before} the week before" if r.days_before else "")
                 ).classes("ph-muted text-xs")


def _days(r: review.Review) -> None:
    with theme.card(pad=18, cls="w-full"):
        ui.label("Day by day").classes("ph-display text-xl")
        monday = date.fromisoformat(r.start)
        with ui.element("div").style(
                "display:grid;grid-template-columns:repeat(7,minmax(0,1fr));"
                "gap:clamp(3px,1vw,8px);width:100%;margin-top:10px"):
            for i, name in enumerate(_WEEKDAYS):
                day = (monday + timedelta(days=i)).isoformat()
                score = r.grades.get(day)
                color = grade_band(score)[1] if score is not None else theme.TRACK
                with ui.column().classes("items-center gap-1").style(
                        "cursor:pointer;min-width:0").on(
                        "click", lambda d=day: ui.navigate.to(f"/today/{d}")):
                    ui.label(name).classes("ph-muted text-xs")
                    with ui.element("div").style(
                            f"width:100%;aspect-ratio:1;max-width:56px;"
                            f"border-radius:14px;background:{color};display:flex;"
                            "align-items:center;justify-content:center"):
                        ui.label(f"{score:.1f}" if score is not None else "–").classes(
                            "ph-num text-sm font-semibold").style(
                            f"color:{theme.ON_SIGNAL if score is not None else theme.MUTED}")
        if r.best_day and r.worst_day and r.best_day != r.worst_day:
            ui.label(
                f"Best: {_day_name(r.best_day)} ({r.grades[r.best_day]:.1f}). "
                f"Hardest: {_day_name(r.worst_day)} ({r.grades[r.worst_day]:.1f})"
                + (f", mostly {r.worst_reason.lower()}." if r.worst_reason else ".")
                ).classes("text-sm").style("margin-top:10px")
        ui.label("Tap a day to open it.").classes("ph-muted text-xs")


def _callouts(r: review.Review) -> None:
    def card(title: str, icon: str, color: str, w: review.NutrientWeek,
             line: str) -> None:
        with theme.card(pad=18, cls="w-full"):
            with ui.row().classes("items-center gap-2 no-wrap"):
                ui.icon(icon).style(f"color:{color};font-size:22px")
                ui.label(title).classes("ph-muted text-sm")
            ui.label(w.label).classes("ph-display text-2xl")
            ui.label(line).classes("text-sm")

    if r.went_well:
        w = r.went_well
        gained = w.in_range - w.in_range_before
        line = f"In range on {w.in_range} of {r.days} days"
        if r.days_before and gained > 0:
            line += f", {gained} more than the week before"
        card("Went well", "thumb_up", theme.GOOD, w, line + ".")
    if r.to_watch:
        w = r.to_watch
        kind = w.status[0] if w.status else "ok"
        amount = f"{fmt(w.status[1], w.unit)} {w.unit}" if w.status else ""
        how = {"limit": f"on average {amount} over your limit",
               "over": f"on average {amount} over the healthy range",
               "under": f"on average {amount} short of the healthy range",
               "short": f"on average {amount} under your minimum",
               "ok": "the average is fine, single days were not"}[kind]
        card("To watch", "visibility", theme.ACCENT, w,
             f"In range on {w.in_range} of {r.days} days; {how}.")


_KIND_COLOR = {"ok": theme.GOOD, "under": theme.GOOD_LIGHT, "short": theme.CAUTION,
               "over": theme.ACCENT, "limit": theme.WARN}
_KIND_WORD = {"ok": "in range", "under": "a little low", "short": "too low",
              "over": "a little high", "limit": "too high"}


def _table(r: review.Review) -> None:
    """Every goal nutrient at a glance: a dot per day (colour = where the day
    landed against the goal), the week's average, and whether that average
    moved towards the healthy range or away from it."""
    monday = date.fromisoformat(r.start)
    week = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
    with theme.card(pad=18, cls="w-full"):
        ui.label("Against your goals, day by day").classes("ph-display text-xl")
        strip = ("display:grid;grid-template-columns:repeat(7,minmax(0,1fr));"
                 "gap:3px;width:100%")
        with ui.element("div").style(strip + ";margin-top:10px"):
            for name in _WEEKDAYS:
                ui.label(name).classes("ph-muted").style(
                    "text-align:center;font-size:10px")
        for w in r.nutrients:
            with ui.row().classes("items-baseline w-full no-wrap").style(
                    "gap:8px;margin-top:9px"):
                ui.label(w.label).classes("text-sm grow").style(
                    "overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
                    "min-width:0")
                ui.label("–" if w.now is None else
                         f"{fmt(w.now, w.unit)} {w.unit}").classes(
                    "ph-num text-sm").style("white-space:nowrap")
                if w.now is not None and w.before:
                    change = (w.now - w.before) / w.before * 100
                    arrow = "▲" if change > 0.5 else "▼" if change < -0.5 else "="
                    color = {"closer": theme.GOOD, "further": theme.WARN}.get(
                        w.moved, theme.MUTED)
                    ui.label(f"{arrow}{abs(change):.0f}%").classes(
                        "ph-num text-xs font-semibold").style(
                        f"color:{color};white-space:nowrap;width:40px;"
                        "text-align:right;flex:0 0 auto")
            with ui.element("div").style(strip + ";margin-top:3px"):
                for day in week:
                    kind = w.days.get(day)
                    cell = ui.element("div").style(
                        "height:11px;border-radius:4px;"
                        f"background:{_KIND_COLOR[kind] if kind else theme.TRACK}")
                    cell.tooltip(f"{_day_name(day)}: "
                                 f"{_KIND_WORD[kind] if kind else 'not logged'}")
        with ui.row().classes("items-center w-full").style(
                "gap:4px 12px;flex-wrap:wrap;margin-top:12px"):
            for kind in ("short", "under", "ok", "over", "limit"):
                with ui.row().classes("items-center no-wrap").style("gap:5px"):
                    ui.element("div").style(
                        "width:10px;height:10px;border-radius:3px;"
                        f"background:{_KIND_COLOR[kind]}")
                    ui.label(_KIND_WORD[kind]).classes("ph-muted").style(
                        "font-size:11px")
        ui.label("Number: the week's average. Arrow: against the week before; "
                 "green when it moved towards the healthy range, red when away."
                 ).classes("ph-muted").style("font-size:11px;margin-top:4px")


def _levers(db: NutritionDB, r: review.Review, totals: dict[str, dict],
            goals: dict) -> None:
    """What cost most this week: per food, how much higher the mean of this
    week's daily grades would have been with half as much of it. Exact
    arithmetic over these seven days, so one evening counts too."""
    week = {d: t for d, t in totals.items() if r.start <= d <= r.end}
    foods = levers.by_food(db.expanded_entries(r.start, r.end))
    found = [x for x in levers.levers(week, foods, goals, min_days=1)
             if x.gain >= 0.05][:LEVERS_SHOWN]
    with theme.card(pad=18, cls="w-full"):
        ui.label("What cost most this week").classes("ph-display text-xl")
        ui.label("how much higher the mean of this week's daily grades would "
                 "have been with half as much of one food").classes(
            "ph-muted text-xs")
        if not found:
            ui.label("No single food would have moved it by 0.05 or more."
                     ).classes("ph-muted text-sm").style("margin-top:10px")
        for x in found:
            with ui.row().classes("items-center w-full no-wrap gap-3 ph-lift").style(
                    f"cursor:pointer;padding:8px 2px;border-top:1px solid {theme.LINE};"
                    "margin-top:8px").on(
                    "click", lambda fid=x.food_id: ui.navigate.to(f"/food/{fid}")):
                with ui.column().classes("gap-0 grow").style("min-width:0"):
                    ui.label(x.name).classes("text-sm ph-clamp2")
                    ui.label(f"eaten on {x.days} day{'s' if x.days != 1 else ''} "
                             "this week").classes("ph-muted text-xs")
                ui.label(f"+{x.gain:.2f}").classes(
                    "ph-num text-base font-semibold").style(
                    f"color:{theme.GOOD};flex:0 0 auto")
        ui.link("Over a longer period: Trends", "/trends").classes("text-xs").style(
            f"color:{theme.PRIMARY};margin-top:8px;display:inline-block")


def _loose_ends(db: NutritionDB, r: review.Review) -> None:
    partial = sorted(d for d in db.partial_days() if r.start <= d <= r.end)
    noted = day_notes.days_with_notes(db)
    weights = db.weights(start=(date.fromisoformat(r.start)
                                - timedelta(days=21)).isoformat(), end=r.end)
    lines: list[tuple[str, str | None]] = []
    for d in partial:
        lines.append((f"{_day_name(d)} is marked not fully logged, so it is "
                      "left out above.", f"/today/{d}"))
    for row in noted[:4]:
        first = row["note"].strip().splitlines()[0]
        lines.append((f'Note still to enter for {_day_name(row["day"])}: {first}',
                      f'/today/{row["day"]}'))
    trend = body.trend(weights)
    in_week = [t for t in trend if t["day"] >= r.start]
    earlier = [t for t in trend if t["day"] < r.start]
    if in_week and earlier:
        change = in_week[-1]["trend_kg"] - earlier[-1]["trend_kg"]
        lines.append((f'Weight trend {in_week[-1]["trend_kg"]:.1f} kg, '
                      f"{'+' if change > 0 else '−' if change < 0 else ''}"
                      f"{abs(change):.1f} kg over the week.", "/weight"))
    elif not weights:
        lines.append(("No weigh-ins yet. A few a week show whether your calorie "
                      "goal fits.", "/weight"))
    with theme.card(pad=18, cls="w-full"):
        ui.label("Loose ends").classes("ph-display text-xl")
        if not lines:
            ui.label("Nothing left open.").classes("ph-muted text-sm")
        for text, url in lines:
            with ui.link(target=url).style("text-decoration:none;color:inherit"):
                with ui.row().classes("items-start gap-2 no-wrap").style(
                        "margin-top:8px"):
                    ui.icon("chevron_right").style(
                        f"color:{theme.PRIMARY};margin-top:2px")
                    ui.label(text).classes("text-sm")


def render(db: NutritionDB, week: str | None = None) -> None:
    start, end = _valid_monday(week)
    latest = review.last_full_week(clock.today())[0]
    previous = review.week_before(start)[0]
    following = (date.fromisoformat(start) + timedelta(days=7)).isoformat()
    with theme.page_shell("Weekly review", subtitle=_span(start, end),
                          active="week"):
        with ui.row().classes("items-center gap-1"):
            ui.button("Week before", icon="chevron_left",
                      on_click=lambda: ui.navigate.to(f"/week/{previous}")).props(
                "flat no-caps dense color=primary").mark("week-previous")
            if start < latest:
                ui.button("Week after",
                          on_click=lambda: ui.navigate.to(f"/week/{following}")
                          ).props("flat no-caps dense color=primary "
                                  "icon-right=chevron_right").mark("week-next")
        goals = db.goals()
        first = review.week_before(start)[0]
        totals = {row["day"]: row for row in db.daily_totals_range(first, end)}
        r = review.build(totals, goals, start, end)
        # Advice for the coming week: written for the latest full week only;
        # an older week shows the card it got back then, if any.
        ui_.ai_card(db, "weekly", title="For the coming week", day=start,
                    generate=start == latest,
                    writing="Claude is reading this review…",
                    footnote="Written by Claude from this review and the planner's "
                             "picks from your foods",
                    next_time="There is a new one next week.")
        with ui.element("div").classes("ph-grid w-full").style(
                "grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr));"
                "align-items:start"):
            with ui.column().classes("w-full gap-5"):
                _headline(r)
                if r.days:
                    _days(r)
                    _callouts(r)
            with ui.column().classes("w-full gap-5"):
                if r.days:
                    _table(r)
                    _levers(db, r, totals, goals)
                _loose_ends(db, r)
