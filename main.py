"""Nutrition app entry point.

Run standalone:      python -m apps.nutrition.main
Or via the hub:      launched by run_all.py and opened from the dashboard.
"""
from __future__ import annotations

from nicegui import app, ui

from core import theme
from core.registry import get_app

from apps.nutrition.db import NutritionDB
from apps.nutrition.pages import goals, library, today, trends

APP = get_app("nutrition")
PORT = APP.port if APP else 8080

# One database instance for the app process.
db = NutritionDB()


@ui.page("/")
def page_today():
    theme.apply_theme()
    today.render(db)


@ui.page("/library")
def page_library():
    theme.apply_theme()
    library.render(db)


@ui.page("/trends")
def page_trends():
    theme.apply_theme()
    trends.render(db)


@ui.page("/goals")
def page_goals():
    theme.apply_theme()
    goals.render(db)


def main() -> None:
    ui.run(port=PORT, title="Nutrition · Personal Hub", reload=False,
           show=False, favicon="🥗")


# `python -m apps.nutrition.main` sets __name__ to "__main__"; the guard keeps
# plain imports (e.g. tests) from starting a server.
if __name__ in {"__main__", "__mp_main__"}:
    main()
