"""Cards: short pieces Claude writes without being asked, at most once a day
each. So far one kind: "pattern", the Pattern of the day on Home.

Once a day is kept by the table, not by luck. A card is one row in
``ai_cards``, keyed by (kind, day). Before calling Claude, ``make`` claims
that row with an INSERT that only one caller can win, so a reload, a second
tab or a restart never calls twice for the same card on the same day. A card
that failed stays failed for that day: no retries.

The numbers come from the app's own analyses (``facts``): the same ones the
Patterns and Trends pages show. Claude only picks one and words it.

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

from . import chat, settings
from .db import NutritionDB, _now

# kind -> the setting that switches it on or off (settings.CHOICES)
KINDS = {"pattern": "card_pattern"}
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
        "SELECT kind, day, status, text, model, cost, created_at, updated_at "
        "FROM ai_cards WHERE kind = ? AND day = ?", (kind, day))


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
            text: str, model: str | None = None, dollars: float = 0.0) -> None:
    db.db.execute(
        "UPDATE ai_cards SET status = ?, text = ?, model = ?, cost = ?, updated_at = ? "
        "WHERE kind = ? AND day = ? AND token = ?",
        (outcome, text, model, round(dollars, 6), _now(), kind, day, token))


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
    if settings.get(db, KINDS[kind]) != "on":
        return False
    return chat.usage(db)["cost"] < chat.budget()


def due(db: NutritionDB, kind: str, row: dict | None) -> bool:
    """Should today's card be written now? ``row``: today's row, from ``get``."""
    return row is None and _wanted(db, kind)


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

    kinds = daytypes.compare(totals, db.day_kinds(start, end), goals,
                             ["energy_kcal", "protein_g"], order=daytypes.kinds(db))
    if any(k.kind != daytypes.UNLABELLED for k in kinds):
        out["kinds_of_day"] = [
            {"kind": k.kind, "days": k.days, "mean_kcal": _r(k.means["energy_kcal"]),
             "mean_protein_g": _r(k.means["protein_g"]),
             "mean_daily_grade": _r(k.daily_grade, 1)} for k in kinds]
    return out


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
- Do not repeat an earlier card, and pick a different subject from the last \
seven.
- No greeting, no heading, no Markdown, no advice. Plain English; food names \
exactly as in the data (they are mostly Dutch).
- He is a mathematician: be precise (say median or mean, and n)."""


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


# --- writing one ------------------------------------------------------------------
async def make(db: NutritionDB, kind: str = "pattern", today: date | None = None,
               client=None) -> dict | None:
    """Write today's card of ``kind`` if it is due and return its row; None
    when it is not wanted (switched off, no key, budget used up). Never
    raises: a problem is stored as a "failed" card, not tried again today
    unless you tap "Try again" (``retry``)."""
    today = today or date.today()
    day = today.isoformat()
    row = get(db, kind, day)
    if row is not None or not _wanted(db, kind, client):
        return row
    token = uuid.uuid4().hex
    if not _claim(db, kind, day, token):
        return get(db, kind, day)            # another tab or start got there first
    return await _write(db, kind, day, token, today, client)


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
                client=None) -> dict | None:
    """Write today's failed card again: only when you tap "Try again", never
    by itself. Only a failed card can be tried again and only one caller
    wins, so a double tap or two tabs still make one call. Returns the row
    as it is then (still failed when a call is not wanted)."""
    today = today or date.today()
    day = today.isoformat()
    row = get(db, kind, day)
    if status(row) != "failed" or not _wanted(db, kind, client):
        return row
    token = uuid.uuid4().hex
    if not _take_over(db, kind, day, token):
        return get(db, kind, day)            # another tap or tab got there first
    return await _write(db, kind, day, token, today, client)


async def _write(db: NutritionDB, kind: str, day: str, token: str, today: date,
                 client=None) -> dict | None:
    """Gather the facts, call Claude once and store the outcome on the row
    this caller holds (``token``). Never raises."""
    tokens_in = tokens_out = 0
    try:
        # The analyses ask the database a dozen questions: not on the event loop.
        data = await asyncio.to_thread(facts, db, today)
        if not data.get("enough"):
            _finish(db, kind, day, token, "skipped",
                    f"Needs {MIN_DAYS} fully logged days in the last {WINDOW_DAYS}; "
                    f"there are {data['period']['fully_logged_days']}.")
            return get(db, kind, day)
        message = _message(data, earlier(db, kind, today))
        client = client or await asyncio.to_thread(chat._client)
        response = await client.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM, thinking=THINKING,
            messages=[{"role": "user", "content": message}])
        stop = getattr(response, "stop_reason", None) or "unknown"
        tokens_in = getattr(response.usage, "input_tokens", 0) or 0
        tokens_out = getattr(response.usage, "output_tokens", 0) or 0
        text = _clean("".join(b.text for b in response.content
                              if getattr(b, "type", "") == "text"))
    except Exception as problem:  # noqa: BLE001  network, key, a bug in an analysis
        dollars = chat.cost(MODEL, tokens_in, tokens_out)
        if tokens_in or tokens_out:
            chat._add_usage(db, tokens_in, tokens_out, dollars, what="cards")
        detail = str(getattr(problem, "message", "") or problem)[:200]
        _finish(db, kind, day, token, "failed",
                f"{type(problem).__name__}: {detail}", MODEL, dollars)
        return get(db, kind, day)
    dollars = chat.cost(MODEL, tokens_in, tokens_out)
    chat._add_usage(db, tokens_in, tokens_out, dollars, what="cards")
    if text:
        _finish(db, kind, day, token, "done", text, MODEL, dollars)
    else:
        _finish(db, kind, day, token, "failed",
                f"Claude gave no text; its reply stopped with {stop}", MODEL, dollars)
    return get(db, kind, day)
