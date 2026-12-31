"""A simple message in the chat, understood without AI.

"Nog banaan", "log 3 pannenkoeken gisteren", "150 g kwark en een appel", "plan
4 kaiserbroodjes": how much, foods that are in his library, a day, and whether
they are planned. That takes no model, so it costs nothing and the card is
there at once. The panel (``pages/ask.py``)
asks ``answer`` first, and Claude only when that returns None.

It understands a message completely or not at all. Every word must be an
amount, a day, (part of) the name of one food in his library, one of the
few words that change nothing ("ik heb", "nog", "gegeten") or "plan". One word left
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
# On top of what there is: "nog een banaan" while a banana is on the card.
_MORE = frozenset("nog ook erbij bij another also".split())
_AGAIN = frozenset("weer nogmaals opnieuw again".split())     # that, or the same once more
# "Heb ik gisteren een banaan gegeten": a question, also without its mark.
_VERBS = frozenset("heb had at dronk eet neem nam drink did have".split())
_PRESENT = frozenset("eet neem drink eat".split())       # with another day: a plan
# Planned, not eaten yet: "plan 4 kaiserbroodjes", "2 boterhammen inplannen".
_PLAN = frozenset("plan plannen inplannen gepland ingepland planned".split())
# Eaten or logged: next to a word of _PLAN that says two things.
_EATEN = frozenset("gegeten gedronken gehad genomen opgegeten at dronk nam ate drank "
                   "log loggen noteer net zojuist zonet".split())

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
# Days still to come: only for a plan ("plan morgen een banaan").
_DAYS_AHEAD = {word: ahead for ahead, words in {
    1: "morgen morgenochtend morgenvroeg morgenmiddag morgenavond tomorrow",
    2: "overmorgen"}.items() for word in words.split()}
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
# is the only one, "kiwi" his "Kiwi Green" (shops name things in English too).
# Not "gedroogde", "gerookte", "zero", "dried", "smoked", "light": another thing.
_KINDS = frozenset(
    "halfvolle halfvol volle vol magere mager griekse turkse franse hollandse jong jonge "
    "belegen oud oude extra zwart zwarte wit witte rood rode groen groene geel gele blauw "
    "blauwe bruin bruine goud gouden volkoren meergranen naturel puur pure biologisch "
    "biologische bio vers verse groot grote klein kleine gekookt gekookte rauw rauwe "
    "ongekookt ongekookte gezouten ongezouten "
    "semi skimmed lean greek turkish french dutch young mature matured aged old black "
    "white red green yellow gold blue brown wholemeal wholegrain wholewheat multigrain "
    "plain natural dark organic fresh large big small cooked boiled raw uncooked salted "
    "unsalted".split())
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


# --- how many of a food he named, for the chat's own cards -------------------------------
# A number in front of one of these counts no food: "om 3 uur", "2 dagen geleden".
_NO_COUNT = frozenset(
    "uur uren minuten kwartier dag dagen week weken maand maanden jaar kcal calorieen "
    "personen mensen euro procent hour hours oclock am pm minutes day days weeks months "
    "years calories people persons euros percent januari februari maart april mei juni juli "
    "augustus september oktober november december jan feb mrt apr jun jul aug sep okt nov dec "
    "january february march may june july august october".split())
_JOINS = ("en", "met", "with")       # what comes behind it is another food


def _small_forms(word: str) -> list[str]:
    """The word, and what it is the small form of: "kroketjes" kroket."""
    one = word.removesuffix("s")
    return [word] + [one[:-len(end)] for end in ("je", "tje", "etje")
                     if one.endswith(end) and len(one) - len(end) > 2]


def _alike(a: str, b: str) -> bool:
    """``_same``, and the small form too: "kroketjes" are of his Kroket."""
    return any(_same(x, y) for x in _small_forms(a) for y in _small_forms(b))


def _counts(words: list[str], at: int) -> float | None:
    """The number at ``at`` when it can count a food: not "250 g", "3 uur"."""
    number = _number(words[at])
    behind = words[at + 1] if at + 1 < len(words) else ""
    if number is None or behind in _WEIGHTS or behind in _NO_COUNT:
        return None
    return number


def count_said(text: str, name: str) -> float | None:
    """How many of the food called ``name`` he had by his own words: 3 for
    "drie glazen pinot noir" and Pinot noir (rode wijn), 1 when he names it
    without a count, None when he does not name it. Only whole counts up to
    ``MAX_COUNT``. When he names several foods, the part of his message with
    most of the name's words is about it. Meant as a question to the model
    (``chat.ask``: "you left out the count"), never to fill anything in."""
    own = [w for w in _words(name) if len(w) > 2 and _number(w) is None
           and w not in _SMALL + _STORES + _JOINS]
    telling = [w for w in own if w not in _KINDS]          # "rode" alone names no wine
    parts: list[list[str]] = [[]]
    text = re.sub(r"\S*(?://|www\.)\S*", " ", text or "")    # a link counts nothing
    for word in _words(re.sub(r"[.!?:]+(?=\s|$)", ", ", text)):
        if word in _JOINS:
            parts.append([])
        else:
            parts[-1].append(word)
    best, most = None, 0
    for part in parts:
        if any(_alike(w, t) for w in part for t in telling):
            named = sum(any(_alike(w, o) for w in part) for o in own)
            if named > most:
                best, most = part, named
    if best is None:
        return None
    hits = [i for i, w in enumerate(best) if any(_alike(w, t) for t in telling)]
    found = next((n for i in range(hits[0] - 1, -1, -1)
                  if (n := _counts(best, i)) is not None), None)
    behind = best[hits[-1] + 1:]
    if found is None and behind:                           # "pinot noir 3 glazen", "cola x2"
        behind = behind[1:] if behind[0] == "x" else behind
        if 1 <= len(behind) <= 2:
            found = _counts(behind, 0)
    whole = found is not None and found == int(found) and 1 < found <= MAX_COUNT
    return found if whole and f"{found:g}" not in _words(name) else 1.0


# --- the sentence: which day, and the words about each food ------------------------------
@dataclass(frozen=True)
class _Said:
    """A simple message, read."""
    day: date
    foods: list[list[str]]    # the words about each food
    more: bool | None         # "nog een banaan", "en een banaan"; None when that is
                              # not clear: "weer een banaan", "een appel en nog een banaan"
    planned: bool = False     # "plan een banaan": for later, not eaten yet


def _read(text: str, today: date, hour: float, shown: date | None) -> _Said | None:
    """What it says, or None when this is no simple message. ``shown``: the
    day of the page the chat is open on. Said without a day it is for that
    one (the box on Today is of its day), and for today everywhere else;
    "gisteren" always counts from today. What is still to come ("vanavond"
    at noon, morgen, a day after today) is only read as a plan he asks for,
    and with "plan" a weekday is the coming one, not the last one."""
    words = _words(text)
    if ("?" in text or len(words) > MAX_WORDS
            or (words[:1] and words[0] in _VERBS and words[1:2] in (["ik"], ["i"]))):
        return None
    days: set[date] = set()
    left: list[str] = []
    named: list[str] = []                   # the words that named a day
    later = False                           # "vanavond" before it is evening
    ahead = not _PLAN.isdisjoint(words)     # "plan zaterdag": the coming one
    at = 0
    while at < len(words):
        word = words[at]
        at += 1
        if word in _DAYS_AGO:
            day = today - timedelta(days=_DAYS_AGO[word])
        elif word in _DAYS_AHEAD:
            day = today + timedelta(days=_DAYS_AHEAD[word])
        elif word in _FROM_HOUR:
            later = later or hour < _FROM_HOUR[word]
            day = today
        elif word in _WEEKDAYS:
            ago = (today.weekday() - _WEEKDAYS[word]) % 7
            if not ago:
                return None                      # today, or a week ago (or ahead)?
            day = today + timedelta(days=7 - ago) if ahead else today - timedelta(days=ago)
        elif shown and word in ("deze", "this") and words[at:at + 1] in (["dag"], ["day"]):
            day = shown
            at += 1
        else:
            left.append(word)
            continue
        named.append(word)
        if day != today and words[at:at + 1] and words[at] in _PARTS_OF_DAY:
            at += 1                              # "gisteren avond"
        if left[-1:] == ["van"]:
            return None        # "de kip van gisteren": what is logged already, or leftovers
        while left and left[-1] in _TO_A_DAY:
            left.pop()
        days.add(day)
        left.append(_DAY)
    day = min(days, default=shown or today)
    if len(days) > 1:
        return None

    groups: list[list[str]] = [[]]
    for word in left:
        if word == "en":
            groups.append([])
        else:
            groups[-1].append(word)
    foods: list[list[str]] = []
    around: list[str] = []                  # the words that are not about a food
    day_after: list[int] = []               # how many foods came before he named the day
    for group in groups:
        first, last = 0, len(group)
        while first < last and (group[first] in _BEFORE or group[first] in _PLAN
                                or group[first] == _DAY):
            first += 1
        while last > first and (group[last - 1] in _AFTER or group[last - 1] in _PLAN
                                or group[last - 1] == _DAY):
            last -= 1
        around += group[:first] + group[last:]
        if day != today and _PRESENT.intersection(group[:first]):
            return None
        if _DAY in group[:first]:
            day_after.append(len(foods))
        if first < last:
            foods.append(group[first:last])
        if _DAY in group[last:]:
            day_after.append(len(foods))
    if any(0 < n < len(foods) for n in day_after):
        return None                  # "een banaan en gisteren een appel": a day for one of them
    planned = bool(_PLAN.intersection(around))
    if ahead and not planned:
        return None                  # a word of _PLAN that is not around the foods
    if planned:
        if day < today or _EATEN.intersection(around + named):
            return None              # "plan een banaan gisteren", "... gepland, gegeten"
    elif later or day > today:
        return None                  # still to come: a plan, but he did not say so
    more = (True if words[:1] == ["en"] or _MORE.intersection(groups[0]) else
            None if (_MORE | _AGAIN).intersection(left) else False)
    return _Said(day, foods, more, planned) if foods else None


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

    @cached_property
    def _pairs(self) -> list[tuple[str, str]]:
        """Two words of its name that may be written as one: "krenten
        biscuits", and of a variation also "volkoren brood" (the product is
        Brood). Not of a Broodje: a kaasbroodje is puff pastry."""
        words = self.product + self.own
        return [*zip(words, words[1:]),
                *(zip(self.own[-1:], self.product[:1]) if "broodje" not in words else ())]

    def in_its_words(self, said: list[str]) -> list[str] | None:
        """``said`` with its words together or apart as in its name:
        "krentenbiscuit" is krenten, biscuit and "pinda kaas" pindakaas.
        None when it does not have all of them."""
        words, left = [], list(said)
        while left:
            word = left.pop(0)
            if self.has(word):
                words.append(word)
            elif first := next((a for a, b in self._pairs if word.startswith(a)
                                and _same(word[len(a):], b)), None):
                words += [first, word[len(first):]]
            elif left and self.has(word + left[0]):
                words.append(word + left.pop(0))
            else:
                return None
        return words

    def named_by(self, said: list[str], unsaid: frozenset[str] = frozenset(),
                 alone: bool = False) -> bool:
        """Whether ``said`` (words it has, all of them) is its whole name,
        ``unsaid`` the words it may lack. The shop may always be left out, and
        the brand too when he says more than one word: "melk" is not "Milka
        melk". A variation's own name is not enough when it is one word:
        "banaan" is no "Smoothie - Banaan", unless ``alone``: when nothing else
        goes by that word (see ``_the_one``)."""
        if self.product and len(said) < 2 and not alone:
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
          ) -> tuple[_Known, list[str], bool] | None:
    """The one food that goes by these words, the words as its name spells
    them, and whether its variation is the likeliest one rather than the one
    he named. None when there is none, or more than one. As he spelled them
    first: "kipfilet" is his Kipfilet, also when there is a "Kip filet"."""
    said = [w for w in said if w not in _SMALL]
    if not said:
        return None
    return (_the_one([(k, said) for k in library if all(k.has(w) for w in said)], last_had)
            or _the_one([(k, words) for k in library
                         if (words := k.in_its_words(said))], last_had))


def _the_one(fits: list[tuple[_Known, list[str]]], last_had: Callable[[int], int | None]
             ) -> tuple[_Known, list[str], bool] | None:
    """The food that is meant, of those that have all the words."""
    named = [(k, said) for k, said in fits if k.named_by(said)]
    if len(named) > 1:             # "Kipfilet" before "Kipfilet (vleeswaren)"
        named = [(k, said) for k, said in named if _covers(said, k.name)]
        return (*named[0], False) if len(named) == 1 else None
    if named:
        return *named[0], False
    # a product: "kwark", or "magere kwark" for its one variation with that word;
    # "bier heineken" is not the 0.0, unless he says so
    kinds = [(k, said) for k, said in fits if k.product
             and _covers(said, [w for w in k.product if w not in _SMALL])
             and _covers(said, [w for w in k.own if w[0].isdigit()])]
    if not kinds:                  # "melk" for the one "Halfvolle melk"
        kinds = [(k, said) for k, said in fits
                 if not k.product and k.named_by(said, _KINDS)]
        if (not kinds and len(fits) == 1 and fits[0][0].product
                and fits[0][0].named_by(fits[0][1], alone=True)
                and not any(w in _KINDS or w[0].isdigit() for w in fits[0][0].own)):
            return *fits[0], False   # "plan snickers": the one thing with that word,
                                     # after a food, a product or a kind of it by that
                                     # name; not "naturel", which says only which kind
        return (*kinds[0], False) if len(kinds) == 1 else None
    if len({k.food["group_id"] for k, _ in kinds}) > 1:
        return None
    if len(kinds) == 1:
        return *kinds[0], False
    last = last_had(kinds[0][0].food["group_id"])
    return next(((k, said, True) for k, said in kinds if k.food["id"] == last), None)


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
    """A food he names, with how much."""
    known: _Known
    said: list[str]           # what he called it
    number: float | None      # how many he said, if he did
    unit: str                 # of what: "gram", "glazen", "" for the food itself
    grams: float
    guessed: bool             # the variation he had last, of a product he named
    unsure: bool              # "2 biscuits" as 2 portions, while his library does not say
                              # what a portion of "Biscuits" is: it may well be two

    @property
    def food_id(self) -> int:
        return self.known.food["id"]


def _item(words: list[str], library: list[_Known],
          last_had: Callable[[int], int | None]) -> _Item | None:
    """The food and the amount in the words about one food, or None."""
    for number, unit, name in _readings(words):
        found = _find(name, library, last_had)
        if not found:
            continue
        known, said, guessed = found
        if number is None and not unit and known.several(said):
            continue
        grams = _grams(known, said, number, unit)
        if grams:
            # "een aardbei" of his "Aardbeien", not "een heineken" of his "Heineken"
            counted = [w for w in said if (number or 0) > 1 or w not in known.name]
            return _Item(known, name, number, unit, grams, guessed, unsure=(
                number is not None and not unit and not _portion(known.food)[1]
                and known.in_numbers(counted)))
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
    """The day of the page at ``path``, when that is the page of a day:
    Today's, or the one Plan a day is for."""
    parts = [p for p in (path or "").split("/") if p]
    if parts[:1] not in (["today"], ["plan"]):
        return None
    try:
        return date.fromisoformat(parts[1]) if len(parts) > 1 else today
    except ValueError:
        return today


