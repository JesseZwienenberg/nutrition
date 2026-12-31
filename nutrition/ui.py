"""Reusable UI pieces for the nutrition app (mobile, image-forward)."""
from __future__ import annotations

import asyncio
import base64
import calendar as _calendar
import json
import mimetypes
from datetime import date, timedelta

import requests
from nicegui import background_tasks, context, run, ui

from nutrition import storage
from nutrition.core import theme

from . import activities, clock, db as _db, foodsearch, mealchoice
from .portions import grams_of, portions_of, times
from .db import display_name, local_image_filename, variation_label
from .nutrients import BY_KEY, CURRENCY

_PLACEHOLDER_COLORS = ["#1f6f5c", "#e08a3c", "#2d7dd2", "#7768ae", "#c9603f",
                       "#4c9f70", "#5a7d7c", "#d64550"]


def fmt(value: float, unit: str) -> str:
    if unit == "kcal":
        return f"{value:,.0f}"
    if value >= 100:
        return f"{value:,.0f}"
    return f"{value:.1f}".rstrip("0").rstrip(".")


def fmt_price(value: float) -> str:
    return f"{CURRENCY}{value:,.2f}"


def chart_day_label(iso_day: str) -> str:
    """An ISO ``YYYY-MM-DD`` day as a compact ``DD-MM`` axis label — day
    first, matching how every other date reads throughout the app (e.g.
    "08 Oct")."""
    return f"{iso_day[8:10]}-{iso_day[5:7]}"


def jitter(key: str) -> float:
    """A small, stable-per-key offset in [-0.8, 0.8] — spreads dots in a
    one-row scatter plot vertically so overlapping days are still visible,
    without a jitter that reshuffles itself on every redraw."""
    return ((hash(key) % 1000) / 1000.0 - 0.5) * 1.6


def image_src(image_path: str | None) -> str:
    if not image_path:
        return ""
    if image_path.startswith("http"):
        return image_path
    return f"/food-images/{image_path}"


# --- web photos: the app keeps its own copy ------------------------------------
# A food's photo that is still a web address is one whose download failed when
# it was saved (foods.image_path keeps the URL then). A store's site often
# refuses the server while the phone shows its photo fine; the browser can then
# fetch it itself, when that site lets other pages read its pictures (CORS).
# The food form does that as soon as it shows such a photo (library), every
# page does it in the background for saved foods (keep_web_photos), and the
# crop dialog when it needs the picture (photo_crop).
BROWSER_SECONDS = 20       # the browser's own fetch of a web photo
_SEND_AS_IS = 600_000      # bytes: a photo this small comes back as it is
_SEND_LIMIT = 900_000      # characters: the socket refuses a message over 1 MB
_SEND_SIDES = (1600, 1200, 800)   # px: a larger photo comes back this small, as a JPEG

# Runs in the browser (as the body of an async function); answers a data: URL or null.
_FROM_BROWSER_JS = """
try {
  // no-store: the copy cached for the <img> may lack the header that lets a page read it
  const r = await fetch(%(url)s, {mode: 'cors', cache: 'no-store'});
  if (!r.ok) return null;
  const blob = await r.blob();
  if (blob.size <= %(as_is)d) {
    return await new Promise((done) => {
      const reader = new FileReader();
      reader.onload = () => done(reader.result);
      reader.onerror = () => done(null);
      reader.readAsDataURL(blob);
    });
  }
  const src = URL.createObjectURL(blob);
  try {
    const img = new Image();
    img.src = src;
    await img.decode();
    for (const side of %(sides)s) {
      const scale = Math.min(1, side / Math.max(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
      const pen = canvas.getContext('2d');
      pen.fillStyle = '#fff';            // a JPEG has no transparency
      pen.fillRect(0, 0, canvas.width, canvas.height);
      pen.drawImage(img, 0, 0, canvas.width, canvas.height);
      const small = canvas.toDataURL('image/jpeg', 0.88);
      if (small.length <= %(limit)d) return small;
    }
    return null;
  } finally {
    URL.revokeObjectURL(src);
  }
} catch (e) {
  return null;
}
"""


async def photo_from_browser(url: str, client=None) -> bytes | None:
    """The web photo at ``url`` as the browser gets it (``client``'s, else the
    current page's), for a website that refuses the server while the phone
    shows its photo fine; None when the browser can't have it either (the
    website doesn't allow other pages to read it, or it took too long). A
    photo too large for the connection to the browser (at most 1 MB a
    message) comes back smaller, as a JPEG."""
    code = _FROM_BROWSER_JS % {"url": json.dumps(url), "as_is": _SEND_AS_IS,
                               "sides": json.dumps(list(_SEND_SIDES)),
                               "limit": _SEND_LIMIT}
    run_js = client.run_javascript if client is not None else ui.run_javascript
    try:
        answer = await run_js(code, timeout=BROWSER_SECONDS)
    except TimeoutError:
        return None
    if not isinstance(answer, str) or not answer.startswith("data:") or "," not in answer:
        return None
    try:
        return base64.b64decode(answer.split(",", 1)[1], validate=True) or None
    except ValueError:
        return None


WEB_PHOTOS_AT_ONCE = 25    # fetched for one page at most; the next page goes on
# on: the browser fetches web photos by itself (off in tests, see conftest);
# done: db.web_photos_kept when every web photo was last tried; failed: what
# the browser couldn't have since the app started (tried again after a restart).
_web_photos = {"on": True, "done": None, "running": False, "failed": set()}


def browser_copies() -> bool:
    """Whether the browser fetches web photos by itself (see above)."""
    return _web_photos["on"]


def _web_photos_due() -> bool:
    from nutrition import db as db_module
    return (_web_photos["on"] and not _web_photos["running"]
            and _web_photos["done"] != db_module.web_photos_kept)


def keep_web_photos(db) -> None:
    """Have this page's browser fetch the food photos that are still web
    addresses, in the background, so the app keeps its own copy of each (the
    same picture). Once after the app starts, and again after a save kept a
    web address (``db.web_photos_kept``); never while the page is built."""
    if _web_photos_due():
        background_tasks.create(_keep_web_photos(db, context.client), name="web photos")


async def _keep_web_photos(db, client) -> None:
    from nutrition import db as db_module

    try:
        await asyncio.wait_for(client.connected(), 30)
    except Exception:  # noqa: BLE001 - no browser came (a prefetch, a check by a script)
        return
    # The first page whose browser is there does it; a page that never
    # connects must not hold it up for the others.
    if client.is_deleted or not _web_photos_due():
        return
    kept = db_module.web_photos_kept
    _web_photos["running"] = True
    try:
        urls = [u for u in await run.io_bound(db.web_photos)
                if u not in _web_photos["failed"]]
        for url in urls[:WEB_PHOTOS_AT_ONCE]:
            data = await photo_from_browser(url, client)
            if client.is_deleted or not client.has_socket_connection:
                return                  # the page was left: the next page goes on
            ext = storage.photo_extension(data)
            if not ext:
                _web_photos["failed"].add(url)
                continue
            name = await run.io_bound(storage.photos.save, data, ext)
            await run.io_bound(db.keep_web_photo, url, name)
        if len(urls) <= WEB_PHOTOS_AT_ONCE:
            _web_photos["done"] = kept
    except Exception as exc:  # noqa: BLE001 - a photo is a nicety
        print(f"[nutrition] web photos not kept: {exc!r}")
    finally:
        _web_photos["running"] = False


def garmin_in_background(db) -> None:
    """Fetch what the watch recorded since the last time, in a task of its own
    (at most once an hour, see garmin_sync): the page never waits for it and
    shows what was stored before. Called for every page; costs no query. When
    the sync brought a workout to ask about, the question comes on this page
    (``ask_about_workout``) if it is still open. A page that shows the last
    sync (Settings) hangs its redraw on the client as ``ph_garmin_synced``."""
    from nutrition import garmin_sync
    if not garmin_sync.may_be_due():
        return
    client = context.client

    async def fetch() -> None:
        result = await run.io_bound(garmin_sync.sync, db)
        if result not in ("ok", "failed") or not client.has_socket_connection:
            return
        try:
            with client.content:
                if synced := getattr(client, "ph_garmin_synced", None):
                    synced()
                if result == "ok":
                    ask_about_workout(db)
        except Exception as problem:  # noqa: BLE001 - a page must never break a sync
            print(f"[nutrition] after the sync: {problem!r}")

    background_tasks.create(fetch(), name="garmin sync")


BACKUP_AFTER_SECONDS = 90      # the page he opened first gets the server to itself


def backup_in_background(db) -> None:
    """The weekly backup (autobackup.py), in a task of its own and only once
    the page has long been there: copying everything keeps the server's one
    CPU busy for a while. Called for every page; costs no query."""
    from nutrition import autobackup
    if not autobackup.may_be_due():
        return

    async def copy() -> None:
        await asyncio.sleep(BACKUP_AFTER_SECONDS)
        await run.io_bound(autobackup.run, db)

    background_tasks.create(copy(), name="automatic backup")


def compared_rows(rows: list, after_what: str, against_what: str, mark: str,
                  of: str = "night", notes: dict[str, list[str]] | None = None,
                  too_early: str = "") -> None:
    """The rows of a comparison of his own days or nights
    (``nightafter.Compared``): per measure its name, the average of the
    first group, and what the difference is in a sentence
    (``nightafter.verdict``). When no measure has enough on both sides yet,
    "Too early to tell" is said once above the rows and not under each.
    ``notes``: more lines under a measure, by its key (a slope).
    ``too_early``: that sentence in the page's own words, where "3 days on a
    training day" would read badly."""
    from nutrition import nightafter
    early = bool(rows) and not any(c.enough for c in rows)
    with ui.column().classes("w-full gap-0").mark(mark):
        if early:
            most = max(rows, key=lambda c: (c.after, c.against))
            ui.label(too_early or nightafter.verdict(
                most, after_what, against_what, of)).classes(
                "text-sm").style("padding:2px 0 8px")
        for c in rows:
            with ui.column().classes("w-full gap-0").style(
                    f"padding:9px 0;border-top:1px solid {theme.LINE}"):
                with ui.row().classes("items-baseline w-full no-wrap gap-3"):
                    ui.label(c.label).classes("text-sm font-medium").style(
                        "flex:1;min-width:0")
                    if c.mean_after is not None:
                        ui.label(nightafter.amount(c.key, c.mean_after)).classes(
                            "ph-num text-sm").style("white-space:nowrap")
                        if c.unit:
                            ui.label(c.unit).classes("ph-muted text-xs")
                if not early:
                    ui.label(nightafter.verdict(c, after_what, against_what, of)).classes(
                        "ph-muted text-xs")
                for line in (notes or {}).get(c.key, []):
                    if line:
                        ui.label(line).classes("ph-muted text-xs")


def _workout_when(start_local: str, today: date) -> str:
    """ "today 09:42", "yesterday 18:04", "Tue 18:04"."""
    try:
        day = date.fromisoformat(start_local[:10])
    except ValueError:
        return start_local[11:16]
    word = ("today" if day == today else "yesterday" if day == today - timedelta(days=1)
            else day.strftime("%a"))
    return f"{word} {start_local[11:16]}".strip()


