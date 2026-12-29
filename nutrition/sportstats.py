"""One sport in depth, for its own page (/activities/<sport>): what can be said
of a session of that sport, each number over all sessions and over time, the
totals per week and the time per heart rate zone. Pure: no database, no UI.

``workouts``: rows of ``db.all_workouts`` of one sport (``activities.sport_of``),
oldest first; for RepCounter each with what ``with_reps`` adds.
What the watch did not give is None and left out of an average, never 0. It
shows and never judges: no number here is called good or bad.
"""
from __future__ import annotations

import statistics
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from . import reps
from .activities import REPCOUNTER, active_kcal, clock_time, high_seconds
from .alcoholcurve import real, slope

AVERAGE_OVER = 5          # sessions in the line over time
MIN_FOR_LINE = 3          # of them before the line starts
MIN_SPAN_DAYS = 14        # from first to last session before "a week" is said
WEEKS = 26                # weeks in the chart at most
ZONES = [(f"zone{n}_s", f"Zone {n}") for n in range(1, 6)]


DIGITS = {"whole": 0, "count": 1, "tenth": 1, "hundredth": 2}


@dataclass(frozen=True)
class Measure:
    """A number of a session. ``value`` takes a workout; ``kind`` is how it is
    written (``show``); ``weight`` what a session counts for in an average
    (None: every session the same); ``low`` and ``high`` name the ends."""
    key: str
    label: str
    unit: str
    value: Callable[[dict], float | None]
    kind: str = "whole"
    weight: Callable[[dict], float | None] | None = None
    low: str = "Lowest"
    high: str = "Highest"
    about: str = ""


def _of(key: str) -> Callable[[dict], float | None]:
    return lambda w: w.get(key)


def _positive(key: str) -> Callable[[dict], float | None]:
    return lambda w: w.get(key) or None


def _ratio(top: Callable, bottom: Callable) -> Callable[[dict], float | None]:
    def value(w: dict) -> float | None:
        a, b = top(w), bottom(w)
        return a / b if a and b else None
    return value


def _beats(w: dict) -> float | None:
    if not w.get("avg_hr") or not w.get("duration_s"):
        return None
    return w["avg_hr"] * w["duration_s"] / 60


def _per(key: str, unit_m: float) -> Callable[[dict], float | None]:
    """``key`` (seconds, strokes) per ``unit_m`` metres."""
    return _ratio(_of(key), lambda w: (w.get("distance_m") or 0) / unit_m)


def _high_share(w: dict) -> float | None:
    high, whole = high_seconds(w), w.get("duration_s")
    return None if high is None or not whole else 100 * high / whole


_active = _ratio(active_kcal, lambda w: (w.get("duration_s") or 0) / 60)

REPS = [
    Measure("reps", "Reps", "", _positive("reps"), low="Fewest", high="Most"),
    Measure("rep_pace", "Pace", "a minute", _positive("rep_pace"), "tenth",
            _of("moving_s"), "Slowest", "Fastest",
            "Reps a minute over the time you were moving, without the rests."),
    Measure("best_minute", "Best minute", "reps", _of("best_minute"),
            about="The most reps in 60 seconds in a row, worked out from the pace."),
    Measure("moving_s", "Time moving", "", _of("moving_s"), "clock",
            low="Shortest", high="Longest",
            about="The time you were doing reps, rests left out."),
    Measure("moving_share", "Share moving", "%", _of("moving_share"),
            about="How much of the session, from start to end, you were doing reps."),
    Measure("sets", "Sets", "", _of("sets"), "count", low="Fewest", high="Most",
            about=f"Reps without a break of {reps.REST_S} seconds or more are one set."),
    Measure("longest_set_s", "Longest set", "", _of("longest_set_s"), "clock",
            low="Shortest", high="Longest",
            about=f"The longest you went on without a break of {reps.REST_S} seconds."),
    Measure("biggest_set", "Biggest set", "reps", _of("biggest_set"),
            low="Smallest", high="Biggest",
            about="An estimate: your watch stores the total and the pace over time, "
                  "not which rep was when."),
    Measure("second_half", "Second half", "%", _of("second_half"),
            about="Your pace in the second half of the time you moved, as a share of "
                  "the first half's. 100% is the same pace, under it you slowed down."),
]
DISTANCE_KM = Measure("distance", "Distance", "km",
                      lambda w: (w.get("distance_m") or 0) / 1000 or None, "tenth",
                      low="Shortest", high="Longest")
DISTANCE_M = Measure("distance", "Distance", "m", _positive("distance_m"),
                     low="Shortest", high="Longest")
PER_BEAT = Measure("per_beat", "Metres a heartbeat", "",
                   _ratio(_of("distance_m"), _beats), "hundredth", _beats,
                   about="The distance for every beat of your heart. Heat, hills and "
                         "how hard you go move it too.")
RUN = [DISTANCE_KM,
       Measure("pace", "Pace", "/km", _per("duration_s", 1000), "clock",
               _of("distance_m"), "Fastest", "Slowest"), PER_BEAT]
