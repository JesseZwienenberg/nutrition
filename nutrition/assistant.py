"""Read-only tools for a future assistant ("why was Tuesday a 3?").

There is no chat and no API key here. This is the layer a language model
would call: a handful of functions that answer questions about the log with
plain JSON-ready data, a description of each (``TOOLS``, in the JSON-schema
shape that tool-calling APIs expect), and one entry point, ``call``.

Rules this layer keeps:
- Nothing here writes. A tool that changes data does not belong in this file.
- Every tool asks the database a fixed number of questions.
- Results are small: rounded numbers, capped lists, no photos.
- Bad input never raises; ``call`` returns ``{"error": ...}`` so a model can
  correct itself.
"""
from __future__ import annotations

import statistics
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import date, timedelta

from . import (activities, body, clock, day_notes, daytypes, findings, foodsearch,
               importer, levers, mealtimes, planner, shops)
from . import sleep as sleep_sums
from .db import NutritionDB, price_per_100g, today_iso, value_ordered, variation_label
from .nutrients import (BY_KEY, DISPLAY_NUTRIENTS, NUTRIENT_KEYS, THRESHOLDS,
                        goal_unit_label)
from .portions import portions_of

MAX_RANGE_DAYS = 400
MAX_ROWS = 50
_CORE = ("energy_kcal", "protein_g", "carbs_g", "fat_g")
ANALYSIS_DAYS = 56       # habits (levers, meal times, kinds of day): the last 8 weeks
COST_DAYS = 30           # spending: the last 30 days
NOTE_DAYS = 30           # notes: the last 30 days
PLANNER_FROM_DAYS = 56   # the planner picks from what he ate in the last 8 weeks
PLANNER_FOODS = 60       # ...at most this many foods
MAX_SUGGESTIONS = 5


class ToolError(ValueError):
    """Input a tool cannot work with; the message is meant for the caller."""


def _day(value, name: str = "day") -> str:
    if value in (None, "", "today"):
        return today_iso()
    if value == "yesterday":
        return (clock.today() - timedelta(days=1)).isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ToolError(f"{name} must be an ISO date like 2026-11-18, "
                        "'today' or 'yesterday'") from None


def _range(start, end, default_days: int | None = None) -> tuple[str, str]:
    """``start`` and ``end`` as ISO dates. Without ``default_days`` both
    default to today; with it, a missing start is that many days back and a
    missing end is yesterday (today is still being eaten)."""
    if default_days is not None:
        if start in (None, ""):
            start = (clock.today() - timedelta(days=default_days)).isoformat()
        if end in (None, ""):
            end = "yesterday"
    s, e = _day(start, "start"), _day(end, "end")
    if s > e:
        raise ToolError("start is after end")
    if (date.fromisoformat(e) - date.fromisoformat(s)).days >= MAX_RANGE_DAYS:
        raise ToolError(f"at most {MAX_RANGE_DAYS} days per question")
    return s, e


def _nutrient(key) -> str:
    if key not in BY_KEY:
        raise ToolError(f"unknown nutrient {key!r}; one of: {', '.join(NUTRIENT_KEYS)}")
    return key


def _limit(value, default: int) -> int:
    try:
        return max(1, min(MAX_ROWS, int(value if value is not None else default)))
    except (TypeError, ValueError):
        raise ToolError("limit must be a whole number") from None


def _round(value) -> float:
    return round(float(value or 0), 1)


def _nutrients(row: dict, keys=NUTRIENT_KEYS) -> dict:
    return {k: _round(row.get(k)) for k in keys}


def _grade(totals: dict, goals: dict) -> dict | None:
    grade = planner.day_grade(totals, goals)
    if grade is None:
        return None
    return {"score": round(grade.score, 1),
            "points_lost": [{"nutrient": label, "points": round(points, 1)}
                            for label, points in grade.losses]}


# --- the tools ---------------------------------------------------------------
def list_nutrients(db: NutritionDB) -> dict:
    """What is tracked, with units and which side of the goal matters."""
    return {"nutrients": [{"key": n.key, "label": n.label, "unit": n.unit,
                           "aim": {"max": "stay under", "min": "reach at least",
                                   "target": "land near"}[n.goal_dir]}
                          for n in BY_KEY.values()]}


def get_goals(db: NutritionDB) -> dict:
    """The five thresholds of every goal that is switched on. A goal can be
    set relative to the day's energy ("set_as"); its thresholds then scale
    with each day's calories, and the ones given here are for a day at
    "at_kcal"."""
    out = []
    for key, g in db.goals().items():
        if not g.get("enabled") or key not in BY_KEY:
            continue
        row = {"nutrient": key, "label": BY_KEY[key].label, "unit": BY_KEY[key].unit,
               **{k: g[k] for k in THRESHOLDS}}
        if g.get("unit", "g") != "g":
            row.update({k: _round(g[k]) for k in THRESHOLDS},
                       set_as={k: g["stored"][k] for k in THRESHOLDS},
                       set_in=goal_unit_label(key, g["unit"]), at_kcal=_round(g["at_kcal"]))
        out.append(row)
    return {"goals": out, "grade_formula": planner.formula()}


MAX_QUERIES = 8          # things to look up in one search_foods call
NEAR_HITS = 4            # foods offered when no name holds every word
MAX_PRODUCTS = 60        # his products listed when something is not in his library


def _product_of(f: dict) -> int | None:
    """The product (of foods, not meals) that ``f`` is a variation of."""
    return f["group_id"] if f.get("group_id") and f.get("group_name") and not f[
        "is_meal"] else None


def _hit(f: dict) -> dict:
    return {"food_id": f["id"], "name": variation_label(f),
            **({"variation_of": _product_of(f)} if _product_of(f) else {}),
            "kind": "meal" if f["is_meal"] else "food",
            # The column is serving_grams: one portion, what the + button adds.
            "portion_g": (_round(f["serving_grams"]) if f.get("serving_grams")
                          else None),
            # what one portion is (a slice, a bar): portion_g is not the whole thing
            "portion_is": f.get("serving_label") or None,
            "per_100g": _nutrients(f)}


