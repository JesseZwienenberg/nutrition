# Overnight report

Started on 21 November 2026 after your "go". The code is on the `overnight` branch ([PR #9](https://github.com/JesseZwienenberg/nutrition/pull/9), draft, not merged). Nothing touched `main`, so nothing is online yet.

**In short:** 35 entries below cover the review items that are done (some entries cover two IDs, some IDs are split over two entries), in 41 commits. The test suite grew from 161 to 263 tests (433 runs with Postgres), all green, also on GitHub. Three new tables, all additive: `settings`, `day_flags`, `body_log`. No new dependencies, no paid services, no API keys.

Every visible change was checked in a headless Chrome at 1440, 412 and 360 px, and in the dark theme, on a copy of your database (with generated placeholder photos, because your photo folder isn't part of the file). The full test suite ran before every commit, on Postgres as well for every change to `db.py`, `schema.py` or a migration. At the end I opened all 17 pages once more at the three widths and in dark: no errors and no clipped elements.

What I could not check: a real phone. Touch, the keyboard, the status bar, installing to the home screen and the reconnect after switching apps behave differently there. Section 2 lists what to try, riskiest first.

## 1. Done

36 items so far, in the order they were done. Before is on the left, after on the right.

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
- **Commit:** `d029b49`
- **Checked:** Browser at 412 px on the Insights page.

### F15a. Readable yellow badges

- **What changed:** PRELIMINARY and ESTIMATE badges use dark text on yellow; white on yellow had a contrast of 2.1:1, the new pair is about 7:1.
- **Commit:** `b7dd822`
- **Checked:** Browser at 412 px.

![F15a, Today at 412 px](overnight-screenshots/F15a-img0.jpg)

### I4a. Weekday highlight needs 3 logged days

- **What changed:** 'You eat about X% more on Fridays' is only shown when that weekday was logged at least 3 times in the range, so one odd day can't create a habit.
- **Commit:** `36f426c`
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

### FB. Changes after your feedback (21 Nov, morning)

- **What changed:** (1) Threshold bars show the percentage of ideal again; a small second line with the grams appears only outside the healthy range. (2) Patterns leads with the grade of your average intake again (7.9), with 'Daily grades: mean 6.4, median 7.2' under it and no explanation. (3) Recent foods in the add sheet show a product once; a product with several variations opens the 'which one' step. (4) Weekly review: the headline is the grade of the week's average intake, with mean and median of the daily grades under it; the table became a strip of seven days per nutrient, coloured by where the day landed, with the average and an arrow against the week before; the levers are computed over the week itself ('What cost most this week').
- **Commit:** `e9897dd`
- **Checked:** Tests on SQLite and Postgres (436 runs). Browser at 1440, 412, 360 and dark.

![FB, Weekly review after feedback (412)](overnight-screenshots/FB-img0.jpg)

![FB, Add sheet, variant step, bars, Patterns](overnight-screenshots/FB-img1.jpg)

## 2. Test on my phone

On the hosted site these only work after merging, so test locally first: start the app on your PC (`run.bat`), and open `http://<your PC's address>:8080` on your phone on the same Wi-Fi. Riskiest first.

1. **Dark theme (I5).** With your phone in dark mode, open the app in a fresh tab. The first visit may flash light and reload once (it has to learn what your device prefers; after that a cookie remembers). Check: every page is readable, charts have light text, no white boxes. Then Settings → Appearance → Light, and back.
2. **Switching apps (F3).** Open the add sheet, type half a search, switch to another app for 20 to 60 seconds, come back. Expected: the sheet is still there and works. After more than two minutes the page reloads, as before.
3. **Bottom bar (F14).** It should sit above the phone's gesture bar, not under it, and the orange + on Today should not cover anything you need. Try More → each page.
4. **Add sheet (F2/I1, A1).** Add food: recent foods appear at once with the amount of last time; typing searches all 115 foods; "Again from yesterday" lets you tick several and add them in one go. Check that the keyboard does not cover the Add button.
5. **Undo (F13).** Remove an entry: an Undo bar shows for 7 seconds. Tap it: the entry is back with its tweaks. Same for tapping a planned food by accident.
6. **Day picker (F1)** on Today and in the Diary ("Go to a date"): seven columns, nothing cut off.
7. **Not fully logged (A2).** Open 18 November: it suggests the mark. Set it, look at Patterns (the "Least" records should no longer be that day), and unset it if the day was complete.
8. **Weight (N2).** Type a weight with the phone's number keyboard (comma and point), Save, remove it again.
9. **Food page tables (F8)**, **pie charts (F9)**, **Trends calendar and flow (F10)**: these still scroll sideways inside their own card where the content is wider than a phone; the page itself should not.
10. **Weekly review (N3)** and **Leaderboards → What you ate (I9)**: do the numbers match what you remember of last week?
11. **After merging: install (N4).** In Chrome on the hosted site: menu → Add to home screen. It should get the orange fork-and-knife icon and open without browser bars. I could not test this at all; it needs HTTPS and a real phone. If the Google sign-in blocks the manifest, the app still works, it just won't offer to install.

## 3. Decisions I made for you, and how to undo each

You said "go", so the five defaults from the plan apply. Each line says how to undo it.

| Decision | Why | Undo |
|---|---|---|
| **Day grade: new formula exists, classic stays the default.** | You asked that changes to numbers are easy to bring back. | Nothing to undo. Try it at Settings → Day grade → New; switch back the same way. |
| **The grade breakdown ("where the points went") shows for both formulas**, and replaces the one-line "Mainly held back by sugar". | It explains the number instead of changing it. | Revert `65ad961` (takes the formula switch with it). |
| ~~Patterns headline is the median of your daily grades~~ **Reversed after your feedback:** the grade of your average intake leads again; mean and median of the daily grades are the line under it. | Your call. | – |
| **Bottom bar on phones: Today, Foods, Patterns, Trends, More.** Home moved under More and the logo. | Patterns is the page you open most. | Change `theme._TABS` (one line). |
| **Dark theme follows your device.** | You use dark mode a lot. | Settings → Appearance → Light. |
| **The page waits 120 s for a lost connection** instead of 3 s. | Switching to the scale app or camera no longer reloads the page. Costs a little server memory per open tab. | Set `NUTRITION_RECONNECT_SECONDS=3`. |
| **Add sheet opens on recent foods**, not on the whole library; search shows the best 24. | Building 115 photo tiles on every keystroke was the slow part. | "Browse all 115 foods" is at the bottom of the sheet. Constants `SHEET_RESULTS`, `PICKER_RESULTS`. |
| **Planner suggests at most 2 portions of one food.** | It proposed 1,740 g of one dinner. | `planner._MAX_SUGGESTED_PORTIONS`. |
| **"Usually on Saturdays" highlights need 3 logged days**, not 1. | One Saturday is not a habit. | `highlights._WEEKDAY_MIN_DAYS`. |
| **Until 20:00, the new formula grades today only on what can't be undone.** Classic is unaffected. | A 2.4 at lunchtime says nothing. | `today.GRADE_COUNTS_FROM_HOUR`, or stay on classic. |
| **An entry of 0 g or more than 10,000 g is refused.** | Typos. | `today.MAX_ENTRY_GRAMS`. |
| **Explorer chart caps its axis** when one day is far above the rest (the bar is cut and labelled). | One 8,000 kcal day flattened every other day. | Revert `5f512fa`. |
| **Days marked "not fully logged" leave every statistic.** Nothing is marked automatically; the app only suggests it. | Your wish from the review (A2). | Unmark the day, or never use it. |
| **Energy-use estimate counts 7,700 kcal per kg** and looks at the last 6 weeks. | The usual rule of thumb; the page says so. | `body.KCAL_PER_KG`, `pages/weight.WINDOW_DAYS`. |
| **Weekly review is computed when you open it**, for the last full Monday-to-Sunday week. | No scheduled job, nothing stored. | – |
| **Leaderboards opens on "What you ate"**; the library rankings are one tap away, unchanged. | You said the page was static. | `state["mode"]` default in `pages/leaderboards.py`. |
| **`ui.button`, `ui.image` and `ui.echart` are replaced app-wide by thin subclasses in `core/theme.py`** (button names for screen readers, alt text, chart colours per theme). | One place instead of 80 call sites. | Remove the three assignments at the bottom of `theme.py`. |
| **Threshold bars: the percentage of ideal is back** (your feedback); outside the healthy range a small second line says by how many grams. | Your call. | – |

Two findings from the review turned out differently once I built them, and I changed course:

- **F3** said a 2-second drop reloads the page. Partly my test's fault: reconnecting by hand without the message id makes NiceGUI reload. The real cause on a phone is the 3-second limit, which is now 120.
- **I3** expected the new grade formula to fix the "half your days score under 4" pattern. It doesn't: on your data the mean goes from 6.42 to 6.57, 39 days rise by at most 0.8 and none fall. The low grades come from your saturated-fat band (28 / 40 / 55 g, weight 2.0) against an intake around 50 g. That is a goal you chose, not a formula bug. If the grades feel too harsh, the lever is that band or its weight on the Goals page.

## 4. Skipped or abandoned

**Left out on purpose (as agreed in the plan):**

- **Assistant chat (N1).** No API key, no paid service tonight. The read-only tool layer is built and tested, so the chat is the next step, not a rewrite.
- **Backups (A8).** Not built. Until then: locally your data is `data/nutrition.db` plus `data/food_images/`; copy both. Online, Neon keeps point-in-time history on its own (check the retention of your plan in the Neon console), and `scripts/migrate_to_cloud.py` has a `--source` option, so it should be able to copy the hosted database into a local one (`--source <hosted URL> --target <local URL>`); I did not try that direction.
- **Barcode scanning (A6).** Needs the camera and a decoding library; a dependency I did not want to pick for you.
- **Offline quick-log page (N4, large part).** Only the manifest and icons are done.
- **Time of eating (A4), day types (A5).** New columns you had not approved.
- **Meal history (F5).** Changing how saved meals relate to past days touches your real data; too risky unattended.
- **Experiments (N5).** Needs a table that was not on the approved list.
- **Other users (N6).** The review says: don't build it yet.

**Partly done:**

- **I6 (one consistent look).** Done: bar wording, numbers in ink on those bars, card widths on Today, chips for nutrient pickers (F9), plan buttons (I2). Not done: the Home grid on desktop is still uneven, and section titles still mix a serif and a small grey style.
- **I10 (code health).** Done: food statistics 25 → 6 queries, custom-food add in one transaction. Not done: the stale sodium value in the per-entry nutrient override (harmless while sodium is hidden) and a "day ends at 04:00" setting.
- **I3 (grade).** Energy-relative goals not built (agreed).
- **I9 (leaderboards).** The new period view is there; I did not move the library rankings into Foods.
- **F15.** Yellow badges are readable and bar numbers are in ink. Nutrient colours are still used for some numbers on Home (the macro pills) and in tables on the food page.
- **F10.** The Trends calendar and the food flow still scroll sideways on a phone, now starting at the newest end and with a hint.

**Abandoned after trying:** nothing. One approach was dropped on the way: overriding Quasar's text colour for the dark theme with CSS does not work (its rules win), so the theme sets Quasar's own colours instead.

**Found and fixed while building** (not in the review): the weight field silently turned a typo of 804 kg into 400 and saved it; two variations of one product appeared as two rows in the new leaderboard.

## 5. For you to do before merging

1. **Test locally first.** `git fetch`, `git checkout overnight`, `pip install -e .[dev]`, `pytest`, then `run.bat`. On first start the app runs three migrations on your local `data/nutrition.db`: `0004` (table `settings`), `0005` (`day_flags`), `0006` (`body_log`). They only create new, empty tables; nothing existing is changed. Still: copy `data/nutrition.db` somewhere first, as you would before any update.
2. **Walk through section 2** on your phone.
3. **Merging deploys.** When you merge PR #9 into `main`, GitHub runs the tests and puts it online, and the same three migrations run on the Neon database at the first start. They are safe on real data and were tested on Postgres 16 (up, down and up again).
4. **No secrets, settings or environment variables are needed.** Optional: `NUTRITION_RECONNECT_SECONDS` (default 120).
5. **No new dependencies.** `pyproject.toml` changed only to ship the icon files (`static/*`).
6. **One cookie is new:** `ph_scheme` remembers whether your device is light or dark, so the page is built in the right colours at once.
7. **The PR is a draft.** Mark it ready when you want to merge. I did not merge and did not push to `main`.
8. If you don't want one of the items: every item is its own commit with its ID in the message, so `git revert <hash>` takes out just that one. The hashes are in section 1. Later commits build on the settings table (`8cc09d6`) and the theme (`978a042`); revert those two last, if at all.

## 6. Next time

In the order I would do them:

1. **The assistant chat (N1).** The tools are there. Needed from you: an API key as a Cloud Run secret and a monthly limit. Start read-only ("why was Friday a 1.7?"), then logging with a confirm step.
2. **Backups (A8):** one button for a file with everything, and a restore that you have tried once.
3. **Your saturated-fat goal.** Not code: look at the Goals page with the weekly review next to it and decide whether 28 / 40 / 55 g with weight 2.0 is what you mean. It decides most of your grades.
4. **Weigh yourself for three weeks**, then look at Weight → Energy use. If the estimate is far from 3,600 kcal, the calorie goal is the next thing to change, and energy-relative goals (I3) become worth building.
5. **Time of eating (A4)** and **day types (A5)**: one migration each; A5 fits your weekday/weekend difference of 570 kcal.
6. **Home on desktop (I6 rest):** decide what Home is for now that Today, the weekly review and the bottom bar exist; it could lose half its cards.
7. **Offline quick-log (N4 large)**, only if opening the app still feels slow after F3 and the installed icon.
8. **Meal history (F5)**, with you awake, because it touches past days.
