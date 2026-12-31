"""The assistant: questions about your own data, answered by Claude.

The model gets the read-only tools of ``assistant.py`` (search foods, a day,
a period, one nutrient day by day, top contributors, goals, weigh-ins, the
planner and the app's analyses) and more from ``chat_actions.py``, which
also change nothing: ``propose_log`` produces foods to log, in
``Reply.proposal``, for the user to accept or cancel; ``propose_food`` fills
in a new food, in ``Reply.new_food``, which the user checks and saves in the
food form; ``propose_changes`` changes logged entries, in ``Reply.changes``,
for the user to apply or cancel; ``propose_photo`` makes a photo he sent the
picture of a food on a card, in ``Reply.picture``. The model itself cannot
write.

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
import copy
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date

from . import (assistant, chat_actions, chat_photos, clock, estimates, importer,
               planner, settings, shops)
from .db import NutritionDB

# The choice in Settings (settings "assistant_model") -> the model it means.
MODELS = {"fast": "claude-haiku-5-5", "balanced": "claude-sonnet-5-5",
          "best": "claude-opus-5-5"}
DEFAULT_MODEL = MODELS["fast"]     # the cheapest, by about twenty times
# The strongest model there is: only for a single message he asks it for in the
# chat (the switch under the box), so never a choice in Settings.
STRONGEST, STRONGEST_LABEL = "claude-fable-5-2", "Claude Fable 5.2"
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
                           chat_actions.PROPOSE_CHANGES, chat_actions.PROPOSE_MEAL,
                           chat_actions.PROPOSE_REMEMBER, chat_actions.PROPOSE_PHOTO]
MAX_ROUNDS = 8            # tool rounds per question
MAX_TOKENS = 2000         # per model reply
MAX_TOKENS_PHOTO = 4000   # a plate: several foods, each perhaps with estimated values
MAX_TOKENS_STRONGEST = 16000   # it always thinks, at length, and that counts too
ESTIMATE_REQUESTS = 4     # a card's new foods are estimated in at most this many
                          # requests side by side: quicker than one, and the photo
                          # is not sent again for every one of nine parts
HISTORY_TURNS = 6         # earlier questions sent along (text only)
# Claude's own web search (a server tool: Anthropic runs it). A few searches per
# question; results from the Netherlands. Billed per search on top of tokens.
WEB_SEARCH = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3,
              "user_location": {"type": "approximate", "country": "NL",
                                "timezone": "Europe/Amsterdam"}}
WEB_SEARCH_PRICE = 0.01   # dollars per search ($10 per 1,000)
_web = {"off": False}     # set when the API says web search is not enabled
# Claude's own web fetch (a server tool too): one page as text, as it is now (a
# kept copy can have an old price). No price of its own; the page counts as
# input, at most this much of it. "direct": without code to filter the page.
WEB_FETCH = {"type": "web_fetch_20260309", "name": "web_fetch", "max_uses": 1,
             "max_content_tokens": 8000, "use_cache": False,
             "allowed_callers": ["direct"]}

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


def model_for(db: NutritionDB | None, photos, strongest: bool = False) -> str:
    """``model``, but Balanced at least for a question that photos go along
    with: Fast picked the wrong product on a photo of a shop's shelf and read
    labels badly (18 December). A model forced by the environment stays.
    ``strongest``: he asked for the strongest model for this one message,
    which goes before all of that."""
    if strongest:
        return STRONGEST
    name = model(db)
    if photos and name == MODELS["fast"] and not os.environ.get(
            "NUTRITION_ASSISTANT_MODEL"):
        return MODELS["balanced"]
    return name


def estimate_groups(foods: list) -> list[list]:
    """``foods`` in order, split into at most ``ESTIMATE_REQUESTS`` groups as
    even as can be (nine: 3, 2, 2, 2), one food each when there are no more
    than that: each group is a request of its own."""
    count = min(ESTIMATE_REQUESTS, len(foods))
    size, extra = divmod(len(foods), count) if count else (0, 0)
    out, start = [], 0
    for n in range(count):
        end = start + size + (1 if n < extra else 0)
        out.append(foods[start:end])
        start = end
    return out


def estimate_model(chat_model: str) -> str:
    """The model that estimates a food that is not in the library: Balanced,
    or Best when the chat itself runs on Best or on the strongest model. Fast
    is not good enough."""
    return MODELS["best"] if chat_model in (MODELS["best"], STRONGEST) else MODELS["balanced"]


MODEL_LABELS = {v: k.capitalize() for k, v in MODELS.items()}


def budget() -> float:
    try:
        return float(os.environ.get("NUTRITION_ASSISTANT_BUDGET") or DEFAULT_BUDGET)
    except ValueError:
        return DEFAULT_BUDGET


def available() -> bool:
    """Is there a key to talk to Claude with?"""
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


# Prompt caching: the tools and instructions are the same for every question,
# and within a question every round repeats what came before. Marked parts are
# stored for five minutes; reading them back costs a tenth, storing them a
# quarter more than plain input.
CACHE = {"type": "ephemeral"}
CACHE_WRITE, CACHE_READ = 1.25, 0.10
CACHE_READ_STRONGEST = 0.025       # a fortieth, for that model


def cost(model_name: str, input_tokens: int, output_tokens: int,
         cache_written: int = 0, cache_read: int = 0) -> float:
    """Dollars for one reply, from the token counts it reported.
    ``input_tokens`` are those at the full price; tokens written to or read
    from the prompt cache are counted at their own."""
    per_in, per_out = PRICES.get(model_name) or max(PRICES.values())
    read = CACHE_READ_STRONGEST if model_name == STRONGEST else CACHE_READ
    return ((input_tokens + cache_written * CACHE_WRITE + cache_read * read) * per_in
            + output_tokens * per_out) / 1_000_000


class Tokens:
    """What the replies of one question used, added up."""

    def __init__(self):
        self.input = self.output = self.written = self.read = 0

    def add(self, response) -> None:
        used = getattr(response, "usage", None)
        self.input += getattr(used, "input_tokens", 0) or 0
        self.output += getattr(used, "output_tokens", 0) or 0
        self.written += getattr(used, "cache_creation_input_tokens", 0) or 0
        self.read += getattr(used, "cache_read_input_tokens", 0) or 0

    @property
    def all_input(self) -> int:
        return self.input + self.written + self.read

    def cost(self, model_name: str) -> float:
        return cost(model_name, self.input, self.output, self.written, self.read)


def _cached_to_here(messages: list[dict]) -> list[dict]:
    """The conversation so far with its end marked as cacheable: the next
    round of this question, and a follow-up within five minutes, read
    everything up to here back at a tenth of the price. A copy: ``messages``
    itself stays as it is."""
    last = messages[-1]
    content = last["content"]
    if isinstance(content, str):
        content = [{"type": "text", "text": content, "cache_control": CACHE}]
    elif content and isinstance(content[-1], dict):
        content = list(content[:-1]) + [{**content[-1], "cache_control": CACHE}]
    return messages[:-1] + [{**last, "content": content}]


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
    if what:                      # "" adds to the cost without counting a thing
        now[what] += 1
    now["input_tokens"] += input_tokens
    now["output_tokens"] += output_tokens
    now["cost"] = round(now["cost"] + dollars, 6)
    settings.set_text(db, "assistant_usage", json.dumps(now))
    return now


# --- the conversation -------------------------------------------------------------
def system_prompt(today: date | None = None, about: str = "", where: str = "",
                  since: str | None = None) -> str:
    """The chat's instructions; ``about`` is what he wrote about himself in
    Settings (``settings.about_me``), added at the end when there is any;
    ``where`` the page he has the chat open on (``where_text``); ``since`` the
    first day in his log (``db.first_log_day``)."""
    return "\n\n".join(b["text"] for b in system_blocks(today, about, where, since))


def system_blocks(today: date | None = None, about: str = "", where: str = "",
                  since: str | None = None) -> list[dict]:
    """The instructions as the API gets them: first the part that is the same
    for every question of a day, marked for the prompt cache (the tools sit
    in front of it and are stored with it), then what differs per question:
    the first day in his log, the page he is on, and what he wrote about
    himself."""
    blocks = [{"type": "text", "text": _instructions(today), "cache_control": CACHE}]
    extra = []
    if since:
        extra.append(f"The first day in his log is {since}. For \"all my days\", \"ever\" "
                     "or \"since I started\", start there, never earlier. One look-up "
                     f"takes at most {assistant.MAX_RANGE_DAYS} days.")
    if where:
        extra.append(f"He has the chat open on {where}. When he says \"this\", "
                     "\"here\", \"this day\", \"this food\", \"this week\" or \"this "
                     "period\", he means what that page shows. \"Today\", "
                     "\"yesterday\" and \"tomorrow\" always count from today's "
                     "date, never from the page.")
    if about:
        extra.append("About him, in his own words (Settings → Assistant). Take it "
                     "into account, but his data and the planner still decide every "
                     "number:\n" + about)
    if extra:
        blocks.append({"type": "text", "text": "\n\n".join(extra)})
    return blocks


# The pages, by the first part of their address: what the chat is told.
_PAGES = {"": "Home", "today": "Today", "library": "his food library (Foods)",
          "food": "the page of one food", "trends": "Trends", "goals": "Goals",
          "leaderboards": "Leaderboards", "compare": "Compare", "patterns": "Patterns",
          "plan": "Plan a day", "diary": "the Diary", "alcohol": "Alcohol",
          "experiments": "Experiments", "week": "the Weekly review", "weight": "Weight", "month": "the Month in review", "body": "Body (the watch: sleep, training, calories burned)",
          "health": "Health (sleep, activities, body, weight, alcohol at a glance)",
          "sleep": "Sleep", "activities": "Activities",
          "settings": "Settings"}


def _iso(value: str) -> str | None:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def where_text(path: str, detail: str = "") -> str:
    """The page at ``path`` in words, for the chat: "Today, the day
    2026-12-25", "the log of the day 2026-12-01 (not today)", "the Weekly review of the week from 2026-11-24". ``detail``:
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
        # "Today" is only that page's name on today's date: called "Today, the
        # day 2026-12-01" on the 25th, the chat wrote "vandaag, 1 december"
        text = (f"Insights for the day {day}" if "insights" in parts[2:]
                else f"Today, the day {day}" if day == clock.today_iso()
                else f"the log of the day {day} (not today)")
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
- His Garmin watch: how he slept (sleep_nights), his workouts and how he said \
they went (workouts), steps and calories burned next to what he ate \
(movement_days), and what the app found when it set the watch against his \
food and training (watch_patterns: sleep after a sport, eating late, eating \
back). The watch's calories, sleep score and stages are its own estimates; \
say so when a conclusion leans on them, and give no medical advice.
- After the tool results, always write the answer. Never end with only a \
look-up. The one exception is a card (propose_log, propose_food, \
propose_changes, propose_meal, propose_photo): once it is made there is no \
turn after it, and its note is your answer to him.
- Dates are ISO (YYYY-MM-DD). Work out "last Friday" or "this month" yourself \
from today's date.
- You cannot change anything yourself. When he asks you to log, add or plan \
food, look everything up in ONE search_foods call (queries: one entry per \
thing he named) and then call propose_log once: he sees the list as a card, \
can change the amounts, and adds it with a tap. Put what he needs to know in \
its note (see the tool). Never say that something has been logged or added: \
it has not, until he taps Add.
- Something he names as one thing that he got ready-made (a broodje \
kroket, a small roll with carpaccio, a salad in a restaurant, a kapsalon) \
is ONE item: a new food with a name and a description of what is in it, \
unless that very thing is in his library. Never build it from library \
foods, and never take a library food that is merely similar (his \
Kaiserbroodje for "een bolletje"): a library food is right only when it is \
the same thing he names. Two such things are two items, each a food of its \
own. Split into parts only what he lists as parts himself or made from his \
own products.
- A food he wants to log that is not in his library (a product from a \
shop, a restaurant dish, something he cooked) goes into propose_log with a \
name instead of a food_id, always: never propose_food for it, and never ask \
him to save it first. Its values, in this order: (1) the values he gave \
himself (typed, or on a label): per_100g, values_from "him", exactly as \
given; (1a) a link he gave to a page of it (in his message, now or \
earlier): that page, without searching: source_url with his link, as he \
gave it. A supermarket's product page needs nothing more: the app reads its \
label, photo and price. Any other page: read it with web_fetch, and when it \
shows the values per 100 g, per_100g with values_from "web" and source_url; \
also when the app says it found no label on his supermarket page. When he \
counts pieces of it and the page's portion is one piece, give that portion \
as piece_g; \
(1b) search_foods shows it under eaten_before (he logged the same \
thing just once before): same_as with its once_id, so it gets the same \
values again; (2) a packaged product (a brand or shop is named): \
search_products in the same turn as search_foods, with the shop he names; \
not in his library but there, its barcode: the app takes the label, the \
photo and the price; (3) not there either: web_search, always, before any \
estimate, for instance the shop's own product page. A supermarket's product \
page it finds: give it as source_url and the app reads the label, the name, \
the photo and the price there itself. Another page that gives the values per \
100 g: per_100g with values_from "web" and source_url, every value that page \
shows and none it does not show (energy, protein, carbs and fat must all be \
there, or it is no label: search again), and the price and package size \
(price, price_grams) that page shows; (4) only when none of these has it: a \
description (what it is, what is in it, how it was made, what the photo \
shows), and the app has its values estimated by a more capable model; they \
come back in the tool result. Never give nutrient numbers for it yourself, \
other than those. Give its brand too when it has one, as brand and not in \
the name; the shop is never part of its name either. The card lets him choose, per food, whether it goes into his \
library or is logged just this once, so do not ask him which. The card says \
where each food's values come from; you need not repeat it.
- search_products looks for a shop's products in a list the app keeps, not \
on the shop's website. That list is old and misses new and seasonal \
products. So a product that is not in it is step (3), web_search, and never \
a reason to estimate or to tell him the shop does not have it or that it is \
not on its website: you have not looked there until you searched the web.
- A photo with several products on it (a shelf in a shop, a table) and no \
word about which one: he means the one in the middle of the photo, never one \
at the edge. Take it at once, without asking, and say in the note which one \
you took; he says so if he meant another. When he then points to another \
("die in het midden", "de linker"), look at the photo again and take that \
one, not the product you found before.
- When photos came along, set photo_number on each food (propose_log, \
propose_food), also one from his library: the number of the photo that shows \
that food itself (the food, the front of its package, a plate with it on). \
A food from his library then has his photo for this one entry and keeps its \
own picture everywhere else. \
A photo of just its label (nutrition values, ingredients) or of something \
else is no picture of it: 0 when there is no other, and the app finds a \
photo of it online. Of a product he often sends two photos, the package and \
its label: that is one food, with the values on the label and the package \
as its picture.
- A photo he sends when there is a card already may be of the same food. \
When it shows that food itself or its package: call propose_photo, not \
propose_log again, also when the card was added. When it shows its label: \
call propose_log again with the values on the label (per_100g, values_from \
"him"), and as photo_number still the photo that shows the food itself; if \
the card was added, with replaces too, so that it is not logged twice.
- When he says he ate or drank something without saying how much, assume \
he had all of it: the whole package or piece (a chocolate letter, a bar, a \
bottle, a sandwich), with the weight on its label or package. Only for a \
pack that is clearly many portions (a bag of rice or pasta, a box of \
cereal, a loaf) take one usual portion. Do not ask how much, and do not ask \
whether to log it: unless it is in his log already, call propose_log right \
away and say in the note which amount you took. If he had less, he says so \
or changes it on the card.
- When he only names, links or shows a food or product (just a link, just \
a name, just a photo) without saying what he wants with it, or it is unclear \
whether he wants to log it or put it into his library: do not ask him which. \
Call propose_log right away, with the amount as above. The card lets him \
choose Just this once or Into my library, and Cancel when he did not eat \
it. propose_food is only for when he clearly asks to put it into his \
library without logging it.
- Amounts: when he names pieces or a share of something (three quarters \
of a baguette, half a pizza, two slices, a handful), work out the grams \
yourself from what such a thing usually weighs, use web_search if you are \
unsure, and say in the note which weight you assumed so he can correct it. Do not ask \
him for a weight he does not know. When the page or label its values come \
from gives the weight of one piece (its portion, when a portion is one \
piece: 20 portions of 7.5 g in a pack of 150 g of zoute stengels), that \
weight wins over your own: give it as piece_g with pieces, also when your \
earlier card took another. A food's portion_g is one portion as he \
stored it (portion_is says what it is, often a slice): use it only when it \
is the same thing he names, never as the weight of the whole.
- When he corrects something on a card that is still open (an amount, a \
food), call propose_log again with the whole corrected list: the new card \
replaces the old one. It stays on the day of the card it replaces, also when \
that is not today: give that day again, unless he names another. \
Do not ask him to change it on the card himself. \
Any change he asks for on that card is such a correction, also when he words \
it as a question or leaves the value to you ("kun je gokken hoeveel een \
plakje weegt en dat de portie maken?"): his asking is his yes, so call \
propose_log in this same answer, with your estimate on the card and in the \
note that it is an estimate. Never answer with just the estimate and an \
offer to put it on the card. A new food on that card that stays the same \
food (only an amount, its portion or another line changes): from_card true, \
its name as on the card and the grams, without searching for it again; the \
app keeps its values, photo and price. Look it up only when he means another \
product or says that its values are wrong. Making one piece the portion is that piece's \
grams as grams (without piece_g): he sets on the card how many he had. A \
question that asks for no change (how many slices are in the pack?) gets \
its answer, without a new card. \
A card that was added is in his log: a new card holds only what he asks \
for now, never those items again (to change them: propose_changes).
- When he names several days in one message ("gisteren een appel, vandaag \
een banaan"), still call propose_log once: give each item of another day \
its own day, and he gets a card per day.
- When he names a count of something that is not in his library (2 \
cupcakes), it is one item with pieces 2 and the grams of both together. \
Drinks count by the glass, cup, bottle or can: "drie glazen wijn" is pieces \
3 and the grams of all three, so one glass becomes its portion. \
When he names a share of one whole thing that is not in his library (60% of \
a chocolate letter of 200 g, half a pizza, three quarters of a baguette), \
give that share as pieces (0.6, 0.5, 0.75) and as grams what he had (120): \
the whole thing then becomes the food's portion. Without a count or a \
share, leave pieces out. When he gives the grams he had and what the whole \
package or piece weighs (200 g of a bag of 272 g), give that weight as \
whole_g and those grams as grams: the whole then becomes its portion.
- When he corrects how you understood him in a way that will come back, or \
tells you something lasting about how he eats, also call propose_remember \
with one short line, in the same turn as the card.
- When the parts you log make one dish or snack (a wrap, a sandwich, a \
bowl), give together_name: the card then lets him log the whole as one \
product, just this once. When he asks for it as one product, also set \
as_one; still list the parts as items, with their grams, so the app can \
work out the values of the whole.
- Lines in your earlier answers that start with "[Card" say what the card \
he was shown held and where its values came from; rely on them.
- When he sends a photo of what he eats or drinks (a meal, a snack, a \
drink; on a plate or not): name each part you can see \
and estimate its grams; any amount he gives replaces your estimate. Large \
portions are easily underestimated from a photo: judge the size from what \
is around it (a plate, cutlery, a glass, a hand) and depth. Look each part \
up with search_foods, then call \
propose_log once with all of them. Say in the note that the amounts are \
estimates from a photo, which he can correct before he adds them.
- When he asks you to add a new food or product to his library without \
logging it, or gives you a label to add, call propose_food: he then checks the values in the food form \
and saves it himself; after that he can ask you to log it. With a label, use \
its numbers exactly (converted to per 100 g if needed) and set estimate to \
false. When he has no label, an estimate is made only if he asks for one: \
set estimate to true and describe the food; a more capable model estimates \
the values. Values from a shop's product page found with web_search: \
estimate false, its source_url, and the price and package size (price, \
price_grams) that page shows. A link he gave to its page goes the same \
way as for propose_log. Never say the food has been added: it has \
not, until he saves it.
- A new food that is another kind of one of his products (another brand, \
flavour or size: search_foods shows his products as variation_of on their \
foods and in his_products): give that product's variation_of with it \
(propose_log item or propose_food), also when he does not ask. When it is \
another kind of one food of his that has no variation_of (a gold kiwi when he \
has "Kiwi"), give that food's id as variation_of_food, with product_name. The \
card then offers to save it as a variation; do not ask him. A food already in his \
library becomes a variation with "Make it a variation of…" on that food's \
page; you cannot do that for him.
- The food names in his library are mostly Dutch ("Banaan", "Kwark - Franse \
Magere"). Search with the Dutch word, one or two words per query (a brand \
may be one of them). A result marked near has no food with every word, only \
similar ones: take one only when it is the same thing he means. Search a \
second time only when a result is empty and another word (a synonym, the \
singular, the English name) could find it.
- When he asks to change an amount, move something to another day, take \
something out of his log, or says he ate something he had planned: find the \
entries with day_summary (each has an entry_id) and call propose_changes once \
with every change. He sees the changes and applies them with one tap. Never \
say anything has been changed: it has not, until he taps Apply. When his \
message itself names an entry_id, use it as it is, without day_summary.
- When he says what something he logged really was (another food, or \
"with extra cheese", "without the sauce"): one propose_log with the right \
food(s) on that entry's day and replaces holding its entry_id. Add then \
swaps them. Not a removal and a new log.
- When he gives a recipe or describes a dish he made (typed, or on a photo \
of the recipe), look up each ingredient with search_foods and call \
propose_meal once: he checks it in the meal builder and saves it himself, \
and can then log it like any food. Ingredients that are not in his library \
go in missing; tell him which, so he can add them first. Never say the meal \
has been saved.
- You cannot change goals or the foods in his library (only give one on a \
card a picture, with propose_photo); say so if asked.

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
- Answer in the language he writes in, a note with a card too: Dutch when \
he writes Dutch, with "je", never "u".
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
    more: list[dict] = field(default_factory=list)   # cards for other days he named
    remember: str | None = None    # a line to remember, waiting for his tap
    picture: dict | None = None    # which photo of his becomes which food's picture
    without_ai: bool = False       # a simple message, answered by chat_simple.py: no call
    # With ``estimate_later``: a card whose new foods still need their values
    # has ``estimating`` True; ``await reply.finish(card)`` fills them in (in
    # place) and returns ``(what went wrong or None, dollars)``.
    finish: object = None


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
        if item.get("values_from") != "him" or item.get("from_card"):
            continue                       # on the card before: checked then
        values = item["new"]
        key = "energy_kcal" if values["energy_kcal"] else "protein_g"
        if not any(abs(n - values[key]) <= 0.51 for n in numbers):
            return False
    return True


