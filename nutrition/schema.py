"""The current database schema, as SQLAlchemy tables.

The queries in ``db.py`` are hand-written SQL; these table objects exist so
that Alembic can compare the real database with what the code expects
(``alembic revision --autogenerate``), so a test can check that the migrations
and this file agree, and so ``scripts/migrate_to_cloud.py`` can copy any table.

To change the schema: edit this file, then add a migration (see CLAUDE.md).
The nutrient columns follow ``nutrients.NUTRIENT_KEYS``.
"""
from __future__ import annotations

import sqlalchemy as sa

from .nutrients import NUTRIENT_KEYS

metadata = sa.MetaData()


def _nutrients() -> list[sa.Column]:
    return [sa.Column(k, sa.Float, nullable=False, server_default="0") for k in NUTRIENT_KEYS]


def _pk() -> sa.Column:
    return sa.Column("id", sa.Integer, primary_key=True, autoincrement=True)


def _fk(column: str, target: str, ondelete: str = "CASCADE", **kw) -> sa.Column:
    return sa.Column(column, sa.Integer, sa.ForeignKey(target, ondelete=ondelete), **kw)


def _created_at() -> sa.Column:
    return sa.Column("created_at", sa.Text, server_default=sa.text("CURRENT_TIMESTAMP"))


foods = sa.Table(
    "foods", metadata,
    _pk(),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("brand", sa.Text, server_default=""),
    sa.Column("source", sa.Text, server_default="manual"),       # manual | ah | jumbo | off | meal
    sa.Column("product_id", sa.Text, server_default=""),
    sa.Column("serving_grams", sa.Float, server_default="100"),  # default portion for quick logging
    sa.Column("serving_label", sa.Text, server_default=""),      # e.g. "1 slice"
    sa.Column("image_path", sa.Text, server_default=""),         # photo name, or a remote URL
    sa.Column("is_meal", sa.Integer, server_default="0"),        # a combination of products
    sa.Column("is_estimate", sa.Integer, server_default="0"),    # rough guess; kept out of rankings
    sa.Column("is_custom", sa.Integer, server_default="0"),      # one-off food, always archived
    sa.Column("verified", sa.Integer, server_default="0"),
    sa.Column("standalone", sa.Integer, server_default="1"),     # 0 = only ever a meal ingredient
    sa.Column("archived", sa.Integer, server_default="0"),
    sa.Column("price", sa.Float, server_default="0"),            # paid for `price_grams` grams
    sa.Column("price_grams", sa.Float, server_default="0"),      # 0 = price unknown
    sa.Column("stale", sa.Integer, server_default="0"),          # meal: an ingredient changed
    sa.Column("recipe_portions", sa.Float, server_default="1"),  # meal: servings in the recipe
    *_nutrients(),
    # An earlier version of food ``version_of``: an archived copy that the
    # entries from before a change point at, so those days keep the values
    # they had (see NutritionDB.upsert_food's ``from_day``). NULL normally.
    sa.Column("version_of", sa.Integer),
    # Which product this food is a variation of; NULL for an ordinary food.
    sa.Column("group_id", sa.Integer,
              sa.ForeignKey("products.id", ondelete="SET NULL", use_alter=True,
                            name="fk_foods_group_id_products")),
    # An emoji for the food's tile when it has no photo ("" = its initial).
    sa.Column("icon", sa.Text, server_default=""),
    sa.Index("idx_foods_group", "group_id"),
)

# A product ("Bier") groups interchangeable foods (its variations).
# default_food_id is the variation that represents it in the library.
products = sa.Table(
    "products", metadata,
    _pk(),
    sa.Column("name", sa.Text, nullable=False),
    _fk("default_food_id", "foods.id", ondelete="SET NULL"),
    sa.Column("archived", sa.Integer, server_default="0"),
)

meal_components = sa.Table(
    "meal_components", metadata,
    _pk(), _fk("meal_id", "foods.id", nullable=False), _fk("food_id", "foods.id", nullable=False),
    sa.Column("grams", sa.Float, nullable=False),
    # 1 = pick one or more of its choices when the meal is logged, not just one
    sa.Column("multi", sa.Integer, server_default="0"),
    # what he calls an ingredient with choices ("Beleg"); "" = no name
    sa.Column("label", sa.Text, server_default=""),
    sa.Index("idx_mc_meal", "meal_id"),
)

