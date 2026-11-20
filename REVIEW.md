# Nutrition app review

Reviewed at commit `8bbbec6` on 20 November 2026. Analysis only: no code was changed.

**How I tested.** I ran the app locally on SQLite and clicked through it with headless Chrome at 1440, 412, 390 and 360 px. All 161 tests pass. I did it twice:

- **Synthetic data** (56 days, 492 entries, 43 foods, with skipped days, an extreme day and planned entries) for the layout and flow findings. The screenshots numbered 01–21 come from this run; the food photos are generated blobs.
- **Your real database** (97 days from 14 August to 18 November, 857 entries, 115 foods in the add sheet), added afterwards, for everything about insights, grades and habits. Your photo folder wasn't part of the file, so real-data screenshots (22–24) show initials where photos would be.

**Your phone.** A Galaxy S25 Ultra is about 412 px wide in the browser. I re-checked the phone findings at that width. Things that only fail at 360 px are marked as low priority.

Each fix says how I know it: **confirmed** (seen in the running app or measured), **confirmed in the data layer** (reproduced by calling `NutritionDB`), **simulated**, or **inferred** (read from the code only).

---

## 1. Summary

The foundation is better than most personal projects: a clean data layer with one place for every query, real migrations, tests that check query counts per page, and statistics that treat unlogged days as gaps and not zeros. Your data is in good shape too: 97 days without a gap, and not one active product whose calories are more than 20% away from what its macros imply. Desktop is in decent shape, and Trends and Diary are strong pages.

The weak side is the thing you do nine times a day: logging on a phone. The add sheet is a 12,800 px alphabetical list with no memory of what you eat, a short connection drop throws away what you were entering, and several phone layouts are cut off. On the insight side, the day grade has quietly become a saturated-fat meter that bottoms out, and the app's own explanation of your bad days points at the wrong nutrient.

On the big question (nothing is fixed): **keep NiceGUI.** The reload after backgrounding can be mostly softened for free, and a rewrite would cost you 14,500 lines of working, tested UI. The one thing NiceGUI can't do is open instantly or work offline; if that still hurts after the fixes below, add one small offline-capable quick-log page next to it (N4) and leave the rest alone.

### Top 10, in order

| # | Do this | Why |
|---|---|---|
| 1 | Fix the day picker on phones (F1) | On your phone the calendar is 720 px wide in a 362 px dialog: only Mon–Wed are visible. It's also the picker for move and copy. |
| 2 | Keep the session alive across short connection drops (F3) | A 2-second drop reloads the page and discards a half-filled add sheet. This is your "reopen doesn't work great". |
| 3 | Add sheet: recents first, short list (F2, I1) | 68% of what you log on a day you also logged in the previous 7 days, yet the sheet opens on 115 alphabetical tiles, meals first. |
| 4 | Rework the day grade (I3, F4) | Saturated fat causes 43% of all lost points and 18 of 96 days fall off the bottom of the scale. At lunch it calls the day "rough". |
| 5 | Fix the phone layouts that are cut off (F8–F10, F6) | Food detail, every pie chart, the Trends calendar and the food flow lose content at 412 px. |
| 6 | Put calories left and the grade at the top of Today (I2) | They sit about 1,400 px down, below the entries. |
| 7 | A real dark theme (I5) | You use dark mode a lot; today the browser guesses, and the charts don't follow. |
| 8 | Make the insights say true and non-obvious things (I4, A7) | The default relation ("more sugar, lower grade", r = −0.58) is circular and blames the wrong nutrient. |
| 9 | Assistant, phase 1: read-only questions (N1) | Your top wish, and `db.py` already is the tool layer. Start with the cheap, safe part. |
| 10 | A labelled bottom bar for phone navigation (F14) | Eight unlabeled icons, the last one cut off, and Plan, Diary and Compare are not in the nav at all. |

---

## 1b. What your real data says

This is a preview of what the app could tell you and doesn't yet. All numbers are from your database, 14 August to 17 November (the last day, 18 November, looks unfinished and is left out where it matters). These are associations over 96 days, not proof of cause.

**You eat a lot, consistently.** 4,084 kcal a day on average (median 4,028), 157 g protein, 8.8 entries a day. Protein and carbs are in your range on most days.

**Your grade has two modes.** 38 days graded 8.5 or higher, 25 days under 3.5, little in between. The average of your daily grades is 6.4, the median 7.2. Patterns shows "7.9 / 10", which is the grade of your *average day*; that's a different and kinder number.

**The low mode is saturated fat.** It accounts for 43% of all grade points you lose (sugar 25%, calories 11%, salt 9%, fat 9%). On 29 of the 34 days graded under 5 it was the single largest cause. Your average is 49 g against a healthy ceiling of 40 g.

**Where the saturated fat comes from** (per day, averaged over all days):