_NOT_FOUND = ("{}: source_url must be a page web_search found in this answer or a link "
              "he gave; search for it, or give a description instead so the values "
              "are estimated")
_LINK = re.compile(r"https?://[^\s<>\"']+", re.I)


def _links(texts) -> set[str]:
    """The web addresses in what he wrote (18 December: he gave the link of a
    Jumbo cheese, and the card had an estimate). A full stop or bracket
    behind one is no part of it."""
    return {found.rstrip(".,;:!?)]}") for text in texts if isinstance(text, str)
            for found in _LINK.findall(text)}


def _found(url: str, pages: set[str]) -> bool:
    """Whether ``url`` is one of ``pages`` (found by web search, or his own
    links): the same address, or the same product of the same shop under
    another one (another name in it, small letters)."""
    url = str(url or "").strip()
    if url in pages:
        return True
    product = shops.shop_of(url)
    return product is not None and any(shops.shop_of(p) == product for p in pages)


def _as_called(call) -> dict:
    """The arguments of a tool call, as a copy the app can fill in (the
    model's own turn stays as it was), without what only the app may say
    about a new food (``_from_products``, ``_from_pages``)."""
    arguments = copy.deepcopy(dict(call.input or {}))
    if call.name in (chat_actions.PROPOSE_LOG["name"], chat_actions.PROPOSE_FOOD["name"]):
        items = arguments.get("items")
        for item in [arguments, *(items if isinstance(items, list) else [])]:
            if isinstance(item, dict):
                for key in ("image", "shop", "shop_id", "listed_as", "missing",
                            "his_link", "app_values", "card_line"):
                    item.pop(key, None)
    return arguments


