"""Crop a food's photo.

The cropping itself is done on the server with Pillow (``crop_image``), so it
works for every kind of photo: one taken with the camera, one uploaded, or one
added as a web address (the server downloads it, so the browser's cross-site
rules for pictures never get in the way). The cropped picture is saved as a new
photo and replaces the food's old one; the old file is left alone, since another
food (a copied variation) may still use it.

Some websites refuse the server's download while the phone shows their photo
fine (a store's photo that stayed a web address because the download failed
when it was saved). Then the browser fetches the photo itself
(``ui.photo_from_browser``) and the server crops that copy. A page may read
another website's picture only when that website allows it (CORS), so this can
fail too; the message then says to choose another photo.

The dialog (``open_crop_dialog``) lets you drag a box over the picture and
resize it from its corners — by touch or mouse — and turn the picture a quarter
to the right with **Rotate** (the box turns along, so it stays on the same
part). It hands the box, as fractions of the turned picture's width and height,
and the number of quarter turns to ``crop_food_photo``. In a form, where the
photo belongs to no saved food yet, ``open_crop_picked`` shows the same dialog
and writes the crop like an upload (``crop_picked_photo``).
"""
from __future__ import annotations

import io
from uuid import uuid4

import requests
from nicegui import run, ui

from nutrition import storage
from nutrition.core import config, theme

from .db import NutritionDB, local_image_filename

MAX_DOWNLOAD_BYTES = 15_000_000
_FETCH_TIMEOUT = 8
_UA = "PersonalHub-Nutrition/0.1 (personal project)"

Box = tuple[float, float, float, float]  # left, top, right, bottom as 0..1


def parse_box(raw) -> Box:
    """A crop box from the four numbers the browser sends, clamped to the
    picture. Raises ValueError for anything that isn't a real, non-empty box."""
    try:
        x0, y0, x1, y1 = (float(v) for v in raw)
    except (TypeError, ValueError):
        raise ValueError("crop box must be four numbers") from None
    x0, x1 = max(0.0, min(x0, 1.0)), max(0.0, min(x1, 1.0))
    y0, y1 = max(0.0, min(y0, 1.0)), max(0.0, min(y1, 1.0))
    if x1 <= x0 or y1 <= y0:
        raise ValueError("crop box is empty")
    return x0, y0, x1, y1


def parse_turns(raw) -> int:
    """Quarter turns to the right (clockwise) from what the browser sends, as
    0–3: four turns are none, -1 is three. Raises ValueError for anything that
    isn't a whole number."""
    if isinstance(raw, bool) or (isinstance(raw, float) and not raw.is_integer()):
        raise ValueError("rotation must be a whole number of quarter turns")
    try:
        return int(raw) % 4
    except (TypeError, ValueError):
        raise ValueError("rotation must be a whole number of quarter turns") from None


def crop_image(data: bytes, box: Box, turns: int = 0) -> tuple[bytes, str]:
    """The part of the picture ``data`` inside ``box`` (fractions of width and
    height), as ``(bytes, extension)`` — a PNG if the picture has transparency,
    otherwise a JPEG. A phone photo's rotation is applied first, then ``turns``
    quarter turns to the right, so the box matches what the person saw. Raises
    ValueError if it isn't a readable image."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    x0, y0, x1, y1 = parse_box(box)
    turns = parse_turns(turns)
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValueError("not a readable image") from None
    if turns:   # Pillow's ROTATE_* turn to the left
        img = img.transpose({1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180,
                             3: Image.Transpose.ROTATE_90}[turns])
    w, h = img.size
    left, top = int(round(x0 * w)), int(round(y0 * h))
    right, bottom = int(round(x1 * w)), int(round(y1 * h))
    right, bottom = max(right, left + 1), max(bottom, top + 1)
    out = img.crop((left, top, min(right, w), min(bottom, h)))
    buf = io.BytesIO()
    if "A" in out.getbands() or "transparency" in out.info:
        out.convert("RGBA").save(buf, "PNG")
        return buf.getvalue(), ".png"
    out.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue(), ".jpg"


def load_photo(image_path: str) -> bytes | None:
    """The bytes of a food's photo — from our own storage, or downloaded when it
    is a web address — or None if it can't be had."""
    if not image_path:
        return None
    if image_path.startswith(("http://", "https://")):
        image_path = local_image_filename(image_path) or image_path
    if image_path.startswith(("http://", "https://")):
        try:
            r = requests.get(image_path, timeout=_FETCH_TIMEOUT,
                             headers={"User-Agent": _UA})
            r.raise_for_status()
        except requests.RequestException as exc:
            print(f"[nutrition] couldn't download photo {image_path}: {exc}")
            return None
        return r.content if len(r.content) <= MAX_DOWNLOAD_BYTES else None
    found = storage.photos.read(image_path)
    return found[0] if found else None


