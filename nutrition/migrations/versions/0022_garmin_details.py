"""More of what the watch recorded, in columns of their own: a workout's
maximum heart rate, distance, speed, training load and effect, seconds per
heart rate zone and a swim's SWOLF, strokes and fastest 100 m; a night's start
and end, Garmin's sleep score, average heart rate and times awake.

All of it was already in each row's ``raw`` (the record as Garmin sent it).
The new columns are filled from there for the rows that exist; nothing that
was stored changes, and ``raw`` stays as it is. A record without a field, or
with something that is not a number, leaves that column empty.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-24
"""
import json
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

# Frozen here (a migration never follows later changes to garmin.py): the
# column and the field of Garmin's record it is read from.
WORKOUT = {
    "max_hr": "maxHR", "distance_m": "distance", "avg_speed_mps": "averageSpeed",
    "moving_s": "movingDuration", "elapsed_s": "elapsedDuration",
    "bmr_kcal": "bmrCalories", "training_load": "activityTrainingLoad",
    "aerobic_te": "aerobicTrainingEffect", "anaerobic_te": "anaerobicTrainingEffect",
    "zone1_s": "hrTimeInZone_1", "zone2_s": "hrTimeInZone_2",
    "zone3_s": "hrTimeInZone_3", "zone4_s": "hrTimeInZone_4",
    "zone5_s": "hrTimeInZone_5", "swolf": "averageSwolf", "strokes": "strokes",
    "fastest_100_s": "fastestSplit_100",
}
SLEEP = {"start_local": sa.Text(), "end_local": sa.Text(), "score": sa.Integer(),
         "avg_hr": sa.Float(), "awake_count": sa.Integer()}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _whole(value):
    number = _number(value)
    return None if number is None else int(round(number))


def _moment(value):
    number = _number(value)
    if number is None or number <= 0:
        return None
    try:
        moment = datetime.fromtimestamp(number / 1000, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _record(raw) -> dict:
    try:
        record = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def _sleep(record: dict) -> dict:
    scores = record.get("sleepScores")
    overall = scores.get("overall") if isinstance(scores, dict) else None
    return {"start_local": _moment(record.get("sleepStartTimestampLocal")),
            "end_local": _moment(record.get("sleepEndTimestampLocal")),
            "score": _whole(overall.get("value")) if isinstance(overall, dict) else None,
            "avg_hr": _number(record.get("avgHeartRate")),
            "awake_count": _whole(record.get("awakeCount"))}


def upgrade() -> None:
    with op.batch_alter_table("garmin_workouts") as batch:
        for column in WORKOUT:
            batch.add_column(sa.Column(column, sa.Float()))
    with op.batch_alter_table("garmin_sleep") as batch:
        for column, kind in SLEEP.items():
            batch.add_column(sa.Column(column, kind))

    conn = op.get_bind()
    workouts = [{"id": row["activity_id"],
                 **{c: _number(_record(row["raw"]).get(f)) for c, f in WORKOUT.items()}}
                for row in conn.execute(sa.text(
                    "SELECT activity_id, raw FROM garmin_workouts")).mappings()]
    if workouts:
        conn.execute(sa.text(
            "UPDATE garmin_workouts SET "
            + ", ".join(f"{c} = :{c}" for c in WORKOUT) + " WHERE activity_id = :id"),
            workouts)
    nights = [{"id": row["day"], **_sleep(_record(row["raw"]))}
              for row in conn.execute(sa.text(
                  "SELECT day, raw FROM garmin_sleep")).mappings()]
    if nights:
        conn.execute(sa.text(
            "UPDATE garmin_sleep SET "
            + ", ".join(f"{c} = :{c}" for c in SLEEP) + " WHERE day = :id"), nights)


def downgrade() -> None:
    with op.batch_alter_table("garmin_sleep") as batch:
        for column in reversed(list(SLEEP)):
            batch.drop_column(column)
    with op.batch_alter_table("garmin_workouts") as batch:
        for column in reversed(list(WORKOUT)):
            batch.drop_column(column)
