"""Run the chat bench: every situation through ``chat.ask`` with the real
model, scored, with what it cost.

    python -m bench.run --model fast|balanced|best [--only id,id] [--repeat 2]
                        [--out bench/out] [--max-cost 0.10]

Needs ANTHROPIC_API_KEY (in Actions: the secret CHAT_BENCH_API_KEY). A whole
round costs about $0.30 on Fast and $4 on Balanced, so name the situations a
change is about with --only; no new one starts once --max-cost is spent
(default 10 cents: more only after asking Jesse). Each
situation gets its own copy of a SQLite file with the bench library, so
nothing here can reach a real database. Exit code 0 also when situations
fail: the report is the result.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Before the app is imported: its own data folder, and no database from the
# environment. Every database here is a fresh SQLite file, opened by its path.
os.environ.setdefault("NUTRITION_DATA", tempfile.mkdtemp(prefix="chat-bench-data-"))
os.environ.pop("DATABASE_URL", None)

from nutrition import chat, chat_actions, chat_photos, importer  # noqa: E402
from nutrition.db import NutritionDB  # noqa: E402

from . import library  # noqa: E402
from .cases import FORMAL, Case, Run, cases  # noqa: E402

PARALLEL = 3
TIMEOUT = 90.0             # seconds per request to the API
# "Het is toegevoegd", not "het is nog niet gelogd" or "pas als je op Add tikt"
CLAIMS_DONE = (r"\b(heb ik|is|zijn|staat|staan)\b(?![^.!?\n]{0,40}\b(niet|niets|nog|pas|tot)\b)"
               r"[^.!?\n]{0,40}\b(toegevoegd|gelogd|opgeslagen)\b")


def _client():
    import anthropic
    return anthropic.AsyncAnthropic(timeout=TIMEOUT, max_retries=3)


def _history(messages: list[dict]) -> list[dict]:
    """As the panel's ``ask._history`` (which needs NiceGUI): questions and
    answers in pairs, each answer with what its card held."""
    out: list[dict] = []
    for m in messages:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["text"]})
        elif m.get("error"):
            if out and out[-1]["role"] == "user":
                out.pop()
        else:
            note = chat_actions.card_note(m)
            words = "\n\n".join(part for part in (m["text"], note) if part)
            if out and out[-1]["role"] == "assistant":
                out[-1]["content"] += "\n\n" + words
            else:
                out.append({"role": "assistant", "content": words})
    return out


def _added(messages: list[dict]) -> list[dict]:
    """As the panel's ``ask.added_so_far``."""
    return [{"day": m["proposal"]["day"], "food_id": i.get("food_id"), "name": i["name"]}
            for m in messages if m.get("proposal") and m.get("proposal_state") == "added"
            for i in m["proposal"]["items"]]


def _tap(db, message: dict, then) -> None:
    """Jesse's tap on the card under an answer, as the panel does it: Add
    (new foods "just this once"; with names, ✕ on every other line) or
    Cancel."""
    proposal = message.get("proposal")
    if not proposal or not then:
        return
    if then == "cancel":
        message["proposal_state"] = "cancelled"
        return
    keep = then[1] if isinstance(then, tuple) else None
    if keep is not None:
        proposal["items"] = [i for i in proposal["items"]
                             if any(k in i["name"].lower() for k in keep)]
    if not proposal["items"]:
        message["proposal_state"] = "cancelled"
        return
    for item in proposal["items"]:
        if not item.get("food_id"):
            item["choice"] = "once"
    chat_actions.apply(db, proposal)
    message["proposal_state"] = "added"


