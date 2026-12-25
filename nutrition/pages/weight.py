"""Weight: a five-second weigh-in, the trend, and what the trend says about
how much energy you use. The maths is in ``body.py``."""
from __future__ import annotations

import math
from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import body, clock, garmin_sync, scalejumps, trainingfood
from ..db import NutritionDB, today_iso
from ..ui import fmt, workout_name

WINDOW_DAYS = body.WINDOW_DAYS     # the estimate looks at the last six weeks
LIST_SHOWN = 10


def _nice(day: str) -> str:
    d = date.fromisoformat(day)
    delta = (clock.today() - d).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    return f"{d:%a} {d.day} {d:%b}" + (f" {d.year}" if delta > 300 else "")


def _kg(value: float) -> str:
    return f"{value:.1f}"


def _signed(value: float, digits: int = 1) -> str:
    return f"{'+' if value > 0 else '−' if value < 0 else ''}{abs(value):.{digits}f}"


def _entry(db: NutritionDB, weights: list[dict], refresh, saved: dict) -> None:
    """The weigh-in form. Right after a save (``saved["day"]``) the card says
    what was saved instead, because the form looked exactly as before and so
    as if nothing had happened; Change brings the form back with that weigh-in
    in it."""
    last = weights[-1] if weights else None
    # looked up in what was loaded, so a weigh-in removed below is not shown
    just = next((w for w in weights if w["day"] == saved.get("day")), None)
    with theme.card(pad=20, cls="w-full"):
        done = ui.column().classes("w-full gap-3").mark("weight-saved")
        form = ui.column().classes("w-full gap-0")
        done.set_visibility(just is not None)
        form.set_visibility(just is None)

        def change() -> None:
            saved["day"] = None
            done.set_visibility(False)
            form.set_visibility(True)

        if just:
            with done:
                with ui.row().classes("items-center gap-3 no-wrap"):
                    ui.icon("check_circle").classes("text-4xl").style(
                        f"color:{theme.GOOD}")
                    with ui.column().classes("gap-0"):
                        ui.label("Saved").classes("ph-display text-xl")
                        ui.label(f'{_kg(just["weight_kg"])} kg for '
                                 f'{_nice(just["day"]).lower()}').classes(
                            "ph-muted text-sm")
                ui.button("Change", icon="edit", on_click=change).props(
                    "flat no-caps color=primary").mark("weight-change")
        with form:
            _form(db, just or ({"day": today_iso(), "weight_kg": last["weight_kg"]}
                               if last else None), refresh, saved)


def _form(db: NutritionDB, start: dict | None, refresh, saved: dict) -> None:
    ui.label("Weigh in").classes("ph-display text-xl")
    ui.label("Same moment each time works best, for example after getting "
             "up.").classes("ph-muted text-sm")
    with ui.row().classes("items-end gap-3 w-full").style(
            "flex-wrap:wrap;margin-top:10px"):
        kg = ui.number("Weight", value=start["weight_kg"] if start else None,
                       step=0.1,   # no min/max: NiceGUI would quietly
                       # clamp a typo like 804 to the maximum and save it
                       format="%.1f", suffix="kg").props(
            'outlined inputmode="decimal"').style(
            "flex:1 1 130px").mark("weight-input")
        day = ui.input("Day", value=start["day"] if start else today_iso()).props(
            "outlined type=date").style("flex:1 1 150px").mark("weight-day")

        def save() -> None:
            value = kg.value
            try:
                chosen = date.fromisoformat(day.value or "").isoformat()
            except ValueError:
                ui.notify("Pick a day", type="warning")
                return
            if chosen > today_iso():
                ui.notify("That day is still to come", type="warning")
                return
            if not body.valid_weight(value):
                ui.notify(f"Enter a weight between {body.MIN_KG:.0f} and "
                          f"{body.MAX_KG:.0f} kg", type="warning")
                return
            db.set_weight(chosen, round(float(value), 2))
            ui.notify(f"Saved {_kg(float(value))} kg for {_nice(chosen).lower()}",
                      type="positive")
            saved["day"] = chosen
            refresh()

        ui.button("Save", icon="check", on_click=save, color=None).props(
            "unelevated no-caps").style(
            f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:14px;"
            "height:56px;padding:0 22px").mark("weight-save")