def still_open(messages: Sequence[dict], path: str = "") -> dict | None:
    """The one card he has not added yet, for ``chat.ask``: what replaces it
    stays on its day. None when there are more (a card per day), or when he
    went to the page of another day since (``path`` against the ``path`` kept
    with his question): then he may mean that day."""
    today = clock.today()
    asked_on, found = None, []
    for m in messages:
        if m["role"] == "user":
            asked_on = m.get("path")
        elif m.get("proposal") and m.get("proposal_state", "open") == "open":
            found.append((m["proposal"], asked_on))
    if len(found) != 1:
        return None
    card, asked_on = found[0]
    here = _shown_day(path, today)
    if asked_on is not None and here and here.isoformat() != card["day"] and (
            here != _shown_day(asked_on, today)):
        return None
    return card


def _with_the_card(card: dict, said: _Said, items: list[_Item],
                   library: list[_Known]) -> dict[int, float] | None:
    """What is on the card he has not added yet together with what he names
    now: ``{food id: grams}``. A food that is on it already keeps its amount
    ("log banaan") or gets the one he says ("2 bananen"); with "nog" it comes
    on top. None when it is for Claude: a card for another day, a plan while
    he does not say plan (or the other way round), with a food that is not in
    his library or with more to it, and what may be meant another way
    ("volkoren brood" while there is white on it)."""
    if (card["day"] != said.day.isoformat() or bool(card["planned"]) != said.planned
            or card.get("as_one")
            or card.get("replaces") or not all(i.get("food_id") for i in card["items"])
            or len({i.food_id for i in items}) < len(items)):
        return None
    lines: dict[int, float] = {}
    for line in card["items"]:
        lines[line["food_id"]] = lines.get(line["food_id"], 0) + (line["grams"] or 0)
    products = [k.food["group_id"] for k in library
                if k.food["id"] in lines and k.food.get("group_id")]
    for item in items:
        there, product = lines.get(item.food_id, 0), item.known.food.get("group_id")
        if not there and product not in products:
            lines[item.food_id] = item.grams
        elif item.guessed and products.count(product) > 1:
            return None                  # "brood": the white on it, or the brown?
        elif said.more:
            lines[item.food_id] = there + item.grams
        elif said.more is None or not there:
            return None                  # on top of it, or instead of it?
        elif item.number is not None or item.unit:
            if (item.grams != there and item.unit not in _WEIGHTS
                    and (item.unsure or (item.number or 1) == 1)):
                return None              # "een banaan": one more, or one instead of two?
            lines[item.food_id] = item.grams
    return lines