| Food | g per day | Share | Days eaten |
|---|---|---|---|
| Geraspte kaas (jong belegen) | 4.6 | 9% | 63 |
| Chocoladekoekjes | 3.6 | 7% | 21 |
| Ei (scharrel) | 3.5 | 7% | 58 |
| Speculaas | 3.0 | 6% | 26 |
| Proteïnereep | 1.9 | 4% | 22 |

**Where the sugar comes from:** ontbijtkoek 20 g a day (12%), kwark 17 g (10%, milk sugar), chocopasta 12 g, sports drink 11 g, speculaas 9 g.

**Weekends are a different diet.** Friday to Sunday against Monday to Thursday: 4,428 against 3,861 kcal, 56 against 44 g saturated fat, 180 against 154 g sugar, 27 against 4.5 g alcohol. Average grade about 5.1 against 7.4. Protein is the same on both.

**The trend is down.** Average grade 7.05 in the first half of your history, 5.79 in the second, 5.24 over the last 28 days.

**Levers.** If you had eaten half as much of one food on the days you ate it, your average grade over the whole period would have changed by:

| Food | Change in average grade | Days eaten |
|---|---|---|
| Chocoladekoekjes | +0.24 | 21 |
| Speculaas | +0.21 | 26 |
| Geraspte kaas | +0.20 | 63 |
| Ei (scharrel) | +0.16 | 58 |
| Ontbijtkoek | +0.16 | 67 |

**Good-day and bad-day foods.** On the 12 days with your kip shoarma wraps the average grade was 9.1 and none was under 5. On the 26 days with speculaas it was 4.8; on the 8 days with biscuits, 3.4. Bier appears on 40 days, with an average of 5.6.

**How far to trust the numbers.** 10% of your calories come from foods marked as estimates and another 7.5% from one-off custom foods. 50 of your 160 active products have fibre set to 0; some truly have none, but if labels were skipped, your fibre is undercounted.

**How you log.** 71% of entries are created on the day itself, 19% later, 10% ahead of time. Since late October the busiest logging hour is still 22:00, so the timestamps show when you log, not when you eat.

![Trends on your data, 412 px](review-screenshots/22-real-trends-412.jpg)
![Patterns on your data, 412 px](review-screenshots/23-real-patterns-412.jpg)

---

## 2. Findings

Effort: S = under half a day, M = one to three days, L = a week or more. Impact is for you as the daily user.

### 2.1 Fixes: broken, wrong or ugly

#### F1. Day picker shows three of seven weekdays on a phone
Each day cell has `aspect-ratio:1; min-height:96px`, so the grid is 720 px wide inside a 340 px dialog. It scrolls sideways, but nothing shows that. The same picker is used for "move to another day" and "copy to another day".
- **Why it matters:** jumping to a date, and every move or copy, is broken for four days of the week.
- **Where:** `nutrition/ui.py:735` (`open_day_picker`). Remove the `min-height`, use `grid-template-columns:repeat(7,minmax(0,1fr))`.
- **Effort S · Impact high · Confirmed** (grid 720 px wide; dialog body 362 px at 412, 340 px at 390).

![Day picker on a phone](review-screenshots/06-day-picker-phone.jpg)
![Add sheet and day picker on your data, 412 px](review-screenshots/24-real-add-sheet-and-day-picker-412.jpg)

#### F2. The add sheet renders the whole library every time
Opening "Add food" builds a tile for every food, and each search keystroke rebuilds the grid on the server.
- **Measured locally:** with your 115 foods it opens in 1.2–1.5 s and the list is 12,800 px tall, about 14 screens, with meals filling the first screen. With a synthetic 303 foods it took 4.7–6.2 s. Online it is likely slower.
- **Why it matters:** this is the first step of every log, nine times a day, and it gets worse with every food you add.
- **Where:** `nutrition/pages/today.py:423` (`_sheet_list`), same pattern in `nutrition/ui.py:388` (`_picker_list`). Render recents plus the first ~24 matches; filter in Python and cap the result.
- **Effort M · Impact high · Confirmed** on your data.

