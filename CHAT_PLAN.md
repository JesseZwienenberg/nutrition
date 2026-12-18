# The chat: plan (13 December 2026)

What is being built to make logging through the chat as effortless as it can
be, in which order, and how far it is. A later session continues from here.
What Jesse wants from the chat is in `CHAT_WISHES.md`; this file is the order
of work. Tick an item in the pull request that builds it.

## What the chat is for

Mostly things he eats once or for the first time: a sandwich at a bakery, a
restaurant dish, a new product. What he eats often he logs from his library
with the quick page or the add sheet, not through the chat. So ideas that
only speed up logging library foods have a low priority.

Changed on 16 December: he does want to log simple things from his library by
chat ("nog banaan"), as long as that is free and quick. That is built, without
AI (see Then). Ideas that cost a call for a library food still have a low
priority.

## The rules of the work

- The ground rules of `CHAT_WISHES.md` stay: the chat never writes, nutrition
  values never come from the model's memory, and it stays cheap.
- Rather code than instructions: what the code enforces is more dependable.
  Keep the instructions short and clear enough for Fast.
- He uses the app mostly on his Samsung phone, in Samsung Internet.
- **Money.** The chat bench (`bench/`) costs real money. A run stays at about
  10 cents (`--only` the situations a change is about). Anything more only
  after asking him. Spent so far: $4.31 for the baseline (13 December, Fast
  and Balanced), $0.12 for the round after the first go (14 December, Fast),
  $0.07 for the photo situations (15 December, Fast, four small runs; all
  right in the last run of each), $0.38 for Jumbo's product pages (16 December,
  Fast, seven small runs; each web search is a cent), $0.10 for the other
  supermarkets (16 December, Fast: reading 45 pages and two small runs),
  $0.006 for a new food as a variation (18 December, Fast, two situations).
- **GitHub Actions.** The repository is public since 14 December, so its
  minutes are free; the workflow is frugal anyway (see CLAUDE.md, Pitfalls).
- Build in a few pull requests, each with ordinary tests (free), merged when
  green. The paid bench runs once at the end of a go, not per pull request.
  New situations are not first run against the old code (that costs money
  too); the baseline below already shows what failed.

## The baseline (13 December, before any change)

| | Fast | Balanced |
|---|---|---|
| Right | 32 of 39 | 36 of 39 |
| Cost of the round | $0.31 | $4.00 |
| A simple log | about $0.004 | about $0.08 |
| Median per situation | 4 s | 4 s |
| Slowest | 40 s | 34 s |

Wrong on both: a "broodje kroket" and a "klein bolletje" were built from his
Kaiserbroodje plus loose toppings instead of one new product; of two
sandwiches each "as one product" only the first reached the card. Wrong on
Fast only: "vandaag" became the day on the screen; what was already added
came back on the next card; the note's "broodje kipfilet" was built from
library parts; the Dr. Oetker pizza in the library was not found (the search
ignored the brand). Also: Fast answered in English to Dutch at least twice,
answers repeated the whole card, and the slow ones did 8 to 11 searches one
after another.

## First go

### Block 1: cheaper and faster

- [x] **Prompt caching.** The tools and instructions are stored for five
  minutes, and every round of a question reads what came before at a tenth
  of the price.
- [x] **The card is the answer.** No round more to describe a card: the
  model's short note with it, or one line the app writes, in his language.
- [x] **One search for everything.** `search_foods` takes several look-ups in
  one call, finds a food by its brand and variation too, and offers similar
  foods (marked `near`) when none has every word.
- [x] **The same thing twice gets the same values.** What he logged just once
  before is offered again (`eaten_before`, `same_as`), and a new food with
  the same name is not estimated again: the estimate is the most expensive
  part of a log.

### Block 2: the card right in one go

- [x] A dish he names as one thing is one new product; a library food only
  when it is the same thing.
- [x] What was already added does not come back on the next card (in code).
- [x] "Vandaag" is always today (in code).
- [x] Two cupcakes are 2 portions, not 1.
- [x] 60% of a chocolate letter of 200 g is 0.6 portion, not 1 (18 December).
- [x] Corrections are remembered ("met bolletje bedoel ik…"): a card, and
  his tap adds the line to About you, where he can see and change it.
- [x] Several days in one message: a card per day.

