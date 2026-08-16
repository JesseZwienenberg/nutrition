"""Insights: every nutrient against its thresholds, plus a per-nutrient
breakdown of which products/meals it came from."""
from __future__ import annotations

import base64
import mimetypes
from datetime import date, datetime

import requests
from nicegui import ui

from core import config, theme

from ..db import NutritionDB, today_iso
from ..nutrients import BY_KEY, NUTRIENTS
from ..ui import portion_inputs, threshold_bar

# Validated categorical palette (see the dataviz skill) — fixed order, never
# cycled. A 7th+ contributor folds into "Other" (muted) rather than reusing
# or generating a new hue.
_PIE_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
_OTHER_COLOR = "#898781"
_MAX_SLICES = 6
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


def _icon_data_uri(image_path: str) -> str | None:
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
        if image_path in _remote_icon_cache:
            return _remote_icon_cache[image_path]
        uri = _fetch_remote_icon(image_path)
        if uri:
            _remote_icon_cache[image_path] = uri
        return uri
    path = config.IMAGES_DIR / image_path
    try:
        if not path.is_file() or path.stat().st_size > _MAX_ICON_BYTES:
            return None
        data = path.read_bytes()
    except OSError as exc:
        print(f"[insights] couldn't read local icon {image_path}: {exc}")
        return None
    mime = (_sniff_mime(data) or mimetypes.guess_type(image_path)[0]
            or "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _fetch_remote_icon(url: str) -> str | None:
    try:
        r = requests.get(url, timeout=_FETCH_TIMEOUT,
                         headers={"User-Agent": _ICON_UA})
        r.raise_for_status()
    except requests.RequestException as exc:
        print(f"[insights] couldn't fetch remote icon {url}: {exc}")
        return None
    if len(r.content) > _MAX_ICON_BYTES:
        print(f"[insights] remote icon {url} is {len(r.content)} bytes, "
              "skipping")
        return None
    mime = (_sniff_mime(r.content)
            or (r.headers.get("Content-Type", "").split(";")[0])
            or mimetypes.guess_type(url)[0] or "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(r.content).decode('ascii')}"


def _nice_date(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d:%A} {d.day} {d:%b}"


def _valid_day(day: str | None) -> str:
    if day:
        try:
            return date.fromisoformat(day).isoformat()
        except ValueError:
            pass
    return today_iso()


def _breakdown(db: NutritionDB, day: str, nutrient_key: str) -> list[dict]:
    """[{name, value, image_path}, ...] for entries that day, grouped by food
    and sorted descending, with everything past the top slots folded into
    "Other" (which carries no image)."""
    rows = db.entries_for_day(day)
    by_food: dict[int, dict] = {}
    for r in rows:
        val = r.get(nutrient_key) or 0
        if val <= 0:
            continue
        entry = by_food.setdefault(r["food_id"], {"name": r["name"], "value": 0.0,
                                                   "image_path": r["image_path"]})
        entry["value"] += val
    items = sorted(by_food.values(), key=lambda x: x["value"], reverse=True)
    if len(items) <= _MAX_SLICES:
        return items
    head, tail = items[:_MAX_SLICES], items[_MAX_SLICES:]
    head.append({"name": "Other", "value": sum(t["value"] for t in tail),
                 "image_path": ""})
    return head


# A slice gets a photo once it's this big; the photo then grows linearly with
# the slice's share, capped at 2x size once the slice reaches _ICON_MAX_SHARE.
_ICON_MIN_SHARE = 0.05
_ICON_MAX_SHARE = 0.10
_ICON_BASE_SIZE = 28


def _slice_label(value: float, grand_total: float, image_path: str) -> dict:
    """The percentage, always positioned outside with a leader line — plus a
    tiny product photo (scaled to the slice's share) above it when one loads.
    Nothing for slivers (still in the legend and tooltip)."""
    share = value / grand_total if grand_total else 0.0
    if share < _ICON_MIN_SHARE:
        return {"show": False}

    uri = _icon_data_uri(image_path) if image_path else None
    if uri:
        t = min(max((share - _ICON_MIN_SHARE) /
                    (_ICON_MAX_SHARE - _ICON_MIN_SHARE), 0.0), 1.0)
        size = round(_ICON_BASE_SIZE * (1 + t))
        return {
            "show": True, "position": "outside", "formatter": "{img|}\n{d}%",
            "fontSize": 11, "color": theme.MUTED, "align": "center",
            "rich": {"img": {"height": size, "width": size,
                             "borderRadius": round(size * 0.24),
                             "borderColor": theme.SURFACE, "borderWidth": 2,
                             "backgroundColor": {"image": uri},
                             "align": "center"}},
        }
    return {"show": True, "position": "outside", "formatter": "{d}%",
            "fontSize": 11, "color": theme.MUTED}


def render(db: NutritionDB, day: str | None = None) -> None:
    day = _valid_day(day)
    totals = db.totals_for_day(day)
    goals = db.goals()

    # Each figure below is a snap point: scrolling past the midpoint of one
    # smoothly settles on the next, and back up settles on the previous.
    # "proximity" rather than "mandatory" — the page's header (title, Back
    # button) sits above the first snap point, and mandatory snapping would
    # yank the scroll straight back down to it, making the header unreachable.
    ui.add_head_html("""<style>
        html { scroll-snap-type: y proximity; }
        .insights-snap { scroll-snap-align: center; }
    </style>""")

    with theme.page_shell(_nice_date(day), subtitle="Insights", active="today"):
        ui.button("Back", icon="arrow_back", on_click=lambda: (
            ui.navigate.to(f"/today/{day}"))).props(
            "flat no-caps dense color=dark").style(
            "margin-bottom:6px;padding-left:0")

        with ui.column().classes("w-full gap-3 insights-snap"):
            ui.label("Nutrients vs. thresholds").classes("ph-display text-xl")
            with theme.card(pad=20, cls="w-full"):
                foods = db.foods()
                by_id = {f["id"]: f for f in foods}
                food_options = {f["id"]: f'{f["name"]}'
                                f'{" (meal)" if f["is_meal"] else ""}'
                               for f in foods}
                preview = {"food_id": None, "grams": 100.0}

                def preview_for(key: str) -> float | None:
                    food = by_id.get(preview["food_id"])
                    if not food:
                        return None
                    return totals[key] + food[key] * preview["grams"] / 100.0

                def draw_bars() -> None:
                    bars.clear()
                    with bars:
                        for n in NUTRIENTS:
                            threshold_bar(n.key, totals[n.key], goals.get(n.key),
                                         preview_total=preview_for(n.key))

                def draw_amount() -> None:
                    amount_holder.clear()
                    food = by_id.get(preview["food_id"])
                    if not food:
                        return
                    with amount_holder:
                        def on_grams(v: float) -> None:
                            preview["grams"] = v
                            draw_bars()
                        portion_inputs(food["serving_grams"], preview["grams"],
                                       on_grams)

                def on_pick(e) -> None:
                    preview["food_id"] = e.value
                    food = by_id.get(e.value)
                    preview["grams"] = float(food["serving_grams"] or 100) \
                        if food else 100.0
                    draw_amount()
                    draw_bars()

                with ui.row().classes("items-end gap-2 w-full").style(
                        "flex-wrap:wrap;margin-bottom:14px"):
                    picker = ui.select(
                        food_options, label="Preview adding a food",
                        with_input=True, clearable=True).props(
                        "outlined dense").classes("grow").style(
                        "min-width:200px")
                    picker.on_value_change(on_pick)
                    amount_holder = ui.row().classes("items-end gap-2")

                bars = ui.column().classes("w-full gap-4")
                draw_bars()

        with ui.column().classes("w-full gap-3 insights-snap").style(
                "margin-top:22px"):
            ui.label("Where it came from").classes("ph-display text-xl")
            with theme.card(pad=20, cls="w-full"):
                state = {"nutrient": "energy_kcal"}
                with ui.row().classes("w-full gap-6 items-start").style(
                        "flex-wrap:wrap"):
                    nutrient_list = ui.column().classes("gap-1").style(
                        "flex:0 0 170px;min-width:150px")
                    chart_holder = ui.column().classes("items-center").style(
                        "flex:1 1 600px;min-width:380px")

                def select_nutrient(key: str) -> None:
                    state["nutrient"] = key
                    draw_list()
                    draw_chart()

                def draw_list() -> None:
                    nutrient_list.clear()
                    with nutrient_list:
                        for n in NUTRIENTS:
                            active = n.key == state["nutrient"]
                            with ui.row().classes(
                                    "items-center gap-2 w-full no-wrap").style(
                                    "cursor:pointer;padding:7px 10px;"
                                    "border-radius:10px;"
                                    f"background:{theme.PRIMARY_SOFT if active else 'transparent'}"
                                    ).on("click", lambda k=n.key: select_nutrient(k)):
                                ui.element("div").style(
                                    f"width:8px;height:8px;border-radius:50%;"
                                    f"background:{n.color};flex:0 0 auto")
                                ui.label(n.label).classes(
                                    f'text-sm{" font-medium" if active else ""}'
                                    ).style(
                                    f"color:{theme.PRIMARY if active else theme.INK}")

                def draw_chart() -> None:
                    chart_holder.clear()
                    n = BY_KEY[state["nutrient"]]
                    data = _breakdown(db, day, n.key)
                    with chart_holder:
                        if not data:
                            with ui.column().classes(
                                    "items-center w-full gap-2").style(
                                    "padding:60px 0"):
                                ui.icon("pie_chart").classes("text-5xl").style(
                                    f"color:{theme.LINE}")
                                ui.label(f'Nothing logged with {n.label.lower()} '
                                         "today").classes("ph-muted text-sm")
                            return
                        colors = _PIE_COLORS[:max(0, len(data) - (
                            1 if data[-1]["name"] == "Other" else 0))]
                        if data[-1]["name"] == "Other":
                            colors = colors + [_OTHER_COLOR]
                        grand_total = sum(d["value"] for d in data) or 1.0
                        points = [{"name": d["name"], "value": round(d["value"], 1),
                                  "label": _slice_label(d["value"], grand_total,
                                                        d["image_path"])}
                                 for d in data]
                        ui.echart({
                            "tooltip": {"trigger": "item",
                                       "formatter": "{b}: " + "{c}" + f' {n.unit}'
                                                     " ({d}%)"},
                            "legend": {"orient": "vertical", "right": 8,
                                      "top": "middle", "type": "scroll",
                                      "textStyle": {"fontSize": 12}},
                            "color": colors,
                            "series": [{
                                "type": "pie", "radius": ["20%", "62%"],
                                "center": ["42%", "50%"],
                                "avoidLabelOverlap": True,
                                "itemStyle": {"borderColor": theme.SURFACE,
                                             "borderWidth": 2},
                                "labelLine": {"length": 10, "length2": 8},
                                "data": points,
                            }],
                        }).classes("w-full").style(
                            "height:750px;max-width:1200px")
                draw_list()
                draw_chart()
