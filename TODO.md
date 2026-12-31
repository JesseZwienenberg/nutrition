# To do

Ideas and planned features for the nutrition app. Newest ideas at the bottom.
Finished items move to **Done** at the end.

## To check on your phone

Everything that is built but not yet tried in real use, in one place. Tick an
item when it works; if it doesn't, say so in a chat. A PR that builds something
to be checked on the phone adds its item here, not under its own section.

### The chat: logging, new products, photos

- [ ] Logging by chat with real answers from Claude (only tested with scripted answers).
- [ ] Creating a product by chat with real answers: type a label, check the form, save. Also ask for an estimate once and see that it says so.
- [ ] **A photo of your plate** in the chat, with real meals: how close the amounts are (weigh a few plates to compare), and whether Fast recognises your food well enough or the chat should use Balanced for photos. The values of foods that aren't in the library always come from Balanced (Best when the chat is on Best): check that they look right and what one estimate costs.
- [ ] **Read a label** with real labels, on the Fast model first (Settings → Assistant → Reading a label). Watch for kJ taken as kcal, the per-portion column taken for per 100 g, and sugar or saturated fat mixed up. If Fast gets them wrong, try Balanced.

### Today

- [ ] **Often together around this time** (built 25 December): whether what it offers on Today is what you are about to log, at breakfast, lunch and dinner, on a weekday and at the weekend. Too much or too little? The limits are at the top of `usualmeals.py`.

### Home

- [ ] **Health and stamina bars** (built 26 December): does Stamina match Body Battery in Garmin Connect, and do the rows behind a tap fit the day you had?
- [ ] **The hit on the health bar** (built 28 December): log something that lowers the grade, go back to Home, and see the lost piece drain once.

- [ ] **Buffs and debuffs** under Stamina (built 28 December): do the labels fit the night you had? The limits are in `buffs.py`, `foodsleep.py` and `nightafter.py`. Most comparisons say "too early to tell" until there are more nights.

- [ ] **"Respawning…"** with a fact from your log (built 28 December): come back to the app after a quarter of an hour. Is there time to read it?

### Backups

- [ ] **Automatic backup** (built 25 December): make the bucket once (README.md, Backups), tap Settings → Backup → Back up now, and see the file in the Google Cloud console. Then put one back on your PC once, to know that it works.

### AI cards

- [ ] Weekly advice on the Weekly review, once a week has ended with enough logged days.
- [ ] The evening top-up on Today after 17:00, and its Add buttons.
- [ ] Yesterday's note on Home, the morning after a day with a note: Add and Not now.

### The chat, round two

- [ ] Ask "what should I eat tonight to reach my protein?" and "plan tomorrow"
  with real answers: the foods should be the planner's, and Add should put
  the plan in as planned foods.
- [ ] Search for something that isn't in your foods, tap **Let Claude fill it
  in**, once with and once without a photo: are the values and the portion
  believable, does the emoji show on Today, in Foods and on the quick-log
  page?
- [ ] Ask the chat to change something you logged ("the rice was 200 g"), move
  something to yesterday, take something out: the card should show exactly
  that, and Apply should do it.
- [ ] Give the chat a recipe (typed, and once as a photo): are the ingredients
  matched to the right foods, and the grams believable?
- [ ] **Choose photo** on the Toblerone's page: are the photos there, is
  Claude's pick the nicest, does the crop sit around the bar?
