"""A spoken question, tidied in the question box before he sends it.

The chat's microphone (``pages/ask.py``) puts what Chrome's speech
recognition wrote out in the question box, and this tidies it there (he reads
it back and sends it himself): no punctuation, few capitals, and now and then a word
that sounds like the one he said but makes no sense ("kwart" for "kwark",
"sky" for "skyr"). One short call to the Fast model, thinking off, through a
forced tool call, gives two things:

- ``misheard``: each word that makes the question odd, with the word that
  sounds alike and fits. Asking a model to write the whole sentence again
  mostly gets it copied unchanged (learned in the unforget app), and a free
  rewrite could change what he asked. So code applies the swaps, and only
  when they are few, spelled alike and not a capitalised word (a name).
  "Log" is never one of them: "log banaan" looks odd, but is what he says.
- ``sentence``: the question with punctuation and capitals. Accepted only
  when it holds exactly the same words in the same order as the question
  after the swaps; otherwise the swapped words are sent as they are.

The names of the foods he ate most lately go along, so a misheard food name
can be put right. Anything that goes wrong (no key, budget used up, the
network, a slow answer, an odd answer) leaves the words as heard: tidying
never stands between him and his question. The cost counts toward the
monthly budget as ``voice`` in ``chat.usage``. No UI in here, and no
network in the tests: ``tidy`` takes the client as an argument.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from . import chat
from .db import NutritionDB

MODEL = chat.MODELS["fast"]
THINKING = {"type": "disabled"}
MAX_TOKENS = 600
TIMEOUT = 8.0              # seconds; after that the words go as heard
FOOD_NAMES = 40            # most-eaten foods sent along (last 60 days)

SYSTEM = """Jesse asked a question to his nutrition app out loud, and speech \
recognition wrote it out. Call tidy_question exactly once.

