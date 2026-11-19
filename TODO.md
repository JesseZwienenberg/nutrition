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

### Order
1. Read-only questions about your data.
2. Logging with a confirm step.
3. Creating products (the riskiest, so last).
4. Day notes to entries, and photos.

## Phone fixes

All of these are about the app on a phone.

### 3. Pie charts
- Tapping a slice shows a text, but the text is sometimes not fully on screen. Keep it inside the screen.
- On the Patterns page the pie chart's legend is not under the chart but in the middle of it. Put it underneath.
- Images on the left of the chart often show as just a vertical white line. They should show the picture (or a sensible fallback).

### 4. Patterns page: long food names
A food with a long name in the "most eaten" list runs out of its frame and makes the whole page wider, so the page scrolls sideways. Long names should wrap or be cut with an ellipsis, and the page must not get wider than the screen.

### 5. App logo at the top
The "logo" at the top is a red bar with the text "Nutrition" underneath. Make it a proper logo: an icon and the name next to each other, nicely aligned.
