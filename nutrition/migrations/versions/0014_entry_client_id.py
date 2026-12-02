"""``log_entries.client_id``: the id the quick-log page gives an entry it
queued on the phone, unique, so an add that is sent twice is logged once.
NULL for every existing entry (a unique index allows any number of NULLs).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("log_entries") as batch:
        batch.add_column(sa.Column("client_id", sa.Text(), nullable=True))
    op.create_index("idx_log_client", "log_entries", ["client_id"], unique=True)


def downgrade() -> None:
    op.drop_index("idx_log_client", table_name="log_entries")
    with op.batch_alter_table("log_entries") as batch:
        batch.drop_column("client_id")
