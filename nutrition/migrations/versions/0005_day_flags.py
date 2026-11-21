"""Per-day flags: "not fully logged" days are left out of statistics.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-21
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "day_flags",
        sa.Column("day", sa.Text, primary_key=True),
        sa.Column("partial", sa.Integer, nullable=False, server_default="0"),
        sa.Column("updated_at", sa.Text, server_default=sa.text("CURRENT_TIMESTAMP")),
    )


def downgrade() -> None:
    op.drop_table("day_flags")
