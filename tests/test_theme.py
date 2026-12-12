"""The two palettes (nutrition/core/theme.py)."""
from __future__ import annotations

import copy
import re

import pytest
from nicegui import ui
from nicegui.testing import User

from nutrition import settings
from nutrition.core import theme
from tests.scenario import day


def test_both_palettes_define_the_same_colours():
    assert set(theme.LIGHT) == set(theme.DARK)
    for palette in theme.PALETTES.values():
        assert all(re.fullmatch(r"#[0-9a-f]{6}", v) for v in palette.values())


def test_every_variable_in_the_module_exists_in_the_palettes():
    source = open(theme.__file__, encoding="utf-8").read()
    used = set(re.findall(r"var\(--ph-([a-z0-9-]+)\)", source)) - {"accent"}
    assert used <= set(theme.LIGHT)


def test_rgba_of_a_hex_and_of_a_palette_colour():
    assert theme.rgba("#1f6f5c", .5) == "rgba(31,111,92,0.5)"
    assert theme.rgba(theme.LINE, .55) == "color-mix(in srgb, var(--ph-line) 55%, transparent)"


def test_resolve_gives_a_chart_real_colours():
    options = {"color": [theme.INK, "#e08a3c"],
               "series": [{"itemStyle": {"borderColor": theme.SURFACE,
                                         "color": theme.rgba(theme.LINE, .5)}}],
               "formatter": f"p => '<b style=\"color:{theme.MUTED}\">' + p.name"}
    light = theme.resolve({"x": [copy.deepcopy(options)]}, "light")["x"][0]
    assert light["color"] == ["#1c2321", "#e08a3c"]
    dark = theme.resolve(options, "dark")
    assert dark["color"] == ["#e6ece8", "#e08a3c"]
    assert dark["series"][0]["itemStyle"] == {"borderColor": "#19201d",
                                              "color": "rgba(42,52,48,0.5)"}
    assert "#9aa8a1" in dark["formatter"] and "--ph-" not in str(dark)


@pytest.mark.parametrize("choice", ["dark", "light", "auto"])
@pytest.mark.parametrize("url", ["/", "/trends", "/patterns"])
async def test_pages_build_in_every_palette(seeded, user: User, choice, url):
    db, _ = seeded
    import nutrition.main as main          # the app's own database object
    settings.set_value(main.db, "theme", choice)
    await user.open(url)


def test_nothing_snaps_while_scrolling():
    """Scrolling stays where you leave it: no page settles on a snap point
    by itself (Insights used to)."""
    from pathlib import Path
    package = Path(theme.__file__).resolve().parents[1]
    hits = [str(f.relative_to(package)) for f in package.rglob("*")
            if f.suffix in {".py", ".css", ".js", ".html"}
            and "scroll-snap" in f.read_text(encoding="utf-8")]
    assert hits == []


async def test_todays_ring_comes_first_on_a_phone(seeded, user: User):
    """On a phone, Home's Today card (the calorie ring) sits above the weekly
    review, the Pattern of the day and the other rows, so it shows without
    scrolling. Tests run no CSS, so this checks the pieces it rests on: the
    card is marked inside .ph-home, and the phone CSS moves it first."""
    await user.open("/")
    today = next(iter(user.find(marker="link-today").elements))
    assert "ph-home-today" in today.classes
    assert "ph-home" in today.parent_slot.parent.parent_slot.parent.classes
    phone = re.search(r"@media \(max-width:599px\) \{\s*\.ph-home > \.ph-masonry"
                      r"[^@]*", theme._CSS)
    assert phone, "the phone rules for Home are missing"
    assert "display:contents" in phone.group(0)
    assert ".ph-home .ph-home-today { order:-1; }" in phone.group(0)


async def test_plan_amounts_get_their_own_line_on_a_phone(seeded, user: User):
    """On a phone, Plan a day squeezed each food's grams and portions beside
    its name until the numbers could not be read, and a long name ran over
    them. Tests run no CSS, so this checks the pieces the layout rests on:
    each food's amounts sit together in .ph-plan-amount, which never shrinks
    on a wide screen, and the phone CSS gives them a line under the name."""
    await user.open(f"/plan/{day(0)}/planned")
    numbers = user.find(kind=ui.number).elements
    assert len(numbers) >= 4                     # two foods: grams + portions each
    for number in numbers:
        amount = number.parent_slot.parent
        assert "ph-plan-amount" in amount.classes
        assert "ph-plan-item" in amount.parent_slot.parent.classes
    assert ".ph-plan-lead, .ph-plan-amount, .ph-plan-actions { flex:0 0 auto; }" \
        in theme._CSS
    phone = re.search(r"@media \(max-width:599px\) \{\s*\.ph-plan-item[^@]*", theme._CSS)
    assert phone, "the phone rules for Plan a day are missing"
    assert '"lead name actions" "lead amount amount"' in phone.group(0)
