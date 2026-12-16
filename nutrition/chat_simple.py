"""A simple message in the chat, understood without AI.

"Nog banaan", "log 3 pannenkoeken gisteren", "150 g kwark en een appel": how
much, foods that are in his library, and a day. That takes no model, so it
costs nothing and the card is there at once. The panel (``pages/ask.py``)
asks ``answer`` first, and Claude only when that returns None.

It understands a message completely or not at all. Every word must be an
amount, a day, (part of) the name of one food in his library, or one of the
few words that change nothing ("ik heb", "nog", "gegeten"). One word left
over, two foods that could both be meant, a question, a reply to something
the chat asked: None, and Claude gets the message as it is. So nothing here
guesses what a sentence means; it recognises the ones that mean one thing.
When in doubt, leave it to Claude: that costs a little, a wrong card more.

Like Claude, this never logs anything: ``answer`` makes a card
(``chat_actions.check``) that he adds himself. It only reads, with at most
four queries whatever the message.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache, cached_property, lru_cache

from . import chat, chat_actions, clock, settings
from . import db as _db
from .db import NutritionDB
from .foodsearch import normalize
from .portions import grams_of

MAX_WORDS = 30         # a longer message is a story, not a simple one
MAX_COUNT = 20         # more of one thing is a typing slip, or grams without the g
FEW = 4                # "3 pannenkoeken" may be 3 portions; "10 druiven" are not 10

# --- the words it knows --------------------------------------------------------------
# They change nothing in front of what he names, or behind it.
_BEFORE = frozenset(
    "ik heb had at dronk eet neem nam drink log loggen noteer voeg toe zet er erbij bij "
    "aan in op mijn nog ook weer eens nogmaals opnieuw dan daarna o oh ja nou even hey hoi "
    "graag i ate eat drank have add also again please my the".split())
_AFTER = frozenset(
    "gegeten gedronken gehad genomen opgegeten op heb had ik toe toevoegen erbij bij aan in "
    "mijn log dagboek loggen nog ook weer graag aub alsjeblieft please to my".split())
# "Heb ik gisteren een banaan gegeten": a question, also without its mark.
_VERBS = frozenset("heb had at dronk eet neem nam drink did have".split())
_PRESENT = frozenset("eet neem drink eat".split())       # with another day: a plan

_NUMBERS = {word: number for number, words in {
    1: "een n a an another one hele heel whole", 2: "twee two", 3: "drie three",
    4: "vier four", 5: "vijf five", 6: "zes six", 7: "zeven seven", 8: "acht eight",
    9: "negen nine", 10: "tien ten", 11: "elf", 12: "twaalf", 0.25: "kwart",
    0.5: "half halve", 0.75: "driekwart", 1.5: "anderhalf anderhalve"}.items()
    for word in words.split()}
_ARTICLES = ("een", "n", "a", "an")
_SHARES = ("half", "halve", "kwart", "driekwart", "hele", "heel", "whole")  # "een halve"
_WEIGHTS = {"g": 1, "gr": 1, "gram": 1, "grams": 1, "ml": 1, "cl": 10, "dl": 100,
            "l": 1000, "liter": 1000, "kg": 1000, "kilo": 1000, "ons": 100, "pond": 500}
_TIMES = ("x", "keer", "maal", "times", "portie", "porties", "portion", "portions")

_DAYS_AGO = {word: ago for ago, words in {
    0: "vandaag nu net zojuist zonet vanochtend vanmorgen today",
    1: "gisteren gisterochtend gistermorgen gistermiddag gisteravond yesterday",
    2: "eergisteren"}.items() for word in words.split()}
_FROM_HOUR = {"vanmiddag": 12, "vanavond": 17, "tonight": 17}   # earlier: still to come
_WEEKDAYS = {name: n for names in (
    "maandag dinsdag woensdag donderdag vrijdag zaterdag zondag",
    "monday tuesday wednesday thursday friday saturday sunday")
    for n, name in enumerate(names.split())}
_PARTS_OF_DAY = ("ochtend", "morgen", "middag", "avond", "morning", "afternoon", "evening")
_TO_A_DAY = ("op", "voor", "aan", "on", "for", "afgelopen", "last")
_DAY = "<day>"                    # stands where he named the day

# What a portion is called. The same thing by another name:
_UNITS = {"sneetje": "snee", "snede": "snee", "sneden": "snee", "plakje": "plak",
          "kopje": "kop", "el": "eetlepel", "tl": "theelepel", "portion": "portie",
          "piece": "stuk"}
# A part of the food: "een brood" is not one slice of it.
_PARTIAL = frozenset(
    "snee plak boterham cracker beschuit toast toastje eetlepel theelepel lepel schep scoop "
    "handje handvol blokje partje punt stukje slok slice spoon tablespoon teaspoon "
    "handful".split())
# It holds several: "2 kwark" is two of them, "5 aardbeien" are not.
_HOLDS = frozenset(
    "bak bakje schaal schaaltje kom kommetje bord zak zakje pak pakje doos doosje tros trosje "
    "bowl bag pack box plate".split())
# What you put a food on: "2 boterhammen pindakaas" is bread as well.
_UNDER = frozenset("boterham broodje cracker beschuit toast toastje sandwich wrap".split())

# Words of a name that he may leave out, or add.
_SMALL = ("van", "de", "het", "the", "mijn", "my")
_STORES = ("ah", "albert", "heijn", "jumbo", "lidl", "aldi")
_JUST_AS_GOOD = {"biertje": "bier", "wijntje": "wijn", "eitje": "ei"}
# Which kind it is, not another thing: "melk" is his "Halfvolle melk" when that
# is the only one. Not "gedroogde", "gerookte", "zero": those are another thing.
_KINDS = frozenset(
    "halfvolle halfvol volle vol magere mager griekse turkse franse hollandse jong jonge "
    "belegen oud oude extra zwart zwarte wit witte rood rode groen groene geel gele blauw "
    "blauwe bruin bruine volkoren meergranen naturel puur pure biologisch biologische bio "
    "vers verse groot grote klein kleine gekookt gekookte rauw rauwe ongekookt ongekookte "
    "gezouten ongezouten".split())
# In a name, but mostly unsaid: "(rauw)", "180 g", "10%", "48+", "6 stuks".
_WEIGHT = r"\([^)]*\)|\d+(?:[.,]\d+)?\s*(?:g|gr|gram|kg|ml|cl|dl|l|liter)\b"
_ASIDE = re.compile(_WEIGHT + r"|\d+(?:[.,]\d+)?\s*(?:%|\+|(?:st|stuks?)\b)", re.I)

_FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75}


def _words(text: str | None) -> list[str]:
    """The words and numbers in a text, in lower case and without accents.
    What joins two things (a comma, "&", "+", "and", a new line) is "en"."""
    text = re.sub(r"(?<![\d/])([13])/([24])(?![\d/])",
                  lambda m: f"{int(m[1]) / int(m[2]):g}", text or "")
    text = re.sub(r"(\d*)([½¼¾])", lambda m: f"{int(m[1] or 0) + _FRACTIONS[m[2]]:g}", text)
    text = re.sub(r"['’‘`´]", "", normalize(text))
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    text = re.sub(r"[,;&+\n]|\b(?:and|plus)\b", " en ", text)
    return re.findall(r"\d+(?:\.\d+)?%?|[^\W\d_]+", text)


@lru_cache(maxsize=8192)
def _forms(word: str) -> frozenset[str]:
    """A word and what it can be a form of: "bananen" banaan, "boterhammen"
    boterham, "druiven" druif, "eieren" ei, "gekookte" gekookt, "pizzas"
    pizza. Two words are the same when they share one. Not the small form:
    a broodje is no brood."""
    found = {word}
    for ending in ("s", "es", "e", "en", "eren"):
        stem = word[:-len(ending)]
        if not word.endswith(ending) or len(stem) < 2:
            continue
        found.add(stem)
        if ending in ("e", "en"):
            if stem[-1] == stem[-2]:
                found.add(stem[:-1])                       # boterhamm-en, witt-e
            elif (stem[-2] in "aeou" and stem[-1] not in "aeiouy"
                  and stem[-3:-2] not in tuple("aeiouy")):
                found.add(stem[:-1] + stem[-2:])           # banan-en, rep-en
    found |= {w[:-1] + "f" for w in found if w.endswith("v")}
    found |= {w[:-1] + "s" for w in found if w.endswith("z")}
    found |= {_JUST_AS_GOOD[w] for w in found if w in _JUST_AS_GOOD}
    return frozenset(found)


def _same(a: str, b: str) -> bool:
    return not _forms(a).isdisjoint(_forms(b))


def _plural(word: str) -> bool:
    """Looks like more than one (or like "kaas": when in doubt, it does)."""
    return word.endswith(("en", "s"))


def _number(word: str) -> float | None:
    if word in _NUMBERS:
        return _NUMBERS[word]
    return float(word) if re.fullmatch(r"\d+(\.\d{1,2})?", word) else None


# --- the sentence: which day, and the words about each food ------------------------------
def _read(text: str, today: date, hour: float, shown: date | None
          ) -> tuple[date, list[list[str]]] | None:
    """``(day, [the words about one food, ...])``, or None when this is no
    simple message. ``shown``: the day of the page the chat is open on. Said
    without a day it is for that one (the box on Today is of its day), and
    for today everywhere else; "gisteren" always counts from today."""
    words = _words(text)
    if ("?" in text or len(words) > MAX_WORDS
            or (words[:1] and words[0] in _VERBS and words[1:2] in (["ik"], ["i"]))):
        return None
    days: set[date] = set()
    left: list[str] = []
    at = 0
    while at < len(words):
        word = words[at]
        at += 1
        if word in _DAYS_AGO:
            day = today - timedelta(days=_DAYS_AGO[word])
        elif word in _FROM_HOUR:
            if hour < _FROM_HOUR[word]:
                return None
            day = today
        elif word in _WEEKDAYS:
            ago = (today.weekday() - _WEEKDAYS[word]) % 7
            if not ago:
                return None                      # today, or a week ago?
            day = today - timedelta(days=ago)
        elif shown and word in ("deze", "this") and words[at:at + 1] in (["dag"], ["day"]):
            day = shown
            at += 1
        else:
            left.append(word)
            continue
        if day != today and words[at:at + 1] and words[at] in _PARTS_OF_DAY:
            at += 1                              # "gisteren avond"
        if left[-1:] == ["van"]:
            return None        # "de kip van gisteren": what is logged already, or leftovers
        while left and left[-1] in _TO_A_DAY:
            left.pop()
        days.add(day)
        left.append(_DAY)
    day = min(days, default=shown or today)
    if len(days) > 1 or day > today or (day != today and _PRESENT.intersection(words)):
        return None

    groups: list[list[str]] = [[]]
    for word in left:
        if word == "en":
            groups.append([])
        else:
            groups[-1].append(word)
    foods: list[list[str]] = []
    day_after: list[int] = []               # how many foods came before he named the day
    for group in groups:
        first, last = 0, len(group)
        while first < last and (group[first] in _BEFORE or group[first] == _DAY):
            first += 1
        while last > first and (group[last - 1] in _AFTER or group[last - 1] == _DAY):
            last -= 1
        if _DAY in group[:first]:
            day_after.append(len(foods))
        if first < last:
            foods.append(group[first:last])
        if _DAY in group[last:]:
            day_after.append(len(foods))
    if any(0 < n < len(foods) for n in day_after):
        return None                  # "een banaan en gisteren een appel": a day for one of them
    return (day, foods) if foods else None


# --- the library: what he can name a food by ----------------------------------------------
@dataclass(frozen=True)
class _Known:
    """A food in his library, in words."""
    food: dict

    @cached_property
    def own(self) -> list[str]:
        """Its name: "Griekse yoghurt 10%" is griekse, yoghurt."""
        return _words(_ASIDE.sub(" ", self.food["name"])) or _words(self.food["name"])

    @cached_property
    def product(self) -> list[str]:
        """The product it is a variation of ("Kwark"), or nothing."""
        return _words(self.food.get("group_name"))

    @cached_property
    def brand(self) -> list[str]:
        return _words(self.food.get("brand"))

    @cached_property
    def name(self) -> list[str]:
        """Everything in its name, as the app shows it, but for amounts: the
        2 of "2 crackers" is not the one in "Crackers (2 stuks)"."""
        aside = _words(" ".join(_ASIDE.findall(self.food["name"])))
        return self.product + self.own + [
            w for w in aside if not _number(w) and w not in (*_WEIGHTS, "st", "stuk", "stuks")]

    @cached_property
    def _all_forms(self) -> frozenset[str]:
        return frozenset().union(*(_forms(w) for w in self.name + self.brand))

    def has(self, word: str) -> bool:
        return not self._all_forms.isdisjoint(_forms(word))

    def named_by(self, said: list[str], unsaid: frozenset[str] = frozenset()) -> bool:
        """Whether ``said`` (words it has, all of them) is its whole name,
        ``unsaid`` the words it may lack. The shop may always be left out, and
        the brand too when he says more than one word: "melk" is not "Milka
        melk". A variation's own name is not enough when it is one word:
        "banaan" is no "Smoothie - Banaan"."""
        if self.product and len(said) < 2:
            return False
        loose = {"en", "met", *_SMALL, *_STORES, *(self.brand if len(said) > 1 else ())}
        needed = [w for w in self.own if w not in loose | unsaid] or self.own
        return bool(needed) and _covers(said, needed)

    def several(self, said: list[str]) -> bool:
        """Said in the plural while his library has one of it: "pannenkoeken"
        for "Pannenkoek". How many is then not said."""
        return any(w not in self.name and w not in self.brand and _plural(w) for w in said)

    def in_numbers(self, said: list[str]) -> bool:
        """Whether his library has it in the plural: "Aardbeien". A portion
        of it is then mostly more than one."""
        return any(_plural(w) and any(_same(w, s) for s in said)
                   for w in self.product + self.own)


def _covers(said: list[str], needed: list[str]) -> bool:
    return all(any(_same(word, s) for s in said) for word in needed)


def _find(said: list[str], library: list[_Known], last_had: Callable[[int], int | None]
          ) -> tuple[_Known, bool] | None:
    """The one food that goes by these words, and whether its variation is
    the likeliest one rather than the one he named. None when there is none,
    or more than one."""
    said = [w for w in said if w not in _SMALL]
    if not said:
        return None
    fits = [k for k in library if all(k.has(w) for w in said)]
    named = [k for k in fits if k.named_by(said)]
    if len(named) > 1:             # "Kipfilet" before "Kipfilet (vleeswaren)"
        named = [k for k in named if _covers(said, k.name)]
        return (named[0], False) if len(named) == 1 else None
    if named:
        return named[0], False
    # a product: "kwark", or "magere kwark" for its one variation with that word;
    # "bier heineken" is not the 0.0, unless he says so
    kinds = [k for k in fits if k.product
             and _covers(said, [w for w in k.product if w not in _SMALL])
             and _covers(said, [w for w in k.own if w[0].isdigit()])]
    if not kinds:                  # "melk" for the one "Halfvolle melk"
        kinds = [k for k in fits if not k.product and k.named_by(said, _KINDS)]
        return (kinds[0], False) if len(kinds) == 1 else None
    if len({k.food["group_id"] for k in kinds}) > 1:
        return None
    if len(kinds) == 1:
        return kinds[0], False
    last = last_had(kinds[0].food["group_id"])
    return next(((k, True) for k in kinds if k.food["id"] == last), None)


# --- how much ------------------------------------------------------------------------------
def _readings(words: list[str]) -> Iterator[tuple[float | None, str, list[str]]]:
    """The ways to read the words about one food, the plainest first: ``(how
    many, of what, its name)``. "2 glazen melk" is 2 "glazen" of melk; "3
    pannenkoeken" 3 of the food itself (""); "banaan" names no amount (None)."""
    yield None, "", words
    if words[0] in _ARTICLES and words[1:2] and words[1] in _SHARES:
        words = words[1:]                                  # "een halve banaan"
    number, rest = _number(words[0]), words[1:]
    if number is None:
        yield None, words[0], rest                         # "glas melk"
    elif rest:
        yield number, "", rest
        behind = rest[1:]
        yield number, rest[0], behind[1:] if behind[:1] and behind[0] in _ARTICLES else behind
    if len(words) > 2:
        name, (one, two) = words[:-2], words[-2:]
        if _number(one) is not None:                       # "kwark 250 g", "banaan 2x",
            yield _number(one), two, name                  # "een zalmfilet van 150 gram"
            if name[0] in _ARTICLES and two in _WEIGHTS:
                yield _number(one), two, name[1:]
        elif one == "x" and _number(two) is not None:
            yield _number(two), one, name                  # "banaan x2"


