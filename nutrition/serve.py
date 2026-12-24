"""Entry point for the online version: the container runs ``python -m nutrition.serve``.

It is the same app as ``python -m nutrition.main``, plus the idle-tab
safeguard (``IDLE_MINUTES``, see ``nutrition/core/idle.py``). Locally, keep
using ``run.bat``.
"""
from __future__ import annotations

from nutrition.core import idle


def main() -> None:
    from nutrition import main as app  # opens the database and registers the pages

    idle.install(keep_seconds=app.RECONNECT_SECONDS)
    app.main()


if __name__ in {"__main__", "__mp_main__"}:
    main()
