"""``log_entries.photo``: a photo of his own for this one entry, instead of
the food's picture (he logs something from his library and sends a photo of
it). A new column with an empty default: every entry that exists keeps
showing its food's picture, and nothing changes.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-31
"""
import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("log_entries") as batch:
        batch.add_column(sa.Column("photo", sa.Text(), server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("log_entries") as batch:
        batch.drop_column("photo")