def _portion(food: dict) -> tuple[float, list[str]]:
    """How many pieces his portion of a food is and what one is called: "2
    stuks" is 2 "stuks", "glas (250 ml)" one "glas", "30 g" nothing."""
    words = [w for w in _words(re.sub(_WEIGHT, " ", food.get("serving_label") or "",
                                      flags=re.I)) if w != "per"]
    pieces = _number(words[0]) if words else None
    return (pieces, words[1:]) if pieces else (1, words)


def _units(word: str) -> set[str]:
    return {_UNITS.get(w, w) for w in _forms(word)}


def _piece_is_portion(known: _Known, said: list[str], number: float,
                      label: list[str]) -> bool:
    """Whether "3 pannenkoeken" are three of his portions (called ``label``):
    when one of them is a portion. Not when that is a slice or a spoonful,
    and not when it is a bakje, or just a portion, of something that comes in
    numbers: "5 aardbeien"."""
    if any(_units(w) & _PARTIAL and not known.has(w) for w in label):
        return False
    if any(known.has(w) for w in label):                   # "grote pannenkoek"
        return True
    if not label:
        return number <= FEW or not known.in_numbers(said)
    units = _units(label[0])
    if len(label) > 1 or "portie" in units:
        return len(label) == 1 and not known.in_numbers(said)
    return not units & _HOLDS or not (known.in_numbers(said) or any(map(_plural, said)))


