"""Sleep: every night the watch recorded. How long and how well, when he fell
asleep and woke up and how regular that is, the stages of each night, and the
sleep score, overnight HRV and resting heart rate over time.

Three queries (``db.nights``, and for "Food and sleep" the timed entries and
the daily totals); the sums are ``sleep.py``'s and ``foodsleep.py``'s, and a
tap on a range or a measure asks nothing. It shows and does not judge: the stages and the
score are the watch's own estimates.
"""
from __future__ import annotations

from datetime import date, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import clock, foodsleep, garmin, sleep
from .. import ui as app_ui
from ..db import NutritionDB
from ..nutrients import STANDARD_GLASS_G
from ..ui import workout_duration

RANGES = [(7, "7 nights"), (30, "30 nights"), (90, "90 nights"), (None, "All")]
SHOWN = 14                # nights in the list before "Show all"
STAGE_COLOURS = {"Deep": theme.PURPLE, "Light": theme.BLUE, "REM": theme.PRIMARY,
                 "Awake": theme.CAUTION}
_CLOCK_JS = ("(v) => { const m = Math.round((((v + 12) % 24) + 24) % 24 * 60); "
             "return String(Math.floor(m / 60) % 24).padStart(2, '0') + ':' + "
             "String(m % 60).padStart(2, '0'); }")


def _night_name(day: str, today: date) -> str:
    d = date.fromisoformat(day)
    return "Last night" if d == today else f"Night to {d:%a} {d.day} {d:%b}"


def _short(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d:%a} {d.day} {d:%b}"


def _section(text: str) -> None:
    ui.label(text).classes("ph-display text-xl").style("margin-top:22px")


def _small(text: str) -> ui.label:
    return ui.label(text).classes("ph-muted text-xs")


def _headline(nights: list[dict]) -> None:
    s = sleep.summary(nights)
    with app_ui.stat_grid():
        app_ui.stat("Sleep a night", workout_duration(s["avg_sleep_s"])
                    if s["avg_sleep_s"] else "–")
        app_ui.stat("Sleep score", f'{s["avg_score"]:.0f}'
                    if s["avg_score"] is not None else "–")
        app_ui.stat("Asleep at", sleep.clock_time(s["asleep"])
                    if s["asleep"] is not None else "–")
        app_ui.stat("Awake at", sleep.clock_time(s["awake"])
                    if s["awake"] is not None else "–")
    lines = [f'Averages of {s["nights"]} night{"s" if s["nights"] != 1 else ""}.']
    if s["asleep_spread_min"] is not None:
        lines.append(f'You fall asleep {sleep.regular(s["asleep_spread_min"])}, and '
                     f'wake up {sleep.regular(s["awake_spread_min"])}.')
    elif s["nights"]:
        lines.append(f"How regular your times are shows after {sleep.MIN_FOR_SPREAD} "
                     "nights.")
    if s["shortest"] and s["nights"] > 1:
        lines.append(f'Shortest: {workout_duration(s["shortest"]["sleep_s"])} '
                     f'({_short(s["shortest"]["day"])}). Longest: '
                     f'{workout_duration(s["longest"]["sleep_s"])} '
                     f'({_short(s["longest"]["day"])}).')
    _small(" ".join(lines)).style("margin-left:4px").mark("sleep-over")


def _axis(days: list[str]) -> dict:
    return {"type": "category", "data": [_short(d) for d in days],
            "axisLabel": {"fontSize": 10, "color": theme.MUTED, "hideOverlap": True},
            "axisTick": {"show": False},
            "axisLine": {"lineStyle": {"color": theme.LINE}}}


