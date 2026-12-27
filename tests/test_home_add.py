"""The + on Home: the add sheet for today; adding opens Today at the new line."""
from __future__ import annotations

from datetime import date


async def _add_on_home(db, ids, user) -> None:
    db.db.execute("UPDATE foods SET name = 'Speculaasje' WHERE id = ?", (ids["chicken"],))
    await user.open("/")
    user.find(marker="add-food-fab").click()
    await user.should_see("Browse all")
    user.find(marker="sheet-search").type("Speculaasje")
    await user.should_see(marker=f'sheettile-{ids["chicken"]}')
    user.find(marker=f'sheettile-{ids["chicken"]}').click()
    await user.should_see("How much?")


async def test_adding_on_home_opens_today_at_the_new_line(seeded, user):
    db, ids = seeded
    today = date.today().isoformat()
    db.add_entry(today, ids["chicken"], 50)                  # there already: not lit
    before = {r["entry_id"] for r in db.entries_for_day(today)}
    await _add_on_home(db, ids, user)
    assert user.back_history[-1] == "/"                      # nothing added: still on Home
    user.find(marker="confirm-add").click()
    await user.should_see(marker="just-added")
    assert user.back_history[-1] == "/today"
    assert len(user.find(marker="just-added").elements) == 1
    await user.should_see("Added 1 line")
    await user.should_not_see("from the chat")
    assert len(db.entries_for_day(today)) == len(before) + 1

    user.find(marker="undo").click()
    await user.should_not_see(marker="just-added")
    assert {r["entry_id"] for r in db.entries_for_day(today)} == before
