"""The baseline schema (revision 0001), frozen.

This is the schema the app had when Alembic was introduced. It is used by the
0001 migration and by ``nutrition/legacy.py`` (which completes databases older
than the baseline). **Never edit it**: later changes are new migrations, and
the current schema is described in ``nutrition/schema.py``.
"""
from __future__ import annotations

import sqlalchemy as sa

# The tracked nutrients at the baseline (a frozen copy of nutrients.NUTRIENT_KEYS).
NUTRIENT_KEYS = ["energy_kcal", "protein_g", "carbs_g", "sugar_g", "fat_g", "saturated_g",
                 "fiber_g", "sodium_mg", "salt_g", "alcohol_g"]


def _nutrients() -> list[sa.Column]:
    return [sa.Column(k, sa.Float, nullable=False, server_default="0") for k in NUTRIENT_KEYS]


def _pk() -> sa.Column:
    return sa.Column("id", sa.Integer, primary_key=True, autoincrement=True)


def _fk(column: str, target: str, ondelete: str = "CASCADE", **kw) -> sa.Column:
    return sa.Column(column, sa.Integer, sa.ForeignKey(target, ondelete=ondelete), **kw)


def _created_at() -> sa.Column:
    # 'YYYY-MM-DD HH:MM:SS' in UTC, as text. The app always fills it in itself;
    # the default is only a fallback for rows inserted by hand.
    return sa.Column("created_at", sa.Text, server_default=sa.text("CURRENT_TIMESTAMP"))


def foods(dialect: str) -> list:
    # foods.group_id -> products.id and products.default_food_id -> foods.id
    # point at each other. SQLite can only declare a foreign key inside CREATE
    # TABLE (and accepts a table that doesn't exist yet); Postgres needs the
    # other table first, so there the key is added after both exist (see 0001).
    group_id = (_fk("group_id", "products.id", ondelete="SET NULL") if dialect == "sqlite"
                else sa.Column("group_id", sa.Integer))
    return [
        _pk(),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("brand", sa.Text, server_default=""),
        sa.Column("source", sa.Text, server_default="manual"),
        sa.Column("product_id", sa.Text, server_default=""),
        sa.Column("serving_grams", sa.Float, server_default="100"),
        sa.Column("serving_label", sa.Text, server_default=""),
        sa.Column("image_path", sa.Text, server_default=""),
        sa.Column("is_meal", sa.Integer, server_default="0"),
        sa.Column("is_estimate", sa.Integer, server_default="0"),
        sa.Column("is_custom", sa.Integer, server_default="0"),
        sa.Column("verified", sa.Integer, server_default="0"),
        sa.Column("standalone", sa.Integer, server_default="1"),
        sa.Column("archived", sa.Integer, server_default="0"),
        sa.Column("price", sa.Float, server_default="0"),
        sa.Column("price_grams", sa.Float, server_default="0"),
        sa.Column("stale", sa.Integer, server_default="0"),
        sa.Column("recipe_portions", sa.Float, server_default="1"),
        *_nutrients(),
        group_id,
    ]


def products(dialect: str) -> list:
    return [
        _pk(),
        sa.Column("name", sa.Text, nullable=False),
        _fk("default_food_id", "foods.id", ondelete="SET NULL"),
        sa.Column("archived", sa.Integer, server_default="0"),
    ]


def meal_components(dialect: str) -> list:
    return [_pk(), _fk("meal_id", "foods.id", nullable=False),
            _fk("food_id", "foods.id", nullable=False),
            sa.Column("grams", sa.Float, nullable=False)]


def log_entries(dialect: str) -> list:
    return [_pk(),
            sa.Column("day", sa.Text, nullable=False),
            _fk("food_id", "foods.id", nullable=False),
            sa.Column("grams", sa.Float, nullable=False),
            sa.Column("planned", sa.Integer, nullable=False, server_default="0"),
            _created_at()]


def log_entry_components(dialect: str) -> list:
    return [_pk(), _fk("entry_id", "log_entries.id", nullable=False),
            _fk("food_id", "foods.id", nullable=False),
            sa.Column("grams", sa.Float, nullable=False)]


def log_entry_nutrients(dialect: str) -> list:
    return [sa.Column("entry_id", sa.Integer, sa.ForeignKey("log_entries.id", ondelete="CASCADE"),
                      primary_key=True, autoincrement=False),
            sa.Column("name", sa.Text, server_default=""),
            *_nutrients()]


def goals(dialect: str) -> list:
    return [sa.Column("nutrient", sa.Text, primary_key=True),
            sa.Column("enabled", sa.Integer, server_default="1"),
            sa.Column("unhealthy_low", sa.Float, server_default="0"),
            sa.Column("healthy_low", sa.Float, server_default="0"),
            sa.Column("ideal", sa.Float, server_default="0"),
            sa.Column("healthy_high", sa.Float, server_default="0"),
            sa.Column("unhealthy_high", sa.Float, server_default="0")]


def saved_plans(dialect: str) -> list:
    return [_pk(), sa.Column("name", sa.Text, nullable=False),
            sa.Column("grade", sa.Float), _created_at()]


def saved_plan_items(dialect: str) -> list:
    return [_pk(), _fk("plan_id", "saved_plans.id", nullable=False),
            _fk("food_id", "foods.id", nullable=False),
            sa.Column("grams", sa.Float, nullable=False)]


def saved_plan_item_components(dialect: str) -> list:
    return [_pk(), _fk("item_id", "saved_plan_items.id", nullable=False),
            _fk("food_id", "foods.id", nullable=False),
            sa.Column("grams", sa.Float, nullable=False)]


def saved_plan_item_nutrients(dialect: str) -> list:
    return [sa.Column("item_id", sa.Integer,
                      sa.ForeignKey("saved_plan_items.id", ondelete="CASCADE"),
                      primary_key=True, autoincrement=False),
            *_nutrients()]


# In creation order (a table comes after the tables it refers to).
TABLES = [
    ("foods", foods),
    ("products", products),
    ("meal_components", meal_components),
    ("log_entries", log_entries),
    ("log_entry_components", log_entry_components),
    ("log_entry_nutrients", log_entry_nutrients),
    ("goals", goals),
    ("saved_plans", saved_plans),
    ("saved_plan_items", saved_plan_items),
    ("saved_plan_item_components", saved_plan_item_components),
    ("saved_plan_item_nutrients", saved_plan_item_nutrients),
]

INDEXES = {
    "foods": [("idx_foods_group", ["group_id"])],
    "meal_components": [("idx_mc_meal", ["meal_id"])],
    "log_entries": [("idx_log_day", ["day"])],
    "log_entry_components": [("idx_lec_entry", ["entry_id"])],
    "saved_plan_items": [("idx_spi_plan", ["plan_id"])],
    "saved_plan_item_components": [("idx_spic_item", ["item_id"])],
}

FOODS_GROUP_FK = "fk_foods_group_id_products"
