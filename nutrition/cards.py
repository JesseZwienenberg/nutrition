"""Cards: short pieces Claude writes without being asked, at most once a day
each. The kinds (``KINDS``): "pattern", the Pattern of the day on Home;
"weekly", advice for the coming week on the Weekly review page (once a week);
"evening", the evening top-up on Today, which offers foods to add;
"notes", which turns yesterday's day note into entries to add (Home).

Once a day is kept by the table, not by luck. A card is one row in
``ai_cards``, keyed by (kind, day). Before calling Claude, ``make`` claims
that row with an INSERT that only one caller can win, so a reload, a second
tab or a restart never calls twice for the same card on the same day. A card
that failed stays failed for that day: no retries.

The numbers come from the app's own analyses (each kind's facts: the same
ones the Patterns, Trends and Weekly review pages show, and the planner's
picks). Claude only picks and words them. What a card offers to add is chosen
by the planner, never by Claude, and nothing is added without a tap.

Uses db, no UI: pages/home.py shows the card. No network in the tests:
``make`` takes the client as an argument. What a card costs counts toward
the assistant's monthly budget (``chat.usage``, under "cards").
"""
from __future__ import annotations

import asyncio
import json
import re
import statistics
import uuid
from datetime import date, datetime, timedelta, timezone

from dataclasses import dataclass, field
from typing import Callable

from . import chat, clock, settings
from . import db as _db
from .db import NutritionDB, _now

MODEL = chat.MODELS["fast"]   # picking and wording one finding needs no more
# Thinking off. The fast model thinks by default, and thinking counts toward
# max_tokens: with 300 it could spend them all thinking and return no text
# (the first real card failed that way). The numbers are worked out already;
# the card only picks one and words it.
THINKING = {"type": "disabled"}
MAX_TOKENS = 400
MAX_CHARS = 600               # a longer card is cut
STALE_MINUTES = 10            # "pending" for longer: the writer died; shown as failed
WINDOW_DAYS = 56              # the analyses cover the 8 weeks before today
HALF_DAYS = 28                # ...and compare the last 4 weeks with the 4 before
MIN_DAYS = 14                 # fewer fully logged days in the window: no card, no call
EARLIER_DAYS = 21             # earlier cards it is shown, so it does not repeat itself

_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
             "Sunday")


# --- the table -------------------------------------------------------------------
def get(db: NutritionDB, kind: str, day: str) -> dict | None:
    return db.db.query_one(
        "SELECT kind, day, status, text, model, cost, created_at, updated_at, data "
        "FROM ai_cards WHERE kind = ? AND day = ?", (kind, day))


def data(row: dict | None) -> dict:
    """The card's stored ``data`` (JSON) as a dict; {} when there is none."""
    try:
        found = json.loads(row["data"]) if row and row["data"] else {}
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def offer(row: dict | None) -> list[dict]:
    """What a card offers to add: ``[{food_id, name, grams, portions, ...}]``
    (empty for a card that offers nothing)."""
    return list(data(row).get("offer", []))


def mark(db: NutritionDB, kind: str, day: str, **changes) -> None:
    """Remember something about a written card in its ``data``: which offered
    foods were added (``added``), that it was put away (``dismissed``) or
    folded once read (``folded``), so a reload shows it the same way."""
    row = get(db, kind, day)
    if row is None:
        return
    merged = {**data(row), **changes}
    db.db.execute("UPDATE ai_cards SET data = ?, updated_at = ? WHERE kind = ? AND day = ?",
                  (json.dumps(merged, ensure_ascii=False), _now(), kind, day))


def status(row: dict | None, now: datetime | None = None) -> str | None:
    """"done", "failed", "skipped", "pending", or None when there is no card.
    A card still pending after STALE_MINUTES counts as failed: whoever was
    writing it stopped (the server restarted), and it is not tried again."""
    if row is None:
        return None
    if row["status"] == "pending":
        try:
            started = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S"
                                        ).replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return "failed"
        now = now or datetime.now(timezone.utc)
        if now - started > timedelta(minutes=STALE_MINUTES):
            return "failed"
    return row["status"]


def _claim(db: NutritionDB, kind: str, day: str, token: str) -> bool:
    """Take today's row for ``kind``; True only for the one caller that got it."""
    now = _now()
    db.db.execute(
        "INSERT INTO ai_cards(kind, day, status, token, created_at, updated_at) "
        "VALUES(?,?,?,?,?,?) ON CONFLICT(kind, day) DO NOTHING",
        (kind, day, "pending", token, now, now))
    row = db.db.query_one("SELECT token FROM ai_cards WHERE kind = ? AND day = ?",
                          (kind, day))
    return bool(row) and row["token"] == token


def _finish(db: NutritionDB, kind: str, day: str, token: str, outcome: str,
            text: str, model: str | None = None, dollars: float = 0.0,
            data: dict | None = None) -> None:
    db.db.execute(
        "UPDATE ai_cards SET status = ?, text = ?, model = ?, cost = ?, updated_at = ?, "
        "data = ? WHERE kind = ? AND day = ? AND token = ?",
        (outcome, text, model, round(dollars, 6), _now(),
         json.dumps(data, ensure_ascii=False) if data else None, kind, day, token))


def earlier(db: NutritionDB, kind: str, today: date,
            days: int = EARLIER_DAYS) -> list[str]:
    """The cards of the last ``days`` days, oldest first."""
    rows = db.db.query(
        "SELECT day, text FROM ai_cards WHERE kind = ? AND status = 'done' "
        "AND day >= ? AND day < ? ORDER BY day",
        (kind, (today - timedelta(days=days)).isoformat(), today.isoformat()))
    return [r["text"] for r in rows if r["text"]]


# --- when to write one --------------------------------------------------------------
def _wanted(db: NutritionDB, kind: str, client=None) -> bool:
    """Switched on, a key to call with, and budget left this month."""
    if client is None and not chat.available():
        return False
    if settings.get(db, KINDS[kind].setting) != "on":
        return False
    return chat.usage(db)["cost"] < chat.budget()


