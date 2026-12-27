"""Alcohol: a dedicated, out-of-the-way view of alcohol intake — grams of
pure alcohol per day/week, drinking days, and which drinks contribute.
Deliberately kept off every other page (Goals, Insights, Patterns, Trends,
Leaderboards, Compare — see nutrients.DISPLAY_NUTRIENTS) since it's not a
nutrient most days need to think about."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from nicegui import ui

from nutrition.core import theme

from .. import alcoholcurve, bloodalcohol, body as body_maths, clock, settings
from .. import db as _db
from ..db import NutritionDB
from ..nutrients import (ALCOHOL_KCAL_PER_G, BY_KEY, DRINKING_DAY_MIN_G,
                         STANDARD_GLASS_G)
from ..ui import (chart_day_label, fmt, jitter, nutrient_breakdown, nutrient_pie_chart,
                  range_picker, stat, stat_grid)

_RANGES = [(7, "7 days"), (30, "30 days"), (90, "90 days"), (365, "1 year"),
          (None, "All time")]
_DAILY_CHART_MAX_DAYS = 90  # beyond this, chart by week instead — a year of
                            # daily bars is unreadable

_ALCOHOL = BY_KEY["alcohol_g"]
_EVENINGS = 90            # how far back the night-by-night chooser goes
_CHART_MINUTES = 5        # one point per this many minutes on the curve
_GLASS = SimpleNamespace(unit="glasses")
_WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _glasses(grams: float) -> float:
    return grams / STANDARD_GLASS_G


def _range_bounds(days: int | None) -> tuple[str, str]:
    end = clock.today()
    start = date(2000, 1, 1) if days is None else end - timedelta(days=days - 1)
    return start.isoformat(), end.isoformat()


def _relative_day(day: str) -> str:
    d = date.fromisoformat(day)
    delta = (clock.today() - d).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    if delta < 7:
        return f"{delta} days ago"
    return f"{d:%d %b %Y}"


def _evening_label(day: str) -> str:
    d = date.fromisoformat(day)
    delta = (clock.today() - d).days
    if delta == 0:
        return "Tonight"
    if delta == 1:
        return "Last night"
    return f"{d:%a %d %b}"


def _blood_curve(db: NutritionDB, day: str,
                 person: bloodalcohol.Body) -> bloodalcohol.Curve:
    """The modelled blood alcohol for the night of ``day``. One query.

    The days either side come along: a night does not stop at midnight, so a
    drink at 23:30 belongs to this day's night and one at 00:30 the next
    morning does too. ``bloodalcohol.the_night`` then picks out the stretch
    of drinking this day is about."""
    before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    after = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    entries = db.entries_for_range(before, after)
    drinks, meals, untimed_g, untimed = bloodalcohol.from_entries(
        entries, day, before, after)
    now = (clock.day_hours(_db._clock())
           if day == clock.today_iso() else None)
    return bloodalcohol.curve(drinks, meals, person, now_hours=now,
                              untimed_g=untimed_g, untimed_count=untimed,
                              every_minutes=_CHART_MINUTES)


def _promille(value: float) -> str:
    return f"{value:.2f}"


def _hour_axis(curve: bloodalcohol.Curve, day: str) -> dict:
    """The axis under the night: a label every whole half hour, as often as
    the night is long (``tick_minutes``), and the date instead of
    "00:00" where it runs through midnight.

    The points are on the clock's own grid (``_sample``), so showing a
    label only where the time is a whole multiple of the step is enough.
    Every step divides a day, so that holds on both sides of midnight.
    """
    labels = [bloodalcohol.clock_label(h) for h in curve.hours]
    span = (curve.hours[-1] - curve.hours[0]) if curve.hours else 0.0
    step = bloodalcohol.tick_minutes(span)
    crossing = bloodalcohol.midnight_in(curve.hours)
    # Every point is offered as a label (``interval`` 0) and the ones that are
    # not on the step come back empty, rather than picking them with an
    # ``interval`` function: with one of those, ``showMinLabel`` and
    # ``showMaxLabel`` False ate the first and last of the labels it chose
    # (an eleven-hour night showed three of its five).
    shown = "v"
    if crossing is not None:
        # the day the night runs into (or out of, when it began the evening
        # before): the hours alone would not say which side of midnight is
        # which, and the heading names only one of the two days
        over = date.fromisoformat(day) + timedelta(days=0 if crossing == 0 else 1)
        shown = f"(v === '00:00' ? '{over:%a} {over.day}' : v)"
    return {
        "type": "category", "data": labels, "boundaryGap": False,
        "axisTick": {"show": False},
        "axisLabel": {
            "fontSize": 10, "color": theme.MUTED, "interval": 0,
            ":formatter": f"v => (+v.slice(0,2) * 60 + +v.slice(3,5)) "
                          f"% {step} ? '' : {shown}"}}


def _blood_chart(curve: bloodalcohol.Curve, day: str) -> None:
    """The night's curve with the band around it: the middle line is the
    model's best guess, the band what a slower or faster liver in a
    slightly different body would have given.
    """
    labels = [bloodalcohol.clock_label(h) for h in curve.hours]
    low = [round(v, 3) for v in curve.low]
    span = [round(h - l, 3) for h, l in zip(curve.high, curve.low)]
    band = {"type": "line", "stack": "band", "symbol": "none",
            "lineStyle": {"width": 0}, "silent": True, "tooltip": {"show": False}}
    marks: list[dict] = [{"yAxis": bloodalcohol.DRIVING_LIMIT,
              # at the start: at the end it sat on top of the "now" label
              "label": {"formatter": f"{bloodalcohol.DRIVING_LIMIT:.1f}",
                        "fontSize": 10, "color": theme.MUTED,
                        "position": "insideStartTop"},
              "lineStyle": {"color": theme.rgba(theme.MUTED, .55),
                            "type": "dashed", "width": 1}}]
    if bloodalcohol.midnight_in(curve.hours) is not None:
        # a hairline of its own: the grid lines are theme.LINE and the
        # driving limit is dashed, so midnight is neither
        marks.append({"xAxis": "00:00", "label": {"show": False},
                      "lineStyle": {"color": theme.rgba(theme.MUTED, .45),
                                    "width": 1}})
    if (curve.now_at is not None and curve.hours
            and curve.hours[0] <= curve.now_at <= curve.hours[-1]):
        closest = min(range(len(curve.hours)),
                      key=lambda i: abs(curve.hours[i] - curve.now_at))
        marks.append({"xAxis": labels[closest],
                      "label": {"formatter": "now", "fontSize": 10,
                                "color": theme.MUTED},
                      "lineStyle": {"color": theme.rgba(theme.PRIMARY, .7),
                                    "width": 1.5}})
    ui.echart({
        # The band's two series are silent, so they are not among the tooltip's
        # params at all and "{c2}" came out as those four characters on the
        # screen (Jesse, 20 December). Pick the line out by name instead.
        "tooltip": {"trigger": "axis", ":formatter":
                    "p => {const l = p.find(x => x.seriesName === 'Blood alcohol')"
                    " || p[p.length - 1]; return l.axisValue + '<br/>' + "
                    "Number(l.data).toFixed(2) + ' \u2030';}"},
        "grid": {"left": 6, "right": 14, "top": 18, "bottom": 24,
                 "containLabel": True},
        "xAxis": _hour_axis(curve, day),
        "yAxis": {"type": "value", "min": 0,
                  "axisLabel": {"fontSize": 10},
                  "splitLine": {"lineStyle": {"color": theme.LINE}}},
        "series": [
            {**band, "data": low, "areaStyle": {"opacity": 0}},
            {**band, "data": span,
             "areaStyle": {"color": theme.rgba(_ALCOHOL.color, .16)}},
            {"type": "line", "name": "Blood alcohol", "symbol": "none",
             "smooth": True, "data": [round(v, 3) for v in curve.level],
             "lineStyle": {"color": _ALCOHOL.color, "width": 2.5},
             "itemStyle": {"color": _ALCOHOL.color},
             "markLine": {"silent": True, "symbol": "none", "data": marks}},
        ],
    }).classes("w-full").style("height:260px")


def _blood_stats(curve: bloodalcohol.Curve) -> None:
    with stat_grid():
        if curve.now is not None:
            stat("Right now", _promille(curve.now), "\u2030")
        stat("Peak", _promille(curve.peak), "\u2030")
        if curve.peak_at is not None:
            stat("Peak at", bloodalcohol.clock_label(curve.peak_at), "")
        if curve.clears_at is not None:
            stat("Back to nothing", bloodalcohol.clock_label(curve.clears_at), "")
        stat("Alcohol in", fmt(curve.alcohol_g, "g"), "g")
        stat("Glasses", fmt(_glasses(curve.alcohol_g), "glass"), "glasses")


def _how_it_works(curve: bloodalcohol.Curve,
                  person: bloodalcohol.Body) -> None:
    """What the model used, so a number on the page can be checked against
    it rather than believed."""
    with ui.expansion("How this is worked out").classes("w-full").props(
            "dense"):
        lines = [
            f"Your body that day: {curve.weight_kg:.1f} kg (the weight "
            f"trend, not one morning), {person.height_cm:.0f} cm, "
            f"{person.age:.0f} years. Total body water "
            f"{bloodalcohol.total_body_water(curve.weight_kg, person.height_cm, person.age, person.sex):.1f} L "
            f"(Watson), so a distribution factor of {curve.r:.3f} L/kg and "
            f"{person.volume():.1f} L for the alcohol to spread through.",
            "Each drink waits in your stomach and is taken up the slower "
            "the more food is in there; what you logged with a time feeds "
            "that. On the way out it passes the liver, which takes its share "
            "before the rest of you sees it, so a drink with dinner gives a "
            "lower peak than the same drink on an empty stomach.",
            f"Removal is {bloodalcohol.BETA:.2f} g/L per hour once the "
            f"liver is saturated. Nobody has measured yours, and across "
            f"people it runs {bloodalcohol.BETA_LOW:.2f} to "
            f"{bloodalcohol.BETA_HIGH:.2f}: that, with the scatter in the "
            f"body-water equation, is the band around the line.",
            f"\"Back to nothing\" is where it drops under "
            f"{bloodalcohol.CLEAR_BELOW:.3f} permil. The last of it leaves "
            f"slowly and never quite reaches zero on paper, so that is the "
            f"point where there is less left than this page can show: every "
            f"number here has two decimals, and that reads 0.00.",
            "A promille here is a gram of alcohol per litre of blood, the "
            "way Dutch law measures it. Read as grams per kilogram of "
            f"blood the peak would be "
            f"{bloodalcohol.per_mille_by_mass(curve.peak):.2f} instead.",
        ]
        for line in lines:
            ui.label(line).classes("text-sm ph-muted").style("margin-top:6px")


def _in_your_blood(db: NutritionDB) -> None:
    """The night's blood-alcohol curve, with the arrows to step back through
    the nights. Four queries at build (the nights with a time, the weigh-ins,
    his height and his date of birth) and one for each night drawn."""
    evenings = db.drinking_evenings(_EVENINGS)
    trend = body_maths.trend(db.weights())
    height, born = settings.height_cm(db), settings.birth_date(db)
    sex = settings.get(db, "sex")
    state = {"at": 0}

    def person_on(day: str) -> bloodalcohol.Body | None:
        return bloodalcohol.body_from(height, born, sex,
                                      bloodalcohol.weight_on(trend, day), day)

    ui.label("In your blood").classes("ph-display text-xl").style(
        "margin-top:22px")
    with theme.card(pad=20, cls="w-full"):
        ui.label("What the drinks you logged with a time, the food around "
                 "them and your own body add up to, in promille (a gram of "
                 "alcohol per litre of blood). An estimate from a model, not "
                 "a breathalyser: for looking back at a night, never for "
                 "deciding whether to drive.").classes("text-sm ph-muted")
        if height is None or not born:
            with ui.column().classes("w-full gap-1").style("margin-top:14px"):
                ui.label("It needs your height and date of birth (and a "
                         "weigh-in) to work out how much water your body "
                         "holds.").classes("text-sm")
                ui.link("Fill them in under Settings", "/settings/body").classes(
                    "text-sm").mark("blood-settings-link")
            return
        if not evenings:
            ui.label("No drink logged with a time yet. What you log on the "
                     "day itself keeps its time; a drink added to an "
                     "earlier day has none, and the app never invents "
                     "one.").classes("text-sm").style("margin-top:14px")
            return

        holder = ui.column().classes("w-full gap-0").style("margin-top:10px")

        def draw() -> None:
            holder.clear()
            day = evenings[state["at"]]
            person = person_on(day)
            with holder:
                with ui.row().classes("items-center w-full no-wrap").style(
                        "gap:8px"):
                    ui.button(icon="chevron_left", color=None,
                              on_click=lambda: step(1)).props(
                        'flat dense aria-label="An earlier night"').set_enabled(
                        state["at"] < len(evenings) - 1)
                    ui.label(_evening_label(day)).classes(
                        "font-semibold").mark("blood-day")
                    ui.button(icon="chevron_right", color=None,
                              on_click=lambda: step(-1)).props(
                        'flat dense aria-label="A later night"').set_enabled(
                        state["at"] > 0)
                if person is None:
                    ui.label("No weigh-in to go with that night yet.").classes(
                        "text-sm ph-muted").mark("blood-no-weight")
                    return
                curve = _blood_curve(db, day, person)
                if not curve.any_drinks:
                    ui.label("Nothing with a time to go on for that "
                             "night.").classes("text-sm ph-muted")
                    return
                _blood_chart(curve, day)
                _blood_stats(curve)
                if curve.untimed_count:
                    ui.label(
                        f'{curve.untimed_count} drink'
                        f'{"" if curve.untimed_count == 1 else "s"} that day '
                        f'({fmt(_glasses(curve.untimed_g), "glass")} glasses) '
                        "had no time on them, so they are not on this "
                        "curve.").classes("text-sm ph-muted").style(
                        "margin-top:10px").mark("blood-untimed")
                _how_it_works(curve, person)

        def step(by: int) -> None:
            state["at"] = min(max(state["at"] + by, 0), len(evenings) - 1)
            draw()

        draw()


def _night_after(db: NutritionDB) -> None:
    """The watch's nights against the glasses of the evening before, over
    every night it has (not the range above: a week says nothing here).
    Nothing without a watch; one query then, two with one."""
    watch = db.watch_nights()
    if not watch:
        return
    rows = db.daily_totals_range("2000-01-01", clock.today().isoformat())
    found = alcoholcurve.curves(
        {r["day"]: _glasses(r["alcohol_g"] or 0) for r in rows}, watch)
    if not found:
        return
    ui.label("The night after").classes("ph-display text-xl").style(
        "margin-top:22px")
    with theme.card(pad=20, cls="w-full"):
        ui.label("Your watch's night against the glasses of the evening before, "
                 "over every night it has. A link in your own nights, not proof: "
                 "a drinking night is often a late night too.").classes(
            "text-sm ph-muted")
        for curve in found:
            with ui.column().classes("w-full gap-1").style("margin-top:16px"):
                ui.label(curve.label).classes("font-semibold")
                ui.label(alcoholcurve.verdict(curve)).classes("text-sm")
                with ui.row().classes("w-full").style("gap:6px 22px;margin-top:4px"):
                    for group in curve.groups:
                        if not group.nights:
                            continue
                        with ui.column().classes("gap-0"):
                            with ui.row().classes("items-baseline no-wrap").style("gap:4px"):
                                ui.label(f"{group.mean:.0f}").classes("ph-num text-lg")
                                ui.label(curve.unit).classes("text-xs ph-muted")
                            what = ("No drink" if group.label == "None"
                                    else f"{group.label} glasses")
                            ui.label(f"{what} · {group.nights}×").classes(
                                "text-xs ph-muted")


def render(db: NutritionDB) -> None:
    state = {"days": 30, "start": "", "end": ""}

    with theme.page_shell("Alcohol", subtitle="Grams, glasses & drinking "
                          "days over time", active="alcohol"):
        range_row = ui.row().classes("w-full")
        stats_holder = stat_grid().style("margin-top:18px")

        _in_your_blood(db)

        ui.label("Over time").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            chart_holder = ui.column().classes("w-full")

        ui.label("By day of week").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=16, cls="w-full"):
            weekday_holder = ui.column().classes("w-full")

        ui.label("Distribution").classes("ph-display text-xl").style(
            "margin-top:22px")
        with theme.card(pad=20, cls="w-full"):
            dist_holder = ui.column().classes("w-full")

        ui.label("Where it comes from").classes(
            "ph-display text-xl").style("margin-top:22px")
        with theme.card(pad=20, cls="w-full"):
            pie_holder = ui.column().classes("items-center w-full")

        _night_after(db)

        def draw_stats() -> None:
            stats_holder.clear()
            rows = db.daily_totals_range(state["start"], state["end"])
            # A day only counts as "drinking" past DRINKING_DAY_MIN_G (e.g.
            # a single alcohol-free beer doesn't) — but total_g still sums
            # every row, so that small amount still counts toward the
            # totals/averages below, it just doesn't count the day itself.
            total_g = sum(r["alcohol_g"] or 0 for r in rows)
            drinking_days = [r for r in rows
                             if (r["alcohol_g"] or 0) >= DRINKING_DAY_MIN_G]
            drinking_g = sum(r["alcohol_g"] or 0 for r in drinking_days)
            summary = db.log_summary(state["start"], state["end"])
            avg_drinking = drinking_g / len(drinking_days) if drinking_days else 0
            avg_per_day = total_g / summary["days"] if summary["days"] else 0
            streaks = db.alcohol_streaks(state["start"], state["end"])
            days = lambda n: "day" if n == 1 else "days"
            with stats_holder:
                stat("Total alcohol", fmt(_glasses(total_g), "glass"), "glasses")
                stat("Drinking days", str(len(drinking_days)),
                     f'of {summary["days"]}')
                stat("Avg per drinking day", fmt(_glasses(avg_drinking), "glass"),
                     "glasses")
                stat("Avg per day", fmt(_glasses(avg_per_day), "glass"), "glasses")
                stat("Alcohol-free now", str(streaks["current"]),
                     days(streaks["current"]))
                stat("Longest alcohol-free", str(streaks["best"]),
                     days(streaks["best"]))
                stat("From alcohol", fmt(total_g * ALCOHOL_KCAL_PER_G, "kcal"), "kcal")

        def draw_chart() -> None:
            chart_holder.clear()
            rows = db.daily_totals_range(state["start"], state["end"])
            with chart_holder:
                if not any((r["alcohol_g"] or 0) > 0 for r in rows):
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:50px 0"):
                        ui.icon("wine_bar").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("Nothing logged with alcohol in this "
                                 "range yet").classes("ph-muted text-sm")
                    return
                if state["days"] is not None and state["days"] <= _DAILY_CHART_MAX_DAYS:
                    ui.label("Glasses per day").classes("text-xs ph-muted").style(
                        "margin-bottom:4px")
                    labels = [chart_day_label(r["day"]) for r in rows]
                    values = [round(_glasses(r["alcohol_g"] or 0), 1) for r in rows]
                else:
                    ui.label("Glasses per week").classes(
                        "text-xs ph-muted").style("margin-bottom:4px")
                    weekly: dict[str, float] = {}
                    for r in rows:
                        y, w, _ = date.fromisoformat(r["day"]).isocalendar()
                        weekly[f"{y}-W{w:02d}"] = (weekly.get(f"{y}-W{w:02d}", 0)
                                                   + (r["alcohol_g"] or 0))
                    labels = list(weekly.keys())
                    values = [round(_glasses(v), 1) for v in weekly.values()]
                ui.echart({
                    "tooltip": {"trigger": "axis",
                               "formatter": "{b}<br/>{c} glasses"},
                    "grid": {"left": 6, "right": 10, "top": 16, "bottom": 24,
                            "containLabel": True},
                    "xAxis": {"type": "category", "data": labels,
                             "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                             "axisTick": {"show": False}},
                    "yAxis": {"type": "value", "axisLabel": {"fontSize": 10}},
                    "color": [_ALCOHOL.color],
                    "series": [{"type": "bar", "data": values,
                               "itemStyle": {"borderRadius": [3, 3, 0, 0]}}],
                }).classes("w-full").style("height:280px")

        def draw_weekday() -> None:
            weekday_holder.clear()
            rows = db.daily_totals_range(state["start"], state["end"])
            buckets: list[list[float]] = [[] for _ in range(7)]
            for r in rows:
                buckets[date.fromisoformat(r["day"]).weekday()].append(
                    r["alcohol_g"] or 0)
            averages = [round(_glasses(sum(b) / len(b)), 2) if b else 0
                       for b in buckets]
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
                ui.label("Avg glasses per logged day, by weekday").classes(
                    "text-xs ph-muted").style("margin-bottom:4px")
                ui.echart({
                    "tooltip": {"trigger": "axis",
                               "formatter": "{b}<br/>{c} glasses"},
                    "grid": {"left": 6, "right": 10, "top": 16, "bottom": 24,
                            "containLabel": True},
                    "xAxis": {"type": "category", "data": _WEEKDAY_LABELS,
                             "axisLabel": {"fontSize": 11, "color": theme.MUTED},
                             "axisTick": {"show": False}},
                    "yAxis": {"type": "value", "axisLabel": {"fontSize": 10}},
                    "color": [_ALCOHOL.color],
                    "series": [{"type": "bar", "data": averages,
                               "barMaxWidth": 40,
                               "itemStyle": {"borderRadius": [4, 4, 0, 0]}}],
                }).classes("w-full").style("height:240px")

        def draw_distribution() -> None:
            dist_holder.clear()
            rows = db.daily_totals_range(state["start"], state["end"])
            with dist_holder:
                if not rows:
                    with ui.column().classes(
                            "items-center w-full gap-2").style(
                            "padding:60px 0"):
                        ui.icon("scatter_plot").classes("text-5xl").style(
                            f"color:{theme.LINE}")
                        ui.label("No data logged in this range yet").classes(
                            "ph-muted text-sm")
                    return
                points = [{"name": f'{_relative_day(r["day"])}: '
                                   f'{fmt(_glasses(r["alcohol_g"] or 0), "glass")} '
                                   "glasses",
                          "value": [round(_glasses(r["alcohol_g"] or 0), 2),
                                    jitter(r["day"])]}
                         for r in rows]
                values = [p["value"][0] for p in points]
                mean_v = sum(values) / len(values)
                ui.echart({
                    "tooltip": {"trigger": "item", "formatter": "{b}"},
                    "grid": {"left": 12, "right": 20, "top": 20, "bottom": 30,
                            "containLabel": True},
                    "xAxis": {"type": "value", "name": "glasses", "nameGap": 4,
                             "nameTextStyle": {"fontSize": 10, "color": theme.MUTED},
                             "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                             "splitLine": {"lineStyle": {"color": theme.LINE}}},
                    "yAxis": {"type": "value", "min": -1, "max": 1, "show": False,
                             "splitLine": {"show": False}},
                    "color": [_ALCOHOL.color],
                    "series": [{
                        "type": "scatter", "symbolSize": 11, "data": points,
                        "itemStyle": {"opacity": 0.7},
                        "markLine": {"silent": True, "symbol": "none", "data": [
                            {"xAxis": round(mean_v, 2),
                             "label": {"formatter": "Avg", "fontSize": 10,
                                      "color": theme.MUTED},
                             "lineStyle": {"color": theme.MUTED, "type": "dashed",
                                          "width": 1.5}},
                        ]},
                    }],
                }).classes("w-full").style("height:180px")
                ui.label(f'Each dot is one logged day ({len(rows)} in this '
                         "range, including 0-glass days). Vertical spread "
                         "is just to avoid overlap — only left/right "
                         "position means anything.").classes(
                    "ph-muted text-xs").style(
                    "margin-top:2px;text-align:center")

        def draw_pie() -> None:
            pie_holder.clear()
            entries = db.entries_for_range(state["start"], state["end"])
            data = nutrient_breakdown(entries, "alcohol_g")
            for d in data:
                d["value"] = _glasses(d["value"])
            with pie_holder:
                nutrient_pie_chart(data, _GLASS,
                                   empty_message="Nothing logged with "
                                                "alcohol in this range")

        def draw_all() -> None:
            start, end = _range_bounds(state["days"])
            state["start"], state["end"] = start, end
            draw_stats()
            draw_chart()
            draw_weekday()
            draw_distribution()
            draw_pie()

        with range_row:
            range_picker(_RANGES, state["days"],
                         lambda d: (state.update(days=d), draw_all()))
        draw_all()
