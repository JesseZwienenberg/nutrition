# Overnight report

Started on 21 November 2026 after your "go". The code is on the `overnight` branch ([PR #9](https://github.com/JesseZwienenberg/nutrition/pull/9), draft). This file is rewritten after every item, so it is always current.

Every change was checked in a headless browser at 1440, 412 and 360 px on a copy of your database (with generated placeholder photos, because your photo folder isn't part of the file). The full test suite ran before every commit, on Postgres as well for changes to the data layer.

## 1. Done

5 items so far, in the order they were done. Before is on the left, after on the right.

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