SPEED = [DISTANCE_KM,
         Measure("speed", "Speed", "km/h",
                 _ratio(lambda w: (w.get("distance_m") or 0) / 1000,
                        lambda w: (w.get("duration_s") or 0) / 3600), "tenth",
                 _of("duration_s"), "Slowest", "Fastest"), PER_BEAT]
SWIM = [DISTANCE_M,
        Measure("pace_100", "Pace", "/100 m", _per("moving_s", 100), "clock",
                _of("distance_m"), "Fastest", "Slowest",
                "Over the time you were swimming, without the rests at the wall."),
        Measure("fastest_100", "Fastest 100 m", "", _positive("fastest_100_s"), "clock",
                low="Fastest", high="Slowest"),
        Measure("swolf", "SWOLF", "", _positive("swolf"),
                about="Seconds plus strokes for one length of the pool, averaged by "
                      "your watch. Only pools of the same length compare."),
        Measure("strokes_100", "Strokes", "/100 m", _per("strokes", 100), "whole",
                _of("distance_m"), "Fewest", "Most", "As your watch counts them."),
        PER_BEAT]
COMMON = [
    Measure("duration", "Duration", "", _positive("duration_s"), "duration",
            low="Shortest", high="Longest", about="On the watch's timer."),
    Measure("avg_hr", "Avg heart rate", "bpm", _of("avg_hr"), "whole",
            _of("duration_s"),
            about="The average counts a long session for more than a short one."),
    Measure("max_hr", "Max heart rate", "bpm", _of("max_hr"),
            about="A watch on the wrist can read too high for a moment."),
    Measure("high_share", "In zones 4 and 5", "%", _high_share, "whole",
            _of("duration_s"), about="The share of the session in the two highest "
                                     "heart rate zones."),
    Measure("kcal", "Calories", "kcal", _of("kcal"),
            about="The watch's estimate, with what you would have burned anyway."),
    Measure("active_per_min", "Calories a minute", "kcal", _active, "tenth",
            _of("duration_s"), about="Without the resting burn: what the sport itself "
                                     "costs, by the watch's estimate."),
    Measure("load", "Training load", "", _of("training_load"),
            about="Garmin's number for how much a session asks of your body."),
    Measure("aerobic", "Aerobic effect", "of 5", _of("aerobic_te"), "tenth",
            about="Garmin's training effect on your endurance, 0 to 5."),
    Measure("anaerobic", "Anaerobic effect", "of 5", _of("anaerobic_te"), "tenth",
            about="Garmin's training effect of the short, hard bits, 0 to 5."),
    Measure("felt", "How strong you felt", "of 5", _of("rating"), "tenth",
            about="Your own answer after a session."),
]


def of_sport(sport: str) -> list[Measure]:
    """What a session of this sport is measured on, its own numbers first."""
    if sport == REPCOUNTER:
        own = REPS
    elif "swim" in sport:
        own = SWIM
    elif any(word in sport for word in ("running", "walking", "hiking")):
        own = RUN
    elif any(word in sport for word in ("cycling", "biking", "rowing", "skating", "skiing")):
        own = SPEED
    else:
        own = []
    return own + COMMON


def with_reps(workouts: list[dict], paces: dict[int, list]) -> list[dict]:
    """The workouts with what the pace of each session tells (``reps.closer``)."""
    return [{**w, **reps.closer(w.get("reps"), paces.get(w["activity_id"]) or [])}
            for w in workouts]


def show(measure: Measure, value: float | None) -> str:
    """A value as text without its unit; "–" when not known."""
    if value is None:
        return "–"
    if measure.kind == "clock":
        return clock_time(value)
    if measure.kind == "duration":
        minutes = int(round(value / 60))
        return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d}"
    if measure.kind == "count":                    # 6 sets, on average 5.9
        return f"{value:,.0f}" if value == int(value) else f"{value:,.1f}"
    return f"{value:,.{DIGITS[measure.kind]}f}"


def points(measure: Measure, workouts: list[dict]) -> list[tuple[dict, float]]:
    """(workout, value) of the sessions that have the number."""
    found = ((w, measure.value(w)) for w in workouts)
    return [(w, float(v)) for w, v in found if v is not None]


def average(measure: Measure, known: list[tuple[dict, float]]) -> float | None:
    """The average session, or with ``weight`` the average minute or metre,
    which is what the cards on Activities show too."""
    if not known:
        return None
    if measure.weight is not None:
        weighed = [(v, measure.weight(w)) for w, v in known]
        if all(k for _, k in weighed):
            return sum(v * k for v, k in weighed) / sum(k for _, k in weighed)
    return statistics.fmean(v for _, v in known)


@dataclass
class Summary:
    measure: Measure
    sessions: int
    average: float
    low: tuple[dict, float]             # the first session at that end
    high: tuple[dict, float]


