"""Reps from RepCounter, Jesse's own app on the watch. Pure.

RepCounter writes three fields of its own into the activity file: the pace of
the moment with every record ("rep_pace", reps a minute, 0 while resting), and
for the whole session "total_reps" and "average_rep_pace". Garmin's summary of
a workout does not show them, so they are read from the file (``fit``).
"""
from __future__ import annotations

from dataclasses import dataclass

from . import fit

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
