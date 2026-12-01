"""Headlines: a row of short, rule-based statements about the selected
range ("Fiber up 18% vs the previous 30 days", "4 good days in a row").

Each generator looks at the range and returns candidate headlines with an
interestingness score; the page shows the best one per kind, top four
overall, so the row stays varied. Everything is computed from TrendData —
no AI involved."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from nicegui import ui

from nutrition.core import theme

from ..nutrients import DISPLAY_NUTRIENTS
from ..ui import fmt_price
from . import stats
from .data import TrendData, iso_days, shift_days
from .explorer import METRICS, _day_label

GOOD_GRADE = 7.0
SHOWN = 4


@dataclass
class Headline:
    kind: str           # one headline per kind is shown, for variety
    score: float        # higher = more worth showing
    icon: str
    tone: str           # "good" | "bad" | "neutral" — colours the icon only
    title: str
    detail: str
    day: str | None = None      # makes the card open that day


TONE_COLOR = {"good": theme.GOOD, "bad": theme.WARN, "neutral": theme.PRIMARY}


def _off(v: float, g: dict) -> float:
    """How far ``v`` sits outside the goal's healthy band, relative to the
    ideal (0 when inside it) — lets "closer to the goal" be compared across
    nutrients and directions."""
    scale = g["ideal"] or g["healthy_high"] or 1
    if v < g["healthy_low"]:
        return (g["healthy_low"] - v) / scale
    if v > g["healthy_high"]:
        return (v - g["healthy_high"]) / scale
    return 0.0


def _goal(td: TrendData, key: str) -> dict | None:
    g = td.goals.get(key)
    return g if g and g["enabled"] else None


def _graded_keys(td: TrendData) -> list[str]:
    """Day grade plus every nutrient with an enabled goal."""
    return ["grade"] + [n.key for n in DISPLAY_NUTRIENTS if _goal(td, n.key)]


def _short_range(start: str, end: str) -> str:
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    if s.month == e.month:
        return f"{s.day}–{e.day} {e:%b}"
    return f"{s.day} {s:%b} – {e.day} {e:%b}"


# ------------------------------------------------------------ generators

def _changes(td: TrendData, start: str, end: str, length: int) -> list[Headline]:
    prev_start, prev_end = shift_days(start, -length), shift_days(start, -1)
    if td.first_day is None or prev_start < td.first_day:
        return []
    out = []
    for k in _graded_keys(td):
        now, prev, pct = stats.period_compare(td.series(k, start, end),
                                              td.series(k, prev_start, prev_end))
        if pct is None:
            continue
        m = METRICS[k]
        up = now > prev
        if k == "grade":
            # A 1-10 score reads better as a change in points than in %.
            diff = abs(now - prev)
            if diff < .5:
                continue
            tone = "good" if up else "bad"
            score = min(diff * 1.5, 4) + 1
            title = f"Day grade {'up' if up else 'down'} {diff:.1f} points"
        else:
            if abs(pct) < 10:
                continue
            # a goal relative to energy: each period at its own mean kcal
            kcal_now = stats.mean(td.series("energy_kcal", start, end))
            kcal_prev = stats.mean(td.series("energy_kcal", prev_start, prev_end))
            d_now = _off(now, td.goal_at(k, kcal_now))
            d_prev = _off(prev, td.goal_at(k, kcal_prev))
            tone = ("good" if d_now < d_prev - 1e-9 else
                    "bad" if d_now > d_prev + 1e-9 else "neutral")
            score = min(abs(pct) / 10, 4) + (1 if tone != "neutral" else 0)
            title = f"{m.label} {'up' if up else 'down'} {abs(pct):.0f}%"
        out.append(Headline(
            "change", score, "trending_up" if up else "trending_down",
            tone, title,
            f"vs the previous {length} days · now {m.fmt(now)}"
            + (" avg" if k == "grade" else "/day")))
    return out


def _streaks(td: TrendData, start: str, end: str) -> list[Headline]:
    days = iso_days(start, end)

    def good(d: str) -> bool | None:
        g = td.grades.get(d)
        return None if g is None else g >= GOOD_GRADE

    longest, current = stats.streaks(days, good)
    out = []
    if current >= 3:
        out.append(Headline("streak", current * .8, "local_fire_department",
                            "good", f"{current} good days in a row",
                            f"every day graded {GOOD_GRADE:.0f}+ since "
                            f"{_day_label(days[-current])}"))
    elif longest >= 4:
        out.append(Headline("streak", longest * .5, "local_fire_department",
                            "neutral", f"Longest run: {longest} good days",
                            f"graded {GOOD_GRADE:.0f}+ in a row, in this range"))
    # A nutrient that's been in range for a while is worth a nod too.
    for n in DISPLAY_NUTRIENTS:
        g = _goal(td, n.key)
        if not g:
            continue
        _, cur = stats.streaks(days, lambda d, k=n.key: (
            None if not td.logged(d) else stats.in_band(td.value(k, d),
                                                        td.goal_on(k, d))))
        if cur >= 5:
            out.append(Headline("streak", cur * .6, "verified", "good",
                                f"{n.label} in range {cur} days running",
                                "every logged day since "
                                f"{_day_label(days[-cur])}"))
    return out


def _best_worst(td: TrendData, start: str, end: str) -> list[Headline]:
    graded = [(td.grades[d], d) for d in td.logged_days(start, end)
              if d in td.grades]
    if len(graded) < 5:
        return []
    best, worst = max(graded), min(graded)
    return [Headline("best", 2.4, "emoji_events", "good",
                     f"Best day: {_day_label(best[1])}",
                     f"graded {best[0]:.1f} / 10 · tap to open", best[1]),
            Headline("worst", 1.6, "sentiment_dissatisfied", "bad",
                     f"Toughest day: {_day_label(worst[1])}",
                     f"graded {worst[0]:.1f} / 10 · tap to open", worst[1])]


def _weeks(start: str, end: str) -> list[list[str]]:
    """The Mon–Sun weeks overlapping [start, end], clipped to it."""
    weeks: list[list[str]] = []
    for d in iso_days(start, end):
        if not weeks or date.fromisoformat(d).weekday() == 0:
            weeks.append([])
        weeks[-1].append(d)
    return weeks


def _weekly_runs(td: TrendData, start: str, end: str) -> list[Headline]:
    """A metric that's moved the right way several weeks in a row."""
    out = []
    weeks = [w for w in _weeks(start, end)
             if sum(td.logged(d) for d in w) >= 4]
    if len(weeks) < 3:
        return out
    for k in _graded_keys(td):
        if k == "grade":
            vals = [stats.mean(td.value(k, d) for d in w) for w in weeks]
            better = [b is not None and a is not None and b > a + .05
                      for a, b in zip(vals, vals[1:])]
        else:
            avgs = [stats.mean(td.value(k, d) for d in w) for w in weeks]
            kcals = [stats.mean(td.value("energy_kcal", d) for d in w) for w in weeks]
            vals = [None if a is None else _off(a, td.goal_at(k, kc))
                    for a, kc in zip(avgs, kcals)]
            better = [a is not None and b is not None and b < a - .01
                      for a, b in zip(vals, vals[1:])]
        run = 0
        for ok in reversed(better):
            if not ok:
                break
            run += 1
        if run >= 2:
            label = METRICS[k].label
            out.append(Headline(
                "weekly", run * 1.3, "stairs", "good",
                f"{label} improving {run} weeks running",
                "weekly average " + ("up" if k == "grade" else
                                     "closer to your goal") + " each week"))
    return out