#### F3. A short connection drop reloads the page and loses what you were entering
`ui.run(...)` uses NiceGUI's default `reconnect_timeout` of 3 s. After that the server forgets the tab, and the browser reloads on reconnect. I opened the add sheet, chose a food, closed the socket for 2 s and for 8 s: both times the page reloaded and the sheet was gone. On top of that, `idle.py` only reloads a dead page after 20 s of lost connection, checked every 5 s.
- **Why it matters:** switching to the camera, a message or the kitchen scale is exactly this. Online, the reload can also hit a cold start.
- **Where:** `nutrition/main.py:160` (set `reconnect_timeout` to a minute or more; state stays in memory, no extra cost), `nutrition/core/idle.py` (on `visibilitychange` to visible with a dead socket: reconnect at once, don't wait for the timer).
- **Effort S · Impact high · Simulated** by closing the socket in the browser. Real backgrounding on your phone is untested.

#### F4. The daytime grade judges an unfinished day as a finished one
At 966 of 2,000 kcal the Today page shows "5.1 / 10, Rough day, mainly held back by calories, fat, protein" in red, with a small "preliminary" badge. Every morning looks like a failure.
- **Proposal:** before the day is over, grade only what can't be undone (sugar, saturated fat, salt, calories over the ceiling) and show the rest as "still to go". Or show the grade you'd get by adding your median remaining intake for this hour.
- **Where:** `nutrition/pages/today.py:21` (`_grade_card`), `nutrition/planner.py` (`day_grade`).
- **Effort S–M · Impact high · Confirmed.**

#### F5. A meal's totals drift from its ingredients, and edits rewrite history
Two related things:
1. After editing an ingredient, a meal is only flagged "stale". Until you tap recompute, a plain meal entry is totalled from the meal's cached values, while every breakdown uses the ingredients' current values. One entry gave **46.7 g protein in the day total and 72.2 g in the breakdown**.
2. Entries store no snapshot. Editing Kipfilet changed yesterday's protein from 127 g to 161 g. That's right for fixing a typo and wrong when the product itself changed.
- **Proposal:** recompute dependent meals inside `upsert_food` (same transaction) and drop the stale flag. In the food form, offer "changed from today", which saves the new values as a new variation and makes it the default; you already have variations.
- **Where:** `nutrition/db.py` (`upsert_food`, `_mark_dependent_meals_stale`, `totals_for_day`, `expanded_entries`), `nutrition/pages/library.py`.
- **Effort M · Impact low today, medium over time · Confirmed in the data layer.** In your database only two meals are stale, both archived, and no plain entries depend on them, so nothing is wrong right now.

#### F6. Plan a day is cut off on phones
Columns have `min-width:380px`, wider than the screen, and the page clips the overflow. Cards lose their right edge and content.
- **Where:** `nutrition/pages/plan.py:154–219` (use `min(380px,100%)`, the trick `trends/relations.py:64` already uses). The page also highlights the Foods icon in the nav (`plan.py:137`, `active="foods"`).
- **Effort S · Impact low–medium · Confirmed** at 390 and 360. At your 412 px the cards only just fit, with no margin.

![Plan a day on a phone](review-screenshots/11-plan-phone.jpg)

#### F7. Goals cards are wider than a 360 px screen
`minmax(360px,1fr)` forces 360 px cards; at 360 they are clipped, at 390 they touch the screen edge. Field labels are cut to "Unhealthy l…".
- **Where:** `nutrition/pages/goals.py:29`.
- **Effort S · Impact low · Confirmed** at 360 and 390. Fine at your 412 px; only the label truncation remains.

![Goals at 360 px](review-screenshots/13-goals-360.jpg)

#### F8. Food detail tables don't fit a phone
"Nutrition & rankings" wraps "#19 of 40" over three lines and "134 kcal" over two; the coloured bar behind each label looks like a rendering glitch. "Average intake" runs off the card: the last column is cut.
- **Where:** `nutrition/pages/food_detail.py`. On a phone, show rank as "#19" with the total in the header, and drop or stack the per-euro columns.
- **Effort S–M · Impact medium · Confirmed**, also at 412 px, where the "vs avg" column ends at 460 px.

![Food detail on a phone](review-screenshots/12-food-detail-phone.jpg)

#### F9. Pie charts on a phone (your TODO 3 is still open)
Still present at this commit, after PR #8: the legend is clipped on the left ("gere kwark"), long names run out of the card, percentage labels sit on top of the photos, and the pie is small and off-centre. Percentages show two decimals (10.78%).
- **Where:** `nutrition/ui.py:265–320` (`pie_responsive`, `nutrient_pie_chart`); used on Patterns, Insights, food detail, Alcohol and Plan. On narrow screens drop the photo labels and use a plain list under the pie: photo, name, share.
- **Effort M · Impact medium · Confirmed.**

![Pie on Patterns](review-screenshots/08-patterns-pie-phone.jpg)

#### F10. Trends: calendar and food flow lose their right side on a phone
The calendar's legend and last week columns aren't visible at 390 px (`MIN_WIDTH = 600`). The food flow reserves `right: 150` px for labels, so meal names are cut ("Have", "Kip, ri") and the nutrient column is gone.
- **Where:** `nutrition/trends/calendar.py:24`, `nutrition/trends/composition.py:441`.
- **Effort M · Impact medium · Confirmed**, also at 412 px on your data (screenshot 22: the calendar stops in October, the flow cuts "Jore speci").

![Trends on a phone](review-screenshots/09-trends-phone.jpg)

#### F11. One extreme day flattens the explorer chart
A single 8,249 kcal day stretched the axis to 10,000, and the other 51 days became a flat line near the bottom.
- **Where:** `nutrition/trends/explorer.py`. Cap the axis near the 95th percentile (or 1.3 × unhealthy-high) and pin outliers to the top edge with their value.
- **Effort S · Impact medium · Confirmed** with a synthetic outlier.

#### F12. Two equal goal thresholds collapse the grade to 1.0
`_penalty` divides by `max(unhealthy_high − healthy_high, 1e-6)`. With healthy-high = unhealthy-high = 50 g sugar, a day at 51 g scores **1.0**; with the defaults the same day scores 9.9. The Goals page warns about order, not about equal values.
- **Where:** `nutrition/planner.py` (`_penalty`), `nutrition/pages/goals.py`.
- **Effort S · Impact low–medium · Confirmed in the data layer.**

#### F13. Remove and "mark as eaten" are instant and can't be undone
"Remove" deletes at once with no message (the old "Added…" toast was still on screen). Tapping a planned tile marks it eaten with no way back. The 24 px "×" on a planned tile deletes it, inside a tile whose tap means something else.
- **Where:** `nutrition/pages/today.py:192–232` and `:1137`. A toast with Undo covers both.
- **Effort S · Impact medium · Confirmed.**

#### F14. Phone navigation: eight unlabeled icons, the last one cut off
The Alcohol icon is half off-screen with no hint that the row scrolls. Plan, Diary and Compare aren't in the nav at all. Icons have no labels or accessible names. `ui.py:20` still holds an unused `NAV` list commented "Bottom tab bar for the whole app".
- **Proposal:** a fixed bottom bar with four labelled tabs (Today, Foods, Insights, More) and the add button in the middle. It puts logging under your thumb on every page.
- **Where:** `nutrition/core/theme.py` (`_NAV`, `nav_cluster`).
- **Effort M · Impact high · Confirmed.**

#### F15. Low-contrast colours, and colours with two meanings
- Contrast (computed): white on the yellow badges 2.1:1, white on the orange "Add food" button 2.7:1, yellow "Fair" text 2.1:1, carbs-coloured numbers 2.2:1. The usual minimum for text is 4.5:1.
- Numbers are coloured by nutrient (sugar red, carbs orange) next to bars coloured by status (red = too much). A sugar value is always red, good or bad.
- **Where:** `nutrition/core/theme.py`, `nutrition/nutrients.py`, `nutrition/ui.py:784–900`. Keep nutrient colours for chart series only; use ink for numbers and colour for status.
- **Effort S · Impact medium · Confirmed** visually; ratios calculated.

#### F16. Smaller things

![Leaderboards on a phone](review-screenshots/15-leaderboards-phone.jpg)

- **Entry detail:** "Saturated fat" wraps and its value drops to the next row (`today.py`, the two-column grid in `_open_detail`). Confirmed. S.
- **0 g and absurd amounts can be logged:** `add()` has no check (`today.py:849`). Inferred; the data layer accepted a 0 g entry. S.
- **No alt text on any food image** (39 of 39 on Foods), and icon buttons announce their icon name ("calendar_month"). Confirmed. S.
- **Foods cards carry two 24 px buttons explained only by a hover tooltip;** one silently toggles "meal-only". Confirmed. S.
- **Leaderboards:** card titles use two different styles on one page, and rows aren't on a shared grid, so thumbnails shift. Confirmed. S.
- **README is out of date:** says "No menu", has the import section twice, and doesn't mention Patterns, Plan, Diary, Alcohol or Compare. S.

#### F17. Foods is a very long page on a phone
The Foods page is 15,800 px tall with your library, and has no search (I7).
- **Where:** `nutrition/pages/library.py`. Search plus a compact list mode.
- **Effort S–M · Impact low–medium · Confirmed** on your data.
- **Correction:** an earlier version of this review said the Diary renders every day at once. That was wrong. The Diary already loads days in batches as you scroll (`pages/diary.py`, `load_more`); my test script scrolled to the bottom until everything was loaded and I misread the result. The infinite scroll is fine as it is, and there is no need to unload days at the top.

#### F18. A failed photo download is retried at every start
One of your foods still has a web address as its photo (a miljuschka.nl image). `_localize_remote_images` tries to download it at every start, with an 8-second timeout. If that site is slow or refuses the server, every cold start waits for it.
- **Where:** `nutrition/db.py:215`. Try once in the background, or give up after a few failures. Or just give that food a photo.
- **Effort S · Impact low–medium · Confirmed** that the food exists and the retry runs; the delay online is inferred.

### 2.2 Improvements: works, could be clearly better

#### I1. Order the add sheet by what you actually eat
The sheet lists meals, then estimates, then products, A–Z. `popular_foods` already exists (`db.py:882`) but the sheet doesn't use it.
- **Your data:** 68% of the foods you log on a day were also logged in the previous 7 days. Your top 20 foods are 59% of all entries, the top 30 are 69%.
- **Proposal:** open on a "Recent" grid of about 20 foods ranked by recency and frequency, each showing the amount you last used, so one tap plus "Add" logs it. Search below it covers the rest.
- **Not yet:** ranking by time of day. Your entries are still mostly created around 22:00, so the timestamps don't say when you eat. Revisit once you log right after meals (A4).
- **Where:** `nutrition/pages/today.py:384–480`, a new query in `db.py`.
- **Effort M · Impact high.**

#### I2. Put the numbers you log for where you can see them
- On a phone the totals and grade start about 1,400 px down, under the entries and the planned section.
- Entry tiles show "1x, 505g" but no calories. The add sheet's amount step shows no calories for the chosen amount; the edit dialog does.
- Two of the three large buttons at the top are "Open in Plan a day" variants.
- **Proposal:** a compact sticky strip under the date (kcal left, protein left, grade so far), calories on every tile, a live kcal and protein line in the amount step, and the plan links moved into a menu.
- **Where:** `nutrition/pages/today.py` (`render`, `entry_tile`, `_sheet_amount`).
- **Effort S–M · Impact high.**

![Today on a phone](review-screenshots/03-today-phone.jpg)
![Today on desktop](review-screenshots/04-today-desktop.jpg)

![The logging flow, step by step](review-screenshots/05-logging-flow-phone.jpg)

**Taps today, confirmed:** a known food at its default portion takes Add food → tap search → type → tap food → Add (4 taps plus typing). A three-item breakfast is that three times. Editing is 2 taps plus the change. Deleting is 2 taps with no undo. Repeating yesterday's breakfast means going to yesterday and, per item: tap, copy, pick the day in the calendar (see F1).

#### I3. Rework the day grade
Four things, all visible in your data:
1. **It bottoms out.** On 18 of 96 days the raw score was below 1, so very different days all read as "1-point-something". You can't see whether a bad day was bad or terrible.
2. **One nutrient dominates.** Saturated fat has weight 2.0 and a ceiling of 40 g; at 4,000 kcal you pass it on 57 of 97 days. It produces 43% of all lost points.
3. **Goals are in grams, but your intake swings by 15% between weekdays and weekends.** On a 4,700 kcal Friday almost every stay-under goal is exceeded by construction. Your saturated fat is a steadier 10.7% of energy (SD 2.6).
4. **Sugar counts kwark, fruit and milk.** 17 g of your daily sugar is milk sugar from kwark.
- **Proposal:** let each goal be set per 1,000 kcal or as a share of energy as well as in grams; compress the penalty beyond the unhealthy edge (a log or square root) so the scale keeps resolving; show the grade as a breakdown ("−2.1 saturated fat, −0.8 sugar"), which the code already computes in `nutrient_penalties`.
- **Where:** `nutrition/planner.py` (`_penalty`, `day_grade`, `_GRADE_SCALE`, `_soften_low_grade`), `nutrition/nutrients.py` weights, Goals.
- **Effort M · Impact high.** The weights and ceilings are your choices; the point is that the current combination hides information.

#### I4. Make the statistics hold up
You'll notice these faster than most users:
- **The default relation is circular, and on your data misleading.** "Moderate link: on days with more sugar, day grade tends to be lower (r = −0.58)" correlates the grade with one of its own inputs (`trends/relations.py:60`), while saturated fat is the real driver. Mark such pairs, and default to something informative.
- **Two different grades.** Patterns shows 7.9, the grade of your average day; the average of your daily grades is 6.4. Averaging first hides every bad day. Show the distribution, or at least the median.
- **No sample size or uncertainty.** Show n and an interval (Fisher z or a bootstrap), and use Spearman, which survives outliers.
- **Weekday claims rest on tiny samples.** In the synthetic run, "You eat about 37% more on Wednesdays" came from one extreme Wednesday. (Your real Friday effect is solid: 14 Fridays.) `_weekday_extreme` (`highlights.py:66`) needs 7 days in total but accepts a weekday with a single day in it. Require a few days per weekday and use the median.
- **"Kwark showed up on 75 of the 97 days"** is true and you know it already. Rank highlights by surprise against your own baseline, not by size.
- **Where:** `nutrition/trends/stats.py`, `relations.py`, `nutrition/highlights.py`.
- **Effort M · Impact medium–high.**

#### I5. A real dark theme
There is no dark styling in the code. What you see in dark mode is the browser darkening a light page; my emulation of that looks acceptable for cards and text, but the charts are drawn on a canvas and don't adapt (white grid frame, faint axis text, invisible goal bands).
- **Proposal:** the palette is already central. Change the constants in `theme.py` to CSS variables (`SURFACE = "var(--ph-surface)"`), and the roughly 220 inline uses keep working. Add a `prefers-color-scheme: dark` block with dark values. Two exceptions need real values per theme: ECharts options and `theme.rgba()`. There are also about 27 literal `white` values and 36 hex colours in the pages to replace.
- **Where:** `nutrition/core/theme.py`, `nutrition/trends/charts.py`, `nutrition/ui.py`.
- **Effort M · Impact high for you.**

![Browser-forced dark mode, emulated](review-screenshots/19-forced-dark-phone.jpg)
![Charts under forced dark mode](review-screenshots/20-forced-dark-charts-phone.jpg)

#### I6. One consistent look
You asked for more uniform and cleaner. Specifics:
- **Card widths:** on Today the grade card is full width and the totals cards are fixed at 290 px (`today.py`, `flex:0 1 290px`).
- **Home on desktop** is a ragged grid: Diary, "This week vs last week" and Foods are half empty, and Goals is a small orphan card showing 3 of 8 goals. Today's calories appear twice.
- **Nutrient pickers:** Trends uses chips; Patterns, Insights, food detail and Plan use a vertical list that fills a phone screen before the chart appears.
- **Buttons:** "Remove" stacks its icon above the text, next to a filled "Save"; section titles alternate between serif and small grey text.
- **The threshold bar** (five ticks, a fill, a percentage of "ideal") needs a legend to read. For stay-under nutrients the percentage is against the ideal, not the limit, so 78 g of sugar reads as "312%". Say "28 g over your limit" instead.
- **Proposal:** fix a small set: one card padding, one title style, one chip component, one bar. Put them in `theme.py` and `ui.py` and delete the local variants.
- **Where:** `nutrition/pages/home.py`, `today.py`, `patterns.py`, `ui.py:784–900`.
- **Effort M · Impact medium.**

![Home on desktop](review-screenshots/02-home-desktop.jpg)
![Home on a phone](review-screenshots/01-home-phone.jpg)
![Insights for one day, with the threshold bars](review-screenshots/18-insights-phone.jpg)
![Patterns on a phone](review-screenshots/07-patterns-phone.jpg)
![Patterns on desktop](review-screenshots/21-patterns-desktop.jpg)

#### I7. Foods page: search, and fewer giant buttons
There is no search on the Foods page, only type filters. Seven full-width action tiles come first, so on a phone the first food appears about 1,300 px down.
- **Where:** `nutrition/pages/library.py`. Add a search field, and fold the seven actions into one "+" menu.
- **Effort S · Impact medium · Confirmed.**

![Foods on a phone](review-screenshots/14-foods-phone.jpg)

#### I8. Planner suggestions should look like a meal
On an empty day the first suggestion was 1,740 g of "Kip, rijst en broccoli": four portions of one dinner. `_MAX_PORTIONS = 6` lets the search stack portions of whatever closes the calorie gap fastest.
- **Where:** `nutrition/planner.py:26` and `suggest`. Cap a single suggestion at the largest amount you've ever logged of that food (about your 90th percentile).
- **Effort S · Impact medium · Confirmed.**

#### I9. Leaderboards: rank what changed, not what is
The page ranks your library by nutrient per 100 g and per euro. It only changes when you add a food, which is why you rarely open it.
- **Proposal:** move those rankings into Foods as sort options. Use the page for rankings over a period: biggest contributors to each nutrient this month, with arrows for movement against last month, new entries, and the "nutrient mix" view applied to what you ate.
- **Where:** `nutrition/pages/leaderboards.py`; data from `product_nutrient_breakdowns`.
- **Effort M · Impact medium.**

#### I10. Code health, only where it bites
- **Food detail runs about 25 queries** (`food_log_stats`, `db.py:928`: four periods, each re-expanding entries). Online that's a few hundred ms per open. Load the range once and slice in Python. Inferred. S–M.
- **The custom-food add is three separate writes** (`today.py:546`: create food, archive, add entry). A drop in between leaves an orphan. Wrap them in one `@_atomic` method. Inferred. S.
- **The entry override keeps a stale sodium value:** the "nutrients this time" form edits salt but not sodium (`today.py`, `_sync_nutrient_refs`). Harmless today because sodium is hidden. Inferred. S.
- **Day boundary:** "today" is the server's date. A page left open past midnight keeps logging to the old day; a snack at 00:30 goes to the new one. Consider a "day ends at 04:00" setting. Inferred. S.

**Already good, leave alone:** page weight and caching (0.6–1.0 MB cold, static files cached for a year), the one-connection-per-page wrapper and its tests, the cost estimate for unpriced foods, the calories-against-macros check in the food form, Diary, Alcohol, and the desktop Trends page.

![Trends on desktop](review-screenshots/10-trends-desktop.jpg)
![Diary on a phone](review-screenshots/16-diary-phone.jpg)
![Alcohol on a phone](review-screenshots/17-alcohol-phone.jpg)

### 2.3 Additions to existing features

#### A1. Log again
- **Your data:** 37% of a day's foods were also eaten the day before, and 32% on the same weekday a week earlier. So copying a whole day would be wrong more often than right; a good recents list (I1) covers more.
- **Proposal:** keep it small. In the add sheet, a "Yesterday" row that expands to yesterday's entries with checkboxes and one "Add selected". `copy_entry_to_day` already carries ingredient and nutrient overrides along (`db.py:694`); it needs a batch version in one transaction.
- **Effort S–M · Impact medium.**

#### A2. Unfinished and partial days
- **Your data:** you logged 97 days in a row, so this matters less for you than I assumed. But the one unfinished day (18 November, 1,725 kcal) already holds the "Least" record for at least five nutrients on Patterns, and every morning "today" does the same to any view that includes it.
- **Proposal:** a per-day flag "not fully logged", suggested automatically when a day ends far under your unhealthy-low calories. Flagged days stay in the diary but are left out of records, averages and correlations.
- **Where:** a column on `day_notes` or a small `day_flags` table; `trends/data.py` (`TrendData.load`), `pages/patterns.py`.
- **Effort S–M · Impact low–medium.**

#### A2b. Jump to a date in the Diary
The Diary's infinite scroll works well, but the only way to reach a day three months back is to scroll there. Add the calendar button from Today to the Diary header; picking a day restarts the feed from that date (`state["cursor"]` in `pages/diary.py` already supports starting anywhere). It depends on the day picker fix (F1).
- **Effort S · Impact low–medium.**

#### A3. Notes that don't get forgotten
Day notes exist for "add properly later", but nothing brings you back. Show "3 days have notes to enter" on Home with links, and clear it when the note is deleted or the day is marked partial. Later this is the assistant's best input (N1).
- **Where:** `nutrition/day_notes.py`, `pages/home.py`.
- **Effort S · Impact medium.**

#### A4. Time of eating, without extra work
Don't add a required meal picker. Store `eaten_at`, default it to the moment of logging when the entry is for today, leave it empty for back-filled entries, and show it as an editable chip. Group Today by morning, midday, evening when times exist.
- **Why it fits:** when you log right after eating, the data arrives for free, and it unlocks protein per eating occasion, late-evening calories and a time-aware recents list. Your entries so far are mostly created around 22:00, so there is no usable history yet; it starts counting from the day you add it.
- **Where:** `log_entries` (new nullable column, one migration), `today.py`.
- **Effort M · Impact medium.**

#### A5. Day types: training and rest
One goal set for every day fits badly if you train hard some days, and your weekends already differ from your weekdays by 570 kcal. Add a day tag (training, rest) with its own calorie and carb band, picked with one tap on Today. The grade and planner then use the right band, and Trends can compare the two.
- **Where:** `goals` (profile key), `planner.py`, `today.py`. Combine with A2 as general day tags.
- **Effort M · Impact medium–high.**

#### A6. Barcode scanning in Import
- **Why it fits here:** Open Food Facts is your dependable source and is keyed by barcode; `importer.py` already has the by-barcode endpoint (`_OFF_PRODUCT`). The store APIs get blocked from Cloud Run, text search needs typing Dutch product names on a phone.
- **How:** a small script using the browser's `BarcodeDetector` (Chrome on Android had it at my last check; iOS needs a fallback library) that sends the code to the existing import path, which opens the usual editable form.
- **Effort M · Impact medium.**

#### A7. Insights your data already supports
None of these need new input. Section 1b shows the first three computed on your data:
- **What separates good days from bad days:** for each food, how much more often it appears on days graded 8+ than on days under 5, with a sample size. This is the most direct "what could I change".
- **Levers:** for each frequent food, the change in your average grade if you halved it or swapped it for a named alternative, computed with `planner.day_grade` over real days.
- **Weekly view of goals:** calories and protein against a 7-day budget, since one high day after a low one is fine.
- **Quality ratios over time:** protein and fibre per 1,000 kcal, energy density (kcal per gram), share of calories from estimates (a measure of how far to trust a period).
- **Consistency:** the spread of each nutrient, not only its mean.
- **Where:** `nutrition/trends/`, `nutrition/highlights.py`, data from `expanded_entries`.
- **Effort M each · Impact high for the first two.**

#### A8. Backups you don't have to remember
Online, the only copy of your log is the hosted database. `scripts/migrate_to_cloud.py` already accepts `--source`, so a weekly GitHub Action could copy it into a file and keep it as a private artifact. The Diary's CSV export covers entries only.
- **Effort S–M · Impact high if it's ever needed.** I couldn't see what your database plan keeps; see section 4.

### 2.4 New features

#### N1. The assistant, in the order your TODO already has
- **Phase 1, read-only:** tools that wrap existing methods: `search_foods`, `totals(day or range)`, `entries(day)`, `goals`, `top_contributors(nutrient, range)` from `product_nutrient_breakdowns`, `grade(day)`. No writes, so no risk.
- **Phase 2, logging with confirm:** the model proposes entries; the app shows them as normal tiles with a Confirm button, then calls a batch add. Feed it the day note.
- **Cost control for a €10 ceiling:** use the smallest model for logging, fetch context through tools, cache the fixed system prompt, store tokens per message in a table, and refuse new messages once a monthly cap is reached. Show the month's spend in the chat panel.
- **Design point:** let it answer with numbers only from tool results, never from memory of nutrition values. Your TODO already says this for products; apply it to history too.
- **Where:** a new `nutrition/assistant.py` (no NiceGUI import), a panel in `core/theme.py`'s shell, the key as a Cloud Run secret.
- **Effort M (phase 1), L (all) · Impact high.**

#### N2. Body weight and an energy-balance estimate
A `body_log(day, weight_kg)` table and a 5-second entry on Home. With a smoothed weight trend and your logged intake, estimate your actual daily energy use from the slope, with an interval. It also tells you how much you under-log: a stable weight at a logged 1,900 kcal means something.
- **Why it fits:** you said you'd weigh yourself for insights, and this is the one new input that makes the calorie goal testable.
- **Effort M · Impact high.**

#### N3. A weekly review
One page, generated on Monday: what changed against last week, the two strongest levers (A7), one thing that went well, days marked partial, notes still to enter. It gives you a reason to open the app that isn't logging, and it's the natural home for the assistant's advice later.
- **Effort M · Impact high.**

#### N4. Install it, and optionally an offline quick-log
- **Small:** a web app manifest, proper icons and a theme colour, so it installs to your home screen and opens without browser bars. Today the icon is an emoji and there is no manifest. Effort S.
- **Larger:** NiceGUI needs a live server for every tap, so it can't open instantly from a cold start or work offline. If that still bothers you after F3, add a few JSON endpoints (the app already serves photos through FastAPI) and one hand-written page that caches itself, shows recents at once and queues adds until the server answers. Everything else stays as it is. Effort L. The Google sign-in in front of the app may complicate a cached page; test that first.
- **Not recommended:** keeping an instance always warm. It removes cold starts, but by my estimate it costs several euros a month, well over your budget; check the Cloud Run pricing calculator before ruling it in or out.

#### N5. Experiments
Declare a change with a start date ("no chocolate on weekdays from 1 December") and get a before-and-after comparison on the nutrients you chose, with intervals and the number of days on each side. `stats.period_compare` is the start of it.
- **Effort S–M · Impact medium.**

#### N6. Other users later: plan for it, don't build it
No table has a user column, and goals and notes are keyed without one. The cheapest route when the time comes is one database per person, chosen from the signed-in Google account that the sign-in layer already passes to the app, so the schema and every query stay as they are. Until then, nothing to do.

---

## 3. Quick wins (under ~30 minutes each)

1. Day picker: remove `min-height:96px`, use `minmax(0,1fr)` columns (`ui.py:735`). Fixes F1.
2. `reconnect_timeout=60` or more in `ui.run` (`main.py:160`). Most of F3.
3. Goals grid: `minmax(min(360px,100%),1fr)` (`goals.py:29`).
4. Plan columns: `min-width:min(380px,100%)` (`plan.py:154–219`), and `active="plan"` or a nav entry for it.
5. Pie labels: whole percentages.
6. Entry detail: stop "Saturated fat" wrapping (`white-space:nowrap`, shorter label).
7. Refuse 0 g in both `add()` functions; show a warning toast.
8. Toast "Removed" with Undo after deleting an entry.
9. Dark ink instead of white on the yellow badges ("PRELIMINARY", "ESTIMATE").
10. Tooltips and `aria-label` on the eight nav icons and the calendar button.
11. Autofocus the search field in the add sheet on desktop (on a phone it would pop the keyboard over the list).
12. Weekday highlight: require at least 3 days per weekday (`highlights.py:66`).
13. Default relation: change `sugar_g` against `grade` to a non-circular pair (`relations.py:60`).
14. Planner: lower `_MAX_PORTIONS` to 2 for suggestions (`planner.py:26`).
15. README: remove "No menu" and the duplicate import section; list the current pages.
16. Give the one food with a web-address photo a real photo, or stop the retry at startup (F18).
17. Delete the unused `NAV` list and its import (`ui.py:20`, `today.py:14`), or use it for F14.

---

## 4. What I couldn't check, and how you can help

| Not checked | Why | What would help |
|---|---|---|
| Your photos | The database file has no photos in it | Nothing needed; the layout findings don't depend on them. |
| Whether 18 November was a finished day | It has 1,725 kcal against your usual 4,000 | Tell me; I treated it as unfinished. |
| The online version | Behind Google sign-in; I ran locally | Cold-start time from a closed tab, and whether "Today" flips at midnight Dutch time (the container sets `TZ`, I couldn't confirm it takes effect). |
| Backgrounding on your phone | Simulated by closing the socket | After quick win 2, tell me whether switching apps for 10–30 s still reloads. |
| Fonts | Google Fonts was blocked in my environment | The screenshots use fallback fonts. Typography comments are about sizes and consistency, not the typefaces. |
| Dark mode on your device | Emulated Chrome's forced darkening | A screenshot of Home and Trends from your phone in dark mode. |
| On-screen keyboard covering inputs | Headless browser has no keyboard | Check the amount step and the custom-food form: can you reach "Add" with the keyboard open? |
| Store imports, photo upload and crop, CSV import and export | No outside network; not exercised | Nothing unless they misbehave for you. |
| "Compute best planning", Compare with foods chosen | Only opened, not worked through | Tell me if you use them; I'll go deeper. |
| Postgres-specific behaviour | Tests ran on SQLite here; your CI runs both | Nothing. |
| Your phone's exact width | I assumed 412 px for the S25 Ultra | If your display zoom is set larger, the browser is narrower and the 390 px findings apply. |
| Hosting cost and database backups | No access to billing or the database console | Your monthly bill, and how many days of history your database plan can restore (for A8). |
