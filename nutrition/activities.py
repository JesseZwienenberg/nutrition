"""The Activities page's sums: per sport how often, how long, how hard and
what it burned; the sports side by side; and the sessions that stand out.
Pure: no database, no UI.

``workouts`` everywhere: whole workouts as ``db.all_workouts`` gives them (a
part of a session is inside it), each with its details and ``rating``.
Every sport counts from its own first session (``first_days``), and all of them
together from the first workout of any sport (``first_day``): before it "not
recorded" is not "not done", and those days would make every "a week" too low
(Jesse, 29 December; there was a day in Settings for this before).

RepCounter is no workout (``counts``): it has its own numbers, and whoever adds
up workouts takes ``counted`` first.

Honest about small numbers: an average of one session is that session, and
the page says of how many it is. Nothing is said per week before
``MIN_DAYS_FOR_A_WEEK`` days.
"""
from __future__ import annotations

import statistics
from datetime import date, timedelta

from . import reps

MIN_DAYS_FOR_A_WEEK = 7       # "1.5 a week" only over at least this many days
SETTLED_DAYS = 28             # under this many the page says it can still change a lot
TOP = 3                       # sessions per list of records
MIN_BEFORE_RECORD = 3         # earlier sessions of a sport a record has to beat
HIGH_ZONES = ("zone4_s", "zone5_s")


REPCOUNTER = "repcounter"      # his own app on the watch: a sport of its own here


def sport_of(workout: dict) -> str:
    """What a workout is grouped under: Garmin's type, "other" without one.
    Garmin calls a RepCounter workout "other"; here it is a sport of its own.
    (Settings and ``nightafter`` go by Garmin's type.)"""
    if workout.get("name") == reps.ACTIVITY:
        return REPCOUNTER
    return workout.get("type_key") or "other"


# Garmin's types that Jesse calls something else.
SPORT_NAMES = {"paddelball": "padel", REPCOUNTER: reps.ACTIVITY}


def sport_name(type_key: str) -> str:
    """A type in words, as the pages, the chat and the AI cards say it:
    "strength_training" -> "strength training", "paddelball" -> "padel"."""
    return SPORT_NAMES.get(type_key.lower(), type_key.replace("_", " ").strip())


def counts(workout: dict) -> bool:
    """Whether it is a workout: everything the watch recorded except RepCounter,
    which only counts reps (Jesse, 30 December)."""
    return sport_of(workout) != REPCOUNTER


def counted(rows: list[dict]) -> list[dict]:
    """The rows that are workouts (``counts``): for how many, how long, how often."""
    return [w for w in rows if counts(w)]


def in_range(workouts: list[dict], start: str) -> list[dict]:
    """The workouts that started on ``start`` or later ("" for all)."""
    return [w for w in workouts if w["day"] >= start]


def first_day(workouts: list[dict]) -> str:
    """The day of the first workout of any sport (``counts``); "" without one."""
    return min((w["day"] for w in counted(workouts)), default="")


def first_days(workouts: list[dict]) -> dict[str, str]:
    """Per sport (``sport_of``) the day of its first session. Give it every
    workout there is, not only those of a picked range."""
    out: dict[str, str] = {}
    for w in workouts:
        sport = sport_of(w)
        out[sport] = min(out.get(sport, w["day"]), w["day"])
    return out


def span_days(first: str, start: str, today: date) -> int:
    """How many days a number is over: from ``first`` (``first_day``, or the
    sport's own of ``first_days``) or the picked range's ``start``, whichever is
    later, up to today, both counted. 0 when nothing was ever recorded."""
    if not first:
        return 0
    return max(1, (today - date.fromisoformat(max(first, start))).days + 1)


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def _have(workouts: list[dict], key: str) -> list[dict]:
    return [w for w in workouts if w.get(key) is not None]


def active_kcal(workout: dict) -> float | None:
    """A workout's calories without the resting burn that is inside them
    (``bmr_kcal``): what the sport itself cost, to set sports side by side.
    None when either is not known."""
    if workout.get("kcal") is None or workout.get("bmr_kcal") is None:
        return None
    return max(0.0, workout["kcal"] - workout["bmr_kcal"])


