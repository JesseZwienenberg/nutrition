# CLAUDE.md: working on nutrition

A personal NiceGUI nutrition tracker: a food library with photos, a daily log, meals, goals,
trends and a day planner. **Jesse sees it as "Healthbar"** (20 December 2026: with Garmin
coming it is more than food): `theme.APP_NAME` in the header, the manifest, the tab title
and the quick page; the code, repo, package and server stay `nutrition`. One user (Jesse), Windows + PyCharm locally, later hosted with
Postgres (Neon). Sibling apps: `hub` (launcher) and `padel`; keep the three consistent.
README.md has the user-facing story. CHAT_WISHES.md has what Jesse wants from the chat:
read it before changing the chat, and add a new wish there in the PR that builds it.
CHAT_PLAN.md has the order of work on the chat and how far it is.

## Folder map

```
nutrition/main.py        every page route (@page: one DB connection per page); startup, ui.run
nutrition/serve.py       online entry point (the container's CMD): idle.install(), then main.main()
nutrition/db.py          NutritionDB: ALL queries and writes, hand-written SQL     no UI
nutrition/schema.py      the current tables as SQLAlchemy Core objects (for Alembic and tests)
nutrition/migrations/    Alembic: env.py, baseline.py (frozen 0001 schema), versions/
nutrition/legacy.py      one-time completion of pre-Alembic SQLite files           do not extend
nutrition/storage.py     photo backends (local folder / database) + shrink()
nutrition/photo_crop.py  crop (and turn, quarters to the right) a food's photo on the server
                         (Pillow) + the crop dialog; a web photo the server can't download is
                         cropped from the browser's copy. A photo just picked in a form is cropped
                         there too (open_crop_picked): written like an upload, kept only on Save
nutrition/importer.py    Open Food Facts, Albert Heijn, Jumbo; never raises        no DB, no UI
nutrition/shops.py       supermarkets: which one he names, finding a product in Checkjebon's
                         open list, reading the label/photo/price on its page        no DB, no UI
nutrition/nutrients.py   NUTRIENTS: the single list of what is tracked
nutrition/planner.py     day grade and Plan-a-day maths                             pure
nutrition/clock.py       what "today" is (the "day ends at" setting)                pure
nutrition/portions.py    grams <-> portions without rounding drift                  pure
nutrition/mealchoice.py  a meal with choices per ingredient: picks, a portion, what to log  pure
nutrition/settings.py    app settings (theme, grade formula) in the settings table  uses db
nutrition/foodsearch.py  ranking foods for what was typed                           pure
nutrition/levers.py      which foods move the day grade                             pure
nutrition/review.py      the weekly review                                          pure
nutrition/body.py        weight trend and energy-use estimate                       pure
nutrition/scalejumps.py  why the scale jumped: how much can be body mass, the day before against his usual,
                         and the morning after a day high or low in salt, carbs, calories   pure
nutrition/usualmeals.py  foods he logs together again and again around a time of day: sittings, sets that
                         come back, what of them is still to log today   pure
nutrition/mealtimes.py   when you eat: calories by hour and part of the day        pure
nutrition/alcoholcurve.py  the night after a drink: the watch's HRV and resting heart rate per glass  pure
nutrition/bloodalcohol.py  how much alcohol is still in his blood, in promille: Watson body water ->
                         Widmark r, a stomach that food slows, a liver with Michaelis-Menten
                         kinetics (so first-pass metabolism falls out), a band   pure
nutrition/assistant.py   read-only look-ups the assistant may call                 uses db
nutrition/chat.py        the conversation with Claude (tool loop, monthly budget)   uses db, no UI
nutrition/chat_simple.py   a simple message ("nog banaan", "3 pannenkoeken gisteren") read without AI: a card, or None and then Claude answers  uses db, no UI
nutrition/chat_actions.py  what the assistant may propose (log foods, a new food, changes, a meal); no writes
nutrition/labels.py      a photo of a label -> food values, one call (Read a label)  uses db, no UI
nutrition/estimates.py   values of a food not in the library, from Balanced/Best     uses db, no UI
nutrition/newfood.py     the add sheet's "Let Claude fill it in": fill_in (no writes), add  uses db, no UI
nutrition/scan.py        a scanned barcode -> the form's values: Open Food Facts, else AH's label by that
                         barcode (importer.ah_by_barcode), else Claude's estimate (newfood.fill_in)  uses db, no UI
nutrition/chat_history.py  the chat's conversations kept for a day: as JSON without photos  pure
nutrition/chat_photos.py   the photos in a conversation: which go along, numbered, which food gets which  pure
nutrition/voice.py       a spoken question tidied (misheard words, punctuation) by Fast; never raises  uses db, no UI
nutrition/photopick.py   a food's photo online (find: the page its values come from (page_photo) + Open Food Facts + Openverse/Commons, search_terms), Claude's pick + crop, prepare, auto_photo (a scanned food: first Jumbo's own photo, `jumbo_photo`, only when its file name has the barcode); time limits TERMS/SEARCH/PICK/PAGE_SECONDS  uses db, no UI
nutrition/cards.py       AI cards (pattern, weekly, evening, notes): at most one call per card per day  uses db, no UI
nutrition/daytypes.py    kinds of day: the labels on offer and the comparison
nutrition/experiments.py a change against its baseline: means, Welch intervals      pure
nutrition/checkup.py     the library check on Foods: values that don't add up, duplicates  pure
nutrition/backup.py      copy a whole database into another; export_file for Settings. Photos in the
                         source's own food_photos are read PHOTO_BATCH at a time and copied as
                         stored, never shrunk again: that took 2 minutes of Cloud Run's one CPU and
                         the app answered "Rate exceeded" meanwhile (19 December)
nutrition/autobackup.py  once a week that copy to a private bucket in his Google Cloud Storage; never raises  uses db, no UI
nutrition/day_notes.py   the note per day
nutrition/logo.py        the logo: three hearts, the last half full, mint on the dark tile; svg() for
                         the header badge (theme.logo). scripts/make_icons.py draws static/'s icons
                         from it: change the logo there, run the script, commit the PNGs   pure
nutrition/garmin.py      Garmin's Personal API: key -> token, four endpoints, what is read from a record  no DB, no UI
nutrition/fit.py         an activity file (FIT) as the watch wrote it, own fields of watch apps included; everything not asked for is stepped over   pure
nutrition/reps.py        the reps his own watch app RepCounter saves in that file (rep_pace, total_reps, average_rep_pace)   pure
nutrition/garmin_sync.py the watch's records fetched and stored: when, from which day, the state  uses db, no UI
nutrition/findings.py    the watch against food and training as plain data, for the chat and the Pattern card  uses db, no UI
nutrition/health.py      a line with the number of the moment per health page, for Health and Home   pure
nutrition/sleep.py       the Sleep page's sums: averages, clock times across midnight, stages, a moving average  pure
nutrition/foodsleep.py   food against sleep: a late last bite and the night, a short night and the next day's food  pure
nutrition/trainingfood.py  food against training: eating back, a rest day after training, fuel before a session  pure
nutrition/activities.py  the Activities page's sums: per sport, side by side, sessions that stand out  pure
nutrition/sportstats.py  one sport in depth, for its own page: the measures per sport, averages, change, per week  pure
nutrition/nightafter.py  the night after a sport, and after late against early training: groups, intervals  pure
nutrition/workoutrating.py  how a workout went, in one tap: which workouts are asked about, the words  pure
nutrition/stamina.py     Garmin's Body Battery as rows that add up, for Home's stamina bar  pure
nutrition/buffs.py       what of last night is with him today (short night, late last bite, …) and what it
                         usually does to his stamina, for the labels under Home's stamina bar  pure
nutrition/monthly.py     the month in review: a month's facts against the month before, and the
                         check that every number in the review is one of them        uses db, no UI
nutrition/sevendays.py   the last seven days against the 30 before: averages, higher/lower/as usual  pure
nutrition/static/        app icons; main.py serves them and /manifest.webmanifest
nutrition/static/quick/  the quick-log page (/quick/): html, css, js, service worker   no NiceGUI
nutrition/quick.py       the quick page's data and logging (/api/quick/...)       uses db, no UI
nutrition/highlights.py  home-page highlights                                       uses db
nutrition/backlog.py     the back gesture's log from the phone, as text (Settings > Diagnostics)  pure
nutrition/ui.py          shared widgets (food_thumb, pickers, bars) and formatters
nutrition/core/config.py paths and env vars (NUTRITION_DATA, DATABASE_URL, NUTRITION_PHOTOS)
                         (main.py also reads NUTRITION_PORT and NUTRITION_RECONNECT_SECONDS; chat.py reads
                         ANTHROPIC_API_KEY, NUTRITION_ASSISTANT_MODEL, NUTRITION_ASSISTANT_BUDGET;
                         garmin.py reads GARMIN_PERSONAL_API_KEY)
nutrition/core/db.py     Database wrapper (engine, ?-placeholders, dict rows) + Alembic runner
nutrition/core/idle.py   online only (IDLE_MINUTES): idle tab -> /paused; lost connection -> reload
nutrition/core/signin.py online only: a service worker (static/signin-sw.js) every page is loaded through: Google's
                         "Error code 11" page -> Home again (at once, after 2 s, after 5 s), then a page saying what it saw
nutrition/tips.py        the tips on the pause screen (/paused) and the "Respawning…" card over a page that loads
                         again: facts from TrendData, worked out by Home, kept in
                         the browser and picked there, so that neither asks the server anything   pure
nutrition/core/timing.py timing logs (setting timing_logs, Settings -> Diagnostics): page, chat,
                         slow queries, new connections, blocked event loop; one 'timing ...' line each
nutrition/core/theme.py  palette, CSS (ph- classes), page_shell, cards, buttons
nutrition/pages/*.py     one page each, exposing render(db, ...)
nutrition/trends/        the Trends page, split into sections; data.py loads TrendData once
scripts/migrate_to_cloud.py   local SQLite + photos -> another database (thin: nutrition/backup.py)
Dockerfile, .dockerignore     the Cloud Run container (python -m nutrition.serve, port 8080)
.github/workflows/deploy.yml  PR: tests, as two jobs side by side (SQLite: every test; Postgres: those that
                         open a database), each over the runner's cores. Merge to main: deploy (tests again only
                         when main is not exactly what its PR was tested on). Text alone (*.md) runs nothing
.github/workflows/chat-bench.yml  the chat bench in Actions (secret CHAT_BENCH_API_KEY): by hand only, never by itself
bench/                   the chat bench: situations from CHAT_WISHES.md sent to the REAL model and scored by code
                         (library.py: a made-up Dutch library; cases.py; run.py: `python -m bench.run --model fast`).
                         Costs money, never in pytest: about 10 cents a run (`--only` the cases a change is about;
                         `--max-cost`), more only after asking Jesse. A chat change starts with a case here that fails.
tests/                   see "Run and test"
```

## Run and test

```bat
pip install -e .[dev]
python -m nutrition.main    :: http://localhost:8080  (NUTRITION_PORT)
pytest -n auto              :: all tests, over every core (pytest-xdist); plain pytest: one by one
```

`set TEST_POSTGRES_URL=postgresql://…/scratch_db` then `pytest` runs **every** test on Postgres
as well (the `data_dir` fixture is parametrised; the scratch database is wiped before each
test; with `-n` each worker wipes its own, `scratch_db_gw0` …, made next to it).
`set TEST_BACKEND=postgres` runs only the Postgres half (the tests that use `data_dir`),
`sqlite` only the SQLite half; CI runs the two as separate jobs. A new test that opens a
database must do so through `data_dir` (or `db`, `seeded`, `reopen`), or the Postgres job
skips it. Do this for any change to `db.py`, `schema.py` or a migration. Tests never touch `data/`
and never use the network (`conftest.py` blocks `requests`; mock it per test).

What the tests are:

- `tests/scenario.py` builds one small history (foods, a product with variations, meals, a
  log with overrides and planned entries, saved plans). `seeded` fixture = db + ids.
- `tests/test_snapshot.py` calls every read query on that scenario and compares a fingerprint
  of each result with `tests/golden/snapshot.json`, which was generated from the original
  SQLite-only code. A failure names the query and prints what it returns now. If you changed
  that query on purpose: `set UPDATE_GOLDEN=1`, run that test, and check that only the
  queries you meant to change got a new fingerprint.
- `tests/test_db.py` write flows; `test_history.py` changes from a day on (food versions);
  `test_migrations.py`; `test_storage.py`; `test_importer.py`;
  `test_migrate_to_cloud.py`; `test_pages.py` opens every page (NiceGUI `user` fixture);
  `test_idle.py` the online idle safeguard; `test_round_trips.py` query counts per page.
- Pure logic has a file each: `test_planner.py`, `test_foodsearch.py`, `test_levers.py`,
  `test_review.py`, `test_body.py`, `test_mealtimes.py`, `test_daytypes.py`, `test_experiments.py`, `test_trend_stats.py`, `test_highlights.py`,
  `test_settings.py`, `test_assistant.py`, `test_chat.py`, `test_labels.py`, `test_plate.py`, `test_estimates.py`, `test_cards.py`, `test_relative_goals.py`, `test_backup.py`; `test_theme.py` (both palettes, charts),
  `test_accessibility.py` (button names, alt text), `test_install.py` (manifest, icons),
  `test_today_grade.py` (the grade on Today, the totals pages and in the Diary: the same at any time, planned foods, its look early in the day, a previewed food),
  `test_quick.py` (the quick page's routes and data), `test_quick_js.py` (its JS, with node), `test_back_home.py` (the back gesture's way Home and its log, with node), `test_chat_enter.py` (the chat box's Enter key, with node), `test_chat_voice.py` (the microphone's
  words in the box while he speaks, "log" heard as "nog", 4 quiet seconds, 8 before the first word, Android's repeated results, a stuck Chrome; with node and a fake speech recognition), `test_voice.py` (tidying what was heard), `test_chat_history.py` (conversations kept for a day), `test_photo_search.py` (photos online: Openverse/Commons, search terms, `find`, the chat card's photo), `test_page_photo.py` (values read on a web page: that page's own photo first for the pick), `test_jumbo_photo.py` (a scanned food's photo from Jumbo by its barcode, else the web), `test_bench.py` (the chat bench's plumbing, scripted), `test_chat_cheaper.py` (the prompt cache, one search, the card as the answer, the same values twice), `test_chat_card.py` (vandaag, already added, a card per day, pieces, a line to remember, the line above a card saying what the card says), `test_chat_after_add.py` (the card before its estimate, in groups side by side, the range, sizes, after Add, the day scrolled to the new lines, a photo afterwards), `test_chat_getting_in.py` (the box on Today, shortcuts, change with the chat, a card instead of an entry), `test_chat_keyboard.py` (the panel above the phone's keyboard, with node), `test_chat_strongest.py` (the strongest model for one message), `test_chat_unread.py` (the chat button while the chat is put away: a spinner while it answers and its card's values are estimated, then a dot, also on the page he moved to), `test_chat_simple.py` (simple messages without AI, also every situation of the chat bench), `test_chat_shop.py` (a new food from a shop's page: its photo, price and package size), `test_chat_ah.py` (AH's nutrient codes, Import product, AH's range first when he names AH), `test_chat_jumbo.py` (Jumbo's page when web search found it: label, photo, price and package; the brand; names without the shop), `test_shops.py` (the open list, every shop's page in its own shape, a shop's product in the chat without a search), `test_chat_photos.py` (a product and its label, a photo after the card, Send waiting for uploads), `test_chat_variation.py` (a new food from the chat as a variation of one of his products), `test_join_product.py` ("Make it a variation of…" on a food's page), `test_ingredient_portions.py` (Customize ingredients: each one in grams or its own portions, the rows not drawn again while he types), `test_alcoholcurve.py` (the night after a drink: which evening a night belongs to, the groups, the intervals, the Alcohol page with and without a watch), `test_bloodalcohol.py` (the promille in his blood: Watson and r, the curve against what the drinking experiments measured, that the body loses beta an hour, food lowering and delaying the peak, the band, drinks without a time, the nights with times, the page), `test_monthly.py` (the month in review: the facts, every number one of them, once a month by Best, the page), `test_body_page.py` (the Body page: the last seven days against the 30 before, what the watch recorded in a range, the last bite, burned and eaten per day), `test_garmin.py` (the watch: key and token, the endpoints, the parsers, the tables, when it syncs, the Settings card, workouts on Today), `test_meal_choices.py` (a meal with choices per ingredient: the builder, picking a kind on Today and a food's page, last time's kinds, one or more, what comes along, merging a meal into another), `test_pie_photos.py` (the photos beside a pie on a phone), `test_photo_crop.py` (cropping, turning, a web photo the server can't download), `test_web_photos.py` (photos still on the web: the form and every page keep the app's own copy through the browser).

