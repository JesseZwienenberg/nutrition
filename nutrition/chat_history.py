"""The chat's conversations, kept for a day (``db.save_conversation``,
``CHAT_KEEP_HOURS``) so one can be opened again from the panel's history
button (``pages/ask.py``).

What is kept is the panel's own list of messages, as JSON, minus the
photos: a photo is large and stays only in the tab that took it. Cards keep
their state ("added", "cancelled", still open), so an opened conversation
shows what was done and what may still be done; a new food on a card simply
has no photo any more. Pure: no database, no UI.
"""
from __future__ import annotations

import copy
import json

TITLE_LENGTH = 60
# Keys that hold photos (a data URI or {"mime", "data"}) or a passing state.
_DROP = ("photo", "photos", "finding_photo")


def _strip(value):
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in _DROP}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def for_keeping(messages: list[dict]) -> str:
    """The messages as JSON text, without photos."""
    return json.dumps(_strip(copy.deepcopy(list(messages))), ensure_ascii=False,
                      default=str)


def title_of(messages: list[dict]) -> str:
    """The first question, shortened: what the history list shows."""
    first = next((m.get("text", "") for m in messages if m.get("role") == "user"), "")
    first = " ".join(str(first).split())
    if len(first) > TITLE_LENGTH:
        first = first[:TITLE_LENGTH - 1].rstrip() + "…"
    return first or "Conversation"


def from_kept(text: str) -> list[dict]:
    """The messages back from what was kept; [] when it can't be read."""
    try:
        messages = json.loads(text)
    except (TypeError, ValueError):
        return []
    if not isinstance(messages, list):
        return []
    return [m for m in messages if isinstance(m, dict) and m.get("role")
            in ("user", "assistant") and isinstance(m.get("text"), str)]
