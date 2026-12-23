"""``garmin_workouts.removed``: 1 for a workout Jesse took out of the app
(synced by accident). The row stays, so the next sync, which fetches the last
days again, does not bring it back. A new column with a default: nothing that
exists changes.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("garmin_workouts") as batch:
        batch.add_column(sa.Column("removed", sa.Integer(), server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("garmin_workouts") as batch:
        batch.drop_column("removed")