def _grams(known: _Known, said: list[str], number: float | None, unit: str) -> float | None:
    """The grams he means, from the portion his library has for the food
    (named ``said``), or None when that portion does not say: "een brood" when
    it is a slice, "een glas" when it is a bottle."""
    serving = known.food.get("serving_grams") or 100.0
    if unit in _WEIGHTS:
        return None if number is None else number * _WEIGHTS[unit]
    if number is None and not unit:
        return serving                                     # "banaan": once
    if number is not None and not 0 < number <= MAX_COUNT:
        return None
    if unit in _TIMES:
        if number is None and unit not in ("portie", "portion"):
            return None
        return grams_of(number or 1, serving)
    pieces, label = _portion(known.food)
    if not unit:                                           # "3 pannenkoeken"
        counts = _piece_is_portion(known, said, number, label)
    elif not label or _units(unit) & _UNDER or not all(known.has(w) for w in label[1:]):
        counts = False
    elif number is None:                                   # "glas melk", not "glazen melk"
        counts = _UNITS.get(unit, unit) == _UNITS.get(label[0], label[0])
    else:                                                  # "2 glazen melk"
        counts = bool(_units(unit) & _units(label[0]))
    return grams_of((number or 1) / pieces, serving) if counts else None


@dataclass(frozen=True)
class _Item:
    known: _Known
    said: list[str]           # what he called it
    grams: float
    guessed: bool             # the variation he had last, of a product he named