def key(kind: str, today: date | None = None, subject: dict | None = None) -> str:
    """The day a card of ``kind`` is filed under: today, or for the weekly
    advice the Monday of the week it is about. A card about one thing (an
    experiment's verdict) is filed under that thing: ``subject``."""
    k = KINDS[kind]
    today = today or clock.today()
    return k.key(today, subject) if k.subject else k.key(today)


def due(db: NutritionDB, kind: str, row: dict | None) -> bool:
    """Should this card be written now? ``row``: its row, from ``get``."""
    return row is None and KINDS[kind].ready() and _wanted(db, kind)


# --- what Claude gets -------------------------------------------------------------
def _r(value, digits: int = 0):
    if value is None:
        return None
    return round(value) if digits == 0 else round(value, digits)


def facts(db: NutritionDB, today: date) -> dict:
    """What the app itself found in the WINDOW_DAYS before today (today is
    still going, so it is left out): the period compared with the one before,
    weekdays, the Patterns highlights and Trends headlines, what moves the
    grade, when he eats and the kinds of day. ``enough`` is False when there
    are fewer than MIN_DAYS fully logged days; then nothing else is filled in."""
    # Imported here: they bring the page helpers along, and only this needs them.
    from . import daytypes, highlights, levers, mealtimes
    from .nutrients import BY_KEY, DISPLAY_NUTRIENTS
    from .trends.data import TrendData
    from .trends.headlines import headlines

    end = (today - timedelta(days=1)).isoformat()
    start = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    split = (today - timedelta(days=HALF_DAYS)).isoformat()
    td = TrendData.load(db)
    days = td.logged_days(start, end)
    out: dict = {"today": f"{today:%A} {today.isoformat()}",
                 "period": {"start": start, "end": end, "fully_logged_days": len(days)}}
    if len(days) < MIN_DAYS:
        out["enough"] = False
        out["why"] = (f"Needs {MIN_DAYS} fully logged days in the last {WINDOW_DAYS}; "
                      f"there are {len(days)}.")
        return out
    out["enough"] = True
    totals = {d: td.totals[d] for d in days}
    grades = {d: td.grades[d] for d in days if d in td.grades}
    goals = td.goals

    keys = [n.key for n in DISPLAY_NUTRIENTS] + ["alcohol_g"]
    out["units"] = {k: BY_KEY[k].unit for k in keys}

    def block(ds: list[str]) -> dict | None:
        if len(ds) < 7:                     # a week at least, or it compares noise
            return None
        g = [grades[d] for d in ds if d in grades]
        return {"start": ds[0], "end": ds[-1], "days": len(ds),
                "mean_per_day": {k: _r(statistics.fmean(totals[d].get(k) or 0
                                                         for d in ds), 1)
                                 for k in keys},
                "mean_daily_grade": _r(statistics.fmean(g), 1) if g else None}
    out["last_4_weeks"] = block([d for d in days if d >= split])
    out["4_weeks_before"] = block([d for d in days if d < split])

    by_weekday: dict[int, list[str]] = {}
    for d in days:
        by_weekday.setdefault(date.fromisoformat(d).weekday(), []).append(d)
    out["by_weekday"] = [
        {"weekday": _WEEKDAYS[i], "days": len(ds),
         "median_kcal": _r(statistics.median(totals[d].get("energy_kcal") or 0
                                              for d in ds)),
         "median_grade": _r(statistics.median(g), 1)
         if (g := [grades[d] for d in ds if d in grades]) else None}
        for i, ds in sorted(by_weekday.items())]

    out["patterns_highlights"] = [h.text for h in highlights.generate(db, start, end)]
    out["trends_headlines"] = [f"{h.title}: {h.detail}".replace(" · tap to open", "")
                               for h in headlines(td, start, end, WINDOW_DAYS)]

    foods = levers.by_food(db.expanded_entries(start, end))
    found = [x for x in levers.levers(totals, foods, goals) if x.gain >= 0.05][:3]
    company = levers.companions(grades, foods)
    best = [c for c in company if c.diff > 0][:3]
    worst = [c for c in reversed(company) if c.diff < 0][:3]
    out["what_moves_the_grade"] = {
        "half_as_much": [{"food": x.name, "average_grade_gain": _r(x.gain, 2),
                          "days_eaten": x.days} for x in found],
        "with_and_without": [{"food": c.name, "grade_with": _r(c.with_avg, 1),
                              "grade_without": _r(c.without_avg, 1),
                              "days_eaten": c.days} for c in best + worst],
        "how_to_read": "half_as_much: his average grade had he eaten half as "
                       "much of that food every time. with_and_without: mean "
                       "daily grade on days with the food against days without; "
                       "company, not cause."}

    when = mealtimes.summarize(db.entries_for_range(start, end))
    if when.enough:
        out["when_he_eats"] = {
            "days_with_times": when.days,
            "share_of_kcal_with_a_time_pct": round(100 * when.coverage),
            "median_first_bite": when.first, "median_last_bite": when.last,
            "median_eating_window_hours": _r(when.window_hours, 1),
            "kcal_per_day_by_part_of_day": {k: _r(v) for k, v in when.by_part.items()}}

    kinds = daytypes.compare(totals, daytypes.by_day(db, start, end), goals,
                             ["energy_kcal", "protein_g"], order=daytypes.kinds(db))
    if any(k.kind != daytypes.UNLABELLED for k in kinds):
        out["kinds_of_day"] = [
            {"kind": k.kind, "days": k.days, "mean_kcal": _r(k.means["energy_kcal"]),
             "mean_protein_g": _r(k.means["protein_g"]),
             "mean_daily_grade": _r(k.daily_grade, 1)} for k in kinds]
    if (watch := watch_facts(db, today)) is not None:
        out["the_watch"] = watch
    return out


LINK_MIN = 5                  # a link of the watch is offered from this many a side


