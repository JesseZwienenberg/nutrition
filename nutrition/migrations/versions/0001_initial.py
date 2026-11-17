"""Initial schema: the tables the app used to create by itself.

Revision ID: 0001
Revises:
Create Date: 2026-11-17
"""
from alembic import op

from nutrition.migrations import baseline

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    for name, columns in baseline.TABLES:
        op.create_table(name, *columns(dialect))
        for index_name, cols in baseline.INDEXES.get(name, []):
            op.create_index(index_name, name, cols)
    if dialect != "sqlite":
        op.create_foreign_key(baseline.FOODS_GROUP_FK, "foods", "products",
                              ["group_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect != "sqlite":
        op.drop_constraint(baseline.FOODS_GROUP_FK, "foods", type_="foreignkey")
    for name, _columns in reversed(baseline.TABLES):
        op.drop_table(name)
