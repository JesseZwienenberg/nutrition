# Overnight report

Started on 21 November 2026 after your "go". The code is on the `overnight` branch ([PR #9](https://github.com/JesseZwienenberg/nutrition/pull/9), draft). This file is rewritten after every item, so it is always current.

Every change was checked in a headless browser at 1440, 412 and 360 px on a copy of your database (with generated placeholder photos, because your photo folder isn't part of the file). The full test suite ran before every commit, on Postgres as well for changes to the data layer.

## 1. Done

35 items so far, in the order they were done. Before is on the left, after on the right.

### F1. Day picker fits a phone

- **What changed:** The calendar's seven columns now share the dialog's width; the calorie circles scale with the cell. Before, the grid was 720 px wide on any screen and only Mon to Wed were visible.
- **Commit:** `bfb8935`
- **Checked:** Browser at 1440, 412 and 360 px: grid width equals dialog width (894, 334, 282 px). 161 tests pass.

![F1 before and after, 412 px](overnight-screenshots/F1-ba0.jpg)

### F3. Pages survive a dropped connection

- **What changed:** The server now keeps a page for 2 minutes after its connection drops (NiceGUI's default is 3 seconds; `NUTRITION_RECONNECT_SECONDS` changes it). Online, coming back to the tab reconnects immediately instead of waiting for the next retry.
- **Commit:** `6c9a023`
- **Checked:** Opened the add sheet, cut the connection for 8 and for 30 seconds, reconnected. Before: the page reloaded both times and the sheet was gone. After: no reload, the sheet is still open at the same step. This simulates a drop in a desktop browser; switching apps on your phone is on the checklist in section 2.

### F7. Goals fits narrow screens

- **What changed:** Cards no longer force a 360 px width, and each threshold field is wide enough for its label (was cut to 'Unhealthy l…').
- **Commit:** `4c19328`
- **Checked:** Browser at 1440, 412, 360: nothing clipped (was 88 clipped elements at 360).

![F7 before and after, 360 px](overnight-screenshots/F7-ba0.jpg)

### F6. Plan a day fits a phone

- **What changed:** Columns and dialogs no longer force 320 to 400 px; they shrink to the screen. Plan now highlights Today in the navigation (it opened under Foods).
- **Commit:** `0017038`
- **Checked:** Browser at 1440, 412, 360: nothing clipped (was 53 clipped elements at 360, 2 at 412).

![F6 before and after, 360 px](overnight-screenshots/F6-ba0.jpg)

### F16a. Entry dialog: values stay on their line; 0 g is refused

- **What changed:** In the entry dialog 'Saturated fat' no longer pushes its value to the next row. Logging or saving 0 g (or more than 10 kg) now shows a warning instead of creating an entry.
- **Commit:** `a5e290e`
- **Checked:** Browser at 412 and 360. New unit test for the amount rule; 163 tests pass.

![F16a, entry dialog at 412 px](overnight-screenshots/F16a-img0.jpg)

### F9a. Whole percentages on pie charts

- **What changed:** Pie labels and tooltips show 11% instead of 10.78%.
- **Commit:** `5670adc`
- **Checked:** Browser at 412 px on the Insights page.

### F15a. Readable yellow badges

- **What changed:** PRELIMINARY and ESTIMATE badges use dark text on yellow; white on yellow had a contrast of 2.1:1, the new pair is about 7:1.
- **Commit:** `5670adc`
- **Checked:** Browser at 412 px.

![F15a, Today at 412 px](overnight-screenshots/F15a-img0.jpg)

### I4a. Weekday highlight needs 3 logged days

- **What changed:** 'You eat about X% more on Fridays' is only shown when that weekday was logged at least 3 times in the range, so one odd day can't create a habit.
- **Commit:** `5670adc`
- **Checked:** Two new tests in tests/test_highlights.py.

### I8. Planner suggests at most 2 portions

- **What changed:** The 'next food' suggestion in Plan a day tries 1 or 2 portions of a food, not up to 6 (it suggested 1,740 g of one dinner). 'Compute best planning' is unchanged.
- **Commit:** `5670adc`
- **Checked:** New test in tests/test_planner.py. To undo: set `_MAX_SUGGESTED_PORTIONS` in planner.py back to 6.

### F18. Startup no longer waits for a photo download

- **What changed:** Foods whose photo is still a web address are fetched in a background thread after startup. Before, each start waited up to 8 seconds per such food (you have one).
- **Commit:** `7ca14d7`
- **Checked:** New test in tests/test_db.py; passes on SQLite and Postgres.

### F2/I1. Add sheet opens on recent foods

- **What changed:** The sheet now opens on the 18 foods you logged most recently and often, each with the amount you used last time; one tap goes straight to the amount step with that amount filled in, for the exact variation. Search is accent-insensitive, matches every word, ranks names that start with what you typed first, and draws the best 24. 'Browse all 115 foods' still shows everything. The ingredient picker is capped at 36 tiles the same way.
- **Commit:** `cd85bfd`
- **Checked:** On your data at 412 px: opens in 0.45 s (was 1.2 to 1.5 s) and is 1,360 px tall (was 12,792 px). Tapping a recent food opened the amount step at 90 g, the last amount. Tests: tests/test_foodsearch.py (5), recent_foods in tests/test_db.py, all 292 pass on SQLite and Postgres.

![F2/I1 before and after, 412 px, sheet just opened](overnight-screenshots/F2-I1-ba0.jpg)

![F2/I1, search for 'kwa' at 412 px](overnight-screenshots/F2-I1-img0.jpg)

### I2. Today: the numbers you log for are on the first screen

- **What changed:** Under the date there is now a strip with calories left (or over), protein so far and the grade so far; tap it for the day's insights. It shows below 1,024 px, where the summary used to sit under all entries. Entry tiles show their calories. The amount step shows calories and protein for the chosen amount and updates as you change it. The two large 'Open in Plan a day' buttons became one small calendar button with both options in a menu.
- **Commit:** `1705975`
- **Checked:** Browser at 1440, 412, 360 on 17 November: nothing clipped. Tests pass, including the query-count test for Today.

![I2 before and after, Today at 412 px](overnight-screenshots/I2-ba0.jpg)

![I2, amount step at 412 px](overnight-screenshots/I2-img0.jpg)

### I3/F4. New day-grade formula behind a setting, plus a breakdown

- **What changed:** A Settings page (linked from Goals) lets you choose the grade formula. **Classic stays the default, so none of your numbers changed.** The new formula does two things: a miss past the unhealthy edge counts logarithmically instead of in a straight line, and before 20:00 today is graded only on what can't be undone (too much sugar, saturated fat, salt, calories), with what is still short listed as 'still to come'. For both formulas the grade card now shows where the points went, per nutrient. **What the new formula changes on your data (96 finished days):** average grade 6.42 to 6.57, median 7.3 to 7.45; 39 days rise, by at most 0.8, none fall; days under 3.5 go from 24 to 22. That is less than I expected in the review: your low days come from several moderate misses added together (mostly the saturated-fat band with its weight of 2.0), not from one nutrient far past its edge, so compression alone does not remove the two modes. The visible difference is during the day: at 1,621 of 3,600 kcal classic says 3.3 'Tough day', the new formula says 10.0 'so far'.
- **Commit:** `65ad961`
- **Checked:** Browser at 1440, 412, 360. 11 new tests in tests/test_planner.py (formulas agree up to the unhealthy edge, losses add up to the points lost, classic ignores the unfinished flag); the snapshot of every query is unchanged. To switch: Settings, Day grade. To remove entirely: revert this commit.

![I3/F4 before and after, Today at lunchtime, 412 px: classic (left), new formula (right)](overnight-screenshots/I3-F4-ba0.jpg)

![I3/F4, Settings at 412 px](overnight-screenshots/I3-F4-img0.jpg)

### F8. Food detail tables fit a phone

- **What changed:** Both tables keep every value on one line. Ranks read '#19/40' instead of '#19 of 40' over three lines. A table that is still wider than the card scrolls sideways inside it, with the row label pinned and a 'swipe' hint on phones. The 'Average intake' headers are two short lines.
- **Commit:** `b1fd15e`
- **Checked:** Browser at 1440, 412, 360: nothing clipped (was 12 clipped cells at 412, 28 at 360).

![F8, food detail tables at 412 px, before (left) and after (right)](overnight-screenshots/F8-img0.jpg)

### F9. Pie charts on a phone

- **What changed:** On every page with a pie (Insights, Patterns, food detail, Plan, Alcohol): the nutrient picker is a row of chips instead of an eight-line list, the pie is about twice as large, and the legend is a plain list under the chart with each slice's name, amount and share. Long names wrap; nothing overlaps the photos or is cut off. Desktop is unchanged. This closes your TODO 3.
- **Commit:** `0623375`
- **Checked:** Browser at 1440, 412, 360 on Insights, Patterns, a meal page and Alcohol: nothing clipped, no label over the legend. Tests pass.

![F9, 412 px: Insights, Patterns; 360 px: Insights; 1440 px: Insights](overnight-screenshots/F9-img0.jpg)

![F9, the same area before, 412 px](overnight-screenshots/F9-img1.jpg)

### F10. Trends calendar and food flow on a phone

- **What changed:** The calendar now opens scrolled to the newest weeks (the script that should do this never found its element), and its colour legend is the breakdown under it instead of a strip inside the chart that scrolled out of view. In the food flow, long names are cut with an ellipsis instead of running across the links. Both charts still scroll sideways on a phone, and now say so.
- **Commit:** `84240ff`
- **Checked:** Browser at 1440, 412, 360. The flow cannot fit three labelled columns in 412 px, so it is a scroll with a hint, not a fit.

![F10, 412 px, before and after: calendar (left pair), food flow (right pair)](overnight-screenshots/F10-img0.jpg)

### F11. Explorer chart survives an extreme day

- **What changed:** When one day is far above the rest, the value axis ends at 1.25 times the 95th percentile (never below the goal's unhealthy edge), and that day is drawn as an arrow on the top edge with its real number in the tooltip. Your own data has no such day (largest 5,941 kcal against a 95th percentile near 5,200), so your charts look the same today.
- **Commit:** `5f512fa`
- **Checked:** Unit tests in tests/test_trend_stats.py. Browser check on the synthetic data set from the review, which has an 8,249 kcal day: the axis ends near 4,000 instead of 10,000.

![F11, explorer with a synthetic 8,249 kcal day, 1440 px](overnight-screenshots/F11-img0.jpg)

### F14. Bottom navigation bar on phones

- **What changed:** Below 600 px the row of eight unlabeled icons is replaced by a bar fixed to the bottom of the screen: Today, Foods, Patterns, Trends and More. More holds Home, Diary, Plan a day, Leaderboards, Compare foods, Goals, Alcohol and Settings; Diary, Plan and Compare were not reachable from the navigation before. On wider screens the top icons stay, now with their name as a tooltip and for screen readers, plus a Settings icon. Today gets a floating add button on phones, so adding stays under your thumb when the list is long.
- **Commit:** `8cdfd68`
- **Checked:** Browser at 1440, 412, 360: nothing clipped; the page keeps 96 px of room under the last card so the bar never covers content. Tests pass.

![F14, 412 px: before, after, and the More menu; below: the top icons at 1440 px](overnight-screenshots/F14-img0.jpg)

### I5. A dark theme

- **What changed:** The app now has a real dark palette. By default it follows your device; Settings has an Appearance choice (follow my device, light, dark) that is saved with your data. Cards, text, lines, the page backdrop, progress-bar tracks and every chart are redrawn in the dark palette; signal colours (green, amber, red, orange) are the same in both. Technically: the neutral colours became CSS variables, and charts, which can't read those, get the real colours swapped in on the server. To know your device's mode the browser stores it in a cookie; the very first visit in dark mode reloads once. The light theme is pixel-for-pixel what it was on the pages I compared (Home, Today, Trends).
- **Commit:** `978a042`
- **Checked:** Every page plus the add sheet, amount step and day picker in dark at 412 px, Home and Trends at 1440 px. 13 new tests in tests/test_theme.py, including every palette on three pages. Not checked: your phone's own browser (see section 2).

![I5, dark at 412 px: Home, Today, Trends, Patterns](overnight-screenshots/I5-img0.jpg)

![I5, dark dialogs at 412 px: add sheet, amount, day picker](overnight-screenshots/I5-img1.jpg)

![I5, Trends in dark at 1440 px](overnight-screenshots/I5-img2.jpg)

### I4/A7. Insights: what moves your grade, honest correlations, a typical day

- **What changed:** **New on Trends, 'What moves your grade'.** Left: for each food you ate on at least 8 days, what your average grade would have been with half as much of it (on your data: chocoladekoekjes +0.24, speculaas +0.20, geraspte kaas +0.19). This is exact arithmetic with the grade's own formula. Right: your average grade on days with a food against days without (druiven 9.3 on 9 days, kip shoarma 9.1 on 12 days; biscuits 3.3, speculaas 4.8). That side is labelled as company, not cause, and ingredients that are always eaten together share one line. Both follow the selected range. **'What moves together'** now opens on calories against saturated fat (r = 0.76 on your data) instead of sugar against the grade, which was circular; it shows the number of days and the 95% interval of r, and warns when you pick the grade against one of its own inputs. **Patterns:** the headline grade is now the median of your daily grades (7.2 on all your data) instead of the grade of your average day (7.9); the old number and the reason it is kinder are in the line under it. The weekday highlight already needs 3 days (I4a).
- **Commit:** `b74eac6`
- **Checked:** Browser at 1440, 412, 360 and after switching the range. Tests: tests/test_levers.py (5), interval and median in tests/test_trend_stats.py; 210 pass. The numbers match the ones I calculated by hand for the review. To undo the Patterns headline: revert this commit's change to pages/patterns.py.

![I4/A7, 412 px: the new section; the relation with its interval; the Patterns headline](overnight-screenshots/I4-A7-img0.jpg)

### F13. Undo for remove and 'mark as eaten'

- **What changed:** Removing an entry, or tapping a planned food (which marks it eaten), now shows a bar for seven seconds: 'Removed M&M's · Undo'. Undo puts the entry back in its old place in the day, with its ingredient or nutrient tweaks, or makes the food planned again. Removing a planned food with the small × goes through the same path.
- **Commit:** `afa0bcc`
- **Checked:** Browser at 412 px: removed an entry (12 tiles to 11), tapped Undo (back to 12, same position); marked a planned food eaten and undid it. Two new tests in tests/test_db.py, on SQLite and Postgres.

![F13, the undo bar at 412 px](overnight-screenshots/F13-img0.jpg)

### F12. Equal goal thresholds no longer collapse the grade

- **What changed:** When a goal's healthy and unhealthy thresholds are the same number, one gram past it used to score the whole day 1.0 (a division by a millionth). Now it costs one band, growing from there. None of your current goals has equal thresholds on a side that counts, so your grades are unchanged; the snapshot of every query confirms it.
- **Commit:** `7f685f7`
- **Checked:** New test in tests/test_planner.py; snapshot test unchanged.

### F17/I7. Foods page: search and a compact phone layout

- **What changed:** The Foods page has a search field (same matching as the add sheet: accents ignored, every word must match). On a phone the seven large action tiles are replaced by one 'Add product' button and a menu with the other six actions, and food tiles are three across instead of two. The page went from 15,819 px to 8,622 px tall at 412 px, and the first foods are on the first screen. Wider screens keep the tiles.
- **Commit:** `d4c2724`
- **Checked:** Browser at 1440, 412, 360: nothing clipped; searched 'kaas' (3 results, normal-sized tiles); opened the menu. Tests pass.

![F17/I7, 412 px: before, after, a search, the actions menu](overnight-screenshots/F17-I7-img0.jpg)

### A2b. Diary: jump to a date

- **What changed:** The Diary has a 'Go to a date' button that opens the month calendar; picking a day restarts the feed at that day and keeps scrolling back from there, with a 'back to today' link. The infinite scroll itself is unchanged.
- **Commit:** `a75662e`
- **Checked:** Browser at 1440 and 412: jumped to 15 October, the feed starts there; 'back to today' returns to the top. Tests pass.

![A2b, Diary after jumping to 15 October, 412 px](overnight-screenshots/A2b-img0.jpg)

### A1. Again from the day before

- **What changed:** The add sheet has a new row under the recent foods: "Again from yesterday" (or from the day before whichever day you are filling in). It lists that day's entries with amount and kcal; tick the ones you are having again and they are added in one go, each with the same grams and the same ingredient or nutrient tweaks. Works for planned entries too. New `db.copy_entries_to_day(ids, day, planned=False)`, one transaction, all or nothing.
- **Commit:** `37e7a92`
- **Checked:** Test for the batch copy on SQLite and Postgres (amounts, tweaks kept, source day untouched, planned copies, empty list). In the browser at 412, 360 and 1440: ticked two foods, tiles on the day went from 4 to 6.

![A1, Tick and add (412)](overnight-screenshots/A1-img0.jpg)

![A1, Where it sits in the sheet](overnight-screenshots/A1-img1.jpg)

### A3. Notes that don't get forgotten

- **What changed:** Home shows a small amber card when any day still has a note ("2 days with a note still to enter"), with the day and the first line of each note; tapping one opens that day. It disappears when the notes are emptied. You have no notes at the moment, so you will only see it once you write one. New `day_notes.days_with_notes`.
- **Commit:** `aee521f`
- **Checked:** Test on SQLite and Postgres (newest first, limit, cleared when emptied). Browser at 1440, 412, 360 and dark, with two sample notes in the scratch copy (removed again afterwards).

![A3, Home, light and dark on a phone, and desktop](overnight-screenshots/A3-img0.jpg)

### A2. Days that were not fully logged

- **What changed:** A day can be marked "not fully logged" on its Today page. It stays in the Diary, the calendar and on Today, but `db.daily_totals_range` skips it, so Trends, Patterns averages, Home and the highlights leave it out. A past day that ended under the "unhealthy low" of your calorie goal gets an amber suggestion (18 Nov, 1,725 kcal, does); nothing is flagged automatically. New table `day_flags` (migration 0005, additive). On your data, flagging 18 Nov moves the all-time average from 4,084 to 4,109 kcal and the Patterns grade from 7.2 to 7.3. Food counts (Most eaten) still include flagged days.
- **Commit:** `cd79961`
- **Checked:** Tests on SQLite and Postgres: flag, statistics without the day, `include_partial=True` gives it back, unflag restores everything; `planner.looks_partial`; migration up/down test. Browser at 1440, 412, 360 and dark; set and cleared the flag on 18 Nov in the scratch copy.

![A2, Suggestion, and after marking (412)](overnight-screenshots/A2-img0.jpg)

![A2, Patterns before and after flagging 18 Nov](overnight-screenshots/A2-img1.jpg)

### N2. Body weight and energy use

- **What changed:** New page Weight (top bar, More on a phone, and a card on Home): type your weight, Save. It shows the weigh-ins, a trend line (a running average over about a week) and the change in 7 and 30 days. From six weigh-ins across two weeks it estimates how much energy you use per day: your average logged intake minus what the weight slope says you stored or lost (7,700 kcal per kg), with a 95% interval from the slope's standard error (t-distribution), and it compares that with your calorie goal. Days marked not fully logged and today are left out of the intake. New table `body_log` (migration 0006, additive); maths in `nutrition/body.py`. The screenshots use invented weigh-ins, removed again afterwards; your database has none yet.
- **Commit:** `dd1fcce`
- **Checked:** Tests for storage (SQLite + Postgres), trend, slope and error, the estimate on a known steady loss, interval widening with noise, and the too-little-data messages. Browser at 1440, 412, 360 and dark: saved 80.4 kg, removed it; a typo of 804 is refused (it was first silently clamped to 400 and saved; fixed before commit).

![N2, Weight on a phone](overnight-screenshots/N2-img0.jpg)

![N2, Weight on desktop](overnight-screenshots/N2-img1.jpg)

![N2, Dark](overnight-screenshots/N2-img2.jpg)

![N2, Empty state](overnight-screenshots/N2-img3.jpg)

### N1. Assistant: the read-only tool layer

- **What changed:** No chat and no API key, as agreed. `nutrition/assistant.py` is the layer a model would call later: eight tools (`list_nutrients`, `get_goals`, `search_foods`, `day_summary`, `period_summary`, `daily_values`, `top_contributors`, `weight_log`), a description of each in the JSON-schema shape that tool-calling APIs take (`assistant.TOOLS`), and one entry point `assistant.call(db, name, arguments)` that returns `{"error": ...}` instead of raising on bad input. Nothing in it writes. Example on your data: `top_contributors(saturated_g, last 30 days)` gives grated cheese 8%, speculaas 7%, chocolate cookies 5%, eggs 4%, M&M's 4% of 1,634 g; `day_summary(2026-11-17)` gives 7.2 with sugar −2.6 and saturated fat −0.2.
- **Commit:** `4f4442b`
- **Checked:** Tests on SQLite and Postgres: schemas match the function signatures, day totals and entries add up, period averages agree with daily values, flagged days are left out, contributors add up and meals are split, eight kinds of bad input return an error, and the source contains no write call. Not visible in the app.

### N4. Install to the home screen (small part)

- **What changed:** The app now has a web app manifest (`/manifest.webmanifest`: standalone window, opens on Today, shortcuts for Log food and Weigh in), real icons in 192 and 512 px plus a maskable one for Android and an Apple touch icon, and a PNG favicon instead of the emoji. The status bar colour already followed the theme (I5). In Chrome on your phone: menu, "Add to home screen" (or "Install app"). The offline quick-log page (the large part of N4) is not built.
- **Commit:** `ccc632e`
- **Checked:** Test that the manifest lists icons that exist in the stated sizes and that the route is registered. On the running app: manifest and icons return 200, every page links the manifest. Installing itself can only be tried on your phone on the hosted site (it needs HTTPS).

![N4, Icon, and the maskable version Android crops](overnight-screenshots/N4-img0.jpg)

### I10. Code health where it bites

- **What changed:** Two of the four points. (1) Opening a food ran 25 queries for its statistics (each period asked again for its count, grams and logged days); `db.food_log_stats` now loads once and slices in Python: 6 queries. On your data, for five foods, the results are byte-for-byte the same as before, and the snapshot fingerprint is unchanged. (2) Adding a custom food "just this once" was three separate writes; it is now `db.add_custom_entry`, one transaction. Not done: the stale sodium value in the nutrient override (harmless while sodium is hidden) and a "day ends at 04:00" setting (a behaviour change you did not ask for).
- **Commit:** `13f762d`
- **Checked:** Old and new statistics compared on your database (identical JSON); snapshot and round-trip tests on SQLite and Postgres; a test that a failure halfway through the custom add leaves no food and no entry behind. Custom add tried in the browser at 412.

### I6. One consistent look (part)

- **What changed:** Three of the listed points. (1) The threshold bars (Insights, Patterns, Plan a day) no longer print a percentage of "ideal"; under the number they say "in range", "1 g over the healthy range", "22.9 g over your limit", "20 g to go" or "under your minimum" (`stats.goal_status`, `ui.goal_phrase`). (2) On those bars the number is in ink; colour is left to the bar (this is the F15 point about nutrient colours on numbers). (3) On Today the totals cards fill the summary column like the grade card instead of stopping at 290 px. Nutrient pickers became chips in F9 and the plan buttons were folded in I2. Not done: the Home grid on desktop is still uneven (it gained a Weight card and lost nothing), and section titles still mix two styles.
- **Commit:** `5af1b53`
- **Checked:** Test for `goal_status` at every edge. Browser at 1440, 412 and 360 on Insights, Today, Plan and Patterns; no clipped elements.

![I6 before and after, Insights (412)](overnight-screenshots/I6-ba0.jpg)

![I6, Today on desktop, before (top) and after](overnight-screenshots/I6-img0.jpg)

### F16b. Names for icon buttons, alt text for photos

- **What changed:** The rest of F16. 42 buttons that are only an icon (close, back, previous, next, less, more, delete, ...) had no name for a screen reader. `theme.Button` now gives every icon-only button a default `aria-label` from its icon (`theme.ICON_LABELS`); a label set by the page still wins. Food photos get an empty alt text, because the name is printed next to each one. Nothing changes visually. The 24 px buttons on the Foods cards were already gone after F17/I7: on Today, Foods, a food page and Leaderboards no button is smaller than 32 px.
- **Commit:** `14c514d`
- **Checked:** New test opens 13 pages and fails on any icon-only button without a name or photo without alt. In Chrome at 412 on four pages: 0 unnamed buttons, 0 images without alt, 0 targets under 32 px.

### N3. A weekly review

- **What changed:** New page Weekly review (a row at the top of Home, and under More on a phone; `/week`). For the last full Monday-to-Sunday week: the average day grade against the week before, a tile per day with its grade (tap to open the day), the best and the hardest day with the nutrient that cost most, one thing that went well (most days gained inside the healthy range), one thing to watch, a table of every goal nutrient against the week before with days in range, your two biggest levers over the last four weeks (from A7), and loose ends: days marked not fully logged, notes still to enter, the weight trend. "Week before" steps back through history. For 9 to 15 November it reads: 5.4, 1.0 down; best Tuesday (9.7), hardest Friday (1.7, saturated fat); sugar in range on 2 of 7 days; levers chocolate cookies +0.38 and speculaas +0.30. Logic in `nutrition/review.py`; nothing is stored, it is computed when opened, so there is no Monday job.
- **Commit:** `5117ae2`
- **Checked:** Tests for the week boundaries, a week against the week before, no earlier week, an empty week and a perfect week. Page, round-trip (fixed number of queries) and accessibility tests include `/week`. Browser at 1440, 412, 360 and dark on your data, including an early week in August.

![N3, Weekly review (412)](overnight-screenshots/N3-img0.jpg)

![N3, Desktop](overnight-screenshots/N3-img1.jpg)

![N3, Dark](overnight-screenshots/N3-img2.jpg)

![N3, The row on Home](overnight-screenshots/N3-img3.jpg)

### I9. Leaderboards: rank what changed

- **What changed:** Leaderboards now opens on a new mode, "What you ate": the ten foods that supplied the most of a nutrient in the last 7, 30 or 90 days (meals split into ingredients, variations of one product added together), each with its share and how many places it moved against the same number of days before (▲3, ▼1, NEW), and below it the foods that left the top ten. Tap a row to open the food. The two existing modes (By nutrient, Nutrient mix) are unchanged, one tap away. I did not move the library rankings into Foods as sort options: that would remove something that works. For saturated fat over your last 30 days: chocolate cookies 124 g (9%, up 3), grated cheese 98.7 g, speculaas 98.5 g, M&M's 67.6 g (up 10).
- **Commit:** `f8e1770`
- **Checked:** Tests for the ranking (gained, lost, new, dropped, ties, empty) and for merging variations. Page, round-trip and accessibility tests. Browser at 1440, 412, 360 and dark on your data; switched nutrient, period and mode.

![I9 before and after, Leaderboards (412)](overnight-screenshots/I9-ba0.jpg)

![I9, Desktop](overnight-screenshots/I9-img0.jpg)

## 2. Test on my phone

_Nothing yet._

## 3. Decisions I made for you, and how to undo each

_Nothing yet._

## 4. Skipped or abandoned

_Nothing yet._

## 5. For you to do before merging

_Nothing yet._

## 6. Next time

_Nothing yet._
