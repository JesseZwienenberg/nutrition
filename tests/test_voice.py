"""A spoken question tidied before it goes to the chat (nutrition/voice.py),
with a scripted client: no network, no key."""
from __future__ import annotations

import asyncio

import pytest

from nutrition import chat, voice
from tests.test_chat import Scripted, response, text, use


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "NUTRITION_ASSISTANT_MODEL",
                 "NUTRITION_ASSISTANT_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def tidy_reply(sentence: str, misheard=()):
    return response(use("tidy_question", {"misheard": list(misheard),
                                          "sentence": sentence}), tokens=(400, 40))


# --- the swaps ---------------------------------------------------------------------
def test_a_misheard_word_is_put_right():
    assert voice.apply_misheard("hoeveel eiwit zit er in kwart",
                                [{"heard": "kwart", "meant": "kwark"}]) \
        == "hoeveel eiwit zit er in kwark"


def test_punctuation_around_a_swapped_word_stays():
    assert voice.apply_misheard("is sky, goed?", [{"heard": "sky", "meant": "skyr"}]) \
        == "is skyr, goed?"


def test_a_word_that_does_not_sound_alike_is_not_swapped():
    heard = "hoeveel suiker zit er in appelsap"
    assert voice.apply_misheard(heard, [{"heard": "appelsap", "meant": "cola"}]) == heard


def test_a_capitalised_word_is_never_swapped():
    heard = "wat at ik bij Jumbo vandaag"
    assert voice.apply_misheard(heard, [{"heard": "Jumbo", "meant": "jumbo's"}]) == heard


def test_too_many_swaps_is_a_rewrite_and_ignored():
    heard = "ik heb een appel gegeven"          # five words: one swap allowed
    swaps = [{"heard": "gegeven", "meant": "gegeten"},
             {"heard": "appel", "meant": "ampel"}]
    assert voice.apply_misheard(heard, swaps) == heard
    assert voice.apply_misheard(heard, swaps[:1]) == "ik heb een appel gegeten"


def test_log_is_his_word_and_never_misheard():
    """"Log banaan" is how he logs something; a model may find it odd. It also
    does not count as one of the few swaps."""
    to_nog = {"heard": "log", "meant": "nog"}
    assert voice.apply_misheard("log banaan", [to_nog]) == "log banaan"
    assert voice.apply_misheard("log kwart", [
        to_nog, {"heard": "kwart", "meant": "kwark"}]) == "log kwark"


def test_a_word_that_is_not_there_or_several_words_change_nothing():
    heard = "hoeveel eiwit vandaag"
    assert voice.apply_misheard(heard, [{"heard": "kwart", "meant": "kwark"}]) == heard
    assert voice.apply_misheard(heard, [{"heard": "eiwit", "meant": "ei wit"}]) == heard
    assert voice.apply_misheard(heard, "nonsense") == heard


# --- the sentence ------------------------------------------------------------------
def test_the_sentence_is_taken_when_only_capitals_and_punctuation_differ():
    assert voice.as_sentence("hoeveel eiwit heb ik vandaag gegeten",
                             "Hoeveel eiwit heb ik vandaag gegeten?") \
        == "Hoeveel eiwit heb ik vandaag gegeten?"


def test_a_sentence_with_other_words_is_not_taken():
    fixed = "hoeveel eiwit heb ik vandaag gegeten"
    for sentence in ("Hoeveel proteïne heb ik vandaag gegeten?",      # another word
                     "Hoeveel eiwit heb ik gegeten vandaag?",         # another order
                     "Hoeveel eiwit heb ik vandaag al gegeten?",      # a word added
                     "", None):
        assert voice.as_sentence(fixed, sentence) == "Hoeveel eiwit heb ik vandaag gegeten"


# --- the call ----------------------------------------------------------------------
def test_tidy_puts_words_right_and_makes_a_sentence(seeded):
    db = seeded[0]
    client = Scripted(tidy_reply("Hoeveel eiwit zit er in kwark?",
                                 [{"heard": "kwart", "meant": "kwark"}]))
    out = asyncio.run(voice.tidy(db, "  hoeveel eiwit zit er in  kwart ", client=client))
    assert out.text == "Hoeveel eiwit zit er in kwark?"
    assert out.heard == "hoeveel eiwit zit er in kwart"
    sent = client.sent[0]
    assert sent["model"] == chat.MODELS["fast"]
    assert sent["thinking"] == {"type": "disabled"}
    assert sent["tool_choice"] == {"type": "tool", "name": "tidy_question"}
    assert "hoeveel eiwit zit er in kwart" in sent["messages"][0]["content"]
    assert chat.usage(db)["voice"] == 1
    assert chat.usage(db)["cost"] == pytest.approx(out.cost) and out.cost > 0


def test_log_stays_whatever_the_model_makes_of_it(seeded):
    client = Scripted(tidy_reply("Nog banaan.", [{"heard": "log", "meant": "nog"}]),
                      tidy_reply("Nog banaan."), tidy_reply("Log banaan."))
    heard = [asyncio.run(voice.tidy(seeded[0], "log banaan", client=client)).text
             for _ in range(3)]
    assert heard == ["Log banaan", "Log banaan", "Log banaan."]


def test_his_foods_go_along(seeded):
    db = seeded[0]
    names = [f["name"] for f in db.popular_foods(limit=voice.FOOD_NAMES, days=60)]
    assert names
    client = Scripted(tidy_reply("Hoeveel kcal vandaag?"))
    asyncio.run(voice.tidy(db, "hoeveel kcal vandaag", client=client))
    message = client.sent[0]["messages"][0]["content"]
    for name in names:
        assert name in message


def test_an_odd_sentence_still_gets_the_swaps(seeded):
    client = Scripted(tidy_reply("Hoeveel eiwit zit er in magere kwark?",
                                 [{"heard": "kwart", "meant": "kwark"}]))
    out = asyncio.run(voice.tidy(seeded[0], "hoeveel eiwit zit er in kwart", client=client))
    assert out.text == "Hoeveel eiwit zit er in kwark"


def test_trouble_sends_the_words_as_heard(seeded):
    db = seeded[0]
    heard = "hoeveel eiwit vandaag"
    for reply in (RuntimeError("no network"), response(text("Sure!"))):
        out = asyncio.run(voice.tidy(db, heard, client=Scripted(reply)))
        assert out.text == heard and out.note


def test_a_slow_answer_sends_the_words_as_heard(seeded, monkeypatch):
    monkeypatch.setattr(voice, "TIMEOUT", 0.05)

    class Slow(Scripted):
        async def create(self, **kwargs):
            await asyncio.sleep(1)
            return await super().create(**kwargs)

    out = asyncio.run(voice.tidy(seeded[0], "hoeveel eiwit",
                                 client=Slow(tidy_reply("Hoeveel eiwit?"))))
    assert out.text == "hoeveel eiwit" and out.note == "TimeoutError"


def test_no_key_or_no_budget_means_no_call(seeded, monkeypatch):
    db = seeded[0]
    out = asyncio.run(voice.tidy(db, "hoeveel eiwit"))
    assert out.text == "hoeveel eiwit" and out.note == "no key"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("NUTRITION_ASSISTANT_BUDGET", "0")
    client = Scripted()
    out = asyncio.run(voice.tidy(db, "hoeveel eiwit", client=client))
    assert out.text == "hoeveel eiwit" and client.sent == []
