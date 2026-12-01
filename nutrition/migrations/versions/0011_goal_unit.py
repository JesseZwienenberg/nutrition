"""Goals relative to energy: goals.unit says what the five numbers are in.

"g" (per day, the nutrient's own unit: how every goal so far is meant),
"per_1000_kcal" or "pct_energy". Existing goals get "g", so nothing changes
for them; no stored number is touched.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("goals") as b:
        b.add_column(sa.Column("unit", sa.Text(), nullable=False, server_default="g"))


def downgrade() -> None:
    with op.batch_alter_table("goals") as b:
        b.drop_column("unit")
