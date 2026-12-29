"""``workout_reps``: what RepCounter, his own app on the watch, saved in a
workout's activity file (reps.py). A new table: nothing that exists changes;
the sync fills it.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workout_reps",
        sa.Column("activity_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("total", sa.Integer()),
        sa.Column("average", sa.Float()),
        sa.Column("watch_average", sa.Integer()),
        sa.Column("pace", sa.Text()),
        sa.Column("fetched_at", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("workout_reps")
