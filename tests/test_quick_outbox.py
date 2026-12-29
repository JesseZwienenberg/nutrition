"""Sending what was logged after the quick page is closed (30 December 2026):
static/quick/quick-outbox.js, with node and a stand-in for the browser's cache
and lock; and the page opening the app, with the bar to the other pages."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from nicegui.testing import User

QUICK = Path(__file__).parents[1] / "nutrition" / "static" / "quick"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

RUNNER = """
const make = require(process.argv[1]), kept = {}, log = [];
const caches = {open: async () => ({
  match: async k => kept[k] && new Response(kept[k]),
  put: async (k, r) => { kept[k] = await r.text(); },
  delete: async k => delete kept[k]})};
let held = null;                                   // one lock is enough here
const locks = {request: async (name, options, work) => {
  if (!work) { work = options; options = {}; }
  if (held && options.ifAvailable) return work(null);
  while (held) await held;
  const mine = (async () => work({name}))();
  held = mine.catch(() => {}).then(() => { held = null; });
  return mine;
}};
const page = make(caches, locks), worker = make(caches, locks);
const add = n => ({client_id: 'id-' + n, food_id: 1, grams: n});
const waiting = () => JSON.parse(kept['/quick/waiting']).entries.map(e => e.client_id);
const answers = body => ({today: {day: body.day}, results: body.entries.map(e =>
  ({client_id: e.client_id, saved: true, entry_id: e.grams}))});
const later = () => new Promise(r => setTimeout(r, 20));
(async () => { %s; process.stdout.write(JSON.stringify(log)); })()
  .catch(e => { console.error(e); process.exit(1); });
"""


def _run(script: str) -> list:
    done = subprocess.run([NODE, "-e", RUNNER % script, str(QUICK / "quick-outbox.js")],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@needs_node
def test_the_worker_sends_what_the_page_left_and_only_once():
    assert _run("""
      await page.keep('2026-12-30', Array.from({length: 60}, (_, n) => add(n + 1)));
      const post = async body => { log.push(body.entries.length); return answers(body); };
      await worker.sendWaiting(post);
      const sent = await page.sent();
      log.push(sent.results.length, sent.today.day);
      await worker.sendWaiting(post)              // woken again before the page was open
    """) == [50, 10, 60, "2026-12-30"]


@needs_node
def test_when_it_fails_nothing_is_lost():
    assert _run("""
      await page.keep('2026-12-30', [add(1)]);
      await worker.sendWaiting(async () => { throw new Error('401'); })
        .catch(e => log.push(e.message));         // the browser hears it, and tries again
      log.push(waiting(), await page.sent());
      await worker.sendWaiting(async body => answers(body));
      log.push((await page.sent()).results.map(r => r.client_id))
    """) == ["401", ["id-1"], None, ["id-1"]]


@needs_node
def test_page_and_worker_never_send_at_the_same_time():
    # else an add could be taken out here while it is being logged there
    assert _run("""
      await page.keep('2026-12-30', [add(1)]);
      const sending = worker.sendWaiting(async body => { await later(); return answers(body); });
      log.push(await page.unlessBusy(() => log.push('not now')));
      const flush = page.exclusive(async () => log.push((await page.sent()).results.length));
      await sending; await flush;
      log.push(await page.unlessBusy(() => page.clearSent()), await page.sent())
    """) == [False, 1, True, None]


@needs_node
def test_a_browser_without_cache_or_lock_still_has_a_working_page():
    assert _run("""
      const bare = make(undefined, undefined);
      await bare.keep('2026-12-30', [add(1)]);
      log.push(await bare.sent(), await bare.exclusive(() => 'sent by the page'));
      await bare.clearSent();
      log.push(await bare.unlessBusy(() => {}))
    """) == [None, "sent by the page", True]


def test_the_outbox_takes_as_many_as_the_server_does():
    from nutrition import quick
    text = (QUICK / "quick-outbox.js").read_text(encoding="utf-8")
    assert int(re.search(r"BATCH = (\d+)", text)[1]) == quick.MAX_ITEMS


async def test_the_app_opens_here_with_a_way_to_the_other_pages(db, user: User):
    await user.open("/settings")
    from nutrition import main
    assert main.MANIFEST["start_url"] == "/quick/"
    page = (await user.http_client.get("/quick/")).text
    tabs = re.findall(r'<a class="q-tab" href="([^"]+)">.*?</svg>(\w+)</a>', page)
    assert [label for _, label in tabs] == ["Home", "Today", "Foods", "Patterns", "Health"]
    routes = {getattr(r, "path", None) for r in main.app.routes}
    assert {url for url, _ in tabs} <= routes
    # and the worker keeps every file the page loads
    worker = (await user.http_client.get("/quick/sw.js")).text
    for name in re.findall(r'/static/quick/([\w.-]+)\?v=', page):
        assert f"'/static/quick/{name}?v='" in worker, name