def _summary(weights: list[dict], trend: list[dict]) -> None:
    last, now = weights[-1], trend[-1]["trend_kg"]

    def change(days: int) -> float | None:
        cutoff = (date.fromisoformat(last["day"]) - timedelta(days=days)).isoformat()
        earlier = [t for t in trend if t["day"] <= cutoff]
        return now - earlier[-1]["trend_kg"] if earlier else None

    with ui.row().classes("w-full").style("flex-wrap:wrap;gap:6px 0"):
        for label, value in (
                (f'Last · {_nice(last["day"]).lower()}', f'{_kg(last["weight_kg"])} kg'),
                ("Trend", f"{_kg(now)} kg"),
                ("In 7 days", None if change(7) is None else f"{_signed(change(7))} kg"),
                ("In 30 days", None if change(30) is None else f"{_signed(change(30))} kg")):
            with ui.column().classes("gap-0").style("flex:1 1 120px;padding:6px 4px"):
                ui.label(value or "–").classes("ph-num text-xl font-medium")
                ui.label(label).classes("ph-muted text-xs")


def _chart(weights: list[dict], trend: list[dict]) -> None:
    values = [w["weight_kg"] for w in weights] + [t["trend_kg"] for t in trend]
    low, high = min(values), max(values)
    # whole and half kilograms, so the axis ends on a round label
    floor, ceil = math.floor(low * 2 - 0.5) / 2, math.ceil(high * 2 + 0.5) / 2
    ui.echart({
        "tooltip": {"trigger": "axis"},
        "legend": {"bottom": 0, "textStyle": {"color": theme.MUTED, "fontSize": 11}},
        "grid": {"left": 6, "right": 14, "top": 14, "bottom": 34, "containLabel": True},
        "xAxis": {"type": "time",
                  "axisLabel": {"fontSize": 10, "color": theme.MUTED,
                                "hideOverlap": True},
                  "splitLine": {"show": False}},
        "yAxis": {"type": "value", "min": floor, "max": ceil,
                  "axisLabel": {"fontSize": 10, "color": theme.MUTED,
                                "formatter": "{value} kg"},
                  "splitLine": {"lineStyle": {"color": theme.LINE}}},
        "series": [
            {"name": "Weigh-in", "type": "scatter", "symbolSize": 7,
             "itemStyle": {"color": theme.MUTED, "opacity": 0.75},
             "data": [[w["day"], round(w["weight_kg"], 2)] for w in weights]},
            {"name": "Trend", "type": "line", "showSymbol": False,
             "lineStyle": {"width": 3, "color": theme.PRIMARY},
             "itemStyle": {"color": theme.PRIMARY},
             "data": [[t["day"], round(t["trend_kg"], 2)] for t in trend]},
        ],
    }).classes("w-full").style("height:clamp(240px,42vh,340px)")


def _energy(db: NutritionDB, weights: list[dict]) -> None:
    """What the weight trend says about energy use, with its uncertainty."""
    end = today_iso()
    start = (clock.today() - timedelta(days=WINDOW_DAYS)).isoformat()
    recent = [w for w in weights if w["day"] >= start]
    # today is still being eaten, so it never counts as a full day
    yesterday = (clock.today() - timedelta(days=1)).isoformat()
    intake = {r["day"]: r["energy_kcal"] or 0
              for r in db.daily_totals_range(start, min(end, yesterday))}
    est = body.energy_estimate(recent, intake)
    goal = (db.goals().get("energy_kcal") or {}).get("ideal")
    with theme.card(pad=20, cls="w-full"):
        ui.label("Energy use").classes("ph-display text-xl")
        ui.label(f"Estimated from the last {WINDOW_DAYS // 7} weeks: what you "
                 "logged, minus what your weight says you stored or lost."
                 ).classes("ph-muted text-sm")
        if not est["ok"]:
            ui.label(f'Not enough to go on yet: {est["reason"]}.').classes(
                "text-sm").style("margin-top:12px").mark("energy-wait")
            ui.label(f"It needs {body.MIN_WEIGH_INS} weigh-ins across "
                     f"{body.MIN_SPAN_DAYS} days, on days you also logged your "
                     "food.").classes("ph-muted text-xs")
            return
        with ui.row().classes("items-baseline gap-2").style("margin-top:12px"):
            ui.label(f'{fmt(est["expenditure"], "kcal")}').classes(
                "ph-display text-4xl leading-none").mark("energy-estimate")
            ui.label("kcal a day").classes("ph-muted text-sm")
        ui.label(f'Likely between {fmt(est["low"], "kcal")} and '
                 f'{fmt(est["high"], "kcal")} (95% interval).').classes("text-sm")
        lines = [
            f'Your weight moved {_signed(est["kg_per_week"], 2)} kg a week '
            f'({_signed(est["kg_low"], 2)} to {_signed(est["kg_high"], 2)}) over '
            f'{est["span_days"]} days, from {est["weigh_ins"]} weigh-ins.',
            f'You logged {fmt(est["intake"], "kcal")} kcal a day on average '
            f'({est["intake_days"]} fully logged days).',
        ]
        if goal:
            gap = goal - est["expenditure"]
            if est["low"] <= goal <= est["high"]:
                lines.append(f"Your calorie goal of {fmt(goal, 'kcal')} kcal is "
                             "inside that range: it matches what you use.")
            else:
                lines.append(
                    f"Your calorie goal of {fmt(goal, 'kcal')} kcal is "
                    f"{fmt(abs(gap), 'kcal')} kcal {'above' if gap > 0 else 'below'} "
                    f"the estimate: eating at the goal would mean about "
                    f"{_signed(gap * 7 / body.KCAL_PER_KG, 2)} kg a week.")
        with ui.column().classes("w-full gap-1").style("margin-top:10px"):
            for line in lines:
                ui.label(line).classes("ph-muted text-sm")
        ui.label("This assumes everything you ate was logged; food you did not "
                 "log makes the number too low by exactly that amount. Water "
                 f"and salt move the scale more than fat does within a week, for "
                 f"days at a time: the interval allows for that. "
                 f"A kilogram is counted as {body.KCAL_PER_KG:,.0f} kcal."
                 ).classes("ph-muted text-xs").style("margin-top:10px")


