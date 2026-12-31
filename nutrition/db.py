"""Nutrition data layer: food library, daily log, and goals.

Foods store each nutrient *per 100 g/ml*. A log entry references a food plus an
amount in grams, so tweaking a portion ("a bit more cheese today") is just
changing the grams — no need to duplicate the food.

The SQL here runs on both SQLite (the local default) and Postgres, through the
small ``Database`` wrapper in ``core/db.py``; keep it to what both understand
(see "Known pitfalls" in CLAUDE.md). The tables themselves are described in
``schema.py`` and created by the Alembic migrations in ``migrations/``.
"""
from __future__ import annotations

import json
import functools
import mimetypes
import secrets
import threading
import uuid
from datetime import date, datetime, timedelta, timezone

import requests

from nutrition import bloodalcohol, clock, garmin, mealchoice, reps, schema, storage
from nutrition.core import config
from nutrition.core.db import Database, upgrade

from .nutrients import (BY_KEY, DRINKING_DAY_MIN_G, NUTRIENT_KEYS, NUTRIENTS,
                        REFERENCE_KCAL, SALT_SLACK_MG, SODIUM_MG_PER_SALT_G, THRESHOLDS,
                        goal_scale, goal_units, salt_and_sodium, salt_differs)

_IMAGE_FETCH_TIMEOUT = 8.0
_IMAGE_UA = "PersonalHub-Nutrition/0.1 (personal project)"

# Counts the saves that kept a photo as a web address (its download failed),
# so the next page lets the browser fetch it (ui.keep_web_photos).
web_photos_kept = 0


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
    """Fetch a remote food photo into photo storage and return its
    name, or None if the fetch failed — the caller should keep the
    original URL in that case rather than lose the image entirely."""
    local = local_image_filename(url)
    if local and storage.photos.exists(local):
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
    return storage.photos.save(r.content, ext)


def _now() -> str:
    """The current UTC time as 'YYYY-MM-DD HH:MM:SS' — the text format the
    ``created_at`` columns have always held."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _nocase(text: str | None) -> str:
    """Sort key for a case-insensitive A-Z order that is the same on every
    database: only A-Z are folded, like SQLite's NOCASE. (Sorting names in
    SQL would follow each database's own collation rules.)"""
    return (text or "").translate(_ASCII_LOWER)


_ASCII_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def display_name(food: dict) -> str:
    """The name to show when browsing/picking a *product* — its product
    name ("Bier") if it has one (see ``NutritionDB.foods``), otherwise its
    own name. No variation has been chosen yet at this point (a search
    result, a library card), so the variation-specific name would be
    misleading here. Once a specific variation is what's being shown (a
    logged entry, a meal ingredient, a picked plan item), use
    ``variation_label`` instead. A variation that a search found by its own
    name (``variation_hit``, see ``foodsearch.rank``) is that specific one,
    so it shows as ``variation_label``."""
    if food.get("variation_hit"):
        return variation_label(food)
    return food.get("group_name") or food["name"]


def variation_label(food: dict) -> str:
    """The name to show for a *specific, already-chosen* food — "Bier -
    Inedit (Wit)" for a grouped food (product name, then its own variation
    name), otherwise just its own name. Used for logged entries, meal
    ingredients, and picked plan items; see ``display_name`` for picking a
    product in the first place, before any variation is chosen."""
    group_name = food.get("group_name")
    return f'{group_name} - {food["name"]}' if group_name else food["name"]


MAX_ICON = 16     # characters: one emoji, flags and joined ones included


def clean_icon(value) -> str:
    """A food's tile emoji as stored: trimmed, no letters or digits (that is
    what the initial is for), at most MAX_ICON characters; "" for none."""
    text = "" if value is None else str(value).strip()
    if not text or len(text) > MAX_ICON or any(ch.isalnum() for ch in text):
        return ""
    return text


def price_per_100g(food: dict) -> float | None:
    """What 100 g/ml of this food costs, or None if no price is on file."""
    grams = food.get("price_grams") or 0
    price = food.get("price") or 0
    if grams > 0 and price > 0:
        return price / grams * 100
    return None


# --- changing a food: every day, or from a day on ------------------------------
# The columns a logged day's numbers are made of: what a change "from today"
# keeps as it was for the days before (see NutritionDB._freeze_before).
VALUE_COLS = (*NUTRIENT_KEYS, "price", "price_grams")


def _same(a, b) -> bool:
    """Two stored numbers are the same value. A food form shows a number to
    six digits and converts per-serving values back to per 100 g, so saving
    an untouched form can move a value by a hair; that is not a change."""
    a, b = float(a or 0), float(b or 0)
    return abs(a - b) <= 1e-6 + 1e-4 * max(abs(a), abs(b))


def values_differ(old: dict, new: dict) -> bool:
    """Whether ``new`` (a food form's data) changes any of ``old``'s nutrients
    or its price, the numbers logged days are totalled from."""
    return any(not _same(old.get(k), new.get(k)) for k in VALUE_COLS)


def _salt_and_sodium(new: dict, old: dict | None) -> dict:
    """Salt and sodium as ``upsert_food`` saves them: always one value
    (``nutrients.salt_and_sodium``). In an update (``old``) the one that was
    changed counts. When neither was, both stay as they are: two that differ
    are for Jesse to settle (``salt_to_check``), not for a save of something
    else to paper over."""
    salt, sodium = new["salt_g"], new["sodium_mg"]
    if old:
        same_salt, same_sodium = _same(old["salt_g"], salt), _same(old["sodium_mg"], sodium)
        if same_salt and same_sodium:
            return {}
        if same_salt:
            salt = 0.0                    # only sodium was changed: salt follows it
        elif same_sodium:
            sodium = 0.0                  # only salt was: also when it became 0
    return salt_and_sodium(salt, sodium)


def recipe_differs(old: list[dict], new: list[dict]) -> bool:
    """Whether a meal's ingredients (``[{food_id, grams}, ...]``) changed:
    another ingredient or another amount. The order does not matter."""
    def parts(comps):
        out: dict[int, float] = {}
        for c in comps:
            out[int(c["food_id"])] = out.get(int(c["food_id"]), 0.0) + float(c["grams"] or 0)
        return out
    a, b = parts(old), parts(new)
    return set(a) != set(b) or any(not _same(a[k], b[k]) for k in a)


def _override_values(per100: dict) -> list[float]:
    """One entry's own nutrients in the order of ``NUTRIENT_KEYS``, as saved:
    salt and sodium as one value."""
    row = {k: float(per100.get(k, 0) or 0) for k in NUTRIENT_KEYS}
    row.update(salt_and_sodium(row["salt_g"], row["sodium_mg"]))
    return [row[k] for k in NUTRIENT_KEYS]


def _clean_extras(option_food_id: int, extras) -> list[dict]:
    """What comes along with one option of a meal ingredient, as it is saved
    (see ``save_meal``): ``[{food_id, grams}]`` without the option itself,
    without a second one of the same food, and only with grams above 0."""
    seen = {int(option_food_id)}
    out = []
    for x in extras or ():
        food_id, grams = int(x["food_id"]), float(x.get("grams") or 0)
        if food_id in seen or grams <= 0:
            continue
        seen.add(food_id)
        out.append({"food_id": food_id, "grams": round(grams, 1)})
    return out


# How long the name of an ingredient with choices ("Beleg") can be.
LABEL_LENGTH = 40


# As ``from_day``: every day there is, planned ones too, keeps what it had.
_AFTER_ALL_DAYS = "9999-12-31"


def _clean_choices(component: dict) -> list[dict]:
    """A meal ingredient's choices as they are saved (see ``save_meal``):
    ``[{food_id, grams, extras}]`` without the ingredient itself, without a
    second one of the same food, and only with grams above 0; each with its
    extras cleaned (``_clean_extras``)."""
    seen = {int(component["food_id"])}
    out = []
    for ch in component.get("choices") or ():
        food_id, grams = int(ch["food_id"]), float(ch.get("grams") or 0)
        if food_id in seen or grams <= 0:
            continue
        seen.add(food_id)
        out.append({"food_id": food_id, "grams": round(grams, 1),
                    "extras": _clean_extras(food_id, ch.get("extras"))})
    return out


def base_food(row: dict) -> dict:
    """The row as the food it is a version of: an earlier version of a food
    (``version_of`` set) has that food's id, so whatever is counted per food
    counts it with the food, while its values stay the earlier ones. The
    version's own id is kept in ``version_id``. Any other row as it is."""
    if row.get("version_of"):
        return {**row, "id": row["version_of"], "version_id": row["id"]}
    return row


def _meal_values(parts: list[tuple[dict | None, float]]) -> dict:
    """A meal's per-100 g nutrients and its price, from its ingredients:
    ``[(food row or None, grams), ...]``. The price is only known when every
    ingredient's is (otherwise it would understate the cost): else 0."""
    total_grams = sum(float(g) for _f, g in parts)
    totals = {k: 0.0 for k in NUTRIENT_KEYS}
    cost = 0.0
    cost_known = bool(parts)
    for food, grams in parts:
        if not food:
            cost_known = False
            continue
        factor = float(grams) / 100.0
        for k in NUTRIENT_KEYS:
            totals[k] += (food[k] or 0) * factor
        p100 = price_per_100g(food)
        if p100 is None:
            cost_known = False
        else:
            cost += p100 * factor
    per100 = {k: (totals[k] / total_grams * 100 if total_grams else 0)
              for k in NUTRIENT_KEYS}
    return {**per100, "price": cost if cost_known else 0,
            "price_grams": total_grams if cost_known else 0,
            "total_grams": total_grams}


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