def _item(words: list[str], library: list[_Known],
          last_had: Callable[[int], int | None]) -> _Item | None:
    """The food and the amount in the words about one food, or None."""
    readings = [r for r in _readings(words) if r[2]]
    readings += [(number, unit, ["".join(name)]) for number, unit, name in readings
                 if len(name) > 1]                         # "pinda kaas"
    for number, unit, name in readings:
        found = _find(name, library, last_had)
        if found and not (number is None and not unit and found[0].several(name)):
            grams = _grams(found[0], name, number, unit)
            if grams:
                return _Item(found[0], name, grams, found[1])
    return None


def _items(foods: list[list[str]], library: list[_Known],
           last_had: Callable[[int], int | None]) -> list[_Item] | None:
    """Everything he named, or None when one of them is not understood. The
    most words for one food first: "dip en smeer" can be a single product."""
    if not foods:
        return []
    for n in range(len(foods), 0, -1):
        item = _item([w for words in foods[:n] for w in ("en", *words)][1:],
                     library, last_had)
        rest = _items(foods[n:], library, last_had) if item else None
        if item and rest is not None:
            return [item, *rest]
    return None


# --- in the conversation ---------------------------------------------------------------------
def _means_something_else(about: str, items: list[_Item]) -> bool:
    """Whether "About you" says what he means by one of these words ("met
    brood bedoel ik 2 sneetjes wit"). Claude reads that, this does not."""
    said = [w for item in items for w in item.said if w not in _SMALL]
    return any(_same(word, w) for line in re.split(r"[.\n]", about)
               if re.search("bedoel|mean", line, re.I)
               for word in _words(line) for w in said)


