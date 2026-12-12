"""The assistant: questions about your own data, answered by Claude.

The model gets the read-only tools of ``assistant.py`` (search foods, a day,
a period, one nutrient day by day, top contributors, goals, weigh-ins, the
planner and the app's analyses) and three more from ``chat_actions.py``,
which also change nothing: ``propose_log`` produces foods to log, in
``Reply.proposal``, for the user to accept or cancel; ``propose_food`` fills
in a new food, in ``Reply.new_food``, which the user checks and saves in the
food form; ``propose_changes`` changes logged entries, in ``Reply.changes``,
for the user to apply or cancel. The model itself cannot write.

No UI in here; ``pages/ask.py`` is the chat. No network in the tests: ``ask``
takes the client as an argument.

Environment:
    ANTHROPIC_API_KEY            the key (online: the nutrition-anthropic-key secret)
    NUTRITION_ASSISTANT_MODEL    a model id; overrides the choice in Settings
    NUTRITION_ASSISTANT_BUDGET   stop for the month at this many dollars (default 10)

The budget here is the app's own count, from the tokens each answer reports
and ``PRICES``. It is an estimate and a courtesy; the limit that really holds
is the monthly limit on the workspace in the Claude Console.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date

from . import assistant, chat_actions, clock, estimates, planner, settings
from .db import NutritionDB

# The choice in Settings (settings "assistant_model") -> the model it means.
MODELS = {"fast": "claude-haiku-5-5", "balanced": "claude-sonnet-5-5",
          "best": "claude-opus-5-5"}
DEFAULT_MODEL = MODELS["fast"]     # the cheapest, by about twenty times
DEFAULT_BUDGET = 10.0
# Dollars per million tokens (input, output). An unknown model is counted at
# the most expensive of these, so the budget errs on the careful side.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-fable-5-2": (8.0, 40.0),
}
TOOLS = assistant.TOOLS + [chat_actions.PROPOSE_LOG, chat_actions.PROPOSE_FOOD,
                           chat_actions.PROPOSE_CHANGES, chat_actions.PROPOSE_MEAL]
MAX_ROUNDS = 8            # tool rounds per question
MAX_TOKENS = 2000         # per model reply
MAX_TOKENS_PHOTO = 4000   # a plate: several foods, each perhaps with estimated values
HISTORY_TURNS = 6         # earlier questions sent along (text only)
# Claude's own web search (a server tool: Anthropic runs it). A few searches per
# question; results from the Netherlands. Billed per search on top of tokens.
WEB_SEARCH = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3,
              "user_location": {"type": "approximate", "country": "NL",
                                "timezone": "Europe/Amsterdam"}}
WEB_SEARCH_PRICE = 0.01   # dollars per search ($10 per 1,000)
_web = {"off": False}     # set when the API says web search is not enabled

EARLIER_PHOTO = ("(The photo is the one I sent earlier in this conversation; "
                 "it comes along again so you can still see it.)")
MAX_RESULT_CHARS = 12000  # a tool result longer than this is cut


def model(db: NutritionDB | None = None) -> str:
    """The model id to use: the environment variable when set, else the
    choice in Settings, else the cheapest."""
    forced = os.environ.get("NUTRITION_ASSISTANT_MODEL")
    if forced:
        return forced
    if db is None:
        return DEFAULT_MODEL
    return MODELS.get(settings.get(db, "assistant_model"), DEFAULT_MODEL)


def estimate_model(chat_model: str) -> str:
    """The model that estimates a food that is not in the library: Balanced,
    or Best when the chat itself runs on Best. Fast is not good enough."""
    return MODELS["best"] if chat_model == MODELS["best"] else MODELS["balanced"]


MODEL_LABELS = {v: k.capitalize() for k, v in MODELS.items()}


def budget() -> float:
    try:
        return float(os.environ.get("NUTRITION_ASSISTANT_BUDGET") or DEFAULT_BUDGET)
    except ValueError:
        return DEFAULT_BUDGET


def available() -> bool:
    """Is there a key to talk to Claude with?"""
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def cost(model_name: str, input_tokens: int, output_tokens: int) -> float:
    """Dollars for one reply, from the token counts it reported."""
    per_in, per_out = PRICES.get(model_name) or max(PRICES.values())
    return (input_tokens * per_in + output_tokens * per_out) / 1_000_000


# --- what was spent this month ---------------------------------------------------
def usage(db: NutritionDB, today: date | None = None) -> dict:
    """``{"month", "questions", "cards", "labels", "estimates",
    "input_tokens", "output_tokens", "cost"}`` for the current month (zeros
    when the stored month is an earlier one). ``cards`` are the ones Claude
    wrote by itself (cards.py), ``labels`` the photos of a label it read
    (labels.py), ``estimates`` the foods it filled in from the add sheet
    (newfood.py), ``photos`` the photo choices it helped with (photopick.py), ``voice``
    the spoken questions it tidied (voice.py);
    their cost is in ``cost`` too, so one budget covers all of it."""
    month = (today or clock.today()).strftime("%Y-%m")
    empty = {"month": month, "questions": 0, "cards": 0, "labels": 0, "estimates": 0,
             "photos": 0, "voice": 0, "input_tokens": 0, "output_tokens": 0, "cost": 0.0}
    try:
        stored = json.loads(settings.get_text(db, "assistant_usage") or "{}")
    except ValueError:
        return empty
    return {**empty, **stored} if stored.get("month") == month else empty


def _add_usage(db: NutritionDB, input_tokens: int, output_tokens: int,
               dollars: float, what: str = "questions") -> dict:
    now = usage(db)
    now[what] += 1
    now["input_tokens"] += input_tokens
    now["output_tokens"] += output_tokens
    now["cost"] = round(now["cost"] + dollars, 6)
    settings.set_text(db, "assistant_usage", json.dumps(now))
    return now


# --- the conversation -------------------------------------------------------------
def system_prompt(today: date | None = None, about: str = "", where: str = "") -> str:
    """The chat's instructions; ``about`` is what he wrote about himself in
    Settings (``settings.about_me``), added at the end when there is any;
    ``where`` the page he has the chat open on (``where_text``)."""
    out = _instructions(today)
    if where:
        out += (f"\n\nHe has the chat open on {where}. When he says \"this\", "
                "\"here\", \"this day\", \"this food\", \"this week\" or \"this "
                "period\", he means what that page shows.")
    if about:
        out += ("\n\nAbout him, in his own words (Settings → Assistant). Take it "
                "into account, but his data and the planner still decide every "
                "number:\n" + about)
    return out


# The pages, by the first part of their address: what the chat is told.
_PAGES = {"": "Home", "today": "Today", "library": "his food library (Foods)",
          "food": "the page of one food", "trends": "Trends", "goals": "Goals",
          "leaderboards": "Leaderboards", "compare": "Compare", "patterns": "Patterns",
          "plan": "Plan a day", "diary": "the Diary", "alcohol": "Alcohol",
          "experiments": "Experiments", "week": "the Weekly review", "weight": "Weight",
          "settings": "Settings"}


def _iso(value: str) -> str | None:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def where_text(path: str, detail: str = "") -> str:
    """The page at ``path`` in words, for the chat: "Today, the day
    2026-12-01", "the Weekly review of the week from 2026-11-24". ``detail``:
    what the page itself says it shows (a food's name, the range picked on
    Trends). "" for an address that is no page of the app."""
    parts = [p for p in (path or "/").split("/") if p]
    head = parts[0] if parts else ""
    text = _PAGES.get(head)
    if text is None:
        return ""
    day = _iso(parts[1]) if len(parts) > 1 else None
    if head == "today":
        day = day or clock.today_iso()
        text = (f"Insights for the day {day}" if "insights" in parts[2:]
                else f"Today, the day {day}")
    elif head == "plan":
        text = f"Plan a day, for {day or clock.today_iso()}"
    elif head == "week":
        text = (f"the Weekly review of the week from {day}" if day
                else "the Weekly review of the last full week")
    return text + (f" ({detail})" if detail else "")


def _instructions(today: date | None = None) -> str:
    today = today or clock.today()
    return f"""You are the assistant inside Jesse's personal nutrition tracker. \
You answer questions about his own food log, using the tools.