def _consistency(td: TrendData, start: str, end: str, length: int) -> list[Headline]:
    logged = len(td.logged_days(start, end))
    if length < 7:
        return []
    if logged == length:
        return [Headline("logging", 1.0, "event_available", "good",
                         "Every day logged",
                         f"{logged} for {length} — trends here are solid")]
    share = logged / length
    if share < .7:
        return [Headline("logging", 2.2, "event_busy", "bad",
                         f"{logged} of {length} days logged",
                         "gaps make these trends less reliable")]
    return []


def _out_of_range(td: TrendData, start: str, end: str) -> list[Headline]:
    """The nutrient most often off its goal, or the most reliably on it."""
    days = td.logged_days(start, end)
    if len(days) < 5:
        return []
    out = []
    for n in DISPLAY_NUTRIENTS:
        g = _goal(td, n.key)
        if not g:
            continue
        bands = [stats.band(td.value(n.key, d), td.goal_on(n.key, d)) for d in days]
        over = sum(b in ("high", "high_bad") for b in bands)
        under = sum(b in ("low", "low_bad") for b in bands)
        ok = sum(b == "good" for b in bands)
        for count, word in ((over, "over its limit" if n.goal_dir == "max"
                             else "above range"), (under, "below range")):
            if count / len(days) >= .5:
                out.append(Headline("offender", count / len(days) * 3,
                                    "warning_amber", "bad",
                                    f"{n.label} {word}",
                                    f"on {count} of {len(days)} logged days"))
        if ok / len(days) >= .8:
            out.append(Headline("steady", ok / len(days) * 2.2,
                                "check_circle", "good",
                                f"{n.label} on target",
                                f"in range on {ok} of {len(days)} logged days"))
    return out