## Conventions

- **Logic separate from UI.** Pages never run SQL; they call `NutritionDB` methods. A new
  number or query is a method in `db.py` (or pure code in `planner.py`) with a test; the page
  lays it out. Only `main.py`, `ui.py`, `core/theme.py`, `pages/`, `trends/` import NiceGUI.
- **Every schema change goes through Alembic.** No `CREATE TABLE` / `ALTER TABLE` in app code,
  never edit a merged migration or `migrations/baseline.py`. See "Add a migration".
- **SQLite and Postgres must both work.** SQL in `db.py` is plain text with `?` placeholders,
  run through `self.db.query / query_one / execute / insert`. Stick to SQL both accept; see
  Pitfalls for the differences that have already bitten.
- **Rows are dicts**, flags are `0/1` integers (not booleans), days are ISO date strings,
  `created_at` is a UTC `'YYYY-MM-DD HH:MM:SS'` string that Python fills in (`_now()`).
- **Several statements that belong together** go in a method decorated with `@_atomic` (one
  transaction, one commit: it matters over the internet).
- **Photos go through `storage.photos`** (`save`, `read`, `exists`). One exception: the food
  form (`pages/library.py`) writes an upload into `config.IMAGES_DIR` so it can be previewed,
  and `upsert_food` then calls `storage.photos.adopt(name)`, which copies it into the database
  backend. `foods.image_path` holds a photo name or, when a download failed, the remote URL.
- **Nutrients**: per 100 g/ml on foods; an entry is a food + grams. Adding one to
  `nutrients.NUTRIENTS` flows through forms, totals, goals and charts, but it also adds a
  column to four tables, so it needs a migration.
- **Salt and sodium are one value (22 December).** 1 g salt = 400 mg sodium
  (`nutrients.salt_and_sodium`: sodium follows salt, salt follows sodium only when there
  is no salt). `upsert_food` keeps to it whatever hands over the food; in an update the
  one that changed counts, and when neither did, two that differ stay. Those
  (`nutrients.salt_differs`: more than rounding) are for Jesse: "Salt and sodium differ"
  on Foods (`db.salt_to_check`, `library._salt_check`), where a tap says which is right
  (`db.settle_salt`, every day). One entry's own values follow salt, the only box there.
  Migration 0020 did the same once for what was saved, left the ones that differ alone,
  and kept every old value in `settings` (`salt_sodium_before_0020`; its downgrade puts
  them back). Tests: `tests/test_salt_sodium.py`.
- **Earlier versions of a food.** Saving a change to a food's nutrients or price, or to
  a meal's recipe, either changes every day (`upsert_food(data, id)`, `save_meal(...)`:
  a mistake fixed) or only from a day on (`from_day=`; the food form and meal builder
  ask which when `db.earlier_days` > 0). From a day on, `_freeze_before` makes an
  archived copy with `version_of` = the food and moves the earlier days' entries onto
  it (meals that use the food get a copy too). So an entry's `food_id` can be a
  version: its *values* are the version's, but it *counts as* the food. Queries that
  count or group per food map it back: `COALESCE(f.version_of, f.id)` in SQL,
  `base_id` on `entries_for_day/range` rows, `base_food(row)` in Python
  (`expanded_entries` rows already have the food's id). Look up values by the
  entry's own `food_id`; count, group and link by the base. A new per-food query
  must do the same. Editing a food also recalculates its meals at once
  (`_refresh_meals_with`); `stale` is only left on meals from before that.
- **Choices per meal ingredient (19 December).** `meal_choices` (migration 0017) holds
  other foods a meal's ingredient can be when the meal is logged ("wit brood" for
  "volkoren"), each with grams for the whole recipe, keyed by `meal_components.id`.
  `save_meal` takes them as `choices` on a component and rewrites them with the recipe
  (a component without the key has none; `recompute_meal` passes them on). They never
  change the meal's own values, which stay the recipe's. `db.meal_slots` gives whole
  rows to pick from, `db.last_meal_parts` what the last eaten entry held;
  `mealchoice` (pure) does the rest: option 0 is the recipe's own food, a portion is
  what the picked kinds weigh (so switching keeps the count of portions, not the
  grams), and picks other than the recipe are logged as the entry's own ingredient
  amounts (`add_entry_with_components`), the recipe itself as a plain entry.
  `ui.meal_picks` draws the buttons (updated in place, no refresh) for the add sheet
  on Today and "Log today" on a food's page; `ui.portion_inputs` takes a function for
  a portion that changes. The quick page, the chat and Plan a day log the recipe.
  **One or more, extras, merging (19 December).** `meal_components.multi` (migration
  0018): pick one or more of an ingredient's options; `picks` is a list of option
  indexes per slot (`mealchoice.chosen` makes any input usable, `mealchoice.toggle`
  taps; a slot always keeps one). `meal_extras` (component, `option_food_id`, food,
  grams): what comes along whenever that option (the ingredient's own food or a
  choice) is picked, boter with hagelslag; `mealchoice.picked` puts it after its
  option and adds up a food that comes twice. `is_recipe` compares the picked parts
  with the recipe, so an extra on option 0 is logged with components. Both are
  saved only for an ingredient with choices. `db.merge_into(meal, into)` (the
  "Merge into…" button on a meal's page) makes a meal and its versions versions of
  another (`version_of`, archived, out of its product): its entries are untouched,
  so they keep their values and name and count as the other everywhere a query maps
  versions. **Foods merge the same way (30 December):** `_swap_in_meals` first puts the
  kept food in every library meal that has the other (ingredient, choice, extra), with
  `save_meal(from_day=_AFTER_ALL_DAYS)`, so everything logged of those meals keeps its
  values; experiments follow the kept one and `food_by_product_id` finds it by the merged
  one's barcode. Tests: `tests/test_merge_foods.py`. `last_meal_parts` falls back to the recipe of the last entry's food, so
  a merged meal's last log gives its kinds.
  **Tweaked is only for changes by hand (25 December).** Picks are logged as an entry's
  own amounts too, so `customized` on a row does not mean he changed something:
  `db.picked_servings(rows)` (two queries, none without a customized row) has the ones
  that are only picks, with the grams of one portion of them, worked out by
  `mealchoice.picks_of` from the amounts and the meal as it is now; nothing is stored.
  Today's TWEAKED and portion count and Plan a day's (`as_picked`) use it. An entry
  from before a recipe was corrected for every day no longer matches, so it shows as
  tweaked.
  **On the meal's page (25 December)** `food_detail._ingredients_section` shows the
  recipe to read, from `db.meal_slots`: the amounts as typed (the whole recipe), "or" /
  "and/or" its choices, "with" what comes along, and above them the name he gave an
  ingredient with choices ("Brood", "Beleg"; `meal_components.label`, migration 0025,
  "" for none, saved only with choices like `multi`; `ui.meal_picks` shows it above
  the buttons in the same small grey, "Beleg · one or more", Jesse's pick of three). What the builder can hold per
  ingredient must show there too. Tests: `tests/test_meal_page.py`.
- **Theme.** Colours and CSS live in `core/theme.py` (`theme.PRIMARY`, `MUTED`, `LINE`, …;
  `ph-card`, `ph-grid`, `ph-muted`, `ph-lift` classes). Pages start with `theme.page_shell(...)`
  and use `theme.card`, `link_card`, `big_button`, `auto_grid` and the widgets in `ui.py`.
  The look is "Graphite" (December 2026; the design brief in the Claude project has
  the mockups and what is still to restyle): flat page, hairline cards (18 px corners,
  no shadows), Geist for text and Geist Mono for numbers (`ph-num`), mint as the one
  accent on near-black, a deep green on white in the light palette.
- **Light and dark.** There are two palettes (`theme.LIGHT`, `theme.DARK`); the neutral
  constants (`theme.INK`, `SURFACE`, `MUTED`, `LINE`, `TRACK`, `PRIMARY`, `PRIMARY_SOFT`,
  `NOTE`, …) are CSS variables, so a page that uses them works in both. Never write a
  literal neutral (`#fff`, `white` as a background, `#1c2321`, `grey`): use the constant.
  The signal colours (`ACCENT`, `BLUE`, `PURPLE`, `BERRY`, `GOOD`, `GOOD_LIGHT`, `WARN`,
  `CAUTION`) and each nutrient's colour (`nutrients.py`) are variables as well: deeper
  on white, lighter on dark so they can be read as text on a card. So never do hex
  arithmetic on one (`theme.rgba` is fine) and never write `white` on one: text on
  `PRIMARY` is `theme.ON_PRIMARY`, on a signal or nutrient colour `theme.ON_SIGNAL`
  (dark in the dark palette, white in the light one), on `CAUTION` `ON_CAUTION`.
  Quasar's own white on primary, accent, positive and negative (`bg-primary text-white`:
  a default `ui.button`, a chip) is turned by rules in `@layer theme`;
  `tests/test_theme.py` checks the contrast of both palettes. For a see-through colour use
  `theme.rgba(theme.LINE, .5)`. Charts are `ui.echart(...)`, which is `theme.Chart`: it
  swaps the variables for real colours, because a canvas cannot read them. Check a new
  page in both (`/settings` → Appearance).
- **Today's summary card** (`today._day_strip`, phones, under the week strip): eaten
  against the goal with the calories left or over under it, the grade, protein/carbs/fat
  each with grams against its goal and a bar filled towards it (`_strip_macro`; full at
  or past the goal; Jesse found one bar of calorie shares confusing, 20 December), and early in the day
  "Still to come" (`today.still_to_come` -> `planner.short_of`: what is under its healthy
  range with what is missing up to it, costliest first, calories left out). The bars and
  "Still to come" take `db.goals()` as they are, so a goal set as a share of calories
  counts at the calorie goal; only the grade converts it at the day's kcal (Jesse,
  20 December: a goal that moved with what he ate made the bars meaningless).
- **Today's week strip** (`today._week_strip`, phones) costs one query
  (`daily_totals_range`) and shares `db.goals()` with the summary under it;
  `today.week_days` says which seven days. Days not fully logged get no dot.
- **Today shows the logged foods as a list or as cards** (`today_view` setting, the
  switch on the page; list is the default). `entry_row` and `entry_tile` in
  `pages/today.py` must stay each other's equal: same taps, same marks (`entry-<id>`,
  `just-added`, `add-planned`), so a feature added to one goes into the other.
- **Usual meals on Today (25 December)** (`usualmeals.py`, pure; `today._usual_meals`):
  sets of two or more foods that came back in sittings around this time of day
  (`NEAR_HOURS`) in the last `LOOK_BACK_DAYS`, at most `MOST`, only on today's own
  page. Add copies the entries of the last time (`db.copy_entries_to_day`), so
  amounts and ingredient tweaks come along; Undo takes them out (`show_added`, shared
  with the chat). Variations of a product are one food. An entry without a time is
  never used. The history is one query when the page opens
  (`db.eaten_with_time`), plus one for "Not now" (`usual_meals_away`); `draw(rows)`
  is called by `eaten` with the rows it has, so a tap costs no extra query. A handler
  that clears the card first works inside `holder`: the tapped button is gone by then.
  Tests: `tests/test_usualmeals.py`.
- **The app opens on the quick page (30 December)** (`main.MANIFEST` `start_url`; Home
  before that), so Jesse can log while the server starts; its bar goes on to the other
  pages. `HOME` in `static/signin-sw.js` is still Home. The manifest's `id` stays
  "/today", its first id: with
  another one a phone takes it for another app and never updates. Home's + on phones is
  `today.add_from_home`: the same add sheet, then Today at the new lines with an Undo
  (`ask.leave_just_added`, as after a chat card). Tests: `tests/test_home_add.py`.
- **The Diary has the same kind of switch** (`diary_view`: "cards", the default, or
  "days"): `diary._draw_day` is a card of photo tiles, `diary._draw_row` one row per
  day (grade badge, kcal, `ROW_PHOTOS` small photos and "+3"; a tap opens the day).
  Switching clears the feed and loads it again from where it started.
- **Goals** (`pages/goals.py`): per nutrient a range bar (`range_stops`, pure; hidden
  when the five numbers are not in order) over the five boxes in one row. The boxes
  have no label inside (too narrow): the word is under each, the full name in its
  `aria-label`. The unit choice ("Set in") and the grams line stay.