def summary(workouts: list[dict], days: int, today: date) -> dict:
    """One sport's (or all sports') sessions as numbers:

    ``sessions``; ``per_week`` (None under ``MIN_DAYS_FOR_A_WEEK`` days);
    ``seconds`` in all and ``avg_seconds``; ``avg_hr``, weighted by each
    session's length, so it is the heart rate of an average minute;
    ``avg_kcal`` a session as the watch gives it; ``active_per_min``: calories
    a minute without the resting burn; ``avg_load`` (Garmin's training load);
    ``avg_rating`` over the ``rated`` sessions; ``last`` (ISO day) and
    ``days_since``. A number nothing is known of is None."""
    timed = [w for w in _have(workouts, "avg_hr") if w.get("duration_s")]
    minutes = sum(w["duration_s"] for w in timed)
    active = [(active_kcal(w), w["duration_s"]) for w in workouts
              if active_kcal(w) is not None and w.get("duration_s")]
    rated = [w["rating"] for w in workouts if w.get("rating") is not None]
    last = max((w["day"] for w in workouts), default=None)
    return {
        "sessions": len(workouts),
        "per_week": (len(workouts) / (days / 7)
                     if days >= MIN_DAYS_FOR_A_WEEK else None),
        "seconds": sum(w.get("duration_s") or 0.0 for w in workouts),
        "avg_seconds": _mean([w["duration_s"] for w in _have(workouts, "duration_s")]),
        "avg_hr": (sum(w["avg_hr"] * w["duration_s"] for w in timed) / minutes
                   if minutes else None),
        "avg_kcal": _mean([w["kcal"] for w in _have(workouts, "kcal")]),
        "active_per_min": (sum(k for k, _ in active) / (sum(s for _, s in active) / 60)
                           if active else None),
        "avg_load": _mean([w["training_load"] for w in _have(workouts, "training_load")]),
        "avg_rating": _mean(rated), "rated": len(rated),
        "last": last,
        "days_since": (today - date.fromisoformat(last)).days if last else None,
    }


def per_sport(workouts: list[dict], firsts: dict[str, str], start: str,
              today: date) -> list[dict]:
    """``summary`` per sport, each over the days since its own first session
    (``firsts``: ``first_days`` of every workout) or the range's ``start``, with
    its ``type_key``, ``first`` (the day of that first session), ``days`` and a
    ``name`` to fall back on; the sport he did most often first, then the most
    time."""
    groups: dict[str, list[dict]] = {}
    for workout in workouts:
        groups.setdefault(sport_of(workout), []).append(workout)
    out = []
    for key, rows in groups.items():
        days = span_days(firsts[key], start, today)
        out.append({"type_key": key, "name": rows[0].get("name"), "first": firsts[key],
                    "days": days, **summary(rows, days, today)})
    return sorted(out, key=lambda s: (-s["sessions"], -s["seconds"], s["type_key"]))


# What the sports are set side by side on: (key in a summary, label, unit).
MEASURES = [("per_week", "Times a week", "a week"), ("avg_seconds", "Duration", ""),
            ("avg_hr", "Heart rate", "bpm"), ("avg_kcal", "Calories", "kcal"),
            ("active_per_min", "Per minute", "kcal/min"), ("avg_load", "Load", "")]


def compared(sports: list[dict], key: str) -> list[dict]:
    """The sports that have the measure, highest first, each with ``share``:
    its value against the highest (0 to 1), for a bar."""
    rows = [s for s in sports if s.get(key) is not None]
    top = max((s[key] for s in rows), default=0)
    return [{**s, "value": s[key], "share": s[key] / top if top > 0 else 0.0}
            for s in sorted(rows, key=lambda s: (-s[key], s["type_key"]))]


def high_seconds(workout: dict) -> float | None:
    """Seconds in the two highest heart rate zones; None when no zone is known."""
    known = [workout[z] for z in HIGH_ZONES if workout.get(z) is not None]
    return sum(known) if known else None


def records(workouts: list[dict]) -> dict[str, list[dict]]:
    """The sessions that stand out, ``TOP`` each, best first:

    ``strongest``: how he said he felt (5 and 4 only), the latest first among
    equals; ``hardest``: Garmin's training load; ``longest``: time on the
    timer; ``highest_hr``: the highest heart rate the watch saw. A wrist can
    read a heart rate too high for a moment, so ``hardest`` is the firmer
    list of the two; ``high_zone``: the most time in zones 4 and 5.
    A list without a single session is left out."""
    def top(key, rows):
        return sorted(rows, key=lambda w: (-key(w), w["start_local"]))[:TOP]

    felt = sorted((w for w in workouts if (w.get("rating") or 0) >= 4),
                  key=lambda w: w["start_local"], reverse=True)       # latest first
    lists = {
        "strongest": sorted(felt, key=lambda w: -w["rating"])[:TOP],   # stable
        "hardest": top(lambda w: w["training_load"], _have(workouts, "training_load")),
        "longest": top(lambda w: w["duration_s"], _have(workouts, "duration_s")),
        "highest_hr": top(lambda w: w["max_hr"], _have(workouts, "max_hr")),
        "high_zone": top(high_seconds, [w for w in workouts if high_seconds(w)]),
    }
    return {name: rows for name, rows in lists.items() if rows}