def _asks_him(messages: Sequence[dict]) -> bool:
    """Whether the chat's last answer asks something: what he says next may
    be his reply ("Welke kwark?" "Magere kwark")."""
    said: list[str] = []
    for message in reversed(messages):
        if message["role"] == "user":
            if said:
                break
        elif not message.get("error"):
            said.append(message.get("text") or "")
    return any("?" in text for text in said)


def _shown_day(path: str, today: date) -> date | None:
    """The day of the page at ``path``, when that is the page of a day."""
    parts = [p for p in (path or "").split("/") if p]
    if parts[:1] != ["today"]:
        return None
    try:
        return date.fromisoformat(parts[1]) if len(parts) > 1 else today
    except ValueError:
        return today


def _can_join(card: dict, day: date, items: list[_Item], library: list[_Known]) -> bool:
    """Whether what he names now goes with the card he has not added yet:
    an ordinary card of library foods for the same day, with none of these
    foods on it. The same food, or another variation of it, may be a
    correction: that is for Claude."""
    if (card["day"] != day.isoformat() or card["planned"] or card.get("as_one")
            or card.get("replaces") or not all(i.get("food_id") for i in card["items"])):
        return False

    def thing(food: dict) -> tuple:
        return ("product", food["group_id"]) if food.get("group_id") else ("food", food["id"])
    on_it = {i["food_id"] for i in card["items"]}
    return {thing(k.food) for k in library if k.food["id"] in on_it}.isdisjoint(
        thing(i.known.food) for i in items)


