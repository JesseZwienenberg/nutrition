# Nutrition

A playful, local nutrition tracker built with [NiceGUI](https://nicegui.io):
build a food library with photos, log what you eat in a couple of taps, and see
your macros against fully customizable goals. Everything runs on your own
machine and stores its data in a local `data/` folder.

---

## Setup (Windows, PyCharm-friendly)

From the project root, in a terminal:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

In PyCharm, set the interpreter to `.venv` and you're done.

## Running

```bat
python -m nutrition.main
```

Then open http://localhost:8080. Or double-click **`run.bat`**, which also opens
the browser. Set `NUTRITION_PORT` to use a different port.

---

## The app

No menu. You move around by clicking the visuals, with a small cluster of round
icons (top-right) and the wordmark (top-left → home) as backup.

- **Home** — a bento of live, clickable panels: the **calorie ring** opens
  today's log, the **trends card** (top headline, two weeks of calories
  and day grades) opens trends, the **food-photo mosaic** opens
  your library, and the **goals panel** opens goals. Each lifts and shows a small
  arrow on hover so you know it's clickable.
- **Today** — what you ate, as a photo list. Tap **Add food** to open a
  bottom-sheet picker of your foods (with pictures); tap one, choose the amount
  with +/– and quick ½× / 1× / 1½× / 2× serving chips, and it's logged. Tap any
  logged item to see its full nutrient breakdown, adjust the grams, or remove it.
- **Foods** — your library as a photo grid. Add a food with its own picture
  (upload from your device) and per-100 g values, or import from a supermarket.
- **Trends** — your history, interactive. It opens on all of history; pick a
  shorter range (7 / 30 / 90 days, a year) or drag the explorer's slider, and every section follows:
  - **Headlines** — what changed, best and toughest days, streaks.
  - **Explorer** — any nutrient, the day grade or cost per day against your
    goal bands, with a 7-day average; compare up to 4 nutrients as % of ideal.
  - **Calendar** — every day as a square, coloured by grade or by one
    nutrient's goal band.
  - **What moves together** — a scatter of any two measures with a
    plain-language read of the link, and a radar of your nutrient shape vs
    the period before.
  - **Composition** — where your calories come from, what it costs (per day,
    per 1,000 kcal, per 100 g protein), and a food → meal → nutrient flow.
  - **Top-foods race** — an animated replay of which foods brought in the
    most of a nutrient, week by week.

  Click any day or food in a chart to open it.
- **Goals** — switch a goal on for *any* nutrient and choose whether to stay
  under it, hit around it, or reach at least it. Track everything; set goals only
  for what matters.

### Food photos

Each food can have a photo. In the food form, **Choose photo** uploads an image
from your device; it's saved into `data/food_images/` and shown everywhere that
food appears. Foods without a photo get a coloured initial as a placeholder.
Supermarket imports pull in the product photo automatically when one is
available.

### Meals (combinations of products)

Foods → **Build a meal** lets you combine products into a meal — e.g. a wrap with
chicken shoarma, lettuce, onion and paprika. Add each ingredient with its amount
in grams; the meal's nutrition is the sum of its parts, and it shows up in the
library with a **MEAL** badge. Logging a meal works like any other food (one tap
in Today logs the whole thing at its default serving = the total recipe weight,
and you can still adjust the amount). Editing a product doesn't retro-update
existing meals — re-open and save the meal to refresh its numbers.

### Importing products (Open Food Facts, Albert Heijn, Jumbo)

Foods → **Import product** searches a store and pulls in nutrition (and a photo)
where available. Pick the source in the dialog:

- **Open Food Facts** (default) — a free, open, stable product database that
  includes **Lidl**, Aldi, store brands and more, keyed by barcode. This is the
  most reliable option and the recommended default.
- **Albert Heijn** — works via its unofficial mobile API.
- **Jumbo** — unofficial mobile API; Jumbo changes/retires versions often, so it
  may be unavailable (the app auto-detects the version and tells you if it fails).

All sources need internet access, run off the UI thread with a timeout (a slow or
unreachable source shows a message instead of freezing), and show whatever comes
back in an editable form before you save — nothing is stored without your
confirmation.

### Importing from Albert Heijn / Jumbo

Foods → **Import product** searches AH or Jumbo and pulls in nutrition (and a
photo) where available, via the unofficial mobile APIs in the
`supermarktconnector` package. So:

- It only works when run on your own machine with internet access.
- Searches run off the UI thread with a timeout, so a slow or unreachable store
  shows a friendly message instead of freezing the app.
- Not every product exposes full nutrition — whatever comes back is shown in an
  editable form before you save, with missing values left at 0 to fill in.
  Nothing is saved without your confirmation.

Worth doing once on your machine: run a search and confirm the fields map
cleanly for a product or two, since these are unofficial endpoints.

---

## Where your data lives

Everything personal — the SQLite database and uploaded food photos — lives in
the git-ignored `data/` folder at the project root. Back it up by copying that
folder; start fresh by deleting it (the app re-seeds a few example foods on a
truly empty database). Point it elsewhere with the `NUTRITION_DATA` environment
variable.

## Project layout

```
nutrition/
├─ nutrition/       the app: main.py, db, importer, planner, ui helpers
│  ├─ core/         config, theme, SQLite helper, asyncio log quieting
│  ├─ pages/        home, today, foods, goals, plan, patterns, …
│  └─ trends/       the interactive trends page
├─ data/            local SQLite + food photos (git-ignored, made on first run)
├─ run.bat          Windows double-click launcher
└─ pyproject.toml   editable install (pip install -e .)
```