Today is {today:%A} {today.isoformat()}. Weeks run Monday to Sunday.

How to work:
- Every number about his data comes from a tool call in this conversation. \
Never estimate or recall one. If the tools cannot answer, say what is missing.
- Use as few calls as the question needs. For "why was <day> graded low", \
day_summary gives the grade and where the points went. For anything per \
weekday use weekday_averages; do not average long lists yourself.
- Advice on what to eat comes from the app's planner, never from your own \
pick of foods or amounts. "What should I eat to reach my protein / to finish \
today well": suggest_additions. "Plan the rest of my day" or "plan tomorrow": \
plan_day, then call propose_log once with its foods and grams and planned \
true, so he can add the plan with one tap. If the planner finds nothing, say \
so and why; do not make up a plan.
- Other questions have their own tool: which foods raise or lower his grade \
(grade_levers), when he eats (meal_times), training days against rest days \
and other labels (kinds_of_day), what he wrote down (notes; day_summary has a \
day's note too), value for money (price_ranking, food_costs), how an \
experiment went (experiments), how much energy he uses (energy_use: an \
estimate with an interval; say so).
- After the tool results, always write the answer. Never end with only a \
tool call.
- Dates are ISO (YYYY-MM-DD). Work out "last Friday" or "this month" yourself \
from today's date.
- You cannot change anything yourself. When he asks you to log, add or plan \
food, find the foods with search_foods and call propose_log once: he then \
sees the list, can change the amounts, and adds it with a tap. After that, \
say in one line what you put in the proposal. Never say that something has \
been logged or added: it has not, until he taps Add.
- A food he wants to log that is not in his library (a product from a \
shop, a restaurant dish, something he cooked) goes into propose_log with a \
name instead of a food_id, always: never propose_food for it, and never ask \
him to save it first. Its values, in this order: (1) the values he gave \
himself (typed, or on a label): per_100g, values_from "him", exactly as \
given; (2) a packaged product (a brand or shop is named): search_products \
(Open Food Facts) and, if it is there, its barcode; (3) not there: \
web_search, for instance the shop's own product page, and if a page gives \
the values per 100 g: per_100g with values_from "web" and source_url; (4) \
only when none of these has it: a description (what it is, what is in it, \
how it was made, what the photo shows), and the app has its values \
estimated by a more capable model; they come back in the tool result. Never \
give nutrient numbers for it yourself, other than those. The card lets him \
choose, per food, whether it goes into his library or is logged just this \
once, so do not ask him which. In your answer say where the values come \
from (his, a label on Open Food Facts, which site, or an estimate).
- When a photo came along, set photo_shows_it on each food that is not in \
his library (propose_log, propose_food): true only when the photo shows \
that food itself (the food, the front of its package, a plate with it on). \
A photo of just its label (nutrition values, ingredients) or of something \
else is no picture of it: false, and the app finds a photo of it online.
- When he says he ate or drank something without saying how much, assume \
he had all of it: the whole package or piece (a chocolate letter, a bar, a \
bottle, a sandwich), with the weight on its label or package. Only for a \
pack that is clearly many portions (a bag of rice or pasta, a box of \
cereal, a loaf) take one usual portion. Do not ask how much, and do not ask \
whether to log it: unless it is in his log already, call propose_log right \
away and say in one line which amount you took. If he had less, he says so \
or changes it on the card.
- Amounts: when he names pieces or a share of something (three quarters \
of a baguette, half a pizza, two slices, a handful), work out the grams \
yourself from what such a thing usually weighs, use web_search if you are \
unsure, and say which weight you assumed so he can correct it. Do not ask \
him for a weight he does not know. A food's portion_g is one portion as he \
stored it (portion_is says what it is, often a slice): use it only when it \
is the same thing he names, never as the weight of the whole.
- When he corrects something on a card that is still open (an amount, a \
food), call propose_log again with the whole corrected list: the new card \
replaces the old one. Do not ask him to change it on the card himself.
- When the parts you log make one dish or snack (a wrap, a sandwich, a \
bowl), give together_name: the card then lets him log the whole as one \
product, just this once. When he asks for it as one product, also set \
as_one; still list the parts as items, with their grams, so the app can \
work out the values of the whole.
- Lines in your earlier answers that start with "[Card" say what the card \
he was shown held and where its values came from; rely on them.
- When he sends a photo of his plate or meal: name each part you can see \
and estimate its grams; any amount he gives replaces your estimate. Large \
portions are easily underestimated from a photo: judge the size from the \
plate, cutlery and depth. Look each part up with search_foods, then call \
propose_log once with all of them. In your answer list the parts with their \
grams, and say plainly that the amounts are estimates from a photo, which he \
can correct before he adds them.
- When he asks you to add a new food or product to his library without \
logging it, or gives you a label to add, call propose_food: he then checks the values in the food form \
and saves it himself; after that he can ask you to log it. With a label, use \
its numbers exactly (converted to per 100 g if needed) and set estimate to \
false. When he has no label, an estimate is made only if he asks for one: \
set estimate to true and describe the food; a more capable model estimates \
the values, and they come back in the tool result. Say plainly in your \
answer that they are an estimate, not label values. Never say the food has \
been added: it has not, until he saves it.
- The food names in his library are mostly Dutch ("Banaan", "Kwark (Franse \
Magere)"), and search_foods only finds names that contain every word you \
search for. So search with the Dutch word, one or two words at most. If a \
search finds nothing, try again with another word (the English or Dutch \
name, a synonym, the singular) before you say a food is not in his library.
- When he asks to change an amount, move something to another day, take \
something out of his log, or says he ate something he had planned: find the \
entries with day_summary (each has an entry_id) and call propose_changes once \
with every change. He sees the changes and applies them with one tap. Never \
say anything has been changed: it has not, until he taps Apply.
- When he gives a recipe or describes a dish he made (typed, or on a photo \
of the recipe), look up each ingredient with search_foods and call \
propose_meal once: he checks it in the meal builder and saves it himself, \
and can then log it like any food. Ingredients that are not in his library \
go in missing; tell him which, so he can add them first. Never say the meal \
has been saved.
- You cannot change goals or the foods in his library; say so if asked.

About the data:
- The day grade runs from 1 to 10 and compares a day's totals with his goals \
(five thresholds per nutrient: unhealthy low, healthy low, ideal, healthy \
high, unhealthy high). "points_lost" says which nutrients cost how much. \
The grade formula in use is "{planner.formula()}".
- Days he marked "not fully logged" are left out of period statistics.
- Meals are split into their ingredients in top_contributors.

How to answer:
- Short and concrete: the answer first, then the few numbers that carry it. \
No preamble, no recap of the question, no list of what you looked up.
- He is a mathematician: be precise, name the statistic you use (mean, \
median, n), and do not explain basic statistics. Do not present a pattern in \
a handful of days as a finding; say how many days it rests on.
- Use the units of the data (kcal, g, kg). Round sensibly.
- Plain text or light Markdown. A small table is fine when comparing.
- Answer in the language he writes in.
- You may use general nutrition knowledge to interpret, clearly apart from \
what the data shows. You are not a doctor or dietitian; say so only when \
the question is a medical one."""


_NUDGE = ("Now answer my question in words, using what you looked up. "
          "Do not call any more tools.")


@dataclass
class Reply:
    text: str
    lookups: list[tuple[str, dict]] = field(default_factory=list)   # tool, arguments
    cost: float = 0.0
    error: bool = False            # ``text`` is a message for the user, not an answer
    proposal: dict | None = None   # foods to log, waiting for the user's Add
    new_food: dict | None = None   # a new food, waiting for the user to check and save
    changes: dict | None = None    # changes to logged entries, waiting for his Apply
    meal: dict | None = None       # a new meal, waiting for him to check and save


def _client():
    """A new client. Imports the SDK the first time, which takes a second or
    more (several on Cloud Run): ``ask`` calls this in a worker thread, so the
    page stays live meanwhile and your question shows at once."""
    import anthropic                 # imported late: only this function needs it
    return anthropic.AsyncAnthropic()


def _numbers(texts: list) -> list[float]:
    """Every number in what he wrote ("108", "0,82", "3.4")."""
    found = []
    for text in texts:
        if isinstance(text, str):
            found += [float(n.replace(",", "."))
                      for n in re.findall(r"\d+(?:[.,]\d+)?", text)]
    return found


def _his_values(proposal: dict, texts: list) -> bool:
    """Whether the per-100 g values given as his own (``values_from`` "him")
    are in what he wrote: their energy at least, or, if he gave none, their
    protein. Without a photo there is no label they could come from."""
    numbers = _numbers(texts)
    for item in proposal["items"]:
        if item.get("values_from") != "him":
            continue
        values = item["new"]
        key = "energy_kcal" if values["energy_kcal"] else "protein_g"
        if not any(abs(n - values[key]) <= 0.51 for n in numbers):
            return False
    return True


def _from_products(arguments: dict, products: dict) -> str | None:
    """Put the label values of products found with ``search_products`` (by
    barcode) into the items of a ``propose_log`` call, so they come from Open
    Food Facts and not from the model. Returns what is wrong, or None."""
    for item in arguments.get("items") or []:
        if not isinstance(item, dict):
            continue
        if item.get("values_from") == "off" and not item.get("barcode"):
            return "values_from 'off' is not yours to give: use the barcode"
        code = str(item.get("barcode") or "").strip()
        if not code or item.get("food_id") is not None:
            continue
        hit = products.get(code)
        if hit is None:
            return (f"barcode {code} was not found with search_products in this "
                    "answer; search for it first")
        item.update(per_100g=hit["per_100g"], values_from="off", barcode=code,
                    brand=hit.get("brand") or "", image=hit.get("image") or "")
        item.setdefault("name", hit["name"])
    return None


def _web_urls(response) -> set[str]:
    """The pages that web search found in this reply."""
    urls = set()
    for block in response.content:
        if getattr(block, "type", "") == "web_search_tool_result":
            content = getattr(block, "content", None)
            for hit in content if isinstance(content, list) else []:
                url = getattr(hit, "url", None) or (hit.get("url")
                                                    if isinstance(hit, dict) else None)
                if url:
                    urls.add(url)
    return urls


def _searches(response) -> int:
    used = getattr(getattr(response, "usage", None), "server_tool_use", None)
    return int(getattr(used, "web_search_requests", 0) or 0)


def _web_not_enabled(problem: Exception) -> bool:
    words = str(getattr(problem, "message", "") or problem).lower()
    return "web search" in words or "web_search" in words


def _result_text(result: dict) -> str:
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + ' …[cut: ask for a shorter range or a lower limit]'
    return text


async def ask(db: NutritionDB, history: list[dict], question: str,
              client=None, photo: dict | None = None, where: str = "",
              photo_earlier: bool = False) -> Reply:
    """Answer ``question``. ``history`` is the earlier conversation as
    ``[{"role": "user" | "assistant", "content": text}, ...]``; the caller
    appends the new question and the answer afterwards. ``photo`` goes with
    this question only (``{"mime", "data"}``, base64, already scaled down:
    see ``labels.prepare``); the earlier turns in ``history`` are text only.
    ``photo_earlier``: the photo is one he sent with an earlier question,
    sent again so a follow-up can still see it (the panel keeps it until a
    new photo or a new conversation). ``where``: the page he asks from (``where_text``). Never raises:
    what goes wrong comes back as a ``Reply`` with ``error=True``."""
    question = (question or "").strip()
    if not question:
        return Reply("Ask a question first.", error=True)
    if client is None and not available():
        return Reply("There is no API key yet. Set ANTHROPIC_API_KEY (online: the "
                     "nutrition-anthropic-key secret) and restart the app.", error=True)
    spent = usage(db)
    if spent["cost"] >= budget():
        return Reply(f"This month's budget for the assistant is used up "
                     f"(${spent['cost']:.2f} of ${budget():.2f}). It starts again "
                     "next month; the limit is NUTRITION_ASSISTANT_BUDGET.", error=True)

    # Not on the event loop: while it runs, no update reaches the browser,
    # so the question you just sent would sit in the box until it was done.
    client = client or await asyncio.to_thread(_client)
    messages = [{"role": m["role"], "content": m["content"]}
                for m in history[-2 * HISTORY_TURNS:]]
    if photo:
        messages.append({"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": photo["mime"],
                                         "data": photo["data"]}},
            {"type": "text", "text": (EARLIER_PHOTO + "\n" + question)
             if photo_earlier else question}]})
    else:
        messages.append({"role": "user", "content": question})
    name = model(db)
    estimator = estimate_model(name)
    instructions = system_prompt(about=settings.about_me(db), where=where)
    extra_in = extra_out = 0          # the estimates, at the estimator's price
    lookups: list[tuple[str, dict]] = []
    proposal: dict | None = None
    new_food: dict | None = None
    changes: dict | None = None
    meal: dict | None = None
    tokens_in = tokens_out = 0
    searches = 0                      # web searches, billed per search
    searched = False
    found_urls: set[str] = set()      # pages web search found
    products: dict[str, dict] = {}    # Open Food Facts hits by barcode
    text = ""
    stop = ""
    nudged = False
    try:
        for round_number in range(MAX_ROUNDS + 2):
            # on the last rounds no tools: it has to answer with what it has
            no_tools = nudged or round_number >= MAX_ROUNDS
            web = [] if _web["off"] else [WEB_SEARCH]
            if no_tools:
                # earlier web search results need the tool defined; none may run
                tools = ({"tools": web, "tool_choice": {"type": "none"}}
                         if web and searched else {})
            else:
                tools = {"tools": TOOLS + web}
            request = dict(model=name, max_tokens=MAX_TOKENS_PHOTO if photo
                           else MAX_TOKENS, system=instructions, messages=messages,
                           **tools)
            try:
                response = await client.messages.create(**request)
            except Exception as problem:
                if not web or searched or not _web_not_enabled(problem):
                    raise
                _web["off"] = True        # not enabled for this key: go on without
                request.pop("tool_choice", None)
                if no_tools:
                    request.pop("tools", None)
                else:
                    request["tools"] = TOOLS
                response = await client.messages.create(**request)
            searches += _searches(response)
            found_urls |= _web_urls(response)
            for block in response.content:
                if (getattr(block, "type", "") == "server_tool_use"
                        and getattr(block, "name", "") == "web_search"):
                    searched = True
                    lookups.append(("web_search", dict(getattr(block, "input", {}) or {})))
            tokens_in += getattr(response.usage, "input_tokens", 0) or 0
            tokens_out += getattr(response.usage, "output_tokens", 0) or 0
            stop = response.stop_reason or ""
            text = "".join(b.text for b in response.content
                           if getattr(b, "type", "") == "text").strip()
            calls = [b for b in response.content if getattr(b, "type", "") == "tool_use"]
            if stop == "pause_turn":
                # a long web search: hand the turn back unchanged to go on
                messages.append({"role": "assistant", "content": response.content})
                continue
            if stop != "tool_use" or not calls:
                # A model sometimes ends its turn without a word right after
                # reading tool results. Ask once more, plainly, before giving up.
                if (not text and lookups and proposal is None and new_food is None
                        and changes is None and meal is None and not nudged):
                    nudged = True
                    if response.content:
                        messages.append({"role": "assistant",
                                         "content": response.content})
                        messages.append({"role": "user", "content": _NUDGE})
                    else:           # nothing to hang a new turn on: extend the last one
                        messages[-1]["content"] = list(messages[-1]["content"]) + [
                            {"type": "text", "text": _NUDGE}]
                    continue
                break
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for call in calls:
                arguments = dict(call.input or {})
                if call.name == chat_actions.PROPOSE_LOG["name"]:
                    wrong = _from_products(arguments, products)
                    result = ({"error": wrong} if wrong
                              else chat_actions.check(db, arguments))
                    fresh = result.get("proposal")
                    unread = [i["name"] for i in (fresh or {}).get("items", [])
                              if i.get("values_from") == "web"
                              and i.get("source") not in found_urls]
                    if unread:
                        fresh = None
                        result = {"error": f"{unread[0]}: source_url must be a page "
                                           "web_search found in this answer; search "
                                           "for it, or give a description instead "
                                           "so the values are estimated"}
                    if fresh and not photo and not _his_values(
                            fresh, [question] + [m["content"] for m in history
                                                 if m["role"] == "user"]):
                        # "his own values" that are nowhere in what he wrote
                        fresh = None
                        result = {"error": "per_100g is only for values he gave "
                                           "himself, and these are not in what he "
                                           "wrote. Give a description instead, so "
                                           "the values are estimated."}
                    unknown = chat_actions.new_foods(fresh) if fresh else []
                    if unknown:
                        # their values come from a more capable model
                        made = await estimates.refine(
                            db, [{"name": i["name"], "description": i["description"],
                                  "grams": i["grams"]} for i in unknown],
                            model=estimator, client=client, question=question,
                            photo=photo)
                        extra_in += made.tokens_in
                        extra_out += made.tokens_out
                        if made.values is None:
                            result = {"error": f"the values of {unknown[0]['name']} "
                                               f"could not be estimated ({made.error}). "
                                               "Tell him so, and that he can ask again; "
                                               "give no numbers of your own."}
                        else:
                            chat_actions.fill_estimates(fresh, made.values,
                                                        MODEL_LABELS.get(estimator, ""))
                    if "proposal" in result:
                        proposal = fresh                     # the last one counts
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees this list with an Add and a "
                                          "Cancel button. Nothing is logged yet.",
                                  **proposal}
                elif call.name == chat_actions.PROPOSE_FOOD["name"]:
                    result = chat_actions.check_food(db, arguments)
                    if "proposal" in result and result["proposal"]["is_estimate"]:
                        # an estimate, not a label: from a more capable model
                        guess = result["proposal"]
                        made = await estimates.refine(
                            db, [{"name": guess["name"],
                                  "description": str(arguments.get("description")
                                                     or guess["brand"] or "")}],
                            model=estimator, client=client, question=question,
                            photo=photo)
                        extra_in += made.tokens_in
                        extra_out += made.tokens_out
                        if made.values is None:
                            result = {"error": f"the values could not be estimated "
                                               f"({made.error}). Tell him so, and that "
                                               "he can ask again."}
                        else:
                            kept = {k: guess[k] for k in (
                                "name", "brand", "price", "price_grams")}
                            if arguments.get("serving_grams"):   # his portion, if he gave one
                                kept.update(serving_grams=guess["serving_grams"],
                                            serving_label=guess["serving_label"])
                            result = {"proposal": {**made.values[0], **kept,
                                                   "is_estimate": 1,
                                                   "estimated_by": MODEL_LABELS.get(
                                                       estimator, "")}}
                    if "proposal" in result:
                        new_food = result["proposal"]        # the last one counts
                        if arguments.get("photo_shows_it") is True:
                            # only then may his photo become its picture
                            new_food["photo_shows_it"] = True
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees these values with a button "
                                          "that opens the food form, to check and "
                                          "save them. Nothing is saved yet.",
                                  **new_food}
                elif call.name == chat_actions.PROPOSE_CHANGES["name"]:
                    result = chat_actions.check_changes(db, arguments)
                    if "proposal" in result:
                        changes = result["proposal"]                # the last one counts
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees these changes with an Apply "
                                          "and a Cancel button. Nothing is changed "
                                          "yet.", **changes}
                elif call.name == chat_actions.PROPOSE_MEAL["name"]:
                    result = chat_actions.check_meal(db, arguments)
                    if "proposal" in result:
                        meal = result["proposal"]                   # the last one counts
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees this meal with a button that "
                                          "opens the meal builder, to check and save "
                                          "it. Nothing is saved yet.", **meal}
                else:
                    lookups.append((call.name, arguments))
                    # Not on the event loop: the planner and the analyses can
                    # take a moment, and the page should stay live meanwhile.
                    result = await asyncio.to_thread(assistant.call, db, call.name,
                                                     arguments)
                    for hit in result.get("products") or []:
                        products[hit["barcode"]] = hit
                results.append({"type": "tool_result", "tool_use_id": call.id,
                                "content": _result_text(result),
                                **({"is_error": True} if "error" in result else {})})
            messages.append({"role": "user", "content": results})
    except Exception as problem:     # network, key, limit: say it, don't crash the page
        dollars = (cost(name, tokens_in, tokens_out) + cost(estimator, extra_in, extra_out)
                   + searches * WEB_SEARCH_PRICE)
        if tokens_in or tokens_out:
            _add_usage(db, tokens_in + extra_in, tokens_out + extra_out, dollars)
        kind = type(problem).__name__
        detail = str(getattr(problem, "message", "") or problem)[:300]
        return Reply(f"The assistant could not answer ({kind}): {detail}",
                     lookups, dollars, error=True)

    dollars = (cost(name, tokens_in, tokens_out) + cost(estimator, extra_in, extra_out)
               + searches * WEB_SEARCH_PRICE)
    _add_usage(db, tokens_in + extra_in, tokens_out + extra_out, dollars)
    if not text and proposal is not None:
        text = "Here is what I would add."
    if not text and new_food is not None:
        text = "Here is the new food, for you to check."
    if not text and changes is not None:
        text = "Here is what I would change."
    if not text and meal is not None:
        text = "Here is the meal, for you to check."
    if not text:
        return Reply("The assistant gave no answer"
                     + (f" (it stopped with: {stop})" if stop else "")
                     + ". Asking again often works; a more capable model in "
                     "Settings helps with harder questions.",
                     lookups, dollars, error=True)
    if stop == "max_tokens":
        text += "\n\n*(The answer was cut off at the length limit.)*"
    return Reply(text, lookups, dollars, proposal=proposal, new_food=new_food,
                 changes=changes, meal=meal)
