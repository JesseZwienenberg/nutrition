"""Nutrition app entry point.

Run:  python -m nutrition.main   (then open http://localhost:8080)
"""
from __future__ import annotations

import functools
import os

from fastapi import HTTPException, Response
from nicegui import app, ui

from nutrition.core import asyncio_quiet, config, theme

from nutrition.db import NutritionDB
from nutrition.pages import (alcohol, compare, diary, food_detail, goals,
                             home, insights, leaderboards, library,
                             patterns, plan, today)
from nutrition.pages import settings as settings_page
from nutrition import planner, settings, trends

PORT = int(os.environ.get("NUTRITION_PORT", 8080))
# How long the server keeps a page alive after its connection drops. NiceGUI's
# default is 3 seconds: switch to another app for longer than that (the camera,
# a message, the kitchen scale) and the page reloads, losing a half-filled add
# sheet. The page only costs a little memory while it waits.
RECONNECT_SECONDS = float(os.environ.get("NUTRITION_RECONNECT_SECONDS", 120))

db = NutritionDB()

# Serve food photos at /food-images/<name>.
if db.photos.name == "local":
    app.add_static_files("/food-images", str(config.IMAGES_DIR))
else:
    @app.get("/food-images/{name}")
    def food_image(name: str) -> Response:
        found = db.photos.read(name)
        if not found:
            raise HTTPException(status_code=404)
        data, content_type = found
        # A photo never changes under the same name, so browsers may keep it.
        return Response(content=data, media_type=content_type,
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


def page(path: str):
    """``ui.page`` whose database queries share one connection and transaction.

    Online every query is a round trip to the database; on a fresh connection
    it is four (check the connection, BEGIN, the query, COMMIT). A page asks a
    few dozen questions, so this makes it several times faster there. Locally
    it changes nothing you can notice."""
    def decorate(func):
        @functools.wraps(func)
        def build(*args, **kwargs):
            with db.db.transaction():
                # the choices from the Settings page (remembered for a few
                # seconds, so this is rarely a query)
                planner.set_formula(settings.get(db, "grade_formula"))
                return func(*args, **kwargs)
        return ui.page(path)(build)
    return decorate


@page("/")
def page_home():
    theme.apply_theme()
    home.render(db)


@page("/today")
def page_today():
    theme.apply_theme()
    today.render(db)


@page("/today/{day}")
def page_today_day(day: str):
    theme.apply_theme()
    today.render(db, day)


@page("/today/{day}/insights")
def page_today_insights(day: str):
    theme.apply_theme()
    insights.render(db, day)


@page("/today/{day}/insights/planned")
def page_today_insights_planned(day: str):
    theme.apply_theme()
    insights.render(db, day, planned=True)


@page("/library")
def page_library():
    theme.apply_theme()
    library.render(db)


@page("/food/{food_id}")
def page_food_detail(food_id: int):
    theme.apply_theme()
    food_detail.render(db, food_id)


@page("/trends")
def page_trends():
    theme.apply_theme()
    trends.render(db)


@page("/goals")
def page_goals():
    theme.apply_theme()
    goals.render(db)


@page("/leaderboards")
def page_leaderboards():
    theme.apply_theme()
    leaderboards.render(db)


@page("/compare")
def page_compare():
    theme.apply_theme()
    compare.render(db)


@page("/patterns")
def page_patterns():
    theme.apply_theme()
    patterns.render(db)


@page("/plan")
def page_plan():
    theme.apply_theme()
    plan.render(db)


@page("/plan/{day}")
def page_plan_day(day: str):
    theme.apply_theme()
    plan.render(db, day=day)


@page("/plan/{day}/planned")
def page_plan_day_planned(day: str):
    theme.apply_theme()
    plan.render(db, day=day, include_planned=True)


@page("/diary")
def page_diary():
    theme.apply_theme()
    diary.render(db)


@page("/alcohol")
def page_alcohol():
    theme.apply_theme()
    alcohol.render(db)


@page("/settings")
def page_settings():
    theme.apply_theme()
    settings_page.render(db)


def main() -> None:
    asyncio_quiet.install()
    ui.run(port=PORT, title="Nutrition", reload=False, show=False, favicon="🥗",
           reconnect_timeout=RECONNECT_SECONDS)


if __name__ in {"__main__", "__mp_main__"}:
    main()