def answer(db: NutritionDB, question: str, messages: Sequence[dict] = (),
           path: str = "") -> chat.Reply | None:
    """The card for a simple message, made without AI (``Reply.without_ai``),
    or None when Claude should answer it. ``messages``: the conversation so
    far, as the panel holds it; ``path``: the page the chat is open on. Foods
    named while a card is still open join that card, so there is never more
    than one to add. Reads only."""
    if path.strip("/").split("/")[0] == "plan":
        return None                                        # planned, or eaten?
    today = clock.today()
    read = _read(question, today, clock.day_hours(_db._clock()), _shown_day(path, today))
    waiting = [m["proposal"] for m in messages
               if m.get("proposal") and m.get("proposal_state", "open") == "open"]
    if read is None or len(waiting) > 1 or _asks_him(messages):
        return None
    day, foods = read

    @cache                                 # one query, and only when it is needed
    def had_lately() -> dict[int, int]:
        """``{product: the variation of it he logged last}``."""
        return {f["group_id"]: f["id"] for f in db.recent_foods(limit=1000) if f["group_id"]}

    library = [_Known(f) for f in db.foods(include_variations=True)]
    items = _items(foods, library, lambda product: had_lately().get(product))
    if (not items or (waiting and not _can_join(waiting[0], day, items, library))
            or _means_something_else(settings.about_me(db), items)):
        return None
    lines = [(i["food_id"], i["grams"] or 0) for card in waiting for i in card["items"]]
    lines += [(item.known.food["id"], item.grams) for item in items]
    grams: dict[int, float] = {}                # a food named twice is one line
    for food_id, amount in lines:
        grams[food_id] = grams.get(food_id, 0) + amount
    proposal = chat_actions.check(db, {"day": day.isoformat(), "items": [
        {"food_id": food_id, "grams": amount} for food_id, amount in grams.items()]}
        ).get("proposal")
    if not proposal:
        return None
    text = chat.card_line(question, proposal=proposal)
    for item in items:
        if item.guessed:
            product, kind = item.known.food["group_name"], item.known.food["name"]
            text += (f" Van {product} nam ik {kind}, die had je het laatst."
                     if chat.dutch(question) else
                     f" For {product} I took {kind}, the one you had last.")
    return chat.Reply(text, proposal=proposal, without_ai=True)
