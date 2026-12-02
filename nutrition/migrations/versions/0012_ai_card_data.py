"""AI cards: ``data`` holds what a card offers besides its text (JSON), such as
the foods behind its Add buttons. NULL for the cards that offer nothing.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ai_cards") as b:
        b.add_column(sa.Column("data", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ai_cards") as b:
        b.drop_column("data")
