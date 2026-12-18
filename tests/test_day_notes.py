"""The note you can attach to a day on the Today page."""
from __future__ import annotations

from nicegui.testing import User

from nutrition import day_notes
from tests.scenario import day


def test_a_day_without_a_note_has_an_empty_one(db):
    assert day_notes.get_note(db, day(2)) == ""


def test_a_note_is_saved_per_day(db):
    day_notes.set_note(db, day(1), "Snickers around 15:00")
    day_notes.set_note(db, day(2), "Dinner at Marco's")
    assert day_notes.get_note(db, day(1)) == "Snickers around 15:00"
    assert day_notes.get_note(db, day(2)) == "Dinner at Marco's"
    assert day_notes.get_note(db, day(3)) == ""


def test_saving_again_replaces_the_note(db):
    day_notes.set_note(db, day(1), "first")
    day_notes.set_note(db, day(1), "second")
    assert day_notes.get_note(db, day(1)) == "second"
    assert db.db.query_one("SELECT COUNT(*) AS n FROM day_notes")["n"] == 1


def test_an_empty_note_removes_it(db):
    day_notes.set_note(db, day(1), "something")
    assert day_notes.set_note(db, day(1), "   \n ") == ""
    assert day_notes.get_note(db, day(1)) == ""
    assert db.db.query_one("SELECT COUNT(*) AS n FROM day_notes")["n"] == 0


def test_the_note_is_trimmed_and_capped(db):
    assert day_notes.set_note(db, day(1), "  hello  \n") == "hello"
    stored = day_notes.set_note(db, day(1), "x" * (day_notes.MAX_LENGTH + 500))
    assert len(stored) == day_notes.MAX_LENGTH


def test_the_note_survives_a_restart(db, reopen):
    day_notes.set_note(db, day(1), "remember the yoghurt")
    assert day_notes.get_note(reopen(), day(1)) == "remember the yoghurt"


async def test_today_page_shows_the_saved_note(db, user: User):
    day_notes.set_note(db, day(1), "Half a pizza at the party")
    await user.open(f"/today/{day(1)}")
    await user.should_see("Half a pizza at the party")
    await user.should_see("Note for this day")
    await user.should_not_see("Add note")


async def test_a_day_without_a_note_offers_add_note(db, user: User):
    await user.open(f"/today/{day(1)}")
    await user.should_see("Add note")
    await user.should_not_see("Note for this day")


async def test_a_note_can_be_written_on_the_today_page(db, reopen, user: User):
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note-input").type("Bought a croissant, add later")
    user.find(marker="save-day-note").click()
    assert day_notes.get_note(reopen(), day(1)) == "Bought a croissant, add later"
    assert day_notes.get_note(reopen(), day(0)) == ""          # another day is untouched
    await user.should_see("Note for this day")                 # and it moved up under the buttons


def _only(user: User, marker: str):
    elements = user.find(marker=marker).elements
    assert len(elements) == 1, (marker, elements)
    return next(iter(elements))


async def test_a_saved_note_shows_as_text_until_tapped(db, user: User):
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    await user.should_see(marker="day-note-text")
    await user.should_not_see(marker="day-note-input")
    await user.should_not_see(marker="save-day-note")

    user.find(marker="day-note").click()
    await user.should_see(marker="day-note-input")
    await user.should_not_see(marker="day-note-text")
    await user.should_not_see(marker="save-day-note")       # nothing changed yet
    assert _only(user, "day-note-input").value == "Two stroopwafels"


async def test_save_shows_only_for_a_change_and_saving_goes_back_to_text(db, reopen, user: User):
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note").click()
    user.find(marker="day-note-input").type("   ")           # spaces alone change nothing
    await user.should_not_see(marker="save-day-note")
    user.find(marker="day-note-input").type(" and a coffee")
    await user.should_see(marker="save-day-note")

    user.find(marker="save-day-note").click()
    assert day_notes.get_note(reopen(), day(1)) == "Two stroopwafels    and a coffee"
    await user.should_see("Note saved")
    await user.should_see("Two stroopwafels    and a coffee")
    await user.should_not_see(marker="day-note-input")       # plain text again
    await user.should_not_see(marker="save-day-note")


async def test_leaving_the_box_unchanged_goes_back_to_text(db, user: User):
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note").click()
    user.find(marker="day-note-input").trigger("blur")
    await user.should_see(marker="day-note-text")
    await user.should_not_see(marker="day-note-input")


async def test_leaving_the_box_with_a_change_keeps_it_open(db, reopen, user: User):
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note").click()
    user.find(marker="day-note-input").type(", one apple").trigger("blur")
    await user.should_see(marker="day-note-input")           # not lost
    await user.should_see(marker="save-day-note")
    assert day_notes.get_note(reopen(), day(1)) == "Two stroopwafels"


async def test_emptying_a_note_removes_it(db, reopen, user: User):
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note").click()
    with user.client:
        _only(user, "day-note-input").value = ""
    user.find(marker="save-day-note").click()
    assert day_notes.get_note(reopen(), day(1)) == ""
    await user.should_see("Add note")


async def test_a_note_can_be_deleted_while_editing_it(db, reopen, user: User):
    # Before, the only way was to empty the box and save.
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    await user.should_not_see(marker="delete-day-note")        # not on the note as text
    user.find(marker="day-note").click()
    await user.should_see(marker="delete-day-note")            # at once: nothing typed yet
    user.find(marker="delete-day-note").click()
    assert day_notes.get_note(reopen(), day(1)) == ""
    await user.should_see("Note deleted")
    await user.should_see("Add note")
    await user.should_not_see(marker="day-note-text")

    user.find(marker="undo").click()                            # for a few seconds
    assert day_notes.get_note(reopen(), day(1)) == "Two stroopwafels"
    await user.should_see(marker="day-note-text")
    await user.should_not_see("Add note")


