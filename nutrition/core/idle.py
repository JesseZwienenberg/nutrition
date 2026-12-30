"""Idle-tab safeguard for the online version.

Every open tab keeps a live connection to the server, and Cloud Run counts the
time a connection is open. A tab forgotten in the background would keep the
app awake (and billed) for hours. With ``IDLE_MINUTES`` set, a tab without any
mouse, keyboard or touch activity for that long moves to a tiny static
``/paused`` page, which closes the connection. One tap brings you back to
where you were.

The same script also reloads a page whose connection has been lost for a while
(after a new version was deployed, or once the Google sign-in needs a refresh),
instead of leaving a "connection lost" message on screen. And a page that slept
on the phone for longer than the server keeps pages is loaded again the moment
it is back on screen, the way closing and opening the app would. On a phone that
is Log food (/quick/, which the phone keeps itself) when the server doesn't
answer at once, because it has to start first (``COME_BACK_SCRIPT``).

Locally ``IDLE_MINUTES`` is not set, so nothing changes there.
"""
from __future__ import annotations

import html
import os

from fastapi.responses import HTMLResponse
from nicegui import Client, app, ui

from nutrition import tips
from nutrition.core import theme

PAUSED_PATH = "/paused"
CHECK_EVERY_MS = 5_000
RELOAD_AFTER_LOST_MS = 20_000
KEEP_SECONDS = 120          # how long the server keeps a page without a connection (main.RECONNECT_SECONDS)
AWAY_MS = 60_000            # away this long: the page gets RETURN_MS to reconnect, not RELOAD_AFTER_LOST_MS
RETURN_MS = 4_000
RETRY_MS = 12_000            # a reload that hangs is tried again after this long, then twice as long, ...
#                             (not under 10 s: that is how long Chrome takes to give up on a dead connection)
ANSWER_MS = 2_000            # a server that is on answers well within this; a cold start takes longer

# phComeBack(load): back on a page the server has dropped. Phones only bring
# the app back on the page it was left on, so without this Jesse still waited
# out the cold start there (30 December) although the app opens on Log food.
# So: ask the server something small (which also starts it). An answer: load()
# the page. None in time, or no connection: Log food, if this phone has kept it,
# with the page itself one step back in the history. On a computer: always load().
COME_BACK_SCRIPT = f"""
  function phComeBack(load) {{
    if (!window.caches || !window.matchMedia || !matchMedia('(pointer: coarse)').matches) {{
      load();
      return;
    }}
    caches.keys().then(function (names) {{
      return names.some(function (n) {{ return n.indexOf('quick-shell-') === 0; }});
    }}).catch(function () {{ return false; }}).then(function (kept) {{
      if (!kept) {{ load(); return; }}
      var done = false;
      function once(go) {{ if (!done) {{ done = true; go(); }} }}
      function logFood() {{ location.href = '/quick/'; }}
      if (navigator.onLine === false) {{ once(logFood); return; }}
      setTimeout(function () {{ once(logFood); }}, {ANSWER_MS});
      fetch('{PAUSED_PATH}', {{cache: 'no-store', redirect: 'manual',
        headers: {{'X-Requested-With': 'XMLHttpRequest'}}}}).then(
        function () {{ once(load); }}, function () {{ once(logFood); }});
    }});
  }}"""


def gone_after_ms(keep_seconds: float) -> int:
    """How long a page must have been asleep before the server has surely
    dropped it. The server notices a silent page after at most 1.2 times
    ``keep_seconds`` (NiceGUI's ping interval and timeout) and then keeps it for
    ``keep_seconds``; a minute more because Chrome runs the timers of a page
    in the background only once a minute."""
    return int((keep_seconds * 2.2 + 60) * 1000)


def minutes_from_env() -> float:
    """``IDLE_MINUTES`` as a number; 0 (off) when unset or empty."""
    raw = (os.environ.get("IDLE_MINUTES") or "").strip()
    if not raw:
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"IDLE_MINUTES must be a number, not {raw!r}") from None
    return max(value, 0.0)


def safe_next(value: str | None) -> str:
    """Only allow going back to a path on this same site."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value


def script(minutes: float, keep_seconds: float = KEEP_SECONDS) -> str:
    """The ``<script>`` added to every page."""
    limit_ms = int(minutes * 60_000)
    return f"""<script>
