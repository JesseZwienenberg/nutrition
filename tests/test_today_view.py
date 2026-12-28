"""Today's logged foods as a list or as cards (the ``today_view`` setting)."""
from __future__ import annotations

from nicegui import ui
from nicegui.testing import User

from nutrition import settings
from tests.scenario import day


def _marks(user: User, marker: str) -> list:
    return list(user.find(marker=marker).elements)


async def test_today_opens_as_a_list_with_every_entry(seeded, user: User):
    db, ids = seeded
    await user.open(f"/today/{day(0)}")
    rows = db.entries_for_day(day(0), include_planned=True)
    assert rows
    for r in rows:                                   # planned ones too
        row, = _marks(user, f'entry-{r["entry_id"]}')
        assert "ph-entry-row" in row.classes
    await user.should_see(marker="add-planned")
    on, = _marks(user, "view-list")
    assert "on" in on.classes and on.props["aria-pressed"] == "true"


async def test_the_switch_gives_cards_and_is_kept(seeded, user: User):
    db, ids = seeded
    import nutrition.main as main                    # the app's own database object
    await user.open(f"/today/{day(0)}")
    user.find(marker="view-cards").click()
    await user.should_see(marker="entries-cards")
    rows = db.entries_for_day(day(0), include_planned=True)
    row, = _marks(user, f'entry-{rows[0]["entry_id"]}')
    assert "ph-card" in row.classes and "ph-entry-row" not in row.classes
    assert settings.get_all(main.db, fresh=True)["today_view"] == "cards"

    await user.open(f"/today/{day(0)}")              # another visit: still cards
    row, = _marks(user, f'entry-{rows[0]["entry_id"]}')
    assert "ph-card" in row.classes
    user.find(marker="view-list").click()
    await user.should_see(marker="entries-list")
    row, = _marks(user, f'entry-{rows[0]["entry_id"]}')
    assert "ph-entry-row" in row.classes
    assert settings.get_all(main.db, fresh=True)["today_view"] == "list"


async def test_a_list_row_opens_the_entry_like_a_card_does(seeded, user: User):
    db, ids = seeded
    eaten = [r for r in db.entries_for_day(day(0), include_planned=True)
             if not r["planned"]]
    await user.open(f"/today/{day(0)}")
    user.find(marker=f'entry-{eaten[0]["entry_id"]}').click()
    await user.should_see("Eaten at")


async def test_a_planned_row_is_marked_eaten_with_a_tap(seeded, user: User):
    db, ids = seeded
    planned = [r for r in db.entries_for_day(day(0), include_planned=True)
               if r["planned"]]
    assert planned
    await user.open(f"/today/{day(0)}")
    user.find(marker=f'entry-{planned[0]["entry_id"]}').click()
    await user.should_see("marked as eaten")
    assert not [r for r in db.entries_for_day(day(0), include_planned=True)
                if r["planned"] and r["entry_id"] == planned[0]["entry_id"]]


async def test_eaten_foods_are_listed_by_the_time_they_were_eaten(seeded, user: User):
    db, ids = seeded
    db.add_entry(day(0), ids["banana"], 120)
    eaten = [r for r in db.entries_for_day(day(0)) if not r["planned"]]
    assert len(eaten) >= 2
    first, last = eaten[0]["entry_id"], eaten[-1]["entry_id"]
    db.set_entry_time(first, "21:00")         # logged first, eaten last
    db.set_entry_time(last, "07:30")          # logged last, eaten first
    await user.open(f"/today/{day(0)}")
    for view in ("list", "cards"):
        user.find(marker=f"view-{view}").click()
        await user.should_see(marker=f"entries-{view}")
        box, = _marks(user, f"entries-{view}")
        shown = [int(m[len("entry-"):]) for el in box.descendants()
                 for m in el._markers if m.startswith("entry-")]
        assert shown[0] == last and shown[-1] == first, view


async def _open_eaten(db, user: User) -> tuple[int, ui.input, ui.time]:
    """The window of the first eaten food: its entry id, the box, the clock."""
    entry_id = next(r["entry_id"] for r in db.entries_for_day(day(0))
                    if not r["planned"])
    await user.open(f"/today/{day(0)}")
    user.find(marker=f"entry-{entry_id}").click()
    await user.should_see(marker="entry-time")
    box, = _marks(user, "entry-time")
    clock_face, = [
        e for e in box.client.elements.values() if isinstance(e, ui.time)]
    return entry_id, box, clock_face


def _time_of(db, entry_id: int) -> str | None:
    return next(r["eaten_at"] for r in db.entries_for_day(day(0))
                if r["entry_id"] == entry_id)


async def test_a_time_on_the_clock_is_kept_by_save_alone(seeded, user: User):
    """The phone's own clock kept a time to itself until "Set" (28 December)."""
    db, ids = seeded
    entry_id, box, clock_face = await _open_eaten(db, user)
    assert box.props.get("type") != "time"           # that opens the phone's own
    assert not clock_face.visible
    user.find(marker="entry-time").trigger("click")
    assert clock_face.visible
    clock_face.value = "21:05"
    assert box.value == "21:05"
    user.find(marker="entry-save").click()
    assert _time_of(db, entry_id) == "21:05"


async def test_a_time_can_be_typed_and_cleared(seeded, user: User):
    db, ids = seeded
    entry_id, box, clock_face = await _open_eaten(db, user)
    before = _time_of(db, entry_id)
    box.value = "09:3"                               # not a whole time yet
    user.find(marker="entry-save").click()
    await user.should_see("That is not a time of day")
    assert _time_of(db, entry_id) == before
    box.value = "09:30"
    assert clock_face.value == "09:30"
    user.find(marker="entry-save").click()
    assert _time_of(db, entry_id) == "09:30"

    entry_id, box, clock_face = await _open_eaten(db, user)
    box.value = None                                 # the cross
    assert clock_face.value is None
    user.find(marker="entry-save").click()
    assert _time_of(db, entry_id) is None