- **Headline numbers and time ranges** (Alcohol, Patterns): `ui.stat_grid()` with
  `ui.stat(label, value, unit)` (the unit small beside the number, so it never wraps:
  "11,310 kcal" broke over two lines on Jesse's phone, 20 December) and
  `ui.range_picker(...)`, one segmented row that never wraps (marks `range-7` …
  `range-all`). Check such a page with long real numbers, not a demo's short ones.
- **Most eaten on Patterns (28 December)** counts by times, grams or portions
  (`patterns._MEASURES`, a switch on the card, Times first) and ranks by what it shows.
  `db.consumption_counts` gives all three from one query, so a tap asks nothing; which
  ingredients a meal already explains (`_dedupe_meal_products`) always goes by times.
  Tests: `tests/test_most_eaten.py`.
- **The Settings page (27 December)** (`pages/settings.py`) is a list of topics
  (`TOPICS`), each a page at `/settings/<key>`; an unknown key gives the list. A new
  setting goes in the topic it belongs to, and a link to a setting goes to its topic.
  The list shows the last Garmin sync and the last backup (`_state`, one query each,
  at most). A page that shows the last sync hangs its redraw on the client as
  `ph_garmin_synced`, which `ui.garmin_in_background` calls when its sync is done.
- **Settings** are key/value text in the `settings` table, read through `settings.get` /
  `get_all` (cached 30 s) and declared in `settings.CHOICES`. The page wrapper in `main.py`
  applies them on every page: `theme.apply_theme(...)` and `planner.set_formula(...)`.
- **The day grade has two formulas** (`planner.set_formula("classic" | "v2")`, default
  classic). A change to how the grade is computed must keep classic exactly as it is.
  **One number whatever the time:** a day is graded on what is logged, as if nothing
  more is eaten. (v2 was milder until 20:00; Jesse found the same food with two grades
  confusing, 16 December.) Only the look depends on the time: `ui.day_is_early`,
  `ui.grade_look` (a low grade early in the day is a grey "so far", unless
  `DayGrade.at_best` says there is already too much of something; the Diary's badge
  uses it too) and `ui.grade_summary`, which Today and the totals pages
  (`pages/insights.py`) share; the totals pages ask it for `costs=True`: a row
  with a bar per nutrient that costs points, grey with "still to come" for what
  is short early in the day. `ui.threshold_bar(..., early=)` (totals pages,
  Plan a day, Patterns) is made to be read at a glance (Jesse, 19 December): a
  chip with the zone in a word (`ui.goal_zone`, `ZONE_WORDS`), the number in the
  zone's colour when out of range, and only the band the value is in lit; with
  `early` a short value is a grey "Still to come" with a hollow dot. Its colours
  are its own (low is yellow, too low red), not `_zone_color`'s. `ui.grade_change` is "3.4 → 4.9 (+1.5)": the planned
  foods on Today, a previewed food on the totals pages. There the grade card
  follows the preview too (`after=`, `ui.grade_preview`: the change, and each cost
  row's points before → after, 19 December); the page loads every variation
  (`foods(include_variations=True)`), so the preview's Variation choice costs no
  query.
- **Goals can be relative to energy.** `goals.unit` is "g" (per day, as always),
  "per_1000_kcal" or "pct_energy" (`nutrients.GOAL_UNITS`, `goal_units`, `goal_scale`).
  `db.goals()` always hands out thresholds in the nutrient's own unit: a relative goal
  converted at the calorie goal's ideal (`at_kcal`), its own numbers in `stored`. Where
  one day (or an average day) is judged, pass the goals through
  `planner.day_goals(goals, totals)` or `planner.goals_for(goals, kcal)`; Trends has
  `td.goal_on(key, day)` and `td.goal_at(key, kcal)`. `day_grade`, `nutrient_penalties`
  and `total_penalty` do it themselves. Today's summary card is the exception: its bars
  and "Still to come" are at the calorie goal (see above). Goals in "g" come back as the same dicts, so
  nothing changes for them.
- **`log_entries.eaten_at`** is the local time of day ("HH:MM") an entry was eaten, or
  NULL when not known. `add_entry` fills it in only for something logged on today's
  date; entries added to another day, planned entries and everything from before
  migration 0007 have none. Moving one to any day but today takes its time off
  (`move_entry_to_day`, Jesse, 25 December); he can still fill one in by hand. Never invent one (not from `created_at` either: that is when
  it was typed in). Analyses use the timed entries and say what share they cover
  (`mealtimes.summarize`).
- **`log_entries.photo` is his own photo of one entry (31 December)**: he logs a food
  from his library with a photo of it, and only that entry shows it ("" is the food's
  picture). `entries_for_day/range` and `planned_entries` give what to show as
  `image_path` and the food's own picture as `food_photo`: whatever stands for the food
  (a pie, a total per food) uses `food_photo`. A copy of an entry does not take the photo
  along, a move and an Undo do, and `backup` copies these photos too: a new place that
  holds a photo name must be in `backup._referenced_photos`. In the chat `photo_number`
  is asked for library foods as well; `chat_photos.hand_out` puts the photo on the line
  (not one that several lines share), `apply` saves it (`entry_photo` ->
  `db.set_entry_photo`). A photo sent after Add asks "Just this once" or "Always" (the
  food's own picture). Its dialog on Today has "Usual photo". Tests:
  `tests/test_entry_photo.py`.
- **"Today" comes from `clock.py`.** `clock.today()` / `today_iso()` (also as
  `db.today_iso`), never `date.today()`: with the "day ends at" setting (`day_end`,
  applied by the page wrapper like the grade formula) 00:30 can still be the day
  before. A clock time compared within a day goes through `clock.day_hours` (00:30 is
  24.5 when the day ends at 04:00): the evening card, the grade's look before 20:00,
  first/last meal in `mealtimes`. Tests reset it to midnight (`conftest`).
  **A time is asked with `ui.time_input` (28 December)**, never `type=time`: a phone's
  own clock keeps the time to itself until "Set", so Jesse's tap on Save only closed it.
  Its clock (`.ph-clock`) is in the page and every tap is in the box at once; an hour
  picked on an empty clock is that hour, on the hour. Tests: `tests/test_today_view.py`.
- **Statistics skip days marked "not fully logged".** `db.daily_totals_range` leaves them
  out unless `include_partial=True` (the calendar and the Diary want every day).
- **Health (25 December)** (`pages/health.py`, `/health`) is only the way in to the five
  pages in `theme.HEALTH` (Sleep, Activities, Body, Weight, Alcohol), which stay
  separate pages with their own addresses (Jesse). They are in neither `_NAV` nor
  `_MORE`: `page_shell` draws `health_switch` at their top and lights Health in both
  bars. `health.lines` (pure) makes one line per page and Home's card draws the same
  lines (`home_rows`, each its own link); four queries on either page. The numbers show
  and never judge, and unknown is None, never 0. A new health page: an entry in
  `theme.HEALTH` and a line in `health.py`. Tests: `tests/test_health_page.py`.
- **Health and stamina on Home (26 December)** (`pages/home_bars.py`): two bars above
  everything (on a phone by `order:-2` in `.ph-home`). Health is today's day grade out of
  100 (28 December: only this bar and what its tap shows, `_health_points`; every other
  grade in the app stays out of 10, Jesse), with `ui.grade_look`'s colour, so the Today card has no grade but the calories left. Stamina
  is Garmin's Body Battery as Garmin gives it, never an estimate of the app's own:
  `garmin.battery_details` reads it into `garmin_days.bb_*` and `bb_events`, and
  `stamina.parts` makes rows that add up from the level at midnight to the latest one
  (what the events don't explain is "Rest of the day"). Today without a level is "–",
  never yesterday's; no level in seven days is no bar.
  **The hit (28 December):** `home_bars._HIT` keeps the health last shown in the
  browser (`ph-health-seen`) and drains the lost piece once, slowly (2 s still, 2.5 s
  draining: at 1.3 s in all Jesse missed it); no query, no hit on a new day.
  **Buffs and debuffs (28 December)** under stamina: `buffs.active` (pure; five more
  queries, one when last night is not in yet) says what of last night is with him and
  compares his days after it with the others (`nightafter.compare`). Buff or debuff is
  never the app's opinion: `Effect.direction` is his own stamina, clearly different, on
  `MIN_FOR_ARROW` days a side. A new one is an entry in `_EFFECTS` and an icon in
  `home_bars.EFFECT_ICONS`. Tests: `tests/test_buffs.py`. Without them the two bars
  cost Home one query (`db.battery_days`); what a tap opens is asked at the first tap. Tests:
  `tests/test_home_bars.py`.
- **Navigation** is `theme._NAV` (top bar on wide screens), `theme._TABS` and `_MORE`
  (bottom bar below 600 px). A new page goes in `_NAV` or `_MORE`, or both.
- **Icon-only buttons and photos.** `ui.button` is `theme.Button`, which names an
  icon-only button for screen readers from `theme.ICON_LABELS`; give your own
  `aria-label` in `.props(...)` when the default ("Close", "Next", …) is too vague.
  `ui.image` gets an empty alt text. `tests/test_accessibility.py` checks every page.
- **The chat is a panel, not a page.** (What Jesse wants from it: `CHAT_WISHES.md`;
  keep that list up to date.) `pages/ask.install(db)` is called by the page
  wrapper in `main.py` for every page: a round button and a fixed panel (`.ph-chat-fab`,
  `.ph-chat`). The conversation lives in `app.storage.tab` (server memory per browser
  tab), so it survives moving between pages and nothing else; it is only reachable once
  the client is connected, i.e. in event handlers or after `await client.connected()`.
  An answer is written to that store before the page is touched, because the user may
  have moved on while waiting. The chat is told the page it is opened on
  (`chat.where_text` from the address); a page adds what it shows with
  `pages.ask.where(...)` (the food page its food, Trends its range, again on change).
  The microphone never sends: its words go into the question box while he
  speaks, after what is there (`ask._after`). `_VOICE_JS` puts them there with an
  input event, as typing gives, so `box.value` has them too; typing, Send and
  Enter stop it (`window.phVoiceOff`) and leave the box as it is. "Log banaan" is
  often heard as "nog banaan": a "nog" as his first word (where a sentence
  starts) the script always makes "log", also "nog een banaan" (Jesse, 18
  December), and `voice._HIS_WORDS` keeps the tidying off "log". When it has
  stopped ("ph_voice_text", with what was there `before`), `voice.tidy`'s version
  of the spoken part replaces them unless the box changed meanwhile (is he
  speaking again already, then the script gets it: `phVoiceTidied`); he reads it
  and taps Send. `voice.tidy`
  is Fast, thinking off, a forced
  `tidy_question` call: the model only lists misheard words and a sentence; code
  applies the swaps (few, alike, no capitalised word) and takes the sentence only when
  its words equal his. Any trouble leaves the words as heard; cost as `voice` in usage.
  Each conversation is also kept for a day (`chat_conversations`, migration 0016):
  the panel's `keep` writes `chat_history.for_keeping(messages)` (no photos) with
  `db.save_conversation` when it changed since the last draw, under a random key in
  the tab store (`conversation_id`; not a number, SQLite reuses those). Every save
  deletes rows not updated for `CHAT_KEEP_HOURS` (24); `recent_conversations` and
  `get_conversation` never hand out older ones. The history button shows them as a page over the
  chat (`history_page`, `.ph-convs`), and a tap opens one into the tab store; cards keep their state, a new food on one has no photo.
  The button shows how the answer is doing (`show_status`, also in its
  aria-label): while `busy` or `estimating`, a small spinner (`.ph-chat-busy`); an answer that
  comes with the panel put away sets `unread` in the tab store: a dot
  (`.ph-chat-dot`) until the panel opens. `send` keeps on after he leaves the page, so it tells the other
  pages of the same tab (`client.tab_id`, taken when sending) through
  `client.ph_ask_answered`: the open panel there draws the answer, a closed one
  shows the dot. A page opened after the answer shows it from the store (`restore`).
  **An unread answer outlives the tab (29 December).** A phone can open the app as a new
  tab with an empty store, so every answer from Claude also sets the `chat_unread` text
  setting (`ask.set_unread`: the conversation's id and when; nothing after
  `CHAT_KEEP_HOURS`). It goes when he opens the chat (`seen`) or, for a chat that was open
  already, when the browser says that the page is on the screen (`watch`, `_SEEN_JS` ->
  "ph_ask_seen"): an open panel on a phone that put the app away shows nobody anything.
  `install` looks it up with the page (one query on its connection; one of its own after
  the page is up would be another connection), `restore` shows the dot, and `show` opens that
  conversation, not when a page hands the chat words of its own (`from_page`) or a photo.
  Other tabs are told through `client.ph_ask_elsewhere`. Tests: `tests/test_chat_unread.py`.
- **The strongest model for one message (22 December).** The switch under the chat's
  box (`ask.set_strongest`, kept per page like the box's text, off once a message is
  sent) makes `send` call `chat.ask(..., strongest=True)`: `chat.STRONGEST` instead of
  the choice in Settings, no `chat_simple` first, `MAX_TOKENS_STRONGEST`, estimates by
  Best. It always thinks, and the API refuses its thinking back when `system`, `tools`
  or an earlier message changed since (`tool_choice` and cache marks may): so its last
  rounds keep their tools with `tool_choice` none, and it takes no forced tool and no
  `thinking` disabled. A `refusal` is an error with what to do. Never make it a
  default. Tests: `tests/test_chat_strongest.py`.
- **The assistant never writes.** `chat.ask` gives Claude the look-ups in
  `assistant.TOOLS` plus `chat_actions.PROPOSE_LOG` and `PROPOSE_FOOD`. Those only
  validate (`chat_actions.check`, `check_food`) and return a proposal in
  `Reply.proposal` / `Reply.new_food`; the panel shows foods to log with Add and
  Cancel (only Add calls `chat_actions.apply` -> `db.add_entries`), and a new food
  with Check and save, which opens the ordinary food form (`library._food_form`)
  filled in; only its Save writes. A new food from the model is an estimate
  (`is_estimate`) unless it comes from a label the user gave. **Read a label** in the
  food form (`labels.read`) sends a photo with the same tool and checks
  (`check_food(..., for_form=True)`: the name may be missing or known) and only fills the
  form; its model is the `label_model` setting. A `propose_log` item may be a food
  that is not in the library (`name` + `description` instead of `food_id`); its values
  never come from the chat's model: `chat.ask` gets them from `estimates.refine` with
  `chat.estimate_model` (Balanced, Best when the chat is on Best; Fast was too weak),
  checked with `check_food` and `chat_actions.energy_mismatch`, one retry, and no
  proposal when that fails. A `propose_food` with `estimate` true goes the same way
  (a label's values are kept as read). The estimator's tokens count at its own price.
  The panel asks per such item "just this once" (logged
  through `db.add_entries` with a dict: `add_custom_entry`, `is_custom` +
  `is_estimate`) or "into my library" (the food form first). Amounts on the card
  are editable; validate them in Python before `apply`. Photos in the chat
  (`chat.ask(..., photos=[...])`, made by `labels.for_chat`: scaled, plus a small
  `thumb` for the screen, because every redraw sends the photos to the browser
  again) go with their question, and the panel sends them again with follow-ups
  (`last_photos` in the tab store, marked `earlier`) until "New conversation" or
  their cross; the history itself stays text. `chat_photos.going_along`: a new photo
  joins the earlier ones (`MAX_PHOTOS`) until the last card is added or saved, then
  it takes their place. The model gets several numbered, and a new food on a card
  gets the one it names (`photo_number` on the `propose_log` item or
  `propose_food`; 0 is none, because a photo of just its label is not its picture;
  left out, the call goes back, `chat_actions.photo_unsaid`): `item["photo"]`,
  written out by `labels.as_upload` when it is logged or its form opens. Not
  for a supermarket's own product with the shop's photo (`shop` + `image`):
  that keeps the shop's (`chat_photos.his_for`, 18 December). A new food
  that `replaces` one with the same name keeps its picture (`_keep_pictures`: its
  label came after Add). A photo of a food that is on a card already goes
  through `propose_photo` (`check_photo`, `Reply.picture`, `chat_photos.give`):
  straight onto a card that is still open, which then shows again with the new
  answer (`card_from`), and for a food in the log (`proposal["entry_ids"]`) or the
  library as a card, where only his tap calls `db.set_food_photo`. Send waits for
  photos still uploading (`coming`, counted from the picker's `added` event). Each
  photo is a request of its own: not `on_multi_upload`, which puts all of them in
  one, and Cloud Run takes at most 32 MB per request. Reset a picker only on its
  `finish`: a reset stops what is still uploading. A
  `propose_log` item for a new food may carry `per_100g`: values he gave (typed or
  a label), used as given (`given_by_user`, `is_estimate` 0, no estimator), and only
  when they are in what he wrote or a photo came along (`chat._his_values`).
  `values_from` says where a new food's values came from: "him", "off" (a
  `barcode` from the look-up `search_products`, `importer.off_products`; `chat.ask`
  fills the values from that answer's hits, `_from_products`, never from the
  model) or "web" (`source_url` must be a page Claude's web search found in that
  answer, `_web_urls`, or a link in his own messages, `_links`; `_found` also
  takes the same shop product under another address). Web search is a server tool (`chat.WEB_SEARCH`, billed
  per search, `WEB_SEARCH_PRICE`); `pause_turn` is handed back unchanged, and when
  the API says it is not enabled `chat._web["off"]` drops it. The history is
  text only, so `chat_actions.card_note` adds what each card held to the
  answer it came with; a new proposal marks one still open as "replaced". A new
  food on a card without his photo gets one looked up after the answer
  (`ask.find_photos` -> `photopick.find`, into the *stored* proposal: the tab
  store keeps its own copy; not while the card is as one product: then only the
  whole, and the parts when he switches that off, 18 December),
  `item["web_photo"]` + `web_box`, prepared on Add
  or Into my library (`ask._image_for`). When its values were read on a web
  page by Claude (`values_from` "web", `ask._values_page`; a shop's page too,
  when the app could not read it and so no shop's photo is on the card), `find`
  gets that page as `food["page"]` and `photopick.page_photo` reads its
  og:image through `chat._page_text` (Fast, counted as `photos`,
  `PAGE_SECONDS`), alongside the search terms and photo sites: it is the
  first candidate, marked as the page's, and the pick takes it only when it
  shows the product (not a logo or a banner; an svg or an error page is never
  a candidate: the API would refuse every photo). `_photos_after_add` passes
  the page to `auto_photo` too (18 December). The pick may say that none of the
  photos shows the food (`number` 0, `photopick.NONE_FITS`, a house on 18
  December): then nothing is picked, and the card, `auto_photo` and the chooser
  go without; never fall back to the first photo. Tests: `conftest.no_photo_search` stubs
  `photopick.search_terms` and `importer.web_photos` (they would use a test's
  scripted client); mark a test `photo_search` to get the real ones. A
  `propose_log` may carry `together_name` and `as_one`: the card's "As one
  product" switch logs the whole as one custom entry (`chat_actions.combine`:
  values weighted by the parts' grams, an estimate if any part is; `apply`
  then writes one line), with a photo for the whole (`ask.find_whole_photo`). A
  new food saved without a photo (food form, add sheet "keep") gets one in the
  background: `ui.photo_in_background` -> `photopick.auto_photo` (setting
  `auto_photo`), written with `db.set_food_photo_if_none` so a photo chosen
  meanwhile wins. Every call to an outside service here has a time limit; the
  SDK's default is ten minutes with two retries. `propose_changes` (entries already logged: a new amount, another day,
  out, eaten; ids from `day_summary`'s `entry_id`) goes the same way:
  `check_changes` validates, `Reply.changes`, and only the panel's Apply
  writes (`apply_changes` -> `db.apply_entry_changes`, atomic). `propose_meal` (a
  recipe of library foods; `check_meal`, `Reply.meal`) opens the meal builder filled in
  (`library._meal_dialog(prefill=..., on_id=...)`); only its Save writes. Keep it that way for
  anything else the assistant should be able to change: a `propose_…` tool, a card, a tap.
  **Cheap and quick (13 December).** The request is built for the prompt cache: the
  instructions that are the same all day are the first system block, marked
  (`chat.system_blocks`; the first day in his log (without it the chat asked for data from
  2015, 22 December), the page he is on and About you come after it, never inside),
  and each round marks the end of the conversation so far (`chat._cached_to_here`, a
  copy). Cached tokens have their own price (`chat.cost(..., cache_written, cache_read)`,
  `chat.Tokens`). A successful card ends the answer: no round to describe it; the text
  is the tool's `note` or `chat.card_line` (in his language, `chat.dutch`). The note is
  written before the app fills the card in, so `chat.note_as_the_card` takes out what the
  card contradicts: a source its values don't come from (`_CLAIMS`, only in a sentence
  about values) or an energy that is on no card (an aside first, else the sentence),
  with one line that the values are an estimate when a page or label was named above
  one (18 December). A card that
  fails `check` still goes back to the model. `search_foods` takes `queries` (several
  look-ups in one call), matches product, variation and brand, and marks similar foods
  `near` when none has every word; `eaten_before` lists foods he logged just once
  (`db.once_foods`), which `propose_log` takes as `same_as` (`chat_actions.earlier_food`,
  `values_from` "earlier"). A new food with the name of one logged once before gets its
  values without the estimator (`chat_actions.reuse_earlier`).
  **A new food as a variation (18 December).** A hit of `search_foods` that is a
  variation carries its product as `variation_of`, and when a query found nothing the
  answer lists `his_products` (products of foods, not meals). A new food on a
  `propose_log` item or in `propose_food` may carry that `variation_of`:
  `chat_actions.variation_of` keeps it (with `variation_product`) only for such a
  product and otherwise drops it without an error, because it is a suggestion. The card
  shows a switch (`ask._variation_switch`, on; `as_variation` on the item), and saving
  opens the food form with that `group_id` (`ask._as_variation`). An existing food
  joins a product only on its own page ("Make it a variation of…", `db.join_product`),
  never through the chat.
  **Next to a food of its own (29 December):** `variation_of_food` (a food_id, with
  `product_name`) is for a hit without `variation_of`; for one that is in a product
  `chat_actions.variation_of` makes it that product. The card has the same switch and a
  box for the product's name, and after the form's Save `ask._joined` calls
  `db.join_product`: the one case where his food joins a product through the chat, by
  his tap.
  **The brand is not in the name (29 December).** `importer.own_name` takes it out, in
  `chat_actions.check` and `check_food` (after the shop's page put its name there), and
  in the form after a scan or Import product; it keeps it when what is left says nothing
  (`_KIND_ONLY`) and the model can say `brand_is_name`. So a new food's name no longer
  holds the brand: show it with `chat_actions.named`, hand it to the estimator with
  `to_estimate`. Names already in his library are never changed. Tests:
  `tests/test_own_name.py`.
  **Products of supermarkets (16 December).** `shops.SHOPS` has the shops it knows; a new
  one is an entry there (how he names it, its product pages, how it writes prices) and a
  page in `tests/test_shops.py`. When he names one (`shops.named`, in his question or the
  query) `search_products` gets `shop` (`chat.ask` sets it when the model doesn't) and puts
  that shop's products before those of Open Food Facts (`assistant._at_the_shop`,
  `RANGE_SECONDS`):
  - Albert Heijn's from its app API (`importer.ah_products`: its search, then the details
    of the first `AH_DETAILS` hits), label values and all.
  - The others' from Checkjebon's open list (`shops.find`; 10 MB, fetched at the first
    question after a start, kept packed in memory for `LIST_HOURS`). A hit is a name, a
    size and the product's page; the list's prices are not used (see Pitfalls).
  A hit's `barcode` is `<shop>-<number>`; the model gives that for either card and
  `chat._from_products` puts the hit on the item, never the model's numbers. The page is
  then read before the card is checked (`_from_pages` -> `_ask_shop`, `SHOP_SECONDS`, a
  page once per answer): its text through Claude's web fetch (`_page_text`, `WEB_FETCH`,
  on Fast, about 0.1 cent), and `shops.read_page` takes the label per 100 g
  (`values_from` the shop), the photo (`image`, no photo search), the usual price with
  the package size, and whether it is the page of that product at all. Dirk and Vomar
  show no label (`Shop.label`): the model adds `label_barcode`, the same product at Open
  Food Facts. No label anywhere: photo and price stay and the values are estimated. A
  label of something as prepared (soup per 100 ml) with the grams of its powder goes back
  (`PREPARED_FROM`). Values he gave himself stay next to a shop's page. A library food
  with the same `source` and `product_id` is never added twice
  (`chat_actions._same_product`). A label the app copied from the shop itself
  (`values_from` a shop, `chat_actions.from_the_shop`) puts `verified` 1 on the
  new food (`check`, `where_from`), so the form comes ticked and a food logged
  just this once is checked too; "off", "web" and "him" never do, nor a label
  without protein, carbs or fat.
  **What 18 December's kransjes taught.** A shop's product page among his links
  (`chat.his_links`) is that product whatever the model called it: `_to_his_link` marks
  the item (`his_link`), and one such link in his message is the page of the card's one
  new food also when the model names none. The page's own name is the food's name
  (`importer.shop_name`, no size behind it; AH's range too). What a label does not say
  is 0 in the values and named on the card: `importer.unsaid` before `_whole_label`
  fills it up, `missing` on the hit, the page and the item, `chat_actions.missing_text`.
  Values the model read on a page ("web") without energy, protein, carbs or fat go
  back (`half_read`). When the app put its own values over the model's (`app_values`),
  the model's note is dropped for `card_line`: it may quote what went. A product of a
  shop he named (`shops.named`, or the `shop` of a `search_products` call) that the
  model wants estimated without a web search goes back once (`search_first`): the
  list is old, "not in it" says nothing (`assistant.NOT_LISTED`). What only the app
  may say (`missing`, `his_link`, `app_values`) is taken off a call too. And a
  question with photos runs on Balanced at least (`chat.model_for`). Tests:
  `tests/test_chat_link.py`.
  Not in the list or at Open Food Facts: web search. A page it found (`source_url`,
  refused when it was not found in that answer) goes the same way when it is a
  supermarket's product page (`shops.shop_of`), else the card has what the model read
  ("web"). **A link he gives (18 December)** comes before any search: a shop's page
  is read by the app as above, and when his messages hold a link the chat also gets
  `WEB_FETCH` to read any other page itself (or a shop's page the app could not read);
  dropped, like web search, when the key doesn't have it (`_not_enabled`). When the app
  finds no label on such a page, `_from_pages` offers what the chat read there first,
  and `_from_products` keeps those "web" values next to the list's barcode, but only
  for a page in `found_urls` (his links, or found by web search).
  Jumbo writes its labels two ways: "1612.0 kJ" and, on its own products, "kJ 1619 /
  kcal 390" (`shops._ENERGY_FIRST`, 18 December); a label without energy is no label.
  What only the app may fill in (`image`, `shop`, `shop_id`) is taken off a call
  first (`_as_called`, a copy). The model gives every new food's `brand`. Names lose a
  shop in brackets behind them (`chat_actions.without_shop`), also where they are compared.
  **Without AI first (16 December).** `ask.send` gives a message without a new photo to
  `chat_simple.answer` before `chat.ask`: an amount, foods in his library and a day become a
  card (`Reply.without_ai`, checked by `chat_actions.check`) with no call and no cost.
  It understands every word or returns None, and then Claude gets the message as it is:
  when in doubt, None. So a new word or rule in there needs a test for what it now
  understands *and* for what it must still leave alone (`tests/test_chat_simple.py`). It
  also leaves to Claude: what may be a reply (the last answer asked something) and a word
  that About you gives a meaning of its own ("met brood bedoel ik …"). A card that is still
  open is taken along (`_with_the_card`): other foods join it, a food that is on it keeps
  its amount, gets the one he says, or with "nog" comes on top; what may be meant another
  way ("een banaan" when there are two, another variation of a product on it) is Claude's.
  No day said: the day of the page when that is a day's page, else today. With a word of
  `_PLAN` ("plan", "inplannen", "gepland", 18 December) the card is planned, for that day
  when it has not gone by (Plan a day's page counts too, there only with "plan"), or for
  a day he names ahead (`_DAYS_AHEAD`: morgen, overmorgen; with a word of `_PLAN` anywhere
  a weekday is the coming one, and that word must then be around the foods); a plan
  next to a word of `_EATEN` ("gegeten", "log", "net") is Claude's, and so is what is
  still to come without "plan" ("vanavond" at noon, a page of tomorrow). A plan joins only
  an open plan, and a card to log only words without "plan". A variation's one-word own
  name names it ("plan snickers", 19 December) only when it is the only food with that
  word, after every other way of finding it (`_the_one`, `named_by(alone=True)`): a
  food, a product or a kind by that name comes first ("paprika" is his Paprika before
  Chips - Paprika, his words), and a word of `_KINDS` or a number names nothing alone.
  **The card right in one go (13 December).** `chat.ask(..., added=)` gets what the
  cards of this conversation put in his log (`ask.added_so_far`), and
  `chat_actions.drop_added` takes those off a new card (unless an item says `again`, or
  nothing new is left). `chat.means_today`: when he says "vandaag" and names no other
  day, the card is for today whatever page the chat is open on. A card that replaces one
  still open keeps that one's day when the model says today and he said nothing about when
  (`chat.keeps_the_day`, with `waiting=` from `chat_simple.still_open`; 25 December: "Melk"
  moved a card for 1 December to today).
  **A new food that stays on that card is not looked up again (29 December):** the model
  gives its name with `from_card`, and `chat_actions.from_card` puts the line of the card
  before on the item (`card_line`, `_KEPT_ON_CARD`: values, source, price, photo; not the
  grams or his choice), which `check` takes as it is. It also does so by itself for the same
  name or source, unless he gave values or the call names what this answer looked up. What
  a line of a card holds and must survive a correction goes into `_KEPT_ON_CARD`. Tests:
  `tests/test_chat_from_card.py`. A `propose_log` item may
  name its own `day`: `chat_actions.by_day` splits the call, `Reply.more` holds the
  cards for the other days, and the panel shows each as a message of its own
  (`ask._history` joins them into one turn). `pieces` on a new food makes one piece its
  portion (`chat_actions.portion_of`): above 1 a count (2 cupcakes), below 1 a share of
  one whole thing (0.6 of a letter of 200 g: the letter is the portion, 18 December).
  A new food whose call has no `pieces` while he named a count of it ("drie glazen
  pinot noir", 25 December) goes back once per answer (`count_first` in `chat.ask`, from
  `chat_simple.count_said` on his last message that names the food).
  With `whole_g` (the weight of the whole he names besides his grams: 200 g of a bag of
  272 g) the app works out that share itself and the bag is the portion
  (`chat_actions._of_whole`, 20 December). With `piece_g` (one piece as the page or label of its values weighs it; `pieces` 1
  counts here) the app sets the grams to pieces × piece_g and that piece is the portion
  (`chat_actions._by_the_piece`: five zoute stengels of 7.5 g, 18 December). `propose_remember` (`check_remember`,
  `Reply.remember`) shows a line to remember; only his tap adds it to About you
  (`settings.remember`).
  **The card and after Add (13 December).** The panel asks with `estimate_later=True`:
  a card whose new foods still need values comes back at once with `estimating` set, and
  `Reply.finish(card, progress=)` (a closure over that answer's client, photo and
  question) fills them in afterwards, in the stored copy, next to the photo search:
  split over at most `chat.ESTIMATE_REQUESTS` requests side by side
  (`chat.estimate_groups`), each group's lines as soon as it is in
  (`chat_actions.fill_estimate`, then `progress()` redraws; 18 December); a failure
  leaves those lines without values and `estimate_failed`. Meanwhile the tab store's
  `estimating` counts the answers still estimating: the button keeps its spinner, and
  the dot comes when they are in. Add waits for it (`ask.ESTIMATE_WAIT`).
  **He may be gone when the answer comes (25 December):** a phone that puts the app
  away drops the connection, and the values must come all the same (`ask.fill_in` in
  `send` runs before and apart from any drawing; it used to be skipped, and the card
  waited for ever). Without a connection there is no tab store to draw from, so what
  changes then sets `missed` and `back_again` draws it on reconnect. A card that waits
  while nobody estimates for it (`estimate_id` not in `ask._AT_WORK`: the server
  stopped, or a kept conversation) is estimated when the chat shows it (`pick_up` ->
  `chat.fill_in_again`). Tests: `tests/test_chat_unread.py`. The estimator also gives
  `uncertainty_pct` (kept from 5 to 60), shown as a range (`chat_actions.kcal_range`).
  `ask.SIZES` are the Small / Normal / Large buttons on a new food's line (from
  `base_one`, one time's grams). Next to them − and + say how many times he had it
  (`chat_actions.set_times`, `times_of`; 25 December: a photo of one kransje, three
  eaten): the grams on the card stay those of all of them, a named count (`pieces`)
  is where it starts, and `portion_of` divides by it. A library food has it only on a
  card made with a photo (`proposal["from_photo"]`). After Add the panel closes, leaves `just_added` (day and entry ids) in
  the tab store and opens the day: `pages/today.py` takes it once
  (`ask.take_just_added`), lights those tiles (`.ph-just-added`), scrolls to them
  (`_TO_WHAT_WAS_ADDED`) and shows an Undo that
  deletes them. Apply on a changes card and Use this photo go to their lines the same
  way (`to_the_day`), without `was` and so without an Undo.
  A food logged once before its photo was found gets one afterwards
  (`ask._photos_after_add` -> `photopick.auto_photo(..., once=True)`).
  **Getting it in (13 December).** A page can hand the chat something:
  `await ask.open_with(text, send=..., new=...)` (`new`: in a new conversation, through
  the panel's `start_over`; not while an answer is coming) (the panel hangs its `from_page` on the client
  as `ph_ask`). Today has a box that sends to the chat (`today._chat_box`; its camera and gallery
  icons run `ask.PHOTO_FROM_PAGE` / `GALLERY_FROM_PAGE` in the browser, which open one of
  the chat's own pickers through `window.phChatPhoto(camera)` within his tap, then open
  the chat unfocused). The chat has two hidden pickers: `capture="environment"` for the
  camera (`ask-camera-upload`) and one without for the gallery (`ask-photo-upload`):
  without `capture` Samsung Internet offers only the gallery, and a logged
  line's dialog has "Change with the chat" (`ask.change_text`: the entry with its
  `entry_id` in the box). `propose_log` may carry `replaces` (entry ids): the card comes
  instead of those entries, `apply` adds first and then removes them
  (`_take_out_replaced`), and the day's Undo restores them from snapshots the panel took
  (`just_added["was"]`). `/today?ask=1` and `?ask=photo` open the chat at once (the
  manifest's shortcuts). The Enter test for a phone is `(pointer: coarse)` alone:
  Samsung reports `hover` on a touch screen. The panel follows the phone's keyboard:
  `ask._KEYBOARD_JS` sets `--ph-kb` and `--ph-vvh` from `visualViewport`, and `.ph-chat`
  uses them (a box focused by code is not scrolled into view by the browser). A new look-up is a function in
  `assistant.py` with a schema and a test; `tests/test_assistant.py` fails if that file
  contains a write. Tests never call the API: pass a scripted `client` to
  `chat.ask` (see `tests/test_chat.py`). `conftest.py` blocks `requests`, but the
  SDK uses `httpx`, so a test that forgets the client would really call out.
- **The chat and the watch (25 December).** Four look-ups in `assistant.py`:
  `sleep_nights`, `workouts`, `movement_days` (default the last `WATCH_DAYS`, 14, up to
  and including today: last night is today's) and `watch_patterns`, which hands out
  `findings.watch(db, today)`: every comparison of `nightafter`, `foodsleep` and
  `trainingfood` as plain data (two averages, how many each is of, and `too_early` or
  the difference with `interval_95` and `clear`; sleep in minutes). So the chat's
  numbers are the pages'. `findings.clear` picks the clear ones. A new analysis of
  his days goes into `findings.watch` and then reaches the chat by itself. Tests:
  `tests/test_assistant_watch.py`.
  **The Pattern of the day** gets the watch too (`cards.watch_facts`, in `facts` as
  `the_watch`): the nights of the last four weeks (and the four before, from 7 nights),
  the training, and `clear_links`: `findings.clear` with at least `LINK_MIN` (5) on each
  side. A link that is not clear is never offered, so the card cannot make a finding
  of noise. Tests: `tests/test_pattern_watch.py`.
- **AI cards are once a day by construction.** A card is a row in `ai_cards` keyed by
  (kind, day); `cards.make` claims it with `INSERT … ON CONFLICT DO NOTHING` and only
  the caller whose token is in the row calls Claude. A failed card is never retried by
  itself; "Try again" (`cards.retry`) takes it over with an UPDATE that only one caller
  wins. A card with too little data is "skipped" without a call, and
  every call counts toward `chat.usage` (under "cards"). A new kind is a `cards.Kind`
  in `cards.KINDS`: an on/off setting in `settings.CHOICES`, its own facts (numbers
  from the app's analyses, never from Claude; `{"enough": False, "why": ...}` to skip;
  an `offer` for Add buttons, chosen by the planner and kept in `ai_cards.data`), its
  prompt, the day it is filed under (`key`) and when it may be written (`ready`). An
  answer that is read rather than shown (the notes card's JSON) goes through the kind's
  `parse`, which keeps only items that pass `chat_actions.check`. `cards.mark` remembers
  what was added or put away (`added`, `dismissed` in `data`), so a reload never offers
  it again. Pages show a card with `ui.ai_card(...)`, which writes it from a `ui.timer`,
  never inline. A card about one thing instead of a day (the experiment verdict,
  `subject=True` on its `Kind`) gets that thing as `subject` in `key`, `facts`,
  `make`, `retry` and `ui.ai_card`; the verdict is filed under
  `"<last day>/<experiment id>"`.
- **The month in review (20 December)** (`/month`, `pages/month.py`) is a card kind,
  "month", with the month ("2026-11") as its subject and its key, so a month is paid for
  once. It is the one card that is not a quick note: `Kind.model` is Best and
  `Kind.thinking` None (the model's own default), `MONTH_MAX_TOKENS` 12,000; every other
  kind keeps Fast with thinking off. `monthly.facts` does the sums for the month and the
  one before from fully logged days (means, spread, days per goal band, Welch
  differences with `clear`, weekdays and weekend, kinds of day, meal times, foods that
  came and went, alcohol, weight and the energy estimate, experiments with their
  verdicts, the log's completeness, day notes, goals, About you, and last month's
  review so it can say how its suggestions went). No review under `MIN_DAYS` (10) fully
  logged days, no comparison under `MIN_BEFORE` (7) in the month before.
  `cards.month_parse` tidies the reply to `## ` headings and `• ` lines
  (`ui.ai_card` draws a `## ` line as a heading) and keeps `unchecked`:
  the numbers in it that are none of the facts (`monthly.unknown_numbers`; rounding
  allowed), which the page names under the review. The latest ended month is written
  when the page is first opened; an earlier one only at a tap ("Write it"), because
  each costs about 30 cents. Never store a card for a month that has not ended: it
  would stand in the way of the real one.
  **The watch in it (25 December):** `monthly.Watch` loads `db.nights()`,
  `db.watch_days()` and `db.all_workouts()` once (three queries for both months), and
  `_watch(w, month)` gives `this_month["the_watch"]`: `covers` (nights, days, the
  watch's first day), sleep (through `sleep.summary`), HRV, resting heart rate,
  movement and training per sport with his ratings, from his first workout on (`trainingfood.kinds` for training and rest days). `_watch_changes` adds the
  differences to `change_from_the_month_before` for numbers with `MIN_NIGHTS` (3) in
  both months. No key at all when the watch recorded nothing that month, and the
  prompt says to say nothing then and to call a partly covered month a first look.
- **The watch (Garmin, 20 December).** `garmin.py` calls Garmin's Personal API with
  `requests` (Garmin's own client needs Python 3.12; this is the same calls): the key
  (`GARMIN_PERSONAL_API_KEY`, only ever in the environment, never in the database or a
  log) goes to the token endpoint, the token (24 hours, kept in memory) to the rest.
  `garmin_sync.sync` fetches `CHUNK_DAYS` at a time from the last synced day (and
  `OVERLAP_DAYS` before it) to `clock.calendar_today()` and stores each range as it
  comes (`db.save_garmin`: an upsert per record into `garmin_days`, `garmin_workouts`,
  `garmin_sleep`, `garmin_hrv`, migration 0019). Each row has a few parsed columns and
  `raw`, the whole record: to read another field later, parse it from `raw`, no
  new fetch. **Details in columns (24 December, migration 0022):** what the Activities
  and Sleep pages need is read into columns as well, so a page never loads `raw`:
  `garmin.WORKOUT_DETAILS` (column -> Garmin's field: max heart rate, distance, speed,
  training load and effect, seconds per zone, a swim's SWOLF, strokes and fastest 100 m)
  through `workout_details`, and `sleep_details` (`start_local`, `end_local` on his own
  clock, `score`, `avg_hr`, `awake_count`). `garmin_sync._fetch` adds them to each row;
  another one is a column in `schema.py`, an entry there and a migration that fills it
  from `raw` (0022 is the example; its field list is frozen in the migration). The parsers (`garmin.day_row` …) read only fields
  Garmin's Swagger page shows, and anything of an unexpected type becomes None:
  never guess a field. When: the page wrapper calls `ui.garmin_in_background`
  (`garmin_sync.may_be_due()` costs no query; the task itself checks the last try in
  the `garmin_sync` text setting, at most once an hour, failures too), and Settings
  has "Sync now" (`force`). Never raises: an error is text in the state, shown on the
  Settings card. **Warnings** (`garmin_sync.notices`, one query, none without a key; Home
  draws them, `home._garmin_notices`): the key's last day, which Garmin's API does not
  give, so Jesse enters it in Settings (`set_key_expiry`; from `KEY_WARN_DAYS` before
  it), a refused key at once (`error_kind` "key"), any other error only when nothing
  has synced for `FAILING_HOURS` (one failed try is not news).
  A workout's calories are inside the day's and a part's inside its
  parent's (`parent_id`; `db.garmin_workouts(day)` hands parts out under their
  parent): show them, never add them up (a workout's `calories` include its
  `bmrCalories`). **Removing one (23 December):** `db.set_workout_removed` sets
  `garmin_workouts.removed`, never a DELETE: the sync's overlap would store it again.
  The upsert leaves the flag alone; a new query on workouts must skip removed ones and
  the parts of a removed one (`db._whole_workouts` does). **From when they count (29 December):**
  every sport from its own first session (`activities.first_days`, by `sport_of`), all
  of them together and the rest days from the first workout of any sport
  (`activities.first_day`, `db.first_workout_day`). Jesse's rule; it took the place of a
  day in Settings ("Count activities from", its old value may still be in `settings`,
  unread). So "a week" never counts days from before the sport existed for him, and a
  day before the first workout is no rest day. Tests: `tests/test_garmin.py`, whose `Garmin` stands in for `requests`
  with records shaped like the Swagger examples, and `tests/garmin_samples.json`: real
  answers from his Venu 4 (20 December), without his name and ids and with the health
  numbers changed a little (the repo is public; keep it that way for new samples). How
  they differ from the examples is in `garmin.py`'s docstring. Not seen yet: a Mixed
  Session (his HYROX), i.e. whether its parts come as activities with `parentId`.
- **Reps from RepCounter (29 December).** RepCounter is Jesse's own app on the watch. What
  it counts is in no summary of Garmin's, only in the activity file, as fields of its own
  (`fit.read`, `reps.of_file`). After a sync `garmin_sync.fetch_reps` asks for the file of
  every workout named `reps.ACTIVITY` without a row in `workout_reps` (migration 0027), at
  most `REP_FILES` a time and no more after `REP_FAILURES` in a row. Garmin can answer 504 the first time, so a file is asked for
  twice, and again at the next sync; a file without reps gets an empty row and is never
  asked for again. A failure here never makes the sync a failed one. `average` is the app's
  own (`reps.mean_pace`: over the seconds he moved); the watch's counts every rep but only
  the time between them, so it reads high in short sets. Today and Activities show
  `ui.workout_reps` (the rows bring `reps`, `rep_pace` and `reps_read` along; the chart is
  asked for at the tap). Tests: `tests/test_reps.py`; `tests/repcounter.fit` is made up,
  written with Garmin's own encoder: never put a real file of his in the repo.
- **Automatic backups (25 December).** `autobackup.run` sends `backup.export_file`'s
  file to the bucket in `NUTRITION_BACKUP_BUCKET` (deploy.yml sets it; nothing runs
  without it) with `requests` and the service account's token from the metadata
  server, no key. The page wrapper calls `ui.backup_in_background`
  (`autobackup.may_be_due()` costs no query), which waits `BACKUP_AFTER_SECONDS`
  first; the state is JSON in the `auto_backup` text setting: due `EVERY_DAYS` (7)
  after the last success, a failed try again after `RETRY_HOURS`. It never deletes
  and never overwrites (`ifGenerationMatch=0`), looks whether the bucket answers
  before copying, and checks the copy before and after sending: keep all of that.
  Home shows `autobackup.notices` (one query, none without a bucket). Tests:
  `tests/test_autobackup.py`, whose `Storage` stands in for Google.
- **How a workout went (24 December).** One question after a sync brings a workout,
  "How strong did you feel?", 1 to 5 against a normal session of that sport
  (`workoutrating.py`: `QUESTION`, `GUIDE`, `SCALE`; Jesse's rules are in its docstring
  and in the project's activities doc). Only when the app asks and one tap answers:
  never build a page to rate on, and no way to fill one in later. `workout_ratings`
  (migration 0023; his, so no sync writes to it; `rating` NULL is "skipped": asked and
  left empty, never a 3). Asked about: whole workouts that are not removed,
  started in the last `ASK_HOURS` (48), of a type that is
  switched on: Settings → Garmin → "Ask how it went" (25 December; the `rating_types`
  setting, `garmin_sync.rating_choices` / `set_rating_choice`), and for a type he never
  touched every one except padel (Garmin's type is "paddelball", not "padel":
  `workoutrating.PADEL`), walks and "other" (`asked_about`). `ui.ask_about_workout(db)` is called by the page
  wrapper for every page and by `ui.garmin_in_background` when its sync is done (the
  page that is open then). It costs one query (`db.unrated_workouts`; the setting is a second one, only when there
  is a workout without an answer) and only while
  `garmin_sync.may_have_to_rate()`: yes after a start and after a sync that stored
  workouts, no once a look found none (`nothing_to_rate`) or he closed the question
  (`rate_later`: again in an hour). The answer is saved at the tap (`db.rate_workout`);
  heart rate and calories show only after it. A new query that uses ratings reads
  `db.workout_ratings()`. Tests switch the question off (`conftest.no_workout_question`);
  mark a test `workout_question` to get it. Tests: `tests/test_workout_rating.py`.
- **The Activities page (24 December)** (`pages/activities.py`, `/activities`): one
  query (`db.all_workouts`: every whole workout that is not removed, with
  `garmin.WORKOUT_DETAILS` and his `rating`, no raw), the
  sums in `activities.py` (pure), and a tap on a range or a measure asks nothing (only
  removing a session loads again). Every number is over the picked range,
  and how often a week over the days since that sport's own first session
  (`per_sport`: `first`, `days`; a sport under a week old is named under "Side by
  side"). `summary`: the heart rate is weighted by duration, calories a minute
  are without `bmr_kcal`, `per_week` is None under `MIN_DAYS_FOR_A_WEEK` (7) days, and
  what the watch did not give is None ("–" on the page), never 0. A sport's name on
  screen, in the chat and on the cards comes from `activities.sport_name` (Garmin's
  "paddelball" is "padel"; what is stored and compared stays Garmin's). A new number to set
  sports side by side on is an entry in `activities.MEASURES` and a line in the page's
  `ABOUT`. `records` ranks hard sessions by training load and time in zones 4 and 5
  next to the highest heart rate, because a wrist can read too high for a moment.
  How often a week comes first, the total small beside it (Jesse, 28 December); under
  `SETTLED_DAYS` (28) the page says that it can still change a lot, and `span_days` never
  counts days before the first recorded workout.
  **Records (28 December):** `best_of_sport` (longest, hardest, a swim's fastest 100 m;
  within a sport, over all counted sessions and not the picked range, from
  `MIN_BEFORE_RECORD` earlier ones) and `splits` (a swim against the best before it) are
  the tags in the list of every session.
  Padel has no rating (not asked unless he switches it on) but is in everything else. It shows and never
  judges, like Body. Tests: `tests/test_activities.py`.
  **The night after (24 December)** on that page (`nightafter.py`, pure; two more
  queries, only when there are workouts: `db.nights()` and `daily_totals_range` for the
  glasses): a night goes with the day before it; per sport (padel too, Jesse) the nights
  after a day with it against the nights after a rest day (no workout at all; a day
  with only a walk or "other" is in neither group), and nights after training that
  ended under `LATE_HOURS` (4, from Leota et al. 2025) before he fell asleep against
  earlier training (`hours_before_bed`: the workout's `elapsed_s`, the night's
  `start_local`). Left out: a night after an evening with a drink (`SOBER_BELOW`
  glasses) and days before the first workout. `welch` gives the interval, nothing
  under `experiments.MIN_DAYS` nights a side ("Too early to tell", said once for a
  group), and a difference is only called one when its interval leaves zero out. It
  is over every night, not the range picked on the page. Tests:
  `tests/test_nightafter.py`.
  **Food and training (24 December)** on that page (`trainingfood.py`, pure; the page
  is now six queries at most: `db.watch_days`, `daily_totals_range` with partial
  days (the glasses) filtered by `db.partial_days` for the totals, `db.timed_entries`).
  `kinds`: "training" / "rest" per day the watch was worn, up to yesterday, nothing
  before the first workout; a rest day has no workout at all. `eating_back`:
  training against rest days on what he ate that day and the next, and
  `same_day` / `next_day`, calories eaten per 100 active kcal (the share eaten back).
  `moving_after`: steps on a rest day after training against after another rest day
  (only rest days: a session brings its own steps). `sessions` / `fuel`: for rated
  workouts the hours since the last bite and the carbs in the `FUEL_HOURS` before,
  fed (`FED_HOURS`) against a longer gap on the rating. Tests:
  `tests/test_trainingfood.py`.
- **A page per sport (29 December)** (`pages/sport.py`, `/activities/<sport>`, from a
  sport's card): one query, a second for RepCounter (`db.rep_paces`), and a tap asks
  nothing. What a sport is measured on is `sportstats.of_sport`: a new number is a `Measure`
  there and shows in the chart, the tiles and a session's pop-up by itself. "In numbers" is
  tiles (`sportstats.groups`, `ends`): the average in green, highest and lowest under it, no
  latest session (Jesse's pick, 29 December). Averages are weighted as on Activities, so
  both pages say the same. `change` calls something a rise or fall only when
  `alcoholcurve.slope`'s interval leaves zero out, over at least two weeks. RepCounter is
  **no workout** (Jesse, 30 December): it has its card, page and place in "Every session",
  but whatever says how many workouts, how long he trained or when his first one was takes
  `activities.counted` first (in SQL `db._COUNTED`), and it makes no training day. In the
  comparisons a day with only RepCounter stays out of the rest days, like a walk. Tests:
  `tests/test_repcounter_no_workout.py`. It is a sport of its own (`activities.sport_of`:
  "repcounter", by the workout's name; Garmin's type stays "other", which Settings and
  `nightafter` go by). `reps.closer` reads sets, best minute and the pace per tenth from the
  stored pace; reps per set are an estimate and the page says so. A session without reps
  (Jesse's first ones, probably an older RepCounter) is left out of those averages, never 0.
  Tests: `tests/test_sport_page.py`.
- **The Sleep page (24 December)** (`pages/sleep.py`, `/sleep`): one query
  (`db.nights()`: a night under the day he woke up, with stages, score, `start_local`
  and `end_local`, HRV and resting heart rate), the sums in `sleep.py` (pure), and a tap
  on a range or a measure asks nothing. Clock times are averaged as hours since noon
  (`since_noon`), so 23:30 and 00:30 average to midnight; how regular they are is a
  standard deviation, said only from `MIN_FOR_SPREAD` (5) nights. A number a night lacks
  is left out of that average, never 0. `moving_average` goes by the calendar (a missed
  night is a gap). The "When you slept" chart is a stacked bar with a transparent first
  series, so its tooltip has a `":formatter"` (see the silent-series pitfall). The
  today it counts from is `clock.calendar_today()`, like everything of the watch. It
  shows and never judges. Tests: `tests/test_sleep.py`.
  **Food and sleep (24 December)** on that page (`foodsleep.py`, pure; two more queries:
  `db.timed_entries`, entries with a time on fully logged days, and
  `daily_totals_range`): `evenings` gives each night its `gap_h` (last bite to
  `start_local`, through `eaten_moment`, which puts a bite after midnight on the next
  morning with `clock.day_hours`) and `late_kcal` (eaten in the last `LATE_HOURS`, 2);
  `late_dinners` compares late against early on `NIGHT_MEASURES`; `days_after` and
  `short_nights` set the food of the day he woke up against the night's length
  (`SHORT_HOURS`, 6.5; never today). Nights after a drink are left out of the first.
  `eaten_at` is the start of eating (Jesse, 23 December), and the page says so.
  **Comparisons share their code:** `nightafter.compare(a, b, measures)` and
  `verdict(..., of="day")` give the rows ("Too early to tell" / "No clear difference" /
  the difference with its interval), `ui.compared_rows` draws them (too early is said
  once per group; `notes` adds a line under a measure), and `alcoholcurve.slope` a change
  per step, which a page shows only when it is clear (five sentences per number was a
  wall of text on a phone). A new analysis of his days uses these. Tests:
  `tests/test_foodsleep.py`.
- **The watch in an experiment (25 December).** `experiments.watch_rows(exp, nights,
  today)` (pure): the night *after* each day of the baseline against the night after
  each day of the experiment (the night after day D is filed under D + 1), as `Row`s
  with `moved` None: sleep and heart rate have no healthy range in the app, so they
  are never coloured or judged. The page draws them under the report
  (`db.nights()`, one query for all experiments), `cards.verdict_facts` hands them to
  the verdict as `the_watch_the_night_after_each_day`, and the chat's `experiments`
  look-up gets them through that. Tests: `tests/test_experiments_watch.py`.
- **Coin-flip experiments (25 December).** `experiments.design` is "before_after" or
  "coin_flip", with a `seed` drawn once by `db.add_experiment(coin_flip=True)`
  (migration 0024; an old row reads as "before_after"). `experiments.flip(seed, start,
  day)` (pure, a sha256 of seed and pair number: the same on every machine and for
  ever) says whether a day is one with the change: the days go in pairs, one of each,
  so half are on and never three of a kind in a row; never change it, or days already
  lived switch sides. `report` and `watch_rows` then put the days as usual in "before"
  and the days with the change in "during", both from inside the experiment
  (`Report.design`); the page words them "As usual" / "With the change", shows the
  schedule (`_schedule`) and today's and tomorrow's side, Home's row says today's, and
  the verdict's facts get `design` with how to read it. Running it longer keeps every
  earlier day's side. Tests: `tests/test_coin_flip.py`.
- **Scale jumps (25 December)** on the Weight page (`scalejumps.py`, pure;
  `weight._jumps`: `daily_totals_range` from eight weeks before the first weigh-in, and
  with a watch `watch_days` and `all_workouts`). `surprises`: a weigh-in
  minus the trend *as it stood before it* (`off_kg`; a falling weight sits under a
  trailing average all the time, which is the same on both sides and drops out), none
  after a gap over `MAX_GAP_DAYS`. `mornings` joins each with the day before when that
  is fully logged. `factors`: mornings after his own top third of days against his
  bottom third (`_thirds`; nothing under `MIN_MORNINGS`, 9) for `EATEN`, after a drink
  against none, after a training day against a rest day; `verdict` words it. `latest`:
  the last change, `body_mass` (what food minus `body.energy_estimate` over the days
  between accounts for, with the estimate's range; None when a day between is not
  fully logged or the estimate is not ok) and `the_day_before` against `usual` (the
  middle half of the `USUAL_DAYS` before). Assumed and said on the page: a weigh-in is
  a morning one, and salt, carbs and calories overlap, so their differences are never
  added up. Tests: `tests/test_scalejumps.py`.
- **Training and rest days from the watch (23 December).** `daytypes.from_watch` works
  them out when asked and never stores them; `day_flags.kind` holds only what he tapped:
  NULL is "ask the watch", "" is "no label here" (`daytypes.after_tap`). So read labels
  with `daytypes.by_day` / `of_day`, never `db.day_kinds` alone. One label a day, his own
  wins (Party over Training, Jesse). Which types count: `NOT_TRAINING` (other, walking) are
  off and any other type is on, unless the `training_types` setting says otherwise. Rest
  needs a day the watch was worn (steps) and a later day with steps, so that a late
  workout still to be synced never shows as a rest day; none before
  his first workout. Tests: `tests/test_daytypes.py`.
- **Blood alcohol (20 December).** `bloodalcohol.py` (pure) estimates the
  promille in his blood through a night, for "In your blood" on the Alcohol
  page. Built to be right rather than careful: it comes out **below** a plain
  Widmark number, which is the cautious one, and the page says in so many
  words that it is for looking back at a night and not for deciding anything.
  The model is one compartment with a stomach in front and a liver on the way
  out, a minute at a time: a drink leaves the stomach at `ka`, which food in
  the stomach slows (`KA_FASTED` to `KA_FED`, from what he logged with a
  time, draining at `STOMACH_KCAL_PER_H`); what leaves it reaches the liver
  with the portal blood, so the liver sees `C + flux / LIVER_FLOW` and a
  well-stirred Michaelis-Menten liver (`_liver_out`) takes its share before
  the body does. First-pass metabolism is therefore not a fudge factor:
  slow absorption means a small flux the liver can take most of (about half
  of one beer with a meal, a few per cent of the same beer on an empty
  stomach, which is what the drinking experiments measured). `_vmax` is
  solved so the whole body loses exactly `BETA` (0.15 g/L/h) at
  `REFERENCE_BAC`, because `BETA` was measured on whole people and `Vmax`
  belongs to a liver that sees less than they do: `Vmax = BETA x volume`
  made the body a tenth too slow (`test_the_body_loses_about_beta_an_hour`).
  `r` is Watson's total body water over `BLOOD_WATER x weight`, so it needs
  weight (the `body.trend` value for that day, not one morning's reading),
  height, age and sex. The band is `BETA_LOW`/`BETA_HIGH` with Watson's own
  scatter, and `curve` never draws it narrower than the middle line.
  A promille is a gram per litre of blood (Dutch law); `per_mille_by_mass`
  gives the g/kg reading. Height and date of birth are free-text settings
  (`settings.height_cm`, `birth_date`, `body_for`; no migration) with a
  `sex` choice, entered under Settings → Your body and validated in Python,
  never with `ui.number`'s silent clamp. `db.drinking_evenings` lists the
  nights that have a drink *with a time*; an entry without one is never
  given one (see `log_entries.eaten_at`) and the page says how much it is
  leaving out. The evening before always comes along, because a drink at
  23:30 is still in the blood after midnight and sits on the day before.
  **A night, not a day** (`the_night`, 20 December). Both neighbouring days
  are loaded (`from_entries(..., previous_day, next_day)`, one query over
  three days), because a night that starts at 23:30 and goes on past
  midnight is one night and has to be whole at either end. `_stretches`
  then cuts the drinks into stretches — a drink taken while the blood was
  already clear starts a new one — and the night shown is the stretch the
  day's *last own* drink belongs to, from its first drink `until` the next
  stretch's. The peak, "Back to nothing" (`_clears`), "Alcohol in" and the
  chart (`_trim`, front and tail) are all read inside that window. Three
  bugs came of not having one, all on Jesse's first evening with it
  (20 December): a session from the afternoon before shared the chart
  (thirty hours wide, its 0.36 reported as tonight's peak); Friday held
  both the small hours of Thursday night and its own evening, nineteen
  empty hours apart, with their alcohol added together; and on 16 December
  "back to nothing" was read from the whole run's peak, which was the night
  before's, so it landed at 22:30 against a peak at 23:17 and cut the chart
  off while the line still climbed. `db.drinking_evenings` leaves out a day
  whose drinking is over before `NIGHT_FROM` and that follows a day with
  drinks, so the small hours are not a second entry for the same night.
  **The hours under it** (`_hour_axis`, 20 December): `_sample` puts the
  drawn points on whole multiples of `every_minutes` *past midnight*, not
  every nth step of a run that starts wherever the first drink fell (the
  axis read 22:18, 22:28, 22:38), so every half hour is a point.
  `tick_minutes` then picks the step from the night's length —
  `TICK_MINUTES`, all whole half hours that divide a day, the shortest that
  fits `MOST_TICKS` labels — and the rest come back empty. Where the night
  runs through midnight (`midnight_in`, 0 or 24 hours in) a hairline marks
  it and that label is the date ("Thu 17") instead of "00:00", because the
  heading names only one of the two days.
  **"Back to nothing" is where it stops showing** (`CLEAR_BELOW` 0.005,
  21 December): below Km the tail is first-order, so it never reaches zero,
  and the card writes two decimals. At 0.02 it called a moment "back to
  nothing" that the chart labelled 0.02 permil. `NEW_NIGHT_BELOW` (0.02)
  stays what `_stretches` counts as nothing left in him, because a tenth of
  a glass is nothing to read off a chart but not a fresh start.
  Tests: `tests/test_bloodalcohol.py`.
- **The Body page (20 December)** (`pages/body.py`, `/body`): the watch next to the
  food, in eight queries (`db.first_workout_day`; `db.garmin_range`: four, no raw records; `daily_totals_range`
  with partial days, `partial_days`, `db.last_bites`). "The last seven days" compares a
  week's average with the 30 days before it (`sevendays.compare`): nights are the seven
  ending this morning, days the seven ending yesterday, because today is not over. No
  normal before `MIN_NORMAL` (14) days with a number, no verdict on fewer than
  `MIN_WEEK` (4); "higher"/"lower" is outside the normal's mean ± two standard errors of
  that many days, a pointer and not a test. It shows and never judges: no colour for
  good or bad, no "deficit". Burned is resting plus active as the watch gives them
  (`body.burned`); today and a day not fully logged get no difference. More analyses of
  sleep or training get a page of their own when this one gets long (Jesse's call).
- **A food's tile** is its photo, else its emoji (`foods.icon`, `db.clean_icon`: one
  emoji or ""), else its initial: `ui.food_thumb` / `food_square` and the quick page's
  `placeholder`. `upsert_food` keeps the icon on an update whose data has no `icon`
  key, so code that rebuilds a food dict without it never wipes one. The estimator
  (`estimates.ESTIMATES`) also gives a usual portion and an emoji; an odd one is
  dropped, never sent back.
- **Free-text settings** (`settings.get_text` / `set_text`, keys in `TEXT_KEYS`) hold
  what the app remembers for itself: the day of the last backup, this month's
  assistant usage, and "About you" (`settings.about_me`, which `chat.ask` appends to
  the system prompt). They are not choices and not in `get_all`.
- **The quick-log page is not NiceGUI.** `/quick/` is a static page
  (`nutrition/static/quick/`) that a service worker (`/quick/sw.js`, scope `/quick/`)
  keeps on the phone, so it opens without the server. main.py serves the page and the
  worker with the version filled in (`quick_version()`, a hash of the files and
  palettes: change a file and phones fetch it anew) and the JSON routes, each over
  one connection (`quick.py`; a fixed number of queries). The page keeps the last
  answers in `localStorage` and asks with `X-Requested-With: XMLHttpRequest`, so an
  expired Google sign-in (IAP) answers 401 instead of a redirect. What it logs waits
  in a queue in `localStorage` until `POST /api/quick/entries` takes it
  (`quick.save_entries` -> `db.add_entries_once`): each add carries a `client_id` made
  on the phone (`log_entries.client_id`, unique), so an add sent twice is logged
  once, and the phone's time when it was added (`eaten_at`, and `created_at` in UTC).
  The server checks every add again (food in the library, 0–10 kg, a day near today)
  and answers per add; a refused one stays on the phone with the reason. `quick-core.js`
  holds its pure functions, copies of `portions.py`, `clock.today`,
  `foodsearch.rank` and `ui.fmt`; `tests/test_quick_js.py` runs them with node
  against the Python. Change one side, change both. Colours come from
  `theme.LIGHT`/`DARK` as CSS variables; the fonts are files of its own (it must open offline).
  **It looks like Today (31 December):** the summary, the logged and the planned foods are
  drawn as `today._day_strip`, `entry_row` and `entry_tile` draw them (`entryRow` in
  `quick.js`, `.q-entry*` in `quick.css`; list or cards by `today_view`), without Today's
  extras. Change how a food looks on Today, change it there too. `KEEP_SCRIPT` keeps the
  photos of the day and the plan as well.
  **Sent after closing (30 December):** `quick-outbox.js` (page and worker) keeps a copy
  of the queue in the browser's cache store, and Background Sync ("quick-send") has the
  worker send it when the page is gone. The queue in `localStorage` stays the truth; the
  worker only writes down what the server said (`sent`), which the page takes in before
  it sends anything. All of that happens under one Web Lock: an add sent by one, deleted
  in the full app and then sent again by the other would come back. The bar at the
  bottom (`drawBar`, `go`): a page tapped while the server starts, or while an add is on
  its way, opens as soon as that is done. Tests: `tests/test_quick_outbox.py`.
  **Planned foods (30 December):** `today_payload`'s `planned` (`db.planned_entries`, that day
  and `PLAN_DAYS` ahead, because the page may open tomorrow with only this answer). A tap
  queues an item with `planned_id`; `db.eat_planned_once` turns that entry into a real one,
  so nothing is added and its own amounts stay. `quick.KEEP_SCRIPT`, on every page, saves
  the foods, the day and the plan for the quick page on a phone (when the app is put away,
  and 5 s after a page loads, at most every ten minutes).
  **An expired sign-in (31 December):** Google renews it unseen when a page loads, never for
  a script (401), and the app opens here, so nothing renewed it: old foods, no plan (Jesse;
  likely, not seen on the phone). `renew` in `quick.js` loads `/quick/?renew=<time>`; `sw.js` sends
  the first request for that address to Google and answers the return with the kept page. Not
  while an amount or search is typed, at most every `RENEW_EVERY_MS`. A new version of the page
  shows by itself (`newPage`), and every page of the app asks for a newer `/quick/sw.js`.
  Tests: `tests/test_quick_renew.py`.
- **A green message about another day opens that day at a tap (31 December):**
  `ui.notify_day(message, day)` instead of `ui.notify`. Tests: `tests/test_day_message.py`.
- **A box that comes to the top of the screen when tapped**, so what it finds or what
  is typed shows above the phone's keyboard: `ui.to_top_on_focus(box)`, 8 px from the
  top (`.ph-to-top`). The Foods search and About you in Settings; the day note on Today
  brings its card (`around=True`) and on a phone only (`phone_only=True`). A search goes
  inside `ui.room_below()` with what it filters (a screen high, or a short result pulls
  the box back down). The quick page has its own copy (`quick.js`, `.q-find`).
- **The add sheet and the pickers show a few foods, not all.** They ask
  `foodsearch.rank` for the best matches (`SHEET_RESULTS`, `PICKER_RESULTS`); do not go
  back to building a tile per food. With `variations=` (every row of
  `foods(include_variations=True)`; `foodsearch.listed` takes the usual list from the
  same rows, by their `listed` flag) a product whose name lacks a word is also looked for
  by its variations' names; such a hit is that variation, marked `variation_hit`:
  `display_name` shows "Product - Variation" and picking it asks no "which one" (18
  December). The Foods page, the add sheet and `ui.food_picker_dialog` (not with
  `whole_products`) do this; the quick page already lists every variation.
- Jesse's house style: package folder, `pyproject.toml` + `pip install -e .`, `run.bat`,
  `python -m nutrition.main`, data in git-ignored `data/`, README written for Windows/PyCharm.
- Work on a branch and open a PR to `main`. Once the tests pass on the PR, merge it
  yourself: that puts it online (see Pitfalls), so check afterwards that the deploy
  succeeded. Ask Jesse before merging a PR that deletes or rewrites existing data. Never
  push to `main` directly. Don't change features beyond what was asked.

## Add a migration

1. Change the table in `nutrition/schema.py`.
2. `alembic revision --autogenerate -m "add foods.favourite"` (uses `DATABASE_URL` or the local
   SQLite file, which must be at the current head: start the app once first).
3. Open the new file in `nutrition/migrations/versions/`, give it the next number as revision
   id and file name (`0003`, `0003_add_foods_favourite.py`), and check the operations. Use
   `op.batch_alter_table` for column changes (SQLite can't ALTER much) and give a
   `server_default` to a NOT NULL column added to a table that has rows.
4. `pytest tests/test_migrations.py`, with `TEST_POSTGRES_URL` set if you can: it fails when
   the migrations and `schema.py` disagree, and checks downgrade + upgrade.

Migrations run at startup (`core/db.upgrade`), so a merged migration reaches Jesse's local
file and the hosted database by itself. Make them safe to run on real data.

## Add a feature: worked example

"Let me mark foods as favourites and show a star on them in the library."

1. **Schema**: in `schema.py` add to `foods`:
   `sa.Column("favourite", sa.Integer, server_default="0")`. Create the migration as above; it
   should contain `with op.batch_alter_table("foods") as b: b.add_column(sa.Column("favourite",
   sa.Integer(), server_default="0"))`.
2. **Data layer** in `db.py`: `foods()` and `get_food()` already return every column
   (`SELECT f.*`). Add a write method:
   ```python
   def set_favourite(self, food_id: int, favourite: bool) -> None:
       self.db.execute("UPDATE foods SET favourite = ? WHERE id = ?", (int(favourite), food_id))
   ```
   (If it should be editable in the food form, add `"favourite"` to `cols` and `flag_cols` in
   `upsert_food` instead.)
3. **Test** in `tests/test_db.py`: set it, read it back, check the default is 0. Run with
   `TEST_POSTGRES_URL` too. `SELECT f.*` means full food rows gain a key, so the snapshot
   fingerprints of `get_food`, `foods_keys` and `popular_foods_full_row` change: regenerate
   and check those are the only three.
4. **Page** in `pages/library.py`: in the card for a food, `if food["favourite"]:
   ui.icon("star").style(f"color:{theme.ACCENT}")`, and a button calling
   `db.set_favourite(...)` then `grid.refresh()`.
5. `scripts/migrate_to_cloud.py` copies whole tables from `schema.py`, so it needs nothing.

Migrations so far: 0001 baseline, 0002–0003, 0004 `settings`, 0005 `day_flags`,
0006 `body_log`, 0007 `log_entries.eaten_at`, 0008 `day_flags.kind`, 0009 `experiments`,
0010 `ai_cards`, 0011 `goals.unit`, 0012 `ai_cards.data`, 0013 `foods.version_of`,
0014 `log_entries.client_id` (unique), 0015 `foods.icon`, 0016 `chat_conversations`
(deletes its own rows after a day), 0017 `meal_choices`, 0018 `meal_components.multi`
+ `meal_extras`, 0019 `garmin_days`, `garmin_workouts`, `garmin_sleep`, `garmin_hrv`, 0020 salt and sodium as one
value (changes values, no tables), 0021 `garmin_workouts.removed`, 0022 details of a
workout and a night in columns (filled from `raw`), 0023 `workout_ratings`, 0024
`experiments.design` and `seed`, 0025 `meal_components.label`,
0026 Body Battery on `garmin_days` (`bb_*`, filled from `raw`), 0027 `workout_reps`,
0028 `log_entries.photo`. All others additive.

A whole new page: add `nutrition/pages/x.py` with `render(db)`, a `@page` route in
`main.py`, a way to reach it (`theme._NAV` / `_MORE` or a card on Home), and its URL in
`tests/test_pages.py`, `tests/test_round_trips.py` (`PAGES`) and
`tests/test_accessibility.py`.

## Pitfalls

- **Postgres is stricter than SQLite.** Things that work on SQLite and fail (or differ) there:
  a Python `bool` for an integer column (the wrapper converts params; don't compare
  `flag = TRUE`); `(x IS NOT NULL) AS flag` gives a bool, use `CASE WHEN … THEN 1 ELSE 0 END`;
  every selected non-aggregate column must be in `GROUP BY`; `datetime('now')`, `PRAGMA`, `COLLATE NOCASE`, `lastrowid` don't exist
  (use `_now()`, Alembic, `_nocase()` and `self.db.insert(...)`); text in a number column is
  an error (`upsert_food._clean` coerces form values).
- **Sort names in Python, not SQL.** `ORDER BY name` follows each database's collation, so
  the two disagree. Fetch, then `rows.sort(key=lambda r: _nocase(r["name"]))`; when a `LIMIT`
  depends on that order, slice in Python too (see `popular_foods`).
- **Order needs a tiebreak.** Rows logged in the same second share `created_at`; always add
  `, id` to the `ORDER BY`.
- **Every query is a round trip online** (to Neon: about 10 ms from Cloud Run, 20+ from a
  PC), so a page must ask a fixed number of questions, not one per row. Pages are declared
  with `@page(...)` in `main.py`, never `@ui.page`: it builds the page over one connection
  and transaction. What runs after a tap (an event handler, a `refreshable`) is outside
  that: there every query is one round trip on a connection that commits by itself
  (`core/db.Database._connection`; no BEGIN, no COMMIT, and the connection is only
  tested after it sat idle for 20 s). So a tap costs as many round trips as it runs
  queries: count them before adding one to something that refreshes on every tap.
  Writes that belong together still need `@_atomic`. Load in bulk: `get_foods`
  for several foods, `_meal_parts` for expanding meals, `product_nutrient_breakdowns` for
  several nutrients. `tests/test_round_trips.py` fails when a page uses more than one
  connection or when more entries mean more queries.
- **`?` is always a placeholder.** The wrapper turns each `?` into a bind parameter; a literal
  question mark inside SQL text would be miscounted. A literal `:word` would be read as a
  parameter too.
- **foods and products refer to each other** (`foods.group_id`, `products.default_food_id`).
  A food of its own joins a product with `db.join_product`: only `group_id` changes
  (its earlier versions' too), so its entries stay with it; never copy it as a new
  variation.
  On Postgres the first foreign key is added after both tables exist (see migration 0001);
  when copying data, products go first without their default food (see the script).
- **The photo name's extension can lie.** A photo copied to the database keeps its name
  (`abc.jpg`) but is stored as WebP; the `content_type` column is the truth. Sniff bytes
  (`storage.sniff_mime`) rather than trusting the extension.
- **`config.DATA_DIR` / `IMAGES_DIR` are read when used**, and tests monkeypatch them; don't
  copy them into module-level constants.
- **`main.py` runs once per test** in page tests (the NiceGUI plugin re-executes it), creating
  a new `NutritionDB()` from the environment. Keep import-time work there cheap.
- **The barcode scanner cannot be tested here.** `ui.barcode_dialog` uses the browser's
  `BarcodeDetector` and the camera: Chrome on Android over https only. Desktop Chrome and
  the test browser take the "type the number" path, which is what the tests cover
  (`tests/test_scan.py`). A food is recognised later by `foods.source = 'off'` and
  `foods.product_id` = the barcode (`db.food_by_product_id`), also when its values came
  from AH or Claude (`scan.look_up`, 20 December). AH is asked only by that exact
  barcode (its scanner's GTIN look-up), never by name: a name can find the 0.0 of the
  same beer. The importer reads no alcohol from AH's label (`_GS1`); `scan.alcohol_unsaid`
  asks for the % when the energy points to it. The portion and the price of a scan come
  from AH by that barcode too (`importer._ah_extras`, 24 December; the usual price, with
  the grams it is for), whichever source gave the values; else the portion from Open Food
  Facts (`serving_quantity`, `serving_size`) and no price. When Open Food Facts has the
  label, AH's label is not asked (`ah_by_barcode(label=False)`).
- **Store importers get blocked**, especially from hosted servers. `importer.search` /
  `import_product` must never raise; return the reason via `_describe`. Open Food Facts is the
  dependable source. AH's app API did answer Cloud Run on 15 December (Import product
  showed names and photos). Its details give the label as GS1 nutrient codes
  (`tradeItem.nutritionalInformation.nutrientHeaders[].nutrientDetail[]`: `ENER-` in kJ
  and kcal, `FAT`, `FASAT`, `CHOAVL`, `SUGAR-`, `FIBTG`, `PRO-`, `SALTEQ`), with numbers
  and widths often as strings; `importer._ah_nutrition` reads them (the old label walk
  found nothing there, so imports came without values).
  That details address (`detail/v4/fir`) is reported to answer 404 since early November
  2026 (gwillem/appie-go, pull request 35). So `importer._ah_details` asks AH's GraphQL
  first, as its app does, and puts the answer in the older shape (what reads details
  stays as it is); the older address is only the fallback. Never call
  `get_product_details` for AH directly. A nutrition table that does not say per how much
  it is, is left out. Built from others' code and a copy of AH's schema, not checked
  against AH (not reachable on 24 December): the log lines "[import] ah ..." say what fails.
  Jumbo's app API hangs or is gone. Supermarkets' product pages can be read by Claude's
  web fetch (16 December); whether they let Cloud Run in is not known. DekaMarkt's pages
  are not where the list says, and Lidl has none.
- **Checkjebon's list is not equally fresh.** Compared with its versions since 26
  September: Jumbo, Spar and Poiesz change almost daily, Lidl now and then, and Albert
  Heijn, Plus, Dirk, Hoogvliet, DekaMarkt and Vomar not at all. Six of twelve prices
  differed from the shop's page on 16 December. So take only the name and the page from
  it, and expect some pages to be gone (Hoogvliet then shows a category, hence
  `shops.read_page`'s check).
- **The Claude SDK refuses an option it doesn't know** (a `TypeError`, before anything is
  sent). `messages.create(max_retries=0)` is one: that belongs on the client. From 8 to 16
  December it made every photo pick and its search terms fail, unseen, because those
  errors are caught and the tests' stand-in took any option. `tests/test_chat.Scripted`
  now refuses them too: use it, not a stand-in of your own.
- **A silent chart series is not in the tooltip's params.** With
  `tooltip.trigger: "axis"`, ECharts fills `{c0}`, `{c1}` … from the series it
  hands the tooltip, and a series with `"silent": True` (the two that draw a
  band around a line) is not one of them. So `"{c2}"` for the third series
  reached Jesse's phone as those four characters (20 December). Give such a
  chart a `":formatter"` that picks its line out by `seriesName`, as
  `pages/alcohol.py` does.
- **Buttons with a custom colour** need `color=None`, otherwise Quasar's primary colour wins.
- **The clock is pinned in tests** (`conftest.fixed_clock`: `db._clock` returns "12:00"),
  because entries logged "today" store the time and the snapshot would otherwise change
  with the hour the tests run. That pins the time of day, not the date: a test
  that asserts a date or a word like "today" must pin `clock._now` itself, and
  one that reads a stamp the app wrote must pin that clock too
  (`garmin_sync._utc_now`), offset by this machine's own UTC offset, because
  `pages/settings._when` reads a UTC stamp back as local time.
  `test_sync_now_in_settings` asserted "20 Dec 2026" and "Last sync: today"
  against the real clock and so failed from midnight on the 21st (21 December).
- **User-fixture tests run no JavaScript**: assert on labels, not on chart contents.
- **A check on a page waits up to 3 seconds** (`conftest.patient_pages`), not NiceGUI's
  0.3: on a busy CI runner that failed tests with nothing wrong (21 December). It goes on
  as soon as it holds; `retries=` is only for something slower still.
- **A text box's id is on the `<input>` or `<textarea>` itself** (NiceGUI gives it to
  Quasar as `for`), not on something around it: `getHtmlElement(box.id)` *is* the
  textarea. The microphone's script looked for one inside it, so until 17 December no
  word ever showed while he spoke, and its test had the same mistake in its fake page.
  To change the text from a script, set `value` and dispatch an `input` event; a value
  set without it is gone at the next redraw, and the app never hears of it.
- **Portions are never worked out with `round(grams / serving, 2)`.** Grams are stored
  to 0.1 g and a serving can be 8.33 g, so that gives 4.99 or 2.01 for what was 5 or 2.
  Use `portions.portions_of(grams, serving)`, and step with `portions.step` (the + and −
  buttons count portions; the grams follow).
- **A lost connection covers the page** (`theme._CONNECTION_SCRIPT`, `#ph-offline`), and
  a tab that was hidden for more than 15 s reconnects on purpose when it comes back,
  because a phone can drop the socket without the page noticing. While a page
  loads again (`phReloading`) it says "Respawning…" with one line from his log (`tips.PICK`;
  a fact, so no "Tip:" before it; Jesse, 28 December). NiceGUI's own "Connection lost" note is hidden. That is the only place that reconnects.
- **Back from the background, online** (`core/idle.py`, 24 December; Jesse was quicker
  closing and reopening the app). A page that slept longer than the server can have kept
  it (`gone_after_ms`) loads again at once; one away for over a minute gets 4 s to
  reconnect, then loads again. Never reload on a timer without giving the previous one
  time to finish: each `location.reload()` throws the one under way away, and every 5 s
  meant never on a slow start. `window.phReloading` keeps the reconnect out of the way.
  **On a phone, Log food instead (30 December, `COME_BACK_SCRIPT`):** Android brings the
  app back on the page it was left on, so `start_url` alone did not spare Jesse the cold
  start. A page that slept too long asks the server for `/paused` first; no answer in
  `ANSWER_MS`, or no connection, and it goes to `/quick/` (only when the phone has kept
  it). `/paused` does the same.
  **A fresh start on another page (30 December)** has no page to run that script: the
  installed app may still have Home as its opening page, and Android brings a stopped app
  back where it was. So `static/signin-sw.js` (`opened`) does it: on a phone, with no page
  of the app open, Home becomes `/quick/` at once and any other page after `ANSWER_MS`
  without an answer; never for a tap inside the app, sign-in addresses or the shortcuts. Every page
  registers `/quick/sw.js` (`core/signin.SCRIPT`), else a phone that never opened Log food
  has not kept it. Tests: `tests/test_signin.py`. In Playwright a worker sees the phone's
  user agent only with `--user-agent` as a launch argument.
- **Back is the browser's history.** Every page is a page load of its own, so back goes to
  the page before. A page with no page of the app before it goes Home
  (`theme.BACK_HOME_SCRIPT`, also on `/paused`; touch screens only, since on a computer Esc
  is a close request too): at its first tap Home is put in the history under it (an entry
  added before a tap is skipped by Chrome's back), and before that a `CloseWatcher`.
  Android's back reaches it only while Chrome's `CloseListenerManager.java` holds a yes:
  for the frame Chrome holds as focused, as of its last re-check (a navigation-state
  change such as a new title, or the page's close-watcher status changing for the
  focused frame). The script nudges at load, after 1, 3 and 6 s and when shown again:
  focus into a hidden frame and back, and the title changed for 50 ms (`poke`). Sign-in
  entries (`/_gcp_...`) before a page don't count as a page before. Each first page logs
  what happened to the phone's localStorage (`ph-back-log`: the last 8 pages, 30 lines
  each, 16,000 characters in all, because the quick page's queue shares that storage),
  shown under Settings > Diagnostics > Back on the phone (`backlog.as_text`): ask Jesse
  for that log before guessing. It showed (15 Dec) that his app was installed through
  **Samsung Internet**, where back before a tap never reached the page; installed through
  **Chrome** it goes Home. Don't assume Chrome on his phone without checking. Desktop Esc is
  handled in the page, Android back by the browser: an Esc test in desktop Chrome does
  not prove the phone. The quick page keeps the phone's own back.
- **`ui.number(min=…, max=…)` clamps without telling.** A typo of 804 kg became 400 and
  was saved. Validate in Python and show a message instead (see `pages/weight.py`).
- **Reconnecting by hand needs the message id.** `theme._CONNECTION_SCRIPT` reconnects the
  socket when the tab becomes visible again; it must set `socket.io.opts.query.next_message_id` first,
  or the server answers "outbox rewind failed" and the page reloads.
- **CSS `!important` cannot beat Quasar's** (its rules sit in a cascade layer that wins).
  To recolour Quasar, set its colours with `ui.colors(...)` (see `theme.apply_theme`).
- **`theme.card(...)` is a context manager, not an element**: it has no `.mark()` or
  `.style()`. Mark something inside it.
- **An element's script is fetched when the first of its kind appears.** For one that
  appears after a tap that is a request at the tap, NiceGUI asks only once per page, and
  when it fails the element stays without its script until a reload: a dialog then sits
  at the bottom of the page instead of over it (17 December, Add food on the phone). So
  every page has a closed dialog with a photo in it (`ui.popup_scripts`, from the page
  wrapper). Something else that must work at a tap goes in there too.
- **NiceGUI versions.** Tested on 4.0; `pyproject.toml` allows 3.15+.
- **Startup downloads.** `_localize_remote_images` retries foods whose photo is still a URL at
  every start; with no network each attempt waits for its timeout.
- **A web photo can show on the phone and be refused to the server.** A store's photo that
  stayed a URL (its download failed) loads fine in an `<img>` while the server gets a 403.
  The browser then fetches it by itself, with `ui.photo_from_browser`: the food form as soon
  as its picker shows a URL (`library._photo_picker` -> `_fetch_via_browser`, written like an
  upload), every page in the background for saved foods (`ui.keep_web_photos` from the page
  wrapper: `db.web_photos`, `db.keep_web_photo`; once per process and again when
  `db.web_photos_kept` grew, i.e. `_keep_photo` kept a URL; what failed is not tried again
  until a restart), and the crop dialog when it needs the picture (`photo_crop.NotDownloaded`).
  Only a readable picture is kept (`storage.photo_extension`). There is no button for it. That
  works only when the website lets other pages read it (CORS), and only with
  `cache: 'no-store'`: the copy cached for the `<img>` can lack the CORS header. A message
  from the browser may be at most 1 MB (python-engineio's `max_http_buffer_size`; a larger one
  drops the connection), so a large photo comes back smaller. Tests switch this off
  (`conftest.no_browser_copies`); mark a test `web_photos` to have it, and answer the fetch
  with `user.javascript_rules`.
- **Merging to `main` deploys.** The workflow puts every merge online (after the tests pass on
  SQLite and Postgres). Work on a branch; a pull request only runs the tests.
- **GitHub Actions minutes are limited.** On 13 December the month's free minutes ran out
  (each test run was about 10 minutes, ~150 runs that month) and GitHub stopped starting
  jobs, deploys too. Since 14 December the repo is public (Actions free on public repos),
  and the workflow is frugal: `*.md` alone runs nothing, a newer push to a pull request
  cancels the older run, and after a merge job `tested` skips a second test run when
  main's tree equals the pull request's head that was tested green. So: run the tests
  locally first, push a pull request when it is ready (not every small fix), and rebase
  it on `main` just before merging, so main is not tested again. One run of the tests took
  16 minutes by 20 December; since then SQLite and Postgres are two jobs side by side, each
  spread over the runner's cores with pytest-xdist.
- **Online, the server's disk is temporary.** Each Cloud Run start begins from the image, so
  nothing written under `data/` survives a restart: keep everything that matters in the
  database (that is why `NUTRITION_PHOTOS=database` is set there). The online database is
  shared by every start, and migrations run at each start, so a migration must be safe to
  run on a database that already holds real data.
- **The models think by default, and thinking counts toward `max_tokens`.** With a small
  `max_tokens` a reply can stop (`stop_reason` "max_tokens") before any text. The chat has
  room (2,000); a card switches thinking off (`cards.THINKING`, accepted by the fast
  model at its default effort). A new call with a small `max_tokens` must do one or the other.
  With thinking off, the model may weigh its options in the reply itself; that once
  showed up on Home as the Pattern of the day. So that card asks for the card between
  `<card>` and `</card>` and shows only that (`cards._card`); no closed tag is a failed card.
- **Cold starts.** Online, the first request after a quiet spell starts the app (a few
  seconds, plus Neon waking up). Import-time work in `main.py` makes that slower.
  The `Dockerfile` compiles all Python (Python's own, the libraries, the app) when the
  image is built: the base image has no compiled files and `PYTHONDONTWRITEBYTECODE`
  stops Python from saving them, so without that step every start compiled some 6,000
  files first (3.5 s to the first page instead of 1.0 s, measured 19 December). Keep it.