def _cost_weeks(td: TrendData, start: str, end: str) -> list[Headline]:
    weeks = [w for w in _weeks(start, end) if len(w) == 7
             and sum(td.logged(d) for d in w) >= 6]
    if len(weeks) < 2:
        return []
    totals = [(sum(td.cost.get(d, 0) for d in w), w) for w in weeks]
    totals = [t for t in totals if t[0] > 0]
    if len(totals) < 2:
        return []
    cheap = min(totals)
    est = sum(td.cost_est.get(d, 0) for d in cheap[1])
    sub = _short_range(cheap[1][0], cheap[1][-1])
    if est >= .005:
        sub += f" · incl. ~{fmt_price(est)} estimated for unpriced food"
    return [Headline("cost", 1.4, "savings", "neutral",
                     f"Cheapest week: {fmt_price(cheap[0])}", sub)]


def headlines(td: TrendData, start: str, end: str, length: int) -> list[Headline]:
    cands = (_changes(td, start, end, length) + _streaks(td, start, end)
             + _best_worst(td, start, end) + _weekly_runs(td, start, end)
             + _consistency(td, start, end, length)
             + _out_of_range(td, start, end) + _cost_weeks(td, start, end))
    best: dict[str, Headline] = {}
    for h in cands:
        if h.kind not in best or h.score > best[h.kind].score:
            best[h.kind] = h
    return sorted(best.values(), key=lambda h: h.score, reverse=True)[:SHOWN]


# ---------------------------------------------------------------- render

def render(td: TrendData, rs) -> None:
    items = headlines(td, rs.start, rs.end, rs.length)
    if not items:
        return
    with ui.element("div").classes("ph-grid w-full").style(
            "grid-template-columns:repeat(auto-fit,minmax(230px,1fr))"):
        for h in items:
            color = TONE_COLOR[h.tone]
            card = ui.element("div").classes(
                "ph-card" + (" ph-lift ph-link" if h.day else "")).style(
                "padding:14px 16px;display:flex;gap:12px;align-items:center;"
                "max-width:420px;" + ("cursor:pointer;" if h.day else ""))
            if h.day:
                card.on("click", lambda d=h.day: ui.navigate.to(f"/today/{d}"))
            with card:
                with ui.element("div").style(
                        f"flex:none;width:38px;height:38px;border-radius:12px;"
                        f"background:{theme.rgba(color, .12)};display:flex;"
                        "align-items:center;justify-content:center"):
                    ui.icon(h.icon).classes("text-xl").style(f"color:{color}")
                with ui.column().classes("gap-0").style("min-width:0"):
                    ui.label(h.title).classes("text-sm").style(
                        f"font-weight:600;color:{theme.INK}")
                    ui.label(h.detail).classes("text-xs ph-muted")