def watch_facts(db: NutritionDB, today: date) -> dict | None:
    """What his watch adds to the Pattern of the day, or None when it has
    recorded nothing: his nights of the last HALF_DAYS (and the HALF_DAYS
    before, from 7 nights), his training in that time, and ``clear_links``:
    the comparisons of the Activities and Sleep pages (``findings.watch``)
    whose difference is clear and that rest on at least ``LINK_MIN`` nights
    or days on each side. A link that is not clear is not offered at all, so
    the card cannot make a finding of noise."""
    from . import activities, findings
    from . import sleep as sleep_sums
    found = findings.watch(db, today)
    if not found:
        return None
    split = (today - timedelta(days=HALF_DAYS - 1)).isoformat()
    start = (today - timedelta(days=WINDOW_DAYS - 1)).isoformat()
    nights = db.nights()

    def slept(rows: list[dict]) -> dict | None:
        s = sleep_sums.summary(rows)
        if s["nights"] < 7:
            return None
        return {"nights": s["nights"], "mean_hours": _r(s["avg_sleep_s"] / 3600, 1),
                "mean_sleep_score": _r(s["avg_score"]),
                "mean_overnight_hrv_ms": _r(s["avg_hrv"]),
                "mean_resting_heart_rate": _r(s["avg_resting_hr"]),
                "usually_asleep_at": (None if s["asleep"] is None
                                      else sleep_sums.clock_time(s["asleep"])),
                "usually_awake_at": (None if s["awake"] is None
                                     else sleep_sums.clock_time(s["awake"]))}

    out: dict = {"how_to_read": "A night belongs to the day he woke up. clear_links "
                                "are differences between two groups of his own days "
                                "that the app found clear (the 95% interval leaves "
                                "out zero): links, never causes. The watch's sleep "
                                "score and calories are its own estimates."}
    if (now := slept([n for n in nights if n["day"] >= split])) is not None:
        out["sleep_last_4_weeks"] = now
        before = slept([n for n in nights if start <= n["day"] < split])
        if before is not None:
            out["sleep_4_weeks_before"] = before
    workouts = db.all_workouts()
    sessions = activities.counted(activities.in_range(workouts, split))
    if sessions:
        out["training_last_4_weeks"] = {
            "sessions": len(sessions),
            "per_sport": [{"sport": activities.sport_name(sp["type_key"]),
                           "sessions": sp["sessions"],
                           "mean_minutes": _r((sp["avg_seconds"] or 0) / 60)}
                          for sp in activities.per_sport(
                              sessions, activities.first_days(workouts), split, today)]}
    links = [f for f in findings.clear(found)
             if min(f["of"], f["compared_with_of"]) >= LINK_MIN]
    if links:
        out["clear_links"] = links
    return out if len(out) > 1 else None


SYSTEM = """You write the "Pattern of the day": a short card on the home page \
of Jesse's personal nutrition tracker. The message holds the app's own analyses \
of the eight weeks before today (JSON) and the cards of the last few weeks.

Pick the ONE finding that is most interesting for him today and write it in \
one or two sentences, at most 45 words.

Rules:
- Every number must be in the data; you may round it. Never estimate, add up \
or work out a statistic yourself.
- Say what it rests on: the period, or the number of days. Nothing that rests \
on fewer than 5 days.
- Prefer a change, a contrast or a surprise over something he obviously knows, \
such as which foods he eats every day.
- "with_and_without" is company, not cause: never say a food raises or lowers \
his grade.
- "the_watch", when it is there, is what his Garmin watch recorded: his \
nights, his training, and "clear_links" between the watch and his food or \
training. A clear link makes a good card: give both averages and how many \
nights or days each is of. It is a link in his own days, never a cause, and \
the watch's sleep score and calories are its own estimates. Never write \
about the watch when "the_watch" is not there.
- Do not repeat an earlier card, and pick a different subject from the last \
seven.
- No greeting, no heading, no Markdown, no advice. Plain English; food names \
exactly as in the data (they are mostly Dutch).
- He is a mathematician: be precise (say median or mean, and n).

You may weigh the options first; that part is never shown. Then write the \
card, and nothing else, between <card> and </card>."""

# Room for weighing the options before the card (thinking is off, so the model
# does that in its reply; see ``_card``).
PATTERN_MAX_TOKENS = 1000


def _message(data: dict, before: list[str]) -> str:
    lines = ["Earlier cards, oldest first:"]
    lines += [f"- {t}" for t in before] or ["- (none yet)"]
    lines += ["", "The app's analyses:",
              json.dumps(data, ensure_ascii=False, separators=(",", ":")),
              "", "Write today's card."]
    return "\n".join(lines)


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip().strip('"“”').strip()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS].rsplit(" ", 1)[0] + "…"
    return text


_CARD = re.compile(r"<card>(.*?)</card>", re.S | re.I)


def _card(text: str) -> str:
    """The Pattern of the day: only what is between <card> and </card>. With
    thinking off, the model sometimes weighed the options in its reply, and
    that reasoning was shown on Home as the card. No closed tag (none at all,
    or a reply cut off before it): no card, so it is stored as failed."""
    found = _CARD.findall(text or "")
    return _clean(found[-1]) if found else ""


# --- writing one ------------------------------------------------------------------
async def make(db: NutritionDB, kind: str = "pattern", today: date | None = None,
               client=None, subject: dict | None = None) -> dict | None:
    """Write today's card of ``kind`` if it is due and return its row; None
    when it is not wanted (switched off, no key, budget used up). Never
    raises: a problem is stored as a "failed" card, not tried again today
    unless you tap "Try again" (``retry``). ``subject``: what a card about
    one thing is about (see ``key``)."""
    today = today or clock.today()
    day = key(kind, today, subject)
    row = get(db, kind, day)
    if row is not None or not KINDS[kind].ready() or not _wanted(db, kind, client):
        return row
    token = uuid.uuid4().hex
    if not _claim(db, kind, day, token):
        return get(db, kind, day)            # another tab or start got there first
    return await _write(db, kind, day, token, today, client, subject)


def can_retry(db: NutritionDB, kind: str, row: dict | None) -> bool:
    """Show "Try again"? Only for a failed card, and only when a call is
    still wanted (switched on, a key, budget left)."""
    return status(row) == "failed" and _wanted(db, kind)


