"""``experiments.design`` and ``experiments.seed``: an experiment where the
app says per day whether it is a day with the change (a coin flip, from the
seed) and compares those days with each other, next to the kind that is
compared with the days before it. Two new columns; every experiment that
exists stays "before_after" and nothing about it changes.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("experiments") as batch:
        batch.add_column(sa.Column("design", sa.Text(), server_default="before_after"))
        batch.add_column(sa.Column("seed", sa.Integer()))


def downgrade() -> None:
    with op.batch_alter_table("experiments") as batch:
        batch.drop_column("seed")
        batch.drop_column("design")