# Choices for a meal's ingredient: other foods that can take its place when
# the meal is logged ("wit brood" for "volkoren"), each with its own grams for
# the whole recipe. The recipe itself (meal_components) keeps the default.
meal_choices = sa.Table(
    "meal_choices", metadata,
    _pk(), _fk("component_id", "meal_components.id", nullable=False),
    _fk("food_id", "foods.id", nullable=False),
    sa.Column("grams", sa.Float, nullable=False),
    sa.Index("idx_meal_choices_component", "component_id"),
)

# What comes along with one of an ingredient's options when it is picked
# ("boter" with "hagelslag"): ``option_food_id`` is the ingredient's own food
# or one of its choices, each extra with its own grams for the whole recipe.
meal_extras = sa.Table(
    "meal_extras", metadata,
    _pk(), _fk("component_id", "meal_components.id", nullable=False),
    _fk("option_food_id", "foods.id", nullable=False),
    _fk("food_id", "foods.id", nullable=False),
    sa.Column("grams", sa.Float, nullable=False),
    sa.Index("idx_meal_extras_component", "component_id"),
)

log_entries = sa.Table(
    "log_entries", metadata,
    _pk(),
    sa.Column("day", sa.Text, nullable=False),                   # ISO date
    _fk("food_id", "foods.id", nullable=False),
    sa.Column("grams", sa.Float, nullable=False),
    # 1 = added from a plan, not eaten yet: excluded from every total.
    sa.Column("planned", sa.Integer, nullable=False, server_default="0"),
    _created_at(),
    # When it was eaten, "HH:MM" local time. NULL = not known (entries from
    # before this existed, and entries added to another day than today).
    sa.Column("eaten_at", sa.Text),
    # The id the quick-log page gave an entry it queued on the phone, so the
    # same add sent twice (an answer lost on the way) is logged once. NULL for
    # every entry made elsewhere.
    sa.Column("client_id", sa.Text),
    # His own photo for this one entry (a photo name); "" = the food's picture.
    sa.Column("photo", sa.Text, server_default=""),
    sa.Index("idx_log_day", "day"),
    sa.Index("idx_log_client", "client_id", unique=True),
)

# Per-entry ingredient amounts for a logged meal ("less tomato today").
log_entry_components = sa.Table(
    "log_entry_components", metadata,
    _pk(), _fk("entry_id", "log_entries.id", nullable=False),
    _fk("food_id", "foods.id", nullable=False),
    sa.Column("grams", sa.Float, nullable=False),
    sa.Index("idx_lec_entry", "entry_id"),
)

# Per-entry nutrients (per 100 g) and optional name for a logged product.
log_entry_nutrients = sa.Table(
    "log_entry_nutrients", metadata,
    sa.Column("entry_id", sa.Integer, sa.ForeignKey("log_entries.id", ondelete="CASCADE"),
              primary_key=True, autoincrement=False),
    sa.Column("name", sa.Text, server_default=""),
    *_nutrients(),
)

# unhealthy_low <= healthy_low <= ideal <= healthy_high <= unhealthy_high
goals = sa.Table(
    "goals", metadata,
    sa.Column("nutrient", sa.Text, primary_key=True),
    sa.Column("enabled", sa.Integer, server_default="1"),
    sa.Column("unhealthy_low", sa.Float, server_default="0"),
    sa.Column("healthy_low", sa.Float, server_default="0"),
    sa.Column("ideal", sa.Float, server_default="0"),
    sa.Column("healthy_high", sa.Float, server_default="0"),
    sa.Column("unhealthy_high", sa.Float, server_default="0"),
    # What the five numbers are in: "g" per day (the nutrient's own unit), or
    # relative to that day's energy, "per_1000_kcal" or "pct_energy" (see
    # nutrients.GOAL_UNITS and planner.goals_for).
    sa.Column("unit", sa.Text, nullable=False, server_default="g"),
)

