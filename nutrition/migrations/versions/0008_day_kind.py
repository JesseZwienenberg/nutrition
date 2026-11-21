"""A label per day ("Training", "Rest", ...), next to the not-fully-logged flag.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-22
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("day_flags") as batch:
        batch.add_column(sa.Column("kind", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("day_flags") as batch:
        batch.drop_column("kind")
