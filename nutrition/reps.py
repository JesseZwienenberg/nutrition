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