def _take_over(db: NutritionDB, kind: str, day: str, token: str) -> bool:
    """Take a failed card back for another try (also one left pending by a
    writer that died); True only for the one caller that got it."""
    stale = (datetime.now(timezone.utc) - timedelta(minutes=STALE_MINUTES)
             ).strftime("%Y-%m-%d %H:%M:%S")
    now = _now()
    db.db.execute(
        "UPDATE ai_cards SET status = 'pending', token = ?, text = NULL, "
        "created_at = ?, updated_at = ? WHERE kind = ? AND day = ? "
        "AND (status = 'failed' OR (status = 'pending' AND created_at < ?))",
        (token, now, now, kind, day, stale))
    row = db.db.query_one("SELECT token FROM ai_cards WHERE kind = ? AND day = ?",
                          (kind, day))
    return bool(row) and row["token"] == token


async def retry(db: NutritionDB, kind: str = "pattern", today: date | None = None,
                client=None, subject: dict | None = None) -> dict | None:
    """Write today's failed card again: only when you tap "Try again", never
    by itself. Only a failed card can be tried again and only one caller
    wins, so a double tap or two tabs still make one call. Returns the row
    as it is then (still failed when a call is not wanted)."""
    today = today or clock.today()
    day = key(kind, today, subject)
    row = get(db, kind, day)
    if status(row) != "failed" or not _wanted(db, kind, client):
        return row
    token = uuid.uuid4().hex
    if not _take_over(db, kind, day, token):
        return get(db, kind, day)            # another tap or tab got there first
    return await _write(db, kind, day, token, today, client, subject)


async def _write(db: NutritionDB, kind: str, day: str, token: str, today: date,
                 client=None, subject: dict | None = None) -> dict | None:
    """Gather the kind's facts, call Claude once and store the outcome on the
    row this caller holds (``token``). Never raises."""
    k = KINDS[kind]
    tokens_in = tokens_out = 0
    try:
        # The analyses ask the database a dozen questions: not on the event loop.
        data = await (asyncio.to_thread(k.facts, db, today, subject) if k.subject
                      else asyncio.to_thread(k.facts, db, today))
        if not data.get("enough"):
            _finish(db, kind, day, token, "skipped", data.get("why") or "Too little data.")
            return get(db, kind, day)
        keep = {"offer": data["offer"]} if data.get("offer") else None
        shown = {key_: v for key_, v in data.items() if key_ not in ("offer", "enough")}
        message = k.message(shown, earlier(db, kind, today) if k.earlier else [])
        client = client or await asyncio.to_thread(chat._client)
        options = {} if k.thinking is None else {"thinking": k.thinking}
        response = await client.messages.create(
            model=k.model, max_tokens=k.max_tokens, system=k.system,
            messages=[{"role": "user", "content": message}], **options)
        stop = getattr(response, "stop_reason", None) or "unknown"
        tokens_in = getattr(response.usage, "input_tokens", 0) or 0
        tokens_out = getattr(response.usage, "output_tokens", 0) or 0
        raw = "".join(b.text for b in response.content
                      if getattr(b, "type", "") == "text")
        if k.parse is not None:            # an answer to read, not only to show
            text, keep = k.parse(db, raw, data)
        else:
            text = k.clean(raw)
    except Exception as problem:  # noqa: BLE001  network, key, a bug in an analysis
        dollars = chat.cost(k.model, tokens_in, tokens_out)
        if tokens_in or tokens_out:
            chat._add_usage(db, tokens_in, tokens_out, dollars, what="cards")
        detail = str(getattr(problem, "message", "") or problem)[:200]
        _finish(db, kind, day, token, "failed",
                f"{type(problem).__name__}: {detail}", k.model, dollars)
        return get(db, kind, day)
    dollars = chat.cost(k.model, tokens_in, tokens_out)
    chat._add_usage(db, tokens_in, tokens_out, dollars, what="cards")
    if text:
        _finish(db, kind, day, token, "done", text, k.model, dollars, keep)
    elif raw.strip():
        _finish(db, kind, day, token, "failed",
                f"Claude's reply held no card; it stopped with {stop}", k.model, dollars)
    else:
        _finish(db, kind, day, token, "failed",
                f"Claude gave no text; its reply stopped with {stop}", k.model, dollars)
    return get(db, kind, day)


# --- weekly advice -----------------------------------------------------------------
WEEK_MIN_DAYS = 4            # fewer fully logged days in the week: no advice


def week_key(today: date) -> str:
    """The Monday of the last full week: the week the advice is about."""
    from . import review
    return review.last_full_week(today)[0]


def weekly_facts(db: NutritionDB, today: date) -> dict:
    """Last full week as the Weekly review page shows it, where its grade
    lost points, which foods cost the most grade, and foods from the last
    eight weeks that the planner says would help on an average day of it."""
    from . import levers, planner, review
    from .nutrients import BY_KEY, DISPLAY_NUTRIENTS, NUTRIENT_KEYS

    start, end = review.last_full_week(today)
    first = review.week_before(start)[0]
    totals = {r["day"]: r for r in db.daily_totals_range(first, end)}
    goals = db.goals()
    r = review.build(totals, goals, start, end)
    if r.days < WEEK_MIN_DAYS:
        return {"enough": False,
                "why": f"Needs {WEEK_MIN_DAYS} fully logged days in the week; "
                       f"there are {r.days}."}
    week = {d: t for d, t in totals.items() if start <= d <= end}
    lost: dict[str, float] = {}
    for t in week.values():
        g = planner.day_grade(t, goals)
        for label, points in (g.losses if g else []):
            lost[label] = lost.get(label, 0.0) + points
    keys = [n.key for n in DISPLAY_NUTRIENTS]
    average = {k: statistics.fmean(t.get(k) or 0 for t in week.values())
               for k in NUTRIENT_KEYS}
    day_goals = planner.day_goals(goals, average)
    foods = levers.by_food(db.expanded_entries(start, end))
    grades = {d: g.score for d, t in week.items()
              if (g := planner.day_grade(t, goals)) is not None}
    found = [x for x in levers.levers(week, foods, goals) if x.gain >= 0.05][:3]
    company = levers.companions(grades, foods)
    additions = planner.best_additions(
        average, goals, db.recent_foods(limit=40, days=WINDOW_DAYS), n=3)
    return {
        "enough": True,
        "week": {"start": start, "end": end, "fully_logged_days": r.days},
        "mean_daily_grade": _r(r.grade, 1), "week_before": _r(r.grade_before, 1),
        "best_day": r.best_day, "worst_day": r.worst_day,
        "worst_day_cost_most": r.worst_reason,
        "per_day_average_against_goals": [
            {"nutrient": w.label, "unit": w.unit, "this_week": _r(w.now, 1),
             "week_before": _r(w.before, 1), "days_in_healthy_range": w.in_range,
             "healthy_range": [_r(day_goals[w.key]["healthy_low"], 1),
                               _r(day_goals[w.key]["healthy_high"], 1)]
             if w.key in day_goals else None,
             "against_the_week_before": w.moved}
            for w in r.nutrients if w.key in keys],
        "grade_points_lost_per_day": {label: _r(v / r.days, 2) for label, v in
                                      sorted(lost.items(), key=lambda x: -x[1])},
        "what_moves_the_grade": {
            "half_as_much": [{"food": x.name, "average_grade_gain": _r(x.gain, 2),
                              "days_eaten": x.days} for x in found],
            "with_and_without": [{"food": c.name, "grade_with": _r(c.with_avg, 1),
                                  "grade_without": _r(c.without_avg, 1),
                                  "days_eaten": c.days} for c in company[:2] + company[-2:]
                                 if c.days >= 2],
            "how_to_read": "half_as_much: his mean daily grade that week had he "
                           "eaten half as much of that food every time. "
                           "with_and_without: company, not cause."},
        "planner_additions_for_an_average_day": [
            {"food": _name(a.food), "grams": _r(a.grams), "helps": a.reason,
             "kcal": _r((a.food.get("energy_kcal") or 0) * a.grams / 100)}
            for a in additions],
        "units": {k: BY_KEY[k].unit for k in keys},
    }