# What a session can be the best of its sport in: (key, word, whether less is better).
BESTS = [("duration_s", "longest", False), ("training_load", "hardest", False),
         ("fastest_100_s", "fastest 100 m", True)]


def best_of_sport(workouts: list[dict]) -> dict[int, list[str]]:
    """The sessions that hold a record of their own sport, by ``activity_id``:
    "longest", "hardest" (Garmin's training load), and for swims "fastest 100 m".
    Only a session that beat at least ``MIN_BEFORE_RECORD`` earlier ones holds one
    (a first session is not a record), a tie stays with the earlier, and a record
    that is beaten is gone."""
    by_sport: dict[str, list[dict]] = {}
    for workout in sorted(workouts, key=lambda w: w["start_local"]):
        by_sport.setdefault(sport_of(workout), []).append(workout)
    out: dict[int, list[str]] = {}
    for rows in by_sport.values():
        for key, word, less in BESTS:
            known = [w for w in rows if w.get(key)]
            if not known:
                continue
            best = (min if less else max)(known, key=lambda w: w[key])  # the first of equals
            if known.index(best) >= MIN_BEFORE_RECORD:
                out.setdefault(best["activity_id"], []).append(word)
    return out


def splits(workouts: list[dict]) -> dict[int, float | None]:
    """Per swim with a fastest 100 m, by ``activity_id``: the seconds between it
    and the best of the swims before it, as a speedrun shows its splits: below 0
    is faster than ever, None for the first."""
    out: dict[int, float | None] = {}
    best: dict[str, float] = {}
    for w in sorted(workouts, key=lambda w: w["start_local"]):
        now = w.get("fastest_100_s")
        if "swim" not in sport_of(w) or not now:
            continue
        before = best.get(sport_of(w))
        # whole seconds, as they are shown: 1:47 next to 1:44 is 0:03
        out[w["activity_id"]] = None if before is None else round(now) - round(before)
        best[sport_of(w)] = now if before is None else min(before, now)
    return out


def split_text(gap: float) -> str:
    """ "−0:03", "+0:05" or "±0:00"."""
    return ("−" if gap < 0 else "+" if gap > 0 else "±") + clock_time(abs(gap))


def clock_time(seconds: float) -> str:
    """Seconds as "1:47" (or "1:02:05"): a pace or a split."""
    whole = int(round(seconds))
    hours, rest = divmod(whole, 3600)
    return (f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours
            else f"{rest // 60}:{rest % 60:02d}")


def extras(type_key: str, workouts: list[dict]) -> list[tuple[str, str]]:
    """What only some sports have, as (label, text): for swims the fastest
    100 m of all sessions and the average SWOLF; for runs the distance in
    all and the average pace; for RepCounter the reps in all and per session.
    Only from numbers the watch gave."""
    out: list[tuple[str, str]] = []
    key = type_key or ""
    if key == REPCOUNTER and (counts := [w["reps"] for w in workouts if w.get("reps")]):
        out.append(("Reps", f"{sum(counts):,}"))
        out.append(("Average", f"{statistics.fmean(counts):,.0f} a session"))
    if "swim" in key:
        fastest = [w["fastest_100_s"] for w in workouts if w.get("fastest_100_s")]
        swolf = [w["swolf"] for w in workouts if w.get("swolf")]
        if fastest:
            out.append(("Fastest 100 m", clock_time(min(fastest))))
        if swolf:
            out.append(("SWOLF", f"{statistics.fmean(swolf):.0f}"))
    if "running" in key:
        ran = [w for w in workouts if w.get("distance_m") and w.get("duration_s")]
        metres = sum(w["distance_m"] for w in ran)
        if metres > 0:
            out.append(("Distance", f"{metres / 1000:.1f} km"))
            out.append(("Pace", clock_time(sum(w["duration_s"] for w in ran)
                                           / (metres / 1000)) + " /km"))
    return out


def range_start(days: int | None, today: date) -> str:
    """The first day of a range of ``days`` ending today; "" for all time."""
    return "" if days is None else (today - timedelta(days=days - 1)).isoformat()
