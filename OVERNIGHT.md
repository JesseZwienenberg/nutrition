# Overnight report

Started on 21 November 2026 after your "go". The code is on the `overnight` branch ([PR #9](https://github.com/JesseZwienenberg/nutrition/pull/9), draft). This file is rewritten after every item, so it is always current.

Every change was checked in a headless browser at 1440, 412 and 360 px on a copy of your database (with generated placeholder photos, because your photo folder isn't part of the file). The full test suite ran before every commit, on Postgres as well for changes to the data layer.

## 1. Done

1 items so far, in the order they were done. Before is on the left, after on the right.

### F1. Day picker fits a phone

- **What changed:** The calendar's seven columns now share the dialog's width; the calorie circles scale with the cell. Before, the grid was 720 px wide on any screen and only Mon to Wed were visible.
- **Commit:** `bfb8935`
- **Checked:** Browser at 1440, 412 and 360 px: grid width equals dialog width (894, 334, 282 px). 161 tests pass.

![F1 before and after, 412 px](overnight-screenshots/F1-ba0.jpg)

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