def ends(s: Summary) -> list[tuple[str, dict, float]]:
    """The highest and the lowest as (word, workout, value), in that order, but
    the fastest first where a lower number is the faster one; [] when they read
    the same."""
    m = s.measure
    if show(m, s.low[1]) == show(m, s.high[1]):
        return []
    out = [(m.high, *s.high), (m.low, *s.low)]
    return out[::-1] if m.low == "Fastest" else out


SESSION = ("duration", "kcal", "active_per_min")


def groups(sport: str, found: list[Summary]) -> list[tuple[str, list[Summary]]]:
    """The measures in groups with a title: the sport's own, the session, and
    heart and effort; an empty group is left out."""
    common = {m.key for m in COMMON}
    own = "Your reps" if sport == REPCOUNTER else "Your swim" if "swim" in sport else "On the way"
    out = [(own, [s for s in found if s.measure.key not in common]),
           ("The session", [s for s in found if s.measure.key in SESSION]),
           ("Heart and effort", [s for s in found if s.measure.key in common
                                 and s.measure.key not in SESSION])]
    return [(title, rows) for title, rows in out if rows]


def summaries(sport: str, workouts: list[dict]) -> list[Summary]:
    """Every measure at least one session has a number for (a sport without a
    single second in the high zones, or no anaerobic effect, still says 0)."""
    out = []
    for measure in of_sport(sport):
        known = points(measure, workouts)
        if known:
            out.append(Summary(measure, len(known), average(measure, known),
                               min(known, key=lambda p: p[1]),
                               max(known, key=lambda p: p[1])))
    return out


def moving_average(values: list[float]) -> list[float | None]:
    """The average of a session and the ones before it, ``AVERAGE_OVER`` at
    most; None for the first ones."""
    return [statistics.fmean(values[max(0, n + 1 - AVERAGE_OVER):n + 1])
            if n + 1 >= MIN_FOR_LINE else None for n in range(len(values))]


def change(measure: Measure, known: list[tuple[dict, float]]) -> str:
    """Whether the number goes up or down, in a sentence: only called a change
    when the 95% interval of the line through the sessions leaves zero out."""
    if len(known) < 2:
        return ""
    first = date.fromisoformat(known[0][0]["day"])
    placed = [((date.fromisoformat(w["day"]) - first).days / 7, v) for w, v in known]
    found = slope(placed) if placed[-1][0] * 7 >= MIN_SPAN_DAYS else None
    if found is None:
        return ("Too early to say whether it is changing: that takes six sessions "
                "over at least two weeks.")
    if not real(found):
        return "No clear rise or fall over these sessions."
    unit = f" {measure.unit}" if measure.unit else ""
    size, *ends = (show(measure, abs(v)) for v in found)
    sign = lambda v: "−" if v < 0 else "+"                               # noqa: E731
    return (f"{'Up' if found[0] > 0 else 'Down'} by about {size}{unit} a week "
            f"(95% interval {sign(found[1])}{ends[0]} to {sign(found[2])}{ends[1]}).")


# What is added up per week: (key, label, unit, value of a session).
def volumes(sport: str, workouts: list[dict]) -> list[tuple[str, str, str, Callable]]:
    """What can be added up per week for this sport, its own first: reps or
    distance, and always time (in minutes) and the number of sessions."""
    out = [(m.key, m.label, m.unit, m.value) for m in of_sport(sport)
           if m.key in ("reps", "distance") and points(m, workouts)]
    return out + [("time", "Time", "min", lambda w: (w.get("duration_s") or 0) / 60),
                  ("sessions", "Sessions", "", lambda w: 1)]


def per_week(workouts: list[dict], value: Callable, today: date) -> list[tuple[str, float]]:
    """(Monday, total) for every week from the first session to this one, weeks
    without a session as 0, the last ``WEEKS`` at most."""
    if not workouts:
        return []
    monday = lambda d: d - timedelta(days=d.weekday())                   # noqa: E731
    totals: dict[date, float] = {}
    for w in workouts:
        week = monday(date.fromisoformat(w["day"]))
        totals[week] = totals.get(week, 0.0) + (value(w) or 0.0)
    week, last, out = min(totals), max(monday(today), max(totals)), []
    while week <= last:
        out.append((week.isoformat(), totals.get(week, 0.0)))
        week += timedelta(days=7)
    return out[-WEEKS:]


def zones(workouts: list[dict]) -> list[tuple[str, float, float]]:
    """(name, seconds in all, share of the time in any zone) per heart rate
    zone; [] when the watch gave none."""
    seconds = [sum(w.get(key) or 0.0 for w in workouts) for key, _ in ZONES]
    whole = sum(seconds)
    return [(name, s, s / whole) for (_, name), s in zip(ZONES, seconds)] if whole else []


def shape(workouts: list[dict]) -> tuple[list[float], list[float] | None, int] | None:
    """The pace through a session: (of the latest one, the average of those
    before it or None, how many those are), each in ``reps.PARTS`` parts of
    the time he moved. None without a session long enough."""
    known = [w["parts"] for w in workouts if w.get("parts")]
    if not known:
        return None
    before = known[:-1]
    return (known[-1], [statistics.fmean(p) for p in zip(*before)] if before else None,
            len(before))
