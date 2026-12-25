"""``meal_components.label``: the name Jesse gives an ingredient that has
choices ("Brood", "Beleg"), shown above them on the meal's page. A new column
with an empty default: no ingredient has a name until he types one, and
nothing that exists changes.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("meal_components") as batch:
        batch.add_column(sa.Column("label", sa.Text(), server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("meal_components") as batch:
        batch.drop_column("label")