### Block 3: the card and after Add

- [x] The card shows at once; the kcal of estimates follow.
- [x] After Add the chat goes away and the day shows, the new lines lit up.
- [x] Undo after Add.
- [x] A photo also when he taps Add quickly.
- [x] Small / Normal / Large to tap on a new food's line.
- [ ] Other choices to tap ("with dressing?"): not built. It needs optional
  lines on a card, which touches everything that reads a card's items.
- [x] A range with an estimate.

### Block 4: getting it in

- [x] A box on Today: type there, and the chat opens with its card for that
  day. (The card shows in the chat panel, not inside the page.)
- [x] The return key is a new line on his Samsung. To confirm on his phone.
- [x] Shortcuts on the home screen: "Tell the chat" and "Photo of my plate".
  To confirm on his phone (reinstall or update the app first).
- [x] Change a logged line from the day: "Change with the chat", and a card
  that comes instead of the logged entry.

### Then

- [x] GitHub stopped starting jobs on 13 December (the month's free Actions
  minutes were used up). On 14 December the repository was made public
  (Actions are free there) and the workflow made frugal (#85). Blocks 1 to 4
  went live the same morning (#81 to #84).
- [x] One whole round of the bench on Fast (14 December, commit 6b61fbe).
- [x] Simple messages without AI (16 December, `chat_simple.py`): an amount,
  library foods and a day are a card without a call; the rest goes to Claude.
  Tested for free: `tests/test_chat_simple.py` also puts every situation of the
  bench through it, and what it answers has to pass that situation's checks.
- [ ] Jesse tries it on his phone (what to try: below).

**The round after the first go** (14 December, Fast):

| | Baseline (13 Dec) | After the first go |
|---|---|---|
| Right | 32 of 39 | 43 of 44 (plus 1 not built) |
| Cost of the round | $0.31 | $0.12 |
| A simple log | about $0.004 | about $0.001 |
| Until the card is there | median 4 s, slowest 40 s | median 2.8 s, slowest 8 s |
| Until everything is done | | median 3 s, slowest 26 s |
| Answers with "u" | some | 0 of 49 |

The bench asks its questions within minutes of each other, so most of them
read the prompt cache: that is the best case. A single question after more
than five minutes pays to store the cache (a quarter more than plain input on
that part); with a round less per log it should still cost less than before,
but that is an estimate, not measured.

Still wrong: "driekwart stokbrood" got his library's sliced white bread
("Brood - Wit", 190 g) instead of a new food. Close in values, and the
answer said so, but against the rule "a library food only when it is the
same thing". The variation by chat was not built then (on purpose, see
below); a new food offered as a variation came on 18 December, at his request.

What he should try on his phone: a dish from outside ("broodje kroket bij de
bakker"): the card at once, its kcal a moment later, Small/Normal/Large and
the range; Add: the chat goes away, the line lights up, Undo; on another
day's page "vandaag een appel"; after Add "o ja, ook nog een stroopwafel";
"gisteren een appel en vandaag een banaan"; the return key in the chat box;
the box on Today; a logged line → the chat icon → "… was eigenlijk zalm";
a lasting correction ("met een bolletje bedoel ik altijd…") → Remember this?;
the shortcuts (long press on the app icon; the app may need reinstalling).

## Second go (after he has tried the first on his phone)

- Work through open notes: a button at a note, all open notes, one by one.
- Photo now, log later: photos wait with their time.
- Cutlery and hand as a measure in plate photos; his six plate photos (sent
  13 December) as bench situations. They are not in the repo yet: ask before
  adding them (his hand is on one).
- A menu or a receipt: a photo, then tap what he had.
- A gap in the day: no lunch by 14:00, a card on Today.
- The microphone to the end. Needs testing on his Samsung. (The words are
  visible while he speaks since 17 December, also while adding.)
- Share to the app from the gallery. First check that Samsung Internet can.

## Left out for now (they are about logging from the library)

Learning his portions, sending his usual foods along with each question,
"the same as yesterday", the evening check with his usual snacks, habits per
moment of the day. (Variations by chat: a new food offered as a variation of
one of his products was built on 18 December, because he asked; making an
existing food a variation is on its page, not in the chat.) Also left out: logging without a card
when it is certain (it breaks the rule that the chat never writes), and a
whole day in one spoken message.
