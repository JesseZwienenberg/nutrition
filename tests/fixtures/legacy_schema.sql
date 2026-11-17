-- The schema exactly as the app created it before Alembic (comments removed).
-- Used by tests/test_migrations.py to check that such a database is adopted
-- without touching its data. Do not edit.
CREATE TABLE IF NOT EXISTS foods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    brand TEXT DEFAULT '',
    source TEXT DEFAULT 'manual',
    product_id TEXT DEFAULT '',
    serving_grams REAL DEFAULT 100,
    serving_label TEXT DEFAULT '',
    image_path TEXT DEFAULT '',
    is_meal INTEGER DEFAULT 0,
    is_estimate INTEGER DEFAULT 0,
    is_custom INTEGER DEFAULT 0,
    verified INTEGER DEFAULT 0,
    standalone INTEGER DEFAULT 1,
    archived INTEGER DEFAULT 0,
    price REAL DEFAULT 0,
    price_grams REAL DEFAULT 0,
    stale INTEGER DEFAULT 0,
    recipe_portions REAL DEFAULT 1,
    energy_kcal REAL NOT NULL DEFAULT 0,
    protein_g REAL NOT NULL DEFAULT 0,
    carbs_g REAL NOT NULL DEFAULT 0,
    sugar_g REAL NOT NULL DEFAULT 0,
    fat_g REAL NOT NULL DEFAULT 0,
    saturated_g REAL NOT NULL DEFAULT 0,
    fiber_g REAL NOT NULL DEFAULT 0,
    sodium_mg REAL NOT NULL DEFAULT 0,
    salt_g REAL NOT NULL DEFAULT 0,
    alcohol_g REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meal_components (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meal_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    grams REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mc_meal ON meal_components(meal_id);
CREATE TABLE IF NOT EXISTS log_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    grams REAL NOT NULL,
    planned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_log_day ON log_entries(day);
CREATE TABLE IF NOT EXISTS log_entry_components (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id INTEGER NOT NULL REFERENCES log_entries(id) ON DELETE CASCADE,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    grams REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lec_entry ON log_entry_components(entry_id);
CREATE TABLE IF NOT EXISTS log_entry_nutrients (
    entry_id INTEGER PRIMARY KEY REFERENCES log_entries(id) ON DELETE CASCADE,
    name TEXT DEFAULT '',
    energy_kcal REAL NOT NULL DEFAULT 0,
    protein_g REAL NOT NULL DEFAULT 0,
    carbs_g REAL NOT NULL DEFAULT 0,
    sugar_g REAL NOT NULL DEFAULT 0,
    fat_g REAL NOT NULL DEFAULT 0,
    saturated_g REAL NOT NULL DEFAULT 0,
    fiber_g REAL NOT NULL DEFAULT 0,
    sodium_mg REAL NOT NULL DEFAULT 0,
    salt_g REAL NOT NULL DEFAULT 0,
    alcohol_g REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS goals (
    nutrient TEXT PRIMARY KEY,
    enabled INTEGER DEFAULT 1,
    unhealthy_low REAL DEFAULT 0,
    healthy_low REAL DEFAULT 0,
    ideal REAL DEFAULT 0,
    healthy_high REAL DEFAULT 0,
    unhealthy_high REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS saved_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    grade REAL,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS saved_plan_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES saved_plans(id) ON DELETE CASCADE,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    grams REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_spi_plan ON saved_plan_items(plan_id);
CREATE TABLE IF NOT EXISTS saved_plan_item_components (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES saved_plan_items(id) ON DELETE CASCADE,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    grams REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_spic_item ON saved_plan_item_components(item_id);
CREATE TABLE IF NOT EXISTS saved_plan_item_nutrients (
    item_id INTEGER PRIMARY KEY REFERENCES saved_plan_items(id) ON DELETE CASCADE,
    energy_kcal REAL NOT NULL DEFAULT 0,
    protein_g REAL NOT NULL DEFAULT 0,
    carbs_g REAL NOT NULL DEFAULT 0,
    sugar_g REAL NOT NULL DEFAULT 0,
    fat_g REAL NOT NULL DEFAULT 0,
    saturated_g REAL NOT NULL DEFAULT 0,
    fiber_g REAL NOT NULL DEFAULT 0,
    sodium_mg REAL NOT NULL DEFAULT 0,
    salt_g REAL NOT NULL DEFAULT 0,
    alcohol_g REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    default_food_id INTEGER REFERENCES foods(id) ON DELETE SET NULL,
    archived INTEGER DEFAULT 0
);
ALTER TABLE foods ADD COLUMN group_id INTEGER REFERENCES products(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_foods_group ON foods(group_id);
