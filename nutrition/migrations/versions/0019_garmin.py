"""The watch: daily summaries, workouts, sleep and overnight HRV from Garmin.

Four new tables, nothing existing is touched. Each row keeps the record as
Garmin gave it (``raw``, JSON text) next to the few columns read from it.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-20
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def _raw() -> list[sa.Column]:
    return [sa.Column("raw", sa.Text, nullable=False),
            sa.Column("fetched_at", sa.Text, nullable=False)]


def upgrade() -> None:
    op.create_table(
        "garmin_days",
        sa.Column("day", sa.Text, primary_key=True),
        sa.Column("active_kcal", sa.Float),
        sa.Column("resting_kcal", sa.Float),
        sa.Column("steps", sa.Integer),
        sa.Column("resting_hr", sa.Integer),
        *_raw(),
    )
    op.create_table(
        "garmin_workouts",
        sa.Column("activity_id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("parent_id", sa.BigInteger),
        sa.Column("day", sa.Text, nullable=False),
        sa.Column("start_local", sa.Text, nullable=False),
        sa.Column("type_key", sa.Text),
        sa.Column("name", sa.Text),
        sa.Column("duration_s", sa.Float),
        sa.Column("kcal", sa.Float),
        sa.Column("avg_hr", sa.Float),
        *_raw(),
    )
    op.create_index("ix_garmin_workouts_day", "garmin_workouts", ["day"])
    op.create_table(
        "garmin_sleep",
        sa.Column("day", sa.Text, primary_key=True),
        sa.Column("sleep_s", sa.Integer),
        sa.Column("deep_s", sa.Integer),
        sa.Column("light_s", sa.Integer),
        sa.Column("rem_s", sa.Integer),
        sa.Column("awake_s", sa.Integer),
        *_raw(),
    )
    op.create_table(
        "garmin_hrv",
        sa.Column("day", sa.Text, primary_key=True),
        sa.Column("last_night_avg", sa.Float),
        sa.Column("status", sa.Text),
        *_raw(),
    )


def downgrade() -> None:
    op.drop_table("garmin_hrv")
    op.drop_table("garmin_sleep")
    op.drop_index("ix_garmin_workouts_day", table_name="garmin_workouts")
    op.drop_table("garmin_workouts")
    op.drop_table("garmin_days")