def _words_of(f: dict) -> str:
    """Everything a food can be found by: product, variation and brand."""
    return foodsearch.normalize(" ".join(str(f.get(k) or "") for k in
                                         ("group_name", "name", "brand")))


def _find(foods: list[dict], query: str, limit: int) -> tuple[list[dict], int, bool]:
    """``(foods, how many match, near)``: the foods whose name, product or
    brand holds every word of ``query``; when there are none, the few that
    hold most of its words (``near`` True: similar, perhaps not the same)."""
    words = foodsearch.normalize(query).split()
    if not words:
        return foods[:limit], len(foods), False
    scored = []
    for position, f in enumerate(foods):
        text = _words_of(f)
        held = sum(1 for w in words if w in text)
        if held:
            scored.append((-held, 0 if text.startswith(words[0]) else 1, position, f))
    scored.sort(key=lambda t: t[:3])
    whole = [t[3] for t in scored if -t[0] == len(words)]
    if whole:
        return whole[:limit], len(whole), False
    near = [t[3] for t in scored][:min(limit, NEAR_HITS)]
    return near, 0, bool(near)


def his_products(foods: list[dict]) -> list[dict]:
    """His products of foods (not meals), A-Z: a general food that holds
    variations, ``{"variation_of": its id, "product": name, "variations": n}``."""
    found: dict[int, dict] = {}
    for f in foods:
        gid = _product_of(f)
        if gid:
            found.setdefault(gid, {"variation_of": gid, "product": f["group_name"],
                                   "variations": 0})["variations"] += 1
    return sorted(found.values(),
                  key=lambda p: foodsearch.normalize(p["product"]))[:MAX_PRODUCTS]


def search_foods(db: NutritionDB, query: str = "", limit=None, queries=None) -> dict:
    """Foods in his library, by name, product or brand. Look up everything
    you need in ONE call: ``queries`` is a list, one entry per thing he named
    ("banaan", "magere kwark", "pizza dr oetker"); the answer has one result
    per query. A result with ``near`` true found no food with every word:
    its foods are only similar, so use one only when it is the same thing he
    means. ``eaten_before`` lists things he logged just once before (not in
    his library): to log one again with the same values, give its ``once_id``
    as ``same_as`` in propose_log. A food that is a variation of one of his
    products has ``variation_of``, and when something is not in his library
    ``his_products`` lists all of them (a general food with brands, flavours
    or sizes as variations): a new food that is another kind of one of them
    gets its ``variation_of`` in propose_log or propose_food. One that is
    another kind of a food without ``variation_of`` (a gold kiwi next to
    "Kiwi") gets that food's ``food_id`` as ``variation_of_food``."""
    foods = db.foods(include_variations=True)
    asked = [str(q).strip() for q in queries] if isinstance(queries, list) else None
    if asked is not None:
        asked = [q for q in asked if q]
        if not asked:
            raise ToolError("queries must hold at least one thing to look up")
        if len(asked) > MAX_QUERIES:
            raise ToolError(f"at most {MAX_QUERIES} queries in one call")
        once = db.once_foods()
        results = []
        for q in asked:
            found, total, near = _find(foods, q, _limit(limit, 5))
            before = [o for o in once
                      if all(w in foodsearch.normalize(o["name"])
                             for w in foodsearch.normalize(q).split())][:3]
            results.append({"query": q, "matches_in_total": total,
                            **({"near": True} if near else {}),
                            "foods": [_hit(f) for f in found],
                            **({"eaten_before": [
                                {"once_id": o["id"], "name": o["name"],
                                 "last_logged": o["last_day"],
                                 "grams_then": _round(o["last_grams"]),
                                 "kcal_per_100g": _round(o["energy_kcal"]),
                                 "an_estimate": bool(o["is_estimate"])}
                                for o in before]} if before else {})})
        products = (his_products(foods) if any(not r["matches_in_total"] for r in results)
                    else [])
        return {"results": results, **({"his_products": products} if products else {})}
    found, total, near = _find(foods, query, _limit(limit, 10))
    products = his_products(foods) if not total else []
    return {"matches_in_total": total, **({"near": True} if near else {}),
            "foods": [_hit(f) for f in found],
            **({"his_products": products} if products else {})}


RANGE_SECONDS = 10   # the most the chat waits for a shop's range (or the list of it)


def search_products(db: NutritionDB, query: str = "", shop: str = "") -> dict:
    """Packaged products, for a product that is not in his library: name,
    barcode and the label values per 100 g. Give ``shop`` when he names one:
    its own products then come first, without values when the app reads those
    on the product's page at the shop. After them the products of Open Food
    Facts. A shop's products come from a list the app keeps, not from its
    website; the list is old and misses new and seasonal products, so what is
    not in it may well be sold there: look for its page with web_search. Search with the brand and the product's name in the words of its
    package, in Dutch ("liga evergreen krenten", "milbona skyr naturel"). To
    log one, give its barcode in propose_log; the app then takes its label,
    and of a shop's product the photo and the price too. Reads only, from the
    internet."""
    query = str(query or "").strip()
    if not query:
        raise ToolError("give a query: brand and product name")
    shop = str(shop or "").strip().lower()
    shop = shop if shop in shops.SHOPS else shops.named("van " + query)
    pool = ThreadPoolExecutor(max_workers=2)
    asked_off = pool.submit(importer.off_products, query)
    asked_shop = pool.submit(_at_the_shop, shop, query) if shop else None
    pool.shutdown(wait=False)               # a slow shop is left behind, not waited for
    found = asked_off.result()
    out: dict = {"products": []}
    if asked_shop is not None:
        try:
            out["products"], out["note"] = asked_shop.result(timeout=RANGE_SECONDS)
        except FutureTimeout:
            out["note"] = f"{shops.SHOPS[shop].name} could not be reached (it took too long)"
    if found["error"] and not out["products"]:
        out["error"] = (f"Open Food Facts could not be reached ({found['error']}); "
                        "try web_search")
    out["products"] = out["products"] + [
        {**{k: h[k] for k in ("barcode", "name", "brand", "per_100g", "image")},
         # what it does not say of the product: 0 in per_100g, and the card says so
         **({"missing": h["missing"]} if h.get("missing") else {})}
        for h in found["hits"]]
    return out


