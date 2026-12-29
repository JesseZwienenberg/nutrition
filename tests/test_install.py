"""Installing the app on a phone: the manifest and its icons (N4)."""
from __future__ import annotations

from pathlib import Path

from nicegui.testing import User

from nutrition.core import theme

STATIC = Path(__file__).parent.parent / "nutrition" / "static"


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


async def test_the_manifest_lists_icons_that_exist_in_the_stated_size(db, user: User):
    await user.open("/settings")
    from nutrition import main
    manifest = main.MANIFEST
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/quick/"
    assert manifest["id"] == "/today"       # else phones take it for another app
    assert {"192x192", "512x512"} <= {i["sizes"] for i in manifest["icons"]}
    assert any(i.get("purpose") == "maskable" for i in manifest["icons"])
    for icon in manifest["icons"]:
        path = STATIC / icon["src"].removeprefix("/static/")
        w, h = _png_size(path)
        assert icon["sizes"] == f"{w}x{h}", icon
    assert _png_size(STATIC / "apple-touch-icon.png") == (180, 180)
    paths = {getattr(r, "path", None) for r in main.app.routes}
    assert "/manifest.webmanifest" in paths
    assert main.manifest().media_type == "application/manifest+json"


async def test_the_startup_screen_is_dark(db, user: User):
    """The phone paints the manifest's background_color while the app starts;
    white was too bright in the dark (20 December)."""
    await user.open("/today")
    from nutrition import main
    assert main.MANIFEST["background_color"] == theme.DARK["back-1"]
    assert main.MANIFEST["theme_color"] == theme.DARK["back-1"]


async def test_the_name_and_the_logo(db, user: User):
    """Healthbar (20 December): the name on the home screen and the startup
    screen, and a logo drawn in the dark palette's own colours."""
    await user.open("/today")
    from nutrition import logo, main
    assert main.MANIFEST["name"] == main.MANIFEST["short_name"] == "Healthbar"
    assert (logo.TILE, logo.MARK, logo.EDGE) == (
        theme.DARK["back-1"], theme.DARK["primary"], theme.DARK["line"])
    drawing = logo.svg(34)
    assert drawing.count("<path") == 4          # two hearts, the third in two parts
    assert 'aria-hidden="true"' in drawing
    for x, y, s in logo.hearts() + logo.hearts(.8):  # inside the tile, with room
        assert 40 < x and x + 100 * s < logo.BOX - 40 and 0 < y < logo.BOX / 2


async def test_the_header_shows_the_name_and_hearts(db, user: User):
    await user.open("/")
    badge, = user.find(marker="logo").elements
    await user.should_see("Healthbar")
    assert "Nutrition" not in [e.text for e in badge.descendants() if hasattr(e, "text")]