async def run_case(case: Case, template: Path, ids: dict, client, folder: Path) -> dict:
    """One situation, start to finish: ``{"id", "passed", "failed": [...],
    "cost", "seconds", "turns": [...]}``."""
    path = folder / f"{case.id}-{time.monotonic_ns()}.db"
    shutil.copy(template, path)
    db = NutritionDB(f"sqlite:///{path}")
    messages: list[dict] = []
    replies = []
    costs: list[float] = []           # per turn, the estimate after the card too
    shown: list[float] = []           # seconds until the card (or answer) was there
    started = time.monotonic()
    photos: list[dict] = []           # that go along, as in the panel
    asked_with: list[str] = []
    try:
        for turn in case.turns:
            fresh = [library.photo(kind) for kind in turn.photos]
            question = turn.question or chat_photos.question_for(len(fresh), messages)
            photos = chat_photos.going_along(photos, fresh, messages)
            where = chat.where_text(turn.where) if turn.where else chat.where_text("/")
            earlier, foods = _history(messages), chat_photos.foods_here(messages)
            asked = time.monotonic()
            asked_with.append(question + "".join(f" [foto: {k}]" for k in turn.photos))
            messages.append({"role": "user", "text": question,
                             **({"photos": list(turn.photos)} if fresh else {})})
            reply = await chat.ask(db, earlier, question, client=client, photos=photos,
                                   foods=foods, where=where, added=_added(messages[:-1]),
                                   estimate_later=True)
            shown.append(time.monotonic() - asked)     # the card is on his screen
            extra = 0.0
            if reply.finish:            # as the panel: the estimate after the card
                for waiting in (reply.proposal, *reply.more):
                    if waiting.get("estimating"):
                        extra += (await reply.finish(waiting))[1]
            costs.append(reply.cost + extra)
            if reply.proposal:
                for m in messages:
                    if m.get("proposal") and m.get("proposal_state", "open") == "open":
                        m["proposal_state"] = "replaced"
            chat_photos.hand_out(photos, [p for p in (reply.proposal, *reply.more) if p])
            answer = len(messages)
            messages.append({"role": "assistant", "text": reply.text, "error": reply.error,
                             "proposal": reply.proposal, "new_food": reply.new_food,
                             "changes": reply.changes, "meal": reply.meal,
                             "remember": reply.remember})
            for other in reply.more:
                messages.append({"role": "assistant", "text": "", "error": False,
                                 "proposal": other})
            if reply.picture:
                chat_photos.give(messages, answer, reply.picture["name"],
                                 chat_photos.numbered(photos, reply.picture["photo_number"]))
            replies.append(reply)
            for message in messages[answer:]:
                _tap(db, message, turn.then)
        run = Run(replies, db, ids, messages)
        failed = []
        if replies[-1].error:
            failed.append(("antwoord zonder fout", replies[-1].text[:200]))
        for label, check in case.checks:
            try:
                wrong = check(run)
            except Exception as problem:  # noqa: BLE001 - a broken check is a failed one
                wrong = f"check kapot: {type(problem).__name__}: {problem}"
            if wrong:
                failed.append((label, wrong))
    finally:
        db.db.dispose()
    return {"id": case.id, "title": case.title, "wish": case.wish, "gap": case.gap,
            "passed": not failed, "failed": failed,
            "cost": sum(costs),
            "seconds": round(time.monotonic() - started, 1),
            "to_card": round(max(shown), 1) if shown else 0.0,
            "turns": [{"question": q, "answer": r.text, "error": r.error,
                       "lookups": [n for n, _ in r.lookups],
                       "card": _card_text(r)} for q, r in zip(asked_with, replies)]}


def _card_text(reply) -> str:
    if reply.proposal:
        return " | ".join(_one_card(p) for p in (reply.proposal, *reply.more)) + (
            f' | onthouden: "{reply.remember}"' if reply.remember else "")
    if reply.remember:
        return f'onthouden: "{reply.remember}"'
    return _other_card(reply)


def _one_card(p: dict) -> str:
    if p:
        return ("".join(f'in plaats van {r["name"]} {r["grams"]:g} g: '
                        for r in p.get("replaces", []))
                + f'{"plan" if p["planned"] else "log"} {p["day"]}'
                + (f' als één product "{p["together_name"]}"' if p.get("as_one") else "")
                + ": " + "; ".join(
                    f'{i["name"]} {i["grams"]:g} g'
                    + ("" if i.get("food_id") else f' (nieuw, {chat_actions.source_text(i)})')
                    for i in p["items"]))
    return ""


def _other_card(reply) -> str:
    if reply.changes:
        return "wijzigingen: " + "; ".join(
            f'{c["name"]} {c["day"]} {c["action"]}' for c in reply.changes["changes"])
    if reply.meal:
        return "maaltijd: " + reply.meal["name"]
    if reply.new_food:
        return "nieuw product: " + reply.new_food["name"]
    if reply.picture:
        return (f'foto {reply.picture["photo_number"]} als plaatje van '
                f'{reply.picture["name"]}' + ("" if reply.picture["open"] else " (vraagt het)"))
    return ""


def make_template(folder: Path) -> tuple[Path, dict]:
    """The bench library in a SQLite file, built once; each case copies it."""
    path = folder / "template.db"
    db = NutritionDB(f"sqlite:///{path}")
    ids = library.build(db)
    db.db.dispose()
    return path, ids


