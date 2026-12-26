"""Garmin's Body Battery in columns of its own: a day's latest, highest and
lowest level, what was charged and drained, and what sleep and each activity
did to it (``bb_events``, a small JSON list).

All of it was already in each row's ``raw`` (the record as Garmin sent it).
The new columns are filled from there for the days that exist; nothing that
was stored changes, and ``raw`` stays as it is. A record without a field, or
with something of another type, leaves that column empty.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-26
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

# Frozen here (a migration never follows later changes to garmin.py)
LEVELS = {"bb_latest": "latestValue", "bb_max": "maxValue", "bb_min": "minValue",
          "bb_charged": "chargedValue", "bb_drained": "drainedValue"}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _whole(value):
    number = _number(value)
    return None if number is None else int(round(number))


def _battery(raw) -> dict:
    try:
        record = json.loads(raw)
    except (TypeError, ValueError):
        record = {}
    battery = record.get("bodyBattery") if isinstance(record, dict) else None
    battery = battery if isinstance(battery, dict) else {}
    found = battery.get("activityEvents")
    events = []
    for e in found if isinstance(found, list) else []:
        if not isinstance(e, dict) or _whole(e.get("bodyBatteryImpact")) is None:
            continue
        kind, start = e.get("eventType"), e.get("eventStartTimeLocal")
        ms = _number(e.get("durationInMillis"))
        events.append({"type": kind if isinstance(kind, str) else "",
                       "impact": _whole(e["bodyBatteryImpact"]),
                       "start": start[:19].replace("T", " ") if isinstance(start, str) else None,
                       "seconds": None if ms is None else ms / 1000})
    return {**{c: _whole(battery.get(f)) for c, f in LEVELS.items()},
            "bb_events": json.dumps(events, separators=(",", ":")) if events else None}


def upgrade() -> None:
    with op.batch_alter_table("garmin_days") as batch:
        for column in LEVELS:
            batch.add_column(sa.Column(column, sa.Integer()))
        batch.add_column(sa.Column("bb_events", sa.Text()))
    conn = op.get_bind()
    days = [{"id": row["day"], **_battery(row["raw"])}
            for row in conn.execute(sa.text("SELECT day, raw FROM garmin_days")).mappings()]
    if days:
        conn.execute(sa.text(
            "UPDATE garmin_days SET "
            + ", ".join(f"{c} = :{c}" for c in (*LEVELS, "bb_events"))
            + " WHERE day = :id"), days)


def downgrade() -> None:
    with op.batch_alter_table("garmin_days") as batch:
        batch.drop_column("bb_events")
        for column in reversed(list(LEVELS)):
            batch.drop_column(column)
