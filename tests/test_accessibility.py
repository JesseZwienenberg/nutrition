"""Icon-only buttons have a spoken name and photos an alt text (F16)."""
from __future__ import annotations

import pytest
from nicegui import ui
from nicegui.testing import User

from nutrition.core import theme
from nutrition.pages.settings import TOPICS
from tests.scenario import day


def test_icon_buttons_get_a_label_and_keep_their_own():
    assert theme.ICON_LABELS["close"] == "Close"
    assert ui.button is theme.Button and ui.image is theme.Image


@pytest.mark.parametrize("url", ["/", "/today", "/library", "/trends", "/patterns",
                                 "/leaderboards", "/goals", "/plan", "/diary",
                                 "/alcohol", "/compare", "/weight", "/health", "/body", "/activities", "/activities/repcounter", "/sleep", "/month", "/settings", "/week", "/experiments",
                                 *(f"/settings/{topic}" for topic in TOPICS)])
async def test_every_icon_only_button_has_a_name(seeded, user: User, url):
    await user.open(url)
    client = user.client
    buttons = [e for e in client.elements.values() if isinstance(e, ui.button)]
    assert buttons
    for b in buttons:
        if not b.text and not b.default_slot.children:    # big buttons hold labels
            assert b.props.get("aria-label"), (url, b.props.get("icon"))
    for image in (e for e in client.elements.values() if isinstance(e, ui.image)):
        assert "alt" in image.props


async def test_an_explicit_label_wins(seeded, user: User):
    await user.open(f"/today/{day(1)}")
    labels = {b.props.get("aria-label") for b in user.client.elements.values()
              if isinstance(b, ui.button)}
    assert {"Add food", "Plan this day", "Previous", "Next", "Pick a day"} <= labels
