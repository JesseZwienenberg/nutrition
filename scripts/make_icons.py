"""Draw the app's icon files in nutrition/static/ from nutrition/logo.py.

    python scripts/make_icons.py

Run it after changing the logo, and commit the PNGs. Pillow only (already a
dependency): each icon is drawn four times too large and scaled down, which
smooths the edges.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nutrition import logo  # noqa: E402

STATIC = Path(__file__).resolve().parent.parent / "nutrition" / "static"
SUPER = 4          # drawn this many times larger, then scaled down
STEPS = 48         # points per curve


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(top: str, under: str, alpha: float) -> tuple[int, int, int]:
    a, b = _rgb(top), _rgb(under)
    return tuple(round(x * alpha + y * (1 - alpha)) for x, y in zip(a, b))


def heart_points() -> list[tuple[float, float]]:
    """The heart's outline as points (the path is only M, C and Z)."""
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", logo.HEART)]
    assert set(re.findall(r"[A-Za-z]", logo.HEART)) == {"M", "C", "Z"}
    x, y = numbers[0], numbers[1]
    points = [(x, y)]
    rest = numbers[2:]
    for i in range(0, len(rest), 6):
        x1, y1, x2, y2, x3, y3 = rest[i:i + 6]
        for step in range(1, STEPS + 1):
            t = step / STEPS
            u = 1 - t
            points.append((u**3 * x + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3,
                           u**3 * y + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3))
        x, y = x3, y3
    return points


def draw(size: int, *, rounded: bool, edge: bool, scale: float = 1.0,
         opaque: bool = False) -> Image.Image:
    big = size * SUPER
    k = big / logo.BOX
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    tile = _rgb(logo.TILE)
    if rounded:
        pen.rounded_rectangle((3 * k, 3 * k, big - 3 * k, big - 3 * k),
                              radius=logo.RADIUS * k, fill=tile,
                              outline=_rgb(logo.EDGE) if edge else None,
                              width=round(6 * k) if edge else 0)
    else:
        pen.rectangle((0, 0, big, big), fill=tile)
    outline = heart_points()
    for i, (x, y, s) in enumerate(logo.hearts(scale)):
        shape = [((x + px * s) * k, (y + py * s) * k) for px, py in outline]
        if i < 2:
            pen.polygon(shape, fill=_rgb(logo.MARK))
            continue
        pen.polygon(shape, fill=_mix(logo.MARK, logo.TILE, logo.EMPTY))
        half = Image.new("L", (big, big), 0)
        ImageDraw.Draw(half).polygon(shape, fill=255)
        middle = round((x + 50 * s) * k)
        half.paste(0, (middle, 0, big, big))
        image.paste(Image.new("RGBA", (big, big), _rgb(logo.MARK) + (255,)), (0, 0), half)
    small = image.resize((size, size), Image.LANCZOS)
    return small.convert("RGB") if opaque else small


def main() -> None:
    # the home screen and the startup screen: a rounded tile with a thin edge
    draw(512, rounded=True, edge=True).save(STATIC / "icon-512.png")
    draw(192, rounded=True, edge=True).save(STATIC / "icon-192.png")
    # Android cuts this one to its own shape: the whole square dark, the
    # hearts well inside the middle circle
    draw(512, rounded=False, edge=False, scale=.8).save(STATIC / "icon-maskable-512.png")
    # iPhones round the corners themselves and want no transparency
    draw(180, rounded=False, edge=False, scale=.9, opaque=True).save(STATIC / "apple-touch-icon.png")
    # the browser tab
    draw(64, rounded=True, edge=False, scale=1.08).save(STATIC / "favicon.png")
    print("icons written to", STATIC)


if __name__ == "__main__":
    main()
