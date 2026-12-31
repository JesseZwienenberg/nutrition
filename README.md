# Healthbar

*Shown as **Healthbar** since 20 December 2026 (it is growing beyond food); the code,
the repository and the server are still called `nutrition`.*

A playful, local nutrition tracker built with [NiceGUI](https://nicegui.io):
build a food library with photos, log what you eat in a couple of taps, and see
your macros against fully customizable goals. By default everything runs on your
own machine and stores its data in a local `data/` folder; it can also use an
online Postgres database (see [Using an online database](#using-an-online-database)).

---

## Setup (Windows, PyCharm-friendly)

From the project root, in a terminal:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
```

In PyCharm, set the interpreter to `.venv` and you're done. (`[dev]` adds pytest;
leave it out if you only want to run the app.) After pulling a new version, run
`pip install -e .[dev]` again: it picks up new dependencies.

## Running

```bat
python -m nutrition.main
```

Then open http://localhost:8080. Or double-click **`run.bat`**, which also opens
the browser.

| Environment variable | Purpose |
|---|---|
| `NUTRITION_PORT` | Port of the web server. Default `8080`. |
| `NUTRITION_DATA` | Folder for local data. Default `data/` in the project root. |
| `DATABASE_URL` | SQLAlchemy URL. Default: SQLite at `data/nutrition.db`. A Neon `postgres://…` URL works as is. |
| `NUTRITION_PHOTOS` | Where new food photos go: `local` (the data folder, default) or `database`. |

None of these need to be set for normal local use.

## Tests

```bat
pytest -n auto
```

About 1,700 tests: the data layer (food library, logging, meals, goals, trends
queries), the database migrations, photo storage, the store importers, the
cloud migration script, and a smoke test that opens every page (NiceGUI's
`user` fixture, no browser needed). They never touch your `data/` folder and
never use the internet. `-n auto` spreads them over your processor's cores;
plain `pytest` runs them one after another (handy with a debugger).

To run everything on Postgres as well, point `TEST_POSTGRES_URL` at an **empty
scratch database** (it is wiped before every test; with `-n auto` each core
gets a database of its own next to it, `nutrition_test_gw0` and so on):

```bat
set TEST_POSTGRES_URL=postgresql://user:password@localhost:5432/nutrition_test
pytest -n auto
```

`set TEST_BACKEND=postgres` runs only the tests that open a database, on
Postgres alone; GitHub runs that next to the SQLite half.

---

## The app

On a computer you move around with the round icons at the top right (each has
a tooltip) and the logo at the top left, which goes Home. On a phone there is a
bar at the bottom instead: **Today, Foods, Patterns, Health** and **More** for
everything else (Trends is there too).

- **Home** — where the app opens. On a phone a round **+** at the bottom right
  adds a food to today, and then Today opens at the new line, with an Undo.
  At the top two bars: **Health** is today's **day grade** out of 100 ("so far"
  until 20:00, like on Today) and **Stamina** is your watch's **Body Battery**
  as of its last sync (no bar without one). Tap a bar to see what is behind it: which
  nutrients cost points, or what sleep, each activity and the rest of the day
  did, and the last seven days of either. When Health went down since you last
  looked, the piece you lost stays pale for two seconds and then slowly drains. Under Stamina, small labels say
  what of last night is still with you: **Short night** (under 6 h 30), **Good
  night** (a sleep score of 80 or more), **Late last bite** (within 2 hours of
  sleep), **Late training** (within 4 hours) or **Drinks**. Tap one to see what it
  usually does to your stamina and sleep, from your own days; it gets an arrow up or
  down only when your own days clearly show one. Below them live, clickable panels:
  the **calorie ring** opens today's log (beside it the calories left; under it
  protein, carbs and fat),
  the **trends card** opens Trends and **This week vs last week** compares calories, protein, sugar and fiber (both right under Today), the **food-photo mosaic** opens your
  library, and so on. Around them: a row to the **weekly review** with last week's grade and how it compares with the week before, a row per running experiment (day 9 of 14), and a
  reminder when a day still has a note to enter. It lists the newest four;
  tap its heading or **Show … more** to see every day with a note.
- **Today** — what you ate, as a list (time, photo, name, amount and kcal on a
  line) or as photo cards: the **List / Cards** switch above them chooses, and
  your choice is kept. Both do the same on a tap. On a phone, the seven days
  up to today sit under the date, each with a dot in the colour of its grade
  (none for a day without a log or one marked not fully logged); tap one to
  open that day. Under them a summary: calories eaten against your goal with
  the calories left (or over), the grade, protein, carbs and fat each with their
  grams against their goal and a bar that fills up towards it (a goal set as a %
  of calories counts at your calorie goal there), and until 20:00 what is **still to come** (how much protein, fiber, …
  is missing up to its healthy range); tap it for the totals. **Add food** (or the round **+**
  on a phone) opens a sheet with the foods you logged most recently, each with
  the amount you used last time; type to search your whole library, or pick
  **Again from yesterday** to tick several of yesterday's foods at once. Tap a
  logged item to see its nutrients, change the grams, move, copy or remove it;
  for a meal, **Customize ingredients** sets each ingredient in grams or in
  its own portions ("3 × 35 g"), whichever is easier. After a move or copy, tap the
  green message to open that day. After removing, **Undo** stays on screen for a few seconds. What you log
  on the day itself gets the time you logged it; tap an entry to correct or
  clear its **Eaten at** time (a clock folds out under it, and **Save** keeps what
  it shows). What you log on, copy to or move to another day
  has no time. The **day grade** is for what you have logged
  so far, as if you ate nothing more that day, so it starts low and climbs as
  you eat. Until 20:00 a grade that is only low because food is still to come
  is grey with "so far" instead of red, and the card names what is still to
  come; what is already too much is listed with the points it costs. From
  20:00, and on past days, the card shows where all the points went. With
  planned foods it also shows the grade they would bring, and with nothing
  logged yet the grade is that of the planned foods. Tap **Today's totals**
  or **With planned foods** for that grade and every nutrient against its
  thresholds. That page lists every nutrient that costs points, with a bar;
  until 20:00 what is short is grey and says "still to come". Each nutrient
  says where you are in a word beside its name (Too low, Low, In range, High,
  Too high; "Still to come" until 20:00 for what is short) and its number takes
  that colour when it is out of range. Of its five bands in a row (unhealthy
  low, low, healthy with a notch at your ideal, high, unhealthy high; hover or
  tap one for its range) only the one you are in lights up, with a dot where
  you are; the healthy range stays a dim green. **Preview adding a food** there shows what a food would do to
  the grade and to each nutrient: a line from today's dot to a second one.
  The grade card at the top then shows each nutrient's points before → after,
  and for a product with variations you pick which one (the same number of
  portions when you switch). **Open in Plan a day** at the top takes the foods
  that page counts to Plan a day (with the planned ones when you came through
  **With planned foods**). A day can be marked **not fully logged**: it
  stays in the diary but is left out of averages, records and correlations.
  Such a day says so at the top of the page, with **Mark as complete** right
  there for when you have added what was missing. A **note** for the day holds
  what you ate but haven't logged yet; tap it to change it, and **Delete note**
  in the box removes it (with **Undo** for a few seconds). On a phone the note
  moves to the top of the screen when you tap into it, clear of the keyboard.
  Under the date you can give the day a **kind** (Training, Rest, Party; the
  list is yours in Settings). It is only a label: Patterns compares your
  kinds of day. With a watch, Training and Rest come by themselves: Training
  with an activity that counts, Rest when the day is over without one. A label
  you tap wins (Party on a day you trained is Party); tap it off to go back to
  the watch's. Settings → Your days → Kinds of day says which activities count: "other" and
  walking don't, unless you switch them on. On any other day (the arrows beside the date, the calendar,
  or a day opened from Trends or the Diary), **Go to today** next to "4 days
  ago" brings you back to today.
- **Often together around this time**, on Today: foods you logged together on at
  least three days in the last four weeks, around the time it is now, with one
  **Add** for all of them (and an Undo). Amounts are those of the last time. At
  most two meals are offered; weekdays count more on a weekday, weekends at the
  weekend. It goes away once you logged two foods around now, and the cross
  hides it for three hours. Only foods logged with a time count.
