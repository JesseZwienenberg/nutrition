"""Settings: the few choices that change how the whole app behaves."""
from __future__ import annotations

from datetime import date

from nicegui import ui

from nutrition.core import theme, timing

from .. import backlog, cards, chat, clock, daytypes, planner, settings
from .. import ui as ui_
from ..db import NutritionDB

_FORMULA_TEXT = {
    "classic": ("Classic",
                "How it has always been. Every miss counts in a straight line, "
                "so one nutrient far over its limit can use up the whole scale."),
    "v2": ("New",
           "A miss past the unhealthy edge counts less and less the further "
           "it goes, so a bad day and a terrible day no longer both read as "
           "\"about 1\"."),
}


_THEME_TEXT = {
    "auto": ("Follow my device", "Dark when your phone or computer is in dark "
                                 "mode, light otherwise."),
    "light": ("Light", ""),
    "dark": ("Dark", ""),
}


def _back_log() -> None:
    """The back gesture's log from this phone's browser (backlog.py), read
    when Show is tapped; Copy puts it on the clipboard to paste in a chat."""
    shown = {"text": ""}
    out = ui.label("").classes("text-xs").style(
        "white-space:pre-wrap;font-family:ui-monospace,Menlo,Consolas,monospace;"
        "margin-top:8px;overflow-wrap:anywhere").mark("back-log")

    async def show() -> None:
        try:
            raw = await ui.run_javascript(backlog.READ_JS, timeout=5)
        except Exception:  # noqa: BLE001 - no answer from the browser: nothing to show
            raw = None
        shown["text"] = backlog.as_text(raw)
        out.set_text(shown["text"] or "Nothing yet. Open the app on your phone "
                                      "and press back.")
        copy.set_visibility(bool(shown["text"]))

    def copy_log() -> None:
        ui.clipboard.write(shown["text"])
        ui.notify("Copied", type="positive")

    with ui.row().classes("gap-2").style("margin-top:8px"):
        ui.button("Show", icon="history", on_click=show).props(
            "outline no-caps dense color=primary").style(
            "padding:2px 10px").mark("show-back-log")
        copy = ui.button("Copy", icon="content_copy", on_click=copy_log).props(
            "outline no-caps dense color=primary").style(
            "padding:2px 10px").mark("copy-back-log")
        copy.set_visibility(False)


def _choice(db: NutritionDB, key: str, options: dict[str, tuple[str, str]],
            on_change=None) -> None:
    """A group of radio rows, each with a line of explanation; saves on tap."""
    current = settings.get(db, key)

    def pick(value: str) -> None:
        settings.set_value(db, key, value)
        if on_change:
            on_change(value)
        ui.notify("Saved", type="positive")
        rows.refresh()

    @ui.refreshable
    def rows() -> None:
        chosen = settings.get(db, key)
        for value, (label, text) in options.items():
            on = value == chosen
            with ui.row().classes("items-start gap-3 w-full no-wrap").style(
                    "cursor:pointer;padding:10px 12px;border-radius:14px;"
                    f"border:1.5px solid {theme.PRIMARY if on else theme.LINE};"
                    f"background:{theme.PRIMARY_SOFT if on else 'transparent'}"
                    ).on("click", lambda v=value: pick(v)).mark(
                    f"setting-{key}-{value}"):
                ui.icon("radio_button_checked" if on else
                        "radio_button_unchecked").classes("text-xl").style(
                    f"color:{theme.PRIMARY if on else theme.MUTED};margin-top:1px")
                with ui.column().classes("gap-0").style("min-width:0"):
                    ui.label(label).classes("text-base font-medium")
                    if text:
                        ui.label(text).classes("ph-muted text-sm")
    del current
    with ui.column().classes("w-full gap-2"):
        rows()


def _model_text() -> dict[str, tuple[str, str]]:
    words = {"fast": ("Fast", "The cheapest. Fine for looking things up; "
                      "less careful with reasoning. A question with a photo "
                      "is answered by Balanced all the same."),
             "balanced": ("Balanced", "Better at multi-step questions and "
                          "at interpreting what it finds."),
             "best": ("Best", "The most thorough, and the most expensive.")}
    out = {}
    for key, (label, text) in words.items():
        per_in, per_out = chat.PRICES[chat.MODELS[key]]
        typical = chat.cost(chat.MODELS[key], 10_000, 300)
        out[key] = (label, f"{text} ${per_in:g} in, ${per_out:g} out; about "
                           f"${typical:.3f} a question.")
    return out


def _label_model_text() -> dict[str, tuple[str, str]]:
    words = {"fast": ("Fast", "The cheapest. Try it first."),
             "balanced": ("Balanced", "If Fast misreads labels."),
             "best": ("Best", "The most careful, and the most expensive.")}
    out = {}
    for key, (label, text) in words.items():
        # a photo is about 1,600 tokens; with the instructions and the
        # thinking before the answer, roughly 3,000 in and 1,500 out
        typical = chat.cost(chat.MODELS[key], 3_000, 1_500)
        out[key] = (label, f"{text} About ${typical:.3f} a photo (an estimate).")
    return out


