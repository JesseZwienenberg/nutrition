"""The tips on the pause screen (``/paused``) and on the card over a page that is
loading again (``theme._CONNECTION_SCRIPT``), like those on a game's loading
screen, but each one a fact from his own log. Pure.

Home works them out from the ``TrendData`` it has loaded anyway and leaves them
in the browser (``STORE``); those screens pick one there. So neither asks the
server anything, and the tip costs the loading no time.

A tip can be read days after it was written, so each says over which days it is
or names its date, and none says "now" or "in a row". Like every average in the
app they are of fully logged days, up to yesterday.

They are shown without "Tip:" before them, because they are facts and not advice
(Jesse, 28 December). A line that does say what to do may carry it in its text.
"""
from __future__ import annotations

import json
import statistics
from datetime import date
from typing import TYPE_CHECKING

from . import clock
from .nutrients import DISPLAY_NUTRIENTS

if TYPE_CHECKING:             # the trends package brings its pages along
    from .trends.data import TrendData

LOOK_BACK_DAYS = 90
MIN_DAYS = 14                 # logged days before there is any tip
MIN_WEEKDAY = 4               # of one weekday, or one odd day decides it
KCAL_OFF = .15                # a weekday this far off the average is worth a tip
NUTRIENT_OFF = .25
GRADE_OFF = .5
OFTEN = .5                    # out of range on this share of the days
STEADY = .8                   # in range on this share
KEEP_DAYS = 14                # none older than this is shown

_WEEKDAYS = ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays",
             "Saturdays", "Sundays"]


def _by_weekday(td: TrendData, key: str, days: list[str]) -> tuple[float, dict[int, float]]:
    """The mean of all days, and that of each weekday with enough of them."""
    values = [(date.fromisoformat(d).weekday(), v) for d in days
              if (v := td.value(key, d)) is not None]
    if not values:
        return 0.0, {}
    groups = {n: [v for w, v in values if w == n] for n in range(7)}
    return (statistics.fmean(v for _, v in values),
            {n: statistics.fmean(g) for n, g in groups.items() if len(g) >= MIN_WEEKDAY})


def _furthest(td: TrendData, key: str, days: list[str]) -> tuple[int, float] | None:
    """The weekday furthest from the average, and how far (.18 is 18% more)."""
    mean, per = _by_weekday(td, key, days)
    if mean <= 0 or not per:
        return None
    n = max(per, key=lambda w: abs(per[w] - mean))
    return n, per[n] / mean - 1


def _amount(off: float) -> str:
    return f'{abs(off) * 100:.0f}% {"more" if off > 0 else "less"}'


def tips(td: TrendData) -> list[str]:
    from .trends import stats
    from .trends.data import shift_days
    if td.empty:
        return []
    days = td.logged_days(max(td.first_day, shift_days(td.last_day, 1 - LOOK_BACK_DAYS)),
                          td.last_day)
    if len(days) < MIN_DAYS:
        return []
    over = f"In the last {LOOK_BACK_DAYS} days"
    out = []

    found = _furthest(td, "energy_kcal", days)
    if found and abs(found[1]) >= KCAL_OFF:
        out.append(f"{over}, you ate {_amount(found[1])} on {_WEEKDAYS[found[0]]} "
                   "than on your average day.")

    # Alcohol is nearly always 0, so a percentage of its average says little.
    others = [(n, f) for n in DISPLAY_NUTRIENTS
              if n.key not in ("energy_kcal", "alcohol_g")
              and (f := _furthest(td, n.key, days))]
    if others:
        n, (weekday, off) = max(others, key=lambda o: abs(o[1][1]))
        if abs(off) >= NUTRIENT_OFF:
            out.append(f"{over}, you had {_amount(off)} {n.label.lower()} on "
                       f"{_WEEKDAYS[weekday]} than on your average day.")

    mean, per = _by_weekday(td, "grade", days)
    if per:
        best = max(per, key=per.get)
        if per[best] - mean >= GRADE_OFF:
            out.append(f"{over}, {_WEEKDAYS[best]} were your best days, with an "
                       f"average grade of {per[best]:.1f}.")

    counts = []                                   # (share, nutrient, days, what)
    for n in DISPLAY_NUTRIENTS:
        if not (td.goals.get(n.key) or {}).get("enabled"):
            continue
        bands = [stats.band(td.value(n.key, d), td.goal_on(n.key, d)) for d in days]
        for what, names, least in (("above your range", ("high", "high_bad"), OFTEN),
                                   ("below your range", ("low", "low_bad"), OFTEN),
                                   ("in range", ("good",), STEADY)):
            count = sum(b in names for b in bands)
            if count / len(days) >= least:
                counts.append((count, n.label.lower(), what))
    for wanted in (lambda what: what != "in range", lambda what: what == "in range"):
        if some := [c for c in counts if wanted(c[2])]:
            count, label, what = max(some, key=lambda c: c[0])
            out.append(f"{over}, you were {what} for {label} on {count} of {len(days)} logged days.")

    if td.grades:
        day = max(td.grades, key=lambda d: (td.grades[d], d))
        when = date.fromisoformat(day)
        out.append(f"Your high score is {td.grades[day]:.1f}, set on "
                   f"{when.day} {when:%B %Y}.")
    return out


STORE = "ph-tips"                                 # the key in localStorage


def keep_script(found: list[str]) -> str:
    """Leaves the tips in the browser, with the day they were written."""
    kept = json.dumps({"day": clock.calendar_today().isoformat(), "tips": found})
    return f"try {{ localStorage.setItem('{STORE}', {json.dumps(kept)}); }} catch (e) {{}}"


# One of the kept tips as a JavaScript expression; "" when there is none.
PICK = f"""(function () {{
  try {{
    var kept = JSON.parse(localStorage.getItem('{STORE}') || 'null');
    var tips = kept && Array.isArray(kept.tips) ? kept.tips : [];
    if (!tips.length || !(Date.now() - Date.parse(kept.day) < {KEEP_DAYS} * 86400000)) return '';
    return tips[Math.floor(Math.random() * tips.length)];
  }} catch (e) {{ return ''; }}
}})()"""

# Puts one in the element ``#tip``, which holds something else to read when
# there is none.
SHOW_SCRIPT = f"""(function () {{
  var tip = {PICK};
  if (tip) document.getElementById('tip').textContent = tip;
}})();"""
