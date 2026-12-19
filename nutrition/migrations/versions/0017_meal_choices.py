"""``meal_choices``: other foods a meal's ingredient can be when the meal is
logged ("wit brood" for "volkoren"), each with its grams for the whole recipe.
A new, empty table: nothing that exists changes.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "meal_choices",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("component_id", sa.Integer,
                  sa.ForeignKey("meal_components.id", ondelete="CASCADE"), nullable=False),
        sa.Column("food_id", sa.Integer,
                  sa.ForeignKey("foods.id", ondelete="CASCADE"), nullable=False),
        sa.Column("grams", sa.Float, nullable=False),
    )
    op.create_index("idx_meal_choices_component", "meal_choices", ["component_id"])


def downgrade() -> None:
    op.drop_index("idx_meal_choices_component", table_name="meal_choices")
    op.drop_table("meal_choices")
