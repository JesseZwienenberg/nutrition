"""Nutrition app entry point.

Run:  python -m nutrition.main   (then open http://localhost:8080)
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from fastapi import Body, HTTPException, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.background import BackgroundTask
from nicegui import app, ui

from nutrition.core import asyncio_quiet, config, theme, timing

from nutrition.db import NutritionDB, today_iso
from nutrition.pages import (alcohol, compare, diary, food_detail, goals,
                             home, insights, leaderboards, library,
                             patterns, plan, today)
from nutrition.pages import ask as ask_page
from nutrition.pages import experiments as experiments_page
from nutrition.pages import settings as settings_page
from nutrition.pages import week as week_page
from nutrition.pages import weight as weight_page
from nutrition.pages import activities as activities_page
from nutrition.pages import sport as sport_page
from nutrition.pages import body as body_page
from nutrition.pages import sleep as sleep_page
from nutrition.pages import health as health_page
from nutrition.pages import month as month_page
from nutrition import backup, clock, planner, quick, settings, trends
from nutrition import ui as app_ui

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
    "name": theme.APP_NAME, "short_name": theme.APP_NAME,
    "description": "Food, goals and how your days add up",
    # It opens on the quick page, which the phone keeps, so food can be logged
    # while the server starts (30 December; Home before that). The id stays the
    # first address it ever opened on: that was its id without one being named,
    # and a phone takes a manifest with another id for another app, not for an
    # update of this one.
    "id": "/today", "start_url": "/quick/", "scope": "/", "display": "standalone",
    # the startup screen of the installed app: the dark page background, as
    # that is the theme it is mostly used in (a white flash was too bright,
    # 20 December). The page itself sets the colour of the status bar per
    # theme (see theme.apply_theme).
    "background_color": theme.DARK["back-1"], "theme_color": theme.DARK["back-1"],
    "icons": [
        {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"},
        {"src": "/static/icon-maskable-512.png", "sizes": "512x512",
         "type": "image/png", "purpose": "maskable"},
    ],
    # Log food: the quick page, which opens at once, offline too (see below)
    # ... and the chat, opened at once on today (pages/ask.py reads ?ask=)
    "shortcuts": [{"name": "Log food", "url": "/quick/"},
                  {"name": "Tell the chat", "url": "/today?ask=1"},
                  {"name": "Photo of my food", "url": "/today?ask=photo"},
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
    name = f"healthbar-backup-{today_iso()}.db"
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


# The quick-log page: a static page (nutrition/static/quick/) that the phone
# keeps with a service worker, so it opens at once, even offline or while
# the server is still starting. It gets its data from the JSON routes below.
QUICK_DIR = STATIC_DIR / "quick"
QUICK_FILES = ("index.html", "quick.css", "quick-core.js", "quick-outbox.js", "quick.js", "sw.js",
               "geist.woff2", "geist-mono.woff2")


@functools.cache
def quick_version() -> str:
    """A short hash of the page's files and palettes. It is in the names of
    the files the page loads and in the service worker, so a new version of
    the page reaches the phone the next time it is opened online."""
    digest = hashlib.sha256()
    for name in QUICK_FILES:
        digest.update((QUICK_DIR / name).read_bytes())
    digest.update(json.dumps([theme.LIGHT, theme.DARK], sort_keys=True).encode())
    return digest.hexdigest()[:12]


def _quick_palettes() -> str:
    """Both palettes as CSS variables: light, dark, or the device's choice
    (the page sets data-theme from the Appearance setting)."""
    def block(palette: dict) -> str:
        return "".join(f"--ph-{k}:{v};" for k, v in palette.items())
    return (f":root{{{block(theme.LIGHT)}}}"
            f"@media (prefers-color-scheme: dark){{:root[data-theme=auto]{{{block(theme.DARK)}}}}}"
            f":root[data-theme=dark]{{{block(theme.DARK)}}}")


@app.get("/quick", include_in_schema=False)
def quick_redirect() -> RedirectResponse:
    return RedirectResponse("/quick/")


@app.get("/quick/", include_in_schema=False)
def quick_page() -> HTMLResponse:
    html = ((QUICK_DIR / "index.html").read_text(encoding="utf-8")
            .replace("{{VERSION}}", quick_version())
            .replace("{{PALETTES}}", _quick_palettes())
            .replace("{{LIGHT_BACK}}", theme.LIGHT["back-1"])
            .replace("{{DARK_BACK}}", theme.DARK["back-1"]))
    # the service worker keeps its own copy; the browser need not
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/quick/sw.js", include_in_schema=False)
def quick_worker() -> Response:
    js = (QUICK_DIR / "sw.js").read_text(encoding="utf-8").replace(
        "{{VERSION}}", quick_version())
    return Response(js, media_type="text/javascript",
                    headers={"Cache-Control": "no-cache"})


def _quick_json(data: dict) -> JSONResponse:
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@app.get("/api/quick/foods", include_in_schema=False)
def quick_foods() -> JSONResponse:
    """The foods to offer on the quick page (see quick.foods_payload)."""
    with db.db.transaction():
        return _quick_json(quick.foods_payload(db))


@app.get("/api/quick/today", include_in_schema=False)
def quick_today(day: str = "") -> JSONResponse:
    """What was eaten on ``day`` (the phone's today; see quick.today_payload)."""
    with db.db.transaction():
        return _quick_json(quick.today_payload(db, day))


@app.post("/api/quick/entries", include_in_schema=False)
def quick_entries(body: dict = Body(...)) -> JSONResponse:
    """What the quick page queued: ``{"entries": [...], "day": its today}``
    (see quick.save_entries). Each add is logged once, however often sent."""
    return _quick_json(quick.save_entries(db, body.get("entries"), body.get("day")))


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
                ui.add_head_html(quick.KEEP_SCRIPT)   # the plan, for the quick page
                timing.set_enabled(chosen["timing_logs"] == "on")
                with timing.timed(f"page {path} built on the server"):
                    result = func(*args, **kwargs)
                    ask_page.install(db)   # the assistant's button, on every page
                    app_ui.keep_web_photos(db)   # photos still on the web: keep a copy
                    app_ui.popup_scripts()   # a pop-up's script: with the page, not at the tap
                    app_ui.ask_about_workout(db)   # a new workout: how did it go?
                    app_ui.garmin_in_background(db)   # the watch: at most once an hour
                    app_ui.backup_in_background(db)   # a copy of everything, once a week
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


@page("/health")
def page_health():
    health_page.render(db)


@page("/body")
def page_body():
    body_page.render(db)


@page("/activities")
def page_activities():
    activities_page.render(db)


@page("/activities/{sport}")
def page_sport(sport: str):
    sport_page.render(db, sport)


@page("/sleep")
def page_sleep():
    sleep_page.render(db)


@page("/month")
def page_month():
    month_page.render(db)


@page("/settings")
def page_settings():
    settings_page.render(db)


@page("/settings/{topic}")
def page_settings_topic(topic: str):
    settings_page.render(db, topic)


def main() -> None:
    asyncio_quiet.install()
    app.on_startup(timing.start_watchdog)
    ui.run(port=PORT, title=theme.APP_NAME, reload=False, show=False, favicon=STATIC_DIR / "favicon.png",
           reconnect_timeout=RECONNECT_SECONDS)


if __name__ in {"__main__", "__mp_main__"}:
    main()