def _last_backup(day: str) -> str:
    if not day:
        return "No backup downloaded yet."
    try:
        age = (clock.today() - date.fromisoformat(day)).days
    except ValueError:
        return "No backup downloaded yet."
    when = "today" if age == 0 else "yesterday" if age == 1 else f"{age} days ago"
    return f"Last backup: {when}."


def render(db: NutritionDB) -> None:
    with theme.page_shell("Settings", subtitle="How the app behaves",
                          active="settings"):
        with ui.element("div").classes("ph-grid w-full").style(
                "grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr))"):
            with theme.card(pad=20, cls="w-full"):
                ui.label("Appearance").classes("ph-display text-xl")
                ui.label("Light or dark. This is saved with your data, so it is "
                         "the same on every device.").classes(
                    "ph-muted text-sm").style("margin-bottom:10px")
                # the page has to be rebuilt in the other palette
                _choice(db, "theme", _THEME_TEXT,
                        on_change=lambda _v: ui.navigate.reload())
            with theme.card(pad=20, cls="w-full"):
                ui.label("Day grade").classes("ph-display text-xl")
                ui.label("How the 1 to 10 grade of a day is worked out. It "
                         "changes every grade in the app, past days included; "
                         "switch back at any time and the old numbers return. "
                         "Today is graded on what you have logged so far, as if "
                         "you ate nothing more."
                         ).classes("ph-muted text-sm").style("margin-bottom:10px")
                _choice(db, "grade_formula", _FORMULA_TEXT,
                        on_change=planner.set_formula)
            with theme.card(pad=20, cls="w-full"):
                ui.label("When your day ends").classes("ph-display text-xl")
                ui.label("If you eat or log after midnight: with 04:00, a snack at "
                         "00:30 still counts for the day before, and Today stays on "
                         "that day until 04:00. Midnight is how it always was."
                         ).classes("ph-muted text-sm").style("margin-bottom:10px")

                def save_day_end(e) -> None:
                    settings.set_value(db, "day_end", e.value)
                    clock.set_day_end(e.value)
                    ui.notify("Saved", type="positive")

                ui.select({v: ("Midnight" if v == "00:00" else v)
                           for v in clock.DAY_ENDS},
                          value=settings.get(db, "day_end"),
                          on_change=save_day_end).props(
                    'outlined dense aria-label="When your day ends"').style(
                    "width:160px").mark("setting-day_end")
            with theme.card(pad=20, cls="w-full"):
                ui.label("Kinds of day").classes("ph-display text-xl")
                ui.label("The labels you can give a day on Today, to compare "
                         "days by on Patterns. A label does not change goals "
                         "or grades. Separate them with commas; at most "
                         f"{daytypes.MAX_KINDS}.").classes("ph-muted text-sm")
                kinds_box = ui.input(value=", ".join(daytypes.kinds(db))).props(
                    'outlined dense aria-label="Kinds of day"').classes(
                    "w-full").style("margin-top:10px").mark("kinds-box")

                def save_kinds() -> None:
                    saved = daytypes.set_kinds(db, (kinds_box.value or "").split(","))
                    kinds_box.value = ", ".join(saved or daytypes.kinds(db))
                    ui.notify("Saved", type="positive")

                ui.button("Save", on_click=save_kinds).props(
                    "flat no-caps dense color=primary").style(
                    "margin:4px 0 0 -6px").mark("kinds-save")
            with theme.card(pad=20, cls="w-full"):
                ui.label("Assistant").classes("ph-display text-xl")
                ui.label("Which Claude model answers in the Ask panel. Prices "
                         "are per million tokens in and out; a question with "
                         "a few look-ups uses roughly 10,000 in and 300 out."
                         ).classes("ph-muted text-sm").style("margin-bottom:10px")
                _choice(db, "assistant_model", _model_text())
                ui.label("About you").classes("text-sm").style(
                    "font-weight:600;margin-top:14px")
                ui.label("Sent with every question in the chat, so it knows what "
                         "you would otherwise have to say each time. Numbers still "
                         "come from your log and the planner.").classes(
                    "ph-muted text-xs").style("margin-bottom:6px")
                about = ui.textarea(
                    value=settings.about_me(db),
                    placeholder="I play padel twice a week and lift on Mondays and "
                                "Thursdays. Vegetarian on weekdays, no pork. I want "
                                "to lose about 0.25 kg a week without losing muscle."
                ).props(f'outlined dense autogrow maxlength={settings.ABOUT_ME_MAX} '
                        'aria-label="About you"').classes("w-full").mark("about-me")
                # to the top when tapped: on a phone the keyboard covered what
                # was being written, and Save under it
                ui_.to_top_on_focus(about)

                def save_about() -> None:
                    about.value = settings.set_about_me(db, about.value or "")
                    ui.notify("Saved", type="positive")

                ui.button("Save", on_click=save_about).props(
                    "flat no-caps dense color=primary").style(
                    "margin:4px 0 0 -6px").mark("about-save")
                estimate = chat.cost(chat.MODELS["balanced"], 3_000, 1_000)
                ui.label("A food that isn't in your library (from a photo of your "
                         "plate, or a dish you name) is always estimated by Balanced, "
                         "or by Best when the chat uses Best: Fast's estimates were "
                         f"too far off. About ${estimate:.2f} per estimate (an "
                         "estimate itself), on top of the question.").classes(
                    "ph-muted text-xs").style("margin-top:8px")
                ui.label("Reading a label").classes("text-sm").style(
                    "font-weight:600;margin-top:14px")
                ui.label("Which model reads a photo of a label in the food form "
                         "(Read a label).").classes("ph-muted text-xs").style(
                    "margin-bottom:6px")
                _choice(db, "label_model", _label_model_text())
            with theme.card(pad=20, cls="w-full"):
                ui.label("Claude's cards").classes("ph-display text-xl")
                ui.label("Short cards Claude writes by itself from the app's own "
                         "numbers, each at most once a day (the weekly advice once a "
                         "week), always with the Fast model. They count toward the "
                         "assistant's monthly budget. A card that offers food never "
                         "adds it without your tap.").classes(
                    "ph-muted text-sm").style("margin-bottom:10px")
                typical = chat.cost(cards.MODEL, 6_000, 150)
                for key_, name, where in (
                        ("card_pattern", "Pattern of the day",
                         "On Home: one finding from your last eight weeks."),
                        ("card_weekly", "Weekly advice",
                         "On the Weekly review: two or three changes for the coming week."),
                        ("card_evening", "Evening top-up",
                         "On Today from 17:00: what today still lacks, and foods "
                         "from your evenings to add."),
                        ("card_notes", "Yesterday's note",
                         "On Home: the foods in yesterday's note, matched to your "
                         "library, to add with one tap."),
                        ("card_verdict", "Experiment verdict",
                         "On Experiments, once an experiment has ended: what it "
                         "did, and what is too small to tell from noise. Once per "
                         "experiment.")):
                    ui.label(name).classes("text-sm").style(
                        "font-weight:600;margin-top:8px")
                    ui.label(where).classes("ph-muted text-xs")
                    _choice(db, key_, {
                        "on": ("On", f"About ${typical:.3f} each time."),
                        "off": ("Off", "No card, and no calls for it.")})
            with theme.card(pad=20, cls="w-full"):
                ui.label("Photos for new foods").classes("ph-display text-xl")
                ui.label("A food you save without a photo gets one by itself: the "
                         "app looks online (Open Food Facts and free photo sites) "
                         "and Claude picks and crops the best, in the background. "
                         "You can always choose another on the food's page."
                         ).classes("ph-muted text-sm").style("margin-bottom:10px")
                _choice(db, "auto_photo", {
                    "on": ("On", "Well under a cent per food (an estimate)."),
                    "off": ("Off", "No photo unless you choose one.")})
            with theme.card(pad=20, cls="w-full"):
                ui.label("Diagnostics").classes("ph-display text-xl")
                ui.label("For finding out why something is slow or doesn't "
                         "work. Nothing changes in the app itself.").classes(
                    "ph-muted text-sm").style("margin-bottom:10px")
                _choice(db, "timing_logs", {
                    "on": ("Timing logs on", "The server's log notes how long pages, "
                           "opening the chat and slow database questions take, and "
                           "when the server was busy."),
                    "off": ("Off", "Nothing extra in the log.")},
                    on_change=lambda v: timing.set_enabled(v == "on"))
                ui.label("Back on the phone").classes("text-sm").style(
                    "font-weight:600;margin-top:14px")
                ui.label("What the back gesture did on the first page after "
                         "opening the app, the last 8 times. Kept on this phone "
                         "only.").classes("ph-muted text-xs")
                _back_log()
            with theme.card(pad=20, cls="w-full"):
                ui.label("Backup").classes("ph-display text-xl")
                ui.label("One file with everything: foods, photos, every day "
                         "you logged, goals, weigh-ins and settings. Keep it "
                         "somewhere outside this app.").classes(
                    "ph-muted text-sm")
                last = settings.get_text(db, "last_backup")
                ui.label(_last_backup(last)).classes("text-sm").style(
                    "margin:10px 0").mark("last-backup")
                ui.button("Download backup", icon="download",
                          on_click=lambda: ui.download("/backup/download"),
                          color=None).props("unelevated no-caps").style(
                    f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:14px;"
                    "padding:8px 18px").mark("download-backup")
                ui.label("The file is a complete nutrition database. Putting "
                         "one back is described in README.md under Backups."
                         ).classes("ph-muted text-xs").style("margin-top:10px")