def answer(db: NutritionDB, question: str, messages: Sequence[dict] = (),
           path: str = "") -> chat.Reply | None:
    """The card for a simple message, made without AI (``Reply.without_ai``),
    or None when Claude should answer it. ``messages``: the conversation so
    far, as the panel holds it; ``path``: the page the chat is open on. While
    a card is still open the new one holds that too (``_with_the_card``), so
    there is never more than one to add. Reads only."""
    today = clock.today()
    said = _read(question, today, clock.day_hours(_db._clock()), _shown_day(path, today))
    waiting = [m["proposal"] for m in messages
               if m.get("proposal") and m.get("proposal_state", "open") == "open"]
    if said is None or len(waiting) > 1 or _asks_him(messages):
        return None
    if path.strip("/").split("/")[0] == "plan" and not said.planned:
        return None                                        # planned, or eaten?
    library = [_Known(f) for f in db.foods(include_variations=True)]
    on_card = {i.get("food_id") for card in waiting for i in card["items"]}

    @cache                                 # one query, and only when it is needed
    def had() -> dict[int, int]:
        """``{product: the variation of it he had last}``: the one on the
        card he is still filling, else the one he logged last."""
        return {f["group_id"]: f["id"] for f in (
            *db.recent_foods(limit=1000),
            *(k.food for k in library if k.food["id"] in on_card)) if f.get("group_id")}

    items = _items(said.foods, library, lambda product: had().get(product))
    if not items or _means_something_else(settings.about_me(db), items):
        return None
    if waiting:
        lines = _with_the_card(waiting[0], said, items, library)
    else:
        lines = {}
        for item in items:                  # a food named twice is one line
            lines[item.food_id] = lines.get(item.food_id, 0) + item.grams
    if lines is None:
        return None
    proposal = chat_actions.check(db, {"day": said.day.isoformat(), "planned": said.planned,
                                       "items": [{"food_id": food_id, "grams": grams}
                                                 for food_id, grams in lines.items()]}
                                  ).get("proposal")
    if not proposal:
        return None
    for old in (i for card in waiting for i in card["items"] if i.get("photo")):
        for item in proposal["items"]:     # his photo of it stays on the card
            if item["food_id"] == old["food_id"]:
                item["photo"] = old["photo"]
    text, dutch = [chat.card_line(question, proposal=proposal)], chat.dutch(question)
    for item in items:                      # what was assumed, for him to check
        if item.guessed and item.food_id not in on_card:
            text.append(_which_one(item.known.food, dutch))
        if item.unsure:
            text.append(_how_big(item.known.food, item.number or 1, dutch))
    return chat.Reply(" ".join(text), proposal=proposal, without_ai=True)


def _which_one(food: dict, dutch: bool) -> str:
    """The variation that was taken for a product he named."""
    product, kind = food["group_name"], food["name"]
    return (f"Van {product} nam ik {kind}, die had je het laatst." if dutch else
            f"For {product} I took {kind}, the one you had last.")


def _how_big(food: dict, number: float, dutch: bool) -> str:
    """What one of the things he counted was taken for."""
    name, size = _db.variation_label(food), f'{food.get("serving_grams") or 100:g} g'
    if dutch:
        count = f"{number:g} portie{'s' if number >= 2 else ''} van {size}"
        return f"Van {name} nam ik {count.replace('.', ',')}."
    return f"For {name} I took {number:g} portion{'s' if number > 1 else ''} of {size}."
