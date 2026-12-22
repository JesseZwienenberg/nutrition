"""The chat's conversations kept for a day: what is kept (no photos), the
database side (24 hours, deleted after), and opening one again in the panel."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from nutrition import chat, chat_history
from nutrition.pages import ask
from tests.test_chat import Scripted, response, text


def _conversation(photo=True):
    return [
        {"role": "user", "text": "What is on my plate?",
         **({"photos": ["data:image/jpeg;base64,AAAA"]} if photo else {})},
        {"role": "assistant", "text": "Pasta, about 400 g.", "error": False,
         "lookups": [["get_goals", {}]], "cost": 0.01,
         "proposal": {"items": [{"name": "Pasta", "grams": 400,
                                 "photo": {"mime": "image/jpeg", "data": "AAAA"},
                                 "finding_photo": True,
                                 "web_photo": {"thumb": "https://x/t.jpg"}}]},
         "proposal_state": "added",
         "photo": {"mime": "image/jpeg", "data": "AAAA"}},
    ]


# --- what is kept ------------------------------------------------------------------
def test_photos_are_left_out_and_the_rest_is_kept():
    kept = json.loads(chat_history.for_keeping(_conversation()))
    assert "photos" not in kept[0] and "photo" not in kept[1]
    item = kept[1]["proposal"]["items"][0]
    assert "photo" not in item and "finding_photo" not in item
    assert item["web_photo"] == {"thumb": "https://x/t.jpg"} and item["grams"] == 400
    assert kept[1]["proposal_state"] == "added"


def test_keeping_does_not_change_the_tab_s_own_messages():
    messages = _conversation()
    chat_history.for_keeping(messages)
    assert messages[0]["photos"] and messages[1]["proposal"]["items"][0]["photo"]


def test_the_title_is_the_first_question_shortened():
    assert chat_history.title_of(_conversation()) == "What is on my plate?"
    long = [{"role": "user", "text": "word " * 40}]
    title = chat_history.title_of(long)
    assert len(title) <= chat_history.TITLE_LENGTH and title.endswith("…")
    assert chat_history.title_of([]) == "Conversation"


def test_what_was_kept_comes_back_and_odd_text_gives_nothing():
    kept = chat_history.for_keeping(_conversation(photo=False))
    assert chat_history.from_kept(kept)[0]["text"] == "What is on my plate?"
    assert chat_history.from_kept("not json") == []
    assert chat_history.from_kept('{"a": 1}') == []
    assert chat_history.from_kept('[{"role": "system", "text": "x"}, 3]') == []


# --- the database ------------------------------------------------------------------
def _age(db, conversation_id, hours):
    from datetime import datetime, timedelta, timezone
    when = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime(
        "%Y-%m-%d %H:%M:%S")
    db.db.execute("UPDATE chat_conversations SET updated_at = ? WHERE id = ?",
                  (when, conversation_id))


def test_a_conversation_is_kept_updated_and_listed_newest_first(db):
    first = db.save_conversation(None, "First", "[]")
    second = db.save_conversation(None, "Second", "[]")
    _age(db, first, 2)
    _age(db, second, 1)
    assert [r["title"] for r in db.recent_conversations()] == ["Second", "First"]
    assert db.save_conversation(first, "First, longer", '[{"role": "user"}]') == first
    assert [r["title"] for r in db.recent_conversations()] == ["First, longer", "Second"]
    assert db.get_conversation(first)["messages"] == '[{"role": "user"}]'
    assert "messages" not in db.recent_conversations()[0]
    assert second


def test_after_24_hours_it_is_gone_and_deleted_at_the_next_save(db):
    old = db.save_conversation(None, "Old", "[]")
    _age(db, old, 25)
    assert db.recent_conversations() == [] and db.get_conversation(old) is None
    new = db.save_conversation(None, "New", "[]")
    count = db.db.query_one("SELECT COUNT(*) AS n FROM chat_conversations")["n"]
    assert count == 1 and new != old and len(new) == 32


def test_saving_to_one_that_is_gone_starts_a_new_one(db):
    old = db.save_conversation(None, "Old", "[]")
    _age(db, old, 25)
    again = db.save_conversation(old, "Old", "[1]")
    assert again != old and db.get_conversation(again)["messages"] == "[1]"


def test_backups_leave_the_conversations_out():
    from nutrition import schema
    assert schema.chat_conversations not in schema.COPY_ORDER


# --- the panel ---------------------------------------------------------------------
async def test_an_earlier_conversation_can_be_opened_again(seeded, user, monkeypatch):
    db, _ = seeded
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("Your protein goal is 150 g.")),
                      response(text("You ate 80 g of protein.")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/today")
    user.find(marker="ask-open").click()
    user.find(marker="ask-history").click()
    await user.should_see(marker="ask-history-empty")
    user.find(marker="ask-history-back").click()
    await user.should_not_see(marker="ask-history-page")
    user.find(marker="ask-box").type("What is my protein goal?")
    user.find(marker="ask-send").click()
    await user.should_see("Your protein goal is 150 g.")
    user.find(marker="ask-new").click()
    user.find(marker="ask-box").type("How much protein today?")
    user.find(marker="ask-send").click()
    await user.should_see("You ate 80 g of protein.")
    assert [r["title"] for r in db.recent_conversations()] == [
        "How much protein today?", "What is my protein goal?"]

    user.find(marker="ask-history").click()
    await user.should_see(marker="ask-history-item")
    await user.should_see("Open now")
    await user.should_see("New conversation")
    assert len(user.find(marker="ask-history-item").elements) == 2
    user.find(marker="ask-history-1").click()                # newest first
    await user.should_not_see(marker="ask-history-page")
    await user.should_see("Your protein goal is 150 g.")
    await user.should_not_see("You ate 80 g of protein.")
    # a follow-up goes on in that conversation, with its history sent along
    client.replies.append(response(text("Yes, 150 g.")))
    user.find(marker="ask-box").type("Really?")
    user.find(marker="ask-send").click()
    await user.should_see("Yes, 150 g.")
    assert client.sent[-1]["messages"][0] == {"role": "user",
                                              "content": "What is my protein goal?"}
    assert len(db.recent_conversations()) == 2
    # and a new one can be started from the list
    user.find(marker="ask-history").click()
    user.find(marker="ask-history-new").click()
    await user.should_not_see(marker="ask-history-page")
    await user.should_not_see("Yes, 150 g.")


def test_conversations_are_grouped_by_day():
    now = datetime.now(timezone.utc)
    today, yesterday = (ask._when((now - timedelta(days=d)).strftime("%Y-%m-%d %H:%M:%S"))
                        for d in (0, 1))
    assert (today[0], yesterday[0]) == ("Today", "Yesterday")
    assert ask._when("") == ("Earlier", "")


async def test_a_list_right_under_a_line_of_text_is_a_list(seeded, user, monkeypatch):
    """Claude leaves out the blank line before a list; it became one run-on
    paragraph (22 December)."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    client = Scripted(response(text("**Fine**\n- Energy\n- Protein\n\n| a | b |\n|---|---|\n| 1 | 2 |")))
    monkeypatch.setattr(chat, "_client", lambda: client)
    await user.open("/library")
    user.find(marker="ask-open").click()
    user.find(marker="ask-box").type("Is my diet good?")
    user.find(marker="ask-send").click()
    await user.should_see("Energy")
    shown = next(e.props["innerHTML"] for e in user.find("Energy").elements
                 if "innerHTML" in e.props)
    assert "<li>Energy</li>" in shown and "<li>Protein</li>" in shown and "<table>" in shown
