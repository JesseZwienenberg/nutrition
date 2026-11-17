"""Nutrition app entry point.

Run:  python -m nutrition.main   (then open http://localhost:8080)
"""
from __future__ import annotations

import os

from fastapi import HTTPException, Response
from nicegui import app, ui

from nutrition.core import asyncio_quiet, config, theme

from nutrition.db import NutritionDB
from nutrition.pages import (alcohol, compare, diary, food_detail, goals,
                             home, insights, leaderboards, library,
                             patterns, plan, today)
from nutrition import trends

PORT = int(os.environ.get("NUTRITION_PORT", 8080))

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


@ui.page("/")
def page_home():
    theme.apply_theme()
    home.render(db)


@ui.page("/today")
def page_today():
    theme.apply_theme()
    today.render(db)


@ui.page("/today/{day}")
def page_today_day(day: str):
    theme.apply_theme()
    today.render(db, day)


@ui.page("/today/{day}/insights")
def page_today_insights(day: str):
    theme.apply_theme()
    insights.render(db, day)


@ui.page("/today/{day}/insights/planned")
def page_today_insights_planned(day: str):
    theme.apply_theme()
    insights.render(db, day, planned=True)


@ui.page("/library")
def page_library():
    theme.apply_theme()
    library.render(db)


@ui.page("/food/{food_id}")
def page_food_detail(food_id: int):
    theme.apply_theme()
    food_detail.render(db, food_id)


@ui.page("/trends")
def page_trends():
    theme.apply_theme()
    trends.render(db)


@ui.page("/goals")
def page_goals():
    theme.apply_theme()
    goals.render(db)


@ui.page("/leaderboards")
def page_leaderboards():
    theme.apply_theme()
    leaderboards.render(db)


@ui.page("/compare")
def page_compare():
    theme.apply_theme()
    compare.render(db)


@ui.page("/patterns")
def page_patterns():
    theme.apply_theme()
    patterns.render(db)


@ui.page("/plan")
def page_plan():
    theme.apply_theme()
    plan.render(db)


@ui.page("/plan/{day}")
def page_plan_day(day: str):
    theme.apply_theme()
    plan.render(db, day=day)


@ui.page("/plan/{day}/planned")
def page_plan_day_planned(day: str):
    theme.apply_theme()
    plan.render(db, day=day, include_planned=True)


@ui.page("/diary")
def page_diary():
    theme.apply_theme()
    diary.render(db)


@ui.page("/alcohol")
def page_alcohol():
    theme.apply_theme()
    alcohol.render(db)


def main() -> None:
    asyncio_quiet.install()
    ui.run(port=PORT, title="Nutrition", reload=False, show=False, favicon="🥗")


if __name__ in {"__main__", "__mp_main__"}:
    main()