saved_plans = sa.Table(
    "saved_plans", metadata,
    _pk(), sa.Column("name", sa.Text, nullable=False),
    sa.Column("grade", sa.Float),                                # day grade at save time, or NULL
    _created_at(),
)

saved_plan_items = sa.Table(
    "saved_plan_items", metadata,
    _pk(), _fk("plan_id", "saved_plans.id", nullable=False),
    _fk("food_id", "foods.id", nullable=False),
    sa.Column("grams", sa.Float, nullable=False),
    sa.Index("idx_spi_plan", "plan_id"),
)

saved_plan_item_components = sa.Table(
    "saved_plan_item_components", metadata,
    _pk(), _fk("item_id", "saved_plan_items.id", nullable=False),
    _fk("food_id", "foods.id", nullable=False),
    sa.Column("grams", sa.Float, nullable=False),
    sa.Index("idx_spic_item", "item_id"),
)

saved_plan_item_nutrients = sa.Table(
    "saved_plan_item_nutrients", metadata,
    sa.Column("item_id", sa.Integer, sa.ForeignKey("saved_plan_items.id", ondelete="CASCADE"),
              primary_key=True, autoincrement=False),
    *_nutrients(),
)

# Photos kept in the database (NUTRITION_PHOTOS=database), already resized.
food_photos = sa.Table(
    "food_photos", metadata,
    sa.Column("name", sa.Text, primary_key=True),                # what foods.image_path holds
    sa.Column("content_type", sa.Text, nullable=False),
    sa.Column("data", sa.LargeBinary, nullable=False),
    _created_at(),
)

# A free-text note per day (Today page); see day_notes.py.
day_notes = sa.Table(
    "day_notes", metadata,
    sa.Column("day", sa.Text, primary_key=True),                 # ISO date
    sa.Column("note", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, server_default=sa.text("CURRENT_TIMESTAMP")),
)