# Nothing in the app's own list is no news about the shop (18 December: Plus's
# Christmas kransjes were "not on the PLUS website", which nobody had looked at).
NOT_LISTED = ("not in the app's list of {shop}'s products. That list is old and misses "
              "new and seasonal products, so this does not say {shop} lacks it: "
              "web_search for the product's page at {shop} before anything else, and "
              "never tell him it is not on {shop}'s website")
NOT_AT_AH = ("{shop}'s own search found nothing like it; try other words once, then "
             "web_search for its page")


def _at_the_shop(shop: str, query: str) -> tuple[list[dict], str]:
    """The products of ``shop`` for ``query``, and what to do with them (or
    why there are none). Albert Heijn gives the label itself; of the others
    only the page is known, and the app reads that when one is chosen."""
    name = shops.SHOPS[shop].name
    if shop == "ah":
        answer = importer.ah_products(query)
        hits = answer["hits"]
    else:
        answer = shops.find(shop, query)
        hits = [{"barcode": f"{shop}-{h['id']}", "name": h["name"], "size": h["size"],
                 "shop": name, "page": h["page"]} for h in answer["hits"]]
    if answer["error"]:
        return [], f"{name} could not be reached ({answer['error']})"
    if not hits:
        return [], (NOT_LISTED if shop != "ah" else NOT_AT_AH).format(shop=name)
    if shop == "ah":
        return hits, "take Albert Heijn's own when it is the product he means"
    return hits, (f"take {name}'s own when it is the product he means: the app reads its "
                  + ("label, photo and price on its page" if shops.SHOPS[shop].label else
                     f"photo and price on its page. {name} shows no label there, so give "
                     "label_barcode too: the same product among those of Open Food Facts "
                     "here; not among them: a description")
                  + f". Not among these: the list is old and incomplete, so web_search "
                    f"for its page at {name}")


def day_summary(db: NutritionDB, day=None) -> dict:
    """One day: totals, grade with where the points went, and every entry."""
    d = _day(day)
    totals = db.totals_for_day(d)
    rows = db.entries_for_day(d, include_planned=True)
    actual = [r for r in rows if not r["planned"]]
    return {"day": d, "is_today": d == today_iso(),
            "not_fully_logged": db.is_day_partial(d),
            "kind_of_day": daytypes.of_day(db, d),   # his label, else the watch's, or null
            "note": day_notes.get_note(db, d) or None,   # what he jotted down, or null
            "totals": _nutrients(totals),
            "grade": _grade(totals, db.goals()) if actual else None,
            "entries": [{"entry_id": r["entry_id"], "food_id": r["food_id"],
                         "name": variation_label(r), "grams": _round(r["grams"]),
                         "eaten_at": r.get("eaten_at"),   # "HH:MM" or null (unknown)
                         **_nutrients(r, _CORE)}
                        for r in actual],
            "planned": [{"entry_id": r["entry_id"], "food_id": r["food_id"],
                         "name": variation_label(r), "grams": _round(r["grams"])}
                        for r in rows if r["planned"]]}


def period_summary(db: NutritionDB, start=None, end=None) -> dict:
    """Averages per fully logged day over a range, the grade of each day, and
    the best and worst day."""
    s, e = _range(start, end)
    rows = db.daily_totals_range(s, e)
    if not rows:
        return {"start": s, "end": e, "logged_days": 0}
    goals = db.goals()
    grades = {}
    for r in rows:
        g = planner.day_grade(r, goals)
        if g is not None:
            grades[r["day"]] = round(g.score, 1)
    n = len(rows)
    out = {"start": s, "end": e, "logged_days": n,
           "average_per_day": {k: _round(sum(r[k] or 0 for r in rows) / n)
                               for k in NUTRIENT_KEYS},
           "grades": grades}
    if grades:
        out["average_grade"] = round(sum(grades.values()) / len(grades), 1)
        out["best_day"] = max(grades, key=grades.get)
        out["worst_day"] = min(grades, key=grades.get)
    return out


def daily_values(db: NutritionDB, nutrient: str, start=None, end=None) -> dict:
    """One nutrient, day by day (fully logged days only)."""
    key = _nutrient(nutrient)
    s, e = _range(start, end)
    return {"nutrient": key, "unit": BY_KEY[key].unit,
            "values": {r["day"]: _round(r[key])
                       for r in db.daily_totals_range(s, e)}}


_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
             "Sunday")


def weekday_averages(db: NutritionDB, nutrient: str, start=None, end=None) -> dict:
    """One nutrient per day of the week: mean, median and number of fully
    logged days for each weekday in a range, plus the overall mean. Use this
    for any "which weekdays" question instead of averaging daily values
    yourself."""
    key = _nutrient(nutrient)
    s, e = _range(start, end)
    groups: dict[int, list[float]] = {i: [] for i in range(7)}
    for r in db.daily_totals_range(s, e):
        groups[date.fromisoformat(r["day"]).weekday()].append(r[key] or 0.0)
    everything = [v for values in groups.values() for v in values]
    return {"nutrient": key, "unit": BY_KEY[key].unit, "start": s, "end": e,
            "days": len(everything),
            "overall_mean": _round(sum(everything) / len(everything)) if everything else None,
            "weekdays": [{"weekday": _WEEKDAYS[i], "days": len(values),
                          "mean": _round(sum(values) / len(values)) if values else None,
                          "median": _round(statistics.median(values)) if values else None}
                         for i, values in groups.items()]}