WEEKLY_SYSTEM = """You write the weekly advice card on the Weekly review page \
of Jesse's personal nutrition tracker. The message holds the app's own review \
of last week (JSON): averages against his goals, where the grade lost points, \
which foods cost the most grade, and foods from his own library that the \
app's planner says would help on an average day of that week.

Write two or three concrete changes for the coming week, one line each, each \
line starting with "• ", at most 25 words per line.

Rules:
- Base every change on a finding in the data and say which goal it helps.
- Every number must be in the data; you may round it. Never work out a new one.
- Name only foods that are in the data, exactly as written there.
- "with_and_without" is company, not cause.
- Nothing else: no greeting, no heading, no Markdown besides the bullets.
- Plain English. He is a mathematician and an athlete: be precise, not preachy."""


def _plain_message(data: dict, _before: list[str]) -> str:
    return "\n".join(["The app's analyses:",
                      json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                      "", "Write the card."])


def _clean_lines(text: str) -> str:
    """At most four bullet lines, each tidied; anything that is not a bullet
    is dropped (a heading or a closing remark)."""
    lines = []
    for line in (text or "").splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if line[:1] in "•-*":
            line = "• " + line.lstrip("•-* ").strip()
            lines.append(line[:300])
    if not lines:                      # no bullets at all: keep it as one line
        return _clean(text)
    return "\n".join(lines[:4])


# --- evening top-up ---------------------------------------------------------------
EVENING_FROM = "17:00"       # the card is offered from this time of day
EVENING_OPTIONS = 2


def evening_ready() -> bool:
    """From EVENING_FROM until the day ends (past midnight, when the day
    ends later: ``clock.day_hours``)."""
    return clock.day_hours(_db._clock()) >= clock.day_hours(EVENING_FROM)


def _summed(rows: list[dict]) -> dict[str, float]:
    """Nutrient totals of ``entries_for_day`` rows (as ``totals_for_day``)."""
    from .nutrients import NUTRIENT_KEYS
    return {k: sum(r.get(k) or 0 for r in rows) for k in NUTRIENT_KEYS}


def evening_facts(db: NutritionDB, today: date) -> dict:
    """What today still lacks against its goals once the foods planned for
    today are eaten too (relative goals at those calories), and the foods
    from his own evenings of the last eight weeks that the planner says
    improve that day most, each at its best number of portions. A food that
    is already planned is not offered again. ``offer`` holds the picks for
    the Add buttons."""
    from . import planner
    from .nutrients import DISPLAY_NUTRIENTS

    day = today.isoformat()
    rows = db.entries_for_day(day, include_planned=True)
    plan = [r for r in rows if r["planned"]]
    eaten = _summed([r for r in rows if not r["planned"]])
    if (eaten.get("energy_kcal") or 0) <= 0:
        return {"enough": False, "why": "Nothing logged today yet."}
    goals = db.goals()
    if not any(g.get("enabled") for g in goals.values()):
        return {"enough": False, "why": "No goals switched on."}
    totals = _summed(rows)              # the day as planned: eaten + still planned
    planned_ids = {r["base_id"] for r in plan}
    since = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    candidates = [f for f in db.evening_foods(since, yesterday, EVENING_FROM)
                  if f["id"] not in planned_ids]
    options = planner.best_additions(totals, goals, candidates, n=EVENING_OPTIONS)
    if not options:
        return {"enough": False,
                "why": ("Nothing from your evenings would improve today on top of "
                        "what you have planned." if plan else
                        "Nothing from your evenings would improve today.")}
    now = planner.day_goals(goals, totals)
    amount = "eaten_and_planned" if plan else "eaten"
    short, over = [], []
    for n in DISPLAY_NUTRIENTS:
        g = now.get(n.key)
        if not g or not g.get("enabled"):
            continue
        value = totals.get(n.key) or 0
        if n.low_weight > 0 and value < g["healthy_low"]:
            short.append({"nutrient": n.label, "unit": n.unit, amount: _r(value),
                          "healthy_from": _r(g["healthy_low"]),
                          "short_by": _r(g["healthy_low"] - value)})
        elif n.high_weight > 0 and value > g["healthy_high"]:
            over.append({"nutrient": n.label, "unit": n.unit, amount: _r(value),
                         "healthy_up_to": _r(g["healthy_high"])})
    grade = planner.day_grade(eaten, goals)
    shown, offered = [], []
    for o in options:
        food = o.food
        serving = float(food.get("serving_grams") or 100)
        portions = round(o.grams / serving, 2) if serving else None
        after = planner.day_grade(planner.with_food(totals, food, o.grams), goals)
        shown.append({"food": _name(food), "portions": portions, "grams": _r(o.grams),
                      "kcal": _r((food.get("energy_kcal") or 0) * o.grams / 100),
                      "protein_g": _r((food.get("protein_g") or 0) * o.grams / 100),
                      "grade_with_it": _r(after.score, 1) if after else None,
                      "helps": o.reason, "eaten_in_the_evening": food.get("times")})
        offered.append({"food_id": food["id"], "name": _name(food),
                        "grams": round(o.grams, 1), "portions": portions,
                        "serving_label": food.get("serving_label") or "portion",
                        "energy_kcal": round((food.get("energy_kcal") or 0) * o.grams / 100)})
    out = {"enough": True, "time_now": _db._clock(),
           "grade_so_far": _r(grade.score, 1) if grade else None,
           "eaten_so_far": {"kcal": _r(eaten.get("energy_kcal")),
                            "protein_g": _r(eaten.get("protein_g"))}}
    if plan:
        with_plan = planner.day_grade(totals, goals)
        out["planned_for_later_today"] = [
            {"food": _name(r), "grams": _r(r["grams"]), "kcal": _r(r.get("energy_kcal")),
             "protein_g": _r(r.get("protein_g"))} for r in plan]
        out["with_the_planned_foods"] = {
            "kcal": _r(totals.get("energy_kcal")), "protein_g": _r(totals.get("protein_g")),
            "grade": _r(with_plan.score, 1) if with_plan else None}
    out.update({"still_short": short, "already_over": over,
                "options_from_his_evenings": shown, "offer": offered})
    return out


