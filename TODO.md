# To do

Ideas and planned features for the nutrition app. Newest ideas at the bottom.
Finished items move to **Done** at the end.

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
- Your own message shows the moment you press Send. Before, the first question after the app started waited several seconds while the Claude SDK loaded.

### Order
1. ~~Read-only questions about your data.~~ Done.
2. ~~Logging with a confirm step.~~ Done.
3. **Next:** creating products (the riskiest, so last).
4. Day notes to entries, and photos.

### Still to check on your phone
- Logging by chat with real answers from Claude (only tested with scripted answers).

## 2. Barcode scanning

Done: **Scan barcode** on Foods and in the add sheet. Works on your phone.

Still open (small): a barcode that Open Food Facts doesn't know shows "Couldn't fetch details (store returned HTTP 404)". It should say plainly that Open Food Facts has no product with that barcode. The food form already opens, so you can fill it in by hand. (`importer.barcode_lookup` only adds its own message when the fetch didn't fail, and a 404 counts as failed.)

## 3. From the review (still open)

See `REVIEW.md` on the `review` branch for the reasoning. Not built yet:

- **Meal history** (F5): editing a meal should not change days already logged.
- **An offline quick-log page** (N4, large part): open instantly, queue adds.
- **Energy-relative goals** for the day grade (part of I3).
- Smaller: the Home grid on desktop is still uneven; a "day ends at 04:00" setting.

## Done

- **Crop food photos:** tap a food's photo on its page to crop it. Works for URL, uploaded and camera photos.
- **Pie charts on a phone:** the legend is a list under the chart, percentages are whole numbers, and the chart is larger. Checked on your phone.
- **Patterns page:** long food names are cut with an ellipsis and the page no longer scrolls sideways.
- **App logo:** an icon and the name side by side. The same icon is the home-screen icon.
- **No scroll snapping:** the Insights page no longer settles on a chart by itself while you scroll. It was only softened before; now it is gone, and a test keeps it out of every page.