def top_contributors(db: NutritionDB, nutrient: str, start=None, end=None,
                     limit=None) -> dict:
    """Which foods supplied the most of a nutrient in a range, meals split
    into their ingredients."""
    key = _nutrient(nutrient)
    s, e = _range(start, end)
    amounts = db.product_nutrient_breakdown(s, e, key)
    total = sum(amounts.values())
    top = sorted(amounts.items(), key=lambda kv: (-kv[1], kv[0]))[:_limit(limit, 10)]
    foods = db.get_foods([fid for fid, _ in top])
    return {"nutrient": key, "unit": BY_KEY[key].unit, "start": s, "end": e,
            "total": _round(total),
            "foods": [{"food_id": fid,
                       "name": variation_label(foods[fid]) if fid in foods else "?",
                       "amount": _round(amount),
                       "share_pct": round(100 * amount / total) if total else 0}
                      for fid, amount in top if amount > 0]}


def weight_log(db: NutritionDB, start=None, end=None) -> dict:
    """Weigh-ins in a range, oldest first."""
    s, e = _range(start, end)
    return {"weigh_ins": [{"day": w["day"], "kg": round(w["weight_kg"], 1)}
                          for w in db.weights(s, e)][-MAX_ROWS:]}


# --- the planner -------------------------------------------------------------------
def _summed(rows: list[dict]) -> dict[str, float]:
    return {k: sum(r.get(k) or 0 for r in rows) for k in NUTRIENT_KEYS}


def _day_as_planned(db: NutritionDB, d: str) -> tuple[list[dict], dict, dict]:
    """A day's entries (planned ones too), the goals, and its totals counting
    what is planned as eaten."""
    rows = db.entries_for_day(d, include_planned=True)
    return rows, db.goals(), _summed(rows)


def _planner_foods(db: NutritionDB, leave_out: set) -> list[dict]:
    """What the planner may pick: foods he ate in the last PLANNER_FROM_DAYS
    days, as on Plan a day: meals and foods eaten on their own, no estimates."""
    return [f for f in db.recent_foods(limit=PLANNER_FOODS, days=PLANNER_FROM_DAYS)
            if f["id"] not in leave_out and (f["is_meal"] or f["standalone"])
            and not f["is_estimate"]]


def _gaps(goals: dict, totals: dict) -> dict:
    """Which goals the day misses, at its own calories."""
    now = planner.day_goals(goals, totals)
    short, over = [], []
    for n in DISPLAY_NUTRIENTS:
        g = now.get(n.key)
        if not g or not g.get("enabled"):
            continue
        value = totals.get(n.key) or 0
        if n.low_weight > 0 and value < g["healthy_low"]:
            short.append({"nutrient": n.key, "now": _round(value),
                          "healthy_from": _round(g["healthy_low"]), "unit": n.unit})
        elif n.high_weight > 0 and value > g["healthy_high"]:
            over.append({"nutrient": n.key, "now": _round(value),
                         "healthy_up_to": _round(g["healthy_high"]), "unit": n.unit})
    return {"still_short": short, "already_over": over}


def _grade_of(totals: dict, goals: dict) -> float | None:
    g = planner.day_grade(totals, goals)
    return None if g is None else round(g.score, 1)


def _pick(food: dict, grams: float) -> dict:
    serving = float(food.get("serving_grams") or 0)
    return {"food_id": food["id"], "name": variation_label(food), "grams": _round(grams),
            "portions": portions_of(grams, serving) if serving > 0 else None,
            "portion_name": food.get("serving_label") or None,
            "kcal": _round((food.get("energy_kcal") or 0) * grams / 100),
            "protein_g": _round((food.get("protein_g") or 0) * grams / 100)}


def suggest_additions(db: NutritionDB, day=None, limit=None) -> dict:
    """The app's planner: single foods that would improve a day most if he
    added one of them, each at its best whole number of portions, with the
    day's grade with it. It counts what is eaten and what is planned, and
    picks only from foods he ate in the last 8 weeks. Use this for "what
    should I eat to reach my protein / to finish today well": never pick
    foods or amounts yourself."""
    d = _day(day)
    rows, goals, totals = _day_as_planned(db, d)
    if not any(g.get("enabled") for g in goals.values()):
        return {"day": d, "suggestions": [], "why": "no goals are switched on"}
    planned = {r["base_id"] for r in rows if r["planned"]}
    n = min(_limit(limit, 3), MAX_SUGGESTIONS)
    found = planner.best_additions(totals, goals, _planner_foods(db, planned), n=n)
    out = {"day": d, "counted": "eaten and planned", "grade_now": _grade_of(totals, goals),
           **_gaps(goals, totals),
           "suggestions": [{**_pick(s.food, s.grams), "helps": s.reason,
                            "grade_with_it": _grade_of(planner.with_food(
                                totals, s.food, s.grams), goals)} for s in found]}
    if not found:
        out["why"] = ("the calorie goal is already reached, or nothing he ate in "
                      "the last 8 weeks would improve the day")
    return out


def plan_day(db: NutritionDB, day=None) -> dict:
    """The app's planner ("Compute best planning" on Plan a day): the
    combination of foods, each in whole portions, that brings a day closest
    to his goals on top of what is already eaten and planned, from foods he
    ate in the last 8 weeks. Use it to plan the rest of a day or a whole day
    ahead; then hand its foods and grams to propose_log with planned true."""
    d = _day(day)
    rows, goals, totals = _day_as_planned(db, d)
    if not any(g.get("enabled") for g in goals.values()):
        return {"day": d, "plan": [], "why": "no goals are switched on"}
    planned = {r["base_id"] for r in rows if r["planned"]}
    items = planner.compute_best_plan(totals, goals, _planner_foods(db, planned),
                                      None, None, None)
    after = planner.plan_totals([(i.food, i.grams) for i in items])
    after = {k: totals.get(k, 0) + after[k] for k in NUTRIENT_KEYS}
    out = {"day": d, "already_counted": {
               "entries": sum(1 for r in rows if not r["planned"]),
               "planned": sum(1 for r in rows if r["planned"]),
               "kcal": _round(totals.get("energy_kcal"))},
           "grade_now": _grade_of(totals, goals),
           "plan": [_pick(i.food, i.grams) for i in items],
           "grade_with_plan": _grade_of(after, goals),
           "totals_with_plan": _nutrients(after, _CORE + ("fiber_g",)),
           **{f"{k}_with_plan": v for k, v in _gaps(goals, after).items()}}
    if not items:
        out["why"] = ("the calorie goal is already reached, or nothing he ate in "
                      "the last 8 weeks would improve the day")
    return out


