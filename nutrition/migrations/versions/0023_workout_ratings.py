"""``workout_ratings``: how a workout went, 1 to 5, from the one tap the app
asks for after a sync (workoutrating.py); NULL for one he skipped. A new
table: nothing that exists changes.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workout_ratings",
        sa.Column("activity_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("rating", sa.Integer()),
        sa.Column("rated_at", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("workout_ratings")