class NotDownloaded(ValueError):
    """The food's photo is a web address the server could not download."""

    def __init__(self, url: str):
        super().__init__("the app couldn't get a copy of this photo from the website "
                         "it's on. Choose another photo, then crop that one.")
        self.url = url


def _crop_path(path: str, box, data: bytes | None, turns: int) -> tuple[bytes, str]:
    """The photo ``path`` (or ``data``, its bytes had another way) turned and
    cropped, as ``(bytes, extension)``. Raises like ``crop_food_photo``."""
    box = parse_box(box)
    turns = parse_turns(turns)
    if data is None:
        data = load_photo(path)
    if not data:
        if path.startswith(("http://", "https://")):
            raise NotDownloaded(path)
        raise ValueError("this food has no photo that can be loaded")
    return crop_image(data, box, turns)


def crop_picked_photo(image_path: str, box, data: bytes | None = None,
                      turns: int = 0) -> str:
    """Crop a photo that is only picked in a form so far. The crop is written
    to the photo folder like an upload, so saving the form keeps it and
    cancelling changes nothing. Returns its name; raises like
    ``crop_food_photo``."""
    cropped, ext = _crop_path(image_path, box, data, turns)
    name = f"{uuid4().hex}{ext}"
    config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    (config.IMAGES_DIR / name).write_bytes(cropped)
    return name


def crop_food_photo(db: NutritionDB, food_id: int, box, data: bytes | None = None,
                    turns: int = 0) -> str:
    """Replace the photo of food ``food_id`` by its crop to ``box``, after
    ``turns`` quarter turns to the right. Returns the new photo's name.
    ``data``: the photo's bytes when they were had another way (the browser's
    copy of a web photo, ``ui.photo_from_browser``). Raises NotDownloaded when
    the photo is a web address the server couldn't download, and ValueError if
    the food has no photo that can be loaded, or the box, turns or picture is
    unusable."""
    food = db.get_food(food_id)
    if not food:
        raise ValueError("this food has no photo that can be loaded")
    cropped, ext = _crop_path(food.get("image_path") or "", box, data, turns)
    name = storage.photos.save(cropped, ext)
    storage.photos.adopt(name)
    db.db.execute("UPDATE foods SET image_path = ? WHERE id = ?", (name, food_id))
    return name


# --- the dialog -------------------------------------------------------------
_CSS = """
.crop-stage { position:relative; display:inline-block; max-width:100%;
  line-height:0; touch-action:none; user-select:none; }
.crop-stage img { display:block; max-width:100%; max-height:58vh;
  width:auto; height:auto; pointer-events:none; }
.crop-sel { position:absolute; border:2px solid #fff; cursor:move;
  box-shadow:0 0 0 9999px rgba(0,0,0,.55); touch-action:none; }
.crop-h { position:absolute; width:30px; height:30px; touch-action:none; }
.crop-h::after { content:''; position:absolute; width:16px; height:16px;
  background:#fff; border-radius:50%; box-shadow:0 0 0 1px rgba(0,0,0,.4); }
.crop-h-tl { left:-15px; top:-15px; cursor:nwse-resize; }
.crop-h-tr { right:-15px; top:-15px; cursor:nesw-resize; }
.crop-h-bl { left:-15px; bottom:-15px; cursor:nesw-resize; }
.crop-h-br { right:-15px; bottom:-15px; cursor:nwse-resize; }
.crop-h::after { left:7px; top:7px; }
"""