EVENING_SYSTEM = """You write the evening top-up card on the Today page of \
Jesse's personal nutrition tracker. The message holds what he has eaten today \
so far; the foods he has planned for later today, if any \
("planned_for_later_today"); what is still short or already over against his \
goals once those planned foods are eaten too; and one or two options from foods \
he often eats in the evening that the app's planner says would improve that day \
most, each with portions and his grade with it (planned foods included) (JSON).

Write one or two sentences, at most 50 words: what is still missing, and \
which option fills it best and why. Buttons to add the options sit right \
under your text, so do not repeat every amount.

Rules:
- Every number must be in the data; you may round it.
- Mention only the options given; suggest nothing else.
- Planned foods are his plan for the rest of today: count them as eaten, \
never suggest replacing or skipping them, and when there are any, make clear \
the option comes on top of them.
- No greeting, no heading, no Markdown, no lecture. Plain English; food names \
exactly as in the data."""


def _name(food: dict) -> str:
    from .db import variation_label
    return variation_label(food)


# --- yesterday's note into entries -------------------------------------------------
NOTE_CANDIDATES = 40          # library foods shown to Claude for one note
NOTE_PER_WORD = 6             # ...at most this many per word of the note
_STOP = {"and", "with", "the", "een", "met", "van", "en", "of", "a", "an", "half",
         "some", "wat", "beetje", "stuk", "stukjes", "plakje", "plakjes", "glas",
         "glazen", "bord", "kom", "slice", "slices", "piece", "pieces", "bowl",
         "glass", "cup", "handful", "handje", "gram", "grams"}


def notes_facts(db: NutritionDB, today: date) -> dict:
    """Yesterday's note, what yesterday already has logged, and the library
    foods whose names match a word of the note (``foodsearch.rank``): the
    only foods Claude may pick from. A product's name offers all its
    variations; a variation's own name ("snickers") offers that one."""
    from . import day_notes, foodsearch

    day = (today - timedelta(days=1)).isoformat()
    note = day_notes.get_note(db, day)
    if not note:
        return {"enough": False, "why": "No note for yesterday."}
    foods = db.foods(include_variations=True)
    seen: dict[int, dict] = {}
    for word in re.findall(r"[^\W\d_]{3,}", note.lower()):
        if word in _STOP:
            continue
        for food in foodsearch.rank(foods, word, limit=NOTE_PER_WORD,
                                    variations=foods)[0]:
            seen.setdefault(food["id"], food)
        if len(seen) >= NOTE_CANDIDATES:
            break
    if not seen:
        return {"enough": False, "why": "No food in your library matches the note."}
    logged = db.entries_for_day(day)
    return {
        "enough": True, "day": day, "weekday": date.fromisoformat(day).strftime("%A"),
        "note": note,
        "already_logged_that_day": [{"food": e["name"], "grams": _r(e["grams"])}
                                    for e in logged],
        "library_foods_that_may_match": [
            {"id": f["id"], "name": _name(f),
             "portion": f.get("serving_label") or None,
             "portion_g": _r(f.get("serving_grams"), 1) or None,
             "kcal_per_100g": _r(f.get("energy_kcal"))}
            for f in list(seen.values())[:NOTE_CANDIDATES]],
    }


NOTES_SYSTEM = """You turn a note Jesse wrote in his nutrition tracker into \
log entries. He jots a note when he has no time to log, to add it properly \
later. The message holds the note, what that day already has logged, and \
foods from his library that may match (JSON).

Answer with JSON only, no other text:
{"items": [{"food_id": <id>, "grams": <number>}], "unmatched": ["..."], \
"text": "<one sentence>"}

Rules:
- Use only ids from library_foods_that_may_match. Never invent one.
- grams: the amount in the note; for "2 slices" and the like use portion_g \
times the count; with no amount, one portion_g (or 100 g when there is none).
- Leave out what is already logged that day, and anything you cannot match \
with confidence: put those words in "unmatched".
- text: one plain sentence for him, e.g. which items you found and what you \
could not match. No Markdown."""


