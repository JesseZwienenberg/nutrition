"""``meal_components.multi``: pick one or more of an ingredient's choices
when the meal is logged (0 for every existing ingredient: pick one, as
before), and ``meal_extras``: what comes along with one of its options
("boter" with "hagelslag"). A new column with a default and a new, empty
table: nothing that exists changes.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("meal_components") as batch:
        batch.add_column(sa.Column("multi", sa.Integer(), server_default="0"))
    op.create_table(
        "meal_extras",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("component_id", sa.Integer,
                  sa.ForeignKey("meal_components.id", ondelete="CASCADE"), nullable=False),
        sa.Column("option_food_id", sa.Integer,
                  sa.ForeignKey("foods.id", ondelete="CASCADE"), nullable=False),
        sa.Column("food_id", sa.Integer,
                  sa.ForeignKey("foods.id", ondelete="CASCADE"), nullable=False),
        sa.Column("grams", sa.Float, nullable=False),
    )
    op.create_index("idx_meal_extras_component", "meal_extras", ["component_id"])


def downgrade() -> None:
    op.drop_index("idx_meal_extras_component", table_name="meal_extras")
    op.drop_table("meal_extras")
    with op.batch_alter_table("meal_components") as batch:
        batch.drop_column("multi")