# Runs in the browser once the dialog is open: lets the box be dragged and
# resized, and keeps its position as fractions in window.__crop, with the
# quarter turns to the right in window.__crop.turns. Turned sideways, the
# picture is sized here (CSS can't: a rotation doesn't change the layout).
_JS = """
(function () {
  const stage = document.querySelector('.crop-stage');
  const sel = stage && stage.querySelector('.crop-sel');
  if (!stage || !sel) return;
  const img = stage.querySelector('img');
  const c = {x0: .1, y0: .1, x1: .9, y1: .9, turns: 0};
  window.__crop = c;
  const MIN = .08;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  function draw() {
    sel.style.left = c.x0 * 100 + '%'; sel.style.top = c.y0 * 100 + '%';
    sel.style.width = (c.x1 - c.x0) * 100 + '%';
    sel.style.height = (c.y1 - c.y0) * 100 + '%';
  }
  function layout() {
    if (c.turns % 2 === 0) {   // upright or upside down: the stylesheet sizes it
      img.style.cssText = c.turns ? 'transform:rotate(180deg)' : '';
      stage.style.width = stage.style.height = '';
      return;
    }
    const nw = img.naturalWidth, nh = img.naturalHeight;
    if (!nw || !nh) return;    // not loaded yet: its load event comes back here
    const box = stage.parentElement, cs = getComputedStyle(box);
    const room = box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const s = Math.min(1, room / nh, window.innerHeight * .58 / nw);
    const w = nw * s, h = nh * s;   // the picture's own size; on screen h wide, w tall
    stage.style.width = h + 'px'; stage.style.height = w + 'px';
    img.style.cssText = 'position:absolute;left:50%;top:50%;max-width:none;'
      + 'max-height:none;width:' + w + 'px;height:' + h + 'px;'
      + 'transform:translate(-50%,-50%) rotate(' + c.turns * 90 + 'deg)';
  }
  img.addEventListener('load', layout);
  function resized() {
    if (!stage.isConnected) { window.removeEventListener('resize', resized); return; }
    layout();
  }
  window.addEventListener('resize', resized);
  window.__cropRotate = function () {   // a quarter to the right, the box along with it
    const o = Object.assign({}, c);
    c.x0 = 1 - o.y1; c.x1 = 1 - o.y0; c.y0 = o.x0; c.y1 = o.x1;
    c.turns = (o.turns + 1) % 4;
    layout(); draw();
  };
  window.__cropSquare = function () {
    const w = stage.clientWidth || 1, h = stage.clientHeight || 1;
    const side = Math.min(w, h);
    const fw = side / w, fh = side / h;
    c.x0 = (1 - fw) / 2; c.x1 = c.x0 + fw; c.y0 = (1 - fh) / 2; c.y1 = c.y0 + fh;
    draw();
  };
  window.__cropAll = function () { c.x0 = 0; c.y0 = 0; c.x1 = 1; c.y1 = 1; draw(); };
  function pt(e) {
    const r = stage.getBoundingClientRect();
    return {x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height};
  }
  let drag = null;
  sel.addEventListener('pointerdown', function (e) {
    const cl = [...e.target.classList].find(x => x.startsWith('crop-h-'));
    drag = {h: cl ? cl.slice(7) : 'move', p: pt(e), o: Object.assign({}, c)};
    sel.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  sel.addEventListener('pointermove', function (e) {
    if (!drag) return;
    const p = pt(e), dx = p.x - drag.p.x, dy = p.y - drag.p.y, o = drag.o;
    if (drag.h === 'move') {
      const w = o.x1 - o.x0, h = o.y1 - o.y0;
      c.x0 = clamp(o.x0 + dx, 0, 1 - w); c.y0 = clamp(o.y0 + dy, 0, 1 - h);
      c.x1 = c.x0 + w; c.y1 = c.y0 + h;
    } else {
      if (drag.h.includes('l')) c.x0 = clamp(o.x0 + dx, 0, o.x1 - MIN);
      if (drag.h.includes('r')) c.x1 = clamp(o.x1 + dx, o.x0 + MIN, 1);
      if (drag.h.includes('t')) c.y0 = clamp(o.y0 + dy, 0, o.y1 - MIN);
      if (drag.h.includes('b')) c.y1 = clamp(o.y1 + dy, o.y0 + MIN, 1);
    }
    draw();
  });
  const end = () => { drag = null; };
  sel.addEventListener('pointerup', end);
  sel.addEventListener('pointercancel', end);
  draw();
})();
"""