def notes_parse(db: NutritionDB, raw: str, facts_: dict) -> tuple[str, dict | None]:
    """Claude's JSON answer -> the card's text and its offer: only items that
    pass the chat's own check (``chat_actions.check``: a real food, sensible
    grams), for the note's day."""
    from . import chat_actions

    match = re.search(r"\{.*\}", raw or "", re.S)
    try:
        answer = json.loads(match.group(0)) if match else {}
    except ValueError:
        answer = {}
    allowed = {f["id"] for f in facts_.get("library_foods_that_may_match", [])}
    items = []
    for item in answer.get("items") or []:
        try:
            food_id, grams = int(item["food_id"]), float(item["grams"])
        except (KeyError, TypeError, ValueError):
            continue
        if food_id not in allowed:
            continue
        checked = chat_actions.check(db, {"day": facts_["day"], "items": [
            {"food_id": food_id, "grams": grams}]})
        if "proposal" in checked:
            items.extend(checked["proposal"]["items"])
    text = _clean(str(answer.get("text") or ""))
    unmatched = [str(u) for u in (answer.get("unmatched") or []) if str(u).strip()]
    if not text:
        text = (f"Found {len(items)} item{'s' if len(items) != 1 else ''} in your note."
                if items else "Nothing in the note matched your library.")
    if unmatched and not any(u.lower() in text.lower() for u in unmatched):
        text += " Not matched: " + ", ".join(unmatched[:6]) + "."
    keep = {"offer": items, "day": facts_["day"]} if items else None
    return text, keep


# --- the kinds ---------------------------------------------------------------------
# --- an experiment's verdict -------------------------------------------------------
def verdict_key(_today: date, experiment: dict) -> str:
    """Filed under the experiment: its last day and its id ("2026-12-14/3").
    Running it longer gives it a new last day, so a new verdict at its end."""
    return f'{experiment["end_day"]}/{experiment["id"]}'


def verdict_facts(db: NutritionDB, today: date, experiment: dict) -> dict:
    """The experiment's report as the Experiments page shows it: means per
    fully logged day before and during, each difference with its 95%
    interval, whether that interval leaves out zero, and whether the mean
    moved towards the healthy range. Skipped with fewer than
    ``experiments.MIN_DAYS`` fully logged days on a side."""
    from . import experiments
    from .db import display_name

    b_start, _ = experiments.baseline(experiment["start_day"], experiment["end_day"])
    totals = {r["day"]: r for r in db.daily_totals_range(b_start, experiment["end_day"])}
    food = None
    food_grams = None
    if experiment.get("food_id"):
        foods = {f["id"]: f for f in db.foods(include_variations=True,
                                              include_archived=True)}
        food = foods.get(experiment["food_id"])
        if food:
            food_grams = db.food_grams_by_day(experiments.food_family(food, foods),
                                              b_start, experiment["end_day"])
    r = experiments.report(experiment, totals, db.goals(), today=today,
                           food_grams=food_grams)
    out: dict = {"experiment": {"name": experiment["name"],
                                "note": experiment.get("note") or "",
                                "first_day": r.start, "last_day": r.end, "days": r.length,
                                "followed_food": display_name(food) if food else None},
                 "baseline": {"first_day": r.baseline_start, "last_day": r.baseline_end},
                 "fully_logged_days": {"before": r.days_before, "during": r.days_during}}
    if experiments.is_flip(experiment):
        on = experiments.on_days(experiment)
        del out["baseline"]
        out["design"] = {
            "kind": "coin flip",
            "how_to_read": "The app picked by a coin which days got the change "
                           "(half of them, fixed from the start). \"before\" below is "
                           "the days as usual and \"during\" the days with the "
                           "change, all inside the experiment.",
            "days_with_the_change": sum(on.values()), "days_as_usual":
                len(on) - sum(on.values())}
        out["fully_logged_days"] = {"as_usual": r.days_before,
                                    "with_the_change": r.days_during}
    if min(r.days_before, r.days_during) < experiments.MIN_DAYS:
        out["enough"] = False
        out["why"] = (f"Needs {experiments.MIN_DAYS} fully logged days on each side; "
                      f"there are {r.days_before} and {r.days_during}.")
        return out
    out["enough"] = True

    def row(x) -> dict | None:
        if x is None or x.before is None or x.during is None:
            return None
        line = {"what": x.label, "unit": x.unit, "before": round(x.before, 1),
                "during": round(x.during, 1),
                "difference": round(x.during - x.before, 1),
                "clear": x.clear, "moved": x.moved}
        if x.interval is not None:
            line["interval_95"] = [round(x.interval[1], 1), round(x.interval[2], 1)]
        return line

    out["grade_of_the_average_day"] = {
        "before": None if r.grade_before is None else round(r.grade_before, 1),
        "during": None if r.grade_during is None else round(r.grade_during, 1)}
    out["daily_grade"] = row(r.daily)
    out["nutrients"] = [line for x in r.rows if (line := row(x))]
    out["followed_food_grams_per_day"] = row(r.food)
    watch = [line for x in experiments.watch_rows(experiment, db.nights(), today)
             if (line := row(x))]
    if watch:
        out["the_watch_the_night_after_each_day"] = watch
    return out


VERDICT_SYSTEM = """You write the verdict card of an experiment in Jesse's \
personal nutrition tracker: he tried a change for a while, and the app compared \
those days with the same number of days just before (JSON in the message). For \
the daily grade (1 to 10) and each nutrient with a goal you get the mean per \
fully logged day before and during, the difference, its 95% interval \
("interval_95"), "clear" (true when that interval leaves out zero) and "moved" \
("closer" or "further": towards or away from his healthy range).

Write two to four lines, each starting with "• ", at most 30 words per line:
- First: did the change do what it was about? The experiment's name says what \
he changed; with a followed food, start from its grams per day.
- Then the one or two clearest other differences, and whether they moved \
towards or away from his healthy range.
- Say plainly when a difference is too small to tell from day-to-day noise \
("clear" is false), and when there were few days.
- With "design" (a coin flip): the app picked which days got the change, and \
"before" means the days as usual, "during" the days with the change, in the \
same weeks. Say "on days with the change" and "on days as usual", never \
"before" and "during". Such a comparison is fairer than before against \
after, and still no proof.
- "the_watch_the_night_after_each_day", when it is there: his Garmin's sleep, \
sleep score, overnight HRV and resting heart rate on the nights after the \
days before against the nights after the days during. Mention it only when a \
difference there is clear, or when the experiment was about sleep. It has no \
"moved": do not call a change in it good or bad for him.

Rules:
- Every number must be in the data; you may round it. Never work out a new one.
- Days are not independent (weekends, leftovers): call the interval a guide to \
how noisy the comparison is, never proof.
- No medical advice, no praise or scolding, no greeting."""


