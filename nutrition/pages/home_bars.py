"""The two bars at the top of Home: health, which is today's day grade out of
100 instead of 10 (only here: a grade is out of 10 everywhere else), and
stamina, which is Garmin's Body Battery (``stamina.py``). A tap on one opens
what is behind it, in place; only then are its rows and its last seven days
loaded. Under stamina the buffs and debuffs of last night (``buffs.py``). Home
costs one query more (Body Battery), and six for those with a watch.

Without Body Battery in the last seven days (no watch) there is no stamina
bar at all.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import buffs, clock, garmin_sync, planner, stamina
from ..db import NutritionDB
from ..logo import HEART
from ..nutrients import DISPLAY_NUTRIENTS, STANDARD_GLASS_G
from ..ui import (compared_rows, day_is_early, fmt, grade_look, workout_duration,
                  workout_name)

HEALTH_FULL = 100
# The hit, as in a fighting game: health went down since this browser last
# showed it, so the piece that went stays, pale, for two seconds and then drains
# in two and a half (it was 1.3 s in all: over before Jesse noticed it).
# What was shown last is kept in the browser; a new day starts without a hit.
_HIT = """((day, now) => {
  let last = null;
  try { last = JSON.parse(localStorage.getItem('ph-health-seen') || 'null'); } catch (e) {}
  const play = () => {
    if (document.hidden) return;
    document.removeEventListener('visibilitychange', play);
    try { localStorage.setItem('ph-health-seen', JSON.stringify({day: day, points: now})); } catch (e) {}
    const piece = document.querySelector('.ph-hit');
    if (!piece || !last || last.day !== day || !(last.points > now)) return;
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    piece.animate([{width: (last.points - now) + '%'}, {width: '0%'}],
                  {duration: 2500, delay: 2000, easing: 'ease-in-out', fill: 'backwards'});
  };
  document.addEventListener('visibilitychange', play);
  play();
})"""
WEEK_BAR = 52               # px: the height of a full bar in the last seven days


def render(db: NutritionDB, day: str, totals: dict, goals: dict) -> None:
    watch_today = clock.calendar_today()
    week = (watch_today - timedelta(days=stamina.DAYS - 1)).isoformat()
    battery = db.battery_days(
        (watch_today - timedelta(days=buffs.LOOK_BACK_DAYS)).isoformat(),
        watch_today.isoformat())
    history, battery = battery, [r for r in battery if r["day"] >= week]
    with ui.element("div").classes("ph-card ph-home-bars w-full").style("padding:6px 20px"):
        with ui.element("div").classes("ph-bars w-full"):
            _health(db, day, totals, goals)
            if battery:
                with ui.element("div").style("min-width:0"):
                    _stamina(db, battery, watch_today)
                    _effects(_active(db, history, watch_today))


def _bar(key: str, name: str, value: str | None, unit: str, share: float, color: str,
         *, icon: Callable[[], None], spoken: str, detail: Callable[[], None],
         value_mark: str, hit: bool = False) -> None:
    """One bar with its heading; the heading is a button that opens
    ``detail``, drawn at the first tap. ``hit``: with the (empty) piece
    that ``_HIT`` drains."""
    with ui.element("div").style("padding:6px 0 14px;min-width:0"):
        with ui.element("button").classes("ph-bar-head").props(
                f'type=button aria-expanded=false aria-label="{spoken}"').mark(
                f"bar-{key}") as head:
            icon()
            ui.label(name).style("font-size:15px;font-weight:600;flex:1;min-width:0")
            ui.label(value or "–").classes("ph-num").style(
                f"font-size:20px;color:{theme.INK if value else theme.MUTED}").mark(
                value_mark if value else f"{key}-unknown")
            ui.label(unit).classes("ph-num ph-muted text-xs")
            chevron = ui.icon("expand_more").style(f"color:{theme.MUTED};font-size:20px")
        with ui.element("div").classes("w-full").style(
                f"position:relative;height:16px;border-radius:5px;overflow:hidden;"
                f"background:{theme.TRACK};margin-top:2px").props('aria-hidden="true"'):
            ui.element("div").style(
                f"height:16px;width:{max(0.0, min(1.0, share)) * 100:.0f}%;"
                f"background:{color}")
            if hit:
                ui.element("div").classes("ph-hit").style(
                    f"position:absolute;top:0;bottom:0;width:0;"
                    f"left:{max(0.0, min(1.0, share)) * 100:.0f}%;"
                    f"background:{theme.rgba(color, .45)}")
            for n in range(1, 10):          # ten segments
                ui.element("div").style(
                    f"position:absolute;top:0;bottom:0;left:{n * 10}%;width:2px;"
                    f"margin-left:-1px;background:{theme.SURFACE}")
        holder = ui.element("div").classes("w-full").style("margin-top:14px").mark(
            f"bar-{key}-detail")
        holder.set_visibility(False)

    def toggle() -> None:
        opening = not holder.visible
        if opening and not holder.default_slot.children:
            with holder:
                detail()
        holder.set_visibility(opening)
        head.props(f'aria-expanded={"true" if opening else "false"}')
        chevron.props(f'name={"expand_less" if opening else "expand_more"}')

    head.on("click", toggle)


def _row(label: str, under: str, points: str, share: float, color: str) -> None:
    with ui.row().classes("items-center w-full no-wrap").style(
            f"gap:12px;padding:9px 0;border-top:1px solid {theme.LINE}"):
        with ui.column().classes("gap-0").style("flex:1;min-width:0"):
            ui.label(label).classes("text-sm font-medium")
            if under:
                ui.label(under).classes("ph-muted text-xs")
        with ui.element("div").style(
                f"flex:0 0 64px;height:5px;border-radius:3px;background:{theme.TRACK}"
                ).props('aria-hidden="true"'):
            ui.element("div").style(
                f"height:5px;border-radius:3px;background:{color};"
                f"width:{max(0.0, min(1.0, share)) * 100:.0f}%")
        ui.label(points).classes("ph-num text-sm").style(
            "flex:0 0 38px;text-align:right;white-space:nowrap")


def _note(text: str) -> None:
    ui.label(text).classes("ph-muted text-xs").style(
        f"padding:9px 0 14px;border-top:1px solid {theme.LINE};line-height:1.45")


def _week(rows: list[tuple[date, float | None, float | None]], full: float, color: str,
          say: Callable[[float], str], mark: str) -> None:
    """The last seven days as bars: (day, a lighter bar behind it or None,
    the bar). A day without a number keeps its place."""
    with ui.element("div").classes("w-full").style(
            "display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:8px;"
            "margin-top:8px").mark(mark):
        for n, (day, behind, value) in enumerate(rows):
            tone = theme.INK if n == len(rows) - 1 else theme.MUTED
            with ui.column().classes("items-center gap-1").style("min-width:0"):
                ui.label("–" if value is None else say(value)).classes("ph-num").style(
                    f"font-size:12px;color:{tone}")
                with ui.element("div").classes("w-full").style(
                        f"position:relative;height:{WEEK_BAR}px"):
                    for height, shade in ((behind, theme.rgba(color, .28)), (value, color)):
                        if height is not None:
                            ui.element("div").style(
                                "position:absolute;left:0;right:0;bottom:0;border-radius:4px;"
                                f"height:{height / full * WEEK_BAR:.0f}px;background:{shade}")
                ui.label(f"{day:%a}").style(f"font-size:12px;color:{tone}")


def _link(text: str, url: str) -> None:
    ui.link(text, url).classes("text-sm").style(
        f"display:inline-block;padding:14px 0 4px;color:{theme.PRIMARY};font-weight:600;"
        "text-decoration:none")


# --- health ---------------------------------------------------------------------
def _health_points(of_grade: float) -> str:
    """A grade, or the points something costs it, on the bar's own scale: the
    6.3 the rest of the app shows is 63 here."""
    return f"{of_grade * HEALTH_FULL / 10:.0f}"


def _health(db: NutritionDB, day: str, totals: dict, goals: dict) -> None:
    grade = planner.day_grade(totals, goals) if totals["energy_kcal"] > 0 else None
    early = day_is_early(day)
    color = theme.PRIMARY
    if grade is not None:
        # early in the day a low grade is food still to come, not a red bar
        look = grade_look(grade, early)[1]
        color = theme.PRIMARY if look in (theme.MUTED, theme.GOOD) else look

    def icon() -> None:
        ui.html(f'<svg viewBox="0 0 100 90" width="18" height="17" aria-hidden="true">'
                f'<path d="{HEART}" fill="{theme.PRIMARY}"/></svg>', sanitize=False)

    _bar("health", "Health" + (" · so far" if grade is not None and early else ""),
         _health_points(grade.score) if grade is not None else None, f"/{HEALTH_FULL}",
         grade.score / 10 if grade is not None else 0, color, icon=icon,
         spoken=(f"Health, from today's grade: {_health_points(grade.score)} "
                 f"out of {HEALTH_FULL}"
                 if grade is not None else "Health: nothing logged yet"),
         detail=lambda: _health_detail(db, day, totals, goals, grade, early),
         value_mark="home-grade", hit=grade is not None)
    if grade is not None:
        ui.run_javascript(f"{_HIT}({json.dumps(day)}, {_health_points(grade.score)})")


def _against(nutrient, value: float, goal: dict) -> str:
    """ "27.9 g, healthy up to 20 g" """
    unit = nutrient.unit
    short = value < goal["healthy_low"]
    edge = goal["healthy_low"] if short else goal["healthy_high"]
    return (f'{fmt(value, unit)} {unit}, healthy {"from" if short else "up to"} '
            f"{fmt(edge, unit)} {unit}")


def _health_detail(db: NutritionDB, day: str, totals: dict, goals: dict, grade,
                   early: bool) -> None:
    if grade is None:
        _note("Nothing logged yet. The bar is today's day grade, and it fills as you eat."
              if totals["energy_kcal"] <= 0 else "No goals are on, so there is no day grade.")
    else:
        by_label = {n.label: n for n in DISPLAY_NUTRIENTS}
        most = max((points for _, points in grade.losses), default=1.0)
        for label, points in grade.losses:
            nutrient = by_label[label]
            to_come = early and label in grade.short
            under = _against(nutrient, totals[nutrient.key], goals[nutrient.key])
            _row(label, under + (" · still to come" if to_come else ""),
                 f"−{_health_points(points)}", points / most, theme.MUTED if to_come else theme.WARN)
        _note("Everything else is in its healthy range." if grade.losses
              else "Everything is in its healthy range.")
    today = date.fromisoformat(day)
    first = today - timedelta(days=6)
    rows = {r["day"]: r for r in db.daily_totals_range(first.isoformat(), day)}
    week = []
    for n in range(7):
        d = first + timedelta(days=n)
        row = rows.get(d.isoformat())
        of_day = planner.day_grade(row, planner.day_goals(goals, row)) if row else None
        week.append((d, None, of_day.score if of_day else None))
    ui.label("Last 7 days").classes("text-sm").style("font-weight:600")
    _week(week, 10, theme.PRIMARY, _health_points, "health-week")
    _link("Open today's totals", f"/today/{day}/insights")


# --- stamina --------------------------------------------------------------------
def _stamina(db: NutritionDB, battery: list[dict], today: date) -> None:
    row = next((r for r in battery if r["day"] == today.isoformat()), None)
    now = stamina.level(row["bb_latest"]) if row else None
    _bar("stamina", "Stamina", None if now is None else str(now), f"/{stamina.FULL}",
         (now or 0) / stamina.FULL, theme.BLUE,
         icon=lambda: ui.icon("bolt").style(f"color:{theme.BLUE};font-size:20px"),
         spoken=("Stamina: nothing from the watch yet today" if now is None else
                 f"Stamina, your watch's Body Battery: {now} out of {stamina.FULL}"),
         detail=lambda: _stamina_detail(db, battery, row, today), value_mark="home-stamina")


EFFECT_ICONS = {"short": "bedtime_off", "good": "bedtime", "bite": "restaurant",
                "training": "fitness_center", "drinks": "local_bar"}


def _active(db: NutritionDB, battery: list[dict], today: date) -> list[buffs.Effect]:
    """What of last night is with him today; six queries, and only one when the
    watch has no last night yet."""
    first = (today - timedelta(days=buffs.LOOK_BACK_DAYS)).isoformat()
    nights = [n for n in db.nights() if n["day"] > first]
    if not nights or nights[-1]["day"] != today.isoformat():
        return []
    logged = db.daily_totals_range(first, today.isoformat(), include_partial=True)
    partial = db.partial_days()
    return buffs.active(
        today.isoformat(), nights, battery, db.timed_entries(first, today.isoformat()),
        db.all_workouts(),
        {r["day"]: (r["alcohol_g"] or 0.0) / STANDARD_GLASS_G for r in logged},
        {r["day"]: r for r in logged if r["day"] not in partial},
        garmin_sync.count_from(db))


def _effects(found: list[buffs.Effect]) -> None:
    """The buffs and debuffs under the stamina bar: a small label each, with
    an arrow only when his own days show which way it goes. A tap opens what
    it does to him, one at a time."""
    if not found:
        return
    open_now: dict = {"key": None}
    heads: dict[str, ui.element] = {}

    def show(effect: buffs.Effect) -> None:
        open_now["key"] = None if open_now["key"] == effect.key else effect.key
        for key, head in heads.items():
            head.props(f'aria-expanded={"true" if key == open_now["key"] else "false"}')
        detail.clear()
        detail.set_visibility(open_now["key"] is not None)
        if open_now["key"] is None:
            return
        with detail:
            ui.label(effect.label).classes("text-sm").style("font-weight:600")
            ui.label(effect.now).classes("ph-muted text-xs").style("margin-bottom:8px")
            if effect.compared:
                compared_rows(effect.compared, effect.after, effect.against,
                              "effect-compared", of="day")
            else:
                _note("Nothing to compare it with yet.")

    with ui.row().classes("w-full").style("gap:0 8px;margin-top:-8px").mark("effects"):
        for effect in found:
            way = effect.direction
            color = theme.GOOD if way > 0 else theme.WARN if way < 0 else theme.MUTED
            said = " (a buff)" if way > 0 else " (a debuff)" if way < 0 else ""
            with ui.element("button").classes("ph-effect").props(
                    f'type=button aria-expanded=false aria-label="{effect.label}{said}"'
                    ).mark(f"effect-{effect.key}") as head, \
                    ui.element("span").style(f"color:{color}"):
                ui.icon(EFFECT_ICONS[effect.key]).style("font-size:14px")
                ui.label(effect.label)
                if way:
                    ui.icon("arrow_upward" if way > 0 else "arrow_downward").style(
                        "font-size:13px")
            heads[effect.key] = head
            head.on("click", lambda e=effect: show(e))
    detail = ui.element("div").classes("w-full").style("padding:4px 0 10px").mark(
        "effect-detail")
    detail.set_visibility(False)


def _stamina_detail(db: NutritionDB, battery: list[dict], row: dict | None,
                    today: date) -> None:
    if row is None:
        _note("Nothing from the watch yet today.")
    else:
        start = stamina.start_level(row)
        if start is not None:
            _row("At midnight", "", str(start), start / stamina.FULL, theme.BLUE)
        for part in stamina.parts(row, db.garmin_workouts(today.isoformat()), workout_name):
            _row(part.label, workout_duration(part.seconds),
                 f'{"+" if part.points > 0 else "−" if part.points < 0 else ""}'
                 f"{abs(part.points)}", abs(part.points) / stamina.FULL,
                 theme.BLUE if part.points > 0 else theme.ACCENT)
        _note("Garmin's Body Battery, as of the watch's last sync. Garmin works it out from "
              "heart rate, stress, sleep and activity.")
    ui.label("Last 7 days").classes("text-sm").style("font-weight:600")
    ui.label("Light: the day's highest. Solid: where it ended, or is now.").classes(
        "ph-muted text-xs")
    _week(stamina.week(battery, today), stamina.FULL, theme.BLUE, str, "stamina-week")
    _link("Open Sleep", "/sleep")
