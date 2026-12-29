"""Reps from RepCounter, Jesse's own app on the watch. Pure.

RepCounter writes three fields of its own into the activity file: the pace of
the moment with every record ("rep_pace", reps a minute, 0 while resting), and
for the whole session "total_reps" and "average_rep_pace". Garmin's summary of
a workout does not show them, so they are read from the file (``fit``).

The watch's average counts every rep but only the time between them, so in
short sets it reads high (sets of ten: about 11%). ``mean_pace`` is the pace
of the moment averaged over the seconds he was moving instead.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import fit

ACTIVITY = "RepCounter"             # the name it saves a workout under
LONGEST_STEP = 10                   # seconds; a longer gap between records is a pause
PACE, TOTAL, AVERAGE = "rep_pace", "total_reps", "average_rep_pace"


@dataclass
class Reps:
    total: int | None
    average: int | None                 # as the watch worked it out
    pace: list[tuple[int, int]]         # seconds since the first record, reps a minute


def of_file(file: fit.File) -> Reps | None:
    """The reps in an activity file; None when RepCounter did not write it."""
    total = average = None
    points = []
    for message in file.messages:
        if message.number == fit.SESSION:
            total = message.custom.get(TOTAL, total)
            average = message.custom.get(AVERAGE, average)
        elif message.number == fit.RECORD:
            pace, moment = message.custom.get(PACE), message.fields.get(fit.TIMESTAMP)
            if pace is not None and moment is not None:
                points.append((moment, pace))
    if total is None and average is None and not points:
        return None
    first = points[0][0] if points else 0
    return Reps(total, average, [(moment - first, pace) for moment, pace in points])


def mean_pace(pace: list[tuple[int, int]]) -> float | None:
    """Reps a minute over the time he was moving: every point counts for the
    seconds until the next, rests (pace 0) and pauses for none."""
    done = seconds = 0.0
    for n, (at, value) in enumerate(pace):
        step = pace[n + 1][0] - at if n + 1 < len(pace) else 1
        if value and 0 < step <= LONGEST_STEP:
            done += value * step
            seconds += step
    return round(done / seconds, 1) if seconds else None


def shortened(pace: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The same line with only the points where it changes, and the last one;
    a pause of the watch becomes a stretch at 0."""
    out: list[tuple[int, int]] = []
    before = None
    for at, value in pace:
        if before is not None and at - before > LONGEST_STEP and out[-1][1]:
            out.append((before + 1, 0))
        if not out or out[-1][1] != value:
            out.append((at, value))
        before = at
    if out and out[-1][0] < before:
        out.append((before, out[-1][1]))
    return out


# --- a session looked at more closely ----------------------------------------------
REST_S = 5                # seconds without reps that end a set
HALVES_FROM_S = 120       # seconds of moving before "second half" says something
PARTS = 10                # the parts a session is cut into for its shape
LONGEST_S = 6 * 3600      # a line longer than this is cut off: nobody does that


def by_second(pace: list) -> list[int]:
    """The stored line (``shortened``: only where it changes, and the last
    point) as the pace of every second, 0 while resting."""
    out: list[int] = []
    for n, (at, value) in enumerate(pace):
        until = pace[n + 1][0] if n + 1 < len(pace) else at + 1
        out.extend([value] * (min(until, LONGEST_S) - len(out)))
    return out


def _sets(seconds: list[int]) -> list[tuple[int, int]]:
    """(first second, second after the last) of every set: reps without a
    break of ``REST_S`` or more."""
    out: list[tuple[int, int]] = []
    for at, value in enumerate(seconds):
        if not value:
            continue
        if out and at - out[-1][1] < REST_S:
            out[-1] = (out[-1][0], at + 1)
        else:
            out.append((at, at + 1))
    return out


def closer(total: int | None, pace: list) -> dict:
    """What the line of one session tells besides its total and average:

    ``moving_s``, and ``moving_share`` of the time from start to end;
    ``sets``, ``longest_set_s`` and ``biggest_set``, the reps in the biggest
    one: an estimate, the total shared out by the pace over time (the watch
    does not store which rep was when); ``best_minute``, the reps in his best
    60 seconds in a row, from the pace too; ``second_half``, the pace over
    the second half of the time he moved as a % of the first half's (100:
    held); ``parts``, the pace in each tenth of the time he moved.
    What cannot be said is None."""
    seconds = by_second(pace)
    moving = [v for v in seconds if v]
    out: dict = dict.fromkeys(("moving_s", "moving_share", "sets", "longest_set_s",
                               "biggest_set", "best_minute", "second_half", "parts"))
    if not moving:
        return out
    sets = _sets(seconds)
    out.update(moving_s=len(moving), moving_share=100 * len(moving) / len(seconds),
               sets=len(sets), longest_set_s=max(b - a for a, b in sets))
    if total:
        out["biggest_set"] = total * max(sum(seconds[a:b]) for a, b in sets) / sum(moving)
    if len(seconds) >= 60:
        window = best = sum(seconds[:60])
        for at in range(60, len(seconds)):
            window += seconds[at] - seconds[at - 60]
            best = max(best, window)
        out["best_minute"] = best / 60
    if len(moving) >= HALVES_FROM_S:
        half = len(moving) // 2
        first, second = moving[:half], moving[-half:]
        out["second_half"] = 100 * sum(second) / sum(first)
        cuts = [len(moving) * n // PARTS for n in range(PARTS + 1)]
        out["parts"] = [sum(moving[a:b]) / (b - a) for a, b in zip(cuts, cuts[1:])]
    return out
