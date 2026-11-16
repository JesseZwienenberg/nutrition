"""Nutrition data layer: food library, daily log, and goals.

Foods store each nutrient *per 100 g/ml*. A log entry references a food plus an
amount in grams, so tweaking a portion ("a bit more cheese today") is just
changing the grams — no need to duplicate the food.
"""
from __future__ import annotations

import mimetypes
from datetime import date, timedelta
from uuid import uuid4

import requests

from nutrition.core import config
from nutrition.core.db import Database

from .nutrients import BY_KEY, DRINKING_DAY_MIN_G, NUTRIENT_KEYS, NUTRIENTS

_nutrient_cols = ",\n    ".join(f"{k} REAL NOT NULL DEFAULT 0" for k in NUTRIENT_KEYS)

_IMAGE_FETCH_TIMEOUT = 8.0
_IMAGE_UA = "PersonalHub-Nutrition/0.1 (personal project)"


def local_image_filename(url: str) -> str | None:
    """If ``url`` actually points at this app's own ``/food-images/<file>``
    static route — e.g. a URL copied from another food's photo instead of
    re-uploading it — the filename it names; otherwise None. Callers should
    use the file directly rather than fetch it: this is a single-threaded
    dev server, so fetching its own URL from inside a request handler blocks
    the only thread that could ever answer that request, and the "fetch"
    just hangs until it times out."""
    marker = "/food-images/"
    idx = url.find(marker)
    if idx == -1:
        return None
    return url[idx + len(marker):].split("?", 1)[0].split("#", 1)[0] or None


def _download_image(url: str) -> str | None:
    """Fetch a remote food photo into IMAGES_DIR and return its local
    filename, or None if the fetch failed — the caller should keep the
    original URL in that case rather than lose the image entirely."""
    local = local_image_filename(url)
    if local and (config.IMAGES_DIR / local).is_file():
        return local
    try:
        r = requests.get(url, timeout=_IMAGE_FETCH_TIMEOUT,
                         headers={"User-Agent": _IMAGE_UA})
        r.raise_for_status()
    except requests.RequestException as exc:
        print(f"[nutrition] couldn't download image {url}: {exc}")
        return None
    content_type = (r.headers.get("content-type") or "").split(";")[0].strip()
    ext = (mimetypes.guess_extension(content_type)
           or mimetypes.guess_extension(mimetypes.guess_type(url)[0] or "")
           or ".jpg")
    if ext == ".jpe":
        ext = ".jpg"
    fname = f"{uuid4().hex}{ext}"
    (config.IMAGES_DIR / fname).write_bytes(r.content)
    return fname

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS foods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    brand TEXT DEFAULT '',
    source TEXT DEFAULT 'manual',        -- manual | ah | jumbo
    product_id TEXT DEFAULT '',
    serving_grams REAL DEFAULT 100,      -- default portion size for quick logging
    serving_label TEXT DEFAULT '',       -- e.g. "1 slice", "1 cup"
    image_path TEXT DEFAULT '',          -- local filename or remote URL
    is_meal INTEGER DEFAULT 0,           -- 1 = a meal (combination of products)
    is_estimate INTEGER DEFAULT 0,       -- 1 = a rough guess at something eaten
                                          -- elsewhere (exact recipe unknown) —
                                          -- excluded from leaderboards & rankings
                                          -- and never suggested in Plan a day
    is_custom INTEGER DEFAULT 0,         -- 1 = a one-off food typed in on the
                                          -- spot via "Custom food, just this
                                          -- once" — always archived, never
                                          -- shown in the library
    verified INTEGER DEFAULT 0,          -- 1 = you've manually checked its data
    standalone INTEGER DEFAULT 1,        -- products only: 0 = never eaten on its
                                          -- own, only as a meal ingredient — so
                                          -- Plan a day won't suggest it by itself
    archived INTEGER DEFAULT 0,
    price REAL DEFAULT 0,                -- what you paid, for `price_grams` grams
    price_grams REAL DEFAULT 0,          -- grams the price applies to; 0 = unknown
    stale INTEGER DEFAULT 0,             -- meals only: 1 = an ingredient changed
                                          -- since nutrition was last calculated
    recipe_portions REAL DEFAULT 1,      -- meals only: how many servings the
                                          -- listed ingredient amounts make —
                                          -- serving_grams = total grams / this
    {_nutrient_cols}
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
    day TEXT NOT NULL,                    -- ISO date
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    grams REAL NOT NULL,
    planned INTEGER NOT NULL DEFAULT 0,   -- 1 = added from a plan but not
                                          -- actually eaten yet — shown
                                          -- faded, below a divider, on the
                                          -- Today page, and excluded from
                                          -- every totals/streak/pattern
                                          -- query until confirmed (see
                                          -- mark_entry_actual)
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_log_day ON log_entries(day);