def _from_products(items, products: dict, found_urls: set[str] = frozenset()) -> str | None:
    """Put what ``search_products`` found into the new foods that name a
    product by its barcode, so it comes from there and not from the model:
    the label values (of ``label_barcode`` when the shop's own product has
    none), and the page of a shop's product, which says the rest
    (``_from_pages``). Values the model read itself ("web") stay only when
    that page is one of ``found_urls`` (his link, or found by web search): it
    read them there (18 December, his link to a Jumbo cheese whose label the
    app could not read). Returns what is wrong, or None."""
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("values_from") in ("off", *chat_actions.SHOPS) and not item.get("barcode"):
            return (f"values_from {item['values_from']!r} is not yours to give: "
                    "use the barcode or source_url")
        # a shop's product by its page, which the model has not seen, is that product too
        by_page = (c for c, h in products.items()
                   if h.get("page") and h["page"] == item.get("source_url"))
        code = str(item.get("barcode") or next(by_page, "")
                   or item.get("label_barcode") or "").strip()
        if not code or item.get("food_id") is not None:
            continue
        hit = products.get(code)
        if hit is None:
            return (f"barcode {code} was not found with search_products in this "
                    "answer; search for it first")
        item.setdefault("name", hit["name"])
        if hit.get("values_from") == "ah" and hit.get("name"):
            item["name"] = importer.shop_name(hit["name"])   # as the shop calls it
        if hit.get("page"):
            item.update(source_url=hit["page"], listed_as=hit["name"])
            if item.get("per_100g") and (item.get("values_from") == "him" or (
                    item.get("values_from") == "web" and _found(hit["page"], found_urls))):
                continue              # what he gave himself stays, and what was read on his page
            code = str(item.get("label_barcode") or "").strip()
            hit = products.get(code) or {}
            if not hit.get("per_100g"):
                if item.pop("per_100g", None):               # numbers of the model's own
                    item["app_values"] = True
                item.pop("values_from", None)
                continue
        if item.get("per_100g"):
            item["app_values"] = True         # its note may quote numbers that went
        item.update(per_100g=hit["per_100g"], values_from=hit.get("values_from", "off"),
                    missing=hit.get("missing") or [],
                    barcode=code, brand=hit.get("brand") or item.get("brand") or "",
                    image=hit.get("image") or "", estimate=False,
                    # a shop's own price and id: from its answer, never the model's
                    price=hit.get("price") or 0, price_grams=hit.get("price_grams") or 0,
                    shop="ah" if hit.get("values_from") == "ah" else "",
                    shop_id=hit.get("shop_id") or code)
    return None