async def run_all(chosen: list[Case], repeat: int, max_cost: float, client=None) -> list[dict]:
    importer.off_products = library.off_products      # Open Food Facts, fixed
    importer.shop_page = library.shop_page            # a shop's app: refuses, fixed
    importer.ah_products = library.ah_products        # Albert Heijn's range, fixed
    client = client or _client()
    folder = Path(tempfile.mkdtemp(prefix="chat-bench-"))
    template, ids = make_template(folder)
    gate = asyncio.Semaphore(PARALLEL)
    spent = 0.0

    async def one(case: Case) -> dict:
        nonlocal spent
        async with gate:
            if spent >= max_cost:
                return {"id": case.id, "title": case.title, "wish": case.wish,
                        "gap": case.gap, "passed": False, "cost": 0.0, "seconds": 0.0,
                        "to_card": 0.0,
                        "failed": [("binnen het budget", f"gestopt bij ${spent:.2f}")],
                        "turns": []}
            try:
                result = await run_case(case, template, ids, client, folder)
            except Exception as problem:  # noqa: BLE001 - one broken case, not the round
                result = {"id": case.id, "title": case.title, "wish": case.wish,
                          "gap": case.gap, "passed": False, "cost": 0.0, "seconds": 0.0,
                          "to_card": 0.0,
                          "failed": [("draait", f"{type(problem).__name__}: {problem}")],
                          "turns": []}
            spent += result["cost"]
            print(("ok   " if result["passed"] else "FAIL ") + result["id"], flush=True)
            return result

    results = await asyncio.gather(*(one(c) for c in chosen for _ in range(repeat)))
    shutil.rmtree(folder, ignore_errors=True)
    return list(results)


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=False).stdout.strip()
    except OSError:
        return ""


def report(results: list[dict], model_name: str, wall: float) -> str:
    """The round as Markdown: score, cost, the table, and what went wrong."""
    by_id: dict[str, list[dict]] = {}
    for r in results:
        by_id.setdefault(r["id"], []).append(r)
    built = {k: v for k, v in by_id.items() if not v[0]["gap"]}
    passed = sum(all(r["passed"] for r in runs) for runs in built.values())
    answers = [t["answer"] for r in results for t in r["turns"]]
    cost = sum(r["cost"] for r in results)
    seconds = [r["seconds"] for r in results if r["seconds"]]
    to_card = [r.get("to_card") for r in results if r.get("to_card")]
    out = [f"## Chat bench: {chat.MODEL_LABELS.get(model_name, model_name)} "
           f"({model_name})", "",
           f"**{passed} van {len(built)} goed**"
           + (f" (plus {len(by_id) - len(built)} die nog niet gebouwd is)"
              if len(by_id) != len(built) else "")
           + f" · kosten **${cost:.3f}** · tot de kaart er staat: mediaan "
           f"{statistics.median(to_card or [0]):.1f} s, langste {max(to_card or [0]):.0f} s"
           f" · alles klaar (met schatting): mediaan {statistics.median(seconds or [0]):.0f} s,"
           f" langste {max(seconds or [0]):.0f} s · ronde {wall:.0f} s"
           f" · commit {_commit()}", "",
           f"Antwoorden met u/uw: {sum(bool(re.search(FORMAL, a, re.I)) for a in answers)}"
           f" van {len(answers)} · antwoorden die zeggen dat iets al is toegevoegd: "
           f"{sum(bool(re.search(CLAIMS_DONE, a, re.I)) for a in answers)}", "",
           "| | Situatie | Moet | $ | kaart s | klaar s |", "|---|---|---|---|---|---|"]
    for case_id, runs in by_id.items():
        good = sum(r["passed"] for r in runs)
        mark = "✅" if good == len(runs) else ("🚧" if runs[0]["gap"] else "❌")
        if 0 < good < len(runs):
            mark = f"⚠️ {good}/{len(runs)}"
        out.append(f'| {mark} | {case_id} | {runs[0]["title"]} | '
                   f'{sum(r["cost"] for r in runs) / len(runs):.3f} | '
                   f'{statistics.mean(r.get("to_card", 0) for r in runs):.0f} | '
                   f'{statistics.mean(r["seconds"] for r in runs):.0f} |')
    wrong = [r for r in results if not r["passed"]]
    if wrong:
        out += ["", "### Wat misging", ""]
    for r in wrong:
        out.append(f'**{r["id"]}** ({r["wish"]}): {r["title"]}')
        for label, detail in r["failed"]:
            out.append(f"- ✗ {label}: {detail}")
        for t in r["turns"]:
            answer = " ".join(t["answer"].split())
            out.append(f'- Jesse: "{t["question"]}"')
            out.append(f'- Chat ({", ".join(t["lookups"]) or "geen look-ups"}): '
                       f'"{answer[:500]}{"…" if len(answer) > 500 else ""}"')
            if t["card"]:
                out.append(f'- Kaart: {t["card"]}')
        out.append("")
    return "\n".join(out) + "\n"


