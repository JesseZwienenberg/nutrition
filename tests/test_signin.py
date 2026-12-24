"""One more try when Google's sign-in trips (nutrition/core/signin.py and
static/signin-sw.js; the worker runs in node with a stand-in for the browser)."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from nicegui import ui
from nicegui.testing import user_simulation

from nutrition.core import signin

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

ERROR = ("There was a problem with your request. Please reference "
         "https://cloud.google.com/iap/docs/faq#error_codes. Error code 11")

# argv: the worker, then [{at, type, status, text, mode, method, broken}, ...]
RUNNER = """
const calls = JSON.parse(process.argv[2]), on = {}, kept = {};
let now = 0, call;
Date.now = () => now;
globalThis.self = {addEventListener: (n, f) => { on[n] = f; }, skipWaiting() {}};
globalThis.caches = {open: async () => {
  if (call.broken) throw new Error('no storage');
  return {match: async k => kept[k] && new Response(kept[k]),
          put: async (k, r) => { kept[k] = await r.text(); }};
}};
Response.redirect = (to) => ({to});
globalThis.fetch = async () => call.type === 'opaqueredirect' ? {type: call.type}
  : new Response(call.text, {status: call.status || 200});
(0, eval)(require('fs').readFileSync(process.argv[1], 'utf8'));
(async () => {
  const out = [];
  for (call of calls) {
    now = call.at;
    let answer = null;
    on.fetch({request: {mode: call.mode || 'navigate', method: call.method || 'GET'},
              respondWith: p => { answer = p; }});
    const r = await answer;
    out.push(!r ? 'untouched' : r.to ? 'to ' + r.to : r.type === 'opaqueredirect' ? 'passed on'
      : 'shown: ' + await r.text());
  }
  process.stdout.write(JSON.stringify(out));
})();
"""
T = 1_800_000_000_000


def _run(*calls: dict) -> list[str]:
    done = subprocess.run([NODE, "-e", RUNNER, str(signin.WORKER_FILE), json.dumps(calls)],
                          capture_output=True, text=True, timeout=60, check=True)
    return json.loads(done.stdout)


@needs_node
def test_a_sign_in_that_works_is_passed_on():
    assert _run({"at": T, "type": "opaqueredirect"}) == ["passed on"]


@needs_node
@pytest.mark.parametrize("status", [200, 400, 500])
def test_the_error_opens_the_app_again_only_once(status):
    error = {"text": ERROR, "status": status}
    assert _run({"at": T, **error}, {"at": T + 3_000, **error}, {"at": T + 90_000, **error}) == [
        "to /today", "shown: " + ERROR, "to /today"]


@needs_node
def test_anything_else_is_left_alone():
    assert _run({"at": T, "text": "You don't have access", "status": 403},
                {"at": T, "text": ERROR, "broken": True},      # could go round in circles
                {"at": T, "text": ERROR, "mode": "cors"},
                {"at": T, "text": ERROR, "method": "POST"}) == [
        "shown: You don't have access", "shown: " + ERROR, "untouched", "untouched"]


async def test_every_page_registers_the_worker():
    async with user_simulation(lambda: ui.label("hello")) as user:
        signin.install()
        signin.install()      # a second call changes nothing
        home = await user.http_client.get("/")
        assert home.text.count("register('/signin-sw.js', {scope: '/_gcp_gatekeeper/'})") == 1
        worker = await user.http_client.get(signin.WORKER_PATH)
        assert worker.headers["content-type"].startswith("text/javascript")
        assert worker.headers["cache-control"] == "no-cache"
        assert "handBack" in worker.text
