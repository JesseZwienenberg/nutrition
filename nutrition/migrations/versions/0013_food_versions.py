"""Food versions: ``foods.version_of`` marks an archived copy that holds a
food's earlier values, so the days logged before a change keep them. NULL for
every existing food.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("foods") as b:
        b.add_column(sa.Column("version_of", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("foods") as b:
        b.drop_column("version_of")