def open_crop_dialog(db: NutritionDB, food: dict, on_saved) -> None:
    """A dialog to crop ``food``'s photo; ``on_saved()`` runs after it was saved."""
    _crop_dialog(food.get("image_path") or "",
                 lambda box, data, turns: crop_food_photo(db, food["id"], box, data, turns),
                 lambda _name: on_saved())


def open_crop_picked(image_path: str, on_cropped) -> None:
    """The same dialog for a photo picked in a form that is not saved yet;
    ``on_cropped(name)`` gets the crop, stored like an upload."""
    _crop_dialog(image_path,
                 lambda box, data, turns: crop_picked_photo(image_path, box, data, turns),
                 on_cropped)


def _crop_dialog(image_path: str, crop, on_saved) -> None:
    """The crop dialog for ``image_path``. ``crop(box, data, turns)`` makes and
    stores the crop, in a thread, and returns its name for ``on_saved(name)``."""
    from .ui import image_src, photo_from_browser

    src = image_src(image_path)
    if not src:
        ui.notify("This food has no photo to crop", type="warning")
        return
    ui.add_css(_CSS)
    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style(
            "width:94vw;max-width:560px;max-height:92vh;overflow-y:auto;padding:16px"):
        with ui.row().classes("items-center justify-between w-full no-wrap"):
            ui.label("Crop photo").classes("ph-display text-xl")
            ui.button(icon="close", on_click=dialog.close).props(
                "flat round dense color=dark")
        ui.label("Drag the box, or its corners, over the part you want to keep."
                 ).classes("ph-muted text-xs")
        with ui.element("div").style(
                "display:flex;justify-content:center;margin:12px 0;"
                "background:#111;border-radius:12px;padding:8px"):
            with ui.element("div").classes("crop-stage"):
                ui.element("img").props(f'src="{src}" alt=""')
                with ui.element("div").classes("crop-sel"):
                    for corner in ("tl", "tr", "bl", "br"):
                        ui.element("div").classes(f"crop-h crop-h-{corner}")
        with ui.row().classes("items-center gap-2 w-full"):
            ui.button("Square", icon="crop_square", on_click=lambda: ui.run_javascript(
                "window.__cropSquare && window.__cropSquare()")).props(
                "flat no-caps dense color=primary")
            ui.button("Whole photo", icon="fullscreen", on_click=lambda: ui.run_javascript(
                "window.__cropAll && window.__cropAll()")).props(
                "flat no-caps dense color=primary")
            ui.button("Rotate", icon="rotate_right", on_click=lambda: ui.run_javascript(
                "window.__cropRotate && window.__cropRotate()")).props(
                "flat no-caps dense color=primary").mark("crop-rotate")
        with ui.row().classes("w-full gap-2 justify-end").style("margin-top:8px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            save_btn = ui.button("Save crop", icon="check").props(
                "unelevated no-caps color=primary").mark("save-crop")

        async def save() -> None:
            box = await ui.run_javascript(
                "return window.__crop ? [window.__crop.x0, window.__crop.y0, "
                "window.__crop.x1, window.__crop.y1, window.__crop.turns || 0] : null")
            turns = 0
            if isinstance(box, (list, tuple)) and len(box) == 5:
                box, turns = box[:4], box[4]
            save_btn.props("loading")
            try:
                try:
                    name = await run.io_bound(crop, box, None, turns)
                except NotDownloaded as exc:
                    # the website refuses the server: crop the browser's copy
                    data = await photo_from_browser(exc.url)
                    if not data:
                        raise
                    name = await run.io_bound(crop, box, data, turns)
            except ValueError as exc:
                save_btn.props(remove="loading")
                ui.notify(f"Couldn't crop: {exc}", type="negative")
                return
            dialog.close()
            ui.notify("Photo cropped", type="positive")
            on_saved(name)
        save_btn.on_click(save)
    dialog.open()
    ui.timer(0.25, lambda: ui.run_javascript(_JS), once=True)