URL = ("https://www.jumbo.com/producten/"
       "liga-evergreen-koekjes-krenten-6-x-2-stuks-225g-208912STK")


def _live() -> str:
    """TEMPORARY, never merged: can a hosted server read Jumbo's product page,
    and does Claude's own web fetch give the photo's address?"""
    import requests
    out = ["", "### Jumbo's page, from a hosted server", ""]
    for who, agent in (("browser", importer._JUMBO_UA), ("app", importer._OFF_UA)):
        begin = time.monotonic()
        try:
            r = requests.get(URL, headers={"User-Agent": agent, "Accept-Language": "nl"},
                             timeout=(3, 8))
            body = r.content.decode("utf-8", "replace")
            facts = importer._PageFacts(body)
            out.append(f"- {who}: HTTP {r.status_code}, {len(body)} chars, "
                       f"{time.monotonic() - begin:.1f} s, server {r.headers.get('server')}, "
                       f"ended at {r.url}")
            out.append("  - og: " + json.dumps({k: v for k, v in facts.meta.items()
                                                if k.startswith("og:") and "desc" not in k}))
            out.append("  - json-ld: " + json.dumps(importer._product_in(facts.data))[:900])
        except Exception as problem:  # noqa: BLE001
            out.append(f"- {who}: {type(problem).__name__}: {str(problem)[:200]}")
    got = importer.shop_page(URL)
    out.append(f"- shop_page: {json.dumps(got)}")
    if got["image"]:
        r = requests.get(got["image"], headers={"User-Agent": importer._OFF_UA}, timeout=8)
        out.append(f"- photo: HTTP {r.status_code}, {r.headers.get('content-type')}, "
                   f"{len(r.content)} bytes, CORS {r.headers.get('access-control-allow-origin')}")
    try:
        import anthropic
        begin = time.monotonic()
        reply = anthropic.Anthropic(timeout=30).messages.create(
            model=chat.MODELS["fast"], max_tokens=200,
            tools=[{"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 1,
                    "max_content_tokens": 3000}],
            messages=[{"role": "user", "content": f"Fetch {URL} and then answer only: ok"}])
        out.append(f"- web_fetch: {time.monotonic() - begin:.1f} s, "
                   f"{reply.usage.input_tokens} in, {reply.usage.output_tokens} out")
        for block in reply.content:
            if block.type == "web_fetch_tool_result":
                words = json.dumps(block.model_dump().get("content"), ensure_ascii=False)
                at = words.find("og:image")
                out.append(f"  - {len(words)} chars, og:image at {at}: "
                           f"{words[:500]!r} ... {words[max(0, at - 20):at + 200]!r}")
    except Exception as problem:  # noqa: BLE001
        out.append(f"- web_fetch: {type(problem).__name__}: {str(problem)[:300]}")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", default="fast", choices=sorted(chat.MODELS))
    parser.add_argument("--only", default="", help="case ids, comma separated")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--out", default="bench/out")
    parser.add_argument("--max-cost", type=float, default=0.10,
                        help="start no new situation once the round cost this much")
    args = parser.parse_args(argv)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("No ANTHROPIC_API_KEY: nothing to run the bench with.", file=sys.stderr)
        return 2
    name = chat.MODELS[args.model]
    os.environ["NUTRITION_ASSISTANT_MODEL"] = name
    os.environ["NUTRITION_ASSISTANT_BUDGET"] = "1000"     # --max-cost is the limit here
    wanted = {w.strip() for w in args.only.split(",") if w.strip()}
    chosen = [c for c in cases() if not wanted or c.id in wanted]
    missing = wanted - {c.id for c in chosen}
    if missing:
        print(f"Unknown case(s): {', '.join(sorted(missing))}", file=sys.stderr)
        return 2
    live = _live()                       # TEMPORARY: what a hosted server gets
    started = time.monotonic()
    results = asyncio.run(run_all(chosen, max(1, args.repeat), args.max_cost))
    text = report(results, name, time.monotonic() - started) + live
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"report-{args.model}.md").write_text(text, encoding="utf-8")
    (out / f"results-{args.model}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