def ask_about_workout(db) -> None:
    """The one question after a workout: "How strong did you feel?", five
    answers, one tap (``workoutrating``: which workouts, the words). Called
    for every page by the page wrapper; it asks the database only while
    ``garmin_sync.may_have_to_rate()`` (after a start, after a sync that
    stored workouts), one query (a second, for the types he switched off, when
    there is a workout without an answer), and never twice on one page. The answer is
    saved at the tap; heart rate and calories show only after it, so they do
    not colour the answer. Skip saves "asked, left empty"; closing it asks
    again in an hour."""
    from nutrition import garmin_sync, workoutrating
    if not garmin_sync.may_have_to_rate():
        return
    client = context.client
    if getattr(client, "ph_workout_asked", False):
        return
    now = clock.now()
    unrated = db.unrated_workouts(workoutrating.since_day(now))
    left = unrated and workoutrating.to_ask(unrated, now, garmin_sync.rating_choices(db))
    if not left:
        garmin_sync.nothing_to_rate()
        return
    client.ph_workout_asked = True
    state = {"open": True}        # the workout on screen still waits for an answer

    with ui.dialog(value=True) as dialog, ui.element("div").classes("ph-card").style(
            "width:92vw;max-width:380px;padding:20px"):
        body = ui.column().classes("w-full gap-0")

    def closed() -> None:
        if state["open"]:
            garmin_sync.rate_later()
        elif not left:
            garmin_sync.nothing_to_rate()
    dialog.on("hide", closed)

    def which(workout: dict) -> None:
        bits = [workout_name(workout), _workout_when(workout["start_local"], now.date()),
                workout_duration(workout.get("duration_s"))]
        ui.label(" · ".join(b for b in bits if b)).classes("ph-muted text-sm").mark(
            "rate-workout")

    def question(again: bool = False) -> None:
        workout = left[0]
        state["open"] = not again      # Change: an answer is saved already
        body.clear()
        with body:
            which(workout)
            ui.label(workoutrating.QUESTION).classes("ph-display text-xl").style(
                "margin-top:2px")
            ui.label(workoutrating.GUIDE).classes("ph-muted text-sm").style(
                "margin:4px 0 12px")
            for number, word in workoutrating.SCALE.items():
                with ui.button(on_click=lambda n=number: answer(n), color=None).props(
                        "flat no-caps align=left").classes("w-full").style(
                        f"min-height:44px;margin-top:6px;color:{theme.INK};"
                        f"border:1px solid {theme.LINE};border-radius:12px").mark(
                        f"rate-{number}"):
                    ui.label(str(number)).classes("ph-num").style(
                        f"width:22px;color:{theme.PRIMARY};font-weight:600")
                    ui.label(word)
            with ui.row().classes("w-full justify-between").style("margin-top:12px"):
                ui.button("Skip", on_click=lambda: answer(None)).props(
                    "flat no-caps color=grey-7").mark("rate-skip")
                ui.button("Later", on_click=dialog.close).props(
                    "flat no-caps color=grey-7").mark("rate-later")

    def answer(rating: int | None) -> None:
        workout = left[0]
        db.rate_workout(workout["activity_id"], rating)
        state["open"] = False
        if rating is None:
            following()
            return
        body.clear()
        with body:
            which(workout)
            ui.label(workoutrating.words(rating)).classes("ph-display text-xl").style(
                "margin-top:2px")
            numbers = [f'avg {workout["avg_hr"]:.0f} bpm' if workout.get("avg_hr") else "",
                       f'max {workout["max_hr"]:.0f} bpm' if workout.get("max_hr") else "",
                       f'{workout["kcal"]:.0f} kcal' if workout.get("kcal") else ""]
            with ui.row().classes("gap-x-4 gap-y-0").style("margin-top:8px"):
                for number in numbers:        # each whole on its line: "472 kcal"
                    if number:
                        ui.label(number).classes("ph-num text-sm").style(
                            "white-space:nowrap")
            with ui.row().classes("w-full justify-between").style("margin-top:16px"):
                ui.button("Change", on_click=lambda: question(again=True)).props(
                    "flat no-caps color=grey-7").mark("rate-change")
                ui.button("Next" if len(left) > 1 else "Done", on_click=following).props(
                    "unelevated no-caps").mark("rate-done")

    def following() -> None:
        left.pop(0)
        if left:
            question()
        else:
            body.clear()
            dialog.close()

    question()


def workout_name(workout: dict) -> str:
    """What a workout is called on the page: Garmin's type ("strength_training"
    -> "Strength training"; ``activities.sport_name``), else the name it was saved under."""
    key = activities.sport_name(workout.get("type_key") or "")
    if activities.sport_of(workout) == activities.REPCOUNTER:
        return activities.sport_name(activities.REPCOUNTER)
    return (key[:1].upper() + key[1:]) or workout.get("name") or "Workout"


def workout_duration(seconds: float | None) -> str:
    """ "42 min", "1 h 05"; "" when not known."""
    if seconds is None:
        return ""
    minutes = int(round(seconds / 60))
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d}"


def workout_line(workout: dict) -> str:
    """ "18:04 · 42 min · avg 148 bpm": only what is known."""
    bits = [(workout.get("start_local") or "")[11:16],
            workout_duration(workout.get("duration_s")),
            f'avg {workout["avg_hr"]:.0f} bpm' if workout.get("avg_hr") else ""]
    return " · ".join(b for b in bits if b)


def workout_reps(db, workout: dict) -> None:
    """The line with the reps of a RepCounter workout (Today, Activities): how
    many and the average pace; a tap shows the pace over the session, asked
    for then. Nothing for a workout without reps."""
    from nutrition import reps
    total, pace = workout.get("reps"), workout.get("rep_pace")
    if total is None and pace is None:
        if workout.get("name") == reps.ACTIVITY and not workout.get("reps_read"):
            ui.label("Reps not in yet: the next sync asks again").classes(
                "ph-muted text-xs").mark("reps-waiting")
        return
    text = " · ".join(b for b in (
        f"{total:,} reps" if total is not None else "",
        f"avg {pace:.0f}/min" if pace is not None else "") if b)

    def open_chart() -> None:
        got = db.workout_reps(workout["activity_id"])
        if not got:
            return
        with ui.dialog() as dialog, theme.card(pad=18, cls="w-full"):
            with ui.row().classes("items-center w-full no-wrap"):
                ui.label("Reps").classes("ph-display text-xl").style("flex:1")
                ui.button(icon="close", color=None, on_click=dialog.close).props(
                    "flat round dense")
            ui.label(workout_line(workout)).classes("ph-muted text-xs")
            with stat_grid():
                if got["total"] is not None:
                    stat("Total", f'{got["total"]:,}', "reps")
                if got["average"] is not None:
                    stat("Average pace", f'{got["average"]:.0f}', "a minute")
            if got["pace"]:
                pace_chart(got["pace"])
            ui.label("The average is over the time you were moving, without the rests."
                     + (f' Your watch says {got["watch_average"]}, because it adds '
                        "it up differently."
                        if got["watch_average"] and got["average"] is not None
                        and got["watch_average"] != round(got["average"]) else "")
                     ).classes("ph-muted text-xs")
        dialog.on("hide", dialog.delete)
        dialog.open()

    with ui.button(color=None, on_click=open_chart).props(
            'flat dense no-caps aria-label="Show the pace of the reps"').style(
            f"color:{theme.PRIMARY};padding:4px 6px 4px 0;align-self:flex-start").mark(
            f'reps-{workout["activity_id"]}'):
        with ui.row().classes("items-center no-wrap").style("gap:6px"):
            ui.icon("show_chart").style("font-size:18px")
            ui.label(text).classes("ph-num text-xs").style("white-space:nowrap")


def pace_chart(pace: list) -> None:
    """Reps a minute over a session, in minutes; 0 is a rest."""
    ui.echart({
        "tooltip": {"trigger": "axis",
                    ":formatter": "(p) => { const s = Math.round(p[0].value[0] * 60); "
                                  "return Math.floor(s / 60) + ':' + "
                                  "String(s % 60).padStart(2, '0') + '<br>' + "
                                  "(p[0].value[1] ? p[0].value[1] + ' a minute' : 'rest'); }"},
        "grid": {"left": 6, "right": 14, "top": 14, "bottom": 8, "containLabel": True},
        "xAxis": {"type": "value", "max": "dataMax",
                  "axisLabel": {"fontSize": 10, "color": theme.MUTED,
                                "formatter": "{value} min", "showMaxLabel": False},
                  "splitLine": {"show": False}},
        "yAxis": {"type": "value", "minInterval": 1,
                  "axisLabel": {"fontSize": 10, "color": theme.MUTED},
                  "splitLine": {"lineStyle": {"color": theme.LINE}}},
        "series": [{"type": "line", "step": "end", "showSymbol": False,
                    "data": [[round(at / 60, 3), value] for at, value in pace],
                    "lineStyle": {"color": theme.PRIMARY, "width": 2},
                    "itemStyle": {"color": theme.PRIMARY},
                    "areaStyle": {"color": theme.PRIMARY, "opacity": .12}}],
    }).classes("w-full").style("height:220px").mark("rep-chart")


def workout_remove_button(db, workout: dict, refresh) -> None:
    """The cross on a workout's row (Today, Body): takes it out of the app at
    once, with Undo for a while. ``refresh`` draws the page's list again."""
    name = workout_name(workout)

    def put(removed: bool) -> None:
        db.set_workout_removed(workout["activity_id"], removed)
        refresh()

    def remove() -> None:
        put(True)
        undo_bar(f"Removed {name}", lambda: put(False), seconds=12)

    ui.button(icon="close", color=None, on_click=remove).props(
        'flat round dense aria-label="Remove workout"').style(
        f"color:{theme.MUTED};margin-right:-8px").mark(
        f'remove-workout-{workout["activity_id"]}')


# --- pie-slice photos (used by any per-nutrient breakdown donut) -------------
_MAX_ICON_BYTES = 6_000_000  # a full-res phone photo is easily 2-5MB; don't skip those
_FETCH_TIMEOUT = 2.5
_ICON_UA = "PersonalHub-Nutrition/0.1 (personal project)"

# Imported products commonly carry a remote (store-hosted) photo URL rather
# than a local upload, so those need fetching too. Cache by URL — process
# lifetime is plenty since photos rarely change — so it only costs a real
# network round trip once per photo, not once per page view. Only successes
# are cached: a transient fetch failure shouldn't poison the icon forever.
_remote_icon_cache: dict[str, str] = {}

_MAGIC_BYTES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"BM", "image/bmp"),
)