def _atomic(method):
    """Run a method that issues several statements as one transaction: all of
    it is saved or none of it, and a remote database is asked to commit once."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.db.transaction():
            return method(self, *args, **kwargs)
    return wrapper


# The picture of a log entry (``e``) of a food (``f``): his own photo of it,
# else the food's.
_ENTRY_PHOTO = ("COALESCE(NULLIF(e.photo, ''), f.image_path) AS image_path, "
                "f.image_path AS food_photo")


class NutritionDB:
    def __init__(self, url: str | None = None) -> None:
        """Open the database at ``url`` (default: ``DATABASE_URL``, or the
        local SQLite file in the data folder) and bring its schema up to date."""
        self.db = Database(url or config.database_url())
        upgrade(self.db.engine)
        self.photos = storage.configure(self.db)
        self._seed_goals()
        self._seed_foods()
        self._localize_remote_images()

    def _localize_remote_images(self) -> None:
        """One-time (well, retried-until-successful) backfill: foods saved
        before images were downloaded automatically still point at a
        remote URL. Pull each into photo storage so the library keeps working
        offline and doesn't break when the URL eventually goes stale. Rows
        that fail (e.g. no network right now) are left as-is and retried
        on the next startup."""
        remote = self.db.query(
            "SELECT id, image_path FROM foods WHERE image_path LIKE 'http%'")
        if not remote:
            return

        def fetch() -> None:
            for row in remote:
                try:
                    local_name = _download_image(row["image_path"])
                    if local_name:
                        self.db.execute(
                            "UPDATE foods SET image_path = ? WHERE id = ?",
                            (local_name, row["id"]))
                except Exception as exc:  # never let a photo stop the app
                    print(f"[nutrition] photo backfill failed: {exc}")

        # In the background: a slow or unreachable site (each attempt may wait
        # for its full timeout) must not hold up startup, which online is the
        # cold start the first visitor waits for.
        threading.Thread(target=fetch, name="photo-backfill", daemon=True).start()

    @_atomic
    def _seed_foods(self) -> None:
        """A few example foods on first run so the app isn't empty. Delete them
        anytime — they're normal library entries."""
        if self.db.query_one("SELECT 1 AS x FROM foods LIMIT 1"):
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
    @_atomic
    def _seed_goals(self) -> None:
        if self.db.query_one("SELECT 1 AS x FROM goals LIMIT 1"):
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
        classification) for callers that just want a single reference value.

        The thresholds are always in the nutrient's own unit (grams, kcal). A
        goal set relative to energy (``unit`` "per_1000_kcal" or "pct_energy")
        is converted at the calorie goal's ideal (``at_kcal``), so code that
        has no particular day in mind still gets sensible grams; its numbers
        as set are in ``stored``. For one day's own calories, pass the result
        through ``planner.day_goals`` (the day grade does that itself)."""
        rows = {g["nutrient"]: dict(g) for g in self.db.query("SELECT * FROM goals")}
        energy = rows.get("energy_kcal") or {}
        reference = energy.get("ideal") or 0
        if reference <= 0:
            reference = REFERENCE_KCAL
        for key, g in rows.items():
            unit = g.get("unit") or "g"
            if unit not in goal_units(key):
                unit = "g"                      # never misread a stray value
            g["unit"] = unit
            if unit != "g":
                factor = goal_scale(key, unit, reference)
                g["stored"] = {t: g[t] for t in THRESHOLDS}
                for t in THRESHOLDS:
                    g[t] = (g[t] or 0) * factor
                g["at_kcal"] = reference
            g["target"] = g["ideal"]
            g["direction"] = BY_KEY[key].goal_dir if key in BY_KEY else "target"
        return rows

    def set_goal(self, nutrient: str, *, unhealthy_low: float, healthy_low: float,
                ideal: float, healthy_high: float, unhealthy_high: float,
                enabled: bool, unit: str = "g") -> None:
        """Save a goal. The five numbers are in ``unit`` (see nutrients.GOAL_UNITS);
        a unit this nutrient cannot have raises ``ValueError``."""
        if unit not in goal_units(nutrient):
            raise ValueError(f"a {nutrient} goal cannot be set in {unit!r}")
        self.db.execute(
            "INSERT INTO goals(nutrient,enabled,unhealthy_low,healthy_low,ideal,"
            "healthy_high,unhealthy_high,unit) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(nutrient) DO UPDATE SET enabled=?,unhealthy_low=?,"
            "healthy_low=?,ideal=?,healthy_high=?,unhealthy_high=?,unit=?",
            (nutrient, int(enabled), unhealthy_low, healthy_low, ideal, healthy_high,
             unhealthy_high, unit, int(enabled), unhealthy_low, healthy_low, ideal,
             healthy_high, unhealthy_high, unit),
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
        still filled in for each one. Every row also has ``listed``: 1 for
        the rows the list without variations has (a standalone food, a
        product's default variation), so one query gives both lists
        (``foodsearch.listed``). ``only`` can be 'product' (a real,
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
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self.db.query(
            f"""SELECT f.*, p.name AS group_name,
                       (SELECT COUNT(*) FROM foods v WHERE v.group_id = f.group_id
                        AND v.archived = 0) AS variant_count,
                       CASE WHEN f.group_id IS NULL OR f.id = p.default_food_id
                            THEN 1 ELSE 0 END AS listed
                FROM foods f
                LEFT JOIN products p ON p.id = f.group_id AND p.archived = 0
                {where}
                ORDER BY f.id""")
        # Meals first, then estimates, then products — each group A-Z, ties
        # (multiple variations of one product, when included) broken by
        # each variation's own name.
        rows.sort(key=lambda f: (0 if f["is_meal"] == 1 else 1 if f["is_estimate"] == 1 else 2,
                                 _nocase(f["group_name"] or f["name"]), _nocase(f["name"])))
        return rows

    def get_food(self, food_id: int) -> dict | None:
        """A single food's full row, plus ``group_name`` (see ``foods()``)
        so callers can label a specific variation with ``variation_label``
        without a second lookup."""
        return self.db.query_one(
            """SELECT f.*, p.name AS group_name FROM foods f
               LEFT JOIN products p ON p.id = f.group_id
               WHERE f.id = ?""", (food_id,))

    def food_by_product_id(self, source: str, product_id: str) -> dict | None:
        """The food imported from ``source`` under this product id (a barcode,
        for Open Food Facts), as ``get_food`` returns it; the newest when
        there are several, never an archived one. A food merged into another
        (``merge_into``) had its own code: that finds the other."""
        if not product_id:
            return None
        return self.db.query_one(
            """SELECT f.*, p.name AS group_name FROM foods f
               LEFT JOIN products p ON p.id = f.group_id
               WHERE f.source = ? AND f.product_id = ? AND f.archived = 0
               ORDER BY f.id DESC LIMIT 1""", (source, product_id)) or self.db.query_one(
            """SELECT f.*, p.name AS group_name FROM foods v
               JOIN foods f ON f.id = v.version_of
               LEFT JOIN products p ON p.id = f.group_id
               WHERE v.source = ? AND v.product_id = ? AND f.archived = 0
               ORDER BY f.id DESC LIMIT 1""", (source, product_id))

    def get_foods(self, food_ids) -> dict[int, dict]:
        """{id: row} for several foods in one query (rows as ``get_food``);
        ids that don't exist are left out."""
        ids = sorted({int(i) for i in food_ids})
        if not ids:
            return {}
        rows = self.db.query(
            f"""SELECT f.*, p.name AS group_name FROM foods f
               LEFT JOIN products p ON p.id = f.group_id
               WHERE f.id IN ({','.join('?' * len(ids))})""", ids)
        return {r["id"]: r for r in rows}

    @_atomic
    def upsert_food(self, data: dict, food_id: int | None = None, *,
                    from_day: str | None = None) -> int:
        """Create a food, or update ``food_id``. When an update changes the
        food's nutrients or price, the meals made with it are recalculated
        straight away, and every day it was logged on uses the new values (a
        mistake fixed). With ``from_day`` (a change in the product itself),
        the days before it keep the old values: see ``_freeze_before``."""
        if (data.get("image_path") or "").strip():
            data = {**data, "image_path": self._keep_photo(data["image_path"])}

        text_cols = {"name", "brand", "source", "product_id", "serving_label",
                     "image_path", "icon"}
        # standalone/recipe_portions default when callers (import, CSV, meal
        # saves that don't go through save_meal) don't set them explicitly.
        defaults = {"standalone": 1, "recipe_portions": 1}
        cols = ["name", "brand", "source", "product_id", "serving_grams",
                "serving_label", "image_path", "is_meal", "is_estimate",
                "is_custom", "verified", "standalone", "recipe_portions",
                "price", "price_grams", "stale", "group_id", *NUTRIENT_KEYS, "icon"]
        if food_id and "icon" not in data:
            cols.remove("icon")       # an update that doesn't mention it keeps it

        def _default_for(col: str):
            if col in text_cols:
                return ""
            if col == "group_id":
                # NULL (no product), not 0 — a stray 0 would dangle-reference
                # a nonexistent product id.
                return None
            return defaults.get(col, 0)

        def _clean(col: str):
            """The value as the column's type, so Postgres (which doesn't
            guess like SQLite does) accepts whatever a form handed over."""
            v = data.get(col, _default_for(col))
            if col == "icon":
                return clean_icon(v)
            if col in text_cols:
                return "" if v is None else str(v)
            if col == "group_id":
                return int(v) if v else None
            if v is None or v == "":
                v = _default_for(col)
            return int(bool(v)) if col in flag_cols else float(v)

        flag_cols = {"is_meal", "is_estimate", "is_custom", "verified",
                     "standalone", "stale"}
        row = {c: _clean(c) for c in cols}
        # A meal is saved through save_meal, which works out its values; for a
        # product, compare with the values before they're overwritten below.
        is_meal = bool(data.get("is_meal"))
        old = self.get_food(food_id) if food_id and not is_meal else None
        if not is_meal:
            row.update(_salt_and_sodium(row, old))
        values = [row[c] for c in cols]
        if food_id:
            changed = bool(old) and not old["is_meal"] and values_differ(
                old, row)
            if changed and from_day:
                self._freeze_before(old, from_day)
            assignments = ",".join(f"{c}=?" for c in cols)
            self.db.execute(f"UPDATE foods SET {assignments} WHERE id=?",
                            [*values, food_id])
            if changed:
                self._refresh_meals_with(food_id)
            return food_id
        placeholders = ",".join("?" for _ in cols)
        return self.db.insert(
            f"INSERT INTO foods({','.join(cols)}) VALUES({placeholders})", values)

    @staticmethod
    def _keep_photo(image_path: str) -> str:
        """The name to store for a photo a form handed over. A remote image
        URL (search-import, CSV, or a pasted link) would otherwise be fetched
        live on every page load — dead once the URL goes stale or there's no
        network. Pull it into photo storage now and store its name instead;
        if the fetch fails (e.g. offline right now), keep the URL so the food
        still saves, and _localize_remote_images() will retry it on a later
        startup. A photo the food form just wrote to the local folder is
        handed to the photo backend (a no-op unless photos live in the
        database)."""
        global web_photos_kept
        image_path = (image_path or "").strip()
        if image_path.startswith(("http://", "https://")):
            name = _download_image(image_path)
            if name:
                return name
            web_photos_kept += 1        # the browser tries next (ui.keep_web_photos)
            return image_path
        if image_path:
            storage.photos.adopt(image_path)
        return image_path

    def web_photos(self) -> list[str]:
        """The food photos that are still web addresses (their download
        failed when they were saved), each once."""
        rows = self.db.query(
            "SELECT DISTINCT image_path FROM foods WHERE image_path LIKE 'http%'")
        return sorted(r["image_path"] for r in rows)

    def keep_web_photo(self, url: str, name: str) -> None:
        """The app's own copy ``name`` (in photo storage) replaces the web
        address ``url`` as the photo of every food that has it: the same
        picture, kept by the app."""
        self.db.execute("UPDATE foods SET image_path = ? WHERE image_path = ?", (name, url))

    def set_food_photo_if_none(self, food_id: int, image_path: str) -> bool:
        """Give a food this photo only if it still has none (the photo found
        in the background must not replace one chosen meanwhile). Returns
        whether it did."""
        if not self.db.query_one(
                "SELECT id FROM foods WHERE id = ? AND COALESCE(image_path, '') = ''",
                (food_id,)):
            return False
        self.db.execute("UPDATE foods SET image_path = ? WHERE id = ? "
                        "AND COALESCE(image_path, '') = ''",
                        (self._keep_photo(image_path), food_id))
        return True

    def set_food_photo(self, food_id: int, image_path: str) -> None:
        """Give a food another photo, or none with "", and change nothing
        else: for a food logged just once, which has no form of its own.
        ``image_path`` is what the photo picker hands over (see
        ``_keep_photo``)."""
        self.db.execute("UPDATE foods SET image_path = ? WHERE id = ?",
                        (self._keep_photo(image_path), food_id))

    def set_entry_photo(self, entry_id: int, image_path: str) -> None:
        """His own photo for this one entry, shown instead of the food's
        picture wherever the entry shows; "" gives it the food's again. The
        food and its other entries stay as they are."""
        self.db.execute("UPDATE log_entries SET photo = ? WHERE id = ?",
                        (self._keep_photo(image_path), entry_id))

    def _refresh_meals_with(self, food_id: int) -> None:
        """Work out again the values of every meal made with this food (its
        earlier versions' meals are made with that version, so they stay),
        in one query plus one update per meal. Clears ``stale``."""
        rows = self.db.query(
            """SELECT mc.meal_id, mc.grams AS part_grams, f.*
               FROM meal_components mc JOIN foods f ON f.id = mc.food_id
               WHERE mc.meal_id IN (SELECT meal_id FROM meal_components
                                    WHERE food_id = ?)
               ORDER BY mc.id""", (food_id,))
        parts: dict[int, list] = {}
        for r in rows:
            parts.setdefault(r["meal_id"], []).append((r, r["part_grams"]))
        cols = [*NUTRIENT_KEYS, "price", "price_grams"]
        for meal_id in sorted(parts):
            v = _meal_values(parts[meal_id])
            self.db.execute(
                f"UPDATE foods SET {','.join(f'{c}=?' for c in cols)}, stale = 0 "
                "WHERE id = ? AND is_meal = 1", [*(v[c] for c in cols), meal_id])

    # --- salt and sodium that say something else ---------------------------------
    def salt_to_check(self) -> list[dict]:
        """The foods whose salt and sodium do not go together
        (``nutrients.salt_differs``), the largest difference first: both were
        filled in once, so only Jesse can say which is right. Also earlier
        versions and foods logged just once, because they count in his days;
        not meals (the sum of their ingredients), nor a removed food that is
        used nowhere. One query."""
        rows = self.db.query(
            """SELECT f.id, f.name, f.salt_g, f.sodium_mg, f.archived, f.is_custom,
                      f.version_of, p.name AS group_name
               FROM foods f LEFT JOIN products p ON p.id = f.group_id
               WHERE f.is_meal = 0 AND ABS(f.sodium_mg - f.salt_g * ?) > ?
                 AND (f.archived = 0
                      OR EXISTS (SELECT 1 FROM log_entries e WHERE e.food_id = f.id)
                      OR EXISTS (SELECT 1 FROM log_entry_components c WHERE c.food_id = f.id)
                      OR EXISTS (SELECT 1 FROM meal_components m WHERE m.food_id = f.id))""",
            (SODIUM_MG_PER_SALT_G, SALT_SLACK_MG))
        rows = [r for r in rows if salt_differs(r["salt_g"], r["sodium_mg"])]
        rows.sort(key=lambda r: (-abs(r["sodium_mg"] - r["salt_g"] * SODIUM_MG_PER_SALT_G),
                                 _nocase(r["name"]), r["id"]))
        return rows

    @_atomic
    def settle_salt(self, food_ids: list[int], keep: str) -> None:
        """Of these foods the salt (``keep`` "salt_g") or the sodium
        ("sodium_mg") is right, and the other follows it, on every day: a
        mistake fixed. The meals made with them are worked out again."""
        if keep not in ("salt_g", "sodium_mg"):
            raise ValueError(keep)
        for food_id in food_ids:
            food = self.get_food(food_id)
            if not food or food["is_meal"]:
                continue
            new = salt_and_sodium(food["salt_g"] if keep == "salt_g" else 0.0,
                                  food["sodium_mg"] if keep == "sodium_mg" else 0.0)
            self.db.execute("UPDATE foods SET salt_g = ?, sodium_mg = ? WHERE id = ?",
                            (new["salt_g"], new["sodium_mg"], food_id))
            if keep == "sodium_mg":
                # An entry's own values started as a copy of the food's: where
                # its salt is still that one, it was wrong there too.
                slack = 1e-6 + 1e-4 * abs(food["salt_g"])
                for table, key, items in (
                        ("log_entry_nutrients", "entry_id", "log_entries"),
                        ("saved_plan_item_nutrients", "item_id", "saved_plan_items")):
                    self.db.execute(
                        f"UPDATE {table} SET salt_g = ?, sodium_mg = ? "
                        f"WHERE ABS(salt_g - ?) <= ? AND {key} IN "
                        f"(SELECT id FROM {items} WHERE food_id = ?)",
                        (new["salt_g"], new["sodium_mg"], food["salt_g"], slack, food_id))
            self._refresh_meals_with(food_id)

    # --- earlier versions: a change "from today" -------------------------------
    # The entries of a day before ``day`` that use this food: logged as it
    # is, as an ingredient in that entry's own amounts, or as a meal whose
    # recipe has it (whose values, price included, are worked out from it).
    # Parameters: day, then the food 3x.
    _USES_FOOD = """
        e.day < ? AND (
            e.food_id = ?
            OR EXISTS (SELECT 1 FROM log_entry_components lec
                       WHERE lec.entry_id = e.id AND lec.food_id = ?)
            OR EXISTS (SELECT 1 FROM meal_components mc
                       WHERE mc.meal_id = e.food_id AND mc.food_id = ?))"""

    def earlier_days(self, food_id: int, day: str) -> int:
        """On how many days before ``day`` this food or meal is in the log
        (planned entries included), counting the meals it is part of: the
        days a change to it reaches. Asked before saving a change, to offer
        keeping those days as they are."""
        row = self.db.query_one(
            f"SELECT COUNT(DISTINCT e.day) AS n FROM log_entries e "
            f"WHERE {self._USES_FOOD}", (day, food_id, food_id, food_id))
        return int(row["n"] or 0) if row else 0

    def _copy_food(self, food_id: int, *, is_meal: bool,
                   swap: tuple[int, int] | None = None) -> int:
        """An archived copy of a food (with its recipe, for a meal) as it is
        now, marked as an earlier version of it. ``swap = (old, new)`` puts
        ingredient ``new`` in the copied recipe where it had ``old``."""
        cols = [c.name for c in schema.foods.c
                if c.name not in ("id", "archived", "version_of")]
        listed = ", ".join(cols)
        copy_id = self.db.insert(
            f"INSERT INTO foods({listed}, archived, version_of) "
            f"SELECT {listed}, 1, COALESCE(version_of, id) FROM foods WHERE id = ?",
            (food_id,))
        if not is_meal:
            return copy_id
        old, new = swap or (0, 0)
        self.db.execute(
            "INSERT INTO meal_components(meal_id, food_id, grams) "
            "SELECT ?, CASE WHEN food_id = ? THEN ? ELSE food_id END, grams "
            "FROM meal_components WHERE meal_id = ? ORDER BY id",
            (copy_id, old, new, food_id))
        return copy_id

    def _freeze_before(self, food: dict, day: str) -> None:
        """Keep every day before ``day`` as it is while ``food`` (a row) is
        about to change: an archived copy keeps its current values (its
        recipe, for a meal) and the entries of those days are moved onto it.
        Where it is an ingredient, the entries of those days of a meal whose
        recipe has it move to a copy of that meal made with the copy (the
        meal's own values follow the food, see ``_refresh_meals_with``), and
        ingredient amounts typed for one entry point at the copy too. Nothing
        happens when no earlier day uses the food. Run inside the change's
        transaction."""
        food_id = food["id"]
        rows = self.db.query(
            f"""SELECT e.id, e.food_id,
                       CASE WHEN EXISTS (SELECT 1 FROM meal_components mc2
                                         WHERE mc2.meal_id = e.food_id
                                         AND mc2.food_id = ?)
                            THEN 1 ELSE 0 END AS in_recipe
                FROM log_entries e WHERE {self._USES_FOOD}
                ORDER BY e.id""", (food_id, day, food_id, food_id, food_id))
        if not rows:
            return
        copy_id = self._copy_food(food_id, is_meal=bool(food["is_meal"]))
        self.db.execute("UPDATE log_entries SET food_id = ? WHERE food_id = ? AND day < ?",
                        (copy_id, food_id, day))
        self.db.execute(
            "UPDATE log_entry_components SET food_id = ? WHERE food_id = ? AND entry_id IN "
            "(SELECT id FROM log_entries WHERE day < ?)", (copy_id, food_id, day))
        by_meal: dict[int, list[int]] = {}
        for r in rows:
            if r["food_id"] != food_id and r["in_recipe"]:
                by_meal.setdefault(r["food_id"], []).append(r["id"])
        for meal_id, entry_ids in sorted(by_meal.items()):
            meal_copy = self._copy_food(meal_id, is_meal=True, swap=(food_id, copy_id))
            self.db.execute(
                f"UPDATE log_entries SET food_id = ? "
                f"WHERE id IN ({','.join('?' * len(entry_ids))})",
                (meal_copy, *entry_ids))

    # --- meals (combinations of products) ------------------------------------
    def meal_components(self, meal_id: int) -> list[dict]:
        return self.db.query(
            """SELECT mc.food_id, mc.grams, f.name, f.image_path,
                      f.serving_grams, f.serving_label, p.name AS group_name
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

    @_atomic
    def save_meal(self, name: str, image_path: str, components: list[dict],
                  meal_id: int | None = None, serving_label: str = "portion",
                  portions: float = 1.0, group_id: int | None = None, *,
                  from_day: str | None = None) -> int:
        """Create/update a meal from components [{food_id, grams}, ...].

        The meal's per-100g values are computed from its parts and cached on the
        foods row, so logging and totals work exactly like any other food.
        ``portions`` is how many servings the listed ingredient amounts make
        (e.g. a recipe written for 3 plates) — one serving is then the total
        divided by that, not the whole batch. ``group_id`` tags a brand-new
        meal as another variation of an existing meal-product; it's ignored
        when ``meal_id`` is given — editing a meal never changes its
        grouping, which is instead carried forward from the existing row.

        Editing a meal's ingredients changes every day it was logged on (a
        mistake fixed), unless ``from_day`` is given (the recipe itself
        changed): then the days before it keep the old recipe, see
        ``_freeze_before``.

        A component may carry ``choices``: ``[{food_id, grams}, ...]``, other
        foods that ingredient can be when the meal is logged (see
        ``mealchoice``). They are saved as given, replacing the earlier ones;
        a component without the key has none. They don't change the meal's
        own values, which are the recipe's. A choice that is the ingredient
        itself, a second one of the same food, or one without grams is left
        out.

        A component with choices may also carry ``multi`` (pick one or more of its options
        when logged) and ``extras``: ``[{food_id, grams}]`` that come along
        with its own food when that is picked; a choice may carry ``extras``
        too ("boter" with "hagelslag"). Extras don't change the meal's own
        values either. ``label`` is what he calls that ingredient and its
        choices together ("Beleg"), at most ``LABEL_LENGTH`` characters.
        """
        portions = portions or 1.0
        if meal_id:
            existing = self.get_food(meal_id)
            group_id = existing["group_id"] if existing else None
            if existing and from_day and recipe_differs(
                    self.meal_components(meal_id), components):
                self._freeze_before(existing, from_day)
        values = _meal_values([(self.get_food(c["food_id"]), c["grams"])
                               for c in components])
        total_grams = values.pop("total_grams")
        data = {"name": name, "brand": "", "source": "meal", "product_id": "",
                "serving_grams": (total_grams / portions) if total_grams else 100,
                "serving_label": serving_label or "portion",
                "recipe_portions": portions,
                "image_path": image_path, "is_meal": 1, "group_id": group_id,
                **values}
        mid = self.upsert_food(data, meal_id)
        self.db.execute("DELETE FROM meal_extras WHERE component_id IN "
                        "(SELECT id FROM meal_components WHERE meal_id = ?)", (mid,))
        self.db.execute("DELETE FROM meal_choices WHERE component_id IN "
                        "(SELECT id FROM meal_components WHERE meal_id = ?)", (mid,))
        self.db.execute("DELETE FROM meal_components WHERE meal_id = ?", (mid,))
        for c in components:
            choices = _clean_choices(c)
            own_extras = _clean_extras(c["food_id"], c.get("extras")) if choices else []
            multi = int(bool(c.get("multi")) and bool(choices))
            label = " ".join((c.get("label") or "").split())[:LABEL_LENGTH].strip()
            if not choices:
                self.db.execute(
                    "INSERT INTO meal_components(meal_id, food_id, grams) VALUES(?,?,?)",
                    (mid, c["food_id"], float(c["grams"])))
                continue
            component_id = self.db.insert(
                "INSERT INTO meal_components(meal_id, food_id, grams, multi, label) "
                "VALUES(?,?,?,?,?)",
                (mid, c["food_id"], float(c["grams"]), multi, label))
            extras = [(int(c["food_id"]), x) for x in own_extras]
            for ch in choices:
                self.db.execute(
                    "INSERT INTO meal_choices(component_id, food_id, grams) VALUES(?,?,?)",
                    (component_id, ch["food_id"], ch["grams"]))
                extras += [(ch["food_id"], x) for x in ch["extras"]]
            for option_food_id, x in extras:
                self.db.execute(
                    "INSERT INTO meal_extras(component_id, option_food_id, food_id, grams) "
                    "VALUES(?,?,?,?)", (component_id, option_food_id, x["food_id"], x["grams"]))
        return mid

    def recompute_meal(self, meal_id: int) -> None:
        """Refresh a meal's cached nutrition from its ingredients' current
        values, without touching its name, photo, recipe or choices. Clears
        ``stale``."""
        meal = self.get_food(meal_id)
        if not meal or not meal["is_meal"]:
            return
        components = [{**c, **opts} for c, opts in
                      zip(self.meal_components(meal_id), self.meal_choices(meal_id))]
        self.save_meal(meal["name"], meal["image_path"], components, meal_id,
                       meal["serving_label"] or "portion",
                       portions=meal["recipe_portions"] or 1)

    def meal_choices(self, meal_id: int) -> list[dict]:
        """For each of the meal's ingredients, in recipe order (as
        ``meal_components``), what it can be when the meal is logged:
        ``{"label": str, "multi": bool, "extras": [...], "choices": [{food_id,
        grams, name, image_path, group_name, serving_grams, extras}, ...]}``.
        ``label``: its name, "" without one; ``multi``: one or more of its
        options are picked; ``extras`` (``[{food_id,
        grams, name, image_path, group_name, serving_grams}]``) come along
        with its own food, a choice's ``extras`` with that choice. In the
        order they were added; a food removed from the library is left out.
        Two queries."""
        rows = self.db.query(
            """SELECT mc.id AS component_id, mc.food_id AS own_id, mc.multi, mc.label,
                      ch.food_id, ch.grams, f.name, f.image_path, f.serving_grams,
                      f.archived, p.name AS group_name
               FROM meal_components mc
               LEFT JOIN meal_choices ch ON ch.component_id = mc.id
               LEFT JOIN foods f ON f.id = ch.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE mc.meal_id = ? ORDER BY mc.id, ch.id""", (meal_id,))
        extras = self.db.query(
            """SELECT x.component_id, x.option_food_id, x.food_id, x.grams, f.name,
                      f.image_path, f.serving_grams, p.name AS group_name
               FROM meal_extras x
               JOIN meal_components mc ON mc.id = x.component_id
               JOIN foods f ON f.id = x.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE mc.meal_id = ? AND f.archived = 0 ORDER BY x.id""", (meal_id,))
        keys = ("food_id", "grams", "name", "image_path", "group_name", "serving_grams")
        along: dict[tuple[int, int], list[dict]] = {}
        for x in extras:
            along.setdefault((x["component_id"], x["option_food_id"]), []).append(
                {k: x[k] for k in keys})
        out: dict[int, dict] = {}
        for r in rows:
            part = out.setdefault(r["component_id"], {
                "label": r["label"] or "",
                "multi": bool(r["multi"]),
                "extras": along.get((r["component_id"], r["own_id"]), []),
                "choices": []})
            if r["food_id"] is not None and not r["archived"]:
                part["choices"].append(
                    {**{k: r[k] for k in keys},
                     "extras": along.get((r["component_id"], r["food_id"]), [])})
        return list(out.values())

    def meal_slots(self, meal_id: int) -> list[dict]:
        """The meal's ingredients in recipe order, for picking a kind of each
        when it is logged (``mealchoice``): ``[{"food": <food row>, "grams":
        float, "label": str, "multi": bool, "extras": [{"food": row, "grams": float}],
        "choices": [{"food": <food row>, "grams": float, "extras": [...]}]}]``.
        Rows are whole food rows (``f.*``, with ``group_name``), so the
        values of any pick are known without asking again. Foods removed from
        the library are left out of the choices and extras. Three queries
        (one for a meal that has no ingredients)."""
        parts = self.db.query(
            """SELECT mc.id AS component_id, mc.grams AS part_grams, mc.multi AS part_multi,
                      mc.label AS part_label,
                      f.*, p.name AS group_name
               FROM meal_components mc JOIN foods f ON f.id = mc.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE mc.meal_id = ? ORDER BY mc.id""", (meal_id,))
        if not parts:
            return []
        choices = self.db.query(
            """SELECT ch.component_id, ch.grams AS part_grams, f.*,
                      p.name AS group_name
               FROM meal_choices ch
               JOIN meal_components mc ON mc.id = ch.component_id
               JOIN foods f ON f.id = ch.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE mc.meal_id = ? AND f.archived = 0 ORDER BY ch.id""", (meal_id,))
        extras = self.db.query(
            """SELECT x.component_id, x.option_food_id, x.grams AS part_grams, f.*,
                      p.name AS group_name
               FROM meal_extras x
               JOIN meal_components mc ON mc.id = x.component_id
               JOIN foods f ON f.id = x.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE mc.meal_id = ? AND f.archived = 0 ORDER BY x.id""", (meal_id,))

        def food(row: dict) -> dict:
            return {k: v for k, v in row.items()
                    if k not in ("component_id", "part_grams", "part_multi", "part_label",
                                 "option_food_id")}
        along: dict[tuple[int, int], list[dict]] = {}
        for x in extras:
            along.setdefault((x["component_id"], x["option_food_id"]), []).append(
                {"food": food(x), "grams": float(x["part_grams"])})
        by_part: dict[int, list[dict]] = {}
        for r in choices:
            by_part.setdefault(r["component_id"], []).append(
                {"food": food(r), "grams": float(r["part_grams"]),
                 "extras": along.get((r["component_id"], r["id"]), [])})
        return [{"food": food(r), "grams": float(r["part_grams"]),
                 "label": r["part_label"] or "",
                 "multi": bool(r["part_multi"]),
                 "extras": along.get((r["component_id"], r["id"]), []),
                 "choices": by_part.get(r["component_id"], [])} for r in parts]

    def _meal_options(self, meal_ids) -> dict[int, dict]:
        """``{meal_id: {"slots", "portions"}}`` for several meals: slots as
        ``meal_slots`` gives them, but each food only as ``{"id"}`` (an earlier
        version as the food it is one of), with choices and extras that have
        left the library since. An earlier version of a meal keeps its recipe
        but not its choices (``_copy_food``), so an ingredient there takes
        those the meal has now for the same ingredient. One query."""
        ids = sorted({int(i) for i in meal_ids})
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        wanted = (f"(m.id IN ({marks}) OR m.id IN "
                  f"(SELECT version_of FROM foods WHERE id IN ({marks})))")
        rows = self.db.query(
            f"""SELECT 0 AS kind, mc.id AS row_id, m.id AS meal_id, m.version_of,
                       m.recipe_portions, mc.id AS component_id, mc.multi,
                       0 AS option_id, f.id AS own_id,
                       COALESCE(f.version_of, f.id) AS food_id, mc.grams
                FROM meal_components mc JOIN foods m ON m.id = mc.meal_id
                JOIN foods f ON f.id = mc.food_id WHERE {wanted}
                UNION ALL
                SELECT 1, ch.id, m.id, m.version_of, m.recipe_portions, mc.id, 0,
                       0, f.id, COALESCE(f.version_of, f.id), ch.grams
                FROM meal_choices ch JOIN meal_components mc ON mc.id = ch.component_id
                JOIN foods m ON m.id = mc.meal_id
                JOIN foods f ON f.id = ch.food_id WHERE {wanted}
                UNION ALL
                SELECT 2, x.id, m.id, m.version_of, m.recipe_portions, mc.id, 0,
                       x.option_food_id, f.id, COALESCE(f.version_of, f.id), x.grams
                FROM meal_extras x JOIN meal_components mc ON mc.id = x.component_id
                JOIN foods m ON m.id = mc.meal_id
                JOIN foods f ON f.id = x.food_id WHERE {wanted}
                ORDER BY kind, row_id""", (*ids, *ids) * 3)
        meals: dict[int, dict] = {}
        slots: dict[int, dict] = {}                      # by component
        found: dict[tuple[int, int], dict] = {}          # by component and own food id
        for r in rows:
            part = {"food": {"id": r["food_id"]}, "grams": float(r["grams"])}
            if r["kind"] == 2:
                if option := found.get((r["component_id"], r["option_id"])):
                    option["extras"].append(part)
                continue
            part["extras"] = []
            if r["kind"] == 1:
                slots[r["component_id"]]["choices"].append(part)
            else:
                part |= {"multi": bool(r["multi"]), "choices": []}
                slots[r["component_id"]] = part
                meals.setdefault(r["meal_id"], {
                    "slots": [], "portions": float(r["recipe_portions"] or 1),
                    "version_of": r["version_of"]})["slots"].append(part)
            found[(r["component_id"], r["own_id"])] = part
        for meal in meals.values():
            now = meals.get(meal["version_of"])
            if not now or mealchoice.has_choices(meal["slots"]):
                continue
            by_food = {s["food"]["id"]: s for s in now["slots"]}
            meal["slots"] = [{**by_food.get(s["food"]["id"], s), "grams": s["grams"]}
                             for s in meal["slots"]]
        return {i: meals[i] for i in ids if i in meals}

    def servings_as_picked(self, logged: dict) -> dict:
        """Which meals with ingredient amounts of their own are just the kinds
        picked from the meal's choices, not changed by hand: ``{key: grams of
        one portion with those kinds}``, without the ones changed by hand.
        ``logged`` is ``{key: (meal_id, [{"food_id", "grams"}])}``. One query,
        none for nothing."""
        meals = self._meal_options(meal_id for meal_id, _ in logged.values())
        out = {}
        for key, (meal_id, parts) in logged.items():
            if not (meal := meals.get(meal_id)):
                continue
            picks = mealchoice.picks_of(meal["slots"], parts)
            if picks is not None:
                out[key] = mealchoice.serving(meal["slots"], picks, meal["portions"])
        return out

    def picked_servings(self, entries: list[dict]) -> dict[int, float]:
        """``servings_as_picked`` for log rows (``entries_for_day``), by entry
        id. A ``customized`` row that is not in it was changed by hand
        ("Tweaked"). Two queries, none when no row is customized."""
        rows = {r["entry_id"]: r["food_id"] for r in entries if r["customized"]}
        if not rows:
            return {}
        parts: dict[int, list[dict]] = {}
        for c in self.db.query(
                f"""SELECT lec.entry_id, COALESCE(f.version_of, f.id) AS food_id, lec.grams
                    FROM log_entry_components lec JOIN foods f ON f.id = lec.food_id
                    WHERE lec.entry_id IN ({','.join('?' * len(rows))})
                    ORDER BY lec.id""", tuple(rows)):
            parts.setdefault(c["entry_id"], []).append(c)
        return self.servings_as_picked({i: (rows[i], p) for i, p in parts.items()})

    def last_meal_parts(self, meal_id: int) -> set[int]:
        """The foods of the last time this meal was eaten (not planned; its
        earlier versions count, and so do meals merged into it, see
        ``merge_into``): that entry's own ingredients, or, when it has none,
        the recipe of the food it logged (the meal itself, or the earlier
        version or merged meal). An earlier version counts as the food it is
        a version of. Empty when it never was. For picking the same kinds
        again (``mealchoice.last_picks``). One query."""
        rows = self.db.query(
            """WITH last AS (
                   SELECT e.id, e.food_id FROM log_entries e
                   WHERE e.food_id IN (SELECT id FROM foods
                                       WHERE id = ? OR version_of = ?)
                     AND e.planned = 0
                   ORDER BY e.day DESC, e.id DESC LIMIT 1)
               SELECT COALESCE(cf.version_of, cf.id) AS food_id
               FROM log_entry_components lec JOIN foods cf ON cf.id = lec.food_id
               WHERE lec.entry_id IN (SELECT id FROM last)
               UNION ALL
               SELECT COALESCE(cf.version_of, cf.id) AS food_id
               FROM meal_components mc JOIN foods cf ON cf.id = mc.food_id
               WHERE mc.meal_id IN (SELECT food_id FROM last)
                 AND NOT EXISTS (SELECT 1 FROM log_entry_components lec
                                 WHERE lec.entry_id IN (SELECT id FROM last))""",
            (meal_id, meal_id))
        return {r["food_id"] for r in rows}

    @_atomic
    def merge_into(self, food_id: int, into_id: int) -> None:
        """Merge a food into another food, or a meal into another meal:
        everything logged with ``food_id`` counts as ``into_id`` from now on,
        in every statistic, the same way an earlier version of a food does
        (``version_of``). Its entries are not touched, so each keeps exactly
        the values (and the name) it had that day. ``food_id`` leaves the
        library (archived; its product goes on without it, with ``into_id``
        as the default when it was that and both are in it), and its own
        earlier versions become versions of ``into_id`` too. Meals made with
        it take ``into_id`` (``_swap_in_meals``), and so do experiments that
        follow it. Both must be in the library, and not the same one."""
        food, into = self.get_food(food_id), self.get_food(into_id)
        if not food or not into or food_id == into_id:
            raise ValueError("Pick another one to merge it into")
        if food["archived"] or into["archived"]:
            raise ValueError("Both must be in your library")
        if bool(food["is_meal"]) != bool(into["is_meal"]):
            raise ValueError("A meal and a food can't be merged")
        if not food["is_meal"]:
            self._swap_in_meals(food_id, into_id)    # while it is still in the library
        product = self.get_product(food["group_id"]) if food["group_id"] else None
        self.archive_variation(food_id)
        if (product and product["default_food_id"] == food_id
                and into["group_id"] == food["group_id"]):
            self.set_default_variant(food["group_id"], into_id)
        self.db.execute("UPDATE foods SET version_of = ?, archived = 1 "
                        "WHERE id = ? OR version_of = ?", (into_id, food_id, food_id))
        self.db.execute("UPDATE experiments SET food_id = ? WHERE food_id = ?",
                        (into_id, food_id))

    def _swap_in_meals(self, food_id: int, into_id: int) -> None:
        """Every meal in the library that has ``food_id`` as an ingredient, a
        choice or what comes along with one takes ``into_id`` there, with the
        same grams. Where that changes the recipe, everything logged with the
        meal so far keeps the old one (``save_meal``'s ``from_day``)."""
        meals = self.db.query(
            """SELECT m.id FROM foods m WHERE m.is_meal = 1 AND m.archived = 0
               AND m.id IN (
                   SELECT mc.meal_id FROM meal_components mc WHERE mc.food_id = ?
                   UNION SELECT mc.meal_id FROM meal_components mc
                         JOIN meal_choices ch ON ch.component_id = mc.id
                         WHERE ch.food_id = ?
                   UNION SELECT mc.meal_id FROM meal_components mc
                         JOIN meal_extras x ON x.component_id = mc.id
                         WHERE x.food_id = ?)
               ORDER BY m.id""", (food_id, food_id, food_id))

        def swap(part: dict) -> dict:
            out = {**part, "food_id": into_id if part["food_id"] == food_id
                   else part["food_id"]}
            for key in ("choices", "extras"):
                if key in part:
                    out[key] = [swap(p) for p in part[key]]
            return out
        for row in meals:
            meal = self.get_food(row["id"])
            parts = [swap({**c, **opts}) for c, opts in
                     zip(self.meal_components(meal["id"]), self.meal_choices(meal["id"]))]
            self.save_meal(meal["name"], meal["image_path"], parts, meal["id"],
                           meal["serving_label"] or "portion",
                           portions=meal["recipe_portions"] or 1, from_day=_AFTER_ALL_DAYS)

    def archive_food(self, food_id: int) -> None:
        self.db.execute("UPDATE foods SET archived = 1 WHERE id = ?", (food_id,))

    def set_standalone(self, food_id: int, standalone: bool) -> None:
        self.db.execute("UPDATE foods SET standalone = ? WHERE id = ?",
                        (int(standalone), food_id))

    # --- products (grouped variations) ----------------------------------------
    @_atomic
    def create_product(self, name: str, food_id: int) -> int:
        """Turns an existing standalone food into a product's first
        (default) variation. Returns the new product's id."""
        group_id = self.db.insert("INSERT INTO products(name) VALUES(?)", (name,))
        self.db.execute("UPDATE foods SET group_id = ? WHERE id = ?",
                        (group_id, food_id))
        self.db.execute("UPDATE products SET default_food_id = ? WHERE id = ?",
                        (food_id, group_id))
        return group_id

    def add_variation(self, group_id: int, data: dict) -> int:
        """Adds a new food as another variation of an existing product."""
        return self.upsert_food({**data, "group_id": group_id})

    @_atomic
    def join_product(self, food_id: int, other_id: int, product_name: str = "") -> int:
        """Makes ``food_id``, a food of its own, a variation of the product
        ``other_id`` belongs to. When ``other_id`` is a food of its own too, a
        new product named ``product_name`` holds both, ``other_id`` as its
        default. Only the grouping changes: each food keeps its name, values,
        photo and log entries, and its earlier versions (``version_of``) join
        too, so an earlier day shows the same product name. Both must be in
        the library, and both foods or both meals. Returns the product's id;
        ``ValueError`` (with a sentence for him) when it can't be done."""
        if food_id == other_id:
            raise ValueError("A food can't be a variation of itself.")
        found = self.get_foods([food_id, other_id])
        food, other = found.get(food_id), found.get(other_id)
        if not food or not other or food["archived"] or other["archived"]:
            raise ValueError("Both must be in your library.")
        if food["group_id"]:
            raise ValueError(f'{variation_label(food)} is a variation of a product '
                             "already.")
        if bool(food["is_meal"]) != bool(other["is_meal"]):
            raise ValueError("A meal and a food can't be variations of one product.")
        group_id = other["group_id"]
        if group_id and (self.get_product(group_id) or {}).get("archived", 1):
            raise ValueError("That product is no longer in your library.")
        joining = [food_id]
        if not group_id:
            name = (product_name or "").strip()
            if not name:
                raise ValueError("Give the new product a name.")
            group_id = self.create_product(name, other_id)
            joining.append(other_id)
        marks = ",".join("?" * len(joining))
        self.db.execute(
            f"UPDATE foods SET group_id = ? WHERE id IN ({marks}) OR version_of IN ({marks})",
            (group_id, *joining, *joining))
        return group_id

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
                ORDER BY id""", (group_id,))
        rows.sort(key=lambda r: (r["id"] != default_id, _nocase(r["name"])))
        return rows

    @_atomic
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
        """Log a food. Something eaten today gets the current time as its
        ``eaten_at``; a planned entry, or one added to another day, gets none
        (when it was eaten is not known; ``set_entry_time`` can say)."""
        return self.db.insert(
            "INSERT INTO log_entries(day,food_id,grams,planned,created_at,eaten_at) "
            "VALUES(?,?,?,?,?,?)",
            (day, food_id, grams, int(planned), _now(),
             None if planned else _time_if_today(day)))

    @_atomic
    def add_entries_once(self, items: list[dict]) -> dict[str, int]:
        """Log what the quick-log page queued on the phone, each item once.

        ``items``: dicts with ``client_id`` (made on the phone), ``day``,
        ``food_id``, ``grams``, ``eaten_at`` ("HH:MM", the phone's time when
        it was added: that day's own time, not invented) and ``created_at``
        (when it was added, UTC, as ``_now()``). An item whose ``client_id``
        is already in the log was sent before and is skipped. Returns
        ``{client_id: entry id}`` for every item, new or earlier. Checking
        the items is the caller's job (``quick.save_entries``)."""
        ids = [i["client_id"] for i in items]
        if not ids:
            return {}
        found = {r["client_id"]: r["id"] for r in self.db.query(
            f"SELECT id, client_id FROM log_entries WHERE client_id IN "
            f"({','.join('?' * len(ids))})", ids)}
        for item in items:
            if item["client_id"] in found:
                continue
            found[item["client_id"]] = self.db.insert(
                "INSERT INTO log_entries(day,food_id,grams,planned,created_at,eaten_at,"
                "client_id) VALUES(?,?,?,0,?,?,?)",
                (item["day"], item["food_id"], item["grams"],
                 item.get("created_at") or _now(), item.get("eaten_at"),
                 item["client_id"]))
        return found

    def eat_planned_once(self, items: list[dict]) -> dict[str, int | None]:
        """Planned entries marked as eaten on the quick-log page: each stays
        the entry it is (its amount, own ingredients and values) and gets the
        phone's time. ``items``: dicts with ``client_id``, ``entry_id``,
        ``day`` and ``eaten_at``. Returns ``{client_id: entry id, or None when
        it is no longer planned for that day}``. One that is eaten already
        stays as it is, and so does one this same tap marked before and that
        was put back in the plan since: a tap sent twice counts once."""
        if not items:
            return {}
        rows = {r["id"]: r for r in self.db.query(
            f"SELECT id, day, planned, client_id FROM log_entries WHERE id IN "
            f"({','.join('?' * len(items))})", [i["entry_id"] for i in items])}
        done: dict[str, int | None] = {}
        for item in items:
            row = rows.get(item["entry_id"])
            if row is None:
                done[item["client_id"]] = None
                continue
            if row["planned"] and row["client_id"] != item["client_id"]:
                if row["day"] != item["day"]:
                    done[item["client_id"]] = None
                    continue
                self.db.execute(
                    "UPDATE log_entries SET planned = 0, eaten_at = ?, client_id = ? "
                    "WHERE id = ?", (item["eaten_at"], item["client_id"], row["id"]))
                row["planned"] = 0
            done[item["client_id"]] = row["id"]
        return done

    def last_grams(self, food_id: int) -> float | None:
        """The amount this exact food (this variation) was logged with the
        last time, or None when it never was. Planned entries do not count;
        entries of its earlier versions do."""
        row = self.db.query_one(
            "SELECT grams FROM log_entries WHERE food_id IN "
            "(SELECT id FROM foods WHERE id = ? OR version_of = ?) AND planned = 0 "
            "ORDER BY day DESC, id DESC LIMIT 1", (food_id, food_id))
        return row["grams"] if row else None

    def last_grams_by_food(self, days: int = 365) -> dict[int, float]:
        """``last_grams`` for every food logged in the last ``days`` days, in
        one query: ``{food id: grams}``, an earlier version's entries counting
        for the food it is a version of."""
        since = (clock.today() - timedelta(days=days)).isoformat()
        rows = self.db.query(
            "SELECT COALESCE(f.version_of, f.id) AS food_id, e.grams "
            "FROM log_entries e JOIN foods f ON f.id = e.food_id "
            "WHERE e.day >= ? AND e.planned = 0 ORDER BY e.day, e.id", (since,))
        return {r["food_id"]: r["grams"] for r in rows}      # the last one wins

    def mark_entry_actual(self, entry_id: int) -> None:
        """Converts a planned entry into a real one — the food was actually
        eaten, not just intended. A no-op for an entry that's already
        actual. On today's page that moment is taken as when it was eaten."""
        self.db.execute(
            "UPDATE log_entries SET eaten_at = CASE WHEN planned = 1 AND "
            "eaten_at IS NULL AND day = ? THEN ? ELSE eaten_at END, planned = 0 "
            "WHERE id = ?", (today_iso(), _clock(), entry_id))

    def set_entry_time(self, entry_id: int, eaten_at: str | None) -> None:
        """Set when an entry was eaten ("HH:MM", or None for "not known").
        Raises ``ValueError`` for anything that is not a time of day."""
        self.db.execute("UPDATE log_entries SET eaten_at = ? WHERE id = ?",
                        (clean_time(eaten_at), entry_id))

    def mark_entry_planned(self, entry_id: int) -> None:
        """The reverse of ``mark_entry_actual``: back to "planned, not eaten
        yet" (the undo of a mis-tap on a planned food)."""
        self.db.execute(
            "UPDATE log_entries SET planned = 1 WHERE id = ?", (entry_id,))

    @_atomic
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
                      f.serving_grams, f.serving_label, p.name AS group_name
               FROM log_entry_components lec JOIN foods f ON f.id = lec.food_id
               LEFT JOIN products p ON p.id = f.group_id
               WHERE lec.entry_id = ? ORDER BY lec.id""", (entry_id,))

    @_atomic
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

    @_atomic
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
        values = _override_values(per100)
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

    def entry_snapshot(self, entry_id: int) -> dict | None:
        """Everything needed to put an entry back after it was deleted (see
        ``restore_entry``): its own row, and its per-instance ingredient and
        nutrient overrides. None if there is no such entry."""
        row = self.db.query_one(
            "SELECT day, food_id, grams, planned, created_at, eaten_at, photo FROM log_entries "
            "WHERE id = ?", (entry_id,))
        if row is None:
            return None
        return {"entry": row,
                "components": [{"food_id": c["food_id"], "grams": c["grams"]}
                               for c in self.entry_components(entry_id)],
                "nutrients": self.entry_nutrients(entry_id)}

    @_atomic
    def restore_entry(self, snapshot: dict) -> int:
        """Undo a delete: log the entry of ``entry_snapshot`` again, with the
        time it was first logged (so it returns to its place in the day) and
        its overrides. It gets a new id."""
        e = snapshot["entry"]
        new_id = self.db.insert(
            "INSERT INTO log_entries(day,food_id,grams,planned,created_at,eaten_at,photo) "
            "VALUES(?,?,?,?,?,?,?)",
            (e["day"], e["food_id"], e["grams"], int(e["planned"]), e["created_at"],
             e.get("eaten_at"), e.get("photo") or ""))
        for c in snapshot["components"]:
            self.db.execute(
                "INSERT INTO log_entry_components(entry_id, food_id, grams) "
                "VALUES(?,?,?)", (new_id, c["food_id"], c["grams"]))
        nutrients = snapshot["nutrients"]
        if nutrients:
            self.set_entry_nutrients(new_id, nutrients, nutrients.get("name") or "")
        return new_id

    def move_entry_to_day(self, entry_id: int, day: str) -> None:
        """Re-dates an entry — its components/nutrients stay keyed to the
        same entry_id, so they just come along for free. The time it was
        eaten does not: only today's entries get one, so an entry that goes
        to any other day loses it (Jesse, 25 December)."""
        if day == today_iso():
            self.db.execute("UPDATE log_entries SET day = ? WHERE id = ?",
                            (day, entry_id))
            return
        self.db.execute(        # picked the day it is on already: nothing changes
            "UPDATE log_entries SET eaten_at = CASE WHEN day = ? THEN eaten_at "
            "ELSE NULL END, day = ? WHERE id = ?", (day, day, entry_id))

    @_atomic
    def copy_entry_to_day(self, entry_id: int, day: str) -> int:
        """Duplicates an entry onto another day, carrying along any
        per-instance ingredient/nutrient overrides. The copy is logged with
        the food as it is now: an entry of an earlier version (see
        ``_freeze_before``) is copied as the food itself. His own photo of
        the original (``set_entry_photo``) stays with that one."""
        row = self.db.query_one(
            "SELECT COALESCE(f.version_of, f.id) AS food_id, e.grams, e.planned "
            "FROM log_entries e JOIN foods f ON f.id = e.food_id WHERE e.id=?",
            (entry_id,))
        new_id = self.add_entry(day, row["food_id"], row["grams"],
                                planned=bool(row["planned"]))
        for c in self.db.query(
                "SELECT COALESCE(f.version_of, f.id) AS food_id, lec.grams "
                "FROM log_entry_components lec JOIN foods f ON f.id = lec.food_id "
                "WHERE lec.entry_id = ? ORDER BY lec.id", (entry_id,)):
            self.db.execute(
                "INSERT INTO log_entry_components(entry_id, food_id, grams) "
                "VALUES(?,?,?)", (new_id, c["food_id"], c["grams"]))
        nutrients = self.entry_nutrients(entry_id)
        if nutrients:
            self.set_entry_nutrients(new_id, nutrients, nutrients.get("name") or "")
        return new_id

    @_atomic
    def add_custom_entry(self, day: str, data: dict, grams: float,
                         planned: bool = False) -> int:
        """Log a food typed in just for this once: create it, keep it out of
        the library (archived) and add the entry, all or nothing, so a dropped
        connection halfway cannot leave a stray food behind. Returns the
        entry id."""
        food_id = self.upsert_food(data)
        self.archive_food(food_id)
        return self.add_entry(day, food_id, grams, planned=planned)

    @_atomic
    def add_food_and_entry(self, data: dict, day: str, grams: float,
                           planned: bool = False) -> tuple[int, int]:
        """Put a new food in the library and log it, all or nothing (the add
        sheet's "Add, and keep it in my foods"). Returns (food id, entry id)."""
        food_id = self.upsert_food(data)
        return food_id, self.add_entry(day, food_id, grams, planned=planned)

    @_atomic
    def add_entries(self, day: str, items: list[tuple[int | dict, float]],
                    planned: bool = False,
                    photos: dict[int, str] | None = None) -> list[int]:
        """Log several foods (``(food_id, grams)``) on one day, all or nothing,
        in this order. Instead of a food id an item may hold a dict: a food
        logged just this once, kept out of the library (see
        ``add_custom_entry``). ``photos``: his own photo for some of these
        entries, by place in ``items`` (``set_entry_photo``)."""
        ids = [self.add_custom_entry(day, food, grams, planned=planned)
               if isinstance(food, dict) else
               self.add_entry(day, food, grams, planned=planned)
               for food, grams in items]
        for place, photo in (photos or {}).items():
            self.set_entry_photo(ids[place], photo)
        return ids

    @_atomic
    def copy_entries_to_day(self, entry_ids: list[int], day: str,
                            planned: bool = False) -> list[int]:
        """Log several entries again on ``day`` in one go (e.g. yesterday's
        breakfast, ticked in the add sheet), each with its ingredient or
        nutrient tweaks. All or nothing. The copies are real entries, or
        planned ones with ``planned=True``, whatever the originals were."""
        new_ids = []
        for entry_id in entry_ids:
            new_id = self.copy_entry_to_day(entry_id, day)
            if planned:      # not eaten yet, so no time either
                self.db.execute("UPDATE log_entries SET planned = 1, eaten_at = NULL "
                                "WHERE id = ?", (new_id,))
            new_ids.append(new_id)
        return new_ids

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
        ``planned`` flag.

        ``image_path`` is what to show for the entry: his own photo of it
        (``set_entry_photo``), else the food's picture, which is in
        ``food_photo`` either way."""
        coalesced = ",".join(
            f"COALESCE(ct.{k}, nt.{k}, f.{k} * e.grams / 100.0) AS {k}"
            for k in NUTRIENT_KEYS)
        where_extra = "" if include_planned else " AND e.planned = 0"
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.id AS entry_id, e.grams, e.food_id, e.planned, e.eaten_at,
                       COALESCE(f.version_of, f.id) AS base_id, f.is_meal,
                       f.group_id,
                       CASE WHEN ct.entry_id IS NOT NULL THEN 1 ELSE 0 END
                           AS customized,
                       CASE WHEN nt.entry_id IS NOT NULL THEN 1 ELSE 0 END
                           AS nutrients_customized,
                       COALESCE(NULLIF(nt.override_name, ''), f.name) AS name,
                       f.brand, f.serving_grams, f.serving_label,
                       {_ENTRY_PHOTO}, p.name AS group_name, {coalesced}
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN products p ON p.id = f.group_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day = ?{where_extra} ORDER BY e.created_at, e.id""",
            (day,))

    def planned_entries(self, start: str, end: str) -> list[dict]:
        """What is planned and not eaten yet from ``start`` to ``end``, by day,
        with its name, amount, photo, portion, calories and macros (its own
        values when it has them) and ``customized``, as ``entries_for_day``: for
        the quick-log page. One query."""
        values = ",".join(
            f"COALESCE(ct.{k}, nt.{k}, f.{k} * e.grams / 100.0) AS {k}"
            for k in ("energy_kcal", "protein_g", "carbs_g", "fat_g"))
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.day, e.id AS entry_id, e.grams, e.food_id,
                       COALESCE(f.version_of, f.id) AS base_id,
                       CASE WHEN ct.entry_id IS NOT NULL THEN 1 ELSE 0 END
                           AS customized,
                       f.serving_grams, {_ENTRY_PHOTO},
                       COALESCE(NULLIF(nt.override_name, ''), f.name) AS name,
                       p.name AS group_name, {values}
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN products p ON p.id = f.group_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day BETWEEN ? AND ? AND e.planned = 1
                ORDER BY e.day, e.created_at, e.id""", (start, end))

    def once_foods(self, days: int = 365) -> list[dict]:
        """Foods logged "just this once" (kept out of the library) in the last
        ``days`` days, newest first: each food's row with ``last_day`` and
        ``last_grams`` (its latest entry). For logging the same thing again
        with the same values. Two queries."""
        since = (clock.today() - timedelta(days=days)).isoformat()
        rows = self.db.query(
            """SELECT e.food_id, e.day, e.grams FROM log_entries e
               JOIN foods f ON f.id = e.food_id
               WHERE f.archived = 1 AND f.is_custom = 1 AND f.version_of IS NULL
                 AND e.day >= ? ORDER BY e.day DESC, e.id DESC""", (since,))
        latest: dict[int, dict] = {}
        for r in rows:
            latest.setdefault(r["food_id"], r)
        foods = self.get_foods(latest)
        return [{**foods[i], "last_day": r["day"], "last_grams": r["grams"]}
                for i, r in latest.items() if i in foods]

    def entries_by_id(self, entry_ids) -> dict[int, dict]:
        """``{entry_id: row}`` for these entries, planned ones too, each with
        its day, grams, name (as on Today), whether it is planned and its
        energy, and ``customized`` when it has its own ingredient amounts.
        One query, whatever the number."""
        ids = sorted({int(i) for i in entry_ids})
        if not ids:
            return {}
        rows = self.db.query(
            f"""{self._override_ctes()}
                SELECT e.id AS entry_id, e.day, e.grams, e.food_id, e.planned,
                       e.eaten_at, f.is_meal,
                       CASE WHEN ct.entry_id IS NOT NULL THEN 1 ELSE 0 END
                           AS customized,
                       COALESCE(NULLIF(nt.override_name, ''), f.name) AS name,
                       p.name AS group_name,
                       COALESCE(ct.energy_kcal, nt.energy_kcal,
                                f.energy_kcal * e.grams / 100.0) AS energy_kcal
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN products p ON p.id = f.group_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.id IN ({','.join('?' * len(ids))})""", ids)
        return {r["entry_id"]: r for r in rows}

    @_atomic
    def apply_entry_changes(self, changes: list[dict]) -> None:
        """Change entries that are already logged, all or nothing (what the
        assistant proposed and he applied). Each change is ``{"entry_id",
        "action"}`` with ``action``: "amount" (``grams``: an entry with its
        own ingredient amounts keeps them, scaled), "move" (``day``),
        "remove", or "eaten" (a planned entry becomes a real one)."""
        for c in changes:
            entry_id, action = int(c["entry_id"]), c["action"]
            if action == "amount":
                parts = self.entry_components(entry_id)
                grams = float(c["grams"])
                if parts:
                    total = sum(p["grams"] for p in parts) or 1.0
                    self.update_entry_components(entry_id, [
                        {"food_id": p["food_id"], "grams": p["grams"] * grams / total}
                        for p in parts])
                else:
                    self.update_entry_grams(entry_id, grams)
            elif action == "move":
                self.move_entry_to_day(entry_id, c["day"])
            elif action == "remove":
                self.delete_entry(entry_id)
            elif action == "eaten":
                self.mark_entry_actual(entry_id)
            else:
                raise ValueError(f"unknown change {action!r}")

    def entries_for_range(self, start: str, end: str) -> list[dict]:
        """Like entries_for_day, but across a day range: every entry's day,
        food, and per-entry nutrient totals, newest day first (chronological
        within a day) — the raw material for a scrollable diary view."""
        coalesced = ",".join(
            f"COALESCE(ct.{k}, nt.{k}, f.{k} * e.grams / 100.0) AS {k}"
            for k in NUTRIENT_KEYS)
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.day, e.id AS entry_id, e.grams, e.food_id, e.eaten_at,
                       COALESCE(f.version_of, f.id) AS base_id, f.is_meal,
                       f.is_estimate, f.is_custom, f.group_id,
                       CASE WHEN ct.entry_id IS NOT NULL THEN 1 ELSE 0 END
                           AS customized,
                       CASE WHEN nt.entry_id IS NOT NULL THEN 1 ELSE 0 END
                           AS nutrients_customized,
                       COALESCE(NULLIF(nt.override_name, ''), f.name) AS name,
                       f.brand, f.serving_grams, f.serving_label,
                       {_ENTRY_PHOTO}, p.name AS group_name, {coalesced}
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN products p ON p.id = f.group_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day BETWEEN ? AND ? AND e.planned = 0
                ORDER BY e.day DESC, e.created_at ASC, e.id ASC""",
            (start, end))

    def eaten_with_time(self, start: str, end: str) -> list[dict]:
        """Every entry eaten *with a time* from ``start`` to ``end`` whose food
        is still in the library, with what a list shows of it (name, amount,
        photo, calories), newest first: for the meals that come back
        (usualmeals.py). One query."""
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.day, e.id AS entry_id, e.eaten_at, e.grams,
                       COALESCE(f.version_of, f.id) AS base_id, f.group_id,
                       COALESCE(NULLIF(nt.override_name, ''), f.name) AS name,
                       p.name AS group_name, f.image_path, f.icon,
                       COALESCE(ct.energy_kcal, nt.energy_kcal,
                                f.energy_kcal * e.grams / 100.0) AS energy_kcal
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                JOIN foods base ON base.id = COALESCE(f.version_of, f.id)
                LEFT JOIN products p ON p.id = f.group_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day BETWEEN ? AND ? AND e.planned = 0
                  AND e.eaten_at IS NOT NULL AND base.archived = 0
                ORDER BY e.day DESC, e.id DESC""",
            (start, end))

    def timed_entries(self, start: str, end: str) -> list[dict]:
        """What he ate *with a time* from ``start`` to ``end``: ``day``,
        ``eaten_at`` ("HH:MM", when he started eating), ``energy_kcal``,
        ``carbs_g`` and ``protein_g`` per entry, in no particular order.
        Days marked "not fully logged" are left out (the bite that matters
        may be the one not logged), and an entry without a time is never
        given one. One query; for the analyses that set food against the
        watch by the hour (foodsleep.py)."""
        def total(key: str) -> str:
            return f"COALESCE(ct.{key}, nt.{key}, f.{key} * e.grams / 100.0) AS {key}"
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.day, e.eaten_at, {total("energy_kcal")},
                       {total("carbs_g")}, {total("protein_g")}
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day BETWEEN ? AND ? AND e.planned = 0
                  AND e.eaten_at IS NOT NULL
                  AND e.day NOT IN (SELECT day FROM day_flags WHERE partial = 1)""",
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

    # --- body weight ---------------------------------------------------------
    def weights(self, start: str | None = None, end: str | None = None) -> list[dict]:
        """``[{day, weight_kg}]`` oldest first, optionally within a range."""
        return self.db.query(
            "SELECT day, weight_kg FROM body_log WHERE day >= ? AND day <= ? "
            "ORDER BY day", (start or "0000-00-00", end or "9999-99-99"))

    def set_weight(self, day: str, weight_kg: float) -> None:
        """Save the weight for ``day``; a second value that day replaces it."""
        now = _now()
        self.db.execute(
            "INSERT INTO body_log(day, weight_kg, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(day) DO UPDATE SET weight_kg=?, updated_at=?",
            (day, float(weight_kg), now, float(weight_kg), now))

    def delete_weight(self, day: str) -> None:
        self.db.execute("DELETE FROM body_log WHERE day = ?", (day,))

    # --- days that were not fully logged ------------------------------------
    def partial_days(self) -> set[str]:
        """Days marked "not fully logged". They stay in the diary and on
        Today, but statistics leave them out (``daily_totals_range``)."""
        return {r["day"] for r in self.db.query(
            "SELECT day FROM day_flags WHERE partial = 1")}

    def is_day_partial(self, day: str) -> bool:
        return self.db.query_one(
            "SELECT day FROM day_flags WHERE day = ? AND partial = 1",
            (day,)) is not None

    def set_day_partial(self, day: str, partial: bool) -> None:
        now = _now()
        self.db.execute(
            "INSERT INTO day_flags(day, partial, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(day) DO UPDATE SET partial=?, updated_at=?",
            (day, int(partial), now, int(partial), now))

    # --- experiments ----------------------------------------------------------
    def experiments(self) -> list[dict]:
        """Every experiment, the latest start first."""
        return self.db.query(
            "SELECT id, name, start_day, end_day, note, food_id, "
            "COALESCE(design, 'before_after') AS design, seed FROM experiments "
            "ORDER BY start_day DESC, id DESC")

    def add_experiment(self, name: str, start_day: str, end_day: str,
                       note: str = "", food_id: int | None = None,
                       coin_flip: bool = False) -> int:
        """``coin_flip``: the app says per day whether it is a day with the
        change (``experiments.flip``). Its seed is drawn here, once, and never
        changes, so a day's side never does either."""
        if end_day < start_day:
            raise ValueError("an experiment cannot end before it starts")
        if not (name or "").strip():
            raise ValueError("an experiment needs a name")
        return self.db.insert(
            "INSERT INTO experiments(name, start_day, end_day, note, food_id, "
            "design, seed, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (name.strip(), start_day, end_day, (note or "").strip() or None,
             food_id, "coin_flip" if coin_flip else "before_after",
             secrets.randbelow(2 ** 31) if coin_flip else None, _now()))

    def end_experiment(self, experiment_id: int, end_day: str) -> None:
        """Move the last day (to stop early, or to carry on longer). Never
        before the first day."""
        self.db.execute(
            "UPDATE experiments SET end_day = CASE WHEN ? < start_day THEN start_day "
            "ELSE ? END WHERE id = ?", (end_day, end_day, experiment_id))

    def delete_experiment(self, experiment_id: int) -> None:
        self.db.execute("DELETE FROM experiments WHERE id = ?", (experiment_id,))

    def food_grams_by_day(self, food_ids: list[int], start: str,
                          end: str) -> dict[str, float]:
        """Grams per day of these foods together (the variations of one
        product, say), counting what was eaten inside meals too."""
        out: dict[str, float] = {}
        for food_id in food_ids:
            for day, grams in self._food_grams_per_entry(food_id, start, end):
                out[day] = out.get(day, 0.0) + grams
        return {day: grams for day, grams in out.items() if grams > 0}

    # --- the kind of day ------------------------------------------------------
    def day_kinds(self, start: str | None = None, end: str | None = None) -> dict[str, str]:
        """``{day: kind}`` for the days he gave a label himself, optionally in a
        range; "" is a day he wants none on (``set_day_kind``). To compare or
        show days use ``daytypes.by_day`` / ``of_day``, which add the watch's."""
        return {r["day"]: r["kind"] for r in self.db.query(
            "SELECT day, kind FROM day_flags WHERE kind IS NOT NULL "
            "AND day >= ? AND day <= ?",
            (start or "0000-00-00", end or "9999-99-99"))}

    def day_kind(self, day: str) -> str | None:
        row = self.db.query_one("SELECT kind FROM day_flags WHERE day = ?", (day,))
        return row["kind"] if row else None

    def set_day_kind(self, day: str, kind: str | None) -> None:
        """Label a day, or take his own label off with None: then the watch may
        label it (``daytypes``). "" is no label, and none from the watch either.
        The not-fully-logged flag of the day is left as it is."""
        kind = None if kind is None else kind.strip()
        now = _now()
        self.db.execute(
            "INSERT INTO day_flags(day, partial, kind, updated_at) VALUES(?,0,?,?) "
            "ON CONFLICT(day) DO UPDATE SET kind=?, updated_at=?",
            (day, kind, now, kind, now))

    def daily_totals_range(self, start: str, end: str,
                           include_partial: bool = False) -> list[dict]:
        """Totals per logged day. Days marked "not fully logged" are left out
        unless ``include_partial``: every average, record and correlation is
        built on this, and half a day would drag them down."""
        skip = ("" if include_partial else
                " AND e.day NOT IN (SELECT day FROM day_flags WHERE partial = 1)")
        sums = ",".join(
            f"COALESCE(SUM(COALESCE(ct.{k}, nt.{k}, f.{k} * e.grams / 100.0)),0) AS {k}"
            for k in NUTRIENT_KEYS)
        return self.db.query(
            f"""{self._override_ctes()}
                SELECT e.day, {sums} FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.day BETWEEN ? AND ? AND e.planned = 0{skip}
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
            """SELECT COALESCE(f.version_of, f.id) AS food_id, e.grams,
                      f.price, f.price_grams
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
        since = (clock.today() - timedelta(days=days)).isoformat()
        rows = self.db.query(
            """SELECT f.*, p.name AS group_name, COUNT(DISTINCT e.day) AS log_count
               FROM log_entries e JOIN foods v ON v.id = e.food_id
               JOIN foods f ON f.id = COALESCE(v.version_of, v.id)
               LEFT JOIN products p ON p.id = f.group_id
               WHERE e.day >= ? AND e.planned = 0 AND f.archived = 0
               GROUP BY f.id, p.name
               ORDER BY f.id""", (since,))
        rows.sort(key=lambda f: (-f["log_count"], _nocase(f["name"])))
        return rows[:limit]

    def evening_foods(self, start: str, end: str, from_time: str = "17:00",
                      limit: int = 30) -> list[dict]:
        """The foods eaten at or after ``from_time`` between ``start`` and
        ``end`` (entries with a known time only), most often first, as
        ``get_foods`` rows plus ``times``. Archived foods are left out."""
        rows = self.db.query(
            "SELECT COALESCE(f.version_of, f.id) AS food_id, COUNT(*) AS times "
            "FROM log_entries e JOIN foods f ON f.id = e.food_id "
            "WHERE e.day >= ? AND e.day <= ? AND e.planned = 0 "
            "AND e.eaten_at IS NOT NULL AND e.eaten_at >= ? "
            "GROUP BY COALESCE(f.version_of, f.id)", (start, end, from_time))
        rows.sort(key=lambda r: (-r["times"], r["food_id"]))
        foods = self.get_foods([r["food_id"] for r in rows])
        out = []
        for r in rows:
            food = foods.get(r["food_id"])
            if food and not food.get("archived"):
                out.append({**food, "times": r["times"]})
        return out[:limit]

    def recent_foods(self, limit: int = 18, days: int = 60) -> list[dict]:
        """The foods to offer first when adding: what you logged lately, most
        likely first. One row per product: the variations of a product count
        together, and the row is the variation logged most recently, with
        ``variations_logged`` saying how many different ones were (more than
        one: let the user choose, see the add sheet). Each row is the food as
        ``get_food`` returns it plus ``last_grams`` and ``last_day`` (the most
        recent time) and ``recency``, the score they are ordered by: every
        time it was logged in the last ``days`` days counts, and counts half
        as much for every 10 days ago it was. Archived foods (one-off custom
        foods included) are left out."""
        today = clock.today()
        since = (today - timedelta(days=days)).isoformat()
        rows = self.db.query(
            """SELECT f.*, p.name AS group_name,
                      e.day AS last_day, e.grams AS last_grams
               FROM log_entries e JOIN foods v ON v.id = e.food_id
               JOIN foods f ON f.id = COALESCE(v.version_of, v.id)
               LEFT JOIN products p ON p.id = f.group_id
               WHERE e.day >= ? AND e.day <= ? AND e.planned = 0 AND f.archived = 0
               ORDER BY e.day, e.id""", (since, today.isoformat()))
        best: dict = {}
        seen: dict = {}
        for r in rows:                      # oldest first: the last one wins
            key = ("product", r["group_id"]) if r["group_id"] else ("food", r["id"])
            age = (today - date.fromisoformat(r["last_day"])).days
            score = best.get(key, {}).get("recency", 0.0) + 0.5 ** (age / 10)
            seen.setdefault(key, set()).add(r["id"])
            best[key] = {**r, "recency": score}
        for key, row in best.items():
            row["variations_logged"] = len(seen[key])
        found = sorted(best.values(),
                       key=lambda f: (-f["recency"], _nocase(f["name"]), f["id"]))
        return found[:limit]

    def _food_grams_per_entry(self, food_id: int, start: str,
                              end: str) -> list[tuple[str, float]]:
        """``(day, grams of this food)`` for every entry in the range that
        can contain it: logged directly, via a meal's per-day override, or
        via a meal's saved recipe scaled to the amount logged."""
        entries = self.db.query(
            "SELECT id, day, food_id, grams FROM log_entries "
            "WHERE day BETWEEN ? AND ? AND planned = 0", (start, end))
        foods, entry_comps, recipes = self._meal_parts(start, end)
        # The food and its earlier versions (see _freeze_before).
        ids = {food_id} | {fid for fid, f in foods.items() if f["version_of"] == food_id}
        out: list[tuple[str, float]] = []
        for e in entries:
            if e["food_id"] in ids:
                out.append((e["day"], e["grams"]))
                continue
            f = foods.get(e["food_id"])
            if not f or not f["is_meal"]:
                continue
            overrides = entry_comps.get(e["id"], [])
            if overrides:
                comps = [(c["food_id"], c["grams"]) for c in overrides]
            else:
                recipe = recipes.get(e["food_id"], [])
                recipe_total = sum(c["grams"] for c in recipe) or 1.0
                scale = e["grams"] / recipe_total
                comps = [(c["food_id"], c["grams"] * scale) for c in recipe]
            out.append((e["day"], sum(g for cid, g in comps if cid in ids)))
        return out

    def food_consumption_grams(self, food_id: int, start: str, end: str) -> float:
        """Total grams of this specific food actually eaten within a day
        range (inclusive) — counting it whether logged directly, via a
        meal's per-day override that still includes it, or via a meal's
        saved recipe scaled to the amount actually logged that day. Same
        "does this entry really contain the food" expansion as
        ``product_nutrient_breakdown``, just returning raw grams for one
        food instead of a nutrient total for every product."""
        total = 0.0
        for _day, grams in self._food_grams_per_entry(food_id, start, end):
            total += grams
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
        today = clock.today()
        # The food and its earlier versions (see _freeze_before).
        same = "(SELECT id FROM foods WHERE id = ? OR version_of = ?)"
        match = (
            f"(e.food_id IN {same} "
            "OR EXISTS (SELECT 1 FROM log_entry_components lec "
            f"WHERE lec.entry_id = e.id AND lec.food_id IN {same} AND lec.grams > 0) "
            "OR (NOT EXISTS (SELECT 1 FROM log_entry_components lec2 "
            "WHERE lec2.entry_id = e.id) "
            "AND EXISTS (SELECT 1 FROM meal_components mc "
            f"WHERE mc.meal_id = e.food_id AND mc.food_id IN {same} AND mc.grams > 0)))"
        )
        params = (food_id,) * 6

        # Everything below used to be about 25 queries (each period asked
        # again for its count, its grams and its logged days). Now: one for
        # the counts, one for the logged days, and one pass over the entries.
        since = {key: (today - timedelta(days=days)).isoformat()
                 for key, days in (("week", 7), ("month", 30), ("year", 365))}
        counts = ", ".join(
            f"COUNT(DISTINCT CASE WHEN e.day >= ? THEN e.day END) AS {key}"
            for key in since)
        row = self.db.query_one(
            f"SELECT MAX(e.day) AS last_day, COUNT(DISTINCT e.day) AS total, "
            f"{counts} FROM log_entries e WHERE {match} AND e.planned = 0",
            (*since.values(), *params))

        logged = [r["day"] for r in self.db.query(
            "SELECT DISTINCT day FROM log_entries WHERE planned = 0")]
        end = today.isoformat()
        starts = dict(since)
        if logged:
            starts["all"] = min(logged)
        eaten = (self._food_grams_per_entry(food_id, min(starts.values()), end)
                 if logged else [])
        total_grams: dict[str, float] = {}
        avg_grams: dict[str, float] = {}
        for key in ("week", "month", "year", "all"):
            start = starts.get(key)
            if start is None:
                total_grams[key], avg_grams[key] = 0.0, 0.0
                continue
            total = 0.0
            for d, grams in eaten:
                if start <= d <= end:
                    total += grams
            days = sum(1 for d in logged if start <= d <= end)
            total_grams[key] = total
            avg_grams[key] = total / days if days > 0 else 0.0

        return {
            "last_day": row["last_day"] if row else None,
            "total": row["total"] if row else 0,
            "week": row["week"] if row else 0,
            "month": row["month"] if row else 0,
            "year": row["year"] if row else 0,
            "total_grams": total_grams, "avg_grams": avg_grams,
        }

    def logged_months(self) -> list[str]:
        """The months ("YYYY-MM") with something logged, newest first."""
        return [r["month"] for r in self.db.query(
            "SELECT DISTINCT substr(day, 1, 7) AS month FROM log_entries "
            "WHERE planned = 0 ORDER BY month DESC")]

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
        today = clock.today()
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

    def watch_nights(self) -> list[dict]:
        """Every day the watch has a night's HRV or a resting heart rate of,
        oldest first: ``day`` (the day he woke up), ``hrv`` (ms, last night's
        average) and ``resting_hr``; either can be None. One query."""
        return self.db.query(
            "SELECT x.day, h.last_night_avg AS hrv, d.resting_hr "
            "FROM (SELECT day FROM garmin_hrv UNION SELECT day FROM garmin_days) x "
            "LEFT JOIN garmin_hrv h ON h.day = x.day "
            "LEFT JOIN garmin_days d ON d.day = x.day "
            "WHERE h.last_night_avg IS NOT NULL OR d.resting_hr IS NOT NULL "
            "ORDER BY x.day")

    def watch_days(self) -> list[dict]:
        """Every day the watch has a summary of, oldest first: ``day``,
        ``active_kcal``, ``resting_kcal``, ``steps``, ``resting_hr``; any can
        be None. One query, no raw records."""
        return self.db.query(
            "SELECT day, active_kcal, resting_kcal, steps, resting_hr "
            "FROM garmin_days ORDER BY day")

    def battery_days(self, start: str, end: str) -> list[dict]:
        """Garmin's Body Battery per day from ``start`` to ``end``, oldest
        first (``garmin.BATTERY_DETAILS``), for days that have a level. One
        query, no raw records."""
        return self.db.query(
            f"SELECT day, {', '.join(garmin.BATTERY_DETAILS)} FROM garmin_days "
            "WHERE day BETWEEN ? AND ? AND bb_latest IS NOT NULL ORDER BY day",
            (start, end))

    def nights(self) -> list[dict]:
        """Every night the watch has anything of, oldest first, under the day
        he woke up: ``sleep_s``, the stages (``deep_s``, ``light_s``,
        ``rem_s``, ``awake_s``), ``score`` (Garmin's, 0 to 100),
        ``start_local`` and ``end_local`` (when he fell asleep and woke, his
        own clock), ``avg_hr``, ``awake_count``, ``hrv`` (ms) and
        ``resting_hr``; any can be None. One query, no raw records."""
        return self.db.query(
            "SELECT x.day, s.sleep_s, s.deep_s, s.light_s, s.rem_s, s.awake_s, "
            "s.score, s.start_local, s.end_local, s.avg_hr, s.awake_count, "
            "h.last_night_avg AS hrv, d.resting_hr "
            "FROM (SELECT day FROM garmin_sleep UNION SELECT day FROM garmin_hrv) x "
            "LEFT JOIN garmin_sleep s ON s.day = x.day "
            "LEFT JOIN garmin_hrv h ON h.day = x.day "
            "LEFT JOIN garmin_days d ON d.day = x.day "
            "ORDER BY x.day")

    def drinking_evenings(self, limit: int = 90) -> list[str]:
        """The most recent nights (newest first, at most ``limit``) he logged a
        drink on *with a time*, so there is something to model a blood level
        from (see ``bloodalcohol``). A day whose drinks all went in without a
        time is left out: they cannot be placed on a curve and the app never
        invents an ``eaten_at``. One query.

        A day whose drinking is over before ``NIGHT_FROM`` and that follows a
        day with drinks of its own is the small hours of that night, not a
        night: it is shown under the day the night began (``the_night``) and
        would otherwise be in the list twice.

        Partial days count here, unlike every statistic: a night out is
        often exactly the day he did not log his food.
        """
        alcohol = ("COALESCE(ct.alcohol_g, nt.alcohol_g, "
                   "f.alcohol_g * e.grams / 100.0)")
        rows = self.db.query(
            f"""{self._override_ctes()}
                SELECT e.day, e.eaten_at, {alcohol} AS alcohol_g
                FROM log_entries e JOIN foods f ON f.id = e.food_id
                LEFT JOIN comp_totals ct ON ct.entry_id = e.id
                LEFT JOIN nutrient_totals nt ON nt.entry_id = e.id
                WHERE e.planned = 0 AND e.eaten_at IS NOT NULL
                  AND {alcohol} > 0
                ORDER BY e.day DESC""")
        drank: dict[str, float] = {}
        latest: dict[str, float] = {}
        for row in rows:
            day, when = row["day"], clock.day_hours(row["eaten_at"])
            drank[day] = drank.get(day, 0.0) + (row["alcohol_g"] or 0.0)
            latest[day] = max(latest.get(day, when), when)
        nights = []
        for day in sorted(drank, reverse=True):
            if drank[day] < bloodalcohol.SOBER_BELOW_G:
                continue
            before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
            if latest[day] < bloodalcohol.NIGHT_FROM and before in drank:
                continue                      # the small hours of that night
            nights.append(day)
        return nights[:limit]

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
        today = clock.today()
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
        """[{id, name, group_name, image_path, is_meal, serving_grams, times,
        grams, last_day}, ...]
        of every food effectively eaten in a day range (inclusive),
        most-eaten first. ``times`` counts distinct days, not entries — eating
        a food several times in one day still only counts as one "time
        eaten" that day. ``grams`` is everything eaten of it in the range
        (the same as ``food_consumption_grams``).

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
                recipe_total AS (
                    SELECT meal_id, SUM(grams) AS grams FROM meal_components
                    GROUP BY meal_id
                ),
                effective AS (
                    SELECT e.id AS entry_id, e.food_id AS product_id, e.grams AS grams
                    FROM log_entries e
                    WHERE e.day BETWEEN ? AND ? AND e.planned = 0

                    UNION ALL

                    SELECT e.id, mc.food_id, e.grams * mc.grams / rt.grams
                    FROM log_entries e
                    JOIN foods f ON f.id = e.food_id AND f.is_meal = 1
                    LEFT JOIN override_present op ON op.entry_id = e.id
                    JOIN meal_components mc
                         ON mc.meal_id = e.food_id AND mc.grams > 0
                    JOIN recipe_total rt ON rt.meal_id = mc.meal_id
                    WHERE op.entry_id IS NULL AND e.day BETWEEN ? AND ?
                          AND e.planned = 0

                    UNION ALL

                    SELECT e.id, lec.food_id, lec.grams
                    FROM log_entries e
                    JOIN log_entry_components lec ON lec.entry_id = e.id
                    WHERE lec.grams > 0 AND e.day BETWEEN ? AND ?
                          AND e.planned = 0
                )
                SELECT f.id, f.name, f.image_path, f.is_meal, f.serving_grams,
                       p.name AS group_name, COUNT(DISTINCT e2.day) AS times,
                       SUM(eff.grams) AS grams, MAX(e2.day) AS last_day
                FROM effective eff
                JOIN foods v ON v.id = eff.product_id
                JOIN foods f ON f.id = COALESCE(v.version_of, v.id)
                LEFT JOIN products p ON p.id = f.group_id
                JOIN log_entries e2 ON e2.id = eff.entry_id
                WHERE f.archived = 0
                GROUP BY f.id, f.name, f.image_path, f.is_meal, f.serving_grams, p.name
                ORDER BY f.id""",
            (start, end, start, end, start, end))
        for r in rows:
            r["grams"] = round(r["grams"] or 0.0, 1)
        rows.sort(key=lambda r: (-r["times"], _nocase(r["name"])))
        return rows

    def meal_component_pairs(self) -> list[dict]:
        """[{meal_id, food_id}, ...] for every saved meal recipe — the raw
        membership data behind ``meal_components``, for callers that need
        the whole map at once rather than one meal at a time."""
        return self.db.query("SELECT meal_id, food_id FROM meal_components")

    def _meal_parts(self, start: str, end: str) -> tuple[dict, dict, dict]:
        """(foods, entry_comps, recipes) for expanding the entries of a day
        range, in three queries instead of a few per entry: online every
        query is a round trip (see Pitfalls in CLAUDE.md).

        - foods: {id: the row ``get_food`` returns}
        - entry_comps: {entry_id: [{food_id, grams}, ...]}, the rows (and
          order) ``entry_components`` returns, for the range's actual entries
        - recipes: {meal_id: [{food_id, grams}, ...]}, as ``meal_components``"""
        foods = {r["id"]: r for r in self.db.query(
            """SELECT f.*, p.name AS group_name FROM foods f
               LEFT JOIN products p ON p.id = f.group_id""")}
        entry_comps: dict[int, list[dict]] = {}
        for r in self.db.query(
                """SELECT lec.entry_id, lec.food_id, lec.grams
                   FROM log_entry_components lec
                   JOIN log_entries e ON e.id = lec.entry_id
                   JOIN foods f ON f.id = lec.food_id
                   WHERE e.day BETWEEN ? AND ? AND e.planned = 0
                   ORDER BY lec.id""", (start, end)):
            entry_comps.setdefault(r["entry_id"], []).append(r)
        recipes: dict[int, list[dict]] = {}
        for r in self.db.query(
                """SELECT mc.meal_id, mc.food_id, mc.grams
                   FROM meal_components mc JOIN foods f ON f.id = mc.food_id
                   ORDER BY mc.id"""):
            recipes.setdefault(r["meal_id"], []).append(r)
        return foods, entry_comps, recipes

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
        scaled to the amount actually logged.

        An earlier version of a food (see ``_freeze_before``) comes back as
        that food (``base_food``): its id, with the version's own values, so
        per-food totals count it with the food."""
        entries = self.db.query(
            "SELECT id, day, food_id, grams FROM log_entries "
            "WHERE day BETWEEN ? AND ? AND planned = 0", (start, end))
        overrides = {r["entry_id"]: r for r in self.db.query(
            """SELECT len.* FROM log_entry_nutrients len
               JOIN log_entries e ON e.id = len.entry_id
               WHERE e.day BETWEEN ? AND ? AND e.planned = 0""", (start, end))}
        foods, entry_comps, recipes = self._meal_parts(start, end)
        foods = {fid: base_food(f) for fid, f in foods.items()}
        food = foods.get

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
            comps = entry_comps.get(e["id"], [])
            if comps:
                parts = [(c["food_id"], c["grams"]) for c in comps]
            else:
                recipe = recipes.get(e["food_id"], [])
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
        return self.product_nutrient_breakdowns(start, end, [nutrient_key])[nutrient_key]

    def product_nutrient_breakdowns(self, start: str, end: str,
                                    nutrient_keys) -> dict[str, dict[int, float]]:
        """``product_nutrient_breakdown`` for several nutrients at once:
        {nutrient_key: {food_id: amount}}, expanding the entries only once."""
        out: dict[str, dict[int, float]] = {k: {} for k in nutrient_keys}
        for x in self.expanded_entries(start, end):
            fid = x["food"]["id"]
            for key, totals in out.items():
                totals[fid] = (totals.get(fid, 0.0) +
                               (x["per100"][key] or 0) * x["grams"] / 100.0)
        return out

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
                # An earlier version counts as its food (see base_food).
                row = {"food_id": cf["version_of"] or cid, "name": variation_label(cf),
                      "image_path": cf["image_path"], "group_id": cf["group_id"],
                      "group_name": cf["group_name"]}
                for k in NUTRIENT_KEYS:
                    row[k] = (cf[k] or 0) * cgrams / 100.0
                rows.append(row)
        return rows

    # --- saved plans -----------------------------------------------------
    @_atomic
    def save_plan(self, name: str, items: list[dict],
                 grade: float | None) -> int:
        """Save a Plan a day draft ([{food_id, grams, comps?, nutrients?},
        ...]) under ``name`` with its day grade at save time, so it can be
        revisited later. ``comps`` (a meal's picked ingredient amounts) or
        ``nutrients`` (a product's picked per-100g override) is carried
        along per item, same as a logged entry's own tweak, so reloading the
        plan doesn't silently fall back to the food's standard values."""
        plan_id = self.db.insert(
            "INSERT INTO saved_plans(name, grade, created_at) VALUES(?,?,?)",
            (name, grade, _now()))
        for it in items:
            item_id = self.db.insert(
                "INSERT INTO saved_plan_items(plan_id, food_id, grams) "
                "VALUES(?,?,?)", (plan_id, it["food_id"], float(it["grams"])))
            if it.get("comps"):
                for c in it["comps"]:
                    self.db.execute(
                        "INSERT INTO saved_plan_item_components"
                        "(item_id, food_id, grams) VALUES(?,?,?)",
                        (item_id, c["food_id"], float(c["grams"])))
            elif it.get("nutrients"):
                cols = ",".join(NUTRIENT_KEYS)
                placeholders = ",".join("?" for _ in NUTRIENT_KEYS)
                values = _override_values(it["nutrients"])
                self.db.execute(
                    f"INSERT INTO saved_plan_item_nutrients(item_id,{cols}) "
                    f"VALUES(?,{placeholders})", (item_id, *values))
        return plan_id

    def saved_plans(self) -> list[dict]:
        """Every saved plan, best grade first — ungraded plans (no goal was
        enabled at save time) sort last, newest first within a tie."""
        return self.db.query(
            """SELECT * FROM saved_plans
               ORDER BY CASE WHEN grade IS NULL THEN 1 ELSE 0 END,
                        grade DESC, created_at DESC, id DESC""")

    def get_saved_plan(self, plan_id: int) -> dict | None:
        return self.db.query_one(
            "SELECT * FROM saved_plans WHERE id = ?", (plan_id,))

    def saved_plan_items(self, plan_id: int) -> list[dict]:
        return self.db.query(
            """SELECT spi.id AS item_id, spi.food_id, spi.grams, f.name,
                      f.image_path,
                      CASE WHEN spic.item_id IS NOT NULL THEN 1 ELSE 0 END
                          AS customized,
                      CASE WHEN spin.item_id IS NOT NULL THEN 1 ELSE 0 END
                          AS nutrients_customized
               FROM saved_plan_items spi JOIN foods f ON f.id = spi.food_id
               LEFT JOIN (SELECT DISTINCT item_id FROM saved_plan_item_components)
                      spic ON spic.item_id = spi.id
               LEFT JOIN saved_plan_item_nutrients spin ON spin.item_id = spi.id
               WHERE spi.plan_id = ? ORDER BY spi.id""", (plan_id,))

    def saved_plan_item_components(self, item_id: int) -> list[dict]:
        return self.db.query(
            """SELECT spic.food_id, spic.grams, f.name, f.image_path,
                      f.serving_grams, f.serving_label, p.name AS group_name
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
               ORDER BY kcal DESC, spi.id LIMIT ?""", (plan_id, limit))

    def delete_saved_plan(self, plan_id: int) -> None:
        self.db.execute("DELETE FROM saved_plans WHERE id = ?", (plan_id,))


    # ---- the chat's conversations, kept for a day (pages/ask.py) ---------------
    CHAT_KEEP_HOURS = 24

    def _chat_cutoff(self) -> str:
        return (datetime.now(timezone.utc) - timedelta(hours=self.CHAT_KEEP_HOURS)
                ).strftime("%Y-%m-%d %H:%M:%S")

    @_atomic
    def save_conversation(self, conversation_id: str | None, title: str,
                          messages: str) -> str:
        """Keep a conversation (``messages`` as JSON text) and return its id
        (a random key): a new row when ``conversation_id`` is None or no longer
        kept. Every save also deletes the conversations not touched for
        CHAT_KEEP_HOURS."""
        # to the microsecond: newest first must hold for two saves in one second
        # (the id is random, so it cannot break the tie); still compares as text
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
        self.db.execute("DELETE FROM chat_conversations WHERE updated_at < ?",
                        (self._chat_cutoff(),))
        if conversation_id is not None and self.db.query_one(
                "SELECT id FROM chat_conversations WHERE id = ?", (conversation_id,)):
            self.db.execute("UPDATE chat_conversations SET title = ?, messages = ?, "
                            "updated_at = ? WHERE id = ?",
                            (title, messages, now, conversation_id))
            return conversation_id
        new_id = uuid.uuid4().hex
        self.db.execute("INSERT INTO chat_conversations(id, title, messages, "
                        "created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                        (new_id, title, messages, now[:19], now))
        return new_id

    def recent_conversations(self) -> list[dict]:
        """The conversations kept (touched in the last CHAT_KEEP_HOURS), newest
        first: id, title, created_at, updated_at (UTC). Without their messages."""
        return self.db.query("SELECT id, title, created_at, updated_at "
                             "FROM chat_conversations WHERE updated_at >= ? "
                             "ORDER BY updated_at DESC", (self._chat_cutoff(),))

    def get_conversation(self, conversation_id: str) -> dict | None:
        """One kept conversation with its messages (JSON text), or None when
        it is gone or older than CHAT_KEEP_HOURS."""
        return self.db.query_one("SELECT id, title, messages, updated_at "
                                 "FROM chat_conversations WHERE id = ? AND updated_at >= ?",
                                 (conversation_id, self._chat_cutoff()))

    # ---- the watch: what garmin_sync fetched (schema.py: garmin_*) -------------
    _GARMIN = {
        "garmin_days": ("day", ("active_kcal", "resting_kcal", "steps", "resting_hr",
                                *garmin.BATTERY_DETAILS)),
        "garmin_workouts": ("activity_id", ("parent_id", "day", "start_local", "type_key",
                                            "name", "duration_s", "kcal", "avg_hr",
                                            *garmin.WORKOUT_DETAILS)),
        "garmin_sleep": ("day", ("sleep_s", "deep_s", "light_s", "rem_s", "awake_s",
                                 *garmin.SLEEP_DETAILS)),
        "garmin_hrv": ("day", ("last_night_avg", "status")),
    }

    @_atomic
    def save_garmin(self, table: str, rows: list[dict]) -> int:
        """Store records of one kind (``table``: a key of ``_GARMIN``), each a
        dict with the table's columns and ``raw`` (the record as JSON text). A
        record that is there already (same day, same activity) is replaced by
        the new fetch; a workout he removed stays removed. Returns how many
        were stored."""
        key, columns = self._GARMIN[table]
        names = (key, *columns, "raw", "fetched_at")
        sql = (f"INSERT INTO {table}({', '.join(names)}) "
               f"VALUES({', '.join('?' * len(names))}) "
               f"ON CONFLICT({key}) DO UPDATE SET "
               + ", ".join(f"{c} = excluded.{c}" for c in names[1:]))
        now = _now()
        for row in rows:
            self.db.execute(sql, (row[key], *(row.get(c) for c in columns),
                                  row["raw"], now))
        return len(rows)

    def set_workout_removed(self, activity_id: int, removed: bool = True) -> None:
        """Take a workout out of the app, its parts with it, or put it back.
        The row stays: the sync fetches the last days again and would
        otherwise store it as new. Nothing changes at Garmin."""
        self.db.execute("UPDATE garmin_workouts SET removed = ? WHERE activity_id = ?",
                        (int(removed), activity_id))

    @staticmethod
    def _whole_workouts(rows: list[dict], start: str, end: str) -> list[dict]:
        """Rows of ``garmin_workouts`` (with ``removed``) as whole workouts
        that started from ``start`` to ``end``, each with its ``parts``;
        without the removed ones and the parts of a removed one."""
        by_id = {r["activity_id"]: {**r, "parts": []} for r in rows}
        top = []
        for row in by_id.values():
            parent = by_id.get(row["parent_id"])
            if row.pop("removed"):
                continue
            if parent is not None:
                parent["parts"].append(row)      # a removed parent is not handed out
            elif start <= row["day"] <= end:
                top.append(row)
        return top

    # the reps of a workout ``w`` (``workout_reps`` as ``n``)
    _REPS = ("n.total AS reps, n.average AS rep_pace, "
             "CASE WHEN n.activity_id IS NULL THEN 0 ELSE 1 END AS reps_read")

    def garmin_workouts(self, day: str) -> list[dict]:
        """The workouts that started on ``day``, in the order they started,
        without their raw records and without the ones he removed. A workout with parts has them as ``parts``
        (in order too), also a part that started after midnight; a part whose
        parent is not stored stands on its own."""
        rows = self.db.query(
            "SELECT w.activity_id, w.parent_id, w.day, w.start_local, w.type_key, "
            f"w.name, w.duration_s, w.kcal, w.avg_hr, w.removed, {self._REPS} "
            "FROM garmin_workouts w "
            "LEFT JOIN workout_reps n ON n.activity_id = w.activity_id "
            "WHERE w.day = ? "
            "OR w.parent_id IN (SELECT activity_id FROM garmin_workouts WHERE day = ?) "
            "OR w.activity_id IN (SELECT parent_id FROM garmin_workouts WHERE day = ?) "
            "ORDER BY w.start_local, w.activity_id", (day, day, day))
        return self._whole_workouts(rows, day, day)

    # whole workouts he did not remove: a part of a stored one is inside it
    _WHOLE = ("FROM garmin_workouts w LEFT JOIN garmin_workouts p "
              "ON p.activity_id = w.parent_id "
              "WHERE p.activity_id IS NULL AND COALESCE(w.removed, 0) = 0")

    # ... and that count as a workout (``activities.counts``); takes ``reps.ACTIVITY``
    _COUNTED = _WHOLE + " AND COALESCE(w.name, '') <> ?"

    def workout_types_by_day(self, start: str, end: str) -> dict[str, list[str]]:
        """Per day with a workout the types ("running"; "other" when Garmin
        gave none) of the whole workouts that started on it, RepCounter left
        out. One query."""
        out: dict[str, list[str]] = {}
        for row in self.db.query(
                f"SELECT w.day, w.type_key {self._COUNTED} AND w.day BETWEEN ? AND ? "
                "ORDER BY w.day, w.start_local, w.activity_id",
                (reps.ACTIVITY, start, end)):
            out.setdefault(row["day"], []).append(row["type_key"] or "other")
        return out

    def workout_types(self) -> dict[str, int]:
        """Every type of workout the watch recorded, with how many."""
        return {r["type_key"]: r["n"] for r in self.db.query(
            "SELECT COALESCE(w.type_key, 'other') AS type_key, COUNT(*) AS n "
            f"{self._WHOLE} "
            "GROUP BY COALESCE(w.type_key, 'other')")}

    def all_workouts(self) -> list[dict]:
        """Every whole workout he did not remove, oldest first, with its
        details (``garmin.WORKOUT_DETAILS``) and ``rating`` (his 1 to 5; None
        when skipped or never asked), without the raw records. One query; for
        the Activities page, which does its sums in Python
        (``activities.py``). A year of training is a few hundred rows."""
        details = ", ".join(f"w.{c}" for c in garmin.WORKOUT_DETAILS)
        return self.db.query(
            "SELECT w.activity_id, w.day, w.start_local, w.type_key, w.name, "
            f"w.duration_s, w.kcal, w.avg_hr, {details}, r.rating, {self._REPS} "
            "FROM garmin_workouts w "
            "LEFT JOIN garmin_workouts p ON p.activity_id = w.parent_id "
            "LEFT JOIN workout_ratings r ON r.activity_id = w.activity_id "
            "LEFT JOIN workout_reps n ON n.activity_id = w.activity_id "
            "WHERE p.activity_id IS NULL AND COALESCE(w.removed, 0) = 0 "
            "ORDER BY w.start_local, w.activity_id")

    def workouts_without_reps(self, name: str) -> list[dict]:
        """Whole workouts saved under ``name`` whose activity file was not
        read yet, newest first: ``activity_id`` and ``start_local``."""
        return self.db.query(
            f"SELECT w.activity_id, w.start_local {self._WHOLE} AND w.name = ? "
            "AND w.activity_id NOT IN (SELECT activity_id FROM workout_reps) "
            "ORDER BY w.start_local DESC, w.activity_id DESC", (name,))

    def save_reps(self, activity_id: int, total: int | None, average: float | None,
                  watch_average: int | None, pace: list) -> None:
        """Keep what a workout's activity file said about reps; all None and
        no ``pace`` when it has none, so that it is not asked for again."""
        self.db.execute(
            "INSERT INTO workout_reps(activity_id, total, average, watch_average, pace, "
            "fetched_at) VALUES(?,?,?,?,?,?) ON CONFLICT(activity_id) DO UPDATE SET "
            "total = excluded.total, average = excluded.average, "
            "watch_average = excluded.watch_average, pace = excluded.pace, "
            "fetched_at = excluded.fetched_at",
            (activity_id, total, average, watch_average,
             json.dumps(pace, separators=(",", ":")) if pace else None, _now()))

    def workout_reps(self, activity_id: int) -> dict | None:
        """The reps of one workout with its ``pace`` as a list of [second,
        reps a minute]; None when its file was not read or has none."""
        row = self.db.query_one(
            "SELECT total, average, watch_average, pace FROM workout_reps "
            "WHERE activity_id = ? AND (total IS NOT NULL OR pace IS NOT NULL)",
            (activity_id,))
        return row and {**row, "pace": json.loads(row["pace"] or "[]")}

    def rep_paces(self) -> dict[int, list]:
        """The pace of every workout that has one, as ``workout_reps`` gives
        it, by activity. One query, for RepCounter's own page."""
        return {row["activity_id"]: json.loads(row["pace"]) for row in self.db.query(
            "SELECT activity_id, pace FROM workout_reps WHERE pace IS NOT NULL")}

    def unrated_workouts(self, since: str) -> list[dict]:
        """Whole workouts that started on ``since`` or later and have no row
        in ``workout_ratings`` (not rated and not skipped), oldest first.
        One query. Which of
        them to ask about is ``workoutrating.to_ask``'s."""
        return self.db.query(
            "SELECT w.activity_id, w.day, w.start_local, w.type_key, w.name, "
            "w.duration_s, w.kcal, w.avg_hr, w.max_hr "
            f"{self._WHOLE} AND w.day >= ? "
            "AND w.activity_id NOT IN (SELECT activity_id FROM workout_ratings) "
            "ORDER BY w.start_local, w.activity_id", (since,))

    def rate_workout(self, activity_id: int, rating: int | None) -> None:
        """Save how a workout went: 1 to 5, or None for "skipped" (asked, left
        empty; the app does not ask again). A second answer replaces the first."""
        if rating is not None and rating not in (1, 2, 3, 4, 5):
            raise ValueError("A rating is 1 to 5.")
        now = _now()
        self.db.execute(
            "INSERT INTO workout_ratings(activity_id, rating, rated_at) VALUES(?,?,?) "
            "ON CONFLICT(activity_id) DO UPDATE SET rating = ?, rated_at = ?",
            (activity_id, rating, now, rating, now))

    def workout_ratings(self) -> dict[int, int | None]:
        """Every answer: the rating per activity, None for a skipped one."""
        return {r["activity_id"]: r["rating"] for r in self.db.query(
            "SELECT activity_id, rating FROM workout_ratings")}

    def worn_days(self, start: str) -> list[str]:
        """The days from ``start`` on that the watch counted steps on, oldest
        first (Garmin also has a summary of a day it was not worn), and none
        before his first workout: until then a day without one is not known to
        be a rest day."""
        return [r["day"] for r in self.db.query(
            "SELECT day FROM garmin_days WHERE day >= ? AND steps > 0 "
            f"AND day >= (SELECT MIN(w.day) {self._COUNTED}) ORDER BY day",
            (start, reps.ACTIVITY))]

    def first_workout_day(self) -> str:
        """The day of the first whole workout he did not remove, RepCounter left
        out; "" without one."""
        return self.db.query_one(f"SELECT MIN(w.day) AS day {self._COUNTED}",
                                 (reps.ACTIVITY,))["day"] or ""

    def garmin_range(self, start: str, end: str) -> dict:
        """What the watch recorded from ``start`` to ``end``, in four queries
        and without the raw records: ``days`` (the daily summaries), ``sleep``
        and ``hrv`` (a night is filed under the day it ended on), each oldest
        first, and ``workouts``: whole workouts that started in those days,
        each with its ``parts`` (as ``garmin_workouts``)."""
        between = (start, end)
        rows = self.db.query(
            "SELECT activity_id, parent_id, day, start_local, type_key, name, "
            "duration_s, kcal, avg_hr, removed FROM garmin_workouts "
            "WHERE day BETWEEN ? AND ? "
            "OR parent_id IN (SELECT activity_id FROM garmin_workouts "
            "WHERE day BETWEEN ? AND ?) "
            "OR activity_id IN (SELECT parent_id FROM garmin_workouts "
            "WHERE day BETWEEN ? AND ?) "
            "ORDER BY start_local, activity_id", between * 3)
        return {
            "days": self.db.query(
                "SELECT day, active_kcal, resting_kcal, steps, resting_hr "
                "FROM garmin_days WHERE day BETWEEN ? AND ? ORDER BY day", between),
            "sleep": self.db.query(
                "SELECT day, sleep_s, deep_s, light_s, rem_s, awake_s "
                "FROM garmin_sleep WHERE day BETWEEN ? AND ? ORDER BY day", between),
            "hrv": self.db.query(
                "SELECT day, last_night_avg, status FROM garmin_hrv "
                "WHERE day BETWEEN ? AND ? ORDER BY day", between),
            "workouts": self._whole_workouts(rows, start, end),
        }

    def last_bites(self, start: str, end: str) -> dict[str, str]:
        """Per day the time ("HH:MM") of the last thing eaten, for the days
        that have a time on an entry; a time after midnight but before the
        day's end is later than the evening. Days marked "not fully logged"
        are left out: their last bite may be the one not logged."""
        out: dict[str, str] = {}
        for row in self.db.query(
                "SELECT DISTINCT day, eaten_at FROM log_entries "
                "WHERE day BETWEEN ? AND ? AND planned = 0 AND eaten_at IS NOT NULL "
                "AND day NOT IN (SELECT day FROM day_flags WHERE partial = 1)",
                (start, end)):
            best = out.get(row["day"])
            if best is None or clock.day_hours(row["eaten_at"]) > clock.day_hours(best):
                out[row["day"]] = row["eaten_at"]
        return out

    def garmin_stored(self) -> dict:
        """What is stored from the watch, in one query: ``days`` (days with a
        daily summary), their ``first`` and ``last`` day (None when there are
        none), and how many ``workouts`` (a stored workout's parts and
        removed ones not counted), ``nights`` of
        sleep and nights with ``hrv``."""
        row = self.db.query_one(
            "SELECT (SELECT COUNT(*) FROM garmin_days) AS days, "
            "(SELECT MIN(day) FROM garmin_days) AS first, "
            "(SELECT MAX(day) FROM garmin_days) AS last, "
            "(SELECT COUNT(*) FROM garmin_workouts WHERE COALESCE(removed, 0) = 0 "
            "AND (parent_id IS NULL OR parent_id "
            "NOT IN (SELECT activity_id FROM garmin_workouts))) AS workouts, "
            "(SELECT COUNT(*) FROM garmin_sleep) AS nights, "
            "(SELECT COUNT(*) FROM garmin_hrv) AS hrv")
        return dict(row)


def today_iso() -> str:
    """Today's date: see ``clock.today`` (the day may end after midnight)."""
    return clock.today_iso()


def _clock() -> str:
    """The local time of day, "HH:MM" (online the container runs on
    Europe/Amsterdam, see the Dockerfile)."""
    return datetime.now().strftime("%H:%M")


def _time_if_today(day: str) -> str | None:
    return _clock() if day == today_iso() else None


def clean_time(value: str | None) -> str | None:
    """"8:5" -> "08:05"; None or "" -> None; anything else that is not a
    time of day raises ``ValueError``."""
    if value is None or not str(value).strip():
        return None
    parts = str(value).strip().split(":")
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        raise ValueError(f"not a time of day: {value!r}") from None
    if len(parts) > 3 or not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"not a time of day: {value!r}")
    return f"{hour:02d}:{minute:02d}"
