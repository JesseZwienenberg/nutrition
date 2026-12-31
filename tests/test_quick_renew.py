"""The quick page's sign-in renewing itself (31 December 2026): its service
worker sends /quick/?renew=... to Google and answers what comes back with the page
the phone keeps. With node and a stand-in for the browser."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WORKER = Path(__file__).parents[1] / "nutrition" / "static" / "quick" / "sw.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

RUNNER = """
const on = {}, out = [], wait = setTimeout;
let call;
globalThis.setTimeout = (f, ms) => wait(f, ms / 100);
globalThis.self = {addEventListener: (n, f) => { on[n] = f; },
                   location: {origin: 'https://app.example'}};
globalThis.importScripts = () => {};
globalThis.caches = {open: async () => ({match: async () => 'the kept page', put: async () => {}})};
globalThis.fetch = async () => {
  if (call === 'offline') throw new TypeError('Failed to fetch');
  if (call === 'starting') return new Promise(() => {});
  return call === 'google' ? {type: 'opaqueredirect'} : {type: 'basic', ok: true};
};
(0, eval)(require('fs').readFileSync(process.argv[1], 'utf8'));
(async () => {
  for (const [what, attempt] of JSON.parse(process.argv[2])) {
    call = what;
    let answer;
    on.fetch({request: {method: 'GET', mode: 'navigate', url: 'https://app.example/quick/?renew=' + attempt},
              respondWith: p => { answer = p; }, waitUntil() {}});
    const r = await answer;
    out.push(r.type || r);
  }
  process.stdout.write(JSON.stringify(out));
  process.exit(0);
})();
"""
KEPT = "the kept page"


@pytest.mark.parametrize("calls, answers", [
    # out to Google, and back within a moment: no waiting for the server
    ([["google", 1], ["starting", 1]], ["opaqueredirect", KEPT]),
    # and the next time out again
    ([["google", 1], ["starting", 1], ["google", 2]], ["opaqueredirect", KEPT, "opaqueredirect"]),
    # held back halfway, because he tapped a food: the next one starts anew
    ([["google", 1], ["google", 2]], ["opaqueredirect", "opaqueredirect"]),
    # signed in after all, no connection, or a server that has to start
    ([["app", 0]], [KEPT]), ([["offline", 0]], [KEPT]), ([["starting", 0]], [KEPT]),
])
def test_only_the_way_out_uses_the_network(calls, answers):
    done = subprocess.run([NODE, "-e", RUNNER, str(WORKER), json.dumps(calls)],
                          capture_output=True, text=True, timeout=60, check=True)
    assert json.loads(done.stdout) == answers