def _each_night(nights: list[dict]) -> None:
    """Hours per night, stacked by stage; a night without stages is one bar."""
    slept = [n for n in nights if n.get("sleep_s")]
    with theme.card(pad=18, cls="w-full"):
        if not slept:
            ui.label("No night with a sleep time in this period.").classes(
                "ph-muted text-sm")
            return
        staged = lambda n: all(n.get(k) is not None for k, _ in sleep.STAGES)  # noqa: E731
        hours = lambda s: round(s / 3600, 2)                                   # noqa: E731
        series = [{"name": label, "type": "bar", "stack": "night", "barMaxWidth": 26,
                   "itemStyle": {"color": STAGE_COLOURS[label]},
                   "data": [hours(n[key]) if staged(n) else None for n in slept]}
                  for key, label in sleep.STAGES]
        if not all(staged(n) for n in slept):
            series.append({"name": "Asleep", "type": "bar", "stack": "night",
                           "barMaxWidth": 26, "itemStyle": {"color": theme.MUTED},
                           "data": [None if staged(n) else hours(n["sleep_s"])
                                    for n in slept]})
        ui.echart({
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"},
                        ":valueFormatter": "(v) => v == null ? '–' : Math.floor(v) + ' h '"
                                           " + String(Math.round((v % 1) * 60)).padStart(2, '0')"},
            "legend": {"bottom": 0, "itemWidth": 10, "itemHeight": 10,
                       "textStyle": {"color": theme.MUTED, "fontSize": 11}},
            "grid": {"left": 6, "right": 22, "top": 14, "bottom": 34, "containLabel": True},
            "xAxis": _axis([n["day"] for n in slept]),
            "yAxis": {"type": "value", "minInterval": 1,
                      "axisLabel": {"fontSize": 10, "color": theme.MUTED,
                                    "formatter": "{value} h"},
                      "splitLine": {"lineStyle": {"color": theme.LINE}}},
            "series": series,
        }).classes("w-full").style("height:clamp(220px,38vh,300px)").mark("sleep-stages")
        shares = sleep.stage_shares(slept)
        if shares:
            with ui.row().classes("w-full").style("gap:6px 18px;margin-top:10px").mark(
                    "stage-averages"):
                for label, seconds, share in shares:
                    with ui.column().classes("gap-0"):
                        with ui.row().classes("items-baseline no-wrap").style("gap:4px"):
                            ui.label(workout_duration(seconds)).classes(
                                "ph-num text-sm font-medium").style("white-space:nowrap")
                            ui.label(f"{share * 100:.0f}%").classes("ph-muted text-xs")
                        _small(label)
    _small("The stages are the watch's estimate from movement and heart rate, not a "
           "measurement of your brain. \"Awake\" is time awake between falling asleep "
           "and getting up; it is not part of the sleep time.").style("margin-left:4px")


def _when(nights: list[dict]) -> None:
    """A bar per night from falling asleep to waking up, on the clock."""
    spans = sleep.windows(nights)
    if not spans:
        return
    _section("When you slept")
    low = int(min(s for _, s, _ in spans))
    high = int(max(e for _, _, e in spans)) + 1
    with theme.card(pad=18, cls="w-full"):
        ui.echart({
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"},
                        ":formatter": "(p) => p[1].name + '<br>' + p[1].data.text"},
            "grid": {"left": 6, "right": 22, "top": 14, "bottom": 8, "containLabel": True},
            "xAxis": _axis([d for d, _, _ in spans]),
            "yAxis": {"type": "value", "min": low, "max": high, "inverse": True,
                      "interval": 2 if high - low > 8 else 1,
                      "axisLabel": {"fontSize": 10, "color": theme.MUTED,
                                    ":formatter": _CLOCK_JS},
                      "splitLine": {"lineStyle": {"color": theme.LINE}}},
            "series": [
                {"name": "until", "type": "bar", "stack": "night", "silent": True,
                 "itemStyle": {"color": "transparent"},
                 "data": [round(s, 2) for _, s, _ in spans]},
                {"name": "asleep", "type": "bar", "stack": "night", "barMaxWidth": 26,
                 "itemStyle": {"color": theme.PRIMARY, "borderRadius": 4},
                 "data": [{"value": round(e - s, 2),
                           "text": f"{sleep.clock_time(s)} – {sleep.clock_time(e)}"}
                          for _, s, e in spans]},
            ],
        }).classes("w-full").style("height:clamp(220px,38vh,300px)").mark("sleep-window")
    _small("From falling asleep to waking up, as the watch saw it. Evening at the "
           "top, morning at the bottom.").style("margin-left:4px")