- [ ] The microphone in the chat, in Dutch and in English: does it keep listening
  through short pauses and only stop after 4 quiet seconds (or a tap), do
  the words come into the box while you speak and wait there until you tap
  Send, does "log banaan" come out as "log banaan", and does it hear food
  names right? (Only the
  page's side is tested here; the speech recognition itself needs Chrome.)

### The watch

- [ ] **The night after** on the Alcohol page, once the watch has a few nights: do the nights and glasses per group look right against what you remember, and does it say "too early to tell" while there are few?

- [ ] **How strong did you feel?** after your next workout (not padel, a walk or "other", unless you switch those on in Settings → Garmin): does the question come by itself once the watch has synced, on the page you are on or the next one you open? Tap an answer and see the heart rate and calories appear; try **Skip** on another one, and **Later** (it should stay away for an hour).

- [ ] **The night after** on the Activities page, once there are a few nights after sport and after rest days: do the nights per sport look right, and are the evenings with a drink left out?
- [ ] **Food and sleep** (bottom of Sleep) and **Food and training** (on Activities), once there are a few weeks: do the counts of nights and days look right against what you remember?
- [ ] **A coin-flip experiment** (Experiments → Let the app pick the days): start a short one and see that Home and the page say what today is, and that tomorrow's side is what the page said the day before.
- [ ] **The Sleep page** (Health → Sleep): do the times you fell asleep and woke up match Garmin Connect (also a night that started after midnight), and do the three charts read well on your phone?
- [ ] **The Activities page** (Health → Activities): do the sports, times and heart rates match Garmin Connect, is padel named "Padel", and does the page read well on your phone with your real numbers?

- [ ] **Health** (25 December; the tab where Trends was, which is under More now): do the five numbers match what their own pages say, and is hopping between the pages with the row at the top handy, or do you miss something?

- [ ] **A page per sport** (built 29 December; tap a sport on Activities): for RepCounter, do the number of sets and the biggest set match what you did? A set ends after 5 seconds without reps (`reps.REST_S`).

- [ ] **New record** on Activities (built 28 December): right sessions, and does the gap on a swim match Garmin Connect?

### Weight

- [ ] **Scale jumps** on the Weight page: does the change since your last weigh-in look right, is "the day before against your usual" what you remember of that day, and do the mornings after a salty or a big day come out heavier?

### The quick-log page, offline

- [ ] The app opens on **Log food** (built 30 December). The phone takes this over by itself, which can take a day or so.
- [ ] Log something right after opening and close the app at once: a few minutes later it is on Today on your computer.
- [ ] Leave the app on Today, come back after half an hour: it opens **Log food** within a few seconds instead of waiting on "Respawning…" (built 30 December).
- [ ] Close the app completely and open it hours later: **Log food** within about 2 seconds, not a loading screen (built 30 December; from the second time you open it after the update).
- [ ] Plan something for tomorrow, close the app, and open it the next morning: is it under **Planned** on Log food at once, with its photo, and is it on Today after a tap on it (built 30 December)?
- [ ] Tap a page in the bar while the app is still starting: does it open by itself?
- [ ] Open `/quick/` once online, then again in flight mode, and after the app has been quiet for a while (cold start).
- [ ] Open the app in the morning: does **Log food** get to "Up to date" by itself, without "Your sign-in has expired" staying there (built 31 December)?
- [ ] Change a food in the full app, close the app, and open it again: does Log food have the change at once (built 31 December)?
- [ ] Put Log food next to Today: do the foods you logged and planned look the same (built 31 December)?
- [ ] Log something in flight mode, then open the page again with a connection: it gets its ✓ and appears on Today in the full app, once.

### Meal history

- [ ] Edit a logged food, pick "The product changed", and see that yesterday's numbers stay put.

## 1. AI chat assistant

A chat inside the app that can talk to you and do things for you. It calls a Claude model through the API, with tools that use the app's own functions.

### What it can do
- **Log food by chat.** "I had two slices of bread with cheese": find matching foods, pick portions, log them.
- **Create products.** From typed or photographed label values, fill in a new food. For a food that isn't in the library it can propose an *estimate* (the existing estimate flag).
- **Turn day notes into entries.** Read the note for a day (see `day_notes.py`) and log what it describes, asking about missing details.
- **Advice from your own data.** "What should I eat tonight to reach my protein?" Uses today's totals, goals, the day grade and the library, with the planner for real numbers.
- **Questions about your history.** "How much alcohol last month?", "Which food gives the most protein per euro?"
- **General nutrition questions**, answered with your context.

### How
- Tools: search foods, get totals for a day or range, get goals, list/add/update entries, create food.
- **Writes need a confirm step:** the chat shows what it is about to log or create, with a Confirm button. Reads need none.
- Fetch context on demand through tools instead of pasting everything into the prompt.
- Chat UI: a floating button that opens a panel, usable on a phone.

### Decisions
- API key stored as a secret on Cloud Run; cost per message. Maybe a small model for logging and a bigger one for advice.
- Never invent nutrition values for an unknown product: say it is an estimate, or ask.
- Photos of a plate or a label: nice extra, later.
- Remembering preferences (vegetarian, no pork, ...): needs a small settings table.

### Done so far
- Read-only questions about your data: the **Ask** panel (`chat.py` on top of the look-ups in `assistant.py`).
- A monthly budget the app keeps itself, next to the limit in the Claude Console.
- Logging by chat: the assistant proposes foods, you tap Add or Cancel (`chat_actions.py`).
- Creating products by chat: from a label you type, or as an estimate when you ask for one. The chat shows the values; **Check and save** opens the food form filled in, and only its Save adds the food.
- Your own message shows the moment you press Send. Before, the first question after the app started waited several seconds while the Claude SDK loaded.

### Order
1. ~~Read-only questions about your data.~~ Done.
2. ~~Logging with a confirm step.~~ Done.
3. ~~Creating products.~~ Done, from typed labels in the chat and from a photo of a label in the food form (**Read a label**).
4. ~~Day notes to entries~~ Done (as a card on Home). ~~Photos of a label and of a plate~~ Done (Read a label in the food form; the camera button in the chat).

## 2. Barcode scanning

Done: **Scan barcode** on Foods and in the add sheet. Works on your phone.

Done: a barcode that Open Food Facts doesn't know now says so plainly ("Open Food Facts has no product with barcode …"), and the food form opens so you can fill it in by hand.

Done (20 December): no values at Open Food Facts → Albert Heijn's label for the same barcode → Claude's estimate, marked as one.

Done (24 December): a scan also fills in the portion and the price, from Albert Heijn when it sells that barcode (else only the portion, from Open Food Facts).

## 3. From the review (still open)

See `REVIEW.md` on the `review` branch for the reasoning. Not built yet:

- ~~**An offline quick-log page** (N4, large part): open instantly, queue adds.~~ Done, in two steps:
  1. Done: `/quick/` (long-press the app icon → **Log food**) opens from the phone's copy and shows today and your foods, offline too.
  2. Done: logging from it, with a queue on the phone that is sent when the server answers, each add once.
- ~~Smaller: the Home grid on desktop is still uneven; a "day ends at 04:00" setting.~~ Done.

## 4. AI cards, at most once a day each

Short pieces Claude writes without being asked, each on the page where it belongs. To keep the cost down, each one is made at most once a day.

### Ideas
- **Weekly advice** on the Weekly review page. Made the first time you open it after a week ends, so once a week. Two or three concrete changes for next week, based on that week's gaps, with foods from your library. The numbers come from the planner, not from Claude.
- **Pattern of the day**, a card on Home: one interesting thing about your eating. Claude gets the app's finished analyses (when you eat, kinds of day, what moves your grade, weekday averages), picks the most surprising one and says it plainly. It sees its notes from the last few weeks, so it doesn't repeat itself.
- **Evening top-up**, the first time you open Today after about 17:00: what is still missing today, and one or two dinners from your library that fill the gap. Nothing is saved unless you tap Add (the same confirm step as chat logging).
- ~~**Experiment verdict** when an experiment ends: a plain-language read of the result, including when a difference is too small to mean anything. Once per experiment.~~ Done: "What it did" under a finished experiment.
- **Yesterday's note into entries.** The morning after, a card proposes entries from yesterday's note, with Add and Cancel. This is step 4 of the chat plan above; build it once, in this form.

### Done so far
- The groundwork: the `ai_cards` table, the once-a-day claim, the budget, a switch per card in Settings (`cards.py`).
- **Pattern of the day** on Home.
- **Weekly advice** on the Weekly review, and the **evening top-up** on Today (from 17:00, with Add buttons). Both use the fast model, not the balanced one planned below: the planner picks the foods, Claude only words them.
- **Yesterday's note into entries** on Home, with Add and Not now (step 4 of the chat plan).

### How
- Made the first time you open the page that day, not on a schedule. Days you don't open the app cost nothing.
- Saved in a new table, one row per card per day (a migration that only adds the table). The app checks that table before calling Claude, so a reload, a second tab or a restart never calls twice.
- One call per card, no tool loop, a small fixed input: the cost is predictable. It counts toward the monthly budget, and each card gets an on/off switch in Settings.
- All numbers come from the app's own calculations. Claude only picks and phrases them, and anything rough is labelled as an estimate.

### Cost (estimate)
Assuming about 6,000 tokens in and 400 out per call, at the prices in `chat.PRICES`: about $0.001 per card on the fast model, so about $0.03 a month for a daily card. Weekly advice on the balanced model: about $0.07 a month. All five together: roughly $0.15–0.20 a month.

## 5. AI, round two

From the brainstorm of 7 December 2026, in this order; each step is its own PR.

1. ~~**Chat look-ups**: the planner, prices, what moves the grade, meal times,
   kinds of day, notes, experiments, energy use.~~ Done. Plan by chat came
   with it: `plan_day`, then `propose_log` with planned foods.
2. **New foods without the hassle.** Not knowing the values and finding a
   photo are what make Jesse skip logging, for every kind of food:
   supermarket products, restaurant and takeaway, homemade dishes, plain
   foods.
   - ~~From the add sheet, when a search finds nothing: Claude fills it in
     (with a photo if you like), Open Food Facts, or a label. No photo
     needed: an emoji on the tile.~~ Done.
   - **Plain foods from NEVO** (the Dutch food composition table, RIVM):
     real values instead of estimates. Waiting for Jesse to request the
     dataset (free, but he has to agree to RIVM's terms himself).
   - ~~Homemade dishes as a meal from library foods: step 7.~~ Done.
3. ~~**Voice in the chat**: a mic button with an NL/EN switch that sends when
   you stop talking (Chrome's own speech recognition).~~ Done.
4. ~~**Edits by chat**: change, move or remove an entry, or mark a planned
   one as eaten, with a confirm tap.~~ Done.
5. ~~**About me**: a short text in Settings that goes with every question.~~
   Done (Settings → Assistant → About you).
6. ~~**Ask about this**: the chat knows the page and range you are on.~~ Done:
   the day, the food, the week, the range on Trends; an empty chat offers a
   question about the page.
7. ~~**Recipe → meal**~~ Done, in the chat: a recipe (typed or a photo)
   becomes a meal of library foods, checked and saved in the meal builder.
8. ~~**Library check, experiment ideas**~~ Done, both without Claude: plain
   arithmetic is exact and free. The card on the Weight page was left out:
   that page already says what your calorie goal means against the energy
   estimate, and the chat can now answer it (`energy_use`).

## 6. Garmin, sleep and the monthly review

From the brainstorm of 19 December 2026. Jesse has a Garmin Venu 4 and will
record padel, running, swimming, CrossFit, HYROX, fitness and walking (not the
short bike rides to the supermarket). Each step is its own PR.

1. **Month in review.** Built (20 December): the page `/month` (under More and
   on Home), one review per ended month by the Best model, filed under the
   month so each is paid for once (about $0.28, an estimate). The latest
   month is written when the page is first opened, an earlier one at a tap.
   The app does the sums (`monthly.facts`): for the month and the month
   before each nutrient's mean, spread and days per goal band, with the
   difference and its 95% interval; the grade; weekdays against the weekend;
   kinds of day; when he eats; top foods and what came and went; what moves
   the grade; alcohol; the weight trend and energy estimate; experiments and
   their verdicts; how complete the log is; day notes; About you and the
   goals; and last month's review. A number in the review that is not one of
   the facts is named under it (shown with a warning, not held back: a held
   review would cost another 28 cents to try again). Tried by hand on August
   to December from a backup on 19 December. **Not yet seen:** a review
   written by the real model in the app; the first is November's, at the
   first visit. The watch's numbers come in step 5.
2. **The Weight page's interval.** Done (20 December): the interval now
   allows for water swings that last for days (`body.slope_interval`). In
   simulations it holds the true weight change 94–100% of the time for
   swings that fade within a few days and about 90% for very slow ones; the
   old one held it 43–96%. The estimate itself is unchanged. Still open: the
   logged intake is taken as exact (days not logged, food not logged).
3. **Garmin sync.** Built (20 December): the key as a Cloud Run secret, a
   sync in the background when the app is opened (at most once an hour) and
   "Sync now", the daily summary, workouts, sleep, overnight HRV and resting
   heart rate in their own tables with each record's raw JSON, workouts on
   Today, the Garmin card in Settings, and warnings on Home (the key's last
   day, which Jesse enters himself because Garmin's API does not give it; a
   refused key; no sync for a day). Checked against real answers from his
   Venu 4. **Still open:** the Mixed Session (how he records HYROX). The app
   keeps a session with parts as one workout, but whether the Venu's Mixed
   Session comes from the API that way is to be checked with his first real
   one (on hold, his call).
4. **The last seven days.** Built (20 December) as the **Body** page (`/body`,
   under More and on Home): sleep, HRV, resting heart rate, training, steps
   and calories burned next to what he ate (calories, carbs, protein, alcohol,
   last bite), each against his own normal of the 30 days before; rolling
   (nights up to this morning, days up to yesterday). The normal shows after
   14 days with a number. Also on the page: training per sport, burned and
   eaten per day, the workouts of two weeks and the last seven nights. One
   page for now; sleep or training get their own when there is more to show.
5. ~~**The watch in the monthly review**: sleep, HRV, resting heart rate,
   training per sport and steps join the facts.~~ Done (25 December). **Not
   yet seen:** a review by the real model with the watch in it; the first is
   December's, written at the first visit in January.
6. **Analyses, later, each its own PR:**
   - ~~Blood alcohol in promille through a night, from the drinks' own times,
     the food around them and his body.~~ Done (20 December): "In your blood"
     on the Alcohol page (`nutrition/bloodalcohol.py`); height, date of birth
     and sex are his to fill in under Settings. Still open: it has no
     measured number of his own to check against, so the band is as honest
     as it gets; a breath or blood reading he types in one evening would pin
     his own elimination rate.
   - ~~Alcohol curve: overnight HRV and resting heart rate per glass, from his
     own nights.~~ Done (20 December): "The night after" on the Alcohol page,
     over every night the watch has. It says "too early to tell" until there
     are 3 nights after a drink and 3 after none.
   - ~~Caffeine as a nutrient (a migration), then the hour after which coffee
     costs him sleep.~~ Dropped (24 December): Jesse doesn't drink coffee.
   - ~~Late dinners: the last bite and the size of dinner against the night's
     heart rate.~~ Done (24 December): "A late last bite" on the Sleep page.
   - ~~Eating back workouts: what share of a hard day's burn shows up in the
     next day's food.~~ Done (24 December): "Eating back" on Activities.
   - ~~Moving less after hard days: steps and everyday movement the day after.~~
     Done (24 December): "A rest day after training" on Activities.
   - ~~Short nights against the next day's food.~~ Done (24 December): "The
     day after a short night" on the Sleep page.
   - Fuel before a session: carbs and hours since the last meal before each
     workout, against how it went. Done (24 December) against how he said he
     felt: "Fuel before a session" on Activities. Still open: against running
     pace at the same heart rate and HYROX time (padel results are out: his
     call, 21 December).
   - Running fitness: pace at a fixed heart rate on easy runs, against weight
     and protein.
   - ~~Experiments with the watch's outcomes (HRV, resting heart rate, sleep),
     and coin-flip days: the app picks which days get the change, so training
     blocks and seasons don't get mixed in.~~ Done (25 December). Still open:
     running fitness as an outcome.
   - Per-sport calorie correction: does the watch overestimate padel more
     than running?
   - ~~Scale jumps explained: salt, carbs and training load, water against fat.~~
     Done (25 December): "Scale jumps" on the Weight page. Training is a
     training day against a rest day, not yet Garmin's training load.

   With one person most patterns are noise. Big effects (alcohol on HRV)
   should show within weeks; eating back and the per-sport correction take
   months. The views show intervals and say "too early to tell".

## Done

- **Home on desktop:** the cards sit in balanced columns at their own height, so none is stretched half empty; Goals shows every goal that is on (not calories: the Today ring has them). Phones look as before.
- **When your day ends:** a setting (Settings), default midnight. With 04:00, a snack at 00:30 counts for the day before.
- **Experiment verdict:** Claude's "What it did" under a finished experiment, once per experiment.
- **Crop food photos:** tap a food's photo on its page to crop it. Works for URL, uploaded and camera photos.
- **Pie charts on a phone:** the legend is a list under the chart, percentages are whole numbers, and the chart is larger. Checked on your phone.
- **Patterns page:** long food names are cut with an ellipsis and the page no longer scrolls sideways.
- **App logo:** an icon and the name side by side. The same icon is the home-screen icon.
- **Goals relative to energy** (review I3): a goal per 1,000 kcal or as a share of the day's calories, used by the grade and every view of a single day.
- **Meal history** (review F5): when you change a food or meal that is already logged on earlier days, the app asks: fix a mistake (every day changes) or it changed (from today on, earlier days keep their values). Meals also follow a changed ingredient straight away now, instead of waiting for "recompute".
- **No scroll snapping:** the Insights page no longer settles on a chart by itself while you scroll. It was only softened before; now it is gone, and a test keeps it out of every page.
