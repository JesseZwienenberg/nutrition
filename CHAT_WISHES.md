# Chat wishes

What Jesse wants from the chat (the Ask panel), collected on 12 December 2026
from the pull requests and from our conversations in the Claude project.
**Read this before you change the chat.** When a new wish comes up, add it
here in the PR that builds it; when one changes or is dropped, change it here
too. This file is the one place to look.

Each point says where it comes from: a PR, or Jesse's own words. Many of them
live only as a rule in the chat's instructions (`_instructions` in
`nutrition/chat.py`) or in a tool description (`nutrition/chat_actions.py`).
The model follows those, but no code enforces them, and they have only been
tested with scripted answers. So check them with the real model after a
change: the chat bench (`bench/`, #78) sends situations from this file to the
real model and scores the cards. It costs money: about 10 cents a run, more
only after asking him (#80). The order of work is in `CHAT_PLAN.md`.

What the chat is mostly for (13 December): "De chat is voornamelijk voor
dingen die ik eenmalig eet of voor het eerst." What he eats often he logs
from his library, not through the chat. Since 16 December the chat is for
simple things from his library too, as long as that costs nothing (Simple
things without AI, below). And every wish here is a floor, not a ceiling: "Zie
CHAT_WISHES.md als ondergrens, niet als plafond."

## Ground rules

- **The chat never writes by itself.** Everything goes through a card he
  confirms: Add, Apply, or Check and save in a form. (TODO.md, from the start;
  #12, #30, #43)
- **Numbers come from his data or a named source, never from the model's
  memory.** An estimate is labelled as an estimate. (the project's principles;
  the instructions)
- **Cheap by default.** "Can you make it the cheapest LLM to test a bit?" The
  chat runs on Fast (Haiku); Balanced and Best are a choice in Settings →
  Assistant. (review chat, November; #10)
- **A very strong model for one message.** "I would like to be able to easily use
  a very strong language model for one message in the chat. (…) a really complex
  question that I can easily use a stronger model for this one instance only."
  So a switch under the box, for the next message only; it never stays on.
  (22 December)
- **As cheap as it can be made.** "De prompt caching vind ik een belangrijk
  punt. En sowieso alle kostenbesparende dingen." The tools and instructions
  are read from the prompt cache; a card needs no round to describe it; one
  search looks up everything; the same thing twice is not estimated twice.
  (13 December)
- **Simple things without AI.** "Stel dat je zegt, nog banaan. Dan wil ik
  eerst zonder AI gaan kijken in mijn library of er een product is dat banaan
  heet. En dat dan 1 keer loggen op vandaag. (…) Mocht er niks matchend gevonden
  zijn in mijn library of iets anders aan het bericht niet begrepen worden, dan
  wil ik het met AI doen." So "log 3 pannenkoeken gisteren" is a card at once,
  without a call; one word that is not understood and the whole message goes to
  Claude. It is still a card he adds himself. Why: the few cents kept him from
  logging things from his library by chat, and the answer took a moment.
  (16 December; `chat_simple.py`) Also for a food on the card that is still
  open: "Log liga evergreen krenten biscuits" went to Claude for that reason
  the same evening ("Het lijkt erop dat het tweede bericht ook gewoon met AI
  ging. Klopt dit? Is er iets mis?"). Now that card comes back, for free.
  And for a plan: "Plan 4 kaiserbroodjes." went to Claude for a card he could
  have had at once ("Dit zou ook wel zonder AI moeten kunnen.", 18 December).
  Now "plan" makes a card of planned foods without AI. Asked whether "morgen",
  "overmorgen" and weekdays ("plan zaterdag een pizza") should work too: "Ja".
  Later that day "plan twee kiwi's" went to Claude for his "Kiwi Green" ("Dit
  kon zonder AI."): a word for the kind may be left out in English too.
  "plan Snickers" (his Candybar - Snickers) went to Claude on 19 December
  ("Waarom ging dit niet zonder AI?"): a variation's own name, written as a name.
  Then: "Met kleine letter wil ik het ook zonder AI doen. In het geval van
  paprika zou hij gewoon het product paprika moeten pakken, dit moet voorrang
  hebben op een variatie van een product waarbij de variatienaam paprika is."
- **The cost in sight.** Under each answer: what was looked up and what it
  cost; this month's total at the bottom; the app stops at its own monthly
  budget ($10 by default). (#10)
- **How it answers** (in the instructions): short and concrete, the answer
  first; precise about statistics; in the language he writes in.

## Logging

- **Always a card in the first answer.** When he asks to log something, the
  first answer always has a card with the likeliest guess, ready to add, also
  when something is unclear. A question can go with the card ("was there
  dressing on it?"), never instead of it; when the guess is wrong, he answers
  and the card is replaced. In his words: "als ik vraag om iets te loggen, dat
  je dan altijd in het eerste bericht al het meest aannemelijke klaarzet om te
  loggen. Omdat in de realiteit zal het heel vaak kloppen." (13 December)
- **Don't ask how much he ate.** No amount means all of it: the whole package
  or piece, with the weight on its label or package. Only for a pack that is
  clearly many portions (a bag of rice, a loaf) one usual portion. The card
  comes at once and says the amount; when he had less, he says so or changes
  it on the card. In his words: "9 van de 10 keer als ik slechts een deel heb
  gehad, dan had ik het ook wel gezegd." (chocolate letter, 12 December, #68;
  test `test_without_an_amount_it_takes_all_of_it_and_does_not_ask`)
- **Don't ask for a weight he doesn't know.** "Three quarters of a baguette"
  becomes grams from a typical weight (web search if unsure), and the chat
  says which weight it took. (#59)
- **A food's own portion** when he names that thing: "a banana" is one
  portion, without asking. Never a slice's weight for the whole loaf. (#20,
  #59)
- **One search for everything.** All the things he named go into one
  `search_foods` call. A food is found by its brand and its variation too
  ("pizza dr oetker", "magere kwark"). When no food has every word, the
  similar ones come back marked `near`: only to be used when it is the same
  thing. (13 December; the baseline's slow cases did 8 to 11 searches)
- **Dutch names.** The library is mostly Dutch: search with the Dutch word,
  and try another word before saying a food isn't there. (#20)
- **One card, no detour.** Something that isn't in his library goes straight
  onto the Add card; never "save it as a food first, then ask me again". (#58)
- **He chooses per new food, each time:** Just this once, or Into my library.
  (#30, "as you asked")
- **Unclear what he wants? The card, not a question.** He sent only the link
  of a Jumbo cheese, and the chat asked whether to log it or put it into his
  library, and how much he had. "I don't like that it asks me what I want to
  do with it. It should just make the card and I can just choose on the card
  if it's just once or if I want it into my library." So a food he only
  names, links or shows gets the log card at once (the amount as in "Don't
  ask how much"); `propose_food` only when he clearly asks for his library
  without logging. (18 December; bench `alleen-link`, `alleen-product`)
  The bench then showed the link alone still gave no card: the app couldn't
  read the cheese's label (Jumbo's own products write "kJ 1619 / kcal 390"),
  and the chat, having taken the product from the shop's list, was only
  offered Open Food Facts or an estimate, found nothing there and asked
  instead. Now that label is read, and when a label can't be read on his
  link, what the chat read on that page itself comes first. (18 December)
- **A dish he names as one thing is one product.** A broodje kroket, a
  small roll with carpaccio, a salad in a restaurant: one new food with a
  description, not built from library foods; two such things on one card are
  two products. Only what he lists as parts, or made from his own products,
  is split. (12 December, "Ik wil broodje met carpaccio als een product en
  broodje met eiersalade als een product"; in the instructions)
- **A library food only when it is the same thing.** Not a similar one: for
  "klein bolletje" the chat once took his Kaiserbroodje. The search marks
  similar foods `near`. (12 December; in the instructions)
- **What a card already added never comes back.** The panel tells the chat
  what its cards put in his log, and the code takes those items off a new
  card and says so. Having the same again is still possible ("nog een
  banaan"). (12 December; in code: `chat_actions.drop_added`)
- **"Vandaag" is always today.** Also with the chat open on the page of
  another day: when he says vandaag, vanmorgen, vanavond or today and names
  no other day, the card is for today's date. Only "deze dag" means the day
  on the screen. (12 December, he logged patat on the wrong day; in code:
  `chat.means_today`)
- **Several days in one message give a card per day.** "Gisteren een appel,
  vandaag een banaan": one answer, two cards, each with its own Add.
  (13 December)
- **A count is portions.** Two cupcakes that aren't in his library are one
  line of both together, and one cupcake is the food's portion: 2 portions,
  not 1. (12 December; `pieces` on the card, `chat_actions.portion_of`)
  Drinks too: "drie glazen pinot noir" was logged as 1x 450 g; it is 3x a
  glass of 150 g. When the model leaves out a count he named, the app sends
  its call back once. (25 December; `chat_simple.count_said`, bench
  `glazen-wijn`, not run yet against the real model)
- **A share is part of a portion.** 60% of a white chocolate letter of 200 g
  that isn't in his library is 120 g, and the whole letter is the food's
  portion: 0.6 portion, not 1 portion of 120 g. When there is no clear
  portion, the entire thing is one portion. In his words: "when there is no
  clear portion, just use the entire thing as one portion. So, one portion
  should be 200 grams, meaning that if I add 120 grams, that the portion is
  0.6." (18 December; `pieces` below 1 on the card, `chat_actions.portion_of`;
  also for the same thing as once before, `same_as`)
  Also when he gives grams and the whole's weight: "Add to library and log
  200g for today. The entire bag contains 272g." with photos of a bag of
  Doritos and its label gave a portion of 200 g in the food form. The bag is
  the portion: 0.74 of it. (20 December; `whole_g` on the item,
  `chat_actions._of_whole`; bench `deel-van-pak`)
- **A piece weighs what his page says.** "Voeg vijf zoute stengels toe" got
  2 g a stengel from the chat, and after the link of AH's page ("gebruik dit
  als referentie") the card had that page's values but still 10 g, "terwijl
  op de pagina die ik stuurde duidelijk staat portiegrootte 7,5 gram". When
  the page or label the values come from gives the weight of one piece (its
  portion, when a portion is one piece), the chat gives it as `piece_g` with
  the count, and the app makes the grams the count times that: 37.5 g, and
  one stengel is the portion. Not when a portion is several pieces (a handful
  of sticks), or he gave the grams himself. (18 December;
  `chat_actions._by_the_piece`; bench `stengels-link`)
- **Je, not u.** And Dutch when he writes Dutch. (12 December: "uw
  Today-pagina"; in the instructions, and the app's own line is in his
  language)
- **The card is the answer.** Once a card is made there is no round more to
  describe it. With it comes the model's short note (what it assumed, and a
  question if the answer would change the card), or else one line the app
  writes itself, in the language he wrote in. The answer never repeats what
  is on the card. (13 December)
- **After Add, the day shows, without the chat on top.** "Zodat je ook echt
  de feedback krijgt dat het daadwerkelijk is toegevoegd." The chat goes away,
  the day's page opens with the new lines lit up for a moment, and an Undo
  takes them out again. Apply on a changes card puts the chat away too.
  (12 December; the lit lines and the Undo were suggestions he agreed to on
  13 December)
- **And the page scrolls to them.** A new line comes last, on a phone several
  screens below the top of the page: "Dat je dan niet alleen de chat closed en
  naar de goede dag gaat, maar ook scrolt naar de goede plek. Dus dat je het
  product daadwerkelijk in je beeldscherm ziet." (17 December) The same after
  Apply, to the lines that changed, and after Use this photo, to the line with
  the new photo; without an Undo there. (a suggestion he agreed to the same day)
- **The card shows at once.** A food that isn't in his library no longer
  holds the card back while its values are estimated: the card comes first
  ("estimating its values…"), the kcal follow. Add waits for them if he is
  quicker. (13 December)
- **And the values come quickly.** A photo of an orzo salad became a card of
  nine parts, and "it is taking forever to estimate the nutrients for the
  ingredients". One request had to think about and write out all nine
  before any line showed. Now a card's new foods are split over at most four
  requests side by side (one food each up to four), and each line is filled
  in as soon as its own request is in; one that goes wrong is asked again on
  its own. Not one request for each of nine parts, because each sends the
  photo again. (18 December)
- **Also when he minimizes the app.** "It is stuck on estimating its values
  forever. Probably because I minimized the app. But now I can not add it."
  The values come whether he is there or not, and a card that was left
  waiting gets them when he opens it. (25 December)
- **Small, Normal, Large.** One tap on a new food's line for a smaller or
  larger portion than the chat took, because the amount of something eaten
  out is a guess. (13 December)
- **How many he had of what is on the photo.** He took a photo of one kransje
  and ate three. He can type 24 g instead of 8, "maar ik zou liever in dit menu
  aangeven dat ik 3 porties heb gehad van wat er in de foto staat." So − and +
  behind the sizes: 3× makes the grams 24, and one kransje of 8 g is the
  portion. On a new food's line, and on a food from his library when a photo
  went along. (25 December; `chat_actions.set_times`)
- **The card can be edited:** amounts can be changed, ✕ leaves a line out,
  and Add checks the amounts. (#30)
- **A correction replaces the card.** The chat makes a new card instead of
  asking him to edit the old one, so only one Add is ever open. (#59)
- **What he asks for goes on the card at once, a guess too.** With a card for
  ham open he asked "Kun je gokken hoeveel een plakje weegt en dat de portie
  maken?" The chat guessed 15 g, left the card at 125 g and offered to change
  it, so he had to ask again: "Ik zei toch pas de portie aan? Dus doe dat in
  het kaartje." Asking for a change is the yes: the new card comes in the same
  answer, and its note says that the value is an estimate. A question that
  changes nothing still gets just an answer. (29 December; in the
  instructions; bench `gok-op-de-kaart`, `vraag-over-de-kaart`)
- **A new card reuses what the card before it found.** Every correction of the
  ham searched for the same product again. "Yes I want to reuse the first
  lookup in those scenarios." A new food that stays on the card keeps its
  values, their source, its photo and its price without a search or a new
  estimate; only his amounts and portion change. It is looked up again when he
  means another product, gives values or a link, or says that it is wrong. Only
  while the card is still open. (29 December; `chat_actions.from_card`; bench
  `gok-op-de-kaart`, not run yet against the real model)
- **And it stays on that card's day.** He asked for a chocolate letter on the
  day he had open, 1 December, and got the right card. After his "Melk" the new
  card was for today, 25 December: "na de correctie heeft hij het bij vandaag
  toegevoegd." So a card that replaces one still open keeps its day, unless he
  names another day or went to another day's page. The chat was also told
  that page was "Today, the day 2026-12-01" and wrote "vandaag, 1 december";
  another day's page is now called "the log of the day … (not today)".
  (25 December; in code: `chat.keeps_the_day`, `chat_simple.still_open`; bench
  `correctie-andere-dag`, not run yet against the real model)
- **The whole as one product.** "Het lijkt me een goed idee om altijd de optie
  te geven om het geheel als 1 product toe te voegen in plaats van allemaal
  losse dingen." A card with two or more lines has an "As one product" switch,
  with a name the chat suggests; "als één product" in his question turns it
  on. (wrap with lettuce and tomato, 8 December, #65)
- **As one product, only the whole gets a photo.** A photo of an orzo salad
  became a card of nine parts, logged as one product. "If there are this
  much ingredients, I don't really need an image for every ingredient. I
  will probably end up using this as one product anyway." So while the card
  is as one product, no photo is looked up for its parts, only for the whole
  (or his own photo is its picture); switched off, the parts get theirs then.
  (18 December)
- **A photo of what he eats or drinks,** on a plate or not: each part named,
  with estimated grams (large portions are easily underestimated), on one card, and said to be estimates.
  (#30) A photo sent without words asks "What is in this picture?", not "on my
  plate": "It is not always on a plate." The shortcut, the camera button, the
  chat's own words and its instructions say food too. (25 December)
- **What something really was, in one card.** "De kip van gisteren was
  eigenlijk zalm": one card that comes instead of the logged entry
  (`replaces`); Add swaps them, and the Undo on the day puts the old one
  back. On a logged line in Today, "Change with the chat" opens the chat with
  that entry in the box, for him to finish the sentence. (13 December)
- **Changes to what is logged** (an amount, another day, out, planned →
  eaten) go through a card with Apply. (#43)
- **Plans and advice come from the planner,** never from the chat's own pick
  of foods or amounts. (#40)
- **A recipe becomes a meal** of library foods, saved in the meal builder.
  (#46)

## Values of foods that aren't in the library

- **In this order:** his own values (typed, or on a label photo), used exactly
  and shown as "your values", not as an estimate; then a page he linked
  (18 December, below); then Open Food Facts by
  barcode (the app takes the label values, never the model); then a page the
  chat's web search found; only then an estimate. (#58, #59)
- **Estimates come from Balanced** (Best when the chat is on Best), because
  Fast's estimates were too far off. The values have to add up (calories
  against the macros), or they go back once. (#33)
- **The same thing twice gets the same values.** What he logged just once
  before (a broodje from the bakery) is offered when he names it again
  (`eaten_before` in the search, `same_as` on the card), and a new food with
  the same name as an earlier one gets its values without a new estimate. It
  keeps its emoji and picture. (13 December)
- **An estimate shows how sure it is.** The estimator says how far off its
  energy may be, and the card shows the range for the grams on it ("probably
  720–1350 kcal"). (13 December; asked for in the estimate chats, see below)
- **The card says where the values come from.** (#33, #59)
- **And the line above it says the same.** Above a card that said "estimated by
  Claude", the chat wrote that the values came from the Jumbo page, with that
  page's numbers (390 kcal per 100 g; the card had 357). "Why does it say it
  estimated the nutrition values, even though I feel like he looked it up on
  the page?" The chat writes its line before the app knows where the values
  come from, so the app now checks it against the card: a sentence that names a
  page, label or Open Food Facts the values don't come from, or an energy that
  is on no card, is taken out, and when it named a page or label above an
  estimate, "Let op: de waarden op de kaart zijn een schatting." takes its
  place. (18 December)
- **When he names the shop, the shop comes first.** "Voeg alpaca cola toe
  van de Albert Heijn" found the product on Open Food Facts, with no photo
  on the card and no price, and the chat said it found no "Albert
  Heijn-eigen product". Now naming AH (Albert Heijn, AH, Appie) makes the
  product search ask AH's own range first: its label values, its photo
  (shown on the card, so none is looked up) and its usual price with the
  package size, all from AH and none from the model. A log card with "Into
  my library" is fine for this; the library gets all of it. Open Food Facts
  still comes after, for what AH doesn't have. (15 December)
- **Jumbo too, and on every card.** "voeg toe Liga Evergreen krentenbiscuit
  van de Jumbo" gave a card, and behind Into my library a form, without a
  photo and a price, with "(Jumbo)" behind the name ("wat helemaal niet nodig
  is") and an empty brand ("Bij brand staat geen liga, terwijl dat er wel zou
  moeten staan"). Now naming Jumbo makes the chat look for the product's page
  on jumbo.com first, also when Open Food Facts has the product. The chat only
  finds the page; the app reads the label, the photo, the usual price and the
  package size there, for a card to log as well as for a new food. The shop
  never goes into a name, and the brand has its own place on the card, whatever
  the values come from. (16 December)
- **The brand has no place in the name.** "Unless the brand-name is the name of
  the product of course. But in this case it is just a kiwi gold, from Zespri."
  The shop's page called it "Zespri Kiwi sungold" and the app copied that. Now the
  app takes the brand out of every new food's name, whoever put it there, and
  the card shows it behind the name. It stays when the model says that the brand
  is what the product is called (`brand_is_name`), or when nothing that says
  what it is would be left (Coca-Cola Zero). (29 December)
- **A product of a supermarket costs next to nothing, at any of them.** "It cost
  me 2 cents to add the Jumbo Evergreen (…) I think that's a lot for just a
  single product." Most of that was the paid web search for the product's page.
  The app now finds the page itself in Checkjebon's open list, for free; a shop
  product costs 0.2 to 0.4 cents. And "it also has a lot of data from other
  supermarkets, right? So we might as well just use that as well": Plus,
  Hoogvliet, Spar and Poiesz work like Jumbo; Dirk and Vomar show no label, so
  they give the photo and the price and Open Food Facts the values. The list's
  own prices are not used: half of those compared were out of date. A paid
  search only when neither the list nor Open Food Facts has it. (16 December)
- **A product from the shop's own site comes with its photo and price.** He
  added Katja Biggetjes with the values from ah.nl, and got no picture and no
  price, "terwijl de prijs en het totaalgewicht duidelijk vermeld staan op de
  site". The chat gives that page as the source and the price and package size
  it shows; the app then asks the shop itself for the product's photo and its
  usual price (not a bonus price). When the shop refuses the server, the price
  read on the page stays, and a photo can still be pasted as a link in the
  form. (15 December)
- **A label copied from the shop is checked already.** "If the nutrients are
  literally copied from a website, you can automatically check the box." So a
  new food whose values the app itself took from the supermarket (AH's app, or
  the label on a shop's product page) comes with "I've checked this product's
  data" ticked: in the form behind Into my library or Check and save, and on
  the food logged just this once. Not for Open Food Facts (anyone fills it in,
  and what is missing there becomes 0), not for values Claude read on a page
  ("read by Claude": on 18 December the chat said such a read of Plus's
  musketkransjes had no protein, where the page gives 5.1 g), and not for his
  own. (18 December; `chat_actions.from_the_shop`) Nor for half a label: one
  without protein, carbs or fat.
- **A link he gives is the source.** He sent the link of a Jumbo cheese ("Ik
  bedoelde deze"), and the card said "estimated by Claude": his link was
  refused, because only pages the chat's web search found counted. "If I give
  it a link, it checks that page and uses the nutrition values on the page."
  Now a link in his message (now or earlier in the conversation) comes right
  after values he typed himself, before any search. A supermarket's product
  page is read by the app (its label, photo and price, as above); any other
  page the chat reads itself with web fetch. When the app can't read a shop's
  page, the chat reads it. (18 December) The same evening he pasted the
  plus.nl page of his kransjes and the chat paid for a search to "find" it.
  So also: when his message holds one shop link and the card one new food
  without a page, that link is its page, whatever the chat says, and his
  link is that product whatever the chat called it (`chat.his_links`).
- **Not in the app's list is not "not at the shop".** "Voeg toe, kransjes van
  de PLUS": the product was not in Checkjebon's list (Plus's part of it is
  months old, its festive products were Easter's), so the chat estimated it,
  and then told him "Ik vind de … niet op de PLUS-website", which it had never
  looked at ("Het product staat gewoon op de website van de PLUS"). Now the
  search says its list is old and incomplete and that the web comes next; the
  chat is told never to say a shop lacks something on the strength of that
  list; and when he named a shop and the chat wants an estimate without having
  searched the web, the card goes back once with "look on the web first". One
  paid search (a cent) in that case, none when the list has the product.
  (18 December; `chat.ask`'s `search_first`, `assistant.NOT_LISTED`)
- **No quiet zeros.** A value a label or a page does not say counts as 0, and
  the card now says which: "Not on the label, counted as 0: fiber". Values the
  chat read on a page must have energy, protein, carbs and fat, or the card
  goes back (it had left the protein out and called that 0). And the chat's
  line with a card holds no nutrient numbers; when the app put the shop's
  label over what the chat read, the chat's line is dropped for the app's own,
  because it may quote what went: his kransjes were logged with 5.1 g protein
  under a line saying there was none. (18 December; `importer.unsaid`,
  `chat_actions.missing_text`, `half_read`)
- **The shop's own name.** The card called Plus's "Chocolade musketkransjes
  fairtrade" "Chocolade Musket", the chat's guess from an earlier turn. A
  product read from a shop's page or from AH's range now has the shop's name
  for it, without the package size behind it. (18 December;
  `importer.shop_name`)

## Photos

- **Two photos of a product: the package and its label.** "Ik wil een
  voedingsproduct loggen en daarbij wil ik vaak 2 foto's uploaden. 1 van het
  product en 1 van de voedingswaarden." Several at once from the gallery, or
  one by one with the camera, at most four with one message. The values come
  from the label and the package is the picture, in whatever order they were
  sent. Send waits for a photo that is still uploading. (15 December)
- **A photo of the product that comes later becomes its picture too.** "Als
  ik later in de conversatie een plaatje upload van het product zelf dan
  wordt het niet de afbeelding." On a card that is still open it goes
  straight on, and the amounts, the values and his choice stay as they are.
  What he added or saved already gets it with one tap (Use this photo). The
  label may come later as well: new values, the same picture. (15 December;
  `propose_photo`)
- **Several products on a photo: the one in the middle.** His photo of a
  shelf had the chocolate kransjes in the middle and the chat took the almond
  ones at the right edge. "If I don't specify which product in the image it
  should be, then it must be the middle one", taken at once, without asking:
  "I can always ask it to choose a different one later." (18 December; a rule
  in the instructions)
- **A question with a photo is answered by Balanced**, also when the chat is
  on Fast: Fast took the wrong product and misread what it saw. It costs more
  (about 2 to 3 cents instead of a few tenths), also for follow-ups while the
  photo still goes along; he chose that. Best stays Best. (18 December;
  `chat.model_for`)
- **A photo of just the label is not the product's picture.** He'd much
  rather have a real picture of the product ("een plaatje van een
  chocoladeletter"). The chat says per new food which of his photos shows the
  food itself (`photo_number`); when none does, a photo is found online.
  (chocolate letter, 12 December, #68)
- **Also when he taps Add quickly.** A food logged just this once before its
  photo was found gets one in the background afterwards (not when he took the
  photo off the card). On 12 December two cupcakes ended up without one.
  (13 December)
- **Every new food on a card gets a picture.** "Waarom krijgt dit niet een
  plaatje van een corndog?" Without a usable photo of his, one is found online
  right after the answer (Open Food Facts and free photo sites, Claude's pick
  and crop). The cross leaves it off. (#63)
- **His own photo of the food** becomes its picture, just this once and in the
  library. (#58)
- **A photo of something from his library: for that one time.** He sent a photo
  of his plate with "1061 gram kip stoofpotje"; the card was right, but the log
  showed the usual picture. "I want for this one log to have this specific
  picture." So the line on the card shows his photo, and only that entry in
  his log keeps it; the food and its other entries keep their own picture. The
  cross on the card leaves it off. One photo of a plate with several foods of
  his goes to none of them. Sent after Add, the card asks: Just this once, or
  Always. (31 December; `log_entries.photo`, `chat_photos.hand_out`)
- **Except for a supermarket's own product: then the shop's photo.** He sent a
  photo of a Jumbo protein bar with "Voeg toe"; the values came from Jumbo's
  product page, but the picture was his own snapshot. "If a product is
  literally exactly found on the website of a supermarket, then I want to use
  the photo on the website of the supermarket." So when the app itself found
  the product in a shop's range or on its product page, and the shop gives a
  photo, that is the picture on the card, in his log and in his library. His
  photo still goes to the chat (to recognise the product), and it is the
  picture when the shop gives none or the product is not a shop's (Open Food
  Facts, an estimate). (18 December; `chat_photos.his_for`)
- **Values read on a web page: that page's photo of the product.** He asked
  for a quarter of a small NXT Level banana shake; the values came from
  nxtlevel.com ("read by Claude"), but the card got a stock photo of another
  protein shake. "Er stond ook een heel duidelijk plaatje op die site en die
  is niet gebruikt. [...] Is het te maken dat als de voedingswaarden op een
  site worden gevonden, dat ook het plaatje van die site wordt gebruikt? Als
  het een plaatje van het product zelf is." So the page's own photo (its
  og:image) is the first photo Claude's pick looks at, marked as that page's,
  and it is the picture when it shows the product itself; a logo or a banner
  is passed over for the usual photo search. His own photo of the food still
  comes first, and a supermarket's page gives its photo as before. (18
  December; `photopick.page_photo`)
- **Also a supermarket's page that Claude read.** The zoute stengels card
  above got a stock photo of zoute sticks: AH's app did not answer, so the
  chat read his AH link itself ("read by Claude"), and that page's photo was
  skipped because a shop's page was taken to have put its photo on the card
  already. Now such a page's own photo comes first too, like any other
  page's. (18 December; `photopick.page_photo`)
- **No photo rather than a photo of something else.** "What on earth is the
  image that is attached to the product? It is an image of a house." Claude's
  pick had to choose one of the photos it was shown, even when none showed
  the food. Now it may choose none (0), and then the card, the food saved
  without a photo and the chooser get no pick: the tile shows its emoji. It
  goes by what a photo shows, not by its title. (18 December;
  `photopick.NONE_FITS`)
- **His photos go along with follow-ups** until New conversation or their
  cross. A new photo joins the earlier ones until the card is added or saved;
  after that it takes their place. (#58; joining since 15 December)
- **Photos have to be quick.** Waiting five minutes for Claude's pick was
  "completely unusable". Everything now has a time limit, and a new food saved
  without a photo gets one in the background (Settings → Assistant → Photos for new
  foods). (#67)

## Voice

- **A microphone with an NL/EN switch.** (#42)
- **He reads along while he speaks.** "Dat terwijl je aan het praten bent, de
  woorden al in het tekstvak komen": in the box itself, after what was there.
  When he types in the box or taps Send while it still listens, the microphone
  stops and the box stays as he has it. (17 December) An empty box was meant to
  show the words before, but the script looked for the box in the wrong place,
  so nothing showed.
- **"Log banaan" stays log.** "Als ik de tekst inspreek, log banaan, dan komt
  dat heel vaak in het tekstvak te staan als nog banaan." Where a sentence
  starts, "nog" becomes "log" while he speaks. The tidying never changes
  "log". (17 December; his own example "nog banaan" of 16 December may have
  been a misheard "log banaan" too.) At first a "nog" in front of a number or
  a word like "een" stayed. On 18 December a message he spoke kept its
  "nog": "When I say nog as the first word, you can always change it to
  log." So now it always does.
- **It never sends by itself.** What it heard goes into the text box, after
  anything already there, so he can read it back (and change it) and tap Send
  himself: "Als ik de microfoon gebruik in de chat, wil ik niet automatisch
  het bericht versturen. Ik wil het eerst even terug kunnen lezen." (12
  December, #71; before that it sent by itself, #42)
- **It stops listening after 4 quiet seconds or a tap:** "Echt pas als ik 4
  seconden niks zeg of handmatig op de knop druk." (#60)
- **As in the unforget app:** 8 seconds for the first word, Android's repeated
  results handled, a stuck Chrome stopped. (#62)
- **Misheard words are put right** by Fast in the box, before he reads them,
  and that never gets in the way: on any trouble the words stay as heard, and
  his typing wins. (#61, #71)
- **On a phone, the return key is a new line;** the send button sends. (#56)
  On his Samsung it still sent ("Ik dacht dat we dit eerder gefixt hadden",
  12 December): Samsung phones report their touch screen as able to hover, so
  the test for a phone is now a coarse pointer alone. Built 13 December; not
  yet confirmed on his phone.

## Getting to the chat

- **A box on Today.** "Dat je een invoerveld hebt boven vandaag": under Add
  food, "Or tell the chat what you ate…". What he types there is sent to the
  chat, which opens with its card for that day. The card shows in the chat
  panel, not in the page itself. (13 December) With the camera and gallery
  icons in the box, as in the chat: they open the chat's camera or gallery,
  and the chat opens with what he typed in its box; he taps Send there. (14 December: "Ik mis een
  afbeelding icoontje in het tekstvak") Each time in a new conversation, as
  "New conversation" does; the one before stays under Earlier
  conversations. If the chat is still answering, that conversation goes on
  and his words wait in its box. (15 December: "Nu gaat het verder in de
  huidige conversatie, wat onnodig is.")
- **A camera and a gallery.** In the chat and in the box on Today, a camera
  icon opens the camera at once and a gallery icon the photos already taken.
  With one icon Samsung Internet opened only the gallery ("Ik wil ook de
  optie hebben om de camera te openen", 15 December). The shortcut "Photo of
  my food" opens the camera.
- **The question box is never under the keyboard.** The panel moves up with
  the phone's keyboard and back down when it closes. Before, "Change with the
  chat" opened the chat with the keyboard over the box (14 December): the
  browser only scrolls a box into view when he taps it himself.
- **Shortcuts on the home screen:** "Tell the chat" opens Today with the chat
  ready to type; "Photo of my food" also asks for a photo (a browser may
  want a tap for that). They appear after the app is installed again or
  updated, and only if Samsung Internet shows shortcuts. (13 December)
- **A dot on the chat button when the answer is ready.** "I often minimize
  the chat while I'm waiting for it to generate an answer. So when an answer
  is generated, I would like to see a small notification on the chat button,
  so I know the answer is ready." An answer that comes while the chat is put
  away puts a small orange dot on its button, until he opens the chat. Also
  on another page of the app he moved to meanwhile; when the chat is open on
  that page, the answer shows there (before, it said "Looking it up…" until
  he closed and opened it). (18 December)
  And while it is still answering, a small spinner in the same spot, which
  becomes the dot when the answer is in. (a suggestion he said yes to the
  same evening)
  The answer counts as in when its card's values are in too: "the message
  already 'finished' kind of. So I don't think I get a notification badge when
  the loading for each ingredient is done." The spinner stays while they are
  being estimated, and the dot comes then, also when he looked at the answer
  meanwhile and put the chat away again. (18 December)
- **An unread answer is remembered, and the chat opens in it.** He asked
  something, put the whole app away before the answer came, and later found no
  dot and an empty chat; the answer was only in the history. "I would like my
  app to remember that I have an open message and show it in the bottom left.
  And in the case of an unread message, I would like it to immediately open in
  that chat instead of in an empty chat." So the app keeps in the database
  which conversation has an answer he has not seen (for the day it is kept),
  and an answer in an open chat counts as seen only once the app is on his
  screen. (29 December; `ask.unread_conversation`)

## Context

- **About you** (Settings → Assistant) goes with every question. (#44)
- **It knows the page it's opened on,** so "this day" or "this food" means what
  is on screen. (#45)
- **Follow-ups know what the cards held.** (#59)
- **It can remember a correction.** "Met een bolletje bedoel ik een wit
  pistoletje van 50 g": the chat proposes one line to remember, on a card;
  his tap adds it to About you, where he can read and change it. Nothing is
  remembered without that tap. (13 December)
- **Conversations are kept for a day, no longer:** "Ze hoeven echt maximaal
  een dag bewaard te worden wat mij betreft." (#66)

- **It knows the watch (25 December).** Part of the three-day plan Jesse
  agreed to on 24 December ("the chat can look up sleep, HRV and training").
  Four look-ups, all read-only: `sleep_nights`, `workouts` (with how he said
  each went), `movement_days` (burned next to eaten) and `watch_patterns` (the
  comparisons of the Activities and Sleep pages, from the same code:
  `findings.watch`). The instructions tell it that the watch's calories, sleep
  score and stages are estimates, and to call a difference real only when the
  app found it clear. Only tested with the look-ups' own tests: no bench
  situation yet, and never asked of the real model.

## Speed

- **His message shows the moment he presses Send.** (#18)
- **Fewer rounds.** A log is one search, one card, done: see "One search for
  everything" and "The card is the answer". (13 December)
- **Reopening the chat once took about 10 seconds.** The timing logs
  (Settings → Diagnostics → Timing logs) are there to find out why; no fix
  since, as far as the repo shows. Suggested but not built: a connect timeout
  and keepalives on the database connection, or `min-instances=1` on Cloud Run
  (that costs money). (8 December, #64)

## Asked for in estimate chats outside the app

In two Claude chats where he had dishes estimated to type into the app by
hand (2 and 8 December), he asked for:

- a range with each estimate ("geef aan wat het betrouwbaarheidsinterval is");
- a question only when the answer makes a big difference, such as dressing or
  oil on a salad;
- short answers otherwise, with one sentence of opinion on the dish allowed.

The app's chat shows no ranges and gives no opinion now: something to decide
on when the chat is improved. The second point fits with "always a card in the
first answer" and "don't ask how much": no question about the amount, and a
question about hidden oil or dressing goes with the card, never instead of it.

## Seen in use, not fixed yet

Irritations from real use, newest last. Each has what went wrong (found in the
code) and the wish behind it. Turn each into a test situation before fixing it.

### 12 December: the "Earlier conversations" list is ugly

Titles that wrap to two lines are centred, while one-line titles and the
times sit on the left. Nothing separates the rows, and there is a lot of
empty space.

- **Cause:** each row is a flat Quasar button (the history dialog in
  `pages/ask.py`), and a button centres its text, so only a title that wraps
  ends up centred. Wish: a tidy list in the style of the rest of the app:
  every row left-aligned, the title on one or two lines with "…", the time
  small and muted, rows clearly apart, the open conversation marked.
- **Built (22 December):** "I think how it currently looks is just very ugly."
  He chose from four designs: a page over the chat in its own panel, grouped
  by Today and Yesterday, with New conversation at the bottom.

### 13 December: working through open notes takes too long

When there's no time to log (a broodje kipfilet at a bakery, not in his
library), he jots it down in the day's note, to log it later. "Ik heb iets van
10 notities openstaan nog. En ik zou dus voor elke in de chat moeten gaan
zeggen: hey, ik heb deze dag dit en dat gegeten." Items are easiest one by
one, and "in de huidige setup zou ik ook de beschrijvingen van de items moeten
kopiëren naar de chat of opnieuw te typen. Wat eigenlijk ook gewoon onnodig
werk is."

- **Now:** per note he tells the chat the day and types the items again. The
  notes card on Home (`cards.py`, kind "notes") only reads yesterday's note
  and only offers foods from his library; anything else is "unmatched", so a
  broodje kipfilet is never offered. A chat card holds one day, and a new card
  replaces the last one, so ten notes take ten rounds. A note has no "done";
  he removes it by hand.
- **Wish:** logging from a note is easy: an item straight from the note's
  text, without typing it again; a note's items one by one; all open notes,
  not only yesterday's. He doesn't know the exact form yet.
- **Shapes to weigh (ideas, not decided):** a "Log from this note" button that
  opens the chat with the note and its day filled in, with the likeliest card
  per item (see "Always a card in the first answer"); one list of all notes
  still to do; marking an item or a note as done once it is logged.

### 13 December: variations by chat

He added a Tony Chocolonely bar through the chat, and it became a food of its
own. His library has a product "Chocoladereep" with his other bars (brands,
flavours) as variations, and that's where it belongs. "Ik heb een [Tony
Chocolonely] als los food item, maar ik zou die eigenlijk als variant van
chocoladereep willen hebben. Kun je dit voor mij veranderen?"

- **Now:** a new food from the chat (`propose_food`, or Into my library on a
  card) is always a food of its own: the chat can't say "a variation of". In
  the app, "Add a variation" on a food's page only makes a new food, and
  `db.create_product` only turns a standalone food into a new product's first
  variation. Nothing moves an existing food into an existing product
  (`foods.group_id`), in the app or in the chat.
- **Wish:** through the chat: a new food as a variation of an existing
  product; an existing food made a variation of an existing product, with all
  its data; and two foods made variations of each other (a new product that
  holds both).
- **For building:** linking the existing food to the product keeps its log
  entries with it; a copy as a new variation would leave the old food and its
  entries behind. And as always: through a card he confirms.
- **18 December, again:** he added a protein bar through the chat, and it
  became a food of its own next to his product of protein bars. "I want to be
  able to add this new food item as a variant of protein bar. Maybe if the
  chat recognizes that it is a variant of an already existing product it can
  immediately suggest adding it as a variant instead of a separate product."
- **Built (18 December):**
  - A new food the chat proposes (a line of a card to log, or Check and save)
    carries `variation_of` when it is another kind of one of his products.
    `search_foods` shows his products: `variation_of` on a variation's hit, and
    `his_products` (all of them, foods only) when a query found nothing. The
    card has a switch "As a variation of …", on; saving opens the food form
    as a new variation of that product. The model is told to give it also
    when he doesn't ask. A wrong id is dropped, not sent back.
  - An existing food joins a product on its own page: "Make it a variation
    of…" (`db.join_product`). It keeps its entries, values and photo; with
    another food of its own, a new product holds both. Not through the chat:
    the chat tells him where to do it.
  - **29 December, next to a food of its own:** "Kiwi gold" gave a card "Zespri
    Kiwi sungold", and nothing about his green kiwi. "Maybe it would be nice if
    it suggested me to add it to the library as a variation of the kiwi green
    that I already have." His kiwi may be in no product, and the chat could only
    name a product. Now it can name that food too (`variation_of_food`): same
    switch, with a box for the name of the product that will hold both; his Save
    makes it. Bench: `variant-naast-los`, not run yet.
  - Bench: `variant` (he asks) is no longer a gap; `variant-vanzelf` (he
    doesn't ask) is new. Both right on Fast (18 December, $0.006).

### 13 December: the microphone drops the end, and adding to the box works badly

He spoke a message of three sentences; only the first two reached the box.
Then he used the microphone again to add to that text: "dan lijkt het echt
nergens op. Registreert het überhaupt heel weinig en is het echt compleet
niet nuttig." The first sentences of a fresh message usually come through
well.

- **Built since (17 December):** the words show in the box while he speaks,
  also when he adds to text that is there. So he can see now where it goes
  wrong: ask him what he saw before guessing further.
- **Possible causes** (the microphone script in `pages/ask.py`; not checked
  on his phone, which runs the app in Samsung Internet):
  - The 4 quiet seconds count from the last *result* the browser gives, not
    from his last word. When the browser gives no in-between results while he
    speaks, or a restarted session is slow with its first, a long sentence
    looks like silence: the app stops listening, and words that arrive later
    can be lost (a session that doesn't end within 3 seconds is aborted).
  - A result with half the words of the one before counts as a correction and
    replaces it (`revises`), because Android repeats the whole utterance in
    every result. When the phone gives a next sentence as a result of its own,
    "en een appel" would replace "een banaan". On a computer it did; fixed
    there on 17 December (a computer says which result may still change).
  - Why it hears much worse the second time is not clear from the code.
    Check it on his phone.
- **Wish:** a longer spoken message comes through to the end, and adding to
  what's in the box works as well as the first time.

## Still to check with the real model

These have only been tested with scripted answers:

- the strongest model for one message (22 December): a question with several
  look-ups, how long it takes and what it costs
- the whole package without asking (#68)
- two photos of a real product: the bench has them right on Fast (15
  December), but with drawn photos of one pudding
- one card for something that isn't in the library, never "save it first"
  (#58)
- the card, not a question, when he only sends a link or a product's name
  (18 December: bench `alleen-link`, `alleen-product`; the name was right on
  Fast at once, the link only after the fix for Jumbo's label)
- Open Food Facts and web search on Fast, and weights estimated without asking
  (#59)
- a name for the whole (`together_name`) and `as_one` (#65)
- Dutch names in searches (#20)
- the amounts from a plate photo (weigh a few plates), and labels read on Fast
  (#30)
- the planner's foods for "what should I eat" and "plan tomorrow" (#40)
- the right entry when a day has two of the same food (#43)
- real recipes, typed and as a photo (#46)
- the microphone and the tidying, in Dutch and English, on the phone (#42,
  #60–#62)
- 18 December's: a shop's product that is not in the list (bench
  `niet-in-de-lijst`) and the middle product on a photo (`foto-midden`, a
  drawn shelf). The bench has the situations; it was not run
  when they were built (no key where the work was done).

- the watch's look-ups (25 December): does it pick `watch_patterns` for "do I
  sleep worse after padel?" and `sleep_nights` for "how did I sleep this
  week?", and does it keep to "too early to tell"? No bench situation exists
  for a question that is not a card.

## Ideas not built yet

- **Find a photo online** in Today's Change photo, for a food logged just once
  (that dialog can only upload a photo or remove it). Suggested 12 December.
- **NEVO for plain foods:** real values instead of estimates. Waiting for the
  dataset (see TODO.md).