# --- habits ------------------------------------------------------------------------
def grade_levers(db: NutritionDB, start=None, end=None, limit=None) -> dict:
    """Which foods move his day grade (the Trends section "What moves your
    grade"): per food, his average grade had he eaten half as much of it
    every time, and the mean grade on days with and without it. Only foods
    eaten on at least 8 fully logged days. Default: the last 8 weeks.
    With-and-without is company, not cause."""
    s, e = _range(start, end, ANALYSIS_DAYS)
    n = _limit(limit, 5)
    days = db.daily_totals_range(s, e)
    totals = {r["day"]: r for r in days}
    goals = db.goals()
    grades = {d: g.score for d, t in totals.items()
              if (g := planner.day_grade(t, goals)) is not None}
    foods = levers.by_food(db.expanded_entries(s, e))
    found = levers.levers(totals, foods, goals)
    company = levers.companions(grades, foods)

    def lever(x) -> dict:
        return {"food": x.name, "food_id": x.food_id, "days_eaten": x.days,
                "average_grade_change": round(x.gain, 2)}

    def pair(c) -> dict:
        return {"food": c.name, "food_id": c.food_id, "days_eaten": c.days,
                "grade_with": round(c.with_avg, 1), "grade_without": round(c.without_avg, 1)}

    return {"start": s, "end": e, "fully_logged_days": len(days),
            "mean_daily_grade": round(statistics.fmean(grades.values()), 1)
            if grades else None,
            "min_days_per_food": levers.MIN_DAYS,
            "half_as_much_would_raise_grade": [lever(x) for x in found if x.gain > 0][:n],
            "half_as_much_would_lower_grade": [lever(x) for x in reversed(found)
                                               if x.gain < 0][:n],
            "higher_grade_on_days_with": [pair(c) for c in company if c.diff > 0][:n],
            "lower_grade_on_days_with": [pair(c) for c in reversed(company)
                                         if c.diff < 0][:n],
            "how_to_read": "average_grade_change: his mean daily grade over the "
                           "whole period had he eaten half as much of that food each "
                           "time, minus the real one. grade_with/without: mean daily "
                           "grade on days with and without the food; company, not "
                           "cause."}


def meal_times(db: NutritionDB, start=None, end=None) -> dict:
    """When he eats (the Patterns section "When you eat"): calories per day
    by part of the day and by hour, the median first and last bite and the
    eating window, over the days that have times. Default: the last 8
    weeks. Only entries logged on the day itself have a time."""
    s, e = _range(start, end, ANALYSIS_DAYS)
    found = mealtimes.summarize(db.entries_for_range(s, e))
    out = {"start": s, "end": e, "days_with_times": found.days}
    if not found.enough:
        out["why"] = f"needs {mealtimes.MIN_DAYS} days with times"
        return out
    out.update({"share_of_kcal_with_a_time_pct": round(100 * found.coverage),
                "median_first_bite": found.first, "median_last_bite": found.last,
                "median_eating_window_hours": _round(found.window_hours),
                "kcal_per_day_by_part_of_day": {k: round(v) for k, v in
                                                found.by_part.items()},
                "kcal_per_day_by_hour": {f"{h:02d}:00": round(v)
                                         for h, v in enumerate(found.by_hour) if v >= 1}})
    return out


def kinds_of_day(db: NutritionDB, start=None, end=None) -> dict:
    """His kinds of day (the labels he gives days, such as Training or Rest)
    compared: fully logged days, mean intake per day and grades per kind.
    Default: the last 8 weeks."""
    s, e = _range(start, end, ANALYSIS_DAYS)
    totals = {r["day"]: r for r in db.daily_totals_range(s, e)}
    keys = [n.key for n in DISPLAY_NUTRIENTS]
    found = daytypes.compare(totals, daytypes.by_day(db, s, e), db.goals(), keys,
                             order=daytypes.kinds(db))
    return {"start": s, "end": e, "unlabelled_days_are_called": daytypes.UNLABELLED,
            "kinds": [{"kind": k.kind, "days": k.days,
                       "mean_per_day": {key: _round(v) for key, v in k.means.items()},
                       "grade_of_the_average_day": None if k.grade is None
                       else round(k.grade, 1),
                       "mean_daily_grade": None if k.daily_grade is None
                       else round(k.daily_grade, 1)} for k in found]}


def notes(db: NutritionDB, start=None, end=None) -> dict:
    """The notes he wrote on days (what he ate when he had no time to log
    it, or anything else), newest first. Default: the last 30 days."""
    s, e = _range(start or (clock.today() - timedelta(days=NOTE_DAYS)).isoformat(), end)
    return {"start": s, "end": e,
            "notes": day_notes.notes_between(db, s, e, limit=MAX_ROWS)}


# --- money -------------------------------------------------------------------------
def price_ranking(db: NutritionDB, nutrient: str, limit=None) -> dict:
    """Foods in his library that have a price, ranked by how much of a
    nutrient one euro buys ("most protein per euro"), with the price per
    100 g. A meal has a price when all its ingredients have one. Estimates
    are left out."""
    key = _nutrient(nutrient)
    foods = db.foods(include_variations=True)
    priced = [f for f in foods if price_per_100g(f) is not None
              and not f["is_estimate"] and (f.get(key) or 0) > 0]
    ranked = value_ordered(priced, key)[:_limit(limit, 10)]
    return {"nutrient": key, "unit": BY_KEY[key].unit, "currency": "EUR",
            "foods_with_a_price": sum(1 for f in foods if price_per_100g(f) is not None),
            "foods_without_a_price": sum(1 for f in foods if price_per_100g(f) is None),
            "foods": [{"food_id": f["id"], "name": variation_label(f),
                       "kind": "meal" if f["is_meal"] else "food",
                       "amount_per_euro": _round(per_euro),
                       "price_per_100g": round(price_per_100g(f), 2),
                       "per_100g": _round(f.get(key))} for f, per_euro in ranked]}


