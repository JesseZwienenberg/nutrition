# To do

Ideas and planned features for the nutrition app. Newest ideas at the bottom.

## 1. Crop food photos

When a food has a picture, you can tap it to crop it the way you like.

- Works for a picture added by URL: it loads in, then you tap it to crop.
- Also for an uploaded or camera photo.
- The cropped result replaces the stored photo (photo storage is the local folder or the database, see `storage.py`).

## 2. AI chat assistant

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
- The read-only tools exist: `nutrition/assistant.py` (search foods, a day, a period, one nutrient day by day, top contributors, goals, weigh-ins), with descriptions in the shape tool-calling APIs take and tests. No chat and no API key yet.
- A settings table exists (`settings.py`), for preferences later.

### Order
1. Read-only questions about your data. (Tools done; the chat itself is next.)
2. Logging with a confirm step.
3. Creating products (the riskiest, so last).
4. Day notes to entries, and photos.

## Phone fixes

All of these are about the app on a phone.

### 3. Pie charts
- Done: the legend is a list under the chart on a phone, percentages are whole numbers, and the chart is larger.
- Still open: check on your own phone that the text of a tapped slice stays on screen, and that the small pictures show.

### 4. Patterns page: long food names
Done: long names are cut with an ellipsis and the page no longer scrolls sideways.

### 5. App logo at the top
The "logo" at the top is a red bar with the text "Nutrition" underneath. Make it a proper logo: an icon and the name next to each other, nicely aligned.

Done: an icon and the name side by side. The same icon is now the home-screen icon.

## From the review (still open)

See `REVIEW.md` on the `review` branch for the reasoning. Not built yet:

- **Backups** (A8): export everything to a file, and restore it.
- **Barcode scanning** (A6) in the add sheet.
- **Time of eating** (A4) and **day types** such as training and rest (A5).
- **Meal history** (F5): editing a meal should not change days already logged.
- **An offline quick-log page** (N4, large part): open instantly, queue adds.
- **Leaderboards over a period** (I9): rank what changed, not what is.
- **Experiments** (N5): declare a change, get a before and after.
- **Energy-relative goals** for the day grade (part of I3).
- Smaller: the Home grid on desktop is still uneven; a "day ends at 04:00" setting.
