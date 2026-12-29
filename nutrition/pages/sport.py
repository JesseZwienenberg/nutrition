"""One sport in depth (/activities/<sport>), opened from its card on Activities:
the totals, every number over all its sessions, how a number moves over time,
the totals per week, the time per heart rate zone, and every session with all
its numbers behind a tap. RepCounter, his own app on the watch, is a sport too:
its reps, pace and sets.

Two queries (the workouts, the day activities count from), and one more for
RepCounter (the pace of each session); the sums are ``sportstats.py``'s and
``reps.py``'s, and a tap asks nothing. Numbers are over the sessions that count
("Count activities from"); the list shows them all. It shows and does not judge.
"""
from __future__ import annotations

from datetime import date

from nicegui import ui

from nutrition.core import theme

from .. import activities, clock, garmin_sync, reps, sportstats, workoutrating
from .. import ui as app_ui
from ..db import NutritionDB
from ..ui import workout_duration, workout_line, workout_name
from .activities import RANGES, _nice, _section, _small

SHOWN = 20                # sessions in the list before "Show all"
_CLOCK_JS = ("(v) => { const s = Math.round(v); return Math.floor(s / 60) + ':' + "
             "String(s % 60).padStart(2, '0'); }")


def _n(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _with_unit(measure: sportstats.Measure, value: float | None) -> str:
    text = sportstats.show(measure, value)
    if value is None or not measure.unit:
        return text
    return text + ("" if measure.unit[0] in "%/" else " ") + measure.unit


def _segments(options: list[tuple[str, str]], current: str, on_pick, label: str,
              mark: str) -> None:
    """Buttons of which one is on; ``on_pick`` gets its key."""
    buttons: dict = {}

    def pick(key: str) -> None:
        for k, button in buttons.items():
            button.classes(remove="on", add="on" if k == key else "")
            button.props(f'aria-pressed={"true" if k == key else "false"}')
        on_pick(key)

    with ui.row().classes("w-full").style("gap:6px;margin-bottom:8px").props(
            f'role="group" aria-label="{label}"'):
        for key, text in options:
            on = key == current
            buttons[key] = ui.button(
                text, color=None, on_click=lambda k=key: pick(k)).props(
                f'flat no-caps dense aria-pressed={"true" if on else "false"}').classes(
                "ph-seg-btn" + (" on" if on else "")).style(
                f"min-height:44px;border:1px solid {theme.LINE}").mark(f"{mark}-{key}")


def _headline(sport: str, rows: list[dict], found: list[sportstats.Summary]) -> None:
    by_key = {s.measure.key: s for s in found}
    seconds = sum(w.get("duration_s") or 0.0 for w in rows)
    with app_ui.stat_grid():
        if "reps" in by_key:
            total = sum(w.get("reps") or 0 for w in rows)
            app_ui.stat("Reps in all", f"{total:,}")
            app_ui.stat("Reps a session", f'{by_key["reps"].average:,.0f}')
            if "rep_pace" in by_key:
                app_ui.stat("Pace while moving", f'{by_key["rep_pace"].average:.1f}',
                            "a minute")
        elif "distance" in by_key:
            app_ui.stat("Distance in all",
                        f'{sum(w.get("distance_m") or 0 for w in rows) / 1000:,.1f}', "km")
            for key in ("pace", "pace_100", "speed"):
                if key in by_key:
                    app_ui.stat("Average pace" if key != "speed" else "Average speed",
                                sportstats.show(by_key[key].measure, by_key[key].average),
                                by_key[key].measure.unit)
            app_ui.stat("Sessions", str(len(rows)))
        else:
            app_ui.stat("Sessions", str(len(rows)))
            if "duration" in by_key:
                app_ui.stat("Average session",
                            workout_duration(by_key["duration"].average))
            if "avg_hr" in by_key:
                app_ui.stat("Average heart rate", f'{by_key["avg_hr"].average:.0f}', "bpm")
        app_ui.stat("Time in all", workout_duration(seconds) or "0 min")


def _over(sport: str, rows: list[dict], since: str, today: date) -> None:
    """How many sessions the numbers are over, and which have no reps."""
    text = f"Over {_n(len(rows), 'session')}"
    if since and all(w["day"] >= since for w in rows):
        first = _nice(since, today)
        text += (f", counted from {first.lower() if first in ('Today', 'Yesterday') else first}"
                 " (Settings)")
    text += "."
    if sport == activities.REPCOUNTER:
        without = [w for w in rows if not w.get("reps")]
        waiting = sum(1 for w in without if not w.get("reps_read"))
        if without:
            text += f" {len(rows) - len(without)} of them have reps."
        if len(without) > waiting:
            text += (f" In {_n(len(without) - waiting, 'session')} the watch's file "
                     "holds none, so they only count for time, heart rate and calories.")
        if waiting:
            text += f" For {_n(waiting, 'session')} the next sync asks again."
    _small(text).style("margin-left:4px").mark("sport-over")


def _numbers(sport: str, found: list[sportstats.Summary], rows: list[dict], today: date) -> None:
    """Every measure: the latest session and the average side by side, and
    under it the two ends with their day."""
    head = "font-size:11px;text-align:right;white-space:nowrap"
    grid = ("display:grid;grid-template-columns:minmax(0,1fr) 62px 62px;"
            "column-gap:8px;align-items:baseline")
    with theme.card(pad=18, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("sport-numbers"):
            with ui.element("div").classes("w-full").style(grid + ";padding-bottom:6px"):
                ui.label("")
                ui.label("Latest").classes("ph-muted").style(head)
                ui.label("Average").classes("ph-muted").style(head)
            for s in found:
                m = s.measure
                with ui.element("div").classes("w-full").style(
                        grid + f";padding:9px 0;border-top:1px solid {theme.LINE}").mark(
                        f"number-{m.key}"):
                    with ui.row().classes("items-baseline").style("gap:0 5px;min-width:0"):
                        ui.label(m.label).classes("text-sm font-medium")
                        if m.unit:
                            _small(m.unit)
                    late = s.latest[1] if s.latest[0] is rows[-1] else None
                    ui.label(sportstats.show(m, late)).classes("ph-num text-sm").style(
                        "text-align:right;white-space:nowrap")
                    ui.label(sportstats.show(m, s.average)).classes(
                        "ph-num text-sm font-medium").style(
                        "text-align:right;white-space:nowrap")
                    if sportstats.show(m, s.low[1]) != sportstats.show(m, s.high[1]):
                        ends = " · ".join(
                            f"{word} {sportstats.show(m, value)} ({_nice(w['day'], today)})"
                            for word, (w, value) in ((m.low, s.low), (m.high, s.high)))
                        if s.sessions < len(rows) and sport != activities.REPCOUNTER:
                            ends += f" · {_n(s.sessions, 'session')}"
                        _small(ends).style("grid-column:1 / -1;margin-top:2px")


def _over_time(rows: list[dict], found: list[sportstats.Summary], state: dict) -> None:
    measures = [s.measure for s in found if s.sessions > 1]
    if not measures:
        return
    _section("Over time")
    if state["measure"] not in [m.key for m in measures]:
        state["measure"] = measures[0].key

    @ui.refreshable
    def chart() -> None:
        measure = next(m for m in measures if m.key == state["measure"])
        known = sportstats.points(measure, rows)
        scale = 60 if measure.kind == "duration" else 1        # minutes on the axis
        values = [v / scale for _, v in known]
        clocked = measure.kind == "clock"
        unit = "min" if measure.kind == "duration" else measure.unit
        digits = sportstats.DIGITS.get(measure.kind, 0)
        axis = {"fontSize": 10, "color": theme.MUTED}
        moments = [w["start_local"] for w, _ in known]
        line = sportstats.moving_average(values)
        series = [{"name": "Each session", "type": "scatter", "symbolSize": 9,
                   "itemStyle": {"color": theme.MUTED, "opacity": 0.8},
                   "data": [[at, round(v, 3)] for at, v in zip(moments, values)]}]
        if any(v is not None for v in line):
            series.append(
                {"name": f"Average of the last {sportstats.AVERAGE_OVER}", "type": "line",
                 "showSymbol": False, "lineStyle": {"width": 3, "color": theme.PRIMARY},
                 "itemStyle": {"color": theme.PRIMARY},
                 "data": [[at, round(v, 3)] for at, v in zip(moments, line)
                          if v is not None]})
        written = (_CLOCK_JS if clocked else
                   f"(v) => Number(v).toLocaleString('en', {{maximumFractionDigits: {digits}}})")
        ui.echart({
            "tooltip": {"trigger": "axis", ":valueFormatter": written},
            "legend": {"bottom": 0, "textStyle": {"color": theme.MUTED, "fontSize": 11}},
            "grid": {"left": 6, "right": 14, "top": 14, "bottom": 34, "containLabel": True},
            "xAxis": {"type": "time", "splitLine": {"show": False},
                      "axisLabel": {**axis, "hideOverlap": True,
                                    "formatter": {"day": "{d} {MMM}", "month": "{MMM}",
                                                  "hour": "", "year": "{yyyy}"}}},
            "yAxis": {"type": "value", "scale": True, "axisLabel": {**axis, ":formatter": written},
                      "splitLine": {"lineStyle": {"color": theme.LINE}}},
            "series": series,
        }).classes("w-full").style("height:clamp(220px,38vh,300px)").mark("sport-trend")
        named = measure.label + (f" ({unit})" if unit else "")
        _small(" ".join(t for t in (f"{named}.", measure.about,
                                    sportstats.change(measure, known)) if t)).mark(
            "sport-trend-note")

    def pick(key: str) -> None:
        state["measure"] = key
        chart.refresh()

    with theme.card(pad=18, cls="w-full"):
        ui.select({m.key: m.label for m in measures}, value=state["measure"],
                  label="What to show", on_change=lambda e: pick(e.value)).props(
            "outlined dense").classes("w-full").style(
            "margin-bottom:8px").mark("sport-measure")
        chart()


def _bars(names: list[str], values: list[float], digits: int) -> dict:
    axis = {"fontSize": 10, "color": theme.MUTED}
    return {
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
        "grid": {"left": 6, "right": 14, "top": 14, "bottom": 8, "containLabel": True},
        "xAxis": {"type": "category", "data": names, "axisTick": {"show": False},
                  "axisLabel": {**axis, "hideOverlap": True},
                  "axisLine": {"lineStyle": {"color": theme.LINE}}},
        "yAxis": {"type": "value", "axisLabel": axis,
                  "splitLine": {"lineStyle": {"color": theme.LINE}}},
        "series": [{"type": "bar", "barMaxWidth": 30,
                    "itemStyle": {"color": theme.PRIMARY, "borderRadius": [4, 4, 0, 0]},
                    "data": [round(v, digits) for v in values]}],
    }


def _per_week(sport: str, rows: list[dict], state: dict, today: date) -> None:
    _section("Per week")
    volumes = {v[0]: v for v in sportstats.volumes(sport, rows)}
    if state["volume"] not in volumes:
        state["volume"] = next(iter(volumes))

    @ui.refreshable
    def chart() -> None:
        key, label, unit, value = volumes[state["volume"]]
        weeks = sportstats.per_week(rows, value, today)
        names = [f"{date.fromisoformat(d).day} {date.fromisoformat(d):%b}" for d, _ in weeks]
        ui.echart(_bars(names, [v for _, v in weeks], 1 if unit == "km" else 0)).classes(
            "w-full").style("height:clamp(190px,30vh,250px)").mark("sport-weeks")
        _small(f"{label}{f' ({unit})' if unit else ''} per week, by the Monday it "
               "starts on. This week is not over.")

    def pick(key: str) -> None:
        state["volume"] = key
        chart.refresh()

    with theme.card(pad=18, cls="w-full"):
        _segments([(v[0], v[1]) for v in volumes.values()], state["volume"], pick,
                  "What to add up", "sport-volume")
        chart()


def _shape(rows: list[dict]) -> None:
    """The pace through a session: the latest against the ones before."""
    found = sportstats.shape(rows)
    if found is None:
        return
    latest, before, count = found
    _section("Pace through a session")
    axis = {"fontSize": 10, "color": theme.MUTED}
    series = [{"name": "Latest", "type": "line", "showSymbol": False,
               "lineStyle": {"width": 3, "color": theme.PRIMARY},
               "itemStyle": {"color": theme.PRIMARY}, "data": [round(v, 1) for v in latest]}]
    if before:
        series.append({"name": f"Average of {'the one' if count == 1 else f'the {count}'} "
                               "before", "type": "line", "showSymbol": False,
                       "lineStyle": {"width": 2, "color": theme.MUTED, "type": "dashed"},
                       "itemStyle": {"color": theme.MUTED},
                       "data": [round(v, 1) for v in before]})
    with theme.card(pad=18, cls="w-full"):
        ui.echart({
            "tooltip": {"trigger": "axis"},
            "legend": {"bottom": 0, "textStyle": {"color": theme.MUTED, "fontSize": 11}},
            "grid": {"left": 6, "right": 14, "top": 14, "bottom": 34, "containLabel": True},
            "xAxis": {"type": "category", "boundaryGap": False,
                      "data": [f"{100 * n // reps.PARTS}–{100 * (n + 1) // reps.PARTS}%"
                               for n in range(reps.PARTS)],
                      "axisLabel": {**axis, "hideOverlap": True}, "axisTick": {"show": False},
                      "axisLine": {"lineStyle": {"color": theme.LINE}}},
            "yAxis": {"type": "value", "scale": True, "axisLabel": axis,
                      "splitLine": {"lineStyle": {"color": theme.LINE}}},
            "series": series,
        }).classes("w-full").style("height:clamp(200px,34vh,270px)").mark("rep-shape")
        _small("Reps a minute in every tenth of the time you were moving, from the "
               "start to the end. Rests are left out.")


def _zones(rows: list[dict]) -> None:
    found = sportstats.zones(rows)
    if not found:
        return
    _section("Heart rate zones")
    with theme.card(pad=18, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("sport-zones"):
            for name, seconds, share in found:
                with ui.column().classes("w-full gap-0").style("padding:6px 0"):
                    with ui.row().classes("items-baseline w-full no-wrap gap-2"):
                        ui.label(name).classes("text-sm").style("flex:1;min-width:0")
                        ui.label(workout_duration(seconds)).classes(
                            "ph-num text-sm font-medium").style("white-space:nowrap")
                        ui.label(f"{share * 100:.0f}%").classes(
                            "ph-num ph-muted text-xs").style("width:36px;text-align:right")
                    with ui.element("div").classes("w-full").style(
                            f"height:6px;border-radius:3px;background:{theme.TRACK};"
                            "margin-top:5px"):
                        ui.element("div").style(
                            f"height:6px;border-radius:3px;background:{theme.PRIMARY};"
                            f"width:{share * 100:.1f}%")
            _small("All sessions together, by the zones set in your watch. Time below "
                   "zone 1 is not in it.").style("margin-top:8px")


def _open_session(workout: dict, pace: list, found: list[sportstats.Summary],
                  today: date) -> None:
    """All the numbers of one session next to the average, and for RepCounter
    the pace over it."""
    with ui.dialog() as dialog, theme.card(pad=18, cls="w-full"):
        with ui.row().classes("items-center w-full no-wrap"):
            ui.label(_nice(workout["day"], today)).classes("ph-display text-xl").style(
                "flex:1")
            ui.button(icon="close", color=None, on_click=dialog.close).props(
                "flat round dense")
        _small(workout_line(workout))
        if pace:
            app_ui.pace_chart(pace)
        with ui.column().classes("w-full gap-0").mark("session-numbers"):
            for s in found:
                value = s.measure.value(workout)
                if value is None:
                    continue
                with ui.row().classes("items-baseline w-full no-wrap gap-2").style(
                        f"padding:7px 0;border-top:1px solid {theme.LINE}"):
                    ui.label(s.measure.label).classes("text-sm").style("flex:1;min-width:0")
                    ui.label(_with_unit(s.measure, value)).classes(
                        "ph-num text-sm font-medium").style("white-space:nowrap")
                    _small(f"avg {sportstats.show(s.measure, s.average)}").classes(
                        "ph-num").style("width:76px;text-align:right;white-space:nowrap")
    dialog.on("hide", dialog.delete)
    dialog.open()


def _line(sport: str, workout: dict, found: list[sportstats.Summary]) -> str:
    """The sport's own numbers of a session, the first four it has."""
    own = [s.measure for s in found if s.measure not in sportstats.COMMON]
    bits = []
    for measure in own:
        value = measure.value(workout)
        if value is not None and len(bits) < 4:
            text = _with_unit(measure, value)
            bits.append(text if measure.key in ("distance", "pace", "speed", "rep_pace")
                        else f"{text} reps" if measure.key == "reps"
                        else f"{measure.label.lower() if measure.key != 'swolf' else 'SWOLF'}"
                             f" {text}")
    if sport == activities.REPCOUNTER and not workout.get("reps"):
        return ("No reps in the watch's file" if workout.get("reps_read")
                else "Reps not in yet: the next sync asks again")
    return " · ".join(bits)


def _sessions(sport: str, rows: list[dict], paces: dict[int, list],
              found: list[sportstats.Summary], since: str, state: dict, refresh,
              today: date) -> None:
    newest = list(reversed(rows))
    shown = newest if state["all"] else newest[:SHOWN]

    def more() -> None:
        state["all"] = True
        refresh()

    with theme.card(pad=18, cls="w-full"):
        with ui.column().classes("w-full gap-0").mark("sport-sessions"):
            for workout in shown:
                with ui.element("button").classes("w-full").props('type="button"').style(
                        "display:flex;align-items:center;gap:10px;text-align:left;"
                        "background:none;border:0;padding:9px 0;color:inherit;"
                        "font:inherit;cursor:pointer;min-height:44px").on(
                        "click", lambda w=workout: _open_session(
                            w, paces.get(w["activity_id"]) or [], found, today)).mark(
                        f'sport-session-{workout["activity_id"]}'):
                    with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                        ui.label(_nice(workout["day"], today)).classes("text-sm font-medium")
                        bits = [workout_line(workout)]
                        if workout["day"] < since:
                            bits.append("not counted")
                        _small(" · ".join(b for b in bits if b))
                        if line := _line(sport, workout, found):
                            _small(line)
                        if workout.get("rating") is not None:
                            _small(f'Felt: {workoutrating.words(workout["rating"])}')
                    ui.icon("chevron_right").classes("ph-muted").style("font-size:20px")
            if len(newest) > len(shown):
                ui.button(f"Show all {len(newest)}", on_click=more).props(
                    "flat no-caps").style("margin-top:6px").mark("sport-sessions-all")
    _small("Tap a session for all its numbers next to the average.").style(
        "margin-left:4px")


def render(db: NutritionDB, sport: str) -> None:
    today = clock.today()
    since = garmin_sync.count_from(db)
    every = [w for w in db.all_workouts() if activities.sport_of(w) == sport]
    paces = db.rep_paces() if every and sport == activities.REPCOUNTER else {}
    if sport == activities.REPCOUNTER:
        every = sportstats.with_reps(every, paces)
    state = {"days": None, "measure": "", "volume": "", "all": False}
    name = workout_name({"type_key": sport})

    with theme.page_shell(name, subtitle="Every number of this sport, over all your "
                          "sessions", active="activities"):
        ui.link("‹ All activities", "/activities").classes("text-sm").style(
            f"color:{theme.PRIMARY};text-decoration:none;padding:6px 4px").mark(
            "to-activities")
        if not every:
            ui.label(f"No {name} sessions from your watch.").classes("ph-muted text-sm")
            return

        def pick(days: int | None) -> None:
            state["days"] = days
            content.refresh()

        app_ui.range_picker(RANGES, state["days"], pick)

        @ui.refreshable
        def content() -> None:
            start = activities.range_start(state["days"], today)
            rows = activities.counted(every, since, start)
            found = sportstats.summaries(sport, rows)
            if not rows:
                ui.label("No sessions that count in this period.").classes(
                    "ph-muted text-sm").style("margin-top:12px")
            else:
                _headline(sport, rows, found)
                _over(sport, rows, since, today)
                _over_time(rows, found, state)
                _shape(rows)
                _per_week(sport, rows, state, today)
                _section("In numbers")
                _numbers(sport, found, rows, today)
                _zones(rows)
            _section("Every session")
            listed = [w for w in every if w["day"] >= start]
            if listed:
                _sessions(sport, listed, paces, found, since, state, content.refresh, today)
            else:
                ui.label("None in this period.").classes("ph-muted text-sm")
        content()
