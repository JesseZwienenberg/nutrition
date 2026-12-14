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
(``photo_from_browser``) and the server crops that copy. A page may read
another website's picture only when that website allows it (CORS), so this can
fail too; the message then says to choose another photo.

The dialog (``open_crop_dialog``) lets you drag a box over the picture and
resize it from its corners — by touch or mouse — and hands the box, as fractions
of the picture's width and height, to ``crop_food_photo``.
"""
from __future__ import annotations

import base64
import io
import json

import requests
from nicegui import run, ui

from nutrition import storage
from nutrition.core import theme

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


def crop_image(data: bytes, box: Box) -> tuple[bytes, str]:
    """The part of the picture ``data`` inside ``box`` (fractions of width and
    height), as ``(bytes, extension)`` — a PNG if the picture has transparency,
    otherwise a JPEG. A phone photo's rotation is applied first, so the box
    matches what the person saw. Raises ValueError if it isn't a readable image."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    x0, y0, x1, y1 = parse_box(box)
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValueError("not a readable image") from None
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


def crop_food_photo(db: NutritionDB, food_id: int, box, data: bytes | None = None) -> str:
    """Replace the photo of food ``food_id`` by its crop to ``box``. Returns the
    new photo's name. ``data``: the photo's bytes when they were had another
    way (the browser's copy of a web photo, ``photo_from_browser``). Raises
    NotDownloaded when the photo is a web address the server couldn't
    download, and ValueError if the food has no photo that can be loaded, or
    the box or picture is unusable."""
    box = parse_box(box)
    food = db.get_food(food_id)
    if not food:
        raise ValueError("this food has no photo that can be loaded")
    path = food.get("image_path") or ""
    if data is None:
        data = load_photo(path)
    if not data:
        if path.startswith(("http://", "https://")):
            raise NotDownloaded(path)
        raise ValueError("this food has no photo that can be loaded")
    cropped, ext = crop_image(data, box)
    name = storage.photos.save(cropped, ext)
    storage.photos.adopt(name)
    db.db.execute("UPDATE foods SET image_path = ? WHERE id = ?", (name, food_id))
    return name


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


async def photo_from_browser(url: str) -> bytes | None:
    """The web photo at ``url`` as this browser gets it, for a website that
    refuses the server while the phone shows its photo fine; None when the
    browser can't have it either (the website doesn't allow other pages to
    read it, or it took too long). A photo too large for the connection to
    the browser (at most 1 MB a message) comes back smaller, as a JPEG."""
    code = _FROM_BROWSER_JS % {"url": json.dumps(url), "as_is": _SEND_AS_IS,
                               "sides": json.dumps(list(_SEND_SIDES)),
                               "limit": _SEND_LIMIT}
    try:
        answer = await ui.run_javascript(code, timeout=BROWSER_SECONDS)
    except TimeoutError:
        return None
    if not isinstance(answer, str) or not answer.startswith("data:") or "," not in answer:
        return None
    try:
        return base64.b64decode(answer.split(",", 1)[1], validate=True) or None
    except ValueError:
        return None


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
# resized, and keeps its position as fractions in window.__crop.
_JS = """
(function () {
  const stage = document.querySelector('.crop-stage');
  const sel = stage && stage.querySelector('.crop-sel');
  if (!stage || !sel) return;
  const img = stage.querySelector('img');
  const c = {x0: .1, y0: .1, x1: .9, y1: .9};
  window.__crop = c;
  const MIN = .08;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  function draw() {
    sel.style.left = c.x0 * 100 + '%'; sel.style.top = c.y0 * 100 + '%';
    sel.style.width = (c.x1 - c.x0) * 100 + '%';
    sel.style.height = (c.y1 - c.y0) * 100 + '%';
  }
  window.__cropSquare = function () {
    const w = img.clientWidth || 1, h = img.clientHeight || 1;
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
    from .ui import image_src

    src = image_src(food.get("image_path"))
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
        with ui.row().classes("w-full gap-2 justify-end").style("margin-top:8px"):
            ui.button("Cancel", on_click=dialog.close).props(
                "flat no-caps color=grey-7")
            save_btn = ui.button("Save crop", icon="check").props(
                "unelevated no-caps color=primary").mark("save-crop")

        async def save() -> None:
            box = await ui.run_javascript(
                "return window.__crop ? [window.__crop.x0, window.__crop.y0, "
                "window.__crop.x1, window.__crop.y1] : null")
            save_btn.props("loading")
            try:
                try:
                    await run.io_bound(crop_food_photo, db, food["id"], box)
                except NotDownloaded as exc:
                    # the website refuses the server: crop the browser's copy
                    data = await photo_from_browser(exc.url)
                    if not data:
                        raise
                    await run.io_bound(crop_food_photo, db, food["id"], box, data)
            except ValueError as exc:
                save_btn.props(remove="loading")
                ui.notify(f"Couldn't crop: {exc}", type="negative")
                return
            dialog.close()
            ui.notify("Photo cropped", type="positive")
            on_saved()
        save_btn.on_click(save)
    dialog.open()
    ui.timer(0.25, lambda: ui.run_javascript(_JS), once=True)
