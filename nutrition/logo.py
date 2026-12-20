"""The app's logo (Healthbar, 20 December 2026): three hearts, the last one
half full, in mint on the dark tile, in both palettes.

One drawing for everything: ``svg`` is the badge in the page header
(``theme.logo``), and ``scripts/make_icons.py`` draws the icon files in
``static/`` (home screen, startup screen, browser tab) from the same numbers.
Pure: no UI, no database.
"""
from __future__ import annotations

# The dark palette's own colours (tests/test_install.py checks they still are)
TILE = "#0b0d0c"   # theme.DARK["back-1"]
MARK = "#5be3a4"   # theme.DARK["primary"]
EDGE = "#232a26"   # theme.DARK["line"]
EMPTY = 0.2        # how much of the mint the empty half of the last heart has

# One heart in a 100 × 90 box; the logo is drawn in a 512 × 512 box.
HEART = ("M50 88 C20 66 2 50 2 30 C2 14 14 2 29 2 C39 2 46 8 50 15 "
         "C54 8 61 2 71 2 C86 2 98 14 98 30 C98 50 80 66 50 88 Z")
HEART_W, GAP, BOX, RADIUS = 114, 14, 512, 112


def hearts(scale: float = 1.0) -> list[tuple[float, float, float]]:
    """Where the three hearts go in the 512 box: (left, top, scale of the
    100-wide heart) each. ``scale`` below 1 shrinks the row around the middle,
    for icons that the phone cuts into a circle."""
    w, gap = HEART_W * scale, GAP * scale
    s = w / 100
    left = (BOX - (3 * w + 2 * gap)) / 2
    top = BOX / 2 - 45 * s
    return [(left + i * (w + gap), top, s) for i in range(3)]


def svg(size: int, *, edge: str | None = EDGE, scale: float = 1.0,
        uid: str = "hb") -> str:
    """The logo as an inline SVG of ``size`` pixels: a rounded dark tile, a
    thin ``edge`` around it (None for none; a CSS colour such as a palette
    variable works too) and the hearts."""
    stroke = f' stroke="{edge}" stroke-width="6"' if edge else ""
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
             f'viewBox="0 0 {BOX} {BOX}" aria-hidden="true" focusable="false">',
             f'<defs><clipPath id="{uid}-half"><rect x="0" y="0" width="50" height="100"/>'
             '</clipPath></defs>',
             f'<rect x="3" y="3" width="{BOX - 6}" height="{BOX - 6}" rx="{RADIUS}" '
             f'fill="{TILE}"{stroke}/>']
    for i, (x, y, s) in enumerate(hearts(scale)):
        if i < 2:
            body = f'<path d="{HEART}" fill="{MARK}"/>'
        else:
            body = (f'<path d="{HEART}" fill="{MARK}" fill-opacity="{EMPTY}"/>'
                    f'<path d="{HEART}" fill="{MARK}" clip-path="url(#{uid}-half)"/>')
        parts.append(f'<g transform="translate({x:.2f} {y:.2f}) scale({s:.4f})">{body}</g>')
    parts.append("</svg>")
    return "".join(parts)