# App settings as key/value text (see settings.py): theme, grade formula.
settings = sa.Table(
    "settings", metadata,
    sa.Column("key", sa.Text, primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
    sa.Column("updated_at", sa.Text, server_default=sa.text("CURRENT_TIMESTAMP")),
)

# Flags and a label per day. ``partial`` = 1: the day was not fully logged, so averages,
# records and correlations leave it out (db.daily_totals_range).
day_flags = sa.Table(
    "day_flags", metadata,
    sa.Column("day", sa.Text, primary_key=True),                 # ISO date
    sa.Column("partial", sa.Integer, nullable=False, server_default="0"),
    sa.Column("updated_at", sa.Text, server_default=sa.text("CURRENT_TIMESTAMP")),
    # The kind of day ("Training", "Rest", ...): a label to compare days by,
    # nothing more. NULL = none. The labels on offer are a setting (daytypes.py).
    sa.Column("kind", sa.Text),
)

# Body weight, one value per day (see body.py and pages/weight.py).
body_log = sa.Table(
    "body_log", metadata,
    sa.Column("day", sa.Text, primary_key=True),                 # ISO date
    sa.Column("weight_kg", sa.Float, nullable=False),
    sa.Column("updated_at", sa.Text, server_default=sa.text("CURRENT_TIMESTAMP")),
)

# A change tried for a while ("no cookies for two weeks"), compared with the
# same number of days before it (experiments.py). ``food_id``: a food to
# follow in particular, optional.
experiments = sa.Table(
    "experiments", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("start_day", sa.Text, nullable=False),             # ISO dates,
    sa.Column("end_day", sa.Text, nullable=False),               # both inclusive
    sa.Column("note", sa.Text),
    sa.Column("food_id", sa.Integer, sa.ForeignKey("foods.id")),
    # "before_after" (compared with the days before it) or "coin_flip": the app
    # says per day whether it is a day with the change, from ``seed``
    # (experiments.flip), and those days are compared with each other.
    sa.Column("design", sa.Text, server_default="before_after"),
    sa.Column("seed", sa.Integer),
    _created_at(),
)

# Short pieces Claude writes without being asked (cards.py), at most one per
# kind per day: the primary key is what keeps it to once a day. ``status``:
# "pending" while it is being written, then "done", "failed" or "skipped"
# (too little data). ``token`` tells the caller that claimed the row apart
# from any other that tried at the same time.
ai_cards = sa.Table(
    "ai_cards", metadata,
    sa.Column("kind", sa.Text, primary_key=True),                # e.g. "pattern"
    sa.Column("day", sa.Text, primary_key=True),                 # ISO date
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("text", sa.Text),                                  # the card, or why not
    sa.Column("model", sa.Text),
    sa.Column("cost", sa.Float, nullable=False, server_default="0"),
    sa.Column("token", sa.Text),
    _created_at(),
    sa.Column("updated_at", sa.Text, server_default=sa.text("CURRENT_TIMESTAMP")),
    # What the card offers besides its text, as JSON: the foods behind its
    # Add buttons (evening top-up). NULL when it offers nothing.
    sa.Column("data", sa.Text),
)

# The chat's conversations, kept for a day so one can be opened again
# (pages/ask.py). messages is the panel's list as JSON, without photos.
# Rows not updated for CHAT_KEEP_HOURS are deleted by db.save_conversation.
chat_conversations = sa.Table(
    "chat_conversations", metadata,
    # a random key, not a number: SQLite hands a deleted row's number out
    # again, and a tab still holding it would write over another conversation
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("messages", sa.Text, nullable=False),
    _created_at(),
    sa.Column("updated_at", sa.Text, nullable=False),   # UTC, with microseconds
)

# --- the watch (Garmin's Personal API; see garmin.py and garmin_sync.py) ------
# One row per record as Garmin gave it. A few fields are read into columns;
# ``raw`` keeps the whole record as JSON text, so another field can be read
# later without a migration or a new fetch. A second fetch of the same record
# replaces the row. The API key is never stored here (it is the environment
# variable GARMIN_PERSONAL_API_KEY), so a backup does not hold it.
def _garmin_raw() -> list[sa.Column]:
    return [sa.Column("raw", sa.Text, nullable=False),
            sa.Column("fetched_at", sa.Text, nullable=False)]       # UTC


# The daily summary: calories burned, steps and the resting heart rate.
garmin_days = sa.Table(
    "garmin_days", metadata,
    sa.Column("day", sa.Text, primary_key=True),                 # ISO date
    sa.Column("active_kcal", sa.Float),
    sa.Column("resting_kcal", sa.Float),
    sa.Column("steps", sa.Integer),
    sa.Column("resting_hr", sa.Integer),                         # beats a minute
    # Body Battery, read from ``raw`` (migration 0026; garmin.battery_details)
    sa.Column("bb_latest", sa.Integer),                          # as of the last sync
    sa.Column("bb_max", sa.Integer),
    sa.Column("bb_min", sa.Integer),
    sa.Column("bb_charged", sa.Integer),                         # since midnight
    sa.Column("bb_drained", sa.Integer),
    sa.Column("bb_events", sa.Text),                             # JSON: sleep, activities
    *_garmin_raw(),
)

# A recorded activity. One with parts (a multisport activity; how the Venu's
# Mixed Session comes is to be seen in real data) is a parent row, and each
# part a row of its own with ``parent_id``. A part's calories are inside its
# parent's, and a workout's inside the day's: shown, never added up.
garmin_workouts = sa.Table(
    "garmin_workouts", metadata,
    # Garmin's activityId. Not called "id": the app does not hand these out.
    sa.Column("activity_id", sa.BigInteger, primary_key=True, autoincrement=False),
    sa.Column("parent_id", sa.BigInteger),
    sa.Column("day", sa.Text, nullable=False),                   # local start date
    sa.Column("start_local", sa.Text, nullable=False),           # 'YYYY-MM-DD HH:MM:SS'
    sa.Column("type_key", sa.Text),                              # "running", ...
    sa.Column("name", sa.Text),
    sa.Column("duration_s", sa.Float),
    sa.Column("kcal", sa.Float),
    sa.Column("avg_hr", sa.Float),
    # 1: he took it out of the app. Kept, so that a sync does not bring it back.
    sa.Column("removed", sa.Integer, server_default="0"),
    # More of the record, read from ``raw`` (migration 0022; garmin.WORKOUT_DETAILS).
    sa.Column("max_hr", sa.Float),
    sa.Column("distance_m", sa.Float),
    sa.Column("avg_speed_mps", sa.Float),
    sa.Column("moving_s", sa.Float),
    sa.Column("elapsed_s", sa.Float),
    sa.Column("bmr_kcal", sa.Float),                             # inside ``kcal``
    sa.Column("training_load", sa.Float),
    sa.Column("aerobic_te", sa.Float),                           # training effect, 0 to 5
    sa.Column("anaerobic_te", sa.Float),
    sa.Column("zone1_s", sa.Float),                              # seconds per heart rate zone
    sa.Column("zone2_s", sa.Float),
    sa.Column("zone3_s", sa.Float),
    sa.Column("zone4_s", sa.Float),
    sa.Column("zone5_s", sa.Float),
    sa.Column("swolf", sa.Float),                                # swims only
    sa.Column("strokes", sa.Float),
    sa.Column("fastest_100_s", sa.Float),
    *_garmin_raw(),
    sa.Index("ix_garmin_workouts_day", "day"),
)

# How a workout went, in his own words (workoutrating.py): the one tap after a
# sync. His, not Garmin's, so a table of its own that no sync writes to.
# ``rating`` 1 to 5, NULL when he tapped Skip: asked, and left empty.
workout_ratings = sa.Table(
    "workout_ratings", metadata,
    sa.Column("activity_id", sa.BigInteger, primary_key=True, autoincrement=False),
    sa.Column("rating", sa.Integer),
    sa.Column("rated_at", sa.Text, nullable=False),              # UTC
)

# The reps in a workout's activity file, from his own watch app RepCounter
# (reps.py). A row with everything NULL: the file was read and has none.
workout_reps = sa.Table(
    "workout_reps", metadata,
    sa.Column("activity_id", sa.BigInteger, primary_key=True, autoincrement=False),
    sa.Column("total", sa.Integer),
    sa.Column("average", sa.Float),                              # reps a minute while moving
    sa.Column("watch_average", sa.Integer),                      # as the watch worked it out
    sa.Column("pace", sa.Text),                                  # JSON: [[second, reps a minute], ...]
    sa.Column("fetched_at", sa.Text, nullable=False),            # UTC
)

# A night, filed under the day it ended on (Garmin's calendarDate).
garmin_sleep = sa.Table(
    "garmin_sleep", metadata,
    sa.Column("day", sa.Text, primary_key=True),
    sa.Column("sleep_s", sa.Integer),
    sa.Column("deep_s", sa.Integer),
    sa.Column("light_s", sa.Integer),
    sa.Column("rem_s", sa.Integer),
    sa.Column("awake_s", sa.Integer),
    # More of the record (migration 0022; garmin.sleep_details).
    sa.Column("start_local", sa.Text),                           # 'YYYY-MM-DD HH:MM:SS'
    sa.Column("end_local", sa.Text),
    sa.Column("score", sa.Integer),                              # Garmin's, 0 to 100
    sa.Column("avg_hr", sa.Float),
    sa.Column("awake_count", sa.Integer),
    *_garmin_raw(),
)

# Heart rate variability over the night before ``day``.
garmin_hrv = sa.Table(
    "garmin_hrv", metadata,
    sa.Column("day", sa.Text, primary_key=True),
    sa.Column("last_night_avg", sa.Float),                       # ms
    sa.Column("status", sa.Text),
    *_garmin_raw(),
)

# Copy order for scripts/migrate_to_cloud.py: a table after the ones it refers to.
COPY_ORDER = [products, foods, meal_components, meal_choices, meal_extras, log_entries,
              log_entry_components,
              log_entry_nutrients, goals, saved_plans, saved_plan_items,
              saved_plan_item_components, saved_plan_item_nutrients, day_notes,
              settings, day_flags, body_log, experiments, ai_cards,
              garmin_days, garmin_workouts, garmin_sleep, garmin_hrv,
              workout_ratings, workout_reps]
# Not copied: chat_conversations (kept for a day only; its id is text).