def _over_time(nights: list[dict], state: dict) -> None:
    have = [m for m in sleep.MEASURES if sleep.series(nights, m[0])]
    if not have:
        return
    _section("Over time")
    if state["measure"] not in [m[0] for m in have]:
        state["measure"] = have[0][0]

    @ui.refreshable
    def chart() -> None:
        key, label, unit = next(m for m in have if m[0] == state["measure"])
        points = sleep.series(nights, key)
        average = sleep.moving_average(points)
        values = [v for _, v in points]
        ui.echart({
            "tooltip": {"trigger": "axis"},
            "legend": {"bottom": 0, "textStyle": {"color": theme.MUTED, "fontSize": 11}},
            "grid": {"left": 6, "right": 14, "top": 14, "bottom": 34, "containLabel": True},
            "xAxis": {"type": "time",
                      "axisLabel": {"fontSize": 10, "color": theme.MUTED,
                                    "hideOverlap": True},
                      "splitLine": {"show": False}},
            "yAxis": {"type": "value", "min": int((min(values) - 2) // 5 * 5),
                      "max": int(-((-(max(values) + 2)) // 5) * 5), "minInterval": 1,
                      "axisLabel": {"fontSize": 10, "color": theme.MUTED,
                                    "formatter": "{value}" + (f" {unit}" if unit else "")},
                      "splitLine": {"lineStyle": {"color": theme.LINE}}},
            "series": [
                {"name": "Each night", "type": "scatter", "symbolSize": 7,
                 "itemStyle": {"color": theme.MUTED, "opacity": 0.75},
                 "data": [[d, round(v, 1)] for d, v in points]},
                {"name": f"{sleep.AVERAGE_OVER}-night average", "type": "line",
                 "showSymbol": False,
                 "lineStyle": {"width": 3, "color": theme.PRIMARY},
                 "itemStyle": {"color": theme.PRIMARY},
                 "data": [[d, round(v, 1)] for d, v in average]},
            ],
        }).classes("w-full").style("height:clamp(220px,38vh,300px)").mark("sleep-trend")
        _small(f"{label}: {len(points)} night{'s' if len(points) != 1 else ''}. "
               + ("" if average else f"The average line starts once "
                  f"{(sleep.AVERAGE_OVER + 1) // 2} of {sleep.AVERAGE_OVER} nights in "
                  "a row have a number.")).mark("trend-note")

    def pick(key: str) -> None:
        state["measure"] = key
        for k, button in buttons.items():
            button.classes(remove="on", add="on" if k == key else "")
            button.props(f'aria-pressed={"true" if k == key else "false"}')
        chart.refresh()

    buttons: dict = {}
    with theme.card(pad=18, cls="w-full"):
        with ui.row().classes("w-full").style("gap:6px;margin-bottom:8px").props(
                'role="group" aria-label="What to show over time"'):
            for key, label, _ in have:
                on = key == state["measure"]
                buttons[key] = ui.button(
                    label, color=None, on_click=lambda k=key: pick(k)).props(
                    f'flat no-caps dense aria-pressed={"true" if on else "false"}'
                    ).classes("ph-seg-btn" + (" on" if on else "")).style(
                    f"min-height:44px;border:1px solid {theme.LINE}").mark(f"trend-{key}")
        chart()


def night_line(night: dict) -> str:
    """ "23:40 – 07:10 · score 74 · HRV 62 ms · rest 51 bpm · awake 3×"."""
    start, end = sleep.since_noon(night.get("start_local")), sleep.since_noon(
        night.get("end_local"))
    bits = [f"{sleep.clock_time(start)} – {sleep.clock_time(end)}"
            if start is not None and end is not None else "",
            f'score {night["score"]}' if night.get("score") is not None else "",
            f'HRV {night["hrv"]:.0f} ms' if night.get("hrv") is not None else "",
            f'rest {night["resting_hr"]:.0f} bpm'
            if night.get("resting_hr") is not None else "",
            f'awake {night["awake_count"]}×' if night.get("awake_count") else ""]
    return " · ".join(b for b in bits if b)


def _list(nights: list[dict], today: date, state: dict, refresh) -> None:
    newest = list(reversed(nights))
    shown = newest if state["all"] else newest[:SHOWN]

    def more() -> None:
        state["all"] = True
        refresh()

    with theme.card(pad=18, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("sleep-nights"):
            for night in shown:
                with ui.row().classes("items-center w-full no-wrap gap-3").style(
                        "padding:8px 0").mark(f'sleep-{night["day"]}'):
                    with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                        ui.label(_night_name(night["day"], today)).classes(
                            "text-sm font-medium")
                        line = night_line(night)
                        if line:
                            _small(line)
                    ui.label(workout_duration(night["sleep_s"]) if night.get("sleep_s")
                             else "–").classes("ph-num text-sm").style("white-space:nowrap")
            if len(newest) > len(shown):
                ui.button(f"Show all {len(newest)}", on_click=more).props(
                    "flat no-caps").style("margin-top:6px").mark("sleep-all")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _food_and_sleep(nights: list[dict], entries: list[dict], totals: list[dict],
                    today: date) -> None:
    """A late dinner against the night, and a short night against the next
    day's food: over every night, not the range picked above."""
    glasses = {r["day"]: (r["alcohol_g"] or 0.0) / STANDARD_GLASS_G for r in totals}
    evenings = foodsleep.evenings(nights, entries, glasses)
    after = foodsleep.days_after(nights, {r["day"]: r for r in totals}, today.isoformat())
    if not evenings and not after:
        return
    _section("Food and sleep")
    hours = f"{foodsleep.LATE_HOURS:.0f}"
    if evenings:
        found = foodsleep.late_dinners(evenings)
        notes: dict[str, list[str]] = {}
        for s_ in found["per_hour"]:           # a slope only when it is a clear one
            if s_.clear:
                notes.setdefault(s_.key, []).append(foodsleep.slope_text(
                    s_, "Per hour earlier that you stop eating"))
        for s_ in found["per_100_kcal"]:
            if s_.clear:
                notes.setdefault(s_.key, []).append(foodsleep.slope_text(
                    s_, f"Per 100 kcal in those last {hours} hours"))
        with theme.card(pad=18, cls="w-full"):
            ui.label("A late last bite").classes("text-sm font-medium")
            _small(f'{_plural(found["late"], "night")} after eating within {hours} hours '
                   f'of falling asleep, {found["early"]} after an earlier last bite. '
                   'The number is the average after a late one.').style(
                "margin:2px 0 6px")
            app_ui.compared_rows(found["compared"], "after a late last bite",
                                 "after an earlier one", "late-dinners", notes=notes)
    if after:
        found = foodsleep.short_nights(after)
        notes = {s_.key: [foodsleep.slope_text(s_, "Per hour more sleep")]
                 for s_ in found["per_hour"] if s_.clear}
        limit = workout_duration(foodsleep.SHORT_HOURS * 3600)
        with theme.card(pad=18, cls="w-full"):
            ui.label("The day after a short night").classes("text-sm font-medium")
            _small(f'{_plural(found["short"], "day")} after a night under {limit}, '
                   f'{found["longer"]} after a longer one. The number is the average '
                   'after a short night.').style("margin:2px 0 6px")
            app_ui.compared_rows(found["compared"], "after a short night",
                                 "after a longer one", "short-nights", of="day",
                                 notes=notes)
    _small("Over every night, not the period picked above. Only food logged with a "
           "time on a fully logged day counts, and nights after an evening with a "
           "drink are left out of the first card. The time of a bite is when you "
           "started eating. A link in your own days, not proof: a late dinner is "
           "often a late evening too.").style("margin-left:4px")


def render(db: NutritionDB) -> None:
    today = clock.calendar_today()
    nights = db.nights()
    state = {"days": 30, "measure": "score", "all": False}
    entries, totals = [], []
    if nights:
        first = (date.fromisoformat(nights[0]["day"]) - timedelta(days=1)).isoformat()
        entries = db.timed_entries(first, today.isoformat())
        totals = db.daily_totals_range(first, today.isoformat())

    with theme.page_shell("Sleep", subtitle="How long, how well and when, "
                          "night by night", active="sleep"):
        if not nights:
            with theme.link_card("/settings/garmin", pad=20, mark="sleep-none"):
                ui.label("No nights from your watch yet" if garmin.connected()
                         else "Garmin not connected").classes("ph-display text-lg")
                ui.label("A night shows here after the watch has synced. Settings → "
                         "Garmin shows the sync and its last error."
                         if garmin.connected() else
                         "This page shows the nights your Garmin watch records.").classes(
                    "ph-muted text-sm")
            return

        def pick(days: int | None) -> None:
            state["days"] = days
            state["all"] = False
            content.refresh()

        app_ui.range_picker(RANGES, state["days"], pick)

        @ui.refreshable
        def content() -> None:
            start = ("" if state["days"] is None else
                     (today - timedelta(days=state["days"] - 1)).isoformat())
            rows = sleep.in_range(nights, start)
            if not rows:
                ui.label("No nights in this period.").classes("ph-muted text-sm").style(
                    "margin-top:12px")
                return
            _headline(rows)
            _section("Each night")
            _each_night(rows)
            _when(rows)
            _over_time(rows, state)
            _section("Nights")
            _list(rows, today, state, content.refresh)
        content()
        _food_and_sleep(nights, entries, totals, today)