# --- the month in review ------------------------------------------------------------
MONTH_MODEL = chat.MODELS["best"]
MONTH_MAX_TOKENS = 12_000     # thinking counts toward it; the review itself is about 600 words
MONTH_MAX_CHARS = 6_000
MONTH_HEADINGS = ("Better", "Worse", "Could improve", "Last month's suggestions")


def month_key(_today: date, subject: dict) -> str:
    """Filed under the month itself ("2026-11"), so each month is paid for once."""
    return subject["month"]


def month_facts(db: NutritionDB, today: date, subject: dict) -> dict:
    from . import monthly
    return monthly.facts(db, today, subject)


MONTH_SYSTEM = """You write the month in review in Jesse's personal nutrition \
tracker: once a month, a careful look at the month that just ended against the \
month before. The app has done all the sums (JSON in the message): for both \
months each nutrient's mean per fully logged day, its spread and the days per \
goal band, the daily grade (1 to 10), weekdays against the weekend, kinds of \
day, when he eats, the foods, alcohol, his weight, experiments, how complete \
the log is, his day notes, his goals and what he wrote about himself. \
"change_from_the_month_before" gives each difference with its 95% interval and \
"clear": true when that interval leaves out zero. "the_watch", when it is \
there, is what his Garmin watch recorded that month: sleep (a night belongs \
to the day he woke up), overnight HRV, resting heart rate, steps and training \
per sport, with how he said he felt (1 to 5) after the sessions he rated. \
Its "covers" says how many nights and days of the month it has.

Write these sections, each starting with its heading on a line of its own, \
then two to five lines that each start with "• " (at most 45 words a line):
## Better
## Worse
## Could improve
## Last month's suggestions

- Better and Worse: what moved towards or away from his goals. Lead with what \
is clear; name the foods or days behind it when the facts show them.
- Could improve: two or three concrete changes for the coming month, each tied \
to a food, a day of the week or a habit that is in the facts.
- Last month's suggestions: only when "last_months_review" is there: how each \
of its suggestions went, by this month's numbers. Otherwise leave the section out.

Rules:
- Every number you write must be one of the numbers in the facts; you may \
round it. Never work out a new one (no sums, shares or differences of your \
own), and write small counts that are not in the facts as words.
- Call a difference real only when "clear" is true. Otherwise say it is too \
small to tell from day-to-day noise, or leave it out.
- Days are not independent (weekends, leftovers): an interval is a guide to \
the noise, never proof. "with_and_without" is company, not cause.
- Say so when the log limits a conclusion: few fully logged days, a large \
share of calories from estimated foods, few entries with a time.
- The watch: weave it in where it belongs (sleep or training next to what he \
ate), not as a section of its own. When it covers only part of the month, say \
it is a first look and draw no conclusion from it. Its sleep score, stages and calories are the \
watch's own estimates. Say nothing about the watch when "the_watch" is not there.
- Plain words, no praise or scolding, no medical advice, no greeting, no closing."""


def month_parse(_db: NutritionDB, raw: str, facts_: dict) -> tuple[str, dict | None]:
    """The review tidied to its headings and bullet lines, and the numbers in
    it that are none of the facts (``unchecked``): the page names those under
    the review, so a number the app cannot vouch for is never shown as if it
    could."""
    from . import monthly
    lines = []
    for line in (raw or "").splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if line.startswith("#"):
            lines.append("## " + line.lstrip("# ").strip().strip("*"))
        elif line[:1] in "•-*":
            lines.append("• " + line.lstrip("•-* ").strip())
        elif line and lines:
            lines.append(line)
    text = "\n".join(lines)
    if not any(line.startswith("• ") for line in lines):
        return "", None                    # no review in the reply: stored as failed
    if len(text) > MONTH_MAX_CHARS:
        text = text[:MONTH_MAX_CHARS].rsplit("\n", 1)[0]
    unchecked = monthly.unknown_numbers(text, facts_)
    return text, ({"unchecked": unchecked} if unchecked else None)


@dataclass(frozen=True)
class Kind:
    setting: str                                  # the on/off in settings.CHOICES
    facts: Callable[[NutritionDB, date], dict]    # {"enough": bool, "why"?, "offer"?, ...}
    system: str
    message: Callable[[dict, list[str]], str]
    clean: Callable[[str], str] = _clean
    key: Callable[[date], str] = lambda today: today.isoformat()
    ready: Callable[[], bool] = lambda: True      # e.g. not before the evening
    earlier: bool = False                         # show it its earlier cards
    max_tokens: int = MAX_TOKENS
    # (db, Claude's text, facts) -> (text, data to keep): for an answer that is
    # read, not only shown (the notes card's JSON). None: ``clean`` the text.
    parse: Callable | None = None
    # A card about one thing rather than a day (an experiment's verdict):
    # ``key(today, subject)`` and ``facts(db, today, subject)``.
    subject: bool = False
    # The month in review is the one card that is not a quick note: a strong
    # model that thinks (``thinking`` None: the model's own default).
    model: str = MODEL
    thinking: dict | None = field(default_factory=lambda: THINKING)


KINDS: dict[str, Kind] = {
    "pattern": Kind("card_pattern", facts, SYSTEM, _message, clean=_card,
                    earlier=True, max_tokens=PATTERN_MAX_TOKENS),
    "weekly": Kind("card_weekly", weekly_facts, WEEKLY_SYSTEM, _plain_message,
                   clean=_clean_lines, key=week_key),
    "evening": Kind("card_evening", evening_facts, EVENING_SYSTEM, _plain_message,
                    ready=evening_ready),
    "notes": Kind("card_notes", notes_facts, NOTES_SYSTEM, _plain_message,
                  max_tokens=900, parse=notes_parse),
    "verdict": Kind("card_verdict", verdict_facts, VERDICT_SYSTEM, _plain_message,
                    clean=_clean_lines, key=verdict_key, subject=True),
    "month": Kind("card_month", month_facts, MONTH_SYSTEM, _plain_message,
                  key=month_key, subject=True, max_tokens=MONTH_MAX_TOKENS,
                  parse=month_parse, model=MONTH_MODEL, thinking=None),
}