(function () {{
  var limit = {limit_ms}, last = Date.now(), lostSince = 0;
  // ran: when this page last ran at all (a phone freezes a page in the
  // background). gone: it slept so long that the server has dropped it.
  var ran = Date.now(), gone = false, hiddenAt = 0, returning = false;
  var tries = 0, nextTry = 0;
{COME_BACK_SCRIPT}
  function active() {{ last = Date.now(); }}
  ['pointerdown', 'pointermove', 'keydown', 'wheel', 'scroll', 'touchstart'].forEach(function (e) {{
    window.addEventListener(e, active, {{passive: true, capture: true}});
  }});
  function connected() {{ return !!(window.socket && window.socket.connected); }}
  // Load the page again. The old page keeps running until the new one arrives,
  // and a second reload throws the first away, so leave each one time to
  // finish; but do try again, because the first request after a phone wakes up
  // can hang on a connection that died meanwhile.
  function again() {{
    if (Date.now() < nextTry) return;
    if (navigator.onLine === false) {{   // nothing to load now, but Log food opens
      if (!gone) return;
      nextTry = Date.now() + {RETRY_MS};
      phComeBack(function () {{ nextTry = 0; }});
      return;
    }}
    nextTry = Date.now() + {RETRY_MS} * Math.pow(2, tries++);
    window.phReloading = true;   // theme._CONNECTION_SCRIPT leaves the connection alone
    // NiceGUI reloads by itself when its reconnect fails: not on top of ours
    try {{ if (window.socket) window.socket.disconnect(); }} catch (e) {{}}
    if (gone) phComeBack(function () {{ location.reload(); }});
    else location.reload();
  }}
  function wake() {{
    var slept = Date.now() - ran > {gone_after_ms(keep_seconds)};
    if (slept) gone = true;
    ran = Date.now();
    return slept;
  }}
  function late() {{
    if (returning && !document.hidden && !connected()) again();
    if (connected()) returning = false;
  }}
  document.addEventListener('visibilitychange', function () {{
    wake();
    if (document.hidden) {{ hiddenAt = Date.now(); return; }}
    active();
    var away = hiddenAt ? Date.now() - hiddenAt : 0;
    hiddenAt = 0;
    if (gone) again();
    else if (away > {AWAY_MS}) {{ returning = true; setTimeout(late, {RETURN_MS}); }}
  }});
  window.addEventListener('online', function () {{
    if (document.hidden) return;
    if (gone) again();
    else if (returning) setTimeout(late, {RETURN_MS});
  }});
  setInterval(function () {{
    var slept = wake(), now = Date.now();
    if ((gone || window.phReloading) && !document.hidden) {{ again(); return; }}
    if (slept) return;   // just woken, about to be shown: not the moment to pause
    if (now - last > limit) {{
      var back = location.pathname + location.search + location.hash;
      location.replace('{PAUSED_PATH}?next=' + encodeURIComponent(back));
      return;
    }}
    var s = window.socket;   // NiceGUI's connection; did_handshake: it was connected once
    if (!s || s.connected || !window.did_handshake || document.hidden || navigator.onLine === false) {{
      lostSince = 0;
      return;
    }}
    if (!lostSince) lostSince = now;
    else if (now - lostSince > {RELOAD_AFTER_LOST_MS}) again();
  }}, {CHECK_EVERY_MS});
}})();
</script>"""


def paused_html(next_url: str) -> str:
    """The static page an idle tab moves to. It has no live connection."""
    href = html.escape(safe_next(next_url), quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Paused</title>
{theme.BACK_HOME_SCRIPT}
<style>
  html, body {{ height: 100%; margin: 0; }}
  body {{ display: flex; align-items: center; justify-content: center; cursor: pointer;
         font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
         background: #f4f4f5; color: #18181b; }}
  @media (prefers-color-scheme: dark) {{ body {{ background: #18181b; color: #f4f4f5; }} }}
  main {{ text-align: center; padding: 24px; }}
  h1 {{ font-size: 22px; margin: 0 0 8px; }}
  p {{ margin: 0 auto; max-width: 340px; opacity: .7; line-height: 1.5; }}
  a {{ display: inline-block; padding: 12px 28px; margin-bottom: 28px; color: inherit;
       text-decoration: none; font-weight: 600; animation: wait 2.4s ease-in-out infinite; }}
  @keyframes wait {{ 50% {{ opacity: .35; }} }}
  @media (prefers-reduced-motion: reduce) {{ a {{ animation: none; }} }}
  .touch {{ display: none; }}
  @media (pointer: coarse) {{ .touch {{ display: inline; }} .keys {{ display: none; }} }}
</style>
</head>
<body>
<main>
  <h1>Paused</h1>
  <a id="continue" href="{href}"><span class="keys">Press any key to continue</span><span
     class="touch">Tap to continue</span></a>
  <p id="tip">This tab was idle, so it took a break.</p>
</main>
<script>
  {tips.SHOW_SCRIPT}
{COME_BACK_SCRIPT}
  function go() {{
    phComeBack(function () {{
      location.replace(document.getElementById('continue').getAttribute('href'));
    }});
  }}
  document.body.addEventListener('click', go);
  document.addEventListener('keydown', go);
  // paused while out of sight: carry on by itself once it is looked at again
  document.addEventListener('visibilitychange', function () {{ if (!document.hidden) go(); }});
</script>
</body>
</html>"""


def _paused(next: str = "/") -> HTMLResponse:  # noqa: A002 - the query parameter is called next
    return HTMLResponse(paused_html(next), headers={"Cache-Control": "no-store"})


def install(minutes: float | None = None, keep_seconds: float = KEEP_SECONDS) -> bool:
    """Turn the safeguard on when ``minutes`` (default ``IDLE_MINUTES``) is
    above 0. ``keep_seconds``: how long the server keeps a page without a
    connection. Call it before ``ui.run``; calling it again changes nothing.
    Returns whether it is on."""
    if minutes is None:
        minutes = minutes_from_env()
    if minutes <= 0:
        return False
    if not any(getattr(route, "path", None) == PAUSED_PATH for route in app.routes):
        app.add_api_route(PAUSED_PATH, _paused, methods=["GET"], include_in_schema=False)
    code = script(minutes, keep_seconds)
    if code not in Client.shared_head_html:
        ui.add_head_html(code, shared=True)
    return True
