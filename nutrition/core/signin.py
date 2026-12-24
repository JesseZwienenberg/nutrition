"""One more try when Google's sign-in trips. Online only.

Online, Google's sign-in (IAP) sits in front of the app and renews itself now
and then: a page load goes past Google and comes back at
``/_gcp_gatekeeper/authenticate``. Sometimes that ends in "There was a problem
with your request ... Error code 11" while opening the app again just works
(24 December 2026). The request never reaches the app, so the server cannot
help; a small service worker on the phone (``static/signin-sw.js``) can. Its
scope is that one address, so no page of the app goes through it.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Response
from nicegui import Client, app, ui

WORKER_PATH = "/signin-sw.js"
SCOPE = "/_gcp_gatekeeper/"
WORKER_FILE = Path(__file__).parents[1] / "static" / "signin-sw.js"

# Once per opened app: registering also asks the server for a newer version.
SCRIPT = f"""<script>
window.addEventListener('load', function () {{
  try {{
    if (!('serviceWorker' in navigator) || sessionStorage.getItem('ph-signin')) return;
    navigator.serviceWorker.register('{WORKER_PATH}', {{scope: '{SCOPE}'}}).then(function () {{
      sessionStorage.setItem('ph-signin', '1');
    }}).catch(function () {{ /* without it the error shows, as before */ }});
  }} catch (e) {{ /* no storage: the same */ }}
}});
</script>"""


def _worker() -> Response:
    return Response(WORKER_FILE.read_text(encoding="utf-8"), media_type="text/javascript",
                    headers={"Cache-Control": "no-cache"})


def install() -> None:
    """Serve the worker and have every page register it. Call it before
    ``ui.run``; calling it again changes nothing."""
    if not any(getattr(route, "path", None) == WORKER_PATH for route in app.routes):
        app.add_api_route(WORKER_PATH, _worker, methods=["GET"], include_in_schema=False)
    if SCRIPT not in Client.shared_head_html:
        ui.add_head_html(SCRIPT, shared=True)