def his_links(texts: list) -> dict[tuple[str, str], str]:
    """The supermarket product pages among the links he gave (``_links`` of
    what he wrote): ``{(shop, product id): the link as he gave it}``. The app
    reads such a page itself."""
    found: dict[tuple[str, str], str] = {}
    for text in texts:
        for url in sorted(_links([text])):
            known = shops.shop_of(url)
            if known:
                found.setdefault(known, url)
    return found


def _to_his_link(items, his: dict, asked_now: dict) -> None:
    """Mark the new foods that name a shop's page he pasted (``his``): it is
    that product whatever the model called it, so its name is not held
    against the page. And when his message itself holds one such link
    (``asked_now``) and the call one new food without a source of its own,
    that link is its page: he said so, also when the model forgot it."""
    new = [i for i in (items if isinstance(items, list) else [])
           if isinstance(i, dict) and i.get("food_id") is None
           and i.get("same_as") is None]
    if len(asked_now) == 1 and len(new) == 1 and not any(
            new[0].get(k) for k in ("source_url", "barcode", "label_barcode")):
        new[0]["source_url"] = next(iter(asked_now.values()))
    for item in new:
        known = shops.shop_of(str(item.get("source_url") or ""))
        if known in his:
            item.update(source_url=his[known], his_link=True)


async def _from_pages(db: NutritionDB, items, found_urls: set[str], ask_shop) -> str | None:
    """Put what a shop says about its product (``ask_shop(url, name)``) into
    the new foods that name its page (``source_url``, found by web search in
    this answer or a link he gave, or put there by ``_from_products``): the
    label values, the shop's name for it, the photo, the brand, and the price
    with the package size. They win over what the model read in the search
    results, which can be cut off, old or about another product. Returns what
    is wrong, or None."""
    new = [i for i in (items if isinstance(items, list) else [])
           if isinstance(i, dict) and i.get("food_id") is None]
    named = [i for i in new if shops.shop_of(str(i.get("source_url") or ""))]
    made_up = next((i for i in named if not _found(i["source_url"], found_urls)
                    and not i.get("listed_as")), None)
    if made_up:
        return _NOT_FOUND.format(made_up.get("name"))
    answers = await asyncio.gather(*(
        # his own link is that product, whatever the model called it
        ask_shop(i["source_url"], "" if i.get("his_link") else
                 i.get("listed_as") or str(i.get("name") or ""))
        for i in named))
    for item, got in zip(named, answers):
        if got:
            item["shop"] = got["shop"]
            item.update({k: got[k] for k in ("image", "brand", "price", "price_grams")
                         if got[k]})
            if got.get("name"):       # as the shop calls it, not the model's guess
                item["name"] = got["name"]
            label = got["values"]
            # the values he gave himself, from the package in his hand, stay
            his = item.get("per_100g") and item.get("values_from") == "him"
            if label and not his and "error" not in chat_actions.check_food(
                    db, {"estimate": False, "per_100g": label}, for_form=True):
                if item.get("per_100g"):
                    item["app_values"] = True     # its note may quote what it read
                item.update(per_100g=label, values_from=got["shop"], estimate=False,
                            missing=got.get("missing") or [],
                            shop_id=shops.shop_of(item["source_url"])[1])
                if got.pop("prepared", False) and 0 < _grams(item) < PREPARED_FROM:
                    return (f"{item.get('name')}: its label is per 100 g as it is eaten or "
                            "drunk, with the water in, not of the powder: give grams as "
                            "prepared (a cup of soup is about 175)")
        if item.get("per_100g") or item.get("description"):
            continue                  # with its values, or with what to estimate them from
        # His link (or a page web search found): what the chat reads there comes
        # first, before another search. With only his link, the chat once
        # searched Open Food Facts, found nothing and gave up without a card.
        read_there = ("per_100g with values_from 'web' if you read its values on that page "
                      "yourself (web_fetch, when it is a link he gave); else "
                      if _found(item["source_url"], found_urls) else "")
        return (f"{item.get('name')}: the app found no label on {item['source_url']}. "
                f"Give {read_there}label_barcode too, the same product among those of "
                "Open Food Facts; not there: a description, so they are estimated. Then "
                "call the tool again, so he gets the card: do not ask him instead")
    return None


PREPARED_FROM = 100     # less than this of something prepared is its powder


def _grams(item: dict) -> float:
    try:
        return float(item.get("grams") or 0)
    except (TypeError, ValueError):
        return 0.0


# The most a shop may take before the card shows: Albert Heijn's app API, or a
# page through Claude's web fetch (2 to 3 seconds when tried, now and then 6).
SHOP_SECONDS = {"ah": 6, **{shop: 10 for shop in shops.LISTED}}


async def _page_text(client, url: str, used: Tokens) -> str:
    """The text of a web page with its meta tags (og:image) on top, through
    Claude's web fetch on Fast; "" when it could not be fetched. The answer
    itself is of no use: the page comes along as a block of its own."""
    response = await client.messages.create(
        model=MODELS["fast"], max_tokens=200, thinking={"type": "disabled"},
        tools=[WEB_FETCH],
        messages=[{"role": "user", "content": f"Fetch {url} and then answer only: ok"}])
    used.add(response)
    for block in response.content:
        if getattr(block, "type", "") == "web_fetch_tool_result":
            source = getattr(getattr(block.content, "content", None), "source", None)
            return str(getattr(source, "data", "") or "")
    return ""


async def _ask_shop(url: str, name: str, client, used: Tokens) -> dict | None:
    """What the shop itself says about the product ``name`` on its page
    ``url`` (``shops.shop_of``), in the shape of ``importer.shop_page``. None
    when the shop refuses or takes too long. Tokens it takes are added to
    ``used``."""
    shop, _ = shops.shop_of(url)

    async def ask() -> dict:
        if shop == "ah":
            return await asyncio.to_thread(importer.shop_page, url)
        return shops.read_page(await _page_text(client, url, used), url, name)
    try:
        got = await asyncio.wait_for(ask(), SHOP_SECONDS[shop])
        problem = got.get("error")
    except Exception as failed:  # noqa: BLE001 - a timeout, or anything else
        problem = f"{type(failed).__name__}: {str(failed)[:200]}"
    if problem:
        print(f"chat: nothing from the page {url}: {problem}")
        return None
    return got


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


def _not_enabled(problem: Exception, kind: str) -> bool:
    """Whether the API refused web ``kind`` ("search", "fetch") itself."""
    words = str(getattr(problem, "message", "") or problem).lower()
    return f"web {kind}" in words or f"web_{kind}" in words


def _result_text(result: dict) -> str:
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + ' …[cut: ask for a shorter range or a lower limit]'
    return text


_PROPOSE = {t["name"] for t in (chat_actions.PROPOSE_LOG, chat_actions.PROPOSE_FOOD,
                                chat_actions.PROPOSE_CHANGES, chat_actions.PROPOSE_MEAL,
                                chat_actions.PROPOSE_REMEMBER, chat_actions.PROPOSE_PHOTO)}