- **Foods** — your library as a photo grid, with a search field (tapping it
  brings it to the top of the screen, so what it finds shows above the phone's
  keyboard). Add a food
  with its own picture and per-100 g values, or import from a supermarket.
  **Scan barcode** (here, on a phone as the button beside **Add product**,
  and at the bottom of the add sheet on Today) reads
  a product's barcode with your phone's camera and fills in what Open Food
  Facts knows about it. When Open Food Facts has no values for it (often so for
  beer), it takes them from **Albert Heijn's** label for the same barcode; when
  AH has none either, **Claude estimates** them and the form opens with "This
  is just an estimate" ticked. A note says where the values came from.
  For a product Albert Heijn sells, the **portion** and the **usual price** (not
  an offer) come from Albert Heijn; for others the portion comes from Open Food
  Facts when it has one, and you fill in the price yourself. A
  product you scanned before is found in your library at once. The camera needs the online version (https) and Chrome on Android;
  anywhere else you can type the number under the barcode.
  **Salt and sodium** are one value (1 g salt is 400 mg sodium): change one and
  the other follows, also for what you import. Foods where the two were saved
  as something else are listed under **Salt and sodium differ**: tap the value
  that is right, or **Salt is right for all**. The list goes away when it is empty.
  Tap a food for its own page; **Log today** there asks how much (what you
  had last time, else one portion; − and + a portion, ×⅓ to ×3
  multiply it) and adds it to today. Under
  **Variations** on that page, **Add a variation** makes a food one of
  several of a product (brands, flavours, sizes), and **Make it a variation
  of…** puts a food that is on its own into a product you already have, or
  makes one new product of it and another food. Its name, values, photo and
  everything you logged of it stay as they were. Searching finds a variation
  by its own name too, here, in the add sheet and in every food picker:
  "snickers" shows *Candy bar - Snickers* as a tile of its own, and tapping it
  in the add sheet goes straight to the amount. Typing the product's name
  ("candy bar") still shows the product once, and you pick the kind after.
- **Worth a look** (on Foods, folded away, only when there is something):
  foods whose values don't add up. The calories don't go with the protein,
  carbs, fat and fibre (often kJ typed as kcal, or a per-portion number), or
  there is more sugar than carbs, more saturated fat than fat, more than
  100 g of nutrients in 100 g, or the same name and brand twice. Plain
  arithmetic, no Claude. Tap one to open it.
- **Trends** — your history, interactive. It opens on all of history; pick a
  shorter range (7 / 30 / 90 days, a year) or drag the explorer's slider, and every section follows:
  - **Headlines** — what changed, best and toughest days, streaks.
  - **Explorer** — any nutrient, the day grade or cost per day against your
    goal bands, with a 7-day average; compare up to 4 nutrients as % of ideal.
  - **Calendar** — every day as a square, coloured by grade or by one
    nutrient's goal band.
  - **What moves your grade** — per food, what your average grade would have
    been with half as much of it, and your average grade on days with and
    without it.
  - **What moves together** — a scatter of any two measures with the strength
    of the link and its uncertainty, and a radar of your nutrient shape vs the
    period before.
  - **Composition** — where your calories come from, what it costs (per day,
    per 1,000 kcal, per 100 g protein), and a food → meal → nutrient flow.
  - **Top-foods race** — an animated replay of which foods brought in the
    most of a nutrient, week by week.

  Click any day or food in a chart to open it.
- **Patterns** — your habits zoomed out: most eaten (by times, grams or
  portions), averages against your thresholds, what comes from where. **When you eat** shows calories by
  hour of the day, your first and last bite and your eating window, once five
  days have times.
- **Leaderboards** — opens on **What you ate**: the foods that supplied the
  most of a nutrient in the last 7, 30 or 90 days, and how each moved against
  the period before. **By nutrient** and **Nutrient mix** rank your library.
- **Ask** — the round speech-bubble button on every page (bottom left on a
  phone) opens a chat about your own data on top of the page you are on:
  "Why was last Friday graded so low?", "On which weekdays do I eat the most
  sugar?". Put it away with the arrow to look something up yourself and open
  it again: the conversation stays while you move between pages, until you
  close the tab or start a new one. Each conversation is also kept for 24
  hours (without its photos): the clock button at the top of the chat lists
  them, and a tap opens one again to read back or carry on. After 24 hours
  without a new message it is deleted. An answer you have not seen yet puts a dot on
  the button, also when you closed the app meanwhile, and the chat then opens in
  that conversation. Answers come from Claude, which gets a
  handful of read-only look-ups into your log and cannot change anything.
  You can also tell it what you ate ("log 300 g kwark and a banana"): it
  looks the foods up in your library and shows a list with **Add** and
  **Cancel**. Nothing is saved until you tap Add. The chat then makes way for
  that day's page, which scrolls to what was added, lit up for a moment, with
  an **Undo**. A simple one, like "nog een banaan", it does without Claude: at
  once and for free (see below). The same goes for what is
  already logged: "the rice was 200 g, not 300", "move the yoghurt to
  yesterday", "take the cake out", "I ate the planned kwark" show each
  change with **Apply** and **Cancel**, and nothing changes until you tap
  Apply; the day then opens at the lines that changed. A new amount for an
  entry with its own ingredient amounts keeps them in proportion.
  Under each answer you see what it looked up and what it cost. Needs an API
  key, see below.
