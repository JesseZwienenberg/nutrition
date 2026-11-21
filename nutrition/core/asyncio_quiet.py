"""Silence two harmless log messages about a browser that left early.

1. Windows asyncio (below).
2. Starlette's "RuntimeError: No response returned." with a long traceback
   under "Exception in ASGI application". NiceGUI's middlewares raise it when
   the browser drops a request before the answer was sent: a reload, tapping
   through pages quickly, or the one reload the theme does on a first visit
   in dark mode (theme._SCHEME_SCRIPT). Nobody is waiting for that answer.
   Every other error is logged as before.

The Windows one:

On Windows, asyncio's Proactor loop logs "ConnectionResetError: [WinError 10054]"
from ``_call_connection_lost`` when a browser drops a connection abruptly (tab
closed, reload, websocket reconnect). The connection is already gone, so nothing
is lost. This is a long-standing CPython quirk; we drop just that one exception.
"""
from __future__ import annotations

import asyncio
import logging

from nicegui import app


def _handler(loop: asyncio.AbstractEventLoop, context: dict) -> None:
    if isinstance(context.get("exception"), ConnectionResetError):
        return
    loop.default_exception_handler(context)


class _ClientLeft(logging.Filter):
    """Drop uvicorn's error record for a request whose client disconnected."""

    def filter(self, record: logging.LogRecord) -> bool:
        error = record.exc_info[1] if record.exc_info else None
        return not (isinstance(error, RuntimeError)
                    and str(error) == "No response returned.")


_client_left = _ClientLeft()


def install() -> None:
    """Register the quiet exception handler on the app's event loop at startup."""
    app.on_startup(lambda: asyncio.get_running_loop().set_exception_handler(_handler))
    log = logging.getLogger("uvicorn.error")
    if _client_left not in log.filters:
        log.addFilter(_client_left)