# Words that mean today's date whatever page the chat is open on, and words
# that name another day (then the model's day stands).
_TODAY_WORDS = re.compile(
    r"\b(vandaag|vanochtend|vanmorgen|vanmiddag|vanavond|zojuist|zonet|today|tonight|"
    r"this (morning|afternoon|evening)|just now)\b", re.I)
_OTHER_DAY_WORDS = re.compile(
    r"\b(gisteren|eergisteren|morgen|overmorgen|yesterday|tomorrow|(deze|die) dag|"
    r"this day|that day|maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag|zondag|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}|\d{1,2} (jan|feb|mrt|maa|apr|mei|may|jun|"
    r"jul|aug|sep|okt|oct|nov|dec)\w*)\b", re.I)


def means_today(question: str) -> bool:
    """He says "vandaag" (or this morning, tonight, just now) and names no
    other day: what he logs is for today's date, also when the chat is open
    on the page of another day."""
    return bool(_TODAY_WORDS.search(question or "")
                and not _OTHER_DAY_WORDS.search(question or ""))


# "Net", "nu": today, or part of naming a day ("de dag die ik nu open heb").
_NOW_WORDS = re.compile(r"\b(net|nu|now|just)\b", re.I)


def keeps_the_day(question: str, arguments: dict, waiting: dict | None) -> bool:
    """Whether a ``propose_log`` call for today belongs on the day of the card
    that is still open (``waiting``), which it replaces. He corrected a card
    for 1 December with just "Melk", and the new one came on today (25
    December). Not when he says anything about when, when one is a plan and
    the other is not, or when the call comes instead of a logged entry."""
    return bool(waiting and arguments.get("day") == clock.today_iso()
                and waiting["day"] != arguments["day"]
                and bool(waiting.get("planned")) == bool(arguments.get("planned"))
                and not arguments.get("replaces")
                and not any(words.search(question or "") for words in
                            (_TODAY_WORDS, _OTHER_DAY_WORDS, _NOW_WORDS)))


_DUTCH = set("ik een het de en heb gegeten gedronken met van op gisteren vandaag mijn "
             "wat niet voor ook nog net was waren bij als dit dat deze zet voeg "
             "toe hoeveel welke plan morgen eergisteren haal eruit".split())
_ENGLISH = set("i the a an had ate drank with of my and yesterday today for what how "
               "much which please add put was were this that tomorrow remove".split())
_MONTHS_NL = ("januari februari maart april mei juni juli augustus september oktober "
              "november december").split()


def dutch(words: str) -> bool:
    """Whether he wrote in Dutch (his usual language): for the one line the
    app itself writes with a card. In doubt, Dutch."""
    found = re.findall(r"[a-zà-ÿ']+", (words or "").lower())
    return sum(w in _DUTCH for w in found) >= sum(w in _ENGLISH for w in found)


def _day_words(day: str, nl: bool) -> str:
    today = clock.today()
    d = date.fromisoformat(day)
    near = {0: ("vandaag", "today"), 1: ("gisteren", "yesterday"),
            -1: ("morgen", "tomorrow")}.get((today - d).days)
    if near:
        return near[0 if nl else 1]
    return f"{d.day} {_MONTHS_NL[d.month - 1]}" if nl else f"{d:%B} {d.day}"


def card_line(question: str, *, proposal: dict | None = None, new_food: dict | None = None,
              changes: dict | None = None, meal: dict | None = None,
              more: list[dict] | None = None, remember: str | None = None,
              picture: dict | None = None) -> str:
    """The line with a card when the model gave none of its own, in his
    language: what is ready and that nothing is saved until his tap. Made
    here instead of by one more round of the model."""
    nl = dutch(question)
    if proposal and more:
        days = [_day_words(p["day"], nl) for p in [proposal, *more]]
        kcal = sum(p["energy_kcal"] for p in [proposal, *more])
        return (f"{len(days)} kaarten, één per dag ({', '.join(days)}), samen "
                f"{kcal:g} kcal. Nog niet gelogd: tik per kaart op Add." if nl else
                f"{len(days)} cards, one per day ({', '.join(days)}), {kcal:g} kcal "
                "together. Nothing is logged yet: tap Add on each card.")
    if remember and not (proposal or new_food or changes or meal):
        return ("Zal ik dit onthouden voor volgende gesprekken?" if nl else
                "Shall I remember this for later conversations?")
    if picture and not (proposal or new_food or changes or meal):
        name = picture["name"]
        if picture["open"]:
            return (f"Je foto staat nu op de kaart bij {name}." if nl else
                    f"Your photo is now on the card, with {name}.")
        return (f"Zal ik deze foto gebruiken voor {name}?" if nl else
                f"Shall I use this photo for {name}?")
    if proposal:
        day = _day_words(proposal["day"], nl)
        n, kcal = len(proposal["items"]), proposal["energy_kcal"]
        guessed = any((i.get("new") or {}).get("is_estimate") for i in proposal["items"])
        if nl:
            energy = ("de kcal volgen zo (schatting)" if proposal.get("estimating")
                      else f"{kcal:g} kcal" + (", deels geschat" if guessed else ""))
            return (f"{'Plan' if proposal['planned'] else 'Kaart'} voor {day}: "
                    f"{n} {'regel' if n == 1 else 'regels'}, {energy}"
                    ". Nog niet gelogd: pas aan wat niet klopt en tik op Add.")
        energy = ("the kcal follow in a moment (an estimate)" if proposal.get("estimating")
                  else f"{kcal:g} kcal" + (", partly estimated" if guessed else ""))
        return (f"{'Plan' if proposal['planned'] else 'Card'} for {day}: "
                f"{n} {'line' if n == 1 else 'lines'}, {energy}"
                ". Nothing is logged yet: change what is off and tap Add.")
    if changes:
        n = len(changes["changes"])
        return (f"{n} {'wijziging staat' if n == 1 else 'wijzigingen staan'} klaar. "
                "Nog niets veranderd: tik op Apply." if nl else
                f"{n} {'change is' if n == 1 else 'changes are'} ready. Nothing is "
                "changed yet: tap Apply.")
    if meal:
        return (f"De maaltijd {meal['name']} staat klaar. Nog niet opgeslagen: "
                "controleer hem en sla hem zelf op." if nl else
                f"The meal {meal['name']} is ready. Not saved yet: check it and save "
                "it yourself.")
    food = new_food or {}
    guess = bool(food.get("is_estimate"))
    return (f"{food.get('name', 'Het product')} staat klaar"
            + (" (een schatting, geen etiketwaarden)" if guess else "")
            + ". Nog niet opgeslagen: controleer de waarden en sla het zelf op." if nl else
            f"{food.get('name', 'The food')} is ready"
            + (" (an estimate, not label values)" if guess else "")
            + ". Not saved yet: check the values and save it yourself.")


# The model writes its line with a card before the app knows where the
# card's values come from. On 18 December it said "De waarden komen van de
# Jumbo-pagina (per 100 g: 390 kcal, …)" above a card the app had estimated
# at 357 kcal per 100 g. So the line goes by the card: what it says about
# where values come from, or about energy, must be on the card.
_SENTENCE_END = re.compile(r"(?<=[.!?])(\s+)(?=[\"'(]?[A-ZÀ-Ý0-9])")
_ASIDE = re.compile(r"\s*\([^()]*\)")
_ABOUT_VALUES = re.compile(r"waarde|values?\b|nutrition|nutrients?|voedings|kcal|calorie|"
                           r"eiwit|protein|\bvet\b|\bfat\b|koolhydra|carb|per 100", re.I)
# words that say where values come from -> the sources on a card that fit them
_CLAIMS = (
    (re.compile(r"pagina|(?:web|product)?pages?\b|website|\bsite\b|webshop|\blink\b|"
                r"\b[\w-]+\.(?:com|nl|be)\b", re.I), {"page"}),
    (re.compile(r"etiket|\blabels?\b|verpakking|packag", re.I), {"page", "off", "him"}),
    (re.compile(r"open ?food ?facts", re.I), {"off"}),
)
_KCAL = re.compile(r"(\d[\d.,]*)(?:\s*[–-]\s*(\d[\d.,]*))?\s*kcal", re.I)


def _number(text: str) -> float:
    """A number as he would write it: 1.200 or 1,200 is twelve hundred, 1,5
    is one and a half."""
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", text):
        return float(re.sub(r"[.,]", "", text))
    return float(text.replace(",", ".").rstrip("."))


