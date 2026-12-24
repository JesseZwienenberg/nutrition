"""Trying again when Google's sign-in trips (nutrition/core/signin.py and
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

# argv: the worker, then [{at, type, status, text, ctype, mode, method, path, broken, offline}, ...]
RUNNER = """
const calls = JSON.parse(process.argv[2]), on = {}, kept = {};
let now = 0, call;
Date.now = () => now;
globalThis.self = {addEventListener: (n, f) => { on[n] = f; }, skipWaiting() {},
  registration: {unregister: async () => { kept.gone = true; return true; }}};
globalThis.caches = {open: async () => {
  if (call.broken) throw new Error('no storage');
  return {match: async k => kept[k] && new Response(kept[k]),
          put: async (k, r) => { kept[k] = await r.text(); }};
}};
Response.redirect = (to) => ({to});
globalThis.fetch = async () => {
  if (call.offline) throw new TypeError('Failed to fetch');
  if (call.type) return {type: call.type, headers: new Headers()};
  return new Response(call.text, {status: call.status || 200,
    headers: {'content-type': call.ctype || 'text/html'}});
};
(0, eval)(require('fs').readFileSync(process.argv[1], 'utf8'));
(async () => {
  const out = [];
  for (call of calls) {
    now = call.at;
    let answer = null;
    on.fetch({request: {mode: call.mode || 'navigate', method: call.method || 'GET',
                        url: 'https://app.example' + (call.path || '/today')},
              respondWith: p => { answer = p; }});
    const r = await answer;
    out.push(!r ? 'untouched' : r.to ? 'to ' + r.to : r.type === 'opaqueredirect' ? 'passed on'
      : await r.text());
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
def test_a_sign_in_that_works_and_the_app_itself_are_passed_on():
    long = "<html>" + "x" * 50_000 + ERROR            # far down a page it is no error
    assert _run({"at": T, "type": "opaqueredirect"}, {"at": T, "text": long},
                {"at": T, "text": "You don't have access", "status": 403},
                {"at": T, "text": ERROR, "ctype": "application/json"}) == [
        "passed on", long, "You don't have access", ERROR]


@needs_node
@pytest.mark.parametrize("status", [200, 400, 500])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_the_error_opens_the_app_again_a_few_times(status, method):
    error = {"text": ERROR, "status": status, "method": method,
             "path": "/_gcp_gatekeeper/authenticate?code=secret"}
    first, second, third, last, later = _run(*(
        {"at": T + ms, **error} for ms in (0, 1_000, 4_000, 10_000, 70_000)))
    assert first == later == "to /today"
    assert "setTimeout(go,2000)" in second and "setTimeout(go,5000)" in third
    assert "keeps failing" in last and "setTimeout" not in last      # never round in circles
    assert f"{method} /_gcp_gatekeeper/authenticate, status {status}." in last
    assert "secret" not in last


@needs_node
def test_without_a_store_it_does_not_try_again():
    assert "keeps failing" in _run({"at": T, "text": ERROR, "broken": True})[0]


@needs_node
def test_what_is_no_page_is_left_alone():
    paths = ["/backup/download", "/quick/", "/static/x.png", "/food-images/a.jpg", "/api/quick/today"]
    assert _run({"at": T, "text": ERROR, "mode": "cors"},
                *({"at": T, "text": ERROR, "path": p} for p in paths)) == ["untouched"] * 6


@needs_node
def test_when_google_refuses_the_worker_it_steps_aside():
    page, = _run({"at": T, "text": "Unauthorized", "status": 401})
    assert "function go(){location.reload()}go()" in page and "keeps failing" not in page
    assert "self.registration.unregister()" in signin.WORKER_FILE.read_text(encoding="utf-8")


@needs_node
def test_without_a_connection_it_says_so_and_waits_for_one():
    page, = _run({"at": T, "offline": True})
    assert "No connection" in page and 'addEventListener("online",once)' in page


async def test_every_page_registers_the_worker():
    async with user_simulation(lambda: ui.label("hello")) as user:
        signin.install()
        signin.install()      # a second call changes nothing
        home = await user.http_client.get("/")
        assert home.text.count("register('/signin-sw.js', {scope: '/'})") == 1
        worker = await user.http_client.get(signin.WORKER_PATH)
        assert worker.headers["content-type"].startswith("text/javascript")
        assert worker.headers["cache-control"] == "no-cache"
        assert "tryAgain" in worker.text