async def test_a_click_on_the_undo_bar_closes_it_and_keeps_what_was_done(db, reopen, user: User):
    # The same bar comes after removing a food, marking one eaten and Add in the chat.
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note").click()
    user.find(marker="delete-day-note").click()
    await user.should_see("Note deleted")

    user.find(marker="undo-bar").click()                        # on the message, not Undo
    await user.should_not_see(marker="undo-bar")
    await user.should_not_see(marker="undo")
    assert day_notes.get_note(reopen(), day(1)) == ""            # still deleted
    await user.should_see("Add note")


async def test_delete_deletes_the_saved_note_whatever_was_typed(db, reopen, user: User):
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note").click()
    user.find(marker="day-note-input").type(", one apple")
    user.find(marker="delete-day-note").click()
    assert day_notes.get_note(reopen(), day(1)) == ""
    await user.should_see("Add note")


async def test_pressing_delete_keeps_the_focus_in_the_box(db, user: User):
    # Leaving the box unchanged turns the note back into text. If pressing the
    # button took the focus from the box, the button would be gone before the
    # tap reached it. (The test user runs no JavaScript, so this checks that
    # the button's mousedown does not move the focus.)
    day_notes.set_note(db, day(1), "Two stroopwafels")
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note").click()
    button = _only(user, "delete-day-note")
    assert any(listener.type == "mousedown"
               and "preventDefault()" in (listener.js_handler or "")
               for listener in button._event_listeners.values())


def _scrolls_to_the_top_on_a_phone(box) -> bool:
    return any(listener.type == "focus"
               and "scrollIntoView" in (listener.js_handler or "")
               and "pointer: coarse" in listener.js_handler
               for listener in box._event_listeners.values()) and (
        {"ph-note-box", "ph-to-top"} <= set(box.parent_slot.parent.classes))  # the card it brings up


async def test_on_a_phone_focusing_the_box_brings_the_note_to_the_top(db, user: User):
    # The phone's keyboard came up over the note being written. (The test user
    # runs no JavaScript: this checks that both boxes carry the script.)
    await user.open(f"/today/{day(1)}")                        # "Add note"
    assert _scrolls_to_the_top_on_a_phone(_only(user, "day-note-input"))
    day_notes.set_note(db, day(2), "Two stroopwafels")
    await user.open(f"/today/{day(2)}")                        # a written note, tapped
    user.find(marker="day-note").click()
    await user.should_see(marker="day-note-input")
    assert _scrolls_to_the_top_on_a_phone(_only(user, "day-note-input"))


async def test_a_new_note_has_nothing_to_delete(db, user: User):
    await user.open(f"/today/{day(1)}")
    user.find(marker="day-note-input").type("Croissant")
    await user.should_see(marker="save-day-note")
    await user.should_not_see(marker="delete-day-note")


async def test_the_empty_note_shows_save_only_once_something_is_typed(db, user: User):
    await user.open(f"/today/{day(1)}")
    await user.should_see(marker="day-note-input")
    await user.should_not_see(marker="save-day-note")
    user.find(marker="day-note-input").type("Croissant")
    await user.should_see(marker="save-day-note")


def test_days_with_notes_are_listed_newest_first_until_emptied(db):
    assert day_notes.days_with_notes(db) == []
    day_notes.set_note(db, day(3), "Pizza at the club")
    day_notes.set_note(db, day(1), "Borrel, add later")
    assert [r["day"] for r in day_notes.days_with_notes(db)] == [day(1), day(3)]
    assert day_notes.days_with_notes(db, limit=1)[0]["note"] == "Borrel, add later"
    day_notes.set_note(db, day(1), "")
    assert [r["day"] for r in day_notes.days_with_notes(db)] == [day(3)]


async def test_home_lists_a_few_notes_and_opens_to_all_of_them(db, user: User):
    for n in range(1, 41):     # more than days_with_notes gives by default (30)
        day_notes.set_note(db, day(n), f"Note number {n}")
    await user.open("/")
    await user.should_see("40 days with a note still to enter")
    await user.should_see("Note number 4")
    await user.should_not_see("Note number 5")
    await user.should_see("Show 36 more")

    user.find(marker="notes-reminder-more").click()
    await user.should_see("Note number 5")
    await user.should_see("Note number 40")
    await user.should_see("Show fewer")

    user.find(marker="notes-reminder-fold").click()
    await user.should_not_see("Note number 5")
    await user.should_see("Note number 4")
    await user.should_see("Show 36 more")


async def test_a_few_notes_have_nothing_to_open(db, user: User):
    for n in range(1, 4):
        day_notes.set_note(db, day(n), f"Note number {n}")
    await user.open("/")
    await user.should_see("3 days with a note still to enter")
    await user.should_see("Note number 3")
    await user.should_not_see(marker="notes-reminder-more")
    await user.should_not_see(marker="notes-reminder-fold")


async def test_tapping_the_heading_opens_the_notes(db, user: User):
    for n in range(1, 8):
        day_notes.set_note(db, day(n), f"Note number {n}")
    await user.open("/")
    await user.should_not_see("Note number 7")
    user.find(marker="notes-reminder-heading").click()
    await user.should_see("Note number 7")
    user.find(marker="notes-reminder-heading").click()
    await user.should_not_see("Note number 7")
