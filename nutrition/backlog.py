"""The back gesture's log: what happened on a page with no page of the app
before it, where back should go Home instead of closing the app.
theme.BACK_HOME_SCRIPT writes it to the phone's localStorage under LOG_KEY
(the last 8 such pages); Settings > Diagnostics shows it as text, so that when
back closes the app on the phone, the log says why."""
from __future__ import annotations

import json

LOG_KEY = "ph-back-log"
READ_JS = f"return localStorage.getItem('{LOG_KEY}')"


def as_text(raw: object) -> str:
    """The log as text, newest page first; "" when there is none."""
    try:
        records = json.loads(raw) if isinstance(raw, str) and raw else []
    except ValueError:
        return ""
    if not isinstance(records, list):
        return ""
    blocks = []
    for rec in reversed(records):
        if not isinstance(rec, dict):
            continue
        lines = [" · ".join(str(rec[k]) for k in ("at", "page", "how") if rec.get(k))]
        if rec.get("history") not in (None, ""):
            lines.append(f"  history: {rec['history']}")
        for item in rec.get("ev") or []:
            if not (isinstance(item, list) and len(item) == 2):
                continue
            ms, what = item
            try:
                when = f"{float(ms) / 1000:.1f} s"
            except (TypeError, ValueError):
                when = "?"
            lines.append(f"  {when}  {what}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