def _on_the_cards(cards: list[dict], new_food: dict | None) -> tuple[set[str], list[float]]:
    """Where the values on these cards come from ("page" for a shop's
    label or a web page, "off", "him", "earlier", "estimate", "library"),
    and every energy they show (per 100 g, per line, together, a range)."""
    kinds: set[str] = set()
    kcal: list[float] = []
    for card in cards:
        kcal.append(card.get("energy_kcal") or 0)
        for item in card["items"]:
            kcal += [item.get("kcal_per_100") or 0, item.get("energy_kcal") or 0,
                     *(chat_actions.kcal_range(item) or ())]
            origin = item.get("values_from")
            kinds.add("library" if item.get("food_id") else
                      "page" if origin == "web" or chat_actions.from_the_shop(origin) else
                      origin if origin in ("him", "off", "earlier") else "estimate")
    if new_food:
        kcal.append(new_food.get("energy_kcal") or 0)
        source = new_food.get("source")
        kinds |= ({"estimate"} if new_food.get("is_estimate") else
                  {"page"} if chat_actions.from_the_shop(source) else
                  {"off"} if source == "off" else {"page", "him"})
    return kinds, kcal


def _off_the_card(text: str, kinds: set[str], kcal: list[float]) -> str:
    """Why ``text`` says something else than the cards: "source" (values
    from where they don't come), "kcal" (an energy that is on no card), or
    ""."""
    if _ABOUT_VALUES.search(text) and any(
            words.search(text) and not fits & kinds for words, fits in _CLAIMS):
        return "source"
    for found in _KCAL.finditer(text):
        for number in filter(None, found.groups()):
            n = _number(number)
            if not any(abs(n - c) <= max(3, c * 0.05) for c in kcal):
                return "kcal"
    return ""


def note_as_the_card(note: str, cards: list[dict], new_food: dict | None = None,
                     nl: bool = True) -> str:
    """The model's line with a card (``note``) without what the card
    contradicts: an aside or a sentence that says the values come from
    somewhere they don't, or gives an energy that is on no card. When it
    said they came from a page or a label and the card has an estimate, one
    plain sentence says so instead. Empty when nothing of his note is left:
    then ``card_line`` speaks."""
    kinds, kcal = _on_the_cards(cards, new_food)
    pieces = _SENTENCE_END.split((note or "").strip())
    out, kept_any, told = "", False, False
    for at in range(0, len(pieces), 2):
        before = pieces[at - 1] if at else ""
        sentence = _ASIDE.sub(lambda m: "" if _off_the_card(m.group(), kinds, kcal)
                              else m.group(), pieces[at])
        why = _off_the_card(sentence, kinds, kcal)
        if why == "source" and "estimate" in kinds and not told:
            told = True
            sentence = ("Let op: de waarden op de kaart zijn een schatting." if nl else
                        "Note: the values on the card are an estimate.")
        elif why:
            continue
        else:
            kept_any = True
        out += (before if out else "") + sentence
    return out if kept_any else ""


async def fill_in(db: NutritionDB, card: dict, *, estimator: str, client, question: str,
                  photos: list[dict] | None = None, progress=None) -> tuple[str | None, float]:
    """Estimate the new foods of a card that was shown without waiting
    for them (``estimating``): their values are filled in, in place.
    They are split over at most ``ESTIMATE_REQUESTS`` requests side by
    side (one food each when there are no more than that), and the
    lines of a request are filled in as soon as it is in (then
    ``progress()`` is called): nine parts of a salad no longer wait for
    one answer that thinks about and writes out all nine (18 December),
    and one that goes wrong is asked again with only its own group.
    Returns what went wrong (the card then keeps ``estimate_failed``,
    and those lines have no values) or None, and what it cost. Never
    raises."""
    unknown = chat_actions.new_foods(card)
    if not unknown:
        card.pop("estimating", None)
        return None, 0.0
    label = MODEL_LABELS.get(estimator, "")

    async def group(items: list[dict]) -> estimates.Estimate:
        made = await estimates.refine(
            db, [{**chat_actions.to_estimate(i), "grams": i["grams"]} for i in items],
            model=estimator, client=client, question=question, photos=photos)
        if made.values is not None:
            for item, values in zip(items, made.values):
                # he may have taken the line off the card meanwhile
                if any(i is item for i in card["items"]):
                    chat_actions.fill_estimate(card, item, values, label)
            if progress is not None:
                try:
                    progress()
                except Exception:  # noqa: BLE001 - the screen, never the values
                    pass
        return made

    groups = estimate_groups(unknown)
    made = await asyncio.gather(*(group(g) for g in groups))
    tokens_in = sum(m.tokens_in for m in made)
    tokens_out = sum(m.tokens_out for m in made)
    dollars = cost(estimator, tokens_in, tokens_out)
    if tokens_in or tokens_out:
        _add_usage(db, tokens_in, tokens_out, dollars, "")
    card.pop("estimating", None)
    wrong = next((", ".join(i["name"] for i in g) + ": "
                  + (m.error or "no estimate came back")
                  for g, m in zip(groups, made) if m.values is None), None)
    if wrong:
        card["estimate_failed"] = wrong
    return wrong, dollars


async def fill_in_again(db: NutritionDB, card: dict, *, question: str = "",
                        photos: list[dict] | None = None,
                        progress=None) -> tuple[str | None, float]:
    """``fill_in`` for a card whose own answer is gone, and its ``finish``
    with it: the server stopped before the values were in, or the card comes
    from a kept conversation. Never raises."""
    wrong = None
    if not available():
        wrong = "there is no API key"
    elif usage(db)["cost"] >= budget():
        wrong = "this month's budget is used up"
    if wrong:
        card.pop("estimating", None)
        card["estimate_failed"] = wrong
        return wrong, 0.0
    return await fill_in(db, card, estimator=estimate_model(model_for(db, photos or [], False)),
                         client=await asyncio.to_thread(_client), question=question,
                         photos=photos, progress=progress)