- **Experiments** — name a change ("no cookies on weekdays"), pick how many
  days. The page compares those days with the same number of days before:
  the grade, every nutrient with a goal, and optionally one food, each with
  the difference and its 95% interval. With a watch it adds the night after
  each of those days: sleep, sleep score, overnight HRV and resting heart
  rate, before against during (not coloured: the app has no healthy range for
  them). A running experiment shows on Home.
  **Let the app pick the days (coin flip)** in the form makes it another kind
  of experiment: each day is a day with the change or a day as usual, half of
  each in pairs, picked by a coin when you start and fixed from then on. The
  page shows every day as a square, says what today and tomorrow are (Home
  says today's too), and compares the days with the change with the days as
  usual *inside* the experiment. A training block, a holiday or the season is
  then on both sides and can't pass for the effect. It suits a change you can
  switch on and off per day ("no food after 21:00"), not one that needs weeks
  to show.
  **Ideas from your data** at the top of the form: the foods whose half
  portion would have raised your mean daily grade most over the last eight
  weeks, all else the same (as in Trends' "What moves your grade"). **Use**
  fills in the form; you start it yourself.
  Once it has ended, Claude writes a short verdict under it ("What it did"):
  whether the change did what it was about, the clearest differences, and
  which ones are too small to tell from day-to-day noise. It uses only the
  page's numbers, is written once per experiment (again if you run it
  longer), and can be switched off in Settings.
- **When your day ends** (Settings → Your days) — if you eat or log after midnight, set
  it to, say, 04:00: a snack at 00:30 then counts for the day before, Today
  stays on that day until 04:00, and the when-you-eat analysis puts it at the
  end of that day. Midnight is the default.
- **Weekly review** — the last full week against the week before: the average
  grade, a tile per day, what went well, what to watch, and your two biggest
  levers.
- **Weight** — type your weight; see the trend and, after six weigh-ins across
  two weeks, an estimate of how much energy you use per day (your logged
  intake minus what your weight says you stored or lost), with its uncertainty. The interval allows for water
  swings that stay on the scale for days, so it is wider than a plain
  straight-line fit would give.
  **Scale jumps** on that page explains why the scale says something else than
  yesterday. For the last weigh-in: the change since the one before, how much
  of it your food and your estimated energy use can account for as body mass
  (a few tens of grams, as a rule; an estimate, with its range), and so how
  much is water and what is still in your gut; and the day before set against
  your usual of the last eight weeks: salt, carbs, calories and fiber as
  higher, lower or as usual, plus alcohol and training. Under it, over all
  your weigh-ins: how far the scale was from your trend line on mornings after
  your top third of days for salt, carbs, calories and fiber against your
  bottom third, after a drink against none, and (with a watch) after a
  training day against a rest day, each with its 95% interval. Salt, carbs and
  calories go together on a big day, so their differences overlap. It reads a
  weigh-in as a morning one, before eating, and uses only fully logged days.
- **Month in review** — once a month has ended, Claude's strongest model looks at
  it against the month before: what got better, what got worse, what to try, and
  how last month's suggestions went. With a watch it also looks at that month's
  sleep, overnight HRV, resting heart rate, steps and training per sport (with
  how you said you felt), next to what you ate; for a month the watch covers
  only partly it says so and draws no conclusion. The app does all the sums first and Claude
  only gets finished numbers; a number in the review that is not one of them is
  named under it. The latest month is written when you open the page (about
  $0.28, an estimate, once per month); an earlier month only when you tap
  **Write it**. Switch it off under Settings → Claude's cards.
- **Health** — the way in to **Sleep, Activities, Body, Weight** and **Alcohol**,
  each with its number of the moment: last night, the workouts of the last
  seven days, resting heart rate, the trend of your weight, and glasses. Tap one
  to open its page. A row at the top of each of the five goes to the others. The
  same five are on Home, each straight to its page.
- **Body** — what your Garmin watch recorded next to what you ate. The last
  seven days (sleep, HRV, resting heart rate, training, steps, calories burned,
  and calories, carbs, protein, alcohol and the last bite) each against your own
  normal: the 30 days before. The normal shows once there are 14 days. Below it:
  training per sport, burned and eaten per day, your workouts and your nights.
  The watch's calories are its own estimate; the page shows them and draws no
  conclusion.
- **Sleep** — every night your watch recorded. At the top the average sleep,
  Garmin's sleep score and when you usually fall asleep and wake up, with how
  regular those times are (after five nights). **Each night** is a bar of its
  hours by stage (deep, light, REM, awake) with the average of each under it;
  **When you slept** draws every night from falling asleep to waking up on the
  clock; **Over time** shows the sleep score, overnight HRV or resting heart
  rate per night with a 7-night average; and **Nights** lists them. Pick 7, 30
  or 90 nights or everything. The stages and the score are the watch's own
  estimates; the page shows them and draws no conclusion.
  **Food and sleep** (over every night) sets two things side by side. *A late
  last bite*: the nights after eating within two hours of falling asleep
  against the nights after an earlier last bite, on sleep, sleep score, heart
  rate in the night, HRV and resting heart rate. *The day after a short night*:
  what you ate (calories, carbs, sugar, fat) after a night under 6 h 30 against
  the days after a longer one. Each says "too early to tell" until there are
  three on each side, and "no clear difference" when the 95% interval includes
  none; a change per hour or per 100 kcal is added only when it is a clear one.
  Only food logged with a time on a fully logged day counts, and nights after
  an evening with a drink are left out.
- **Activities** — every sport your watch recorded. Per sport: how many
  times a week on average (with the total next to it), the average duration, heart rate and calories, when you last did it, and how you
  said you felt (the one tap after a workout); for swims also your fastest
  100 m and SWOLF, for runs the distance and pace. **Side by side** sets the
  sports next to each other on one number you pick: times a week, duration, heart
  rate, calories, calories a minute (without the resting burn the watch counts
  inside a workout, so sports compare fairly) or training load. **Sessions
  that stand out**: where you felt strongest, the hardest by training load,
  the longest, the highest heart rate and the most time in zones 4 and 5.
  In the list of every session, a small **New record** tag marks the longest and the
  hardest of a sport and a swim's fastest 100 m, once there are three earlier sessions
  to beat (after a week it says Record; it goes when it is beaten). A swim also shows
  the gap between its fastest 100 m and your best before it, like "−0:03".
  **The night after** sets your sleep, Garmin's sleep score, overnight HRV and
  resting heart rate after a day with a sport (pick one; padel too) against
  the nights after a rest day, and the nights after training that ended less
  than four hours before you fell asleep against earlier training. It says
  "too early to tell" until there are three nights on each side, and calls a
  difference one only when its 95% interval leaves no difference out. Nights
  after an evening with a drink are left out, and so are days before "Count
  activities from". A link in your own nights, not proof.
  **Food and training** asks three things of your own days. *Eating back*:
  what you ate on training days against rest days (that day and the day
  after), and how many calories you ate per 100 kcal the watch counted as
  active. *A rest day after training*: your steps and active calories on a
  rest day after a training day against a rest day after another rest day
  (only rest days, because a session brings its own steps). *Fuel before a
  session*: how you said you felt when your last bite was within three hours
  before the start against a longer gap. Food counts on fully logged days, a
  bite only with a time, and never today.
  **A page per sport** opens when you tap a sport's card: how a number moves
  from session to session (pick which; it is only called a rise or fall once six
  sessions over two weeks make it clear), the totals per week, every number as a
  tile with your average in green and the highest and lowest under it, the time per heart
  rate zone, and every session, with all its numbers behind a tap. Runs, swims
  and rides have their own: distance, pace or speed, metres a heartbeat, SWOLF,
  strokes. **RepCounter** has a page of its own there too, but does not count as a workout
  (not in how many you did or how long you trained, on any page; its card is
  under "Not counted as a workout"):
  reps, pace, your best minute, sets (reps without a break of 5 seconds), the
  longest and biggest set, how much of the session you were moving, and how your
  pace holds up from start to end. A session whose file holds no reps still
  counts there for time, heart rate and calories.
  **Every session** lists them all, with a cross to take one out. Pick 30
  days, 90 days, a year or everything at the top. Each sport counts from
  its own first session, so a sport you started last month is not averaged over
  the months before it; the card says since when. "Sessions a week" for all
  sports together counts from your first recorded workout. "A week" is only said
  once there are 7 days to go by (until 28 days the page adds that it can still
  change a lot). An average of one session says so. It shows and does not judge.
- **Alcohol** — kept out of the way of everything else: grams and glasses
  over time, drinking days, alcohol-free streaks, by weekday, and which
  drinks it came from. **The night after** compares your watch's night with
  the glasses of the evening before. **In your blood** estimates how much
  alcohol was still in your blood through a night, in promille (a gram per
  litre of blood, the way Dutch law measures it), from the drinks you logged
  *with a time*, what you ate around them and your own body: your weight
  from your weigh-ins, and your height, date of birth and sex from Settings.
  "Back to nothing" is the moment less is left than the page can show
  (0.005 permil, which it writes as 0.00): the last of it leaves slowly and
  never quite reaches zero.
  A night is a night, not a calendar day: it runs from its first drink to
  wherever it ends, past midnight if that is where it goes, and a session
  on another day never shares the chart with it.
  Step back through your nights with the arrows; the curve shows the peak,
  where you are now if it is tonight, and when it is back to nothing, with a
  band for how much a faster or slower liver would change it. Drinks logged
  without a time cannot be placed on a curve and are named under it rather
  than given a time they never had. **How this is worked out** spells out
  every number it used. It is a model, not a breathalyser: it is for looking
  back at a night, and the band is wide for a reason.
- **Diary** — everything you ate, a card per day with its grade, newest first
  (until 20:00 today's grade has the same calm look as on Today); a day marked
  not fully logged says so with its date. **Go to a date** jumps back. The
  **Cards / Days** switch chooses between a photo tile per food and one row
  per day (date, grade, calories and a strip of small photos; tap to open the
  day); your choice is kept.
- **Goals** — switch a goal on for *any* nutrient and set its five thresholds
  (too low, low, ideal, high, too high) in one row; the bar above them shows
  the range you set.
  Track everything; set goals only for what matters. A goal can be set per day
  (grams), per 1,000 kcal, or as a share of the day's calories (for nutrients
  that carry calories themselves). The last two grow and shrink with how much
  you ate that day, so a 4,500 kcal training day isn't over every limit by size
  alone. The day grade, Today, Insights, Plan a day, Trends' day colours, the
  weekly review and experiments all use each day's own calories; a place
  without one particular day (the Goals page itself, the shaded bands on a
  Trends chart) shows the grams at your calorie goal. Switching a goal's unit
  converts its numbers, so it means the same on a day at your calorie goal.
- **Settings** — a list of topics, each opening a page of its own: Garmin,
  Your days, Your body, Assistant, Claude's cards, Appearance, Backup and
  Diagnostics. The list itself says when the watch last synced and when the
  last backup was made, and whether the last try failed.
  **Appearance**: light, dark, or follow your device.
  **Your days → Day grade**: the classic formula or the new one (a miss far past the
  unhealthy edge counts less and less). Both are saved with your data, so they
  are the same on every device, and you can switch back at any time.
  **Your body**: your height, date of birth and sex. Only the blood-alcohol
  estimate on the Alcohol page uses them — it works out how much water your
  body holds, which takes your weight (it has that from your weigh-ins),
  height, age and sex.

### On your phone

Open the online version in Chrome, then menu → **Add to home screen** (or
**Install app**). It then opens in its own window with its own icon. When you
switch to another app and come back within two minutes, the page carries on
where it was (`NUTRITION_RECONNECT_SECONDS`, default 120). If the connection
is gone, the page turns grey behind a "Not connected" card until it is back,
so you never tap on a page that isn't listening. After a longer absence the
online version loads the page again by itself as soon as you return, so there
is no need to close the app and open it again. If the server has gone to sleep
in the meantime, your phone opens **Log food** (below) instead, so you can log
while it starts; back goes to the page you were on.

The back gesture goes to the page you were on before. The app opens
on **Log food** (below), and back there closes it. Any other page it opened on (Weight, from
its shortcut) has none before it, so there back goes to Home. Right after opening, before you've
touched the screen, this needs the app installed through **Chrome**: in
Samsung Internet back then closes the app. If back misbehaves, **Settings →
Diagnostics → Back on the phone** shows what the page saw (the last 8 times,
kept small on the phone): tap **Show**, then **Copy** to paste it somewhere.

**Log food, quickly.** The app opens on **Log food**: a small separate page,
`/quick/`, which your phone keeps a copy of. It
opens at once, even without a connection or while the online version is
still starting after a quiet spell, and looks like a simpler **Today**: the
summary, **Add food**, what you ate and what you planned, as a list or as cards,
whichever you use on Today. Under that are your recent foods, with a search over
all your foods. Then it asks
the server for the latest and says how that went ("Up to date", "Server
waking up…", "Offline", or "Your sign-in has expired"). An expired sign-in
renews itself: the page blinks once. When Google doesn't go along, there is a
**Sign in again** button. Your foods and plan are also brought up to date
while you use the rest of the app on your phone. Meanwhile the rest of the app starts. The bar at the bottom
goes to the other pages and says whether they are ready; tap one too early
and it opens as soon as it can. When your phone opens the app on another page
(the one you left it on) and the server doesn't answer within 2 seconds, you get
**Log food** as well.

Tap a food to log it: the same "How much?" as in the add sheet (grams or
portions, − and +, 1× for one portion and ×⅓ to ×3 to multiply what is
there), starting from the amount you had last time.
**Add** puts it in today's list straight away, with a clock while it hasn't
reached the server; once the server has it, it gets a ✓. Without a
connection your adds wait on the phone ("Offline: 2 adds waiting") and go
as soon as there is a connection again, in Chrome on Android also when you have
closed the app in the meantime (Chrome picks the moment and tries a few
times; whatever is left goes the next time you open the page); until then today's
total includes them and says so. Each add is logged once, even when the
phone has to send it twice, and it keeps the time you added it. A waiting
add can be taken out with its ×. If the server refuses one (a food you
archived in the meantime, say), it stays in the list in red with the reason.
What you planned for today is under what you ate, as on Today: a tap on a
food logs it as you planned it, amount and ingredients included, with
the time you tapped. That works without a connection too. The phone gets your
plan for today and the seven days after it when this page reaches the server,
and when you put the app away.

The quick page only logs foods from your library and your plan, eaten today;
everything else (custom foods, other days, planning, changing an entry) is in
the full app.

### Food photos

Each food can have a photo. In the food form, **Choose photo** uploads an image
from your device; it's saved into `data/food_images/` (or into the database,
see [Photo storage](#photo-storage)) and shown everywhere that food appears. Foods without a photo get a coloured initial as a placeholder.
Tap the photo in the form to crop or turn it right after choosing it; like the
photo itself, the crop is kept when you save.
Supermarket imports pull in the product photo automatically when one is
available.

**Photos from other websites are kept by the app.** A photo that comes from a
website (an import, a pasted link, a photo the chat found) is copied into the
app, so it keeps working when the website changes it, and it can be cropped and
shown in the pie charts. Some sites, stores especially, refuse the app's server
but let your browser in; then your browser fetches the photo itself, without
you doing anything: the food form as soon as it shows the photo, and any page
in the background for foods saved earlier. That works only when the site
allows it; otherwise the photo stays a link to the site and shows as before.

**A photo found online.** On a food's page, **Choose photo** (and **Find a
photo online** in the food form, also when you edit a food) looks in two
places: Open Food Facts (for a scanned product all of its photos, front ones
first and never the label shots; for another food the front photos of
products with its name, at most four) and free photo sites: Openverse
(Flickr, Wikimedia Commons and more), or Wikimedia Commons directly when
Openverse doesn't answer. Only photos whose licence allows changes are
asked for, because they may be cropped. Those sites work best in English,
so Fast first turns the name into a search term or two ("Stokbrood" →
"baguette"). Up to nine photos show in a grid; Claude looks at them once
(Fast, well under a cent, in the assistant's budget) and marks the one that
makes the best tile, chosen for you, with a switch to **Crop to the
product**. Under the chosen photo it says where it's from and who made it
(for example "Photo: Jan · CC BY 2.0 · Openverse"). You can pick any other
one, and nothing changes until **Use this photo**. When none of them shows
the food (a photo site can answer a food's name with a town or a house),
Claude picks none and says so; a card or a new food then gets no photo rather
than a wrong one, and its tile shows its emoji. Without the Claude key
you still get the photos (searched by the name as it is), just no pick. A
photo can still be cropped by hand afterwards (tap it on the food's page);
**Rotate** there turns it a quarter to the right with each tap.
The photos are for your own app; the credit line is there if you ever want
to share one.

It never waits long: the search terms get 5 seconds, the photo sites 7 (a
slower one is left out that time), and Claude's pick 15, fetching the
photos included; when the pick doesn't come in time the chooser says so and
you choose yourself. The grid loads small photos straight from Flickr and
Wikimedia rather than through Openverse's slow resizer.

**Photos for new foods by themselves.** A food you save without a photo
(in the food form, or kept from the add sheet) gets one in the background:
the same search, Claude's pick, cropped. A product you scanned gets Jumbo's own
photo first, when Jumbo sells exactly that barcode. It shows up a little later; one you
chose yourself in the meantime is never replaced. **Settings → Assistant → Photos for new
foods** switches it off. Well under a cent per food (an estimate).

A food you logged just once (**Custom food** in the add sheet) isn't in the
library, so it has no form of its own: tap its entry on Today and use
**Change photo** there. To crop its photo, tap the photo in that entry, as on
a food's page.

### Meals (combinations of products)

Foods → **Build a meal** lets you combine products into a meal — e.g. a wrap with
chicken shoarma, lettuce, onion and paprika. Add each ingredient with its amount
in grams; the meal's nutrition is the sum of its parts, and it shows up in the
library with a **MEAL** badge. Logging a meal works like any other food (one tap
in Today logs the whole thing at its default serving = the total recipe weight,
and you can still adjust the amount). Editing a product updates the meals made
with it straight away.

A meal's page lists its **Ingredients** with their amounts, the choices of each
and what comes along with them, under the name you gave them. When the recipe makes more than one portion, the
amount per portion is under each.

**Choices: pick the kind when you log it.** An ingredient can have a list of
choices, other foods it can be: one meal *Boterham* made of volkoren brood
(or wit brood, or spelt) with kaas (or pindakaas, hagelslag, ham) covers every
combination. In the meal builder, **Add a choice** under an ingredient adds
one, with its own amount: it starts at as many of its portions as the
ingredient has of its own (two slices stay two slices), and you can change it.
When you log the meal (the add sheet on Today, or **Log today** on its page),
each ingredient with choices shows a row of buttons, starting on what you had
last time; tap another kind to switch. A portion is then what the picked kinds
weigh, so two boterhammen with pindakaas are still two, just lighter. The
meal's own values in the library, and everything that picks foods for you
(the quick-log page, the chat, Plan a day), use the recipe as you made it. **Again from yesterday** copies what you picked.
Kinds you picked are not a change: **Tweaked** on Today (and "Ingredients tweaked" in Plan
a day) only shows on a meal whose ingredients or amounts you changed by hand.

**A name for the choices.** An ingredient with choices can have a name for all
of them together, such as *Brood* or *Beleg*: type it in **Name of these
choices** in the meal builder. The meal's page shows it above them, and so do
the buttons when you log the meal. Leave it empty for no name.

**One or more, and what comes with it.** Switch on **Pick one or more** under
an ingredient with choices, and when you log the meal you tap as many of its
kinds as were on it: kaas, tomaat and kip together, or just kip and tomaat
(at least one stays picked; the row says "One or more"). **With…** next to the
ingredient or one of its choices adds what always comes along with that one:
boter with hagelslag, and not with kaas. It starts at as many of its portions
as that choice has, and it comes along by itself whenever that choice is
picked. Neither changes the meal's own values in the library.

**Merging two foods or two meals.** **Merge into…** on a food's page puts it
into another food, for example one variation of a product into another that is
really the same (on a meal's page: into another meal). Open the one you want to
lose and pick the one to keep. Every day you logged it counts as that one from then on, on its page
and in Trends, Patterns and the leaderboards. Those days keep exactly what
they held, the values and the old name too, and the merged one leaves your
library. Meals made with a merged food are made with the other from then on (the
same grams), and what you logged of those meals stays the same too. Scanning the
merged food's barcode finds the other. Also useful when one meal with choices takes over from a few fixed ones,
such as *Brood met kaas, tomaat en kip* and *Brood met speculaas en hagelslag*
into *Brood met beleg*. There is no undo in the app (a backup from Settings
has everything as it was).

### Changing a food or meal you have already logged

When you save a change to the nutrients or price of a food, or to the
ingredients of a meal, that is already in your log on earlier days, the app
asks what happened:

- **Fix a mistake**: the new values count everywhere, the earlier days too.
  Shown first for a food.
- **The product changed** (or **The recipe changed**): from today on. The
  days before today keep the values (and price) they had. Shown first for a
  meal.

Keeping the earlier days works with an archived copy of the food as it was,
which those days' entries point at. You never see it in the library: lists,
counts and charts treat it as the same food. A meal that has the food as an
ingredient keeps the old values on the earlier days too.

### Importing products (Open Food Facts, Albert Heijn, Jumbo)

Foods → **Import product** searches a store and pulls in nutrition (and a photo)
where available. Pick the source in the dialog:

- **Open Food Facts** (default) — a free, open, stable product database that
  includes **Lidl**, Aldi, store brands and more, keyed by barcode. This is the
  most reliable option and the recommended default.
- **Albert Heijn** — works via its unofficial mobile API.
- **Jumbo** — unofficial mobile API; Jumbo changes/retires versions often, so it
  may be unavailable (the app auto-detects the version and tells you if it fails).

Albert Heijn and Jumbo sometimes refuse requests, and they do so more often for
hosted servers than for a home connection. When that happens the search shows
why ("the store blocked the request (HTTP 403) …") and the rest of the app
carries on; Open Food Facts keeps working.

All sources need internet access, run off the UI thread with a timeout (a slow or
unreachable source shows a message instead of freezing), and show whatever comes
back in an editable form before you save — nothing is stored without your
confirmation.

---

## The assistant (Ask)

The assistant needs a key for the Claude API in the environment variable
`ANTHROPIC_API_KEY`:

- **On your PC:** Start → "Edit environment variables for your account" → New
  → `ANTHROPIC_API_KEY`. Restart PyCharm afterwards.
- **Online:** the secret `nutrition-anthropic-key` in Secret Manager; the
  deploy workflow hands it to the app.

Without a key the panel says so and everything else works as before.

What it costs: each answer is billed to your Claude Console account, a few
cents at most. The panel shows this month's total. Two limits protect you: the
monthly limit you set on the workspace in the Claude Console (the one that
really holds), and the app's own count, which stops asking at
`NUTRITION_ASSISTANT_BUDGET` dollars a month (default 10). Which model answers
is a choice in **Settings → Assistant**: Fast (the default and by far the
cheapest), Balanced or Best. `NUTRITION_ASSISTANT_MODEL` overrides it with any
model id.

**The strongest model, for one message.** For a really complex question, tap
**Strongest model** under the chat's text box before you send it. That one
message goes to Claude Fable 5.2, whatever the choice in Settings, and the
switch turns itself off again: the next message goes to your usual model. The
answer says which model wrote it and what it cost. It thinks longer (it can
take a few minutes) and costs far more: often 30 cents or more a question (an
estimate), counted in the same monthly budget. The budget is checked before a
question, so one such question can go somewhat over it. Now and then this model
declines a question about health; ask it again without the switch then.

What leaves your computer: your question, and the parts of your log the
assistant looks up to answer it (totals, entries, notes, goals, prices,
weigh-ins, experiments; never your food photos). Conversations are not stored
by the app.

### Simple things, without AI

"Nog een banaan", "log 3 pannenkoeken gisteren", "150 g kwark en een appel", "plan
4 kaiserbroodjes": a message that is only an amount, foods in your library, a
day and perhaps "plan" is read by the app itself. No call to Claude, so it
costs nothing and the card is there at once, with *Found in your library,
without AI* under it. You add it with **Add**, like any card.

- **How much.** Without an amount it is one portion, as your library has it. A
  count is that many portions when one of them is a portion ("3 pannenkoeken").
  "2 sneetjes brood", "glas melk", "150 g kwark", "een halve banaan" and "2x
  banaan" work too. When your library doesn't say what a portion of "Biscuits"
  is, the answer says what it took: two portions of 38 g.
- **Which food.** By its name in your library, written together or apart
  ("krentenbiscuit", "krenten biscuits"). The shop, what is between
  brackets and a word like "halfvolle" or "green" can be left out when only one
  food fits ("glas melk", "twee kiwi's" for Kiwi Green). Of a product with
  variations it takes the one you had last, and says so. A variation's own name
  alone is enough when nothing else in your library has that word: "plan
  snickers" for Candybar - Snickers. A food, a product or a kind of it by that
  name comes first: "paprika" is your Paprika before a Chips - Paprika. A word
  that only says which kind ("naturel") names nothing by itself.
- **Which day.** Today, or the day whose page you are on. Or say it: gisteren,
  eergisteren, gisteravond, maandag (the last one before today).
- **Planned.** With "plan" ("plan een banaan", "3 pannenkoeken inplannen") it is
  a card of planned foods: for today, for vanavond, for morgen (also
  morgenavond) or overmorgen, for a weekday (then the coming one: "plan
  zaterdag een pizza"), or for the day whose page you are on when that hasn't
  gone by, also on Plan a day. Without "plan" a day still to come goes to
  Claude.
- **While a card is still open**, what you name joins that card. A food that is
  on it already keeps its amount ("log banaan"), gets the one you say ("2
  bananen"), or with "nog" comes on top ("nog een banaan").

Anything it does not understand completely goes to Claude, as before: a food
that isn't in your library (or a card still open that has one), two foods that
could both be meant, a question, a photo, or an amount your library can't turn
into grams ("een brood" when a portion is one slice).

### It knows the page you're on

The chat is told which page you have it open on, and what that page shows:
the day on Today, the food on a food's page, the week on the Weekly review,
the range you picked on Trends. So "how did this day go?", "how much of this
did I eat last month?" or "what stands out in this period?" mean what's on
your screen. An empty chat offers a question about the page first.

### About you

**Settings → Assistant → About you** is a short text (up to 1,000 characters)
that goes with every question in the chat: your training days, what you
don't eat, what you're aiming for. Then you don't have to say it each time.
It shapes how the chat answers, not the numbers: those still come from your
log and the planner.

### Talking to it

The microphone next to the chat's text box listens for one question: tap it
and speak. The words come into the text box while you talk, after anything
that is already there, so you can read along. Once you have said nothing for
4 seconds it stops; tap the microphone again to stop at once. Shorter pauses
to think don't stop it, and before your first word it waits 8 seconds.
Nothing is sent by itself: read it back, change it if you like, and tap Send.
If you type in the box or tap Send while it still listens, it stops too, and
your text stays as you have it.

When it has stopped, Claude's Fast model tidies up what you said: a word the
speech recognition misheard ("kwart" for "kwark") is put right, and it gets
capitals and punctuation. It may only swap a few words for ones that sound
alike (never a name) and may not add, drop or reorder anything; otherwise
your words stay as heard, and if you start typing first, your typing wins.
That costs a fraction of a cent per question and counts toward the monthly
budget; without a key, with the budget used up or when it takes longer than
8 seconds, your words stay as heard.

"Log banaan" is often heard as "nog banaan": the two sound nearly the same.
So when "nog" is the first word you say, the app always makes it "log", also
in "nog een banaan" or "nog 2 bananen". Further on in a sentence ("2
bananen en nog een appel") it stays. Just "banaan" or "2 bananen" is enough
too.

**NL / EN** above the microphone switches the language it listens for; your
phone remembers the choice. It uses the browser's own speech recognition
(Chrome, on the phone and the PC), which sends the sound to Google to write
it out; the first time, Chrome asks whether the site may use the microphone.
In a browser without speech recognition the microphone doesn't show.

### What it can look up

Besides a day, a period and one nutrient over time, the chat uses the app's
own analyses, so its numbers are the ones the pages show:

- **What to eat.** "What should I eat tonight to reach my protein?" asks the
  planner for the single foods that would help today most, counting what you
  have planned, at whole portions and with your grade with each. "Plan the
  rest of my day" or "plan tomorrow" runs Plan a day's **Compute best
  planning** and shows the result as planned foods with **Add** and
  **Cancel**. The planner picks from what you ate in the last eight weeks
  (meals and foods eaten on their own, no estimates); Claude never picks
  foods or amounts itself.
- **Habits.** What moves your grade (as on Trends), when you eat (as on
  Patterns), your kinds of day compared, and your day notes.
- **Money.** Which foods give the most of a nutrient per euro, and what your
  food cost over a period: only foods with a price count, and it says how
  much of your calories that covers.
- **Experiments** (the Experiments page's numbers) and **energy use** (the
  Weight page's estimate, with its interval).
- **Your watch.** How you slept ("how did I sleep this week?"), your workouts
  and how you said they went, steps and calories burned next to what you ate,
  and what the app found when it set the watch against your food and training:
  "do I sleep worse after padel?", "do I eat more on days I train?", "does
  eating late cost me sleep?". Those answers are the same comparisons the
  Activities and Sleep pages show, so the chat says "too early to tell" when
  they do, and calls a difference real only when the app found it clear.

### It looks things up online

For a product that isn't in your library ("skyr naturel van Milbona"), the
chat first searches **Open Food Facts** (free). When it finds the product,
the app takes the label values from there itself, by barcode, and the card
says "label values from Open Food Facts"; Into my library then keeps the
barcode and the product photo. Not on Open Food Facts: it **searches the
web** (Claude's own web search, at most three searches per question, from
the Netherlands), for instance the shop's product page. Values it reads on a
page show as "values from plus.nl (read by Claude)", and the app only
accepts them from a page that search really found. That page's own photo of
the product (the one a link to it shows, og:image) is then the first photo
Claude looks at for the card's picture: Fast fetches the page (well under a
cent, an estimate, in the budget under photos), and the photo is taken when
it shows the product itself, not when it is a logo or a banner; then the
usual photo search gives the picture. Only when neither has
the product are the values estimated (Balanced or Best, see below). Your own
values always come first.

**Name the supermarket and the product comes from there**, with its label values,
its photo, its brand and its usual price (not an offer) with the package size.
The card says so, for example "label values from Jumbo (€ 2.89 for 225 g)", and
Into my library puts it all in the food form for you to check. The shop never
becomes part of the name. Because those values are the shop's own label, copied
by the app and not read by Claude, the food comes with "I've checked this
product's data" already ticked, also when you log it just this once. Values from
Open Food Facts or read by Claude on a page are not ticked. The product gets the
shop's own name, and when its label doesn't say something (fiber, often), the card
says so: "Not on the label, counted as 0: fiber".

**Paste a link** to a product's page and its values come from that page, without
a search: a supermarket's page is read by the app itself (label, name, photo and
price), any other page by the chat.


| Shop | What it gives |
| --- | --- |
| Albert Heijn, Jumbo, Plus, Hoogvliet, Spar, Poiesz | label, photo and price |
| Dirk, Vomar | photo and price; the label comes from Open Food Facts |
| Lidl, Aldi, DekaMarkt and others | nothing yet: Open Food Facts, as above |

Albert Heijn is asked itself. At the other shops the app finds the product in
the open list of [Checkjebon](https://github.com/supermarkt/checkjebon), which is
free, and then reads the product's own page. That list is refreshed almost daily
for Jumbo, Spar and Poiesz; for the others it is older, so a new product can be
missing and an old one gone. Its prices are not used. A product that isn't on it
comes from Open Food Facts (without a price), or from a web search for the shop's
page: when you named the shop, the chat looks there before it estimates anything. A
page without a label gives the photo and the price, and the values are estimated.

It also estimates amounts itself: "three quarters of a baguette" becomes
grams from what a baguette usually weighs (searching the web if unsure), and
it says which weight it assumed, so you can correct it. A food's portion
(one slice, say) is no longer taken for the whole thing. When you don't say
how much, it takes all of it: the whole package or piece ("I ate this
chocolate letter yesterday" with its label: the 200 g on the label), or one
usual portion of a pack that is clearly many (a bag of rice). It doesn't ask
first; the card comes at once and says the amount. Had less? Say so, or
change it on the card.

A web search costs about 1 cent ($10 per 1,000) on top of the tokens, and
the pages it reads count as input; it is in the panel's monthly total. A product
from a supermarket needs no search: it costs 0.2 to 0.4 cents, of which the
shop's page is about 0.1. If web search is switched off for your key (Claude
Console → Settings → Capabilities), the chat simply goes on without it.

**As one product.** When a card has two or more lines, a switch **As one
product** logs the whole as one item just this once, with a name you can
change (the chat suggests one, like "Wrap met sla en tomaat"). Its values per
100 g are worked out from the parts and their grams on the card (an estimate
when any part is one), and it gets a photo: yours from the chat, or one
found online for its name. Its parts then get no photo of their own; they do
when you switch it off. Say "als één product" in your question and the
card starts that way. To keep such a combination for next time, make it a
meal in Foods instead.

Later questions know what the cards above held (which foods, amounts and
where their values came from), and when the chat makes a corrected card, it
replaces the one still waiting, so there is never more than one to add.

### Adding a new food by chat

Type a label into the chat ("add Skyr naturel from Milbona: 63 kcal, 11 g
protein, 4 g carbs of which 4 g sugar, 0.2 g fat, 0.1 g salt, a tub is 150 g")
and the assistant fills in a new food. Nothing is saved yet: the chat shows the
values with **Check and save**, which opens the ordinary food form with
everything filled in. You correct what is wrong, add a photo if you like, and
save it there. After that you can ask it to log the food. A photo you sent
with it comes along into the form when it shows the product itself; a photo
of just the label doesn't, and the food gets a photo by itself once saved
(see [Food photos](#food-photos)).

**As a variation of one of your products.** When a new food is another kind
of something you keep as a product with variations (another brand, flavour or
size: a Barebells bar when you have a product "Eiwitreep"), the card says so
with a switch, **As a variation of Eiwitreep**, which is on. This works on both
cards: **Check and save** here, and **Into my library** on a card to log.
Saving then opens the form as a new variation of that product; switch it off
and it becomes a food of its own. A food that is already in your library
becomes a variation on its own page (**Make it a variation of…**); the chat
can't do that for you.

It also works next to a single food: with "Kiwi" in your library, a gold kiwi
gets the switch **As a variation of Kiwi**, with a box for the name of the product
that will hold both. Saving puts the two in that product; "Kiwi" itself keeps
its name, values and everything you logged of it.

**The brand is not in the name.** What the shop calls "Zespri Kiwi sungold"
becomes "Kiwi sungold", with Zespri as its brand (the card shows both). That
goes for the chat, a scanned barcode and Import product. The brand stays in the
name when the food has no other: Snickers, Coca-Cola Zero. Foods that are in your
library already keep the name they have.

Without a label you can ask it to estimate a food ("add a portion of
kapsalon from the snack bar, estimate it"). It then says the values are an
estimate, and the food is saved as an estimate (kept out of the leaderboards
and Plan a day), just like an estimate you make yourself. It refuses
impossible values (more than 100 g of something per 100 g, sugar above
carbs), and a name that is already in your library.

**Estimates always come from Balanced (or Best).** Fast was too far off to
log, so the chat's own model only names and describes a food that isn't in
your library; the values per 100 g come from one more request to the
Balanced model (Best when the chat itself runs on Best), with the photo if
there is one. A card with several such foods spreads them over at most four
requests at the same time, and each line shows its values as soon as its
request is in. Its answer has to pass the same checks, and the calories have to
go with the protein, carbs and fat (4, 4 and 9 kcal per gram, within 15%);
when they don't, it gets one chance to correct them. If there is still no good
estimate, the chat says so and shows nothing to add, rather than numbers from
Fast. The card says which model estimated, for example "estimated by Claude
(Balanced)". One estimate costs roughly 2 cents on Balanced and twice that on
Best (itself an estimate: a long answer or a correction costs more), counted in
the same monthly budget; a card with several new foods pays that for each of
its requests (at most four).

### A food that isn't in your foods yet

Type it in the add sheet's search. When nothing matches (or not the right
thing), three ways to add it appear under the results, and each one ends with
the food in your log:

- **Let Claude fill in "…"**: add a few words if you like ("from the snack
  bar", "homemade, with beef") and a photo of the food or the dish if you have
  one. Claude (Balanced, or Best when the chat is on Best) estimates its values
  per 100 g and a usual portion, with the same checks as the chat's estimates.
  You see the values and the amount, then choose **Add, and keep it in my
  foods** (saved as an estimate, kept out of leaderboards and Plan a day) or
  **Add just this once**. **Check the values first** opens the food form.
  One estimate costs roughly 2 cents, counted in the assistant's budget.
- **Find "…" on Open Food Facts**: the import, already searched.
- **New food from its label**: the food form with the name filled in; **Read
  a label** fills in the rest from a photo.

A food needs no photo: Claude picks an emoji for it, and its tile shows that
instead of the first letter (a photo you took for the estimate becomes its
photo). Any food can have an emoji: it's a field in the food form.

### A recipe into a meal

Give the chat a recipe, typed or as a photo of it ("my lasagne: 500 g mince,
…, makes 4 plates"), or describe a dish you cooked. It looks up each
ingredient in your foods and shows the meal: its ingredients, the portions
and the calories per portion, plus any ingredients that aren't in your
library yet (add those first, or leave them out). **Check and save** opens
the meal builder filled in; nothing is saved until you save it there. After
that you log it like any meal, and its values are the sum of your own
foods, not an estimate.

### A photo of your food

The camera and gallery buttons next to the chat's text box add a photo of what
you eat or drink to your next message (with no text, it asks "What is in this picture?").
Claude names what it sees, estimates the grams, and looks each part up in
your library. Then it shows the foods to add, as with logging by chat, but
now with an amount you can change on every line, and a cross to leave a line
out. Tell it amounts you know ("the rice was 250 g"), because amounts from a
photo are rough: large portions in particular are easily underestimated.
Had more than one of what is on the photo? **−** and **+** on its line say how
many times: a photo of one biscuit of 8 g at **3×** logs 24 g, as three portions.

A part that isn't in your library (a restaurant dish, a snack-bar meal,
something you cooked) comes with estimated values (from Balanced or Best, see
above). If you give its values per 100 g yourself, typed or on a label, those
are used exactly as you gave them, not estimated, and the line says "your
values". (The app checks that those numbers are really in what you wrote;
otherwise they are estimated.) Either way you choose on the card each time,
with no "save it first and ask again":

- **Just this once:** logged for that day only and kept out of your library
  (like a Custom food; marked as an estimate unless the values are yours).
- **Into my library:** the food form opens with the values filled in; after
  you save it there, the line logs that food.

Add stays waiting until every new food has a choice. Such a line shows your
photo when it shows the food itself (the food, the front of its package,
your plate): it becomes the food's picture, both just this once and in your
library. A photo of just the label (nutrition values, ingredients) is no
picture of the product, so then, as without a photo of yours, the app looks
for one online right after the answer (as **Choose photo** does: Open Food
Facts and the free photo sites, Claude's pick and crop; a small spinner
meanwhile, at most three foods per card). The chat's model says which kind
of photo yours is. Its cross leaves the photo off; you can still choose
another one later on the food's page.

The photo also goes along with your follow-up messages, so "it was just this
once" or "what about the bread?" can still look at it. A small line above the
text box says so; its cross stops sending it, and a new conversation forgets
it. A new photo joins the earlier ones (at most four go along) until you add
the card; after that it takes their place. A question that a photo goes along
with is answered by Balanced, also when the chat is set to Fast (Fast took the
wrong product on a photo), so each one costs roughly 2 cents, an estimate; Best
stays Best. With several products on a photo and no word about which, the chat
takes the one in the middle; say so if you meant another. Two photos
about twice that. Recognising the food and the amounts is done by that model;
the values of foods that aren't in your library by Balanced (or Best).

### Photos of a product and its label

For a product that isn't in your library, send two photos: the product, and
its nutrition label. Pick both at once from the gallery, or take them one
after the other with the camera; they wait above the text box, each with a
cross to take it off. The card then has the values from the label, and the
photo of the product is its picture, whatever the order. Tap Send while a
photo is still uploading and the message waits for it. When the chat finds the
product itself at a supermarket (in its range or on its product page) and the
shop has a photo of it, the shop's photo is the picture instead of yours.

They don't have to come together:

- **The product later.** The photo goes onto the card that is still open;
  its amounts, values and your choice stay as they are. Did you add it to
  your log or save it in your library already? Then the chat asks, and **Use
  this photo** makes it the picture. Is it in your log, then the day opens at
  that line.
- **The label later.** You get a new card with the values from the label,
  and the photo of the product stays its picture.

### A photo of something from your library

Send a photo of your plate with "1061 gram kip stoofpotje" and the food from
your library is logged with your photo, just this once: that line in your log
shows it, and the food itself and every other time you ate it keep their usual
picture. On the card a cross takes the photo off; in your log, tap the line
and then **Usual photo**. A photo of one plate with several foods from your
library goes to none of them. Send the photo after you tapped Add and the chat
asks: **Just this once**, or **Always** (the food's own picture from then on).

### Reading a label from a photo

In the food form, **Read a label** (under Nutrients) lets you take a photo of
the nutrition table, or pick one. Claude reads it and fills in the values per
100 g, and the brand, name and portion when the form doesn't have them yet.
Nothing is saved: check every number against the label, then save as usual.
Values that weren't on the label, or weren't readable, are listed under the
button and set to 0. The photo itself isn't kept.

It shows only when there is an API key, and each photo counts toward the
assistant's monthly budget. **Settings → Assistant → Reading a label** chooses
the model: Fast by default; switch to Balanced if Fast misreads labels.

### Pattern of the day

A card at the top of Home with one finding from your last eight weeks, such as
a change against the four weeks before, a weekday, or when you eat. With a watch
it can also be about your nights or training, or a link the app found clear
between the watch and your food or training (never one that is too small to
tell, and only from five nights or days on each side). The app
works out the numbers with its own analyses (the ones on Patterns and Trends);
Claude only picks the most interesting one and words it. It is written once a
day, the first time you open Home, always with the Fast model (well under a
cent), and its cost counts toward the same monthly budget. A card that could
not be written is never tried again by itself; tap **Try again** on it. Once
you've read it, the chevron at its top right folds it to its first line; it
stays folded for the rest of the day (tap the line to read it again), and the
next day's card opens unfolded. Switch it off in
**Settings → Claude's cards → Pattern of the day**. It needs 14 fully logged days in the last
eight weeks; before that there is no card and no call.

---

### Weekly advice and the evening top-up

Two more cards Claude writes by itself, the same way (once, from the app's own
numbers, Fast model, counted in the same budget, switchable in **Settings →
Claude's cards**):

- **Weekly advice**, on the Weekly review of the latest full week: two or
  three changes for the coming week, from where the grade lost points, which
  foods cost the most grade, and what the planner would add from your foods.
  Written once per week, the first time you open that review.
- **Evening top-up**, on Today from 17:00: what today still lacks against
  your goals, and the one or two foods from your own evenings (what you ate
  after 17:00 in the last eight weeks) that the planner says improve today
  most, each at its best number of portions. Each has an **Add** button; the
  card never adds anything by itself. No card on an empty day, or when
  nothing would help.
- **Yesterday's note**, on Home: the foods in yesterday's day note, matched by
  Claude to foods in your library (it may only pick from the library foods
  whose names match a word of the note), with what it could not match. The
  amounts are checked the same way as logging by chat. **Add to (weekday)**
  adds them all to that day; **Not now** puts the card away. Nothing is added
  without your tap, and the note itself stays until you delete it. Like the
  Pattern of the day, its chevron folds it to its first line, and it stays
  folded after a reload.

A card is written on the server, not in the open page: once it has started,
closing the app does not stop it, and it is there the next time you open
the page.

## Your Garmin watch

The app can read what your Garmin watch recorded, through Garmin's own
Personal API: workouts, the day's active and resting calories and steps,
sleep, overnight HRV and resting heart rate.

- **The key.** Make one in Garmin Connect on the web (Settings → Personal API
  Key); it is shown once and lasts a year at most. The app reads it from the
  environment variable `GARMIN_PERSONAL_API_KEY` (online: the Google Cloud
  secret `nutrition-garmin-key`). It is never stored with your data, so a
  backup does not hold it. Without a key, Settings says "Garmin not
  connected" and everything else works as before.
- **When it fetches.** In the background when you open the app, at most once
  an hour, and when you tap **Sync now** in Settings. Each time it fetches
  every day since the last time. Set your **first watch day** in Settings
  once, so the first sync starts there.
- **What you see for now.** The day's workouts on Today, under your foods
  (type, start, duration, average heart rate, calories). A workout with parts
  is one workout with its parts under it. A workout's calories are shown
  only: they are already part of what the watch counts for the day, so they
  are never added on top. The list of settings shows the time of
  the last sync; Settings → Garmin also shows how many
  days are stored and, when a sync failed, why (a key that expired or was
  refused, for instance).
- **From when activities count.** There is nothing to set: each kind of
  activity counts from its first session, and days before your first recorded
  workout are never taken for rest days. Want one out of the numbers (a test, for
  instance)? Remove it, as below.
- **Removing a workout.** Synced one by accident? Tap the cross on its row, on
  Today or on the Body page; **Undo** shows for a few seconds. It leaves the
  lists and the training numbers, and the next sync does not bring it back.
  Garmin itself keeps it, and the day's calories and steps are Garmin's own
  totals, so those stay as they are.
- **How did it go?** After a sync that brings a new workout, the app asks one
  thing, on whatever page you are on: **How strong did you feel?**, against a
  normal session of that sport for you. One tap: 1 terrible, 2 worse than
  usual, 3 normal (when in doubt), 4 better than usual, 5 great. How tough it
  was doesn't count (the watch has training load for that), nor the result.
  The answer is saved at the tap; only then do the heart rate and calories
  show, and **Change** lets you pick again. **Skip** leaves it empty (never a
  3) and the app won't ask about that workout again; **Later**, or tapping
  beside it, asks again in an hour. After two days it stops asking: by then
  you no longer know, which is also why a rating can't be filled in
  afterwards. Settings → Garmin → **Ask how it went** has a switch per kind of
  activity. Padel (Garmin calls it "Paddelball"; how you play depends too much on
  others), walks and "other" are off, everything else is on until you switch it off.
- **Reps.** A workout recorded with RepCounter, your own app on the watch,
  shows its total reps and average pace on Today and Activities; tap the line
  for the pace over the session. They come from the activity file, which the
  sync asks for after the workout itself. The average is over the time you
  were moving, so it can be a little lower than the one on your watch.
- **Warnings.** Garmin does not tell the app when your key runs out, so
  enter its last day in Settings → Garmin: from two weeks before, Home and
  Settings say so. Home also says when Garmin refused the key, or when
  nothing has synced for a day.
- **What is kept.** Every record as Garmin sent it, next to the few numbers
  the app reads from it, in your database and so in your backups.

## Backups

**Settings → Backup → Download backup** gives you one file, `nutrition-backup-<date>.db`,
with everything: foods, photos, every day you logged, goals, weigh-ins and
settings. It works the same locally and online. Keep the file somewhere else
(another disk, a cloud drive). Settings shows when you last made one.

The file is a complete nutrition database. Photos in it are the app's shrunk
versions (at most 800 px); locally your originals stay in `data/food_images`.

**Putting a backup back**

- *On your PC:* stop the app, move the current `data\nutrition.db` aside, copy
  the backup to `data\nutrition.db`, and start the app with
  `set NUTRITION_PHOTOS=database` so it reads the photos from the file.
- *Online (or any other database):* create an **empty** database and run

  ```bat
  python scripts\migrate_to_cloud.py --source sqlite:///nutrition-backup-2026-11-21.db --target "<DATABASE_URL of the empty database>"
  ```

  It prints the row counts before and after. Then point the app at that
  database (the `nutrition-database-url` secret).

Both ways are covered by a test (`tests/test_backup.py`), but try one yourself
once, so you know it works before you need it.

**Automatic, every week (online)**

Online, the app puts the same file in your own Google Cloud Storage once a
week, in the background, while you use the app. Settings → Backup shows the
last one and has **Back up now**; Home says so when none has worked for two
weeks. Every backup is a new file, `healthbar-<date>-<time>.db`, checked before
and after it is sent. The app never deletes one, so they add up. You find them
in the Google Cloud console under Cloud Storage → Buckets; to use one, download
it and put it back as above.

It needs a private bucket, made once. In the Google Cloud console open Cloud
Shell (the `>_` button at the top) and paste:

```sh
BUCKET=gs://personal-apps-515116-healthbar-backups
APP=serviceAccount:apps-runtime@personal-apps-515116.iam.gserviceaccount.com
gcloud storage buckets create $BUCKET --project=personal-apps-515116 --location=europe-west4 --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets add-iam-policy-binding $BUCKET --member=$APP --role=roles/storage.objectCreator
gcloud storage buckets add-iam-policy-binding $BUCKET --member=$APP --role=roles/storage.objectViewer
```

Then tap **Back up now** in Settings. Those two roles let the app add and read
backups, not change or delete them. Other apps that run under the same service
account (`apps-runtime`) get the same access. The deploy workflow tells the app
the bucket's name (`NUTRITION_BACKUP_BUCKET`); without that variable, as on your
PC, there are no automatic backups.

---

## Where your data lives

Everything personal — the SQLite database (`data/nutrition.db`) and uploaded food
photos (`data/food_images/`) — lives in the git-ignored `data/` folder at the
project root. Back it up by copying that folder; start fresh by deleting it (the
app re-seeds a few example foods on a truly empty database). Point it elsewhere
with the `NUTRITION_DATA` environment variable.

The database schema is managed by [Alembic](https://alembic.sqlalchemy.org).
Migrations run automatically at startup, on SQLite and Postgres, so there is
nothing to do by hand. Your existing `data/nutrition.db` is recognised on the
first start of this version and kept as it is. (Still: copy the `data/` folder
somewhere before the first run of a new version. It takes five seconds.)

## Using an online database

The app talks to its database through SQLAlchemy, so it runs unchanged on
Postgres (tested with Postgres 16; Neon works with the URL it gives you):

```bat
set DATABASE_URL=postgresql://user:password@host/dbname
set NUTRITION_PHOTOS=database
python -m nutrition.main
```

On an empty database the tables are created at startup.

### Photo storage

`NUTRITION_PHOTOS` picks where *new* photos are saved:

- `local` (default): files in `data/food_images/`, exactly as uploaded.
- `database`: in the database itself, shrunk first (longest side at most 800 px,
  WebP, about 100 KB), so a small hosted database isn't filled with phone
  photos. Use this when hosting, where the server's disk doesn't persist.

Photos are always shown from `/food-images/<name>`, whichever backend holds
them. With `database` selected, photos that only exist in the local folder are
still found there.

### Copying your local data to the online database

```bat
python scripts\migrate_to_cloud.py --target postgresql://user:password@host/dbname
```

This copies every table from `data/nutrition.db` and the photos your foods use
(shrunk as above) into the target, and prints the row and photo counts before
and after. Your local data is only read.

- **Safe to run twice.** Rows are matched on their id; what is already there is
  skipped. Run it again later to send over what you logged locally since.
- **Use an empty target.** If the target already holds different data under the
  same ids (for example because the app was started on it first and created its
  example foods), nothing is written and the script says so. Then run it again
  with `--overwrite` (your local copy wins) or `--keep-target`.
- `--dry-run` shows what would happen without saving anything.

## The online version

The app also runs online on Google Cloud Run, behind a Google sign-in, with its
data on Neon. **Every merge into `main` puts the new version online
automatically**: GitHub runs the tests, builds the container (`Dockerfile`) and
deploys it (`.github/workflows/deploy.yml`). A pull request only runs the tests.
The one-time setup is described in the hub repo: `deploy/GO_ONLINE.md`.

Online, the app starts with `python -m nutrition.serve`. That is the same app
plus one safeguard: a tab left alone for 20 minutes (`IDLE_MINUTES`) moves to a
small "Paused" page, so a forgotten tab doesn't keep the server running. Any
key, a tap, or coming back to the tab brings you back, and meanwhile it shows a
fact from your own log, as a game's loading screen would. Such a line also shows
while a page loads again after you were away ("Respawning…"). On your PC nothing changes: `run.bat` works as before.

Now and then Google's sign-in trips while it renews itself ("There was a problem
with your request … Error code 11"). A small script the app leaves in your browser
then opens Today again by itself, up to three times within a few seconds; if that
fails too, a page says so, with a **Try again** button and what is needed to find
out why.

To see what the online version does, open the **Actions** tab of the repo on
GitHub (a red cross means the tests or the deploy failed, and nothing changed
online), or the `nutrition` service in the Cloud Run console (its **Logs** tab
shows what the app printed).

## Project layout

```
nutrition/
├─ nutrition/        the app
│  ├─ main.py        pages and startup
│  ├─ serve.py       startup for the online version (main.py + idle safeguard)
│  ├─ db.py          the data layer: every query lives here
│  ├─ schema.py      the tables, as SQLAlchemy objects
│  ├─ storage.py     where photos are kept (local folder or database)
│  ├─ migrations/    Alembic migrations (run at startup)
│  ├─ importer.py    Open Food Facts / Albert Heijn / Jumbo
│  ├─ shops.py       supermarkets: finding a product, reading its page
│  ├─ planner.py     day grade and Plan-a-day maths
│  ├─ settings.py, foodsearch.py, levers.py, review.py, body.py
│  ├─ assistant.py (the look-ups), chat.py (the conversation), chat_actions.py,
│  │  chat_simple.py (simple messages without AI),
│  │  chat_history.py (conversations kept for a day)
│  ├─ cards.py       Pattern of the day: written by Claude at most once a day
│  ├─ garmin.py (Garmin's Personal API), garmin_sync.py (fetching and storing the watch's records)
│  ├─ daytypes.py, experiments.py, mealtimes.py, backup.py, clock.py (what "today" is)
│  ├─ highlights.py, nutrients.py, ui.py
│  ├─ quick.py       the data for the quick-log page (/quick/), and logging from it
│  ├─ static/        app icons (home-screen install); quick/: the quick-log page and its service worker
│  ├─ core/          config, theme, database plumbing, idle safeguard, log quieting
│  ├─ pages/         home, today, foods, goals, plan, patterns, week, weight, settings, ask (the chat panel), …
│  └─ trends/        the interactive trends page
├─ scripts/          migrate_to_cloud.py
├─ .github/workflows/deploy.yml   tests every PR; deploys every merge to main
├─ Dockerfile        the container Cloud Run runs
├─ tests/            pytest suite
├─ data/             local SQLite + food photos (git-ignored, made on first run)
├─ run.bat           Windows double-click launcher
├─ CLAUDE.md         guide for AI-assisted work on this repo
└─ pyproject.toml    editable install (pip install -e .[dev])
```