- misheard: speech recognition sometimes writes a word that sounds like the \
one he said but makes the question odd: "hoeveel eiwit zit er in kwart" \
(meant: kwark), "how much sugar is in my sky" (meant: skyr), "ik heb een \
appel gegeven" (meant: gegeten). List each such single word with the word \
that sounds alike and makes the question ordinary. A food name of his (listed \
below) is a likely meaning. Words that fit, also unusual ones, and names are \
not misheard. Usually the list is empty.
- sentence: his question with those words put right, written as a normal \
sentence: capitals and punctuation (a question mark for a question). Keep \
every word, in his order and in his language; numbers stay as he said them. \
Add, drop, reorder or translate nothing."""

TOOL = {
    "name": "tidy_question",
    "description": "The spoken question, with misheard words and as a normal sentence.",
    "input_schema": {
        "type": "object",
        "properties": {
            "misheard": {
                "type": "array",
                "description": "Each word speech recognition misheard: heard = the "
                               "word as written, meant = the word that sounds alike "
                               "and fits. Empty when every word fits.",
                "items": {"type": "object",
                          "properties": {"heard": {"type": "string"},
                                         "meant": {"type": "string"}},
                          "required": ["heard", "meant"]}},
            "sentence": {"type": "string",
                         "description": "The question as a normal sentence."},
        },
        "required": ["misheard", "sentence"],
    },
}


@dataclass
class Tidied:
    """``text`` is what goes to the chat; ``heard`` what was heard.
    ``note`` says why it went as heard, if it did."""
    text: str
    heard: str
    cost: float = 0.0
    note: str = ""


_WORD = re.compile(r"[^\W_]+(?:['-][^\W_]+)*")
_HIS_WORDS = ("log",)      # never misheard; "nog" for "log" is put right in pages/ask.py


def _core(token: str) -> str:
    """A word without the punctuation around it, in lower case."""
    m = _WORD.search(token)
    return m.group(0).lower() if m else ""


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i]
        for j in range(1, len(b) + 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (a[i - 1] != b[j - 1])))
        prev = cur
    return prev[-1]


def _alike(heard: str, meant: str) -> bool:
    """A misheard word sounds like the right one, so the two are spelled alike."""
    return _distance(heard, meant) <= max(2, max(len(heard), len(meant)) // 2)


def apply_misheard(text: str, misheard) -> str:
    """``text`` with the model's swaps put in, keeping everything else as it
    was. ``text`` unchanged when the swaps are not few single words, each
    spelled like the one it replaces and none of them capitalised (a name):
    missing a fix is better than changing what he asked."""
    pairs = [(_core(str(p.get("heard", ""))), str(p.get("meant", "")).strip())
             for p in (misheard if isinstance(misheard, list) else [])
             if isinstance(p, dict)]
    pairs = [(h, m) for h, m in pairs
             if h and m and h != m.lower() and h not in _HIS_WORDS]
    if not pairs:
        return text
    tokens = list(re.finditer(r"\S+", text))
    allowed = min(3, max(1, len(tokens) // 5))
    if len(pairs) > allowed:
        return text
    swaps = []                          # (start, end, word)
    for heard, meant in pairs:
        if not _WORD.fullmatch(meant) or not _alike(heard, meant.lower()):
            return text
        hits = [m for m in tokens if _core(m.group(0)) == heard]
        if not hits:
            return text
        for m in hits:
            word = _WORD.search(m.group(0))
            if word.group(0)[0].isupper():     # a name, or Chrome's capital: leave it
                return text
            swaps.append((m.start() + word.start(), m.start() + word.end(), meant))
    out = text
    for start, end, word in sorted(swaps, reverse=True):
        out = out[:start] + word + out[end:]
    return out


def as_sentence(fixed: str, sentence) -> str:
    """The model's sentence when it holds exactly the words of ``fixed``, in
    order (only capitals and punctuation may differ); else ``fixed`` with a
    capital at the start."""
    if isinstance(sentence, str) and sentence.strip() \
            and _words(sentence) == _words(fixed):
        return sentence.strip()
    return fixed[:1].upper() + fixed[1:]


async def tidy(db: NutritionDB, heard: str, client=None) -> Tidied:
    """What the speech recognition heard, ready to send. Never raises."""
    heard = " ".join(heard.split())
    plain = Tidied(text=heard, heard=heard)
    if not heard:
        return plain
    if client is None and not chat.available():
        plain.note = "no key"
        return plain
    if chat.usage(db)["cost"] >= chat.budget():
        plain.note = "budget used up"
        return plain
    tokens_in = tokens_out = 0
    try:
        names = [f["name"] for f in db.popular_foods(limit=FOOD_NAMES, days=60)]
        message = (f"His question, as heard: {heard}"
                   + (f"\n\nFoods he often eats: {', '.join(names)}" if names else ""))
        client = client or await asyncio.to_thread(chat._client)
        response = await asyncio.wait_for(client.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM, thinking=THINKING,
            tools=[TOOL], tool_choice={"type": "tool", "name": TOOL["name"]},
            messages=[{"role": "user", "content": message}]), TIMEOUT)
        tokens_in = getattr(response.usage, "input_tokens", 0) or 0
        tokens_out = getattr(response.usage, "output_tokens", 0) or 0
        calls = [b for b in response.content if getattr(b, "type", "") == "tool_use"
                 and getattr(b, "name", "") == TOOL["name"]]
        if not calls:
            plain.note = "no answer"
        else:
            answer = dict(calls[0].input or {})
            fixed = apply_misheard(heard, answer.get("misheard"))
            plain.text = as_sentence(fixed, answer.get("sentence"))
    except Exception as problem:    # network, key, limit, too slow: send it as heard
        plain.note = type(problem).__name__
    if tokens_in or tokens_out:
        plain.cost = chat.cost(MODEL, tokens_in, tokens_out)
        chat._add_usage(db, tokens_in, tokens_out, plain.cost, what="voice")
    return plain