async def ask(db: NutritionDB, history: list[dict], question: str,
              client=None, photos: list[dict] | None = None, where: str = "",
              added: list[dict] | None = None, foods: list[dict] | None = None,
              estimate_later: bool = False, strongest: bool = False,
              waiting: dict | None = None) -> Reply:
    """Answer ``question``. ``history`` is the earlier conversation as
    ``[{"role": "user" | "assistant", "content": text}, ...]``; the caller
    appends the new question and the answer afterwards. ``photos`` go with
    this question only (``{"mime", "data"}``, base64, already scaled down:
    see ``labels.for_chat``); the earlier turns in ``history`` are text only.
    One with ``earlier`` was sent with an earlier question and comes along
    again so a follow-up can still see it (``chat_photos.going_along``).
    ``where``: the page he asks from (``where_text``).
    ``added``: what cards in this conversation already put in his log
    (``[{"day", "food_id", "name"}]``): a new card never holds those again.
    ``foods``: the foods on this conversation's cards that one of the photos
    can be of (``chat_photos.foods_here``).
    ``estimate_later``: do not wait for the estimate of a food that is not in
    the library; the card comes back at once with ``estimating`` set, and
    ``Reply.finish`` fills the values in afterwards (the panel shows the card
    meanwhile).
    ``strongest``: this one question goes to the strongest model
    (``STRONGEST``), whatever Settings says.
    ``waiting``: the card he has not added yet (``chat_simple.still_open``);
    one that replaces it stays on its day (``keeps_the_day``). Never raises:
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
    messages.append({"role": "user", "content": chat_photos.content(photos, question)
                     if photos else question})
    name = model_for(db, photos, strongest)
    estimator = estimate_model(name)
    instructions = system_blocks(about=settings.about_me(db), where=where,
                                 since=db.first_log_day())
    extra_in = extra_out = 0          # the estimates, at the estimator's price
    lookups: list[tuple[str, dict]] = []
    proposal: dict | None = None
    new_food: dict | None = None
    changes: dict | None = None
    meal: dict | None = None
    more: list[dict] = []             # cards for the other days of one message
    left_out: list[str] = []          # already added in this conversation
    remember: str | None = None       # a line he may keep for later conversations
    picture: dict | None = None       # a photo of his for a food on a card
    used = Tokens()
    pages = Tokens()                  # a shop's page fetched, at Fast's price
    card_note = None                  # the model's line with a card: the answer
    searches = 0                      # web searches, billed per search
    searched = False
    fetched = False                   # the chat read a page he linked (web_fetch)
    found_urls: set[str] = set()      # pages web search found, and his own links
    products: dict[str, dict] = {}    # what search_products found, by barcode
    text = ""
    stop = ""
    nudged = False
    his_words = [question] + [m["content"] for m in history if m["role"] == "user"]
    newest_first = [question] + his_words[:0:-1]
    # A page he links is as good as one web search found: a shop's is read by
    # the app, any other by the chat itself, which gets web fetch for it.
    found_urls |= _links(his_words)
    fetch = [WEB_FETCH] if found_urls else []
    today_meant = means_today(question)
    read: dict[str, dict | None] = {}     # what a shop's page says, read once
    pasted, pasted_now = his_links(his_words), his_links([question])
    shop_asked = shops.named(question)    # or the shop of a search_products call
    sent_to_search = False                # told once to look on the web first
    sent_to_count = False                 # told once to give the count he named

    def search_first(items) -> str | None:
        """What to tell the model when it wants a product of a shop he named
        estimated without having looked on the web: the app's list of that
        shop is old and incomplete, so "not in it" is no reason to guess
        (18 December: Plus's Christmas kransjes). Once per answer."""
        nonlocal sent_to_search
        if sent_to_search or searched or _web["off"] or not shop_asked:
            return None
        for item in items if isinstance(items, list) else []:
            if (isinstance(item, dict) and item.get("food_id") is None
                    and item.get("same_as") is None and not any(
                        item.get(k) for k in ("barcode", "label_barcode", "source_url",
                                              "per_100g", "card_line"))):
                sent_to_search = True
                shop = shops.SHOPS[shop_asked].name
                return (f"{item.get('name') or 'This'}: he named {shop}, and you have "
                        "not looked on the web. The app's list of its products is old "
                        "and misses new and seasonal ones, so not finding it there "
                        f"says nothing. web_search for the product's page at {shop} "
                        "first, then call again with that page as source_url; only if "
                        "no page of it turns up, call again as you did now.")
        return None

    def count_first(items) -> str | None:
        """What to tell the model when he named a count of a new food and its
        call leaves that out: "drie glazen pinot noir" came as 450 g without
        ``pieces``, so all of it was one portion (25 December). The last
        message of his that names the food says how many. Once per answer: a
        call that still has none stands."""
        nonlocal sent_to_count
        if sent_to_count:
            return None
        from . import chat_simple       # it needs this module itself
        for item in items if isinstance(items, list) else []:
            if (not isinstance(item, dict) or item.get("food_id") is not None
                    or item.get("same_as") is not None
                    or any(item.get(k) for k in ("pieces", "piece_g", "whole_g"))):
                continue
            name = str(item.get("name") or "")
            said = next((n for words in newest_first
                         if (n := chat_simple.count_said(words, name))), 1)
            if said > 1:
                sent_to_count = True
                return (f"{name}: he seems to have named a count, {said:g} of it, and "
                        f"your call has no pieces. If he had {said:g}, call again with "
                        f"pieces {said:g} on it and as grams all of them together; if "
                        "he did not mean that, call again as you did now.")
        return None

    def looked_up(item: dict) -> bool:
        """Whether a call names what was found in this very answer: then he
        may mean another product than the one on the card."""
        code = str(item.get("barcode") or item.get("label_barcode") or "").strip()
        url = str(item.get("source_url") or "").strip()
        return code in products or bool(url and (
            url in _links([question]) or _found(url, found_urls - _links(his_words))))

    async def ask_shop(url: str, name: str) -> dict | None:
        if url not in read:
            read[url] = await _ask_shop(url, name, client, pages)
        return read[url]

    async def card_for(arguments: dict) -> tuple[dict | None, dict]:
        """One day's ``propose_log`` call checked and filled in: ``(proposal,
        result)``, the proposal None with what is wrong in the result."""
        nonlocal extra_in, extra_out
        unsaid = chat_actions.photo_unsaid(arguments.get("items")) if photos else None
        if unsaid:
            return None, {"error": unsaid}
        result = chat_actions.check(db, arguments)
        fresh = result.get("proposal")
        unread = [i["name"] for i in (fresh or {}).get("items", [])
                  if i.get("values_from") == "web" and not i.get("from_card")
                  and not _found(i.get("source"), found_urls)]
        if unread:
            return None, {"error": _NOT_FOUND.format(unread[0])}
        if fresh and not photos and not _his_values(fresh, his_words):
            # "his own values" that are nowhere in what he wrote
            return None, {"error": "per_100g is only for values he gave "
                                   "himself, and these are not in what he "
                                   "wrote. Give a description instead, so "
                                   "the values are estimated."}
        if fresh:
            # the same thing as once before: the same values, no estimate
            await asyncio.to_thread(chat_actions.reuse_earlier, db, fresh)
        unknown = chat_actions.new_foods(fresh) if fresh else []
        if unknown and estimate_later:
            fresh["estimating"] = True        # the card first, the values after
        elif unknown:
            # their values come from a more capable model
            made = await estimates.refine(
                db, [{**chat_actions.to_estimate(i), "grams": i["grams"]}
                     for i in unknown],
                model=estimator, client=client, question=question, photos=photos)
            extra_in += made.tokens_in
            extra_out += made.tokens_out
            if made.values is None:
                return None, {"error": f"the values of {unknown[0]['name']} "
                                       f"could not be estimated ({made.error}). "
                                       "Tell him so, and that he can ask again; "
                                       "give no numbers of your own."}
            chat_actions.fill_estimates(fresh, made.values,
                                        MODEL_LABELS.get(estimator, ""))
        return fresh, result

    async def finish(card: dict, progress=None) -> tuple[str | None, float]:
        """``fill_in`` for a card of this answer."""
        return await fill_in(db, card, estimator=estimator, client=client,
                             question=question, photos=photos, progress=progress)

    def tools_now(no_tools: bool) -> dict:
        """The tools of a request. On the last rounds none may run, but
        earlier web search or web fetch results need theirs defined."""
        web = [] if _web["off"] else [WEB_SEARCH]
        if no_tools and strongest:
            # its thinking goes back with every round, and the API refuses that
            # when the tools changed since: the same ones, none to be used
            return {"tools": TOOLS + web + fetch, "tool_choice": {"type": "none"}}
        if no_tools:
            server = (web if searched else []) + (fetch if fetched else [])
            return {"tools": server, "tool_choice": {"type": "none"}} if server else {}
        return {"tools": TOOLS + web + fetch}

    try:
        for round_number in range(MAX_ROUNDS + 2):
            # on the last rounds no tools: it has to answer with what it has
            no_tools = nudged or round_number >= MAX_ROUNDS
            web = [] if _web["off"] else [WEB_SEARCH]
            request = dict(model=name, max_tokens=MAX_TOKENS_STRONGEST if strongest
                           else MAX_TOKENS_PHOTO if photos
                           else MAX_TOKENS, system=instructions,
                           messages=_cached_to_here(messages), **tools_now(no_tools))
            try:
                response = await client.messages.create(**request)
            except Exception as problem:
                # not enabled for this key: go on without it
                if fetch and not fetched and _not_enabled(problem, "fetch"):
                    fetch = []
                elif web and not searched and _not_enabled(problem, "search"):
                    _web["off"] = True
                else:
                    raise
                request.pop("tools", None)
                request.pop("tool_choice", None)
                request.update(tools_now(no_tools))
                response = await client.messages.create(**request)
            searches += _searches(response)
            found_urls |= _web_urls(response)
            for block in response.content:
                if getattr(block, "type", "") != "server_tool_use":
                    continue
                tool = getattr(block, "name", "")
                if tool == "web_search":
                    searched = True
                elif tool == "web_fetch":
                    fetched = True
                if tool in ("web_search", "web_fetch"):
                    lookups.append((tool, dict(getattr(block, "input", {}) or {})))
            used.add(response)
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
                        and changes is None and meal is None and picture is None
                        and not nudged):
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
            carded = False            # a card was made in this round
            for call in calls:
                arguments = _as_called(call)
                if call.name in _PROPOSE:
                    said = str(arguments.pop("note", "") or "").strip()
                if call.name == chat_actions.PROPOSE_LOG["name"]:
                    items = arguments.get("items")
                    _to_his_link(items, pasted, pasted_now)
                    wrong = (chat_actions.from_card(items, waiting, looked_up)
                             or _from_products(items, products, found_urls) or await _from_pages(
                        db, items, found_urls, ask_shop) or search_first(items))
                    if not wrong and round_number < MAX_ROUNDS - 1:   # it can call again
                        wrong = count_first(items)
                    if any(isinstance(i, dict) and i.get("app_values")
                           for i in (items if isinstance(items, list) else [])):
                        said = ""     # it may quote values the app replaced
                    if today_meant and isinstance(arguments.get("items"), list):
                        # "vandaag": today's date, whatever page he is on
                        arguments["day"] = "today"
                        arguments["items"] = [
                            {k: v for k, v in i.items() if k != "day"}
                            if isinstance(i, dict) else i for i in arguments["items"]]
                    parts = [] if wrong else chat_actions.by_day(arguments)
                    if isinstance(parts, str):
                        wrong, parts = parts, []
                    if len(parts) == 1 and keeps_the_day(question, parts[0], waiting):
                        parts[0]["day"] = waiting["day"]
                        said = ""     # it may say the card is for today
                    cards, skipped = [], []
                    result = {"error": wrong} if wrong else {}
                    for part in parts:
                        skipped += chat_actions.drop_added(part, added or [])
                        fresh, result = await card_for(part)
                        if fresh is None:
                            break
                        cards.append(fresh)
                    if cards and "error" not in result:
                        proposal, more = cards[0], cards[1:]     # the last call counts
                        left_out = skipped
                        carded, card_note = True, said
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees this list with an Add and a "
                                          "Cancel button. Nothing is logged yet.",
                                  **proposal, "items": [
                                      {k: v for k, v in i.items()     # no pictures as text
                                       if k not in ("photo", "web_photo", "web_box")}
                                      for i in proposal["items"]]}
                elif call.name == chat_actions.PROPOSE_FOOD["name"]:
                    _to_his_link([arguments], pasted, pasted_now)
                    wrong = ((chat_actions.photo_unsaid([arguments]) if photos else None)
                             or _from_products([arguments], products, found_urls))
                    page = str(arguments.get("source_url") or "").strip()
                    if not wrong and page and not _found(page, found_urls) and (
                            not arguments.get("listed_as")):
                        wrong = ("source_url must be a page web_search found in this "
                                 "answer or a link he gave; search for it, or leave it out")
                    wrong = wrong or await _from_pages(db, [arguments], found_urls, ask_shop)
                    if not wrong and arguments.get("estimate") is True:
                        wrong = search_first([{**arguments, "per_100g": None}])
                    if arguments.get("app_values"):
                        said = ""     # it may quote values the app replaced
                    read_it = (page and arguments.get("estimate") is False
                               and arguments.get("values_from") not in (
                                   "off", *chat_actions.SHOPS))
                    if not wrong and read_it:       # values the model read on a page
                        wrong = chat_actions.half_read(
                            str(arguments.get("name") or "the food"),
                            arguments.get("per_100g"))
                        arguments.update(values_from="web", missing=importer.unsaid(
                            arguments.get("per_100g") or {}))
                    result = {"error": wrong} if wrong else chat_actions.check_food(
                        db, arguments)
                    if "proposal" in result:
                        result["proposal"].update(chat_actions.where_from(arguments))
                    if "proposal" in result and result["proposal"]["is_estimate"]:
                        # an estimate, not a label: from a more capable model
                        guess = result["proposal"]
                        made = await estimates.refine(
                            db, [chat_actions.to_estimate({
                                **guess, "description": arguments.get("description")})],
                            model=estimator, client=client, question=question,
                            photos=photos)
                        extra_in += made.tokens_in
                        extra_out += made.tokens_out
                        if made.values is None:
                            result = {"error": f"the values could not be estimated "
                                               f"({made.error}). Tell him so, and that "
                                               "he can ask again."}
                        else:
                            kept = {k: guess[k] for k in (
                                "name", "brand", "price", "price_grams", "source_url",
                                "image", "shop", "variation_of", "variation_of_food",
                                "variation_food", "variation_product")
                                    if k in guess}
                            if arguments.get("serving_grams"):   # his portion, if he gave one
                                kept.update(serving_grams=guess["serving_grams"],
                                            serving_label=guess["serving_label"])
                            result = {"proposal": {**made.values[0], **kept,
                                                   "is_estimate": 1,
                                                   "estimated_by": MODEL_LABELS.get(
                                                       estimator, "")}}
                    if "proposal" in result:
                        new_food = result["proposal"]        # the last one counts
                        carded, card_note = True, said
                        shown = chat_actions.photo_number(arguments.get("photo_number"))
                        if shown:         # only then is a photo of his its picture
                            new_food["photo_number"] = shown
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees these values with a button "
                                          "that opens the food form, to check and "
                                          "save them. Nothing is saved yet.",
                                  **new_food}
                elif call.name == chat_actions.PROPOSE_CHANGES["name"]:
                    result = chat_actions.check_changes(db, arguments)
                    if "proposal" in result:
                        changes = result["proposal"]                # the last one counts
                        carded, card_note = True, said
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees these changes with an Apply "
                                          "and a Cancel button. Nothing is changed "
                                          "yet.", **changes}
                elif call.name == chat_actions.PROPOSE_REMEMBER["name"]:
                    result = chat_actions.check_remember(arguments, settings.about_me(db))
                    if "proposal" in result:
                        remember = result["proposal"]
                        carded, card_note = True, card_note or said
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees the line with a button to "
                                          "keep it. Nothing is remembered yet."}
                elif call.name == chat_actions.PROPOSE_PHOTO["name"]:
                    result = chat_actions.check_photo(arguments, len(photos or []),
                                                      foods or [])
                    if "proposal" in result:
                        picture = result["proposal"]                # the last one counts
                        carded, card_note = True, card_note or said
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "The photo is on the card now, with that food."
                                          if picture["open"] else
                                          "He now sees the photo with a button to use it "
                                          "for that food. Nothing is changed yet."}
                elif call.name == chat_actions.PROPOSE_MEAL["name"]:
                    result = chat_actions.check_meal(db, arguments)
                    if "proposal" in result:
                        meal = result["proposal"]                   # the last one counts
                        carded, card_note = True, said
                        result = {"shown_to_user": True, "saved": False,
                                  "note": "He now sees this meal with a button that "
                                          "opens the meal builder, to check and save "
                                          "it. Nothing is saved yet.", **meal}
                else:
                    if call.name == "search_products" and not arguments.get("shop") and (
                            his_shop := shops.named(question)):
                        arguments = {**arguments, "shop": his_shop}
                    if call.name == "search_products":
                        named = str(arguments.get("shop") or "")
                        shop_asked = shop_asked or (named if named in shops.SHOPS else "")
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
            if carded and not any(r.get("is_error") for r in results):
                # The card is the answer: no round more just to describe it.
                # His line with it is the model's note, or one made here.
                text = ""
                break
            card_note = None
            messages.append({"role": "user", "content": results})
    except Exception as problem:     # network, key, limit: say it, don't crash the page
        dollars = (used.cost(name) + cost(estimator, extra_in, extra_out)
                   + pages.cost(MODELS["fast"]) + searches * WEB_SEARCH_PRICE)
        if used.all_input or used.output:
            _add_usage(db, used.all_input + pages.all_input + extra_in,
                       used.output + pages.output + extra_out, dollars)
        kind = type(problem).__name__
        detail = str(getattr(problem, "message", "") or problem)[:300]
        return Reply(f"The assistant could not answer ({kind}): {detail}",
                     lookups, dollars, error=True)

    dollars = (used.cost(name) + cost(estimator, extra_in, extra_out)
               + pages.cost(MODELS["fast"]) + searches * WEB_SEARCH_PRICE)
    _add_usage(db, used.all_input + pages.all_input + extra_in,
               used.output + pages.output + extra_out, dollars)
    if strongest and stop == "refusal":
        # its safety checks are stricter, on health too, and can stop halfway:
        # what it wrote until then is no answer
        return Reply(f"{STRONGEST_LABEL} declined to answer this. Ask it again without "
                     "the strongest model.", lookups, dollars, error=True)
    if not text and (proposal or new_food or changes or meal or remember or picture):
        if card_note and (proposal or new_food):
            card_note = note_as_the_card(card_note, [proposal, *more] if proposal else [],
                                         new_food, dutch(question))
        text = card_note or card_line(question, proposal=proposal, new_food=new_food,
                                      changes=changes, meal=meal, more=more,
                                      remember=remember, picture=picture)
        if left_out:
            text += ("\n\n" + ("Al toegevoegd, dus niet opnieuw op de kaart: "
                                if dutch(question) else
                                "Already added, so not on the card again: ")
                     + ", ".join(dict.fromkeys(left_out)) + ".")
    if not text:
        return Reply("The assistant gave no answer"
                     + (f" (it stopped with: {stop})" if stop else "")
                     + ". Asking again often works" + (
                         "." if strongest else "; the strongest model (under the box) "
                         "helps with harder questions."),
                     lookups, dollars, error=True)
    if stop == "max_tokens":
        text += "\n\n*(The answer was cut off at the length limit.)*"
    waiting = any(p.get("estimating") for p in ([proposal] if proposal else []) + more)
    return Reply(text, lookups, dollars, proposal=proposal, new_food=new_food,
                 changes=changes, meal=meal, more=more, remember=remember,
                 picture=picture, finish=finish if waiting else None)
