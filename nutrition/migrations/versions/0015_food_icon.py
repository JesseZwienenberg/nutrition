"""``foods.icon``: an emoji for a food's tile when it has no photo. Empty
for every existing food, which keeps showing its initial.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("foods") as batch:
        batch.add_column(sa.Column("icon", sa.Text(), server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("foods") as batch:
        batch.drop_column("icon")