def food_costs(db: NutritionDB, start=None, end=None, limit=None) -> dict:
    """What his food cost over a range (fully logged days only): the total
    and mean per day of the foods that have a price, which share of his
    calories that covers, the foods he spent most on, and the most eaten
    foods without a price. Default: the last 30 days."""
    s, e = _range(start, end, COST_DAYS)
    partial = db.partial_days()
    days = [d for d in db.daily_cost_range(s, e) if d["day"] not in partial]
    if not days:
        return {"start": s, "end": e, "logged_days": 0}
    spent = sum(d["cost"] for d in days)
    priced = sum(d["priced_kcal"] for d in days)
    unpriced = sum(d["unpriced_kcal"] for d in days)
    by_food = db.product_cost_breakdown(s, e)
    top = sorted(by_food.items(), key=lambda kv: (-kv[1], kv[0]))[:_limit(limit, 10)]
    missing: dict[int, int] = {}
    for d in days:
        for fid in d["unpriced_foods"]:
            missing[fid] = missing.get(fid, 0) + 1
    missing_top = sorted(missing.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    names = db.get_foods([fid for fid, _ in top] + [fid for fid, _ in missing_top])
    total = sum(by_food.values())
    return {"start": s, "end": e, "logged_days": len(days), "currency": "EUR",
            "spent_on_priced_foods": round(spent, 2),
            "mean_per_day_priced_foods": round(spent / len(days), 2),
            "share_of_kcal_with_a_price_pct": round(100 * priced / (priced + unpriced))
            if priced + unpriced else None,
            "spent_most_on": [{"food_id": fid, "name": variation_label(names[fid])
                               if fid in names else "?", "spent": round(amount, 2),
                               "share_pct": round(100 * amount / total) if total else 0}
                              for fid, amount in top],
            "eaten_most_without_a_price": [
                {"food_id": fid, "name": variation_label(names[fid]) if fid in names
                 else "?", "days": n} for fid, n in missing_top],
            "note": "Meals in spent_most_on count as one food; a meal is priced "
                    "when all its ingredients are."}


# --- experiments and body ---------------------------------------------------------
def _experiment_status(row: dict, today: str) -> str:
    if row["start_day"] > today:
        return "not started"
    return "running" if row["end_day"] >= today else "ended"


def experiments(db: NutritionDB, experiment_id=None) -> dict:
    """His experiments (a change tried for a while), and the result of one:
    by id, or else the latest that has started. The result is the
    Experiments page's: means per fully logged day before and during, each
    difference with its 95% interval, and whether it moved towards his
    healthy range; with a watch also his sleep, overnight HRV and resting
    heart rate on the nights after those days."""
    from .cards import verdict_facts      # imported here: cards imports chat, which imports this
    today = clock.today()
    rows = db.experiments()
    listed = [{"experiment_id": r["id"], "name": r["name"], "first_day": r["start_day"],
               "last_day": r["end_day"],
               "status": _experiment_status(r, today.isoformat())} for r in rows]
    if experiment_id is not None:
        try:
            wanted = int(experiment_id)
        except (TypeError, ValueError):
            raise ToolError("experiment_id must be a whole number") from None
        chosen = next((r for r in rows if r["id"] == wanted), None)
        if chosen is None:
            raise ToolError(f"no experiment with id {wanted}")
    else:
        chosen = next((r for r in rows if r["start_day"] <= today.isoformat()), None)
    out: dict = {"experiments": listed[:MAX_ROWS]}
    if chosen is not None:
        result = verdict_facts(db, today, chosen)
        out["result"] = {"experiment_id": chosen["id"],
                         "status": _experiment_status(chosen, today.isoformat()),
                         **result}
    return out


def energy_use(db: NutritionDB) -> dict:
    """His estimated energy use per day (the Weight page): logged intake
    minus what the weight trend says he stored or lost, over the last six
    weeks, with a 95% interval. An estimate, never a measurement."""
    today = clock.today()
    start = (today - timedelta(days=body.WINDOW_DAYS)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    weights = db.weights(start, today.isoformat())
    intake = {r["day"]: r["energy_kcal"] or 0
              for r in db.daily_totals_range(start, yesterday)}
    found = body.energy_estimate(weights, intake)
    out = {"start": start, "end": today.isoformat(), "kcal_per_kg_assumed": body.KCAL_PER_KG}
    if not found["ok"]:
        return {**out, "ok": False, "why": found["reason"]}
    return {**out, "ok": True,
            "energy_use_kcal_per_day": round(found["expenditure"]),
            "interval_95": [round(found["low"]), round(found["high"])],
            "mean_intake_kcal_per_day": round(found["intake"]),
            "weight_change_kg_per_week": round(found["kg_per_week"], 2),
            "weight_change_interval_95": [round(found["kg_low"], 2),
                                          round(found["kg_high"], 2)],
            "weigh_ins": found["weigh_ins"], "span_days": found["span_days"],
            "fully_logged_days": found["intake_days"]}


# --- the watch ---------------------------------------------------------------------
WATCH_DAYS = 14          # nights, days and workouts: the last two weeks


def _watch_range(start, end) -> tuple[str, str]:
    """As ``_range`` with a default of the last ``WATCH_DAYS`` days up to and
    including today: last night is filed under today."""
    if start in (None, ""):
        start = (clock.calendar_today() - timedelta(days=WATCH_DAYS - 1)).isoformat()
    if end in (None, ""):
        end = clock.calendar_today().isoformat()
    return _range(start, end)


def _clock(hours_since_noon: float | None) -> str | None:
    return None if hours_since_noon is None else sleep_sums.clock_time(hours_since_noon)


def sleep_nights(db: NutritionDB, start=None, end=None) -> dict:
    """His nights as his Garmin watch recorded them (the Sleep page): per
    night the hours slept, Garmin's sleep score (0 to 100), when he fell
    asleep and woke up, overnight HRV (ms), resting heart rate and how often
    he was awake, plus the averages of the period. A night is filed under the
    day he woke up, so last night is today's. Default: the last 14 days. The
    score and the stages are the watch's own estimates. Empty when the watch
    recorded nothing then."""
    s, e = _watch_range(start, end)
    rows = [n for n in db.nights() if s <= n["day"] <= e]
    out: dict = {"start": s, "end": e, "nights": []}
    if not rows:
        return {**out, "why": "the watch recorded no night in this period"}
    for n in rows:
        out["nights"].append({
            "woke_up_on": n["day"],
            "hours": None if not n.get("sleep_s") else round(n["sleep_s"] / 3600, 1),
            "sleep_score": n.get("score"),
            "fell_asleep_at": _clock(sleep_sums.since_noon(n.get("start_local"))),
            "woke_up_at": _clock(sleep_sums.since_noon(n.get("end_local"))),
            "deep_hours": None if n.get("deep_s") is None else round(n["deep_s"] / 3600, 1),
            "rem_hours": None if n.get("rem_s") is None else round(n["rem_s"] / 3600, 1),
            "times_awake": n.get("awake_count"),
            "overnight_hrv_ms": None if n.get("hrv") is None else round(n["hrv"]),
            "resting_heart_rate": n.get("resting_hr")})
    found = sleep_sums.summary(rows)
    out["averages"] = {
        "nights_with_a_sleep_time": found["nights"],
        "hours": None if not found["avg_sleep_s"] else round(found["avg_sleep_s"] / 3600, 1),
        "sleep_score": None if found["avg_score"] is None else round(found["avg_score"]),
        "overnight_hrv_ms": None if found["avg_hrv"] is None else round(found["avg_hrv"]),
        "resting_heart_rate": None if found["avg_resting_hr"] is None
        else round(found["avg_resting_hr"]),
        "usually_asleep_at": _clock(found["asleep"]),
        "usually_awake_at": _clock(found["awake"])}
    return out


def workouts(db: NutritionDB, start=None, end=None) -> dict:
    """His workouts as his Garmin watch recorded them (the Activities page):
    per session the day, start, sport, minutes, average and highest heart
    rate, calories, Garmin's training load and how he said he felt (1
    terrible to 5 great, against a normal session of that sport; null when
    not asked or skipped; he chooses which sports are asked about), plus the numbers per sport.
    Default: the last 14 days. Each sport's sessions a week are
    counted from its own first session ever (counted_from) or the start of
    the period, whichever is later (over_days); a workout's calories are part
    of the day's burn, never extra, and are the watch's estimate. RepCounter
    (his own app that counts reps) is no workout for him: counts_as_workout is
    false, so leave it out of how many workouts he did or how long he trained."""
    s, e = _watch_range(start, end)
    every = db.all_workouts()                                # oldest first
    rows = [w for w in every if s <= w["day"] <= e]
    out: dict = {"start": s, "end": e, "sessions": [], "per_sport": []}
    if not rows:
        return {**out, "why": "the watch recorded no workout in this period"}
    for w in rows[-MAX_ROWS:]:
        out["sessions"].append({
            "day": w["day"], "started_at": (w.get("start_local") or "")[11:16] or None,
            "sport": activities.sport_name(activities.sport_of(w)),
            "counts_as_workout": activities.counts(w),
            "minutes": None if not w.get("duration_s") else round(w["duration_s"] / 60),
            "average_heart_rate": None if w.get("avg_hr") is None else round(w["avg_hr"]),
            "highest_heart_rate": None if w.get("max_hr") is None else round(w["max_hr"]),
            "kcal": None if w.get("kcal") is None else round(w["kcal"]),
            "training_load": None if w.get("training_load") is None
            else round(w["training_load"]),
            "how_he_felt_1_to_5": w.get("rating")})
    for sport in activities.per_sport(rows, activities.first_days(every), s,
                                      date.fromisoformat(e)):
        out["per_sport"].append({
            "sport": activities.sport_name(sport["type_key"]), "sessions": sport["sessions"],
            "counts_as_workout": sport["type_key"] != activities.REPCOUNTER,
            "counted_from": max(sport["first"], s), "over_days": sport["days"],
            "sessions_per_week": None if sport["per_week"] is None
            else round(sport["per_week"], 1),
            "mean_minutes": None if sport["avg_seconds"] is None
            else round(sport["avg_seconds"] / 60),
            "mean_heart_rate": None if sport["avg_hr"] is None else round(sport["avg_hr"]),
            "mean_kcal": None if sport["avg_kcal"] is None else round(sport["avg_kcal"]),
            "mean_how_he_felt": None if sport["avg_rating"] is None
            else round(sport["avg_rating"], 1),
            "sessions_he_rated": sport["rated"]})
    return out


def movement_days(db: NutritionDB, start=None, end=None) -> dict:
    """His days as his Garmin watch recorded them (the Body page): per day
    the steps, the active and resting calories and their sum (what the watch
    says he burned), the resting heart rate, and next to it the calories he
    ate when that day is fully logged. Default: the last 14 days; today is
    not over. The watch's calories are its own estimate: show burned and
    eaten side by side and do not call the difference a deficit or surplus
    as a fact."""
    s, e = _watch_range(start, end)
    rows = [d for d in db.watch_days() if s <= d["day"] <= e]
    eaten = {r["day"]: r["energy_kcal"] for r in db.daily_totals_range(s, e)}
    out: dict = {"start": s, "end": e, "today": clock.calendar_today().isoformat(),
                 "days": []}
    if not rows:
        return {**out, "why": "the watch recorded no day in this period"}
    for d in rows:
        burned = (None if d.get("active_kcal") is None or d.get("resting_kcal") is None
                  else round(d["active_kcal"] + d["resting_kcal"]))
        out["days"].append({
            "day": d["day"], "steps": d.get("steps"),
            "active_kcal": None if d.get("active_kcal") is None else round(d["active_kcal"]),
            "resting_kcal": None if d.get("resting_kcal") is None
            else round(d["resting_kcal"]),
            "burned_kcal": burned, "resting_heart_rate": d.get("resting_hr"),
            "eaten_kcal": None if eaten.get(d["day"]) is None else round(eaten[d["day"]])})
    steps = [d["steps"] for d in rows if d.get("steps") is not None]
    out["mean_steps"] = round(statistics.fmean(steps)) if steps else None
    return out


def watch_patterns(db: NutritionDB) -> dict:
    """What the app has worked out about his watch next to his food and
    training, over all his days (the sections "The night after" and "Food and
    training" on Activities, and "Food and sleep" on Sleep): the night after
    each sport against the night after a rest day, training close to bed, a
    late last bite against the night, the day after a short night against
    what he ate, eating back on training days, moving on a rest day after
    training, and fuel before a session against how he felt. Each measure
    has two averages and either too_early (under three on a side) or the
    difference with its 95% interval and clear. Report a difference as real
    only when clear is true; these are links in one person's days, never
    causes. Use this for "do I sleep worse after …", "do I eat more when I
    train", "does eating late hurt my sleep"."""
    found = findings.watch(db, clock.calendar_today())
    if not found:
        return {"why": "the watch has recorded nothing yet"}
    return found


# --- descriptions, in the shape tool-calling APIs take -------------------------
_DAY = {"type": "string",
        "description": "ISO date (YYYY-MM-DD), 'today' or 'yesterday'. "
                       "Default: today."}
_DATE = {"type": "string",
         "description": "ISO date (YYYY-MM-DD), 'today' or 'yesterday'. Leave it "
                        "out for the tool's own default period."}
_NUTRIENT = {"type": "string", "enum": list(NUTRIENT_KEYS)}
_LIMIT = {"type": "integer", "minimum": 1, "maximum": MAX_ROWS}
_FEW = {"type": "integer", "minimum": 1, "maximum": MAX_SUGGESTIONS}


def _tool(fn, properties: dict, required: tuple = ()) -> dict:
    return {"name": fn.__name__, "description": " ".join(fn.__doc__.split()),
            "input_schema": {"type": "object", "properties": properties,
                             "required": list(required)}}


_FUNCTIONS = {f.__name__: f for f in (
    list_nutrients, get_goals, search_foods, search_products, day_summary, period_summary,
    daily_values, weekday_averages, top_contributors, weight_log,
    suggest_additions, plan_day, grade_levers, meal_times, kinds_of_day, notes,
    price_ranking, food_costs, experiments, energy_use, sleep_nights, workouts,
    movement_days, watch_patterns)}

TOOLS = [
    _tool(list_nutrients, {}),
    _tool(get_goals, {}),
    _tool(search_foods, {"queries": {"type": "array", "items": {"type": "string"},
                                     "description": "One entry per thing to look up, "
                                                    "one or two Dutch words each."},
                         "query": {"type": "string",
                                   "description": "A single look-up; prefer queries."},
                         "limit": _LIMIT}),
    _tool(search_products, {"query": {"type": "string"},
                            "shop": {"type": "string", "enum": ["", *shops.SHOPS],
                                     "description": "The supermarket he names (ah is "
                                                    "Albert Heijn)."}},
          ("query",)),
    _tool(day_summary, {"day": _DAY}),
    _tool(period_summary, {"start": _DAY, "end": _DAY}),
    _tool(daily_values, {"nutrient": _NUTRIENT, "start": _DAY, "end": _DAY},
          ("nutrient",)),
    _tool(weekday_averages, {"nutrient": _NUTRIENT, "start": _DAY, "end": _DAY},
          ("nutrient",)),
    _tool(top_contributors, {"nutrient": _NUTRIENT, "start": _DAY, "end": _DAY,
                             "limit": _LIMIT}, ("nutrient",)),
    _tool(weight_log, {"start": _DAY, "end": _DAY}),
    _tool(suggest_additions, {"day": _DAY, "limit": _FEW}),
    _tool(plan_day, {"day": _DAY}),
    _tool(grade_levers, {"start": _DATE, "end": _DATE, "limit": _LIMIT}),
    _tool(meal_times, {"start": _DATE, "end": _DATE}),
    _tool(kinds_of_day, {"start": _DATE, "end": _DATE}),
    _tool(notes, {"start": _DATE, "end": _DATE}),
    _tool(price_ranking, {"nutrient": _NUTRIENT, "limit": _LIMIT}, ("nutrient",)),
    _tool(food_costs, {"start": _DATE, "end": _DATE, "limit": _LIMIT}),
    _tool(experiments, {"experiment_id": {"type": "integer"}}),
    _tool(energy_use, {}),
    _tool(sleep_nights, {"start": _DATE, "end": _DATE}),
    _tool(workouts, {"start": _DATE, "end": _DATE}),
    _tool(movement_days, {"start": _DATE, "end": _DATE}),
    _tool(watch_patterns, {}),
]


def call(db: NutritionDB, name: str, arguments: dict | None = None) -> dict:
    """Run one tool by name. Never raises for bad input: unknown tools,
    unknown arguments and bad values come back as ``{"error": ...}``."""
    fn = _FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"unknown tool {name!r}; one of: {', '.join(_FUNCTIONS)}"}
    arguments = dict(arguments or {})
    allowed = next(t for t in TOOLS if t["name"] == name)["input_schema"]
    unknown = set(arguments) - set(allowed["properties"])
    if unknown:
        return {"error": f"unknown argument(s) for {name}: {', '.join(sorted(unknown))}"}
    missing = [k for k in allowed["required"] if k not in arguments]
    if missing:
        return {"error": f"{name} needs: {', '.join(missing)}"}
    try:
        return fn(db, **arguments)
    except ToolError as problem:
        return {"error": str(problem)}
