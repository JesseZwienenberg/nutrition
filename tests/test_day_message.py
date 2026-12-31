"""The green message after something went to a day: a tap on it opens that day."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, timedelta

import pytest
from nicegui import ui as nicegui_ui
from nicegui.testing import User
from nicegui.testing.user_interaction import UserInteraction

from nutrition.core import theme

TODAY = date.today()


@pytest.fixture
def sent(monkeypatch) -> list[tuple[str, dict]]:
    """Every message shown, with its options."""
    seen = []
    real = nicegui_ui.notify

    def notify(message, **options):
        seen.append((message, options))
        real(message, **options)
    monkeypatch.setattr(nicegui_ui, "notify", notify)
    return seen


@pytest.mark.parametrize("button, word", [("Copy to another day", "Copied"),
                                          ("Move to another day", "Moved")])
async def test_copy_and_move_name_the_day_they_went_to(seeded, user: User, sent,
                                                       monkeypatch, button, word):
    from nutrition.pages import today
    db, ids = seeded
    source = (TODAY - timedelta(days=1)).isoformat()
    entry = db.add_entry(source, ids["chicken"], 123)
    monkeypatch.setattr(today, "open_day_picker",
                        lambda _db, _day, on_pick: on_pick(TODAY.isoformat()))
    await user.open(f"/today/{source}")
    user.find(marker=f"entry-{entry}").click()
    await user.should_see("Eaten at")
    tap, = [b for b in user.find(kind=nicegui_ui.button).elements
            if b.props.get("aria-label") == button]
    UserInteraction(user, {tap}, None).click()
    await user.should_see(f"{word} to today")
    options = dict(sent)[f"{word} to today"]
    assert options["type"] == "positive"
    assert options["attrs"]["data-ph-day"] == TODAY.isoformat()
    assert 123 in [r["grams"] for r in db.entries_for_day(TODAY.isoformat())]


async def test_log_today_on_a_foods_page_names_today(seeded, user: User, sent):
    _, ids = seeded
    await user.open(f'/food/{ids["chicken"]}')
    user.find(marker="food-log-today").click()
    await user.should_see("Log today")
    user.find(marker="log-today-add").click()
    await user.should_see("to today")
    (_, options), = [s for s in sent if s[0].endswith("to today")]
    assert options["attrs"]["data-ph-day"] == TODAY.isoformat()


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_only_a_message_with_a_day_opens_one():
    script = theme._DAY_MESSAGE_SCRIPT.removeprefix("<script>").removesuffix("</script>")
    out = subprocess.run(["node", "-e", """
let tap; const location = {href: 'here'}, went = [];
const document = {addEventListener: (_n, f) => { tap = f; }};
""" + script + """
for (const day of [null, '2026-12-31']) {
  location.href = 'here';
  tap({target: {closest: () => day && {getAttribute: () => day}}});
  went.push(location.href);
}
console.log(JSON.stringify(went));"""], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == ["here", "/today/2026-12-31"]
