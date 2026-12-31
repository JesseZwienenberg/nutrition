"""The quick page's own arithmetic (nutrition/static/quick/quick-core.js)
gives the same answers as the Python it copies: portions, the day, the
search and the numbers. Runs the file with node; skipped where node is not
installed (GitHub's test machines have it)."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from nutrition import clock, foodsearch, mealtimes, portions
from nutrition import db as db_module
from nutrition.ui import day_is_early, fmt

CORE = Path(__file__).parents[1] / "nutrition" / "static" / "quick" / "quick-core.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

RUNNER = """
const core = require(process.argv[1]);
const calls = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = calls.map(([name, args]) => {
  if (name === 'dayOf') return core.dayOf(new Date(...args[0]), args[1]);
  if (name === 'timeOf') return core.timeOf(new Date(...args[0]));
  if (name === 'isEarly') return core.isEarly(new Date(...args[0]), args[1]);
  if (name === 'rank') {
    const [found, total] = core.rank(...args);
    return [found.map(f => f.id), total];
  }
  return core[name](...args);
});
process.stdout.write(JSON.stringify(out));
"""


def run(calls: list) -> list:
    done = subprocess.run([NODE, "-e", RUNNER, str(CORE)], input=json.dumps(calls),
                          capture_output=True, text=True, timeout=60, check=True)
    return json.loads(done.stdout)


AMOUNTS = [(250, 150), (100, 8.33), (41.7, 8.33), (16.7, 8.33), (330, 330), (495, 330),
           (60, 60), (0, 100), (123.4, 100), (75, 30), (1000, 333.3), (12.5, 0)]
FACTORS = (1 / 3, 0.5, 2, 3)                                 # the amount buttons


def test_portions_match_portions_py():
    calls = [["portionsOf", [g, s]] for g, s in AMOUNTS]
    calls += [["gramsOf", [p, s]] for p in (0, 0.25, 1, 1.5, 2.01, 5) for s in (8.33, 150)]
    calls += [["step", [g, s, by]] for g, s in AMOUNTS if s for by in (1, -1)]
    calls += [["times", [g, s, f]] for g, s in AMOUNTS for f in FACTORS]
    expected = [portions.portions_of(g, s) for g, s in AMOUNTS]
    expected += [portions.grams_of(p, s) for p in (0, 0.25, 1, 1.5, 2.01, 5) for s in (8.33, 150)]
    expected += [list(portions.step(g, s, by)) for g, s in AMOUNTS if s for by in (1, -1)]
    expected += [list(portions.times(g, s, f)) for g, s in AMOUNTS for f in FACTORS]
    flat = [x for v in run(calls) for x in (v if isinstance(v, list) else [v])]
    assert flat == pytest.approx([x for v in expected
                                  for x in (v if isinstance(v, list) else [v])])


def _python_day(moment: datetime, day_end: str) -> str:
    hours = int(day_end[:2]) if day_end in ("00:00", "01:00", "02:00", "03:00",
                                            "04:00", "05:00", "06:00") else 0
    return (moment - timedelta(hours=hours)).date().isoformat()   # clock.today


@pytest.mark.parametrize("day_end", ["00:00", "04:00", "06:00", "nonsense", ""])
def test_the_day_is_the_one_the_server_counts(day_end):
    moments = [datetime(2026, 12, 2, h, m) for h, m in
               ((0, 0), (0, 30), (3, 59), (4, 0), (5, 59), (6, 0), (12, 0), (23, 59))]
    moments += [datetime(2026, 1, 1, 1, 0), datetime(2026, 3, 1, 2, 0),
                datetime(2026, 3, 29, 3, 30)]                # new year, March, summer time
    calls = [["dayOf", [[m.year, m.month - 1, m.day, m.hour, m.minute], day_end]]
             for m in moments]
    assert run(calls) == [_python_day(m, day_end) for m in moments]


def test_the_time_of_day():
    assert run([["timeOf", [[2026, 11, 2, 8, 5]]], ["timeOf", [[2026, 11, 2, 23, 59]]]]) == [
        "08:05", "23:59"]


FOODS = [{"id": i, "name": n} for i, n in enumerate([
    "Banana", "Bier - Inedit (Wit)", "Bier - 0.0", "banana Porridge", "Proteïne shake",
    "Greek yoghurt", "Chicken breast", "Chicken wrap", "tortilla Wrap", "Oats",
    "Straße brood", "Whole milk", "Yoghurt (Greek, 0%)", "Kip-curry"], start=1)]


@pytest.mark.parametrize("term", ["", "ban", "BANANA", "wrap", "chicken w", "proteine",
                                  "wit", "bier", "greek", "yog", "0", "xyz", "  oats ",
                                  "strasse", "curry", "(greek"])
def test_the_search_finds_what_the_add_sheet_finds(term):
    boost = {2: 3.0, 8: 1.5, 13: 0.4}
    found, total = foodsearch.rank(FOODS, term, 5, boost)
    assert run([["rank", [FOODS, term, 5, {str(k): v for k, v in boost.items()}]]]) == [
        [[f["id"] for f in found], total]]


@pytest.mark.parametrize("value, unit", [
    (0, "g"), (0.25, "g"), (0.35, "g"), (0.45, "g"), (12.25, "g"), (12.75, "g"), (12.04, "g"),
    (12.06, "g"), (99.95, "g"), (99.96, "g"), (150, "g"), (1234.4, "g"), (2.5, "kcal"),
    (3.5, "kcal"), (1234.5, "kcal"), (1234.6, "kcal"), (12, "kcal"), (2850, "kcal"),
    (1234567.8, "kcal")])
def test_numbers_look_as_in_the_app(value, unit):
    assert run([["fmt", [value, unit]]]) == [fmt(value, unit)]


@pytest.mark.parametrize("day_end", ["00:00", "04:00"])
def test_the_order_and_early_in_the_day_match_today(day_end, monkeypatch):
    times = ["12:15", "00:30", None, "07:30", "12:15", "03:59", "04:00", "23:50", None]
    entries = [{"id": i, "eaten_at": t} for i, t in enumerate(times)]
    clock.set_day_end(day_end)
    moments = [(h, m) for h in (0, 3, 4, 12, 19, 20, 23) for m in (0, 59)]
    order, *early = run([["inOrder", [entries, day_end]]]
                        + [["isEarly", [[2026, 11, 31, h, m], day_end]] for h, m in moments])
    assert order == mealtimes.in_order(entries)
    expected = []
    for h, m in moments:
        monkeypatch.setattr(db_module, "_clock", lambda h=h, m=m: f"{h:02}:{m:02}")
        expected.append(day_is_early(db_module.today_iso()))
    assert early == expected
