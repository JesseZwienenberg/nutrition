"""Nutrition app entry point.

Run:  python -m nutrition.main   (then open http://localhost:8080)
"""
from __future__ import annotations

import functools
import os
import shutil
import tempfile
from pathlib import Path

from fastapi import HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from nicegui import app, ui

from nutrition.core import asyncio_quiet, config, theme

from nutrition.db import NutritionDB, today_iso
from nutrition.pages import (alcohol, compare, diary, food_detail, goals,
                             home, insights, leaderboards, library,
                             patterns, plan, today)
from nutrition.pages import ask as ask_page
from nutrition.pages import experiments as experiments_page
from nutrition.pages import settings as settings_page
from nutrition.pages import week as week_page
from nutrition.pages import weight as weight_page
from nutrition import backup, clock, planner, settings, trends

PORT = int(os.environ.get("NUTRITION_PORT", 8080))
# How long the server keeps a page alive after its connection drops. NiceGUI's
# default is 3 seconds: switch to another app for longer than that (the camera,
# a message, the kitchen scale) and the page reloads, losing a half-filled add
# sheet. The page only costs a little memory while it waits.
RECONNECT_SECONDS = float(os.environ.get("NUTRITION_RECONNECT_SECONDS", 120))

db = NutritionDB()

# Icons and the web app manifest: with these the phone offers "Add to home
# screen" and then opens the app in its own window, without browser bars.
STATIC_DIR = Path(__file__).parent / "static"
app.add_static_files("/static", str(STATIC_DIR), max_cache_age=86400)
MANIFEST = {
    "name": "Nutrition", "short_name": "Nutrition",
    "description": "Food log, goals and trends",
    "start_url": "/today", "scope": "/", "display": "standalone",
    # the light page background; the page itself sets the colour of the
    # status bar per theme (see theme.apply_theme)
    "background_color": theme.LIGHT["back-1"], "theme_color": theme.LIGHT["back-1"],
    "icons": [
        {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"},
        {"src": "/static/icon-maskable-512.png", "sizes": "512x512",
         "type": "image/png", "purpose": "maskable"},
    ],
    "shortcuts": [{"name": "Log food", "url": "/today"},
                  {"name": "Weigh in", "url": "/weight"}],
}


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest() -> JSONResponse:
    return JSONResponse(MANIFEST, media_type="application/manifest+json")


@app.get("/backup/download", include_in_schema=False)
def backup_download() -> FileResponse:
    """Everything (all tables, all photos) as one SQLite file. Built in a
    temporary folder that is removed once the file has been sent. Online this
    sits behind the same sign-in as every page."""
    folder = Path(tempfile.mkdtemp(prefix="nutrition-backup-"))
    name = f"nutrition-backup-{today_iso()}.db"
    try:
        backup.export_file(db.db, folder / name)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    settings.set_text(db, "last_backup", today_iso())
    return FileResponse(folder / name, filename=name,
                        media_type="application/octet-stream",
                        background=BackgroundTask(shutil.rmtree, folder,
                                                  ignore_errors=True))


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

    A page asks a few dozen questions; inside one transaction they all see
    the same state of the data, and the whole page costs its queries plus a
    BEGIN and a COMMIT. (A query outside a transaction is one round trip by
    itself, see ``core/db.Database._connection``.)"""
    def decorate(func):
        @functools.wraps(func)
        def build(*args, **kwargs):
            with db.db.transaction():
                # the choices from the Settings page (remembered for a few
                # seconds, so this is rarely a query)
                chosen = settings.get_all(db)
                planner.set_formula(chosen["grade_formula"])
                clock.set_day_end(chosen["day_end"])
                theme.apply_theme(chosen["theme"])
                result = func(*args, **kwargs)
                ask_page.install(db)       # the assistant's button, on every page
                return result
        return ui.page(path)(build)
    return decorate


@page("/")
def page_home():
    home.render(db)


@page("/today")
def page_today():
    today.render(db)


@page("/today/{day}")
def page_today_day(day: str):
    today.render(db, day)


@page("/today/{day}/insights")
def page_today_insights(day: str):
    insights.render(db, day)


@page("/today/{day}/insights/planned")
def page_today_insights_planned(day: str):
    insights.render(db, day, planned=True)


@page("/library")
def page_library():
    library.render(db)


@page("/food/{food_id}")
def page_food_detail(food_id: int):
    food_detail.render(db, food_id)


@page("/trends")
def page_trends():
    trends.render(db)


@page("/goals")
def page_goals():
    goals.render(db)


@page("/leaderboards")
def page_leaderboards():
    leaderboards.render(db)


@page("/compare")
def page_compare():
    compare.render(db)


@page("/patterns")
def page_patterns():
    patterns.render(db)


@page("/plan")
def page_plan():
    plan.render(db)


@page("/plan/{day}")
def page_plan_day(day: str):
    plan.render(db, day=day)


@page("/plan/{day}/planned")
def page_plan_day_planned(day: str):
    plan.render(db, day=day, include_planned=True)


@page("/diary")
def page_diary():
    diary.render(db)


@page("/alcohol")
def page_alcohol():
    alcohol.render(db)


@page("/experiments")
def page_experiments():
    experiments_page.render(db)


@page("/week")
def page_week():
    week_page.render(db)


@page("/week/{monday}")
def page_week_of(monday: str):
    week_page.render(db, monday)


@page("/weight")
def page_weight():
    weight_page.render(db)


@page("/settings")
def page_settings():
    settings_page.render(db)


def main() -> None:
    asyncio_quiet.install()
    ui.run(port=PORT, title="Nutrition", reload=False, show=False, favicon=STATIC_DIR / "favicon.png",
           reconnect_timeout=RECONNECT_SECONDS)


if __name__ in {"__main__", "__mp_main__"}:
    main()