def _sniff_mime(data: bytes) -> str | None:
    """The real image format, read from its magic bytes rather than guessed
    from a filename extension or a (possibly missing/generic) HTTP header —
    a wrong *declared* MIME type on a data: URI makes the browser silently
    refuse to decode otherwise-valid image bytes, unlike a plain <img src>
    fetch, which just sniffs the real format itself."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    for magic, mime in _MAGIC_BYTES:
        if data.startswith(magic):
            return mime
    return None


def _fetch_remote_icon(url: str) -> str | None:
    try:
        r = requests.get(url, timeout=_FETCH_TIMEOUT,
                         headers={"User-Agent": _ICON_UA})
        r.raise_for_status()
    except requests.RequestException as exc:
        print(f"[nutrition] couldn't fetch remote icon {url}: {exc}")
        return None
    if len(r.content) > _MAX_ICON_BYTES:
        print(f"[nutrition] remote icon {url} is {len(r.content)} bytes, "
              "skipping")
        return None
    mime = (_sniff_mime(r.content)
            or (r.headers.get("Content-Type", "").split(";")[0])
            or mimetypes.guess_type(url)[0] or "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(r.content).decode('ascii')}"


def icon_data_uri(image_path: str) -> str | None:
    """A base64 data: URI for a food photo (local upload or remote URL), or
    None if it can't be loaded.

    ECharts paints a rich-text label's background image at draw time; if the
    image isn't already loaded (a plain URL triggers an async fetch), it's
    skipped and never repainted once the fetch finishes. A data URI has no
    load gap.
    """
    if not image_path:
        return None
    if image_path.startswith(("http://", "https://")):
        local = local_image_filename(image_path)
        if local:
            image_path = local  # already ours — read it below, don't fetch it
        else:
            if image_path in _remote_icon_cache:
                return _remote_icon_cache[image_path]
            uri = _fetch_remote_icon(image_path)
            if uri:
                _remote_icon_cache[image_path] = uri
            return uri
    found = storage.photos.read(image_path)
    if not found or len(found[0]) > _MAX_ICON_BYTES:
        return None
    data = found[0]
    mime = (_sniff_mime(data) or mimetypes.guess_type(image_path)[0]
            or "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


# A slice gets a photo once it's this big; the photo then grows linearly with
# the slice's share, up to 1.6x its base size once the slice reaches
# _ICON_MAX_SHARE (kept modest so it still fits beside the pie on a phone).
_ICON_MIN_SHARE = 0.05
_ICON_MAX_SHARE = 0.10
_ICON_BASE_SIZE = 28


def pie_slice_label(value: float, grand_total: float, image_path: str) -> dict:
    """An ECharts pie-slice label: the percentage, always positioned outside
    with a leader line — plus a tiny product photo (scaled to the slice's
    share) above it when one loads. Nothing for slivers (still in the legend
    and tooltip). A slice whose photo fails to load (e.g. a remote store
    image blocked for a non-browser fetch, even though it displays fine as
    a plain <img> elsewhere in the app) falls back to its name instead of a
    bare, anonymous percentage — otherwise a large slice with no photo is
    indistinguishable from any other at a glance.

    The label has a width of its own (the photo's): without one ECharts
    squeezes a label that it finds too wide for the room beside the pie, and
    on a phone the photos of the slices to the left and right, the largest
    ones, shrank to nothing (27 December). ``pie_responsive`` leaves the room
    for the largest photo."""
    share = value / grand_total if grand_total else 0.0
    if share < _ICON_MIN_SHARE:
        return {"show": False}

    uri = icon_data_uri(image_path) if image_path else None
    if uri:
        t = min(max((share - _ICON_MIN_SHARE) /
                    (_ICON_MAX_SHARE - _ICON_MIN_SHARE), 0.0), 1.0)
        size = round(_ICON_BASE_SIZE * (1 + 0.6 * t))
        return {
            "show": True, "position": "outside", "formatter": "{img|}\n{pct|{d}%}",
            "fontSize": 11, "color": theme.MUTED, "align": "center",
            "width": size,
            "rich": {"img": {"height": size, "width": size,
                             "borderRadius": round(size * 0.24),
                             "backgroundColor": {"image": uri},
                             "align": "center"},
                     # the edge keeps it readable where it touches a slice
                     "pct": {"fontSize": 11, "color": theme.MUTED,
                             "textBorderColor": theme.SURFACE,
                             "textBorderWidth": 3, "align": "center"}},
        }
    return {"show": True, "position": "outside", "formatter": "{b}\n{d}%",
            "fontSize": 11, "color": theme.MUTED}


# --- per-nutrient "where it came from" breakdown pie ------------------------
# Validated categorical palette (see the dataviz skill) — fixed order, never
# cycled. A 7th+ contributor folds into "Other" (muted) rather than reusing
# or generating a new hue.
PIE_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
OTHER_PIE_COLOR = "#898781"
MAX_PIE_SLICES = 6


def nutrient_breakdown(rows: list[dict], nutrient_key: str,
                       group_variations: bool = False) -> list[dict]:
    """[{name, value, image_path}, ...] for ``rows`` (each a dict with
    food_id, name, image_path and a value for ``nutrient_key``), grouped by
    food and sorted descending, with everything past the top slots folded
    into "Other" (which carries no image). Labeled with ``variation_label``
    (falls back to plain ``name`` if a row has no ``group_name``, and is a
    no-op if a caller already composed the label itself).

    Grouped by (food_id, label) rather than just food_id, so a per-entry
    name override (see log_entry_nutrients / NutritionDB.set_entry_nutrients
    — e.g. logging different specific beers under one generic "Beer"
    product) gets its own slice instead of folding back into that product's
    total; entries sharing the same food with no override still merge as
    before, since they resolve to the same label.

    With ``group_variations``, a row belonging to a product (``group_id``
    set) is instead grouped by that product across all its variations —
    "Bier - Inedit (Wit)" and "Bier - Radler" both fold into one "Bier"
    slice — using ``display_name`` (the product name) as the label."""
    by_food: dict[tuple, dict] = {}
    for r in rows:
        val = r.get(nutrient_key) or 0
        if val <= 0:
            continue
        if group_variations and r.get("group_id"):
            key, label = ("group", r["group_id"]), display_name(r)
        else:
            label = variation_label(r)
            # An entry of a food's earlier version counts with the food.
            key = (r.get("base_id") or r["food_id"], label)
        entry = by_food.setdefault(key, {"name": label, "value": 0.0,
                                         # the food's, not his photo of one entry
                                         "image_path": r.get("food_photo",
                                                             r["image_path"])})
        entry["value"] += val
    items = sorted(by_food.values(), key=lambda x: x["value"], reverse=True)
    if len(items) <= MAX_PIE_SLICES:
        return items
    head, tail = items[:MAX_PIE_SLICES], items[MAX_PIE_SLICES:]
    head.append({"name": "Other", "value": sum(t["value"] for t in tail),
                 "image_path": ""})
    return head


# Narrower than this (a phone) the legend goes under the pie: beside it, it sits
# on top of the pie.
PIE_NARROW_PX = 560


def _by_width(narrow, wide) -> str:
    """A JavaScript expression, for a ``":key"`` chart option (NiceGUI evaluates
    those in the browser), that gives ``narrow`` in a phone-sized window and
    ``wide`` otherwise."""
    return (f"(window.innerWidth < {PIE_NARROW_PX} ? "
            f"{json.dumps(narrow)} : {json.dumps(wide)})")


def nutrient_menu(active_key: str, on_select, nutrients=None) -> None:
    """The nutrient picker beside a chart, drawn into the current container
    (give that container the class ``ph-nutlist``): a vertical list on a wide
    screen and a row of chips that wraps on a phone, where the list used to
    fill a whole screen before the chart appeared (see .ph-nutlist in
    core/theme.py). ``on_select(key)`` is called on a tap."""
    from .nutrients import DISPLAY_NUTRIENTS
    for n in (nutrients or DISPLAY_NUTRIENTS):
        active = n.key == active_key
        with ui.row().classes("items-center gap-2 w-full no-wrap ph-nutitem").style(
                "cursor:pointer;padding:7px 10px;border-radius:10px;"
                f"background:{theme.PRIMARY_SOFT if active else 'transparent'}"
                ).on("click", lambda k=n.key: on_select(k)):
            ui.element("div").style(
                f"width:8px;height:8px;border-radius:50%;"
                f"background:{n.color};flex:0 0 auto")
            ui.label(n.label).classes(
                f'text-sm{" font-medium" if active else ""}').style(
                f"color:{theme.PRIMARY if active else theme.INK};white-space:nowrap")


def pie_tooltip(formatter: str) -> dict:
    """The tap/hover tooltip of a pie slice. ``confine`` keeps it inside the
    chart (which is never wider than the screen), and the extra CSS lets a long
    food name wrap instead of running off the edge of the screen."""
    return {"trigger": "item", "formatter": formatter, "confine": True,
            "extraCssText": "max-width:70vw;white-space:normal;"
                            "word-break:break-word;"}


def pie_responsive() -> tuple[dict, dict]:
    """``(chart_options, series_options)`` to merge into a donut's options so
    every donut lays out the same way: on a wide screen a scrolling legend on
    the right of a big pie; on a phone a smaller pie (so the photos beside it
    fit and aren't squeezed) with the legend underneath it, wrapping onto as
    many lines as it needs."""
    legend_text = {"fontSize": 12}
    # On a phone the chart has no legend of its own: ``pie_legend_list`` draws
    # one under it as ordinary text, which wraps long names and can never
    # collide with the slice labels.
    chart = {":legend": _by_width(
        {"show": False},
        {"type": "scroll", "orient": "vertical", "right": 8,
         "top": "middle", "textStyle": legend_text})}
    series = {
        # whole percentages: "11%" reads faster than "10.78%" and is as true
        "percentPrecision": 0,
        ":radius": _by_width(["23%", "52%"], ["20%", "62%"]),
        ":center": _by_width(["50%", "50%"], ["42%", "50%"]),
        ":labelLine": _by_width({"length": 8, "length2": 2},
                              {"length": 10, "length2": 8}),
    }
    return chart, series


PIE_HEIGHT = "max(330px,85vw)"    # of a donut on a phone; capped per chart


def pie_legend_list(points: list[dict], colors: list[str], unit: str) -> None:
    """The legend of a donut on a phone (hidden on wider screens, where the
    chart draws its own): one line per slice with its colour, name, amount
    and share. ``points`` are the chart's data points (name, value)."""
    total = sum(p["value"] for p in points) or 1.0
    with ui.column().classes("w-full gap-1 ph-pie-legend"):
        for p, color in zip(points, colors):
            with ui.row().classes("items-baseline w-full no-wrap gap-2"):
                ui.element("div").style(
                    f"width:10px;height:10px;border-radius:3px;background:{color};"
                    "flex:0 0 auto;align-self:center")
                ui.label(p["name"]).classes("text-sm grow").style(
                    "min-width:0;overflow-wrap:anywhere")
                ui.label(f'{fmt(p["value"], unit.split("/")[0])} {unit}').classes(
                    "ph-num text-xs ph-muted").style("white-space:nowrap")
                ui.label(f'{p["value"] / total * 100:.0f}%').classes(
                    "ph-num text-sm").style(
                    "white-space:nowrap;min-width:38px;text-align:right")


def nutrient_pie_chart(data: list[dict], n, empty_message: str) -> None:
    """Renders into the current container a donut breakdown of ``data`` (as
    returned by ``nutrient_breakdown``) for nutrient ``n`` — an empty-state
    icon+message when there's nothing to show, otherwise an ECharts pie."""
    if not data:
        with ui.column().classes("items-center w-full gap-2").style(
                "padding:60px 0"):
            ui.icon("pie_chart").classes("text-5xl").style(f"color:{theme.LINE}")
            ui.label(empty_message).classes("ph-muted text-sm")
        return
    colors = PIE_COLORS[:max(0, len(data) - (
        1 if data[-1]["name"] == "Other" else 0))]
    if data[-1]["name"] == "Other":
        colors = colors + [OTHER_PIE_COLOR]
    grand_total = sum(d["value"] for d in data) or 1.0
    points = [{"name": d["name"], "value": round(d["value"], 1),
              "label": pie_slice_label(d["value"], grand_total, d["image_path"])}
             for d in data]
    chart_extra, series_extra = pie_responsive()
    ui.echart({
        "tooltip": pie_tooltip("{b}: {c}" + f" {n.unit}" " ({d}%)"),
        **chart_extra,
        "color": colors,
        "series": [{
            "type": "pie",
            "avoidLabelOverlap": True,
            "itemStyle": {"borderColor": theme.SURFACE, "borderWidth": 2},
            "data": points,
            **series_extra,
        }],
    }).classes("w-full").style(
        # 750px on a wide screen; on a phone a little less than its width
        # (the legend is a list under the chart there, see pie_legend_list)
        f"height:min(750px,{PIE_HEIGHT});max-width:1200px")
    pie_legend_list(points, colors, n.unit)


def food_thumb(food: dict, size: int = 64, radius: int = 18) -> None:
    """A food photo, or a coloured placeholder with the first letter."""
    src = image_src(food.get("image_path", ""))
    if src:
        ui.image(src).props("fit=cover").style(
            f"width:{size}px;height:{size}px;border-radius:{radius}px;"
            "flex:0 0 auto")
        return
    name = (food.get("name") or "?").strip() or "?"
    color = _PLACEHOLDER_COLORS[sum(map(ord, name)) % len(_PLACEHOLDER_COLORS)]
    icon = food.get("icon") or ""
    with ui.element("div").style(
            f"width:{size}px;height:{size}px;border-radius:{radius}px;flex:0 0 auto;"
            f"background:{color}22;display:flex;align-items:center;"
            "justify-content:center"):
        if icon:
            ui.label(icon).style(f"font-size:{size*0.5:.0f}px;line-height:1")
        else:
            ui.label(name[0].upper()).classes("ph-display").style(
                f"color:{color};font-size:{size*0.42:.0f}px")


def variation_picker(variations: list[dict], default_id: int | None, on_pick) -> None:
    """A tappable vertical list of a product's variations — photo, name,
    brand, and a "Default" badge on whichever one is the product's current
    default. Tapping a row calls ``on_pick(food_id)``. Renders into
    whatever container/dialog/step is already open — callers (today.py's
    add-food sheet, plan.py's add-food flow, library.py's meal builder)
    each own their own surrounding structure."""
    with ui.column().classes("w-full gap-1"):
        for v in variations:
            with ui.row().classes(
                    "ph-lift items-center gap-3 w-full no-wrap").style(
                    "cursor:pointer;padding:8px 10px;border-radius:12px"
            ).on("click", lambda e, fid=v["id"]: on_pick(fid)):
                food_thumb(v, size=44)
                with ui.column().classes("gap-0 grow"):
                    ui.label(v["name"]).classes("text-sm font-medium")
                    if v.get("brand"):
                        ui.label(v["brand"]).classes("ph-muted text-xs")
                if v["id"] == default_id:
                    ui.label("Default").classes("text-xs font-semibold").style(
                        f"color:{theme.PRIMARY}")


def popup_scripts() -> None:
    """On every page (the page wrapper in main.py): a dialog that never opens,
    with an empty photo in it, so that the scripts of both come with the page.

    NiceGUI fetches an element's script when the first of its kind appears,
    and a page has no dialog until something is tapped. When the script didn't
    arrive at that moment (a connection that drops, a Google sign-in that has
    run out), the add sheet was drawn without it: at the bottom of the page
    instead of over it (17 December). And at every next tap again, because
    NiceGUI asks for a script only once per page."""
    with ui.dialog():
        ui.image()


def food_picker_dialog(db, foods: list[dict], on_pick, *,
                       title: str = "Add food", whole_products: bool = False) -> None:
    """A search box + image grid of ``foods`` to pick from — the same visual
    picker Today's add-food sheet uses, reused wherever else a food needs
    picking (Plan a day, Compare) instead of a plain text dropdown. Tapping a
    food belonging to a multi-variation product asks which variation first;
    either way ``on_pick(food)`` fires exactly once, with the concrete food
    row (never a bare id), once a specific food is resolved — the dialog is
    already closed by then. ``whole_products``: a product is picked as a
    whole (its row, with ``group_id``), without asking which variation; its
    tile says how many it has. Otherwise a search also finds a variation by
    its own name (``foodsearch.rank``), and tapping that one picks it."""
    state: dict = {"mode": "list", "food": None, "whole": whole_products,
                   "variations": None}

    def variations() -> list[dict] | None:
        """Every variation, fetched at the first search (one query) and kept."""
        if state["whole"]:
            return None
        if state["variations"] is None:
            state["variations"] = db.foods(include_variations=True)
        return state["variations"]

    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style(
            "width:92vw;max-width:560px;max-height:88vh;overflow-y:auto;padding:18px"
            ).mark("food-picker") as card:

        @ui.refreshable
        def body() -> None:
            # The food list keeps the picker at full height, as Today's add
            # sheet does: the dialog is centred, so a picker that shrank around
            # one or two search results slid down the screen, under a phone's
            # keyboard. The "which variation?" step fits its content.
            card.style("height:88vh" if state["mode"] == "list" and foods
                       else "height:auto")
            if state["mode"] == "list":
                _picker_list(foods, state, body, dialog, title, on_pick, variations)
            else:
                _picker_variant(db, state, body, dialog, on_pick)
        body()
    dialog.open()


PICKER_RESULTS = 36     # tiles drawn at once in a food picker


def _picker_list(foods, state, body, dialog, title, on_pick, variations) -> None:
    with ui.row().classes("items-center justify-between w-full"):
        ui.label(title).classes("ph-display text-2xl")
        ui.button(icon="close", on_click=dialog.close).props(
            "flat round dense color=dark")
    if not foods:
        with ui.column().classes("items-center w-full gap-2").style("padding:24px 0"):
            ui.label("No foods yet").classes("ph-muted")
        return

    search = ui.input(placeholder=f"Search {len(foods)} foods…").props(
        "outlined dense rounded clearable debounce=200").classes("w-full").mark(
        "picker-search")
    grid_holder = ui.element("div").classes("w-full")

    def draw(term: str = "") -> None:
        grid_holder.clear()
        # A tile for every food made the dialog slow to open in a big library:
        # draw the best PICKER_RESULTS and let typing (or "Show all") do the rest.
        limit = None if state.get("show_all") else PICKER_RESULTS
        shown, total = foodsearch.rank(
            foods, term, limit,
            variations=variations() if (term or "").strip() else None)
        with grid_holder:
            if not shown:
                ui.label("Nothing by that name.").classes(
                    "ph-muted text-sm").style("padding:18px 4px 6px")
            with ui.element("div").classes("ph-grid w-full").style(
                    "grid-template-columns:repeat(auto-fit,minmax(130px,1fr));"
                    "padding-top:10px"):
                for f in shown:
                    def pick(food=f):
                        if (food["group_id"] and (food.get("variant_count") or 0) > 1
                                and not state["whole"] and not food.get("variation_hit")):
                            state["food"] = food
                            state["mode"] = "variant"
                            body.refresh()
                        else:
                            dialog.close()
                            on_pick(food)
                    with ui.element("div").classes("ph-lift").style(
                            "cursor:pointer;position:relative").on("click", pick).mark(
                            f'pickertile-{f["id"]}'):
                        food_square(f)
                        if f["is_meal"]:
                            with ui.element("div").style(
                                    "position:absolute;top:6px;left:6px;"
                                    f"background:{theme.PURPLE};color:{theme.ON_SIGNAL};"
                                    "border-radius:9px;padding:1px 7px;font-size:10px;"
                                    "font-weight:600"):
                                ui.label("MEAL")
                        elif f["is_estimate"]:
                            with ui.element("div").style(
                                    "position:absolute;top:6px;left:6px;"
                                    f"background:{theme.CAUTION};color:{theme.ON_CAUTION};"
                                    "border-radius:9px;padding:1px 7px;font-size:10px;"
                                    "font-weight:600"):
                                ui.label("ESTIMATE")
                        ui.label(display_name(f)).classes(
                            "text-sm font-medium").style("margin-top:6px")
                        count = f.get("variant_count") or 0
                        ui.label(f"{count} variation{'' if count == 1 else 's'}"
                                 if state["whole"] and f["group_id"] else
                                 f'per {fmt(f["serving_grams"], "g")} g').classes(
                            "ph-muted text-xs")
            if total > len(shown):
                with ui.row().classes("items-center justify-between w-full").style(
                        "padding:10px 4px 0"):
                    ui.label(f"Showing {len(shown)} of {total}. Type to find "
                             "a food.").classes("ph-muted text-xs")
                    ui.button("Show all", on_click=lambda: (
                        state.update(show_all=True), draw(search.value))).props(
                        "flat no-caps dense color=primary")
    draw()
    search.on_value_change(lambda e: draw(e.value))


def _picker_variant(db, state, body, dialog, on_pick) -> None:
    """Which variation of a product ("Salami" vs. "BBQ Chicken") to pick —
    slots in between the search list and resolving on_pick, only for
    products with more than one variation (see _picker_list.pick)."""
    product = db.get_product(state["food"]["group_id"])
    with ui.row().classes("items-center gap-2 w-full"):
        ui.button(icon="arrow_back_ios_new",
                  on_click=lambda: (state.update(mode="list"),
                                    body.refresh())).props("flat round dense color=dark")
        ui.label(f'Which {product["name"]}?').classes("ph-display text-2xl")

    def pick(food_id: int) -> None:
        dialog.close()
        on_pick(db.get_food(food_id))

    variations = db.product_variations(state["food"]["group_id"])
    variation_picker(variations, product["default_food_id"], pick)


def portion_phrase(label: str) -> str:
    """A serving label prefixed with "1 ", unless the label already starts
    with a number (e.g. "3 plates") — in which case it's already a full
    quantity and doesn't need a leading "1" tacked on."""
    return label if label[:1].isdigit() else f'1 {label}'


def serving_text(food: dict) -> str:
    """A short line spelling out what "1 portion" of this food means, e.g.
    "1 portion = 100 g" or, when a serving label is set, "1 slice ≈ 30 g"."""
    grams = food.get("serving_grams") or 100
    label = food.get("serving_label")
    if label:
        return f'{portion_phrase(label)} ≈ {fmt(grams, "g")} g'
    return f'1 portion = {fmt(grams, "g")} g'


def food_square(food: dict, radius: int = 16) -> None:
    """A full-width square photo (or placeholder) for grid tiles."""
    src = image_src(food.get("image_path", ""))
    if src:
        ui.image(src).props("fit=cover").style(
            f"width:100%;aspect-ratio:1;border-radius:{radius}px")
        return
    name = (food.get("name") or "?").strip() or "?"
    color = _PLACEHOLDER_COLORS[sum(map(ord, name)) % len(_PLACEHOLDER_COLORS)]
    icon = food.get("icon") or ""
    with ui.element("div").style(
            f"width:100%;aspect-ratio:1;border-radius:{radius}px;background:{color}22;"
            "display:flex;align-items:center;justify-content:center;container-type:inline-size"):
        if icon:
            # half the tile, whatever its size
            ui.label(icon).style("font-size:50cqw;line-height:1")
        else:
            ui.label(name[0].upper()).classes("ph-display").style(
                f"color:{color};font-size:40px")


def portion_inputs(serving_grams, grams_value: float, on_grams) -> tuple:
    """A grams + portions number-input pair kept in sync with each other —
    editing either one (typing, stepper arrows, ...) updates the other right
    away. ``on_grams(new_grams)`` fires whenever a field's value changes.
    Returns (grams_input, portions_input).

    Synced via ``on_value_change`` rather than a "blur"/"change" listener: a
    deferred commit event fires at essentially the same moment as a
    subsequent button click (e.g. clicking "Add" right after typing an
    amount), which races the click and can leave the value stale when the
    click's handler reads it. ``on_value_change`` updates the value live as
    it's edited, so it's already correct well before any later click.
    """
    def serving() -> float:
        """``serving_grams`` may be a function: a portion that changes (a
        meal whose kinds are picked, see ``meal_picks``)."""
        grams = serving_grams() if callable(serving_grams) else serving_grams
        return grams if grams and grams > 0 else 100.0
    g = ui.number(value=grams_value, min=0, step=5).props(
        "dense outlined suffix=g").classes("w-24 ph-num")
    p = ui.number(value=portions_of(grams_value, serving()), min=0, step=0.25).props(
        "dense outlined suffix=×").classes("w-20 ph-num")
    # Setting one field's value to keep it in sync fires the OTHER field's
    # own on_value_change too — without this guard, that reverse handler
    # then recomputes and overwrites the field the user actually typed in
    # with a rounded-and-converted-back value (e.g. typing 250g with a 150g
    # serving becomes "1.67", which converts back to 250.5g, not 250g).
    guard = {"active": False}

    def from_grams(e) -> None:
        if guard["active"]:
            return
        guard["active"] = True
        gv = float(e.value or 0)
        p.value = portions_of(gv, serving())
        guard["active"] = False
        on_grams(gv)

    def from_portions(e) -> None:
        if guard["active"]:
            return
        guard["active"] = True
        gv = round(float(e.value or 0) * serving(), 1)
        g.value = gv
        guard["active"] = False
        on_grams(gv)

    g.on_value_change(from_grams)
    p.on_value_change(from_portions)
    return g, p


# The amount buttons under grams and portions (the add sheet, a logged line, "Log
# today" on a food's page, the meal builder; the quick page has its own copy
# in quick.js). 1× sets one portion; the others multiply what is there: 4
# portions and ×3 is 12 (Jesse, 19 December). (factor, text, name for a screen reader, mark)
AMOUNT_BUTTONS = [
    (1 / 3, "×⅓", "A third of the amount", "amount-third"),
    (0.5, "×½", "Half the amount", "amount-half"),
    (None, "1×", "One portion", "amount-one"),
    (2, "×2", "Twice the amount", "amount-double"),
    (3, "×3", "Three times the amount", "amount-triple"),
]


def amount_buttons(grams, serving, set_grams, *, dense: bool = False) -> None:
    """The row's buttons. ``grams()`` and ``serving()`` say what is there now;
    the new grams go to ``set_grams(g)`` (``portions.times`` multiplies
    without drift: ×⅓ and then ×3 comes back to the same grams)."""
    def press(factor) -> None:
        if factor is None:
            set_grams(grams_of(1, serving()))
        else:
            set_grams(times(grams(), serving(), factor)[1])

    for factor, text, name, mark in AMOUNT_BUTTONS:
        ui.button(text, on_click=lambda f=factor: press(f)).props(
            f'flat no-caps color=primary aria-label="{name}"'
            + (" dense" if dense else "")).style(
            f"background:{theme.PRIMARY_SOFT};border-radius:12px;"
            f"min-width:{48 if dense else 56}px").mark(mark)


def base_comps_for(db, meal_id: int, total_grams: float) -> list[dict]:
    """The meal's recipe, scaled so the components sum to ``total_grams`` —
    a starting point for a per-instance ingredient tweak, on the Today page
    or Plan a day."""
    base = db.meal_components(meal_id)
    total_base = sum(c["grams"] for c in base) or 1.0
    scale = total_grams / total_base
    return [{"food_id": c["food_id"], "grams": round(c["grams"] * scale, 1),
             "name": c["name"], "group_name": c["group_name"],
             "image_path": c["image_path"], "serving_grams": c["serving_grams"],
             "serving_label": c["serving_label"]} for c in base]


def meal_choice(db, food: dict) -> dict | None:
    """What there is to pick from when this food is logged: for a meal with
    choices ``{"slots", "picks"}`` (``db.meal_slots``), the picks starting at
    what was eaten last time; None for a meal without choices and for any
    other food. Three queries for a meal with choices, two without, none for
    a food."""
    if not food.get("is_meal"):
        return None
    slots = db.meal_slots(food["id"])
    if not mealchoice.has_choices(slots):
        return None
    return {"slots": slots,
            "picks": mealchoice.last_picks(slots, db.last_meal_parts(food["id"]))}


def picked_names(choice: dict) -> str:
    """The kinds picked, for the ingredients that have choices: "Boulogne,
    kip, tomaat" (what comes along with one, such as boter, isn't named)."""
    names = []
    for slot, indexes in zip(choice["slots"],
                             mealchoice.chosen(choice["slots"], choice["picks"])):
        if slot["choices"]:
            opts = mealchoice.options(slot)
            names += [variation_label(opts[j]["food"]) for j in indexes]
    return ", ".join(names)


def picked_comps(choice: dict, grams: float) -> list[dict]:
    """The picked ingredients for ``grams`` of the meal (what comes along
    included), as rows for ``ingredient_rows`` (customizing the amounts this
    time)."""
    foods = {o["food"]["id"]: o["food"]
             for o in mealchoice.picked(choice["slots"], choice["picks"])}
    return [{**c, "name": foods[c["food_id"]]["name"],
             "group_name": foods[c["food_id"]].get("group_name"),
             "image_path": foods[c["food_id"]].get("image_path", ""),
             "serving_grams": foods[c["food_id"]].get("serving_grams"),
             "serving_label": foods[c["food_id"]].get("serving_label")}
            for c in mealchoice.components(choice["slots"], choice["picks"], grams)]


def meal_picks(slots: list[dict], picks: list[list[int]], on_change) -> None:
    """Pick a kind for each ingredient of a meal that has choices (see
    ``mealchoice``): a row of buttons per such ingredient, the recipe's own
    food first, the picked ones filled. Tapping one changes ``picks`` in place
    (``mealchoice.toggle``: one per ingredient, or one or more for a ``multi``
    one, which says so and marks its picks with a tick), redraws that row's
    buttons and calls ``on_change()``. The name he gave an ingredient's
    choices ("Beleg") is above its buttons. Ingredients without choices show
    nothing. The add sheet on Today and "Log today" on a food's page share
    it."""
    rows: dict[int, list] = {}

    def look(button, on: bool, multi: bool) -> None:
        button.props(f'aria-pressed={"true" if on else "false"}').style(
            "padding:2px 12px;min-height:32px;font-size:13px;"
            f"background:{theme.PRIMARY if on else theme.SURFACE};"
            f"color:{theme.ON_PRIMARY if on else theme.INK};"
            f"border:1px solid {theme.PRIMARY if on else theme.LINE}")
        if multi:
            button.props(add="icon=check") if on else button.props(remove="icon")

    def pick(i: int, j: int) -> None:
        if not mealchoice.toggle(slots, picks, i, j):
            return
        for k, button in enumerate(rows[i]):
            look(button, k in picks[i], bool(slots[i].get("multi")))
        on_change()

    with ui.column().classes("w-full").style("gap:8px").mark("meal-picks"):
        first = True
        for i, slot in enumerate(slots):
            if not slot["choices"]:
                continue
            multi = bool(slot.get("multi"))
            # a hairline between ingredients: a row that wraps stays its own
            divider = "" if first else f"border-top:1px solid {theme.LINE};padding-top:8px;"
            first = False
            with ui.row().classes("items-center w-full").style(
                    f"gap:6px;flex-wrap:wrap;{divider}"):
                if name := slot.get("label"):
                    with ui.row().classes("items-baseline w-full").style("gap:0 6px"):
                        ui.label(name).classes("ph-muted text-xs").style(
                            "font-weight:600;min-width:0;overflow-wrap:anywhere").mark(
                            f"pick-label-{i}")
                        if multi:
                            ui.label("· one or more").classes("ph-muted text-xs")
                elif multi:
                    ui.label("One or more").classes("ph-muted text-xs w-full")
                rows[i] = []
                for j, option in enumerate(mealchoice.options(slot)):
                    button = ui.button(variation_label(option["food"]),
                                       on_click=lambda i=i, j=j: pick(i, j),
                                       color=None).props("unelevated no-caps dense").classes(
                        "ph-pick").mark(
                        f'pick-{i}-{option["food"]["id"]}')
                    look(button, j in picks[i], multi)
                    rows[i].append(button)


def ingredient_rows(comps: list[dict], on_change) -> list[tuple[dict, object]]:
    """Editable rows for a list of {food_id, grams, name, image_path,
    serving_grams, serving_label} (Customize ingredients: the add sheet, a
    logged meal, Plan a day).

    Each ingredient is two lines beside its photo, so it fits a phone: its
    name and a cross; under that its amount in grams and in its own portions
    ("3 × 35 g"; ``portion_inputs``: either one moves the other; Jesse,
    20 December). ``on_change(False)`` follows every amount as it is
    typed, so it must not redraw the rows (that would take the field away
    while he types); ``on_change(True)`` after a row is removed: redraw.

    Returns [(comp, grams_input), ...]. Callers still read those inputs at
    save time (``sync_comps``) rather than trust ``comps`` alone.
    """
    refs: list[tuple[dict, object]] = []
    for i, c in enumerate(comps):
        def on_grams(gv: float, idx=i) -> None:
            comps[idx]["grams"] = gv
            on_change(False)

        serving = float(c.get("serving_grams") or 100)
        with ui.row().classes("items-start gap-2 w-full no-wrap").style(
                "border-top:1px solid var(--ph-line);padding:8px 0").mark(
                "ingredient-row"):
            food_thumb(c, size=36, radius=10)
            with ui.column().classes("grow").style("gap:4px;min-width:0"):
                with ui.row().classes("items-center w-full no-wrap").style(
                        "gap:4px;min-height:28px"):
                    ui.label(variation_label(c)).classes("text-sm grow").style(
                        "min-width:0;line-height:1.25")
                    ui.button(icon="close", on_click=lambda idx=i: (
                        comps.pop(idx), on_change(True))).props(
                        'flat round dense size=sm color=grey-6 '
                        'aria-label="Remove this ingredient"')
                # 220 px on a phone: fits one of 360 px (the column is 226
                # there), wraps only on a narrower one; wider on a computer,
                # where the number's arrows take room
                with ui.row().classes("items-center w-full justify-end").style(
                        "gap:6px;flex-wrap:wrap"):
                    g, p = portion_inputs(serving, c["grams"], on_grams)
                # the portions field says what one is: "1.75 × 100 g" fits
                per = f'× {fmt(serving, "g")} g'
                g.classes(remove="w-24").style("width:clamp(86px, 30%, 104px)")
                p.props(f'suffix="{per}" aria-label="Portions of {fmt(serving, "g")} g"'
                        ).classes(remove="w-20").style("width:clamp(128px, 42%, 146px)")
                g.props('aria-label="Grams"').mark(
                    "ingredient-grams", f'ingredient-grams-{c["food_id"]}')
                p.mark("ingredient-portions", f'ingredient-portions-{c["food_id"]}')
            refs.append((c, g))
    if not comps:
        ui.label("No ingredients left — remove the whole food instead if "
                 "you didn't plan to eat any of it.").classes(
            "ph-muted text-xs")
    return refs


def sync_comps(refs: list[tuple[dict, object]]) -> None:
    """Authoritative final read of each row's live input value."""
    for c, inp in refs:
        c["grams"] = float(inp.value or 0)


_GRADE_BANDS = [
    (8.5, "Excellent", theme.GOOD),
    (7.0, "Good", theme.GOOD),
    (5.5, "Fair", theme.CAUTION),
    (3.5, "Rough day", theme.WARN),
    (0.0, "Tough day", theme.WARN),
]


def grade_band(score: float) -> tuple[str, str]:
    """(label, color) for a 1-10 day grade — shared between the Today page's
    own-day card and the Patterns page's closest/furthest-from-goals cards."""
    for threshold, label, color in _GRADE_BANDS:
        if score >= threshold:
            return label, color
    return _GRADE_BANDS[-1][1], _GRADE_BANDS[-1][2]


EARLY_UNTIL = "20:00"


def day_is_early(day: str) -> bool:
    """Whether a good part of ``day`` may still be to come: today before
    20:00, or a day ahead. It never changes a grade, only how one looks
    (``grade_look``). After midnight on a day that ends later, it is past
    20:00 of that day (``clock.day_hours``)."""
    today = _db.today_iso()
    return day > today or (day == today and clock.day_hours(_db._clock())
                           < clock.day_hours(EARLY_UNTIL))


def grade_look(grade, early: bool) -> tuple[str, str]:
    """(word, colour) for a ``planner.DayGrade``. Early in a day
    (``day_is_early``) a low grade mostly says that the food is still to
    come: then it is a grey "so far", not a red "Tough day". It has a colour
    early only when there is something to tell: green when the day is good
    already, amber or red when what is already too much keeps it from
    becoming good (``DayGrade.at_best``)."""
    word, color = grade_band(grade.score)
    if not early or color == theme.GOOD:
        return word, color
    _, at_best = grade_band(grade.at_best)
    return "so far", theme.MUTED if at_best == theme.GOOD else at_best


def preliminary_badge(day: str) -> None:
    """Beside a grade that will still change: today's, or one of foods that
    are only planned. Early in the day in a calm colour, with a rising sun."""
    early = day_is_early(day)
    with ui.row().classes("items-center gap-1 no-wrap").style(
            f"background:{theme.PRIMARY_SOFT if early else theme.CAUTION};"
            f"color:{theme.PRIMARY if early else theme.ON_CAUTION};"
            "border-radius:8px;padding:2px 8px;flex:0 0 auto").tooltip(
            "Not final yet: it keeps changing as you log more").mark(
            "grade-preliminary"):
        if early:
            ui.icon("wb_twilight").style("font-size:15px")
        ui.label("PRELIMINARY").classes("text-xs font-semibold")


def grade_summary(grade, day: str, *, about: str = "", most: int = 4,
                  costs: bool = False, after=None, adding: str = "") -> None:
    """A ``planner.DayGrade`` as Today and a day's totals show it: the number,
    and where the points went (the ``most`` worst nutrients, worst first).
    Early in the day, what is short is not listed as lost points but named as
    still to come. ``about`` says what is graded when that is not just what
    is logged ("With your planned foods.").

    ``costs`` (the totals pages): every nutrient that costs points as a row
    with a bar, also what is short early in the day. Those rows are grey and
    say "still to come": the points are open, not lost.

    ``after`` (with ``costs``): the grade with a food that is only previewed,
    ``adding`` what that is ("60 g Proteïnereep"). The number stays the day's
    own; under it come the change and each row's points before → after
    (``grade_preview``)."""
    early = day_is_early(day)
    word, color = grade_look(grade, early)
    with ui.row().classes("items-baseline gap-2").style("margin-top:6px"):
        ui.label(f"{grade.score:.1f}").classes(
            "ph-display text-4xl leading-none").style(f"color:{color}").mark("day-grade")
        ui.label("/ 10").classes("ph-muted text-sm")
        ui.label(word).classes("text-sm font-medium").style(
            f"color:{color};margin-left:4px").mark("day-grade-word")
    if costs and after is not None:
        grade_preview(grade, after, day, adding)
        still_short = after.short if early else []
    else:
        still_short = grade.short if early else []
        if costs and grade.losses:
            _cost_rows([(label, None, points) for label, points in grade.losses],
                       still_short)
    lost = [] if costs else [(label, points) for label, points in grade.losses
                             if label not in still_short][:most]
    if lost:
        with ui.column().classes("w-full gap-0").style("margin-top:8px"):
            for label, points in lost:
                with ui.row().classes("items-baseline justify-between w-full no-wrap"):
                    ui.label(label).classes("ph-muted text-xs")
                    ui.label(f"−{points:.1f}").classes("ph-num text-xs")
    note = about
    if early and not about:
        note = ("Graded as if this is all you eat "
                f"{'today' if day == _db.today_iso() else 'that day'}.")
    if costs and still_short and not about:
        note += " Until 20:00 a shortfall is food still to come, not a miss."
    elif still_short:
        note += (f' {"Still short" if about else "Still to come"}: '
                 f'{", ".join(still_short).lower()}.')
    if note:
        ui.label(note).classes("ph-muted text-xs").style("margin-top:6px").mark(
            "day-grade-note")


def _points(points: float) -> str:
    return f"−{points:.1f}" if points >= 0.05 else "0"


def _cost_rows(rows: list[tuple[str, float | None, float]], still_short) -> None:
    """The totals pages' grade card: a row with a bar per nutrient that costs
    points, worst first. ``rows`` are (label, points before or None, points):
    with points before (a previewed food) the row says "−0.3 → −0.5", more
    points lost in the warning colour and fewer in green, and the bar is the
    points after. What is in ``still_short`` is grey and "still to come"."""
    most_points = max(max(points, was or 0.0) for _, was, points in rows) or 1.0
    with ui.column().classes("w-full").style("gap:6px;margin-top:12px").mark(
            "grade-costs"):
        for label, was, points in rows:
            is_open = label in still_short
            change = (theme.WARN if was is not None and points > was + 0.05 else
                      theme.GOOD if was is not None and points < was - 0.05 else None)
            with ui.row().classes("items-center w-full no-wrap").style("gap:10px").mark(
                    *(["preview-loss"] if was is not None else [])):
                with ui.column().classes("gap-0").style("flex:0 0 104px;min-width:0"):
                    ui.label(label).classes("text-sm")
                    if is_open:
                        ui.label("still to come").classes("ph-muted").style(
                            "font-size:11px;line-height:1.2")
                with ui.element("div").style(
                        f"flex:1 1 0;height:4px;border-radius:2px;"
                        f"background:{theme.TRACK}"):
                    ui.element("div").style(
                        f"height:4px;border-radius:2px;"
                        f"width:{points / most_points * 100:.0f}%;"
                        f"background:{theme.MUTED if is_open else theme.rgba(theme.INK, .7)}")
                with ui.row().classes("items-baseline no-wrap").style(
                        "gap:4px;flex:0 0 auto"):
                    if was is not None:
                        ui.label(_points(was)).classes("ph-num text-sm ph-muted")
                        ui.label("→").classes("text-sm").style(f"color:{theme.MUTED}")
                    color = change or (theme.MUTED if is_open else None)
                    ui.label(_points(points)).classes("ph-num text-sm").style(
                        f"color:{color}" if color else "").mark(
                        f'cost-{"open" if is_open else "lost"}')


def grade_preview(before, after, day: str, adding: str) -> None:
    """What a previewed food does to a day's grade, in the grade card of the
    totals pages: "With 60 g Proteïnereep   9.3 → 8.9 (−0.4)", then the cost
    rows (``_cost_rows``) of every nutrient that costs points before or after,
    its points before → after, the worst after first. Without ``before``
    (nothing logged yet) the rows have just the points after."""
    early = day_is_early(day)
    with ui.row().classes("items-center justify-between w-full no-wrap gap-3").style(
            f"margin-top:12px;padding-top:10px;border-top:1px solid {theme.LINE}"
            ).mark("card-preview"):
        ui.label(f"With {adding}").classes("text-xs font-medium").style(
            "min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap")
        with ui.row().classes("items-center gap-2 no-wrap").style("flex:0 0 auto"):
            grade_change(before, after, day)
    was = dict(before.losses) if before is not None else {}
    now = dict(after.losses)
    labels = sorted((label for label in set(was) | set(now)        # not "0 → 0"
                     if max(was.get(label, 0.0), now.get(label, 0.0)) >= 0.05),
                    key=lambda label: (-now.get(label, 0.0), -was.get(label, 0.0), label))
    if labels:
        _cost_rows([(label, was.get(label, 0.0) if before is not None else None,
                     now.get(label, 0.0)) for label in labels],
                   after.short if early else [])


def grade_change(before, after, day: str) -> None:
    """"3.4 → 4.9 (+1.5)": what some foods do to a day's grade, from one
    ``planner.DayGrade`` to the other, each in its own colour (``grade_look``).
    Call it inside a row. Without ``before`` (nothing logged yet) it is just
    the grade after."""
    early = day_is_early(day)
    if before is not None:
        ui.label(f"{before.score:.1f}").classes("ph-num text-sm").style(
            f"color:{grade_look(before, early)[1]}").mark("grade-before")
        ui.icon("arrow_forward").classes("text-xs").style(f"color:{theme.MUTED}")
    ui.label(f"{after.score:.1f}").classes("ph-num text-sm font-medium").style(
        f"color:{grade_look(after, early)[1]}").mark("grade-after")
    if before is not None:
        delta = after.score - before.score
        color = (theme.GOOD if delta > 0.05 else
                 theme.WARN if delta < -0.05 else theme.MUTED)
        ui.label(f'({"+" if delta >= 0 else ""}{delta:.1f})').classes(
            "text-xs font-medium").style(f"color:{color}").mark("grade-delta")


def rank_color(rank: int, total: int) -> str:
    """A hex color interpolated from GOOD (rank 1) to WARN (last rank), so a
    "#2 of 69" reads green and a "#68 of 69" reads red at a glance."""
    if total <= 1:
        return theme.GOOD
    t = (rank - 1) / (total - 1)
    good = (0x2f, 0x8f, 0x5b)
    warn = (0xc9, 0x60, 0x3f)
    r, g, b = (round(good[i] + (warn[i] - good[i]) * t) for i in range(3))
    return f"#{r:02x}{g:02x}{b:02x}"


def confirm_dialog(title: str, message: str, on_confirm, *,
                   confirm_label: str = "Delete") -> None:
    """A small yes/no dialog; ``on_confirm`` only runs if the user confirms."""
    with ui.dialog() as dialog, ui.element("div").classes("ph-card").style(
            "width:90vw;max-width:360px;padding:20px"):
        ui.label(title).classes("ph-display text-xl")
        ui.label(message).classes("ph-muted text-sm").style("margin-top:4px")
        with ui.row().classes("w-full gap-2 justify-end").style("margin-top:18px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            ui.button(confirm_label, on_click=lambda: (
                dialog.close(), on_confirm())).props(
                "unelevated no-caps color=negative")
    dialog.open()


def _calorie_circle_size(kcal: float, ideal: float) -> int:
    """Circle diameter (px) for a day's calorie total — bigger the more
    eaten, scaled against the calorie goal's ideal value. 0 (no circle) for
    an empty day, capped at 2x the ideal so one huge day can't dominate."""
    if kcal <= 0:
        return 0
    ratio = kcal / ideal if ideal else 0.5
    return round(12 + min(ratio, 2.0) * 26)


def notify_day(message: str, day: str) -> None:
    """The green message for something that went to ``day`` (ISO) while the
    page may show another one: a tap on it opens that day
    (``theme._DAY_MESSAGE_SCRIPT``)."""
    ui.notify(message, type="positive",
              attrs={"data-ph-day": day, "style": "cursor:pointer"})


def open_day_picker(db, current_day: str, on_pick=None) -> None:
    """A month calendar; each day shows a circle sized by that day's calorie
    intake. Picking a date navigates to that day's log, or — if ``on_pick``
    is given — closes the dialog and calls ``on_pick(iso_date)`` instead
    (e.g. Plan a day using this same picker to choose which day to add a
    plan to, rather than navigating away)."""
    sel_date = date.fromisoformat(current_day)
    goal = db.goals().get("energy_kcal")
    ideal = goal["ideal"] if goal and goal["enabled"] and goal["ideal"] else 2000.0
    state = {"month": sel_date.replace(day=1)}

    # The card itself doesn't scroll: the close button is pinned to its top
    # right corner and the body inside scrolls (see .ph-daypicker-* in theme.py).
    # (size and position inline: Quasar's own dialog rules would beat a class)
    with ui.dialog() as dialog, ui.element("div").classes("ph-card").style(
            "position:relative;width:960px;max-width:94vw;box-sizing:border-box;"
            "overflow:hidden"):
        ui.button(icon="close", on_click=dialog.close).props(
            "flat round dense color=dark").classes("ph-daypicker-close").mark(
            "day-picker-close")
        with ui.element("div").classes("ph-daypicker-body"):
            header = ui.row().classes(
                "items-center justify-between w-full no-wrap ph-daypicker-head")
            grid_holder = ui.column().classes("w-full")

        def go_month(delta: int) -> None:
            year, month = state["month"].year, state["month"].month + delta
            while month > 12:
                month -= 12
                year += 1
            while month < 1:
                month += 12
                year -= 1
            state["month"] = date(year, month, 1)
            draw()

        def pick_day(d: date) -> None:
            dialog.close()
            if on_pick:
                on_pick(d.isoformat())
            else:
                ui.navigate.to(f"/today/{d.isoformat()}")

        def draw() -> None:
            month = state["month"]
            header.clear()
            with header:
                ui.button(icon="chevron_left", on_click=lambda: go_month(-1)).props(
                    "flat round dense color=dark size=lg")
                ui.label(f"{month:%B %Y}").classes(
                    "ph-display text-3xl ph-daypicker-title")
                ui.button(icon="chevron_right", on_click=lambda: go_month(1)).props(
                    "flat round dense color=dark size=lg")

            grid_holder.clear()
            days = list(_calendar.Calendar(firstweekday=0).itermonthdates(
                month.year, month.month))
            # Always pad to a fixed 6 rows (42 days) — a month spans 4, 5, or
            # 6 calendar weeks depending on how it lines up with Monday, and
            # letting the grid shrink/grow with that changes the dialog's
            # height, which re-centers it on screen and makes the prev/next
            # buttons above it jump around between months instead of
            # staying put.
            while len(days) < 42:
                days.append(days[-1] + timedelta(days=1))
            totals = {r["day"]: r["energy_kcal"] for r in db.daily_totals_range(
                days[0].isoformat(), days[-1].isoformat(), include_partial=True)}
            with grid_holder:
                with ui.element("div").style(
                        # minmax(0,1fr): the seven columns always share the
                        # dialog's width, also on a phone (a plain 1fr can't
                        # shrink below its content).
                        "display:grid;width:100%;grid-template-columns:repeat(7,minmax(0,1fr));"
                        "gap:clamp(2px,1vw,8px);margin-top:16px"):
                    for wd in ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"):
                        ui.label(wd).classes("ph-muted text-base text-center").style(
                            "padding:6px 0")
                    for d in days:
                        in_month = d.month == month.month
                        selected = d == sel_date
                        kcal = totals.get(d.isoformat(), 0) or 0
                        size = _calorie_circle_size(kcal, ideal)
                        if not in_month:
                            circle_color = theme.LINE
                        elif goal and goal["enabled"] and kcal > 0:
                            circle_color = _zone_color(kcal, goal)
                        else:
                            circle_color = theme.ACCENT
                        with ui.element("div").style(
                                "aspect-ratio:1;display:flex;"
                                "align-items:center;justify-content:center;"
                                "position:relative;cursor:pointer;border-radius:14px;"
                                f'background:{theme.PRIMARY_SOFT if selected else "transparent"}'
                                ).on("click", lambda dd=d: pick_day(dd)):
                            if size:
                                # At most its share of the cell (64 px = the largest circle), so the
                                # circles keep their proportions in the small
                                # cells of a phone.
                                ui.element("div").style(
                                    f"position:absolute;width:min({size}px,"
                                    f"{size / 64 * 100:.0f}%);aspect-ratio:1;"
                                    f"border-radius:50%;background:{circle_color}")
                            ui.label(str(d.day)).classes("ph-num text-lg").style(
                                "position:relative;"
                                f'color:{theme.INK if in_month else theme.MUTED};'
                                f'{"font-weight:700;" if selected else ""}')
        draw()
    dialog.open()


def undo_bar(text: str, on_undo, seconds: float = 7.0) -> None:
    """A short message at the bottom of the screen with an Undo button, gone
    after ``seconds``, or at once when the message itself is clicked or tapped
    (anywhere but Undo). For actions that take effect at once and are easy to
    hit by accident (removing an entry, marking a planned food as eaten)."""
    with ui.context.client.content:
        bar = ui.element("div").classes("ph-undo").mark("undo-bar")

    def gone() -> None:
        if not bar.is_deleted:
            bar.delete()

    def undo() -> None:
        gone()
        on_undo()

    bar.on("click", gone, js_handler=_UNDO_BAR_CLICK)
    with bar:
        ui.label(text).classes("text-sm").style("min-width:0")
        ui.button("Undo", color=None, on_click=undo).props(
            "flat dense no-caps").classes("ph-undo-btn").mark("undo")
        ui.timer(seconds, gone, once=True)


# A click on the undo bar closes it, but not one on its Undo button: that click
# bubbles up to the bar too, and if the bar went first, Undo would never be
# heard. The bar hides at once, so a tap on a phone needn't wait for the server.
_UNDO_BAR_CLICK = """(e) => {
  if (e.target.closest && e.target.closest('.ph-undo-btn')) return;
  e.currentTarget.style.display = 'none';
  emit();
}"""


# A box that comes to the top of the screen when it gets the focus (tapped,
# clicked or tabbed to), so what it filters or what is typed shows under it: on
# a phone above the keyboard, on a computer as much of it as fits. What comes
# up is the nearest element with the class ph-to-top: the box itself, or
# something around it (the day note's card, with its title). 8 px from the top
# (.ph-to-top in core/theme.py). Again while a phone's keyboard comes up, which
# changes what is visible and makes the browser scroll by itself (for at most
# 1.5 s). It can only get there when the page goes on far enough below it: see
# ``room_below``. The quick page has its own copy (static/quick/quick.js, toTop).
_TO_TOP_ON_FOCUS = """(e) => {
  const box = e && e.target && e.target.closest && e.target.closest('.ph-to-top');
  if (!box) return;
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const up = () => box.scrollIntoView({block: 'start', behavior: still ? 'auto' : 'smooth'});
  up();
  const vv = window.visualViewport;
  if (!vv) return;
  let wait = null;
  const again = () => { clearTimeout(wait); wait = setTimeout(up, 100); };
  vv.addEventListener('resize', again);
  setTimeout(() => vv.removeEventListener('resize', again), 1500);
}"""

# The same on a touch screen only. (pointer: coarse) alone: Samsung Internet
# reports hover on a touch screen too.
_TO_TOP_ON_A_PHONE = _TO_TOP_ON_FOCUS.replace(
    "(e) => {", "(e) => {\n  if (!matchMedia('(pointer: coarse)').matches) return;", 1)


def to_top_on_focus(box, *, around: bool = False, phone_only: bool = False):
    """``box`` (a ``ui.input`` or ``ui.textarea``) scrolls to the top of the
    screen when it gets the focus (``_TO_TOP_ON_FOCUS``). ``around``: not the
    box comes up but the element around it that has the class ``ph-to-top``.
    ``phone_only``: on a touch screen only. A search: put it and what it
    filters in ``room_below()``."""
    if not around:
        box.classes("ph-to-top")
    box.on("focus", js_handler=_TO_TOP_ON_A_PHONE if phone_only else _TO_TOP_ON_FOCUS)
    return box


def room_below():
    """A column at least a screen high, for a ``to_top_on_focus`` box and what
    it filters. Without it a search with a few results left ends the page too
    soon for the box to stay at the top: the browser scrolls back up as the
    page gets shorter. (The same gap as ``theme.page_shell``'s column.)"""
    return ui.column().classes("w-full gap-5").style("min-height:100vh")


_HOUR_ALONE = """(e) => {
  const face = e.currentTarget;
  setTimeout(() => {
    const shown = /^(\\d\\d?):--$/.exec(
      (face.querySelector('.q-time__header-label')?.textContent || '').trim());
    if (shown) emit(shown[1].padStart(2, '0') + ':00');
  }, 0);
}"""


def time_input(label: str, value: str | None, *, hint: str = ""):
    """A box for a time of day ("HH:MM", "" for none) with a clock that folds
    out under it, in the page. Not ``type=time``: on a phone that opens the
    browser's own clock over the page, which keeps what is picked to itself
    until its "Set" is tapped, so a tap on the Save next to it only closed the
    clock and the time was lost (28 December). Here every tap on the clock is
    in the box at once. A computer can still type; ``inputmode=none`` keeps a
    phone's keyboard away."""
    with ui.row().classes("items-center gap-3 w-full no-wrap"):
        box = ui.input(label, value=value or "").props(
            'outlined dense clearable stack-label mask="##:##" inputmode=none '
            'placeholder="--:--" autocomplete=off input-class=ph-num').style(
            "flex:0 0 172px")
        if hint:
            ui.label(hint).classes("ph-muted text-xs")
    clock_face = ui.time(value=value or None).props(
        "format24h flat").classes("ph-clock")
    clock_face.set_visibility(False)

    def picked(e) -> None:
        if e.value:
            box.value = e.value

    def typed(e) -> None:
        if not e.value or _whole_time(e.value):
            clock_face.value = e.value or None

    def show(visible: bool) -> None:
        clock_face.set_visibility(visible)
        if visible:          # what is under it (Save) stays in sight
            ui.run_javascript(
                "setTimeout(() => {"
                f" const last = getHtmlElement({clock_face.id})?.parentElement"
                "?.lastElementChild; if (!last) return;"
                " last.style.scrollMarginBottom = '20px';"
                " last.scrollIntoView({block: 'end', behavior: 'smooth'}); }, 60)")

    def hour_picked(e) -> None:
        if not clock_face.value and _whole_time(str(e.args)):
            clock_face.value = e.args

    clock_face.on_value_change(picked)
    # An empty clock says nothing until it has the minutes too: "19:--" and then
    # Save would lose the hour. So the hour alone is that hour, on the hour.
    for event in ("click", "touchend"):
        clock_face.on(event, hour_picked, js_handler=_HOUR_ALONE)
    box.on_value_change(typed)
    box.on("click", lambda: show(True))
    with box.add_slot("append"):
        ui.button(icon="schedule", on_click=lambda: show(not clock_face.visible)).props(
            'flat round dense size=sm color=dark aria-label="Clock"')
    return box


def _whole_time(value: str) -> bool:
    """Whether ``value`` is a time typed to its end: "21:3" is not one yet."""
    try:
        return _db.clean_time(value) == value
    except ValueError:
        return False


def macro_line(row: dict) -> str:
    return (f'{fmt(row["energy_kcal"], "kcal")} kcal · '
            f'P {fmt(row["protein_g"], "g")} · C {fmt(row["carbs_g"], "g")} · '
            f'F {fmt(row["fat_g"], "g")}')


def zone_color(total: float, goal: dict) -> str:
    """The colour for ``total`` against a goal's bands (see ``_zone_color``)."""
    return _zone_color(total, goal)


def _zone_color(total: float, goal: dict) -> str:
    """Yellow if severely too little, light green if mildly too little, red
    if severely too much, amber if mildly too much, green if within the
    healthy range. Each color maps to exactly one direction, so hue (not
    just shade) tells too-little and too-much apart at a glance."""
    ul, hl = goal["unhealthy_low"], goal["healthy_low"]
    hh, uh = goal["healthy_high"], goal["unhealthy_high"]
    if total < ul:
        return theme.CAUTION
    if total < hl:
        return theme.GOOD_LIGHT
    if total > uh:
        return theme.WARN
    if total > hh:
        return theme.ACCENT
    return theme.GOOD


def _pct_of_ideal(value: float, goal: dict | None) -> str | None:
    """``value`` as a percentage of ``goal["ideal"]`` (e.g. "93%"), or None
    if there's no enabled goal or its ideal is 0 to divide by."""
    if not goal or not goal["enabled"] or not goal["ideal"]:
        return None
    return f'{round(value / goal["ideal"] * 100)}%'


def goal_phrase(value: float, goal: dict | None, unit: str) -> str | None:
    """A goal status in words: "in range", "28 g over your limit", "12 g to
    go". None without an enabled goal."""
    from .trends.stats import goal_status
    status = goal_status(value, goal)
    if status is None:
        return None
    kind, distance = status
    amount = f"{fmt(distance, unit)} {unit}"
    return {"ok": "in range",
            "over": f"{amount} over the healthy range",
            "limit": f"{amount} over your limit",
            "under": f"{amount} to go",
            "short": f"{amount} under your minimum"}[kind]


def mini_intake_bar(nutrient_key: str, total: float, goal: dict | None,
                    *, compact: bool = False) -> None:
    """A minimal version of threshold_bar: just a solid bar (no threshold
    marks) filled to how much of the ideal value has been reached (capped at
    full), colored by the same healthy/unhealthy zone as threshold_bar.

    ``compact`` shrinks the value text a step (e.g. for two side-by-side
    cards sharing a narrower column) so it reliably fits on one line
    instead of wrapping once the number of digits grows."""
    n = BY_KEY[nutrient_key]
    value_size = "text-xs" if compact else "text-sm"
    with ui.column().classes("gap-1 w-full"):
        with ui.row().classes("items-baseline justify-between w-full gap-2"):
            ui.label(n.label).classes("text-sm").style("flex:0 0 auto")
            goal_text = (f'/{fmt(goal["ideal"], n.unit)}'
                        if goal and goal["enabled"] else "")
            pct = _pct_of_ideal(total, goal)
            pct_text = f' · {pct}' if pct else ""
            ui.label(f'{fmt(total, n.unit)}{goal_text} {n.unit}{pct_text}').classes(
                f"ph-num {value_size}").style("white-space:nowrap;flex:0 0 auto")
        if not goal or not goal["enabled"] or not goal["ideal"]:
            with ui.element("div").classes("w-full").style(
                    f"height:8px;border-radius:4px;background:{theme.TRACK}"):
                pass
            return
        pct_fill = min(total / goal["ideal"], 1.0)
        with ui.element("div").classes("w-full").style(
                f"height:8px;border-radius:4px;background:{theme.TRACK};overflow:hidden"):
            ui.element("div").style(
                f"height:100%;width:{pct_fill*100:.1f}%;border-radius:4px;"
                f"background:{_zone_color(total, goal)};"
                "transition:width .3s ease")


# The five zones of a goal as the threshold bar names and colours them.
ZONE_WORDS = ("Too low", "Low", "In range", "High", "Too high")
_ZONE_ICONS = ("south", "south", "check", "north", "north")


def goal_zone(value: float, goal: dict) -> int:
    """Which of a goal's five zones ``value`` is in: 0 unhealthy-low, 1 low,
    2 healthy, 3 high, 4 unhealthy-high. The healthy range includes its ends."""
    if value < goal["unhealthy_low"]:
        return 0
    if value < goal["healthy_low"]:
        return 1
    if value <= goal["healthy_high"]:
        return 2
    return 3 if value <= goal["unhealthy_high"] else 4


def threshold_bar(nutrient_key: str, total: float, goal: dict | None,
                  preview_total: float | None = None, *, early: bool = False) -> None:
    """Where ``total`` sits against a nutrient's five thresholds, to be read at
    a glance: a chip beside the name says it in a word (Too low, Low, In range,
    High, Too high), the number takes that colour when it is out of range, and
    of the five bands (unhealthy-low, low, healthy, high, unhealthy-high; each
    with its range as a tooltip) only the one the value is in lights up. The
    rest are grey, the healthy range a dim green so it can always be found,
    with a notch at the ideal. A dot marks the value.

    ``preview_total`` is the total after adding a food that is not logged yet:
    a hollow dot stays where today is, a line runs to a second dot at the new
    total, and chip, number and lit band are those of the new total.

    ``early`` (today before 20:00, ``day_is_early``): a value that is still
    short is "Still to come" in grey, with a hollow grey dot, because the rest
    of the day's food is still to come."""
    n = BY_KEY[nutrient_key]
    previewing = preview_total is not None
    shown = preview_total if previewing else total
    has_goal = bool(goal and goal["enabled"])
    zone = goal_zone(shown, goal) if has_goal else None
    to_come = has_goal and early and zone < 2
    zone_colors = (theme.WARN, theme.CAUTION, theme.GOOD, theme.ACCENT, theme.WARN)
    color = (theme.MUTED if to_come else zone_colors[zone]) if has_goal else theme.INK
    with ui.column().classes("gap-1 w-full"):
        with ui.row().classes("items-center w-full no-wrap").style("gap:8px"):
            ui.label(n.label).classes("text-sm").style("flex:0 0 auto")
            if has_goal:
                with ui.row().classes("items-center no-wrap").style(
                        f"gap:3px;padding:1px 8px 1px 6px;border-radius:999px;"
                        f"flex:0 0 auto;color:{color};"
                        f"background:{theme.rgba(color, .14)}").mark(
                        f"zone-{nutrient_key}"):
                    ui.icon("schedule" if to_come else _ZONE_ICONS[zone]).style(
                        "font-size:13px")
                    ui.label("Still to come" if to_come else ZONE_WORDS[zone]).style(
                        "font-size:12px;font-weight:600;white-space:nowrap")
            ui.element("div").style("flex:1 1 0")
            # The number takes the zone's colour only when it is out of range.
            value_color = theme.INK if (not has_goal or zone == 2 or to_come) else color
            if previewing:
                pct_before, pct_after = _pct_of_ideal(total, goal), _pct_of_ideal(
                    preview_total, goal)
                pct_text = (f' · {pct_before} → {pct_after}'
                            if pct_before and pct_after else "")
                ui.label(f'{fmt(total, n.unit)} → {fmt(preview_total, n.unit)}'
                         f' {n.unit}{pct_text}').classes("ph-num text-sm").style(
                    f"color:{value_color};text-align:right")
            else:
                pct = _pct_of_ideal(total, goal)
                ui.label(f'{fmt(total, n.unit)} {n.unit}'
                         + (f' · {pct}' if pct else "")).classes(
                    "ph-num text-sm").style(
                    f"color:{value_color};text-align:right;white-space:nowrap").mark(
                    f"value-{nutrient_key}")
        # Outside the healthy range, one quiet line says by how much.
        phrase = goal_phrase(shown, goal, n.unit)
        if phrase and phrase != "in range":
            ui.label(phrase).classes("ph-muted text-xs").style(
                "align-self:flex-end;margin-top:-4px").mark(f"status-{nutrient_key}")
        if not has_goal:
            ui.label("No goal set").classes("ph-muted text-xs")
            return

        ul, hl = goal["unhealthy_low"], goal["healthy_low"]
        ideal, hh, uh = goal["ideal"], goal["healthy_high"], goal["unhealthy_high"]
        span = max(uh, preview_total or total, 1.0) * 1.15 or 1.0

        def pct(v: float) -> float:
            return max(0.0, min(100.0, v / span * 100))

        edges = [0.0, ul, hl, hh, uh, span]
        names = ("Unhealthy low", "Low", "Healthy", "High", "Unhealthy high")
        ranges = (f"below {fmt(ul, n.unit)}", f"{fmt(ul, n.unit)} to {fmt(hl, n.unit)}",
                  f"{fmt(hl, n.unit)} to {fmt(hh, n.unit)}, ideal {fmt(ideal, n.unit)}",
                  f"{fmt(hh, n.unit)} to {fmt(uh, n.unit)}", f"above {fmt(uh, n.unit)}")
        quiet = theme.rgba(theme.MUTED, .28)
        colors = [quiet, quiet, theme.rgba(theme.GOOD, .32), quiet, quiet]
        colors[zone] = theme.rgba(theme.MUTED, .7) if to_come else zone_colors[zone]

        def dot(value: float, *, hollow: bool, tip: str) -> None:
            look = (f"background:{theme.SURFACE};border:2.5px solid {theme.MUTED}"
                    if hollow else
                    f"background:{zone_colors[goal_zone(value, goal)]};"
                    f"border:2.5px solid {theme.SURFACE}")
            ui.element("div").tooltip(tip).style(
                f"position:absolute;top:3px;left:{pct(value):.2f}%;width:16px;"
                f"height:16px;margin-left:-8px;border-radius:50%;box-sizing:border-box;"
                f"transition:left .3s ease;{look}")

        with ui.element("div").classes("w-full").style(
                "height:22px;position:relative;margin:6px 0 2px").mark(
                f"bands-{nutrient_key}"):
            for i in range(5):
                left, right = pct(edges[i]), pct(edges[i + 1])
                if right - left < .5:
                    continue                  # e.g. no lower bands on a maximum
                ui.element("div").tooltip(
                    f"{names[i]}: {ranges[i]} {n.unit}").style(
                    f"position:absolute;top:7px;height:8px;left:{left:.2f}%;"
                    f"width:calc({right - left:.2f}% - 2px);background:{colors[i]};"
                    f"border-radius:{'4px' if i == 0 else '0'} "
                    f"{'4px' if i == 4 else '0'} {'4px' if i == 4 else '0'} "
                    f"{'4px' if i == 0 else '0'}").mark(
                    f"band-{nutrient_key}-{i}" + ("-lit" if i == zone else ""))
            if hl < ideal < hh:
                ui.element("div").tooltip(
                    f"Ideal: {fmt(ideal, n.unit)} {n.unit}").style(
                    f"position:absolute;top:5px;height:12px;width:2px;"
                    f"left:{pct(ideal):.2f}%;margin-left:-1px;background:{theme.INK};"
                    "opacity:.55;border-radius:1px")
            if previewing:
                lo, hi = sorted((pct(total), pct(preview_total)))
                ui.element("div").style(
                    f"position:absolute;top:10px;height:2px;left:{lo:.2f}%;"
                    f"width:{hi - lo:.2f}%;background:{theme.INK};opacity:.7")
                dot(total, hollow=True,
                    tip=f"Without this food: {fmt(total, n.unit)} {n.unit}")
                dot(preview_total, hollow=to_come,
                    tip=f"With this food: {fmt(preview_total, n.unit)} {n.unit}")
            else:
                dot(total, hollow=to_come,
                    tip=f"Today: {fmt(total, n.unit)} {n.unit}"
                        + (" · more still to come" if to_come else ""))


def goal_bar(nutrient_key: str, total: float, goal: dict | None) -> None:
    n = BY_KEY[nutrient_key]
    with ui.column().classes("gap-1 w-full"):
        with ui.row().classes("items-baseline justify-between w-full gap-2"):
            ui.label(n.label).classes("text-sm")
            with ui.row().classes("items-baseline gap-1"):
                ui.label(fmt(total, n.unit)).classes("ph-num text-sm").style(
                    f"color:{n.color}")
                if goal and goal["enabled"]:
                    ui.label(f'/ {fmt(goal["target"], n.unit)} {n.unit}').classes(
                        "ph-num text-xs ph-muted")
                else:
                    ui.label(n.unit).classes("text-xs ph-muted")
        if goal and goal["enabled"] and goal["target"]:
            pct = min(total / goal["target"], 1.0)
            bad = total > goal["target"] and goal["direction"] == "max"
            fill = theme.WARN if bad else n.color
            with ui.element("div").classes("w-full").style(
                    f"height:8px;border-radius:6px;background:{theme.TRACK};overflow:hidden"):
                ui.element("div").style(
                    f"height:100%;width:{pct*100:.1f}%;background:{fill};"
                    "border-radius:6px;transition:width .3s ease")


# --- barcode scanner -----------------------------------------------------------
# Reads a product barcode with the phone's camera, using the browser's own
# BarcodeDetector (Chrome on Android has it; most desktop browsers do not), so
# there is no library to ship. The camera only works on https or localhost.
# Whatever is missing, the number under the barcode can always be typed.
_SCAN_JS = """
(async () => {
  const video = getHtmlElement(%(video)d);
  const say = (state, detail) => emitEvent('ph_scan_state', {state, detail: detail || ''});
  window.phScanStop = () => {
    const s = window.phScan; window.phScan = null;
    if (s) { s.on = false; s.stream.getTracks().forEach(t => t.stop()); }
  };
  if (!('BarcodeDetector' in window)) return say('unsupported');
  if (!navigator.mediaDevices || !window.isSecureContext) return say('insecure');
  try {
    const stream = await navigator.mediaDevices.getUserMedia(
      {video: {facingMode: {ideal: 'environment'}}, audio: false});
    video.srcObject = stream; await video.play();
    const scan = window.phScan = {stream, on: true};
    const detector = new BarcodeDetector({formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e']});
    say('scanning');
    const tick = async () => {
      if (!scan.on) return;
      try {
        const found = await detector.detect(video);
        if (found.length) { emitEvent('ph_scan_code', {code: found[0].rawValue});
                            window.phScanStop(); return; }
      } catch (e) {}
      setTimeout(tick, 200);
    };
    tick();
  } catch (e) { say('denied', String(e && e.name || e)); }
})();
"""
_SCAN_STATES = {
    "starting": "Starting the camera…",
    "scanning": "Hold the barcode in view.",
    "unsupported": "This browser cannot read barcodes with the camera. Type the "
                   "number under the barcode instead.",
    "insecure": "The camera only works on the online version (https). Type the "
                "number under the barcode instead.",
    "denied": "No access to the camera. Allow it for this site, or type the "
              "number under the barcode.",
}


def barcode_dialog(on_code) -> None:
    """Ask for a barcode, by camera or typed. ``on_code(code)`` gets the
    checked digits once; the dialog is closed by then. ``on_code`` may be a
    coroutine function."""
    from . import importer
    done = {"sent": False}
    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style("width:94vw;max-width:440px;padding:18px"):
        with ui.row().classes("items-center justify-between w-full"):
            ui.label("Scan a barcode").classes("ph-display text-2xl")
            ui.button(icon="close", on_click=lambda: close()).props(
                "flat round dense color=dark")
        video = ui.element("video").props("playsinline muted").style(
            f"width:100%;aspect-ratio:4/3;object-fit:cover;border-radius:16px;"
            f"background:{theme.TRACK};margin-top:8px")
        status = ui.label(_SCAN_STATES["starting"]).classes("ph-muted text-sm").style(
            "margin-top:8px").mark("scan-status")
        with ui.row().classes("items-center gap-2 w-full no-wrap").style(
                "margin-top:10px"):
            typed = ui.input(placeholder="or type the number").props(
                'outlined dense inputmode="numeric" aria-label="Barcode number"'
                ).classes("grow").mark("scan-typed")
            ui.button("Look up", on_click=lambda: accept(typed.value)).props(
                "flat no-caps no-wrap color=primary").style(
                "white-space:nowrap;flex:0 0 auto").mark("scan-lookup")

    def close() -> None:
        ui.run_javascript("window.phScanStop && window.phScanStop()")
        dialog.close()

    async def accept(raw) -> None:
        code = importer.clean_barcode(raw)
        if code is None:
            ui.notify("That is not a product barcode (8, 12 or 13 digits)",
                      type="warning")
            return
        if done["sent"]:
            return
        done["sent"] = True
        close()
        result = on_code(code)
        if hasattr(result, "__await__"):
            await result

    def state(e) -> None:
        video.set_visibility(e.args.get("state") in ("starting", "scanning"))
        status.set_text(_SCAN_STATES.get(e.args.get("state"), "") or status.text)

    ui.on("ph_scan_state", state)
    ui.on("ph_scan_code", lambda e: accept(e.args.get("code")))
    typed.on("keydown.enter", lambda: accept(typed.value))
    dialog.open()
    ui.run_javascript(_SCAN_JS % {"video": video.id})


# --- cards Claude writes (cards.py) --------------------------------------------------
AI_CARD_POLL_SECONDS = 4.0     # another tab is writing it: look again this often
AI_CARD_POLLS = 30             # ...for at most two minutes


@background_tasks.await_on_shutdown
async def _write_card(db, kind: str, subject: dict | None, again: bool = False):
    from nutrition import cards
    write = cards.retry if again else cards.make
    return await write(db, kind, subject=subject)


async def _card_apart_from_page(db, kind: str, subject: dict | None,
                                again: bool = False) -> dict | None:
    """Write a card in a task of its own, not in the page's: closing the app
    deletes the page after a while, and that cancels whatever the page was
    still waiting for, which left the card "pending" until it counted as
    failed. The task belongs to no page, so it runs to the end; a shutdown
    waits for it too. The page only waits for the answer (``shield``: a page
    that goes away stops waiting, the writing goes on)."""
    task = background_tasks.create(_write_card(db, kind, subject, again),
                                   name=f"ai card {kind}")
    return await asyncio.shield(task)


def photo_in_background(db, food_id: int) -> None:
    """Find a photo for a new food in a task of its own, apart from the page
    (like ``_card_apart_from_page``): the form has closed by the time it is
    ready, and closing the app must not stop it (photopick.auto_photo)."""
    from nutrition import photopick
    background_tasks.create(photopick.auto_photo(db, food_id),
                            name=f"photo for food {food_id}")


def ai_card(db, kind: str, *, title: str, writing: str, footnote: str,
            day: str | None = None, extra=None, generate: bool = True,
            style: str = "", next_time: str = "There is a new one tomorrow.",
            subject: dict | None = None, hide_label: str | None = None,
            foldable: bool = False) -> None:
    """A card Claude writes (cards.py): written in the background the first
    time the page opens while it is due, so the page never waits for it; a
    tab that finds it being written looks again for a while; a failed card
    says why and offers "Try again". Shows nothing when there is no card and
    none is due, or when it was skipped (too little data).

    ``day``: the day the card is filed under (default ``cards.key(kind)``).
    ``extra(row, hide)``: draws what a written card offers under its text (Add
    buttons); ``hide()`` puts the card away. A card marked ``dismissed``
    (``cards.mark``) is not shown again. ``generate=False`` only shows a card
    that already exists. ``subject``: what a card about one thing is about
    (an experiment, for its verdict; see ``cards.key``). ``hide_label``: give
    a written or failed card a close button (that text is its spoken name)
    that marks it ``dismissed`` and puts it away; not while it is being
    written, because the writer then stores the card's data over the mark.
    ``foldable``: a written card gets a chevron that folds it to its title
    and first line once read (and opens it again); remembered as ``folded``
    in its ``data``, so a reload keeps it folded and the next card opens."""
    from nutrition import cards

    day = day or cards.key(kind, subject=subject)
    row = cards.get(db, kind, day)
    if row is None and not (generate and cards.due(db, kind, row)):
        return
    if cards.status(row) == "skipped" or cards.data(row).get("dismissed"):
        return
    holder = ui.element("div").classes("w-full").style(style).mark(f"{kind}-card")

    def draw(current: dict | None, writing_now: bool = False) -> None:
        state = "pending" if writing_now else cards.status(current)
        holder.clear()
        if state in (None, "skipped"):
            holder.set_visibility(False)
            return
        with holder, ui.row().classes("items-start gap-3 no-wrap ph-card w-full").style(
                "padding:12px 16px"):
            ui.icon("auto_awesome").style(
                f"color:{theme.PRIMARY};font-size:22px;margin-top:1px")
            folded = (foldable and state == "done"
                      and bool(cards.data(current).get("folded")))
            with ui.column().classes("gap-0 grow").style("min-width:0"):
                ui.label(title).classes("text-sm").style("font-weight:600")
                if folded:
                    first = next((line for line in (current["text"] or "").splitlines()
                                  if line.strip()), "")
                    # max-width: a column lines its children up at the start, so
                    # without it the line is as wide as its text and runs out of
                    # the card instead of ending in "…".
                    ui.label(first).classes("ph-muted text-sm").style(
                        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"
                        "max-width:100%;cursor:pointer").on("click", lambda: fold(False)).mark(
                        f"{kind}-folded")
                elif state == "pending":
                    with ui.row().classes("items-center gap-2 no-wrap").style(
                            "margin-top:2px"):
                        ui.spinner(size="xs", color="primary")
                        ui.label(writing).classes("ph-muted text-sm")
                elif state == "done":
                    with ui.column().classes("gap-1").style("margin-top:2px").mark(
                            f"{kind}-text"):
                        for line in (current["text"] or "").splitlines():
                            if line.startswith("## "):     # a section (month in review)
                                ui.label(line[3:]).classes("text-sm").style(
                                    "font-weight:600;margin-top:10px")
                            else:
                                ui.label(line).classes("text-sm")
                    if extra is not None:
                        extra(current, lambda: holder.set_visibility(False))
                    ui.label(footnote).classes("ph-muted text-xs").style(
                        "margin-top:4px")
                else:
                    retry = cards.can_retry(db, kind, current)
                    ui.label("Could not be written"
                             + (f" ({current['text']})" if current and current["text"]
                                else "")
                             + ("." if retry else f". {next_time}")
                             ).classes("ph-muted text-sm").mark(f"{kind}-failed")
                    if retry:
                        ui.button("Try again", icon="refresh", on_click=again).props(
                            "flat dense no-caps color=primary").style(
                            "margin-top:4px;margin-left:-6px").mark(f"{kind}-retry")
            if foldable and state == "done":
                ui.button(icon="expand_more" if folded else "expand_less",
                          on_click=lambda: fold(not folded)).props(
                    'flat round dense size=sm color=dark aria-label="'
                    + ("Show the whole card" if folded else "Fold the card") + '"'
                    ).style("flex:0 0 auto;margin:-4px -8px 0 0").mark(f"{kind}-fold")
            if hide_label and state != "pending":
                ui.button(icon="close", on_click=put_away).props(
                    f'flat round dense size=sm color=dark aria-label="{hide_label}"'
                    ).style("flex:0 0 auto;margin:-4px -8px 0 0").mark(f"{kind}-hide")

    def put_away() -> None:
        cards.mark(db, kind, day, dismissed=True)
        holder.set_visibility(False)

    def fold(value: bool) -> None:
        cards.mark(db, kind, day, folded=value)
        draw(cards.get(db, kind, day))

    async def again() -> None:
        """Only on a tap; cards.retry makes sure a double tap is one call."""
        draw(None, writing_now=True)
        made = await _card_apart_from_page(db, kind, subject, again=True)
        if not holder.is_deleted:
            draw(made)

    draw(row, writing_now=row is None)

    async def write() -> None:
        made = await _card_apart_from_page(db, kind, subject)
        if not holder.is_deleted:               # still on the page
            draw(made)

    polls = {"left": AI_CARD_POLLS}

    def look_again() -> None:
        current = cards.get(db, kind, day)
        polls["left"] -= 1
        if cards.status(current) != "pending" or polls["left"] <= 0:
            poll.deactivate()
            draw(current)

    if row is None:
        ui.timer(0.1, write, once=True)
    elif cards.status(row) == "pending":        # another tab is writing it
        poll = ui.timer(AI_CARD_POLL_SECONDS, look_again)


def range_picker(ranges: list[tuple[int | None, str]], current: int | None,
                 on_pick) -> None:
    """Time ranges ("7 days" … "All time") as one segmented row the width of
    the page, so it never wraps onto a second line on a phone. ``on_pick``
    gets the range's number of days (None for all time). Marks
    ``range-<days>`` / ``range-all``."""
    buttons: dict = {}

    def pick(days: int | None) -> None:
        for d, button in buttons.items():
            on = d == days
            button.classes(remove="on", add="on" if on else "")
            button.props(f'aria-pressed={"true" if on else "false"}')
        on_pick(days)

    with ui.element("div").classes("ph-seg ph-seg-full").props(
            'role="group" aria-label="Time range"'):
        for days, label in ranges:
            on = days == current
            buttons[days] = ui.button(
                label, color=None, on_click=lambda d=days: pick(d)).props(
                f'flat no-caps dense aria-pressed={"true" if on else "false"}'
                ).classes("ph-seg-btn" + (" on" if on else "")).mark(
                f'range-{"all" if days is None else days}')


def stat_grid() -> ui.element:
    """A grid for a page's headline numbers (``stat``): two columns on a
    phone, four on a wide screen, everything aligned to the left."""
    return ui.element("div").classes("ph-stats w-full").mark("stats")


def stat(label: str, value: str, unit: str = "") -> None:
    """One headline number: the number large, its unit small beside it (so
    "11,310 kcal" never wraps), what it is underneath."""
    with ui.column().classes("ph-stat gap-0"):
        with ui.row().classes("items-baseline no-wrap").style("gap:5px"):
            ui.label(value).classes("ph-num ph-stat-value")
            if unit:
                ui.label(unit).classes("ph-muted ph-stat-unit")
        ui.label(label).classes("ph-muted ph-stat-label")