def _watch_days(db: NutritionDB, today: str) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Training and rest days from the watch, and the sports per day; two
    empty dicts (after one query) when the watch recorded no day."""
    days = db.watch_days()
    if not days:
        return {}, {}
    since = garmin_sync.count_from(db)
    workouts = [w for w in db.all_workouts() if w["day"] >= since]
    sports: dict[str, list[str]] = {}
    for w in workouts:
        name = workout_name(w).lower()
        if name not in sports.setdefault(w["day"], []):
            sports[w["day"]].append(name)
    return trainingfood.kinds(days, workouts, since, today), sports


def _jump_now(found: dict) -> None:
    """The last weigh-in against the one before it."""
    since = _nice(found["previous_day"])
    since = since.lower() if since in ("Today", "Yesterday") else since
    with ui.row().classes("items-baseline gap-2").style("margin-top:12px"):
        ui.label(scalejumps.kg(found["change_kg"])).classes(
            "ph-display text-4xl leading-none").mark("jump-change")
        ui.label(f'since {since}, to {_kg(found["weight_kg"])} kg').classes(
            "ph-muted text-sm")
    mass = found["body_mass"]
    if mass is not None:
        ui.label(
            f'Your food and your energy use account for about '
            f'{scalejumps.kg(mass["kg"])} of that as body mass '
            f'({scalejumps.kg(mass["low"])} to {scalejumps.kg(mass["high"])}: an '
            f'estimate). The other {scalejumps.kg(found["rest_kg"])} is water and '
            'what is still in your gut.').classes("text-sm").style(
            "margin-top:6px").mark("jump-mass")
    else:
        ui.label("How much of it can be body mass shows once the days between are "
                 "fully logged and the energy estimate above has enough to go on."
                 ).classes("ph-muted text-sm").style("margin-top:6px")
    before = found["the_day_before"]
    if before is None:
        ui.label("The day before is not fully logged, so there is nothing to set "
                 "it against.").classes("ph-muted text-sm").style("margin-top:6px")
        return
    ui.label(f'{_nice(before["day"])} against your usual').classes(
        "text-sm font-medium").style("margin-top:14px")
    with ui.column().classes("w-full gap-0").mark("jump-day-before"):
        for row in before["eaten"]:
            with ui.row().classes("items-baseline w-full no-wrap gap-3").style(
                    f"padding:5px 0;border-bottom:1px solid {theme.LINE}"):
                with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                    ui.label(row["label"]).classes("text-sm")
                    if row["usual"] is not None:      # under the name: it never fits beside it
                        ui.label(f'{row["against"]} (usual '
                                 f'{fmt(row["usual"][0], row["unit"])} to '
                                 f'{fmt(row["usual"][1], row["unit"])})').classes(
                            "ph-muted text-xs" if row["against"] == "as usual"
                            else "text-xs font-medium")
                ui.label(f'{fmt(row["value"], row["unit"])} {row["unit"]}').classes(
                    "ph-num text-sm").style("white-space:nowrap")
        extra = []
        if before["glasses"]:
            extra.append(f'{before["glasses"]:.1f} glasses of alcohol')
        if before["sports"]:
            extra.append("training: " + ", ".join(before["sports"]))
        elif before["kind"] == "rest":
            extra.append("a rest day")
        if extra:
            ui.label("Also: " + "; ".join(extra) + ".").classes("ph-muted text-sm").style(
                "margin-top:6px").mark("jump-also")


def _jumps(db: NutritionDB, weights: list[dict]) -> None:
    """Scale jumps explained (scalejumps.py): the last change, and what the
    day before does to the morning after over all his weigh-ins."""
    if len(weights) < 2:
        return
    today = today_iso()
    yesterday = (clock.today() - timedelta(days=1)).isoformat()
    first = (date.fromisoformat(weights[0]["day"])
             - timedelta(days=scalejumps.USUAL_DAYS + 1)).isoformat()
    totals = {r["day"]: r for r in db.daily_totals_range(first, yesterday)}
    start = (clock.today() - timedelta(days=WINDOW_DAYS)).isoformat()
    estimate = body.energy_estimate(
        [w for w in weights if w["day"] >= start],
        {d: t["energy_kcal"] or 0 for d, t in totals.items() if d >= start})
    kinds, sports = _watch_days(db, today)
    found = scalejumps.latest(weights, totals, estimate, kinds, sports)
    rows = scalejumps.mornings(weights, totals, kinds)
    with theme.card(pad=20, cls="w-full"):
        ui.label("Scale jumps").classes("ph-display text-xl")
        ui.label("Body fat moves slowly. Most of a jump from one morning to the next "
                 "is water and what is still in your gut.").classes("ph-muted text-sm")
        if found is not None:
            _jump_now(found)
        ui.label("The morning after, over all your weigh-ins").classes(
            "text-sm font-medium").style("margin-top:16px")
        factors = scalejumps.factors(rows)
        if len(rows) < scalejumps.MIN_MORNINGS:
            ui.label(f"After {scalejumps.MIN_MORNINGS} weigh-ins that follow a fully "
                     f"logged day (now {len(rows)}), this shows what a day high in "
                     "salt, carbs or calories does to your weight the next morning."
                     ).classes("ph-muted text-sm").mark("jump-wait")
        with ui.column().classes("w-full gap-0").mark("jump-factors"):
            for f in factors:
                with ui.column().classes("w-full gap-0").style(
                        f"padding:8px 0;border-top:1px solid {theme.LINE}"):
                    ui.label(f"{f.label}: {f.high} against {f.low}").classes("text-sm")
                    ui.label(scalejumps.verdict(f)).classes(
                        "text-xs font-medium" if f.clear else "ph-muted text-xs")
        ui.label("How far each weigh-in was from your trend line, on mornings after a "
                 "fully logged day; \"more\" and \"less\" are your own top and bottom "
                 "third of days. Salt, carbs and calories go together on a big day, "
                 "so their differences overlap: don't add them up. This reads a "
                 "weigh-in as a morning one, before eating. Links in your own days, "
                 "not proof.").classes("ph-muted text-xs").style("margin-top:10px")


def _history(db: NutritionDB, weights: list[dict], refresh) -> None:
    with theme.card(pad=20, cls="w-full"):
        ui.label("Weigh-ins").classes("ph-display text-xl")

        def remove(w: dict) -> None:
            db.delete_weight(w["day"])
            ui.notify(f'Removed {_kg(w["weight_kg"])} kg of {_nice(w["day"]).lower()}')
            refresh()

        with ui.column().classes("w-full gap-0").style("margin-top:6px"):
            for w in reversed(weights[-LIST_SHOWN:]):
                with ui.row().classes("items-center w-full no-wrap").style(
                        f"border-bottom:1px solid {theme.LINE};padding:4px 0"):
                    ui.label(_nice(w["day"])).classes("text-sm grow")
                    ui.label(f'{_kg(w["weight_kg"])} kg').classes("ph-num text-sm")
                    ui.button(icon="close", on_click=lambda w=w: remove(w)).props(
                        f'flat round dense size=sm color=grey-7 '
                        f'aria-label="Remove the weigh-in of {w["day"]}"')
        if len(weights) > LIST_SHOWN:
            ui.label(f"The last {LIST_SHOWN} of {len(weights)}.").classes(
                "ph-muted text-xs").style("margin-top:6px")


def render(db: NutritionDB) -> None:
    with theme.page_shell("Weight", subtitle="Your weight, and what it says "
                          "about your energy use", active="weight"):
        saved: dict = {"day": None}   # the weigh-in just saved, until Change

        @ui.refreshable
        def content() -> None:
            weights = db.weights()
            trend = body.trend(weights)
            with ui.element("div").classes("ph-grid w-full").style(
                    "grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr));"
                    "align-items:start"):
                with ui.column().classes("w-full gap-5"):
                    _entry(db, weights, content.refresh, saved)
                    if weights:
                        _history(db, weights, content.refresh)
                with ui.column().classes("w-full gap-5"):
                    with theme.card(pad=20, cls="w-full"):
                        ui.label("Trend").classes("ph-display text-xl")
                        if not weights:
                            ui.label("No weigh-ins yet. Enter the first one and "
                                     "the chart starts here.").classes(
                                "ph-muted text-sm").style("padding:26px 0")
                        else:
                            _summary(weights, trend)
                            _chart(weights, trend)
                            ui.label("Dots are weigh-ins. The line is a running "
                                     "average over about a week, which is the "
                                     "number to watch.").classes("ph-muted text-xs")
                    _energy(db, weights)
                    _jumps(db, weights)
        content()