-- Per-instance ingredient tweaks for a logged meal (e.g. "less tomato today").
-- Only present when this particular entry deviates from the meal's recipe;
-- the recipe itself (meal_components) is untouched.
CREATE TABLE IF NOT EXISTS log_entry_components (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id INTEGER NOT NULL REFERENCES log_entries(id) ON DELETE CASCADE,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    grams REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lec_entry ON log_entry_components(entry_id);

-- Per-instance nutrient tweaks for a logged product (e.g. "this jar's label
-- actually reads a bit different than usual"), stored per 100 g/ml just like
-- foods itself so a later grams edit still scales correctly. Only present
-- when this particular entry deviates from the food's own nutrients. ``name``
-- optionally renames just this entry too (e.g. logging different specific
-- beers under one generic "Beer" product without a library entry each) —
-- '' means "use the food's own name", same as every nutrient column here
-- meaning "use the food's own value" would if left unset.
CREATE TABLE IF NOT EXISTS log_entry_nutrients (
    entry_id INTEGER PRIMARY KEY REFERENCES log_entries(id) ON DELETE CASCADE,
    name TEXT DEFAULT '',
    {_nutrient_cols}
);

-- Five thresholds per nutrient describing the healthy range, from worst-low
-- to worst-high: unhealthy_low <= healthy_low <= ideal <= healthy_high <=
-- unhealthy_high. Both "low" values are 0 for nutrients with no lower harm
-- (e.g. sugar), collapsing that side of the band to a point.
CREATE TABLE IF NOT EXISTS goals (
    nutrient TEXT PRIMARY KEY,
    enabled INTEGER DEFAULT 1,
    unhealthy_low REAL DEFAULT 0,
    healthy_low REAL DEFAULT 0,
    ideal REAL DEFAULT 0,
    healthy_high REAL DEFAULT 0,
    unhealthy_high REAL DEFAULT 0
);

-- A Plan a day draft, saved for later so it can be revisited without
-- rebuilding it. ``grade`` is the day grade (1-10) at save time, or NULL
-- if no goal was enabled to grade it against — used to sort the saved list.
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

-- Per-item ingredient tweak (meals only), mirroring log_entry_components —
-- an item's picked ingredient amounts as they stood in the plan at save
-- time, so reloading a saved plan doesn't silently fall back to the meal's
-- standard recipe.
CREATE TABLE IF NOT EXISTS saved_plan_item_components (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES saved_plan_items(id) ON DELETE CASCADE,
    food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    grams REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_spic_item ON saved_plan_item_components(item_id);

-- Per-item nutrient tweak (products only), mirroring log_entry_nutrients.
CREATE TABLE IF NOT EXISTS saved_plan_item_nutrients (
    item_id INTEGER PRIMARY KEY REFERENCES saved_plan_items(id) ON DELETE CASCADE,
    {_nutrient_cols}
);

-- A product ("Pizza") groups several interchangeable foods.variations
-- (foods.group_id, added in _migrate() since it's a column on an
-- already-existing table) — e.g. "Salami" and "BBQ Chicken", each a normal
-- foods row with its own nutrients/image/price. default_food_id is the
-- single source of truth for which variation represents the product
-- everywhere a plain food would otherwise show (library, search, etc).
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    default_food_id INTEGER REFERENCES foods(id) ON DELETE SET NULL,
    archived INTEGER DEFAULT 0
);
"""


def display_name(food: dict) -> str:
    """The name to show when browsing/picking a *product* — its product
    name ("Bier") if it has one (see ``NutritionDB.foods``), otherwise its
    own name. No variation has been chosen yet at this point (a search
    result, a library card), so the variation-specific name would be
    misleading here. Once a specific variation is what's being shown (a
    logged entry, a meal ingredient, a picked plan item), use
    ``variation_label`` instead."""
    return food.get("group_name") or food["name"]


def variation_label(food: dict) -> str:
    """The name to show for a *specific, already-chosen* food — "Bier -
    Inedit (Wit)" for a grouped food (product name, then its own variation
    name), otherwise just its own name. Used for logged entries, meal
    ingredients, and picked plan items; see ``display_name`` for picking a
    product in the first place, before any variation is chosen."""
    group_name = food.get("group_name")
    return f'{group_name} - {food["name"]}' if group_name else food["name"]


def price_per_100g(food: dict) -> float | None:
    """What 100 g/ml of this food costs, or None if no price is on file."""
    grams = food.get("price_grams") or 0
    price = food.get("price") or 0
    if grams > 0 and price > 0:
        return price / grams * 100
    return None


# --- best-first ranked lists, shared by the leaderboards & food-detail pages -
def cheapest_ordered(priced: list[dict]) -> list[tuple[dict, float]]:
    """[(food, price_per_100g), ...], cheapest first. ``priced`` must already
    be filtered to foods with a known price."""
    ranked = sorted(priced, key=price_per_100g)
    return [(f, price_per_100g(f)) for f in ranked]


def density_ordered(foods: list[dict], nutrient_key: str) -> list[tuple[dict, float]]:
    """[(food, amount_per_100g), ...], most first. Foods with no/zero amount
    for this nutrient are excluded."""
    ranked = [f for f in foods if (f[nutrient_key] or 0) > 0]
    ranked.sort(key=lambda f: f[nutrient_key] or 0, reverse=True)
    return [(f, f[nutrient_key]) for f in ranked]


def value_ordered(priced: list[dict], nutrient_key: str) -> list[tuple[dict, float]]:
    """[(food, amount_per_euro), ...], best value first. ``priced`` must
    already be filtered to foods with a known price."""
    scored = []
    for f in priced:
        p100 = price_per_100g(f)
        amount = f[nutrient_key] or 0
        if p100 and amount > 0:
            scored.append((f, amount / p100))
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored


def mix_ordered(foods: list[dict], weights: dict[str, float],
                target: float = 100.0) -> list[dict]:
    """Rank foods by a weighted nutrient mix, normalized to a fixed portion
    rather than a flat per-100g comparison: each food is scaled to the
    amount at which its positively-weighted nutrients add up to ``target``
    (e.g. 100), then ranked by its net score at that same amount — the
    ``target`` minus whatever the negatively-weighted nutrients add up to
    at that portion. This answers "how much of what I don't want do I have
    to accept to get a fixed amount of what I do want", instead of just
    rewarding a food for having a big per-100g number even if you'd only
    ever eat a sliver of it.

    Returns [{food, grams, net, positive: [(nutrient_key, amount), ...],
    negative: [(nutrient_key, amount), ...]}, ...], best (highest net,
    ties broken by the smaller portion) first. ``positive``/``negative``
    give each nonzero-weighted nutrient's actual amount (not the weighted
    contribution) at the scaled portion, split by the sign of its weight.

    A food whose positively-weighted nutrients sum to 0 or less per 100g
    can never reach ``target`` (no finite portion works) and is excluded.
    Returns [] if no weight is positive — the scaling has nothing to
    anchor to."""
    positives = {k: w for k, w in weights.items() if w > 0}
    negatives = {k: w for k, w in weights.items() if w < 0}
    if not positives:
        return []
    ranked = []
    for f in foods:
        pos_per_100g = sum(w * (f[k] or 0) for k, w in positives.items())
        if pos_per_100g <= 0:
            continue
        factor = target / pos_per_100g  # multiple of 100 g
        grams = factor * 100
        neg_per_100g = sum(w * (f[k] or 0) for k, w in negatives.items())
        net = target + neg_per_100g * factor
        ranked.append({
            "food": f, "grams": grams, "net": net,
            "positive": [(k, (f[k] or 0) * factor) for k in positives],
            "negative": [(k, (f[k] or 0) * factor) for k in negatives],
        })
    ranked.sort(key=lambda r: (-r["net"], r["grams"]))
    return ranked


def rank_of(ordered: list[tuple[dict, float]], food_id: int) -> tuple[int, int] | None:
    """1-based (rank, total) of ``food_id`` within a best-first ordered list
    (as returned by the *_ordered functions above), or None if absent."""
    ids = [f["id"] for f, _ in ordered]
    return (ids.index(food_id) + 1, len(ids)) if food_id in ids else None


class NutritionDB:
    def __init__(self) -> None:
        self.db = Database(config.db_path("nutrition"))
        self.db.executescript(SCHEMA)
        self._migrate()
        self._seed_goals()
        self._seed_foods()

    def _migrate(self) -> None:
        """Add columns introduced after the first release, if missing."""
        cols = {r["name"] for r in self.db.query("PRAGMA table_info(foods)")}
        if "image_path" not in cols:
            self.db.execute("ALTER TABLE foods ADD COLUMN image_path TEXT DEFAULT ''")
        if "is_meal" not in cols:
            self.db.execute("ALTER TABLE foods ADD COLUMN is_meal INTEGER DEFAULT 0")
        if "verified" not in cols:
            self.db.execute("ALTER TABLE foods ADD COLUMN verified INTEGER DEFAULT 0")
        if "standalone" not in cols:
            self.db.execute(
                "ALTER TABLE foods ADD COLUMN standalone INTEGER DEFAULT 1")
        if "recipe_portions" not in cols:
            self.db.execute(
                "ALTER TABLE foods ADD COLUMN recipe_portions REAL DEFAULT 1")
        if "is_estimate" not in cols:
            self.db.execute(
                "ALTER TABLE foods ADD COLUMN is_estimate INTEGER DEFAULT 0")
        if "is_custom" not in cols:
            self.db.execute(
                "ALTER TABLE foods ADD COLUMN is_custom INTEGER DEFAULT 0")
        if "price" not in cols:
            self.db.execute("ALTER TABLE foods ADD COLUMN price REAL DEFAULT 0")
        if "price_grams" not in cols:
            self.db.execute("ALTER TABLE foods ADD COLUMN price_grams REAL DEFAULT 0")
        if "stale" not in cols:
            self.db.execute("ALTER TABLE foods ADD COLUMN stale INTEGER DEFAULT 0")
        if "alcohol_g" not in cols:
            self.db.execute(
                "ALTER TABLE foods ADD COLUMN alcohol_g REAL NOT NULL DEFAULT 0")
        len_cols = {r["name"] for r in
                   self.db.query("PRAGMA table_info(log_entry_nutrients)")}
        if len_cols and "alcohol_g" not in len_cols:
            self.db.execute("ALTER TABLE log_entry_nutrients ADD COLUMN "
                            "alcohol_g REAL NOT NULL DEFAULT 0")
        if len_cols and "name" not in len_cols:
            self.db.execute(
                "ALTER TABLE log_entry_nutrients ADD COLUMN name TEXT DEFAULT ''")
        if "trans_g" in cols:
            # Trans fat was dropped as a tracked nutrient (everyone's food data
            # had it at 0 anyway) — drop the column and any goal set for it.
            self.db.execute("ALTER TABLE foods DROP COLUMN trans_g")
            self.db.execute("DELETE FROM goals WHERE nutrient = 'trans_g'")
        log_cols = {r["name"] for r in self.db.query("PRAGMA table_info(log_entries)")}
        if "planned" not in log_cols:
            self.db.execute(
                "ALTER TABLE log_entries ADD COLUMN planned "
                "INTEGER NOT NULL DEFAULT 0")
        if "group_id" not in cols:
            # Which product this food is a variation of (see the `products`
            # table) — NULL for an ordinary standalone food/meal/estimate.
            self.db.execute(
                "ALTER TABLE foods ADD COLUMN group_id "
                "INTEGER REFERENCES products(id) ON DELETE SET NULL")
            self.db.execute("CREATE INDEX IF NOT EXISTS idx_foods_group "
                            "ON foods(group_id)")

        # goals moved from a single target+direction to five threshold columns;
        # there's no sensible way to derive one from the other, so old goals
        # are dropped and reseeded with fresh defaults on first run after the
        # upgrade.
        goal_cols = {r["name"] for r in self.db.query("PRAGMA table_info(goals)")}
        if goal_cols and "ideal" not in goal_cols:
            self.db.execute("DROP TABLE goals")
            self.db.executescript(SCHEMA)

        self._localize_remote_images()

    def _localize_remote_images(self) -> None:
        """One-time (well, retried-until-successful) backfill: foods saved
        before images were downloaded automatically still point at a
        remote URL. Pull each into IMAGES_DIR so the library keeps working
        offline and doesn't break when the URL eventually goes stale. Rows
        that fail (e.g. no network right now) are left as-is and retried
        on the next startup."""
        remote = self.db.query(
            "SELECT id, image_path FROM foods WHERE image_path LIKE 'http%'")
        for row in remote:
            local_name = _download_image(row["image_path"])
            if local_name:
                self.db.execute("UPDATE foods SET image_path = ? WHERE id = ?",
                                (local_name, row["id"]))

    def _seed_foods(self) -> None:
        """A few example foods on first run so the app isn't empty. Delete them
        anytime — they're normal library entries."""
        if self.db.query_one("SELECT 1 FROM foods LIMIT 1"):
            return
        examples = [
            # name, serving_g, label, kcal, protein, carbs, sugar, fat, sat, fiber, sodium, salt
            ("Chicken breast", 150, "fillet", 165, 31, 0, 0, 3.6, 1.0, 0, 74, 0.19),
            ("Oats", 40, "portion", 379, 13, 67, 1, 7, 1.2, 10, 6, 0.02),
            ("Whole milk", 250, "glass", 61, 3.4, 4.8, 4.8, 3.3, 1.9, 0, 43, 0.11),
            ("Banana", 120, "medium", 89, 1.1, 23, 12, 0.3, 0.1, 2.6, 1, 0.0),
            ("Greek yoghurt", 150, "cup", 59, 10, 3.6, 3.2, 0.4, 0.1, 0, 36, 0.09),
        ]
        for row in examples:
            name, sg, sl, *vals = row
            data = {"name": name, "serving_grams": sg, "serving_label": sl,
                    "source": "manual"}
            data.update(dict(zip(NUTRIENT_KEYS, vals)))
            self.upsert_food(data)

    # --- goals ---------------------------------------------------------------
    def _seed_goals(self) -> None:
        if self.db.query_one("SELECT 1 FROM goals LIMIT 1"):
            return
        for n in NUTRIENTS:
            if n.default_thresholds is not None:
                lo2, lo1, ideal, hi1, hi2 = n.default_thresholds
                self.db.execute(
                    "INSERT INTO goals(nutrient,enabled,unhealthy_low,healthy_low,"
                    "ideal,healthy_high,unhealthy_high) VALUES(?,1,?,?,?,?,?)",
                    (n.key, lo2, lo1, ideal, hi1, hi2),
                )

    def goals(self) -> dict[str, dict]:
        """Each goal's five thresholds, plus a synthesized ``target``
        (= ``ideal``) and ``direction`` (from the nutrient's static
        classification) for callers that just want a single reference value."""
        rows = {g["nutrient"]: dict(g) for g in self.db.query("SELECT * FROM goals")}
        for key, g in rows.items():
            g["target"] = g["ideal"]
            g["direction"] = BY_KEY[key].goal_dir if key in BY_KEY else "target"
        return rows

    def set_goal(self, nutrient: str, *, unhealthy_low: float, healthy_low: float,
                ideal: float, healthy_high: float, unhealthy_high: float,
                enabled: bool) -> None:
        self.db.execute(
            "INSERT INTO goals(nutrient,enabled,unhealthy_low,healthy_low,ideal,"
            "healthy_high,unhealthy_high) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(nutrient) DO UPDATE SET enabled=?,unhealthy_low=?,"
            "healthy_low=?,ideal=?,healthy_high=?,unhealthy_high=?",
            (nutrient, int(enabled), unhealthy_low, healthy_low, ideal, healthy_high,
             unhealthy_high, int(enabled), unhealthy_low, healthy_low, ideal,
             healthy_high, unhealthy_high),
        )

    # --- foods ---------------------------------------------------------------
    def foods(self, include_archived: bool = False, only=None,
             include_variations: bool = False) -> list[dict]:
        """All library items — by default, one row per standalone food and
        one row per active product (that row *is* the product's default
        variation, with two extra keys, ``group_name`` and
        ``variant_count`` — see ``display_name``); non-default variations
        are excluded entirely, so a product with several variations still
        only shows once. Pass ``include_variations=True`` to get every
        variation back as its own row instead (used by Leaderboards'
        "all variations" toggle) — ``group_name``/``variant_count`` are
        still filled in for each one. ``only`` can be 'product' (a real,
        precisely tracked ingredient — excludes estimates), 'meal', or
        'estimate'."""
        clauses = [] if include_archived else ["f.archived = 0"]
        if only == "product":
            clauses.append("f.is_meal = 0 AND f.is_estimate = 0")
        elif only == "meal":
            clauses.append("f.is_meal = 1")
        elif only == "estimate":
            clauses.append("f.is_estimate = 1")
        if not include_variations:
            # A grouped food only appears here when it's the product's
            # current default variant — every other variation is excluded.
            clauses.append("(f.group_id IS NULL OR f.id = p.default_food_id)")
        where = "WHERE " + " AND ".join(clauses)
        # Meals first, then estimates, then products — each group A-Z, ties
        # (multiple variations of one product, when included) broken by
        # each variation's own name.
        return self.db.query(
            f"""SELECT f.*, p.name AS group_name,
                       (SELECT COUNT(*) FROM foods v WHERE v.group_id = f.group_id
                        AND v.archived = 0) AS variant_count
                FROM foods f
                LEFT JOIN products p ON p.id = f.group_id AND p.archived = 0
                {where}
                ORDER BY CASE WHEN f.is_meal = 1 THEN 0
                             WHEN f.is_estimate = 1 THEN 1
                             ELSE 2 END,
                        COALESCE(p.name, f.name) COLLATE NOCASE,
                        f.name COLLATE NOCASE""")

    def get_food(self, food_id: int) -> dict | None:
        """A single food's full row, plus ``group_name`` (see ``foods()``)
        so callers can label a specific variation with ``variation_label``
        without a second lookup."""
        return self.db.query_one(
            """SELECT f.*, p.name AS group_name FROM foods f
               LEFT JOIN products p ON p.id = f.group_id
               WHERE f.id = ?""", (food_id,))

    def upsert_food(self, data: dict, food_id: int | None = None) -> int:
        # A remote image URL (search-import, CSV, or a pasted link) would
        # otherwise be fetched live on every page load — dead once the URL
        # goes stale or there's no network. Pull it into IMAGES_DIR now and
        # store the local filename instead; if the fetch fails (e.g.
        # offline right now), keep the URL so the food still saves, and
        # _migrate() will retry it on a later startup.
        image_path = (data.get("image_path") or "").strip()
        if image_path.startswith(("http://", "https://")):
            local_name = _download_image(image_path)
            if local_name:
                data = {**data, "image_path": local_name}

        text_cols = {"name", "brand", "source", "product_id", "serving_label",
                     "image_path"}
        # standalone/recipe_portions default when callers (import, CSV, meal
        # saves that don't go through save_meal) don't set them explicitly.
        defaults = {"standalone": 1, "recipe_portions": 1}
        cols = ["name", "brand", "source", "product_id", "serving_grams",
                "serving_label", "image_path", "is_meal", "is_estimate",
                "is_custom", "verified", "standalone", "recipe_portions",
                "price", "price_grams", "stale", "group_id", *NUTRIENT_KEYS]

        def _default_for(col: str):
            if col in text_cols:
                return ""
            if col == "group_id":
                # NULL (no product), not 0 — a stray 0 would dangle-reference
                # a nonexistent product id.
                return None
            return defaults.get(col, 0)

        values = [data.get(c, _default_for(c)) for c in cols]
        if food_id:
            # A product's nutrition changing invalidates any meal that uses it
            # as an ingredient — figure that out from the pre-edit values
            # before they're overwritten below.
            is_meal_edit = bool(data.get("is_meal"))
            old = None if is_meal_edit else self.get_food(food_id)
            assignments = ",".join(f"{c}=?" for c in cols)
            self.db.execute(f"UPDATE foods SET {assignments} WHERE id=?",
                            [*values, food_id])
            if old and not old["is_meal"] and any(
                    (old[k] or 0) != (data.get(k, 0) or 0) for k in NUTRIENT_KEYS):
                self._mark_dependent_meals_stale(food_id)
            return food_id
        placeholders = ",".join("?" for _ in cols)
        cur = self.db.execute(
            f"INSERT INTO foods({','.join(cols)}) VALUES({placeholders})", values)
        return cur.lastrowid

    def _mark_dependent_meals_stale(self, product_id: int) -> None:
        self.db.execute(
            "UPDATE foods SET stale = 1 WHERE is_meal = 1 AND id IN "
            "(SELECT meal_id FROM meal_components WHERE food_id = ?)", (product_id,))

    # --- meals (combinations of products) ------------------------------------
    def meal_components(self, meal_id: int) -> list[dict]:
        return self.db.query(
            """SELECT mc.food_id, mc.grams, f.name, f.image_path,
                      p.name AS group_name
               FROM meal_components mc JOIN foods f ON f.id = mc.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE mc.meal_id = ? ORDER BY mc.id""", (meal_id,))

    def meal_portion_breakdown(self, meal_id: int) -> list[dict]:
        """[{food_id, name, image_path, <nutrient_key>: value, ...}, ...] —
        each ingredient's contribution to a single portion of this meal,
        scaled down from the saved recipe (meal_components, which is written
        for the whole batch) by its portion count. ``name`` is already the
        full "Product - Variation" label (see ``variation_label``) where
        applicable. Feeds the meal detail page's "which product contributes
        what" breakdown pie."""
        meal = self.get_food(meal_id)
        if not meal or not meal["is_meal"]:
            return []
        portions = meal["recipe_portions"] or 1
        rows = []
        for c in self.meal_components(meal_id):
            cf = self.get_food(c["food_id"])
            if not cf:
                continue
            grams = c["grams"] / portions
            row = {"food_id": c["food_id"], "name": variation_label(c),
                   "image_path": c["image_path"]}
            for k in NUTRIENT_KEYS:
                row[k] = (cf[k] or 0) * grams / 100.0
            rows.append(row)
        return rows

    def save_meal(self, name: str, image_path: str, components: list[dict],
                  meal_id: int | None = None, serving_label: str = "portion",
                  portions: float = 1.0, group_id: int | None = None) -> int:
        """Create/update a meal from components [{food_id, grams}, ...].

        The meal's per-100g values are computed from its parts and cached on the
        foods row, so logging and totals work exactly like any other food.
        ``portions`` is how many servings the listed ingredient amounts make
        (e.g. a recipe written for 3 plates) — one serving is then the total
        divided by that, not the whole batch. ``group_id`` tags a brand-new
        meal as another variation of an existing meal-product; it's ignored
        when ``meal_id`` is given — editing a meal never changes its
        grouping, which is instead carried forward from the existing row.
        """
        portions = portions or 1.0
        if meal_id:
            existing = self.get_food(meal_id)
            group_id = existing["group_id"] if existing else None
        total_grams = sum(float(c["grams"]) for c in components)
        totals = {k: 0.0 for k in NUTRIENT_KEYS}
        cost = 0.0
        cost_known = bool(components)
        for c in components:
            food = self.get_food(c["food_id"])
            if not food:
                cost_known = False
                continue
            factor = float(c["grams"]) / 100.0
            for k in NUTRIENT_KEYS:
                totals[k] += (food[k] or 0) * factor
            p100 = price_per_100g(food)
            if p100 is None:
                cost_known = False
            else:
                cost += p100 * factor
        per100 = {k: (totals[k] / total_grams * 100 if total_grams else 0)
                  for k in NUTRIENT_KEYS}
        # A meal's price is only meaningful if every ingredient has a known
        # price — otherwise it would silently understate the true cost.
        price = cost if cost_known else 0
        price_grams = total_grams if cost_known else 0
        data = {"name": name, "brand": "", "source": "meal", "product_id": "",
                "serving_grams": (total_grams / portions) if total_grams else 100,
                "serving_label": serving_label or "portion",
                "recipe_portions": portions,
                "image_path": image_path, "is_meal": 1, "group_id": group_id,
                "price": price, "price_grams": price_grams, **per100}
        mid = self.upsert_food(data, meal_id)
        self.db.execute("DELETE FROM meal_components WHERE meal_id = ?", (mid,))
        for c in components:
            self.db.execute(
                "INSERT INTO meal_components(meal_id, food_id, grams) VALUES(?,?,?)",
                (mid, c["food_id"], float(c["grams"])))
        return mid

    def recompute_meal(self, meal_id: int) -> None:
        """Refresh a meal's cached nutrition from its ingredients' current
        values, without touching its name, photo, or recipe. Clears ``stale``."""
        meal = self.get_food(meal_id)
        if not meal or not meal["is_meal"]:
            return
        components = self.meal_components(meal_id)
        self.save_meal(meal["name"], meal["image_path"], components, meal_id,
                       meal["serving_label"] or "portion",
                       portions=meal["recipe_portions"] or 1)

    def archive_food(self, food_id: int) -> None:
        self.db.execute("UPDATE foods SET archived = 1 WHERE id = ?", (food_id,))

    def set_standalone(self, food_id: int, standalone: bool) -> None:
        self.db.execute("UPDATE foods SET standalone = ? WHERE id = ?",
                        (int(standalone), food_id))

    # --- products (grouped variations) ----------------------------------------
    def create_product(self, name: str, food_id: int) -> int:
        """Turns an existing standalone food into a product's first
        (default) variation. Returns the new product's id."""
        cur = self.db.execute("INSERT INTO products(name) VALUES(?)", (name,))
        group_id = cur.lastrowid
        self.db.execute("UPDATE foods SET group_id = ? WHERE id = ?",
                        (group_id, food_id))
        self.db.execute("UPDATE products SET default_food_id = ? WHERE id = ?",
                        (food_id, group_id))
        return group_id

    def add_variation(self, group_id: int, data: dict) -> int:
        """Adds a new food as another variation of an existing product."""
        return self.upsert_food({**data, "group_id": group_id})

    def get_product(self, group_id: int) -> dict | None:
        return self.db.query_one("SELECT * FROM products WHERE id = ?", (group_id,))

    def rename_product(self, group_id: int, name: str) -> None:
        self.db.execute("UPDATE products SET name = ? WHERE id = ?",
                        (name, group_id))

    def set_default_variant(self, group_id: int, food_id: int) -> None:
        self.db.execute("UPDATE products SET default_food_id = ? WHERE id = ?",
                        (food_id, group_id))

    def product_variations(self, group_id: int,
                           include_archived: bool = False) -> list[dict]:
        """Every food belonging to a product, default variant first, then
        A-Z — used by the "which one?" pickers and the food-detail page's
        Variations section."""
        product = self.get_product(group_id)
        default_id = product["default_food_id"] if product else None
        clauses = ["group_id = ?"]
        if not include_archived:
            clauses.append("archived = 0")
        rows = self.db.query(
            f"""SELECT * FROM foods WHERE {' AND '.join(clauses)}
                ORDER BY name COLLATE NOCASE""", (group_id,))
        rows.sort(key=lambda r: r["id"] != default_id)
        return rows

    def archive_variation(self, food_id: int) -> None:
        """Archives a food that might be a product's variation, keeping the
        product consistent: promotes another variation to default if the
        one being removed was it, or archives the whole (now-empty) product
        if it was the last variation left. Behaves exactly like plain
        ``archive_food`` for an ordinary, ungrouped food."""
        food = self.get_food(food_id)
        self.archive_food(food_id)
        if not food or not food["group_id"]:
            return
        group_id = food["group_id"]
        remaining = self.product_variations(group_id)
        if not remaining:
            self.db.execute("UPDATE products SET archived = 1 WHERE id = ?",
                            (group_id,))
            return
        product = self.get_product(group_id)
        if product and product["default_food_id"] == food_id:
            self.set_default_variant(group_id, remaining[0]["id"])

    # --- log -----------------------------------------------------------------
    def add_entry(self, day: str, food_id: int, grams: float,
                  planned: bool = False) -> int:
        cur = self.db.execute(
            "INSERT INTO log_entries(day,food_id,grams,planned) VALUES(?,?,?,?)",
            (day, food_id, grams, int(planned)))
        return cur.lastrowid

    def mark_entry_actual(self, entry_id: int) -> None:
        """Converts a planned entry into a real one — the food was actually
        eaten, not just intended. A no-op for an entry that's already
        actual."""
        self.db.execute(
            "UPDATE log_entries SET planned = 0 WHERE id = ?", (entry_id,))

    def add_entry_with_components(self, day: str, food_id: int,
                                   components: list[dict],
                                   planned: bool = False) -> int:
        """Log a meal with this instance's ingredient amounts overridden —
        e.g. the same meal but with less/no tomato today. Leaves the saved
        recipe (meal_components) untouched."""
        total = sum(float(c["grams"]) for c in components)
        entry_id = self.add_entry(day, food_id, total, planned=planned)
        for c in components:
            self.db.execute(
                "INSERT INTO log_entry_components(entry_id, food_id, grams) "
                "VALUES(?,?,?)", (entry_id, c["food_id"], float(c["grams"])))
        return entry_id

    def entry_components(self, entry_id: int) -> list[dict]:
        return self.db.query(
            """SELECT lec.food_id, lec.grams, f.name, f.image_path,
                      p.name AS group_name
               FROM log_entry_components lec JOIN foods f ON f.id = lec.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE lec.entry_id = ? ORDER BY lec.id""", (entry_id,))

    def update_entry_components(self, entry_id: int, components: list[dict]) -> None:
        total = sum(float(c["grams"]) for c in components)
        self.db.execute("UPDATE log_entries SET grams=? WHERE id=?", (total, entry_id))
        self.db.execute("DELETE FROM log_entry_components WHERE entry_id=?", (entry_id,))
        for c in components:
            self.db.execute(
                "INSERT INTO log_entry_components(entry_id, food_id, grams) "
                "VALUES(?,?,?)", (entry_id, c["food_id"], float(c["grams"])))

    def clear_entry_components(self, entry_id: int) -> None:
        """Revert an entry back to the food's standard per-100g values."""
        self.db.execute("DELETE FROM log_entry_components WHERE entry_id=?", (entry_id,))

    def update_entry_grams(self, entry_id: int, grams: float) -> None:
        self.db.execute("UPDATE log_entries SET grams=? WHERE id=?", (grams, entry_id))

    def add_entry_with_nutrients(self, day: str, food_id: int, grams: float,
                                 per100: dict[str, float], name: str = "",
                                 planned: bool = False) -> int:
        """Log a product with this instance's nutrients overridden — e.g.
        this particular jar's label reads a bit different than usual.
        Leaves the food's own stored nutrients untouched. ``name``
        optionally renames just this entry (see set_entry_nutrients)."""
        entry_id = self.add_entry(day, food_id, grams, planned=planned)
        self.set_entry_nutrients(entry_id, per100, name)
        return entry_id

    def entry_nutrients(self, entry_id: int) -> dict | None:
        return self.db.query_one(
            "SELECT * FROM log_entry_nutrients WHERE entry_id=?", (entry_id,))

    def set_entry_nutrients(self, entry_id: int, per100: dict[str, float],
                            name: str = "") -> None:
        """``name`` optionally renames just this entry — e.g. logging
        different specific beers under one generic "Beer" product without a
        library entry each. '' means "use the food's own name"."""
        cols = ",".join(NUTRIENT_KEYS)
        placeholders = ",".join("?" for _ in NUTRIENT_KEYS)
        updates = ",".join(f"{k}=excluded.{k}" for k in NUTRIENT_KEYS)
        values = [float(per100.get(k, 0) or 0) for k in NUTRIENT_KEYS]
        self.db.execute(
            f"INSERT INTO log_entry_nutrients(entry_id,name,{cols}) "
            f"VALUES(?,?,{placeholders}) "
            f"ON CONFLICT(entry_id) DO UPDATE SET name=excluded.name,{updates}",
            (entry_id, (name or "").strip(), *values))

    def clear_entry_nutrients(self, entry_id: int) -> None:
        """Revert an entry back to the food's standard per-100g values."""
        self.db.execute("DELETE FROM log_entry_nutrients WHERE entry_id=?", (entry_id,))

    def delete_entry(self, entry_id: int) -> None:
        self.db.execute("DELETE FROM log_entries WHERE id=?", (entry_id,))

    def move_entry_to_day(self, entry_id: int, day: str) -> None:
        """Re-dates an entry — its components/nutrients stay keyed to the
        same entry_id, so they just come along for free."""
        self.db.execute("UPDATE log_entries SET day=? WHERE id=?", (day, entry_id))

    def copy_entry_to_day(self, entry_id: int, day: str) -> int:
        """Duplicates an entry onto another day, carrying along any
        per-instance ingredient/nutrient overrides."""
        row = self.db.query_one(
            "SELECT food_id, grams, planned FROM log_entries WHERE id=?",
            (entry_id,))
        new_id = self.add_entry(day, row["food_id"], row["grams"],
                                planned=bool(row["planned"]))
        for c in self.entry_components(entry_id):
            self.db.execute(
                "INSERT INTO log_entry_components(entry_id, food_id, grams) "
                "VALUES(?,?,?)", (new_id, c["food_id"], c["grams"]))
        nutrients = self.entry_nutrients(entry_id)
        if nutrients:
            self.set_entry_nutrients(new_id, nutrients, nutrients.get("name") or "")
        return new_id

    @staticmethod
    def _override_ctes() -> str:
        """CTEs totalling each entry's per-instance overrides (if any) — a
        meal's ingredient tweaks, or a product's direct nutrient tweak — so
        either can be swapped in wherever a plain food/grams total is
        computed. The two are mutually exclusive in practice (only meals get
        ingredient overrides, only non-meals get nutrient overrides)."""
        comp_sums = ",".join(f"SUM(cf.{k} * lec.grams / 100.0) AS {k}"
                             for k in NUTRIENT_KEYS)
        nut_sums = ",".join(f"len.{k} * le.grams / 100.0 AS {k}" for k in NUTRIENT_KEYS)
        return (f"WITH comp_totals AS ("
                f"SELECT lec.entry_id, {comp_sums} "
                f"FROM log_entry_components lec JOIN foods cf ON cf.id = lec.food_id "
                f"GROUP BY lec.entry_id), "
                f"nutrient_totals AS ("
                f"SELECT len.entry_id, len.name AS override_name, {nut_sums} "
                f"FROM log_entry_nutrients len "
                f"JOIN log_entries le ON le.id = len.entry_id)")

    def entries_for_day(self, day: str, include_planned: bool = False) -> list[dict]:
        """Log rows for a day with the food joined and per-entry nutrient
        totals. An entry with per-instance ingredient or nutrient overrides
        is totalled from those instead of the food's standard per-100g
        values.

        A planned entry (see log_entries.planned) is excluded by default,
        same as every other totals/streak/pattern query — it isn't real
        intake yet. Pass include_planned=True (the Today page does, to
        render both groups) to get those too, each row carrying its
        ``planned`` flag."""
        coalesced = ",".join(
            f"COALESCE(ct.{k}, nt.{k}, f.{k} * e.grams / 100.0) AS {k}"
            for k in NUTRIENT_KEYS)
        where_extra = "" if include_planned else " AND e.planned = 0"
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.id AS entry_id, e.grams, e.food_id, e.planned, f.is_meal,
                       f.group_id,
                       (ct.entry_id IS NOT NULL) AS customized,
                       (nt.entry_id IS NOT NULL) AS nutrients_customized,
                       COALESCE(NULLIF(nt.override_name, ''), f.name) AS name,
                       f.brand, f.serving_grams, f.serving_label,
                       f.image_path, p.name AS group_name, {coalesced}
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN products p ON p.id = f.group_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day = ?{where_extra} ORDER BY e.created_at""",
            (day,))

    def entries_for_range(self, start: str, end: str) -> list[dict]:
        """Like entries_for_day, but across a day range: every entry's day,
        food, and per-entry nutrient totals, newest day first (chronological
        within a day) — the raw material for a scrollable diary view."""
        coalesced = ",".join(
            f"COALESCE(ct.{k}, nt.{k}, f.{k} * e.grams / 100.0) AS {k}"
            for k in NUTRIENT_KEYS)
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.day, e.id AS entry_id, e.grams, e.food_id, f.is_meal,
                       f.is_estimate, f.is_custom, f.group_id,
                       (ct.entry_id IS NOT NULL) AS customized,
                       (nt.entry_id IS NOT NULL) AS nutrients_customized,
                       COALESCE(NULLIF(nt.override_name, ''), f.name) AS name,
                       f.brand, f.serving_grams, f.serving_label,
                       f.image_path, p.name AS group_name, {coalesced}
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN products p ON p.id = f.group_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day BETWEEN ? AND ? AND e.planned = 0
                ORDER BY e.day DESC, e.created_at ASC""",
            (start, end))

    def recent_log_days(self, on_or_before: str, limit: int) -> list[str]:
        """Up to ``limit`` most recent days (on or before ``on_or_before``)
        that have any actual (non-planned) log entries, newest first — lets
        a caller page a diary feed backward in time one batch at a time
        without stepping day-by-day through calendar gaps where nothing was
        logged."""
        rows = self.db.query(
            "SELECT DISTINCT day FROM log_entries "
            "WHERE day <= ? AND planned = 0 "
            "ORDER BY day DESC LIMIT ?", (on_or_before, limit))
        return [r["day"] for r in rows]

    def first_log_day(self) -> str | None:
        """The earliest day with any actual (non-planned) log entry, or None
        if nothing has been logged yet — where an all-history view starts."""
        row = self.db.query_one(
            "SELECT MIN(day) AS day FROM log_entries WHERE planned = 0")
        return row["day"] if row else None

    def totals_for_day(self, day: str) -> dict[str, float]:
        sums = ",".join(
            f"COALESCE(SUM(COALESCE(ct.{k}, nt.{k}, f.{k} * e.grams / 100.0)),0) AS {k}"
            for k in NUTRIENT_KEYS)
        row = self.db.query_one(
            f"""{self._override_ctes()}
                SELECT {sums} FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day = ? AND e.planned = 0""", (day,))
        return {k: (row[k] if row else 0.0) for k in NUTRIENT_KEYS}

    def daily_totals_range(self, start: str, end: str) -> list[dict]:
        sums = ",".join(
            f"COALESCE(SUM(COALESCE(ct.{k}, nt.{k}, f.{k} * e.grams / 100.0)),0) AS {k}"
            for k in NUTRIENT_KEYS)
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.day, {sums} FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day BETWEEN ? AND ? AND e.planned = 0
                GROUP BY e.day ORDER BY e.day""",
            (start, end))

    def daily_cost_range(self, start: str, end: str) -> list[dict]:
        """[{day, cost, priced_kcal, priced_protein, unpriced_kcal,
        unpriced_protein, unpriced_foods}, ...] for days with at least one
        log entry.

        Priced per base product (see ``expanded_entries``): a meal is split
        into its ingredients, so one unpriced ingredient doesn't drop the
        price of the rest. ``cost`` sums the products with a known price
        and ``priced_kcal``/``priced_protein`` what they supplied; the
        ``unpriced_*`` fields total the rest, and ``unpriced_foods`` holds
        those products' ids. The caller decides how to account for the
        unpriced part (Trends estimates it at the average price per kcal);
        nothing here pretends it was free."""
        by_day: dict[str, dict] = {}
        for x in self.expanded_entries(start, end):
            d = by_day.setdefault(x["day"], {
                "day": x["day"], "cost": 0.0, "priced_kcal": 0.0,
                "priced_protein": 0.0, "unpriced_kcal": 0.0,
                "unpriced_protein": 0.0, "unpriced_foods": set()})
            g = x["grams"] / 100.0
            kcal = (x["per100"]["energy_kcal"] or 0) * g
            protein = (x["per100"]["protein_g"] or 0) * g
            p100 = price_per_100g(x["food"])
            if p100 is None:
                d["unpriced_kcal"] += kcal
                d["unpriced_protein"] += protein
                d["unpriced_foods"].add(x["food"]["id"])
            else:
                d["cost"] += p100 * g
                d["priced_kcal"] += kcal
                d["priced_protein"] += protein
        return sorted(by_day.values(), key=lambda d: d["day"])

    def product_cost_breakdown(self, start: str, end: str) -> dict[int, float]:
        """{food_id: cost} for each top-level logged food (not decomposed
        into meal ingredients — same per-entry-food simplification as
        ``daily_cost_range``) with a known price, across a day range."""
        rows = self.db.query(
            """SELECT e.food_id, e.grams, f.price, f.price_grams
               FROM log_entries e JOIN foods f ON f.id = e.food_id
               WHERE e.day BETWEEN ? AND ? AND e.planned = 0""", (start, end))
        totals: dict[int, float] = {}
        for r in rows:
            p100 = price_per_100g(r)
            if p100 is None:
                continue
            totals[r["food_id"]] = totals.get(r["food_id"], 0.0) + p100 * r["grams"] / 100.0
        return totals

    def popular_foods(self, limit: int = 6, days: int = 30) -> list[dict]:
        """Foods eaten on the most distinct days in the last ``days`` days
        (a food logged several times in one day still only counts once, so
        it can't out-rank foods actually eaten more often)."""
        since = (date.today() - timedelta(days=days)).isoformat()
        return self.db.query(
            """SELECT f.*, p.name AS group_name, COUNT(DISTINCT e.day) AS log_count
               FROM log_entries e JOIN foods f ON f.id = e.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE e.day >= ? AND e.planned = 0 AND f.archived = 0
               GROUP BY f.id
               ORDER BY log_count DESC, f.name COLLATE NOCASE
               LIMIT ?""", (since, limit))

    def food_consumption_grams(self, food_id: int, start: str, end: str) -> float:
        """Total grams of this specific food actually eaten within a day
        range (inclusive) — counting it whether logged directly, via a
        meal's per-day override that still includes it, or via a meal's
        saved recipe scaled to the amount actually logged that day. Same
        "does this entry really contain the food" expansion as
        ``product_nutrient_breakdown``, just returning raw grams for one
        food instead of a nutrient total for every product."""
        entries = self.db.query(
            "SELECT id, day, food_id, grams FROM log_entries "
            "WHERE day BETWEEN ? AND ? AND planned = 0", (start, end))
        total = 0.0
        for e in entries:
            if e["food_id"] == food_id:
                total += e["grams"]
                continue
            f = self.get_food(e["food_id"])
            if not f or not f["is_meal"]:
                continue
            overrides = self.entry_components(e["id"])
            if overrides:
                comps = [(c["food_id"], c["grams"]) for c in overrides]
            else:
                recipe = self.meal_components(e["food_id"])
                recipe_total = sum(c["grams"] for c in recipe) or 1.0
                scale = e["grams"] / recipe_total
                comps = [(c["food_id"], c["grams"] * scale) for c in recipe]
            total += sum(g for cid, g in comps if cid == food_id)
        return total

    def food_log_stats(self, food_id: int) -> dict:
        """How often/recently a food has been eaten: last day eaten, and
        counts of distinct days eaten on for the last week/month/year plus
        all-time (eating it several times in one day still only counts as
        one "time eaten" that day) — plus, for each of those same periods,
        the total grams actually eaten (``total_grams``, see
        ``food_consumption_grams``) and the average per *logged* day
        (``avg_grams``): the total divided by however many days in the
        period had anything at all logged (``log_summary``), not the
        period's full calendar length — a week where you only tracked 3
        days should average over those 3, not silently count the other 4
        as "0 eaten" days you never actually recorded. Still not "how big a
        serving is when you do" — a day with nothing logged doesn't count,
        but a logged day where you skipped this food still costs a 0. The
        "all" period runs from the first day *anything* was ever logged —
        not this food's own first day, which would make a food you just
        started eating average as if you'd had it every single tracked day
        (span of 1, so avg == total) instead of reflecting how rarely it
        actually comes up relative to your whole history.

        Counts an entry not just when it directly logs this food, but also
        when it logs a meal that actually contained it that day: either a
        per-entry override (log_entry_components) that still includes it, or
        — when that entry has no override at all — the meal's saved recipe
        (meal_components). An override that drops the product means it
        wasn't there that day, so it correctly doesn't count."""
        today = date.today()
        match = (
            "(e.food_id = ? "
            "OR EXISTS (SELECT 1 FROM log_entry_components lec "
            "WHERE lec.entry_id = e.id AND lec.food_id = ? AND lec.grams > 0) "
            "OR (NOT EXISTS (SELECT 1 FROM log_entry_components lec2 "
            "WHERE lec2.entry_id = e.id) "
            "AND EXISTS (SELECT 1 FROM meal_components mc "
            "WHERE mc.meal_id = e.food_id AND mc.food_id = ? AND mc.grams > 0)))"
        )
        params = (food_id, food_id, food_id)

        row = self.db.query_one(
            f"SELECT MAX(e.day) AS last_day, COUNT(DISTINCT e.day) AS total "
            f"FROM log_entries e WHERE {match} AND e.planned = 0", params)

        def count_since(days: int) -> int:
            since = (today - timedelta(days=days)).isoformat()
            r = self.db.query_one(
                f"SELECT COUNT(DISTINCT e.day) AS c FROM log_entries e "
                f"WHERE {match} AND e.planned = 0 AND e.day >= ?",
                (*params, since))
            return r["c"] if r else 0

        def grams_since(since: date) -> tuple[float, float]:
            """(total, average per logged day) for the period from
            ``since`` through today, inclusive both ends."""
            end = today.isoformat()
            total = self.food_consumption_grams(food_id, since.isoformat(), end)
            logged_days = self.log_summary(since.isoformat(), end)["days"]
            return total, (total / logged_days if logged_days > 0 else 0.0)

        overall_first = self.db.query_one(
            "SELECT MIN(day) AS d FROM log_entries WHERE planned = 0")
        periods = {
            "week": today - timedelta(days=7),
            "month": today - timedelta(days=30),
            "year": today - timedelta(days=365),
            "all": (date.fromisoformat(overall_first["d"])
                   if overall_first and overall_first["d"] else None),
        }
        total_grams: dict[str, float] = {}
        avg_grams: dict[str, float] = {}
        for key, since in periods.items():
            total_grams[key], avg_grams[key] = (
                grams_since(since) if since is not None else (0.0, 0.0))

        return {
            "last_day": row["last_day"] if row else None,
            "total": row["total"] if row else 0,
            "week": count_since(7), "month": count_since(30),
            "year": count_since(365),
            "total_grams": total_grams, "avg_grams": avg_grams,
        }

    def log_summary(self, start: str, end: str) -> dict:
        """Entry count and number of distinct days with at least one entry,
        for the log within a day range (inclusive)."""
        row = self.db.query_one(
            "SELECT COUNT(*) AS entries, COUNT(DISTINCT day) AS days "
            "FROM log_entries WHERE day BETWEEN ? AND ? AND planned = 0",
            (start, end))
        return {"entries": row["entries"] if row else 0,
                "days": row["days"] if row else 0}

    def logging_streak(self) -> dict:
        """The current consecutive-day logging streak — a run of days each
        with at least one entry, ending today or yesterday. Today not being
        logged yet doesn't break the streak until the day is actually over,
        so it stays intact while you still have time to log. Also returns
        the longest streak on record, for a bit of extra motivation once
        the current one ends."""
        days = {r["day"] for r in
               self.db.query(
                   "SELECT DISTINCT day FROM log_entries WHERE planned = 0")}
        if not days:
            return {"current": 0, "logged_today": False, "best": 0}
        today = date.today()
        logged_today = today.isoformat() in days
        cursor = today if logged_today else today - timedelta(days=1)
        current = 0
        while cursor.isoformat() in days:
            current += 1
            cursor -= timedelta(days=1)
        best, run, prev = current, 0, None
        for d in sorted(days):
            dd = date.fromisoformat(d)
            run = run + 1 if prev is not None and (dd - prev).days == 1 else 1
            prev = dd
            best = max(best, run)
        return {"current": current, "logged_today": logged_today, "best": best}

    def alcohol_streaks(self, start: str, end: str) -> dict:
        """Like ``logging_streak``, but a day only extends the run if it was
        both logged AND alcohol-free — an unlogged day breaks the streak
        rather than counting as dry, since no log isn't evidence of no
        drinking. A day stays "dry" below ``DRINKING_DAY_MIN_G`` (e.g. a
        single alcohol-free beer), matching every other "drinking day"
        notion on the Alcohol page. Scoped to ``start``..``end`` like every
        other stat on the Alcohol page, so "current"/"longest" both mean
        "within the selected range" — pass an early ``start`` (the "All
        time" chip does) to get the true all-time streak."""
        rows = self.daily_totals_range(start, end)
        by_day = {r["day"]: (r["alcohol_g"] or 0) for r in rows}
        if not by_day:
            return {"current": 0, "best": 0}
        today = date.today()
        today_iso = today.isoformat()
        cursor = today if today_iso in by_day else today - timedelta(days=1)
        current = 0
        while (cursor.isoformat() in by_day
              and by_day[cursor.isoformat()] < DRINKING_DAY_MIN_G):
            current += 1
            cursor -= timedelta(days=1)
        best, run, prev = current, 0, None
        for d in sorted(by_day):
            dd = date.fromisoformat(d)
            dry = by_day[d] < DRINKING_DAY_MIN_G
            run = (run + 1 if dry and prev is not None and (dd - prev).days == 1
                  else 1 if dry else 0)
            prev = dd
            best = max(best, run)
        return {"current": current, "best": best}

    def consumption_counts(self, start: str, end: str) -> list[dict]:
        """[{id, name, group_name, image_path, is_meal, times, last_day}, ...]
        of every food effectively eaten in a day range (inclusive),
        most-eaten first. ``times`` counts distinct days, not entries — eating
        a food several times in one day still only counts as one "time
        eaten" that day.

        Mirrors ``food_log_stats``'s notion of "effectively eaten" but for
        every food at once: a log entry always counts for its own food (a
        product logged directly, or a meal logged as a whole), a meal entry
        with no per-day override also counts for each ingredient in its
        saved recipe (meal_components), and a meal entry WITH an override
        counts for each ingredient still present that day instead."""
        rows = self.db.query(
            f"""WITH override_present AS (
                    SELECT DISTINCT entry_id FROM log_entry_components
                ),
                effective AS (
                    SELECT e.id AS entry_id, e.food_id AS product_id
                    FROM log_entries e
                    WHERE e.day BETWEEN ? AND ? AND e.planned = 0

                    UNION ALL

                    SELECT e.id, mc.food_id
                    FROM log_entries e
                    JOIN foods f ON f.id = e.food_id AND f.is_meal = 1
                    LEFT JOIN override_present op ON op.entry_id = e.id
                    JOIN meal_components mc
                         ON mc.meal_id = e.food_id AND mc.grams > 0
                    WHERE op.entry_id IS NULL AND e.day BETWEEN ? AND ?
                          AND e.planned = 0

                    UNION ALL

                    SELECT e.id, lec.food_id
                    FROM log_entries e
                    JOIN log_entry_components lec ON lec.entry_id = e.id
                    WHERE lec.grams > 0 AND e.day BETWEEN ? AND ?
                          AND e.planned = 0
                )
                SELECT f.id, f.name, f.image_path, f.is_meal, p.name AS group_name,
                       COUNT(DISTINCT e2.day) AS times, MAX(e2.day) AS last_day
                FROM effective eff
                JOIN foods f ON f.id = eff.product_id
                LEFT JOIN products p ON p.id = f.group_id
                JOIN log_entries e2 ON e2.id = eff.entry_id
                WHERE f.archived = 0
                GROUP BY f.id
                ORDER BY times DESC, f.name COLLATE NOCASE""",
            (start, end, start, end, start, end))
        return rows

    def meal_component_pairs(self) -> list[dict]:
        """[{meal_id, food_id}, ...] for every saved meal recipe — the raw
        membership data behind ``meal_components``, for callers that need
        the whole map at once rather than one meal at a time."""
        return self.db.query("SELECT meal_id, food_id FROM meal_components")

    def expanded_entries(self, start: str, end: str) -> list[dict]:
        """Every actual log entry in a day range (inclusive), broken down
        into the base products it was made of: one row per (entry,
        product) with ``food`` (the product's row, incl. group_name),
        ``day``, ``meal`` (the meal's row it was eaten as part of, or None when
        eaten on its own), ``grams`` of that product, and ``per100`` — its
        nutrients per 100 g, which for a product logged with tweaked
        nutrients is that entry's override (falling back per nutrient to
        the food's own value, same as the day totals). Meals expand into
        the day's ingredient override if present, else the saved recipe
        scaled to the amount actually logged."""
        entries = self.db.query(
            "SELECT id, day, food_id, grams FROM log_entries "
            "WHERE day BETWEEN ? AND ? AND planned = 0", (start, end))
        overrides = {r["entry_id"]: r for r in self.db.query(
            """SELECT len.* FROM log_entry_nutrients len
               JOIN log_entries e ON e.id = len.entry_id
               WHERE e.day BETWEEN ? AND ? AND e.planned = 0""", (start, end))}
        cache: dict[int, dict | None] = {}

        def food(fid: int) -> dict | None:
            if fid not in cache:
                cache[fid] = self.get_food(fid)
            return cache[fid]

        out: list[dict] = []
        for e in entries:
            f = food(e["food_id"])
            if not f:
                continue
            if not f["is_meal"]:
                ov = overrides.get(e["id"])
                per100 = ({k: (ov[k] if ov[k] is not None else f[k])
                           for k in NUTRIENT_KEYS} if ov else f)
                out.append({"food": f, "day": e["day"], "meal": None,
                            "grams": e["grams"], "per100": per100})
                continue
            comps = self.entry_components(e["id"])
            if comps:
                parts = [(c["food_id"], c["grams"]) for c in comps]
            else:
                recipe = self.meal_components(e["food_id"])
                recipe_total = sum(c["grams"] for c in recipe) or 1.0
                scale = e["grams"] / recipe_total
                parts = [(c["food_id"], c["grams"] * scale) for c in recipe]
            for cid, grams in parts:
                cf = food(cid)
                if cf:
                    out.append({"food": cf, "day": e["day"], "meal": f,
                                "grams": grams, "per100": cf})
        return out

    def product_nutrient_breakdown(self, start: str, end: str,
                                   nutrient_key: str) -> dict[int, float]:
        """{food_id: amount} of ``nutrient_key`` contributed by each base
        product across all log entries in a day range (inclusive), with
        meals expanded into their ingredients (see ``expanded_entries``).
        Meals never appear as a key themselves, only the products that make
        them up, so a product's contribution counts whether it was eaten on
        its own or folded into a meal."""
        totals: dict[int, float] = {}
        for x in self.expanded_entries(start, end):
            fid = x["food"]["id"]
            totals[fid] = (totals.get(fid, 0.0) +
                           (x["per100"][nutrient_key] or 0) * x["grams"] / 100.0)
        return totals

    def expand_to_products(self, items: list[dict]) -> list[dict]:
        """[{food_id, name, image_path, <nutrient_key>: value, ...}, ...] for
        the underlying base products behind ``items`` (each a dict with
        food_id, grams, and optionally entry_id) — a meal expands into its
        effective ingredients (a day's per-instance override if entry_id is
        given and has one, else its saved recipe, scaled to the amount
        logged), a product passes through unchanged. Rows aren't merged
        across items — feed the result to ``nutrient_breakdown`` (ui.py) to
        group and sum per product."""
        rows = []
        for it in items:
            f = self.get_food(it["food_id"])
            if not f:
                continue
            if f["is_meal"]:
                overrides = (self.entry_components(it["entry_id"])
                            if it.get("entry_id") is not None else [])
                if overrides:
                    comps = [(c["food_id"], c["grams"]) for c in overrides]
                else:
                    recipe = self.meal_components(it["food_id"])
                    recipe_total = sum(c["grams"] for c in recipe) or 1.0
                    scale = it["grams"] / recipe_total
                    comps = [(c["food_id"], c["grams"] * scale) for c in recipe]
            else:
                comps = [(it["food_id"], it["grams"])]
            for cid, cgrams in comps:
                cf = self.get_food(cid)
                if not cf:
                    continue
                row = {"food_id": cid, "name": variation_label(cf),
                      "image_path": cf["image_path"], "group_id": cf["group_id"],
                      "group_name": cf["group_name"]}
                for k in NUTRIENT_KEYS:
                    row[k] = (cf[k] or 0) * cgrams / 100.0
                rows.append(row)
        return rows

    # --- saved plans -----------------------------------------------------
    def save_plan(self, name: str, items: list[dict],
                 grade: float | None) -> int:
        """Save a Plan a day draft ([{food_id, grams, comps?, nutrients?},
        ...]) under ``name`` with its day grade at save time, so it can be
        revisited later. ``comps`` (a meal's picked ingredient amounts) or
        ``nutrients`` (a product's picked per-100g override) is carried
        along per item, same as a logged entry's own tweak, so reloading the
        plan doesn't silently fall back to the food's standard values."""
        cur = self.db.execute(
            "INSERT INTO saved_plans(name, grade) VALUES(?,?)", (name, grade))
        plan_id = cur.lastrowid
        for it in items:
            item_cur = self.db.execute(
                "INSERT INTO saved_plan_items(plan_id, food_id, grams) "
                "VALUES(?,?,?)", (plan_id, it["food_id"], float(it["grams"])))
            item_id = item_cur.lastrowid
            if it.get("comps"):
                for c in it["comps"]:
                    self.db.execute(
                        "INSERT INTO saved_plan_item_components"
                        "(item_id, food_id, grams) VALUES(?,?,?)",
                        (item_id, c["food_id"], float(c["grams"])))
            elif it.get("nutrients"):
                cols = ",".join(NUTRIENT_KEYS)
                placeholders = ",".join("?" for _ in NUTRIENT_KEYS)
                values = [float(it["nutrients"].get(k, 0) or 0)
                         for k in NUTRIENT_KEYS]
                self.db.execute(
                    f"INSERT INTO saved_plan_item_nutrients(item_id,{cols}) "
                    f"VALUES(?,{placeholders})", (item_id, *values))
        return plan_id

    def saved_plans(self) -> list[dict]:
        """Every saved plan, best grade first — ungraded plans (no goal was
        enabled at save time) sort last, newest first within a tie."""
        return self.db.query(
            """SELECT * FROM saved_plans
               ORDER BY grade IS NULL, grade DESC, created_at DESC""")

    def get_saved_plan(self, plan_id: int) -> dict | None:
        return self.db.query_one(
            "SELECT * FROM saved_plans WHERE id = ?", (plan_id,))

    def saved_plan_items(self, plan_id: int) -> list[dict]:
        return self.db.query(
            """SELECT spi.id AS item_id, spi.food_id, spi.grams, f.name,
                      f.image_path,
                      (spic.item_id IS NOT NULL) AS customized,
                      (spin.item_id IS NOT NULL) AS nutrients_customized
               FROM saved_plan_items spi JOIN foods f ON f.id = spi.food_id
               LEFT JOIN (SELECT DISTINCT item_id FROM saved_plan_item_components)
                      spic ON spic.item_id = spi.id
               LEFT JOIN saved_plan_item_nutrients spin ON spin.item_id = spi.id
               WHERE spi.plan_id = ? ORDER BY spi.id""", (plan_id,))

    def saved_plan_item_components(self, item_id: int) -> list[dict]:
        return self.db.query(
            """SELECT spic.food_id, spic.grams, f.name, f.image_path,
                      p.name AS group_name
               FROM saved_plan_item_components spic
               JOIN foods f ON f.id = spic.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE spic.item_id = ? ORDER BY spic.id""", (item_id,))

    def saved_plan_item_nutrients(self, item_id: int) -> dict | None:
        return self.db.query_one(
            "SELECT * FROM saved_plan_item_nutrients WHERE item_id=?",
            (item_id,))

    def saved_plan_top_kcal(self, plan_id: int, limit: int = 5) -> list[dict]:
        """The plan's foods with the highest total kcal contribution
        (per-100g energy_kcal * grams), highest first — a quick visual
        summary of what a saved plan is mostly made of."""
        return self.db.query(
            """SELECT spi.food_id, f.name, f.image_path, p.name AS group_name,
                      (f.energy_kcal * spi.grams / 100.0) AS kcal
               FROM saved_plan_items spi JOIN foods f ON f.id = spi.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE spi.plan_id = ?
               ORDER BY kcal DESC LIMIT ?""", (plan_id, limit))

    def delete_saved_plan(self, plan_id: int) -> None:
        self.db.execute("DELETE FROM saved_plans WHERE id = ?", (plan_id,))


def today_iso() -> str:
    return date.today().isoformat()
