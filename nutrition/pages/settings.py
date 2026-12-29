"""Settings: the choices that change how the whole app behaves. /settings is a
list of topics (``TOPICS``), each with a page of its own at /settings/<key>."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timezone
from typing import NamedTuple

from nicegui import run, ui

from nutrition.core import theme, timing

from .. import (autobackup, backlog, bloodalcohol, cards, chat, clock, daytypes,
                garmin, garmin_sync, planner, settings, workoutrating)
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


def _when(stamp: str) -> str:
    """A UTC 'YYYY-MM-DD HH:MM:SS' as local words: "today 07:46",
    "yesterday 21:03", "18 Dec 21:03"."""
    try:
        local = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc).astimezone()
    except ValueError:
        return ""
    age = (clock.calendar_today() - local.date()).days
    day = ("today" if age == 0 else "yesterday" if age == 1
           else f"{local.day} {local:%b}")
    return f"{day} {local:%H:%M}"


def _stored_text(status: dict) -> str:
    """ "12 days stored (9 to 20 Dec), 7 workouts." """
    days = status["days"]
    if not days:
        return "Nothing stored yet."
    first, last = (date.fromisoformat(status[k]) for k in ("first", "last"))
    span = (f"{first.day} {first:%b %Y}" if first == last else
            f"{first.day} {first:%b %Y} to {last.day} {last:%b %Y}")
    workouts = status["workouts"]
    return (f'{days} {"day" if days == 1 else "days"} stored ({span}), '
            f'{workouts} {"workout" if workouts == 1 else "workouts"}.')


def _size(count: int) -> str:
    return f"{count / 1_000_000:.1f} MB" if count >= 100_000 else f"{count / 1000:.0f} kB"


def _auto_backup(db: NutritionDB) -> None:
    """The weekly backup to his own Google storage (autobackup.py): the last
    one, what is wrong, and "Back up now". Nothing where it is not set up at
    all (on his PC)."""
    if not autobackup.bucket():
        return
    busy = {"on": False}

    async def now() -> None:
        if busy["on"]:
            return
        busy["on"] = True
        content.refresh()
        try:
            result = await run.io_bound(autobackup.run, db, force=True)
        finally:
            busy["on"] = False
        content.refresh()
        with holder:           # the button that was tapped is gone with the refresh
            if result == "ok":
                ui.notify("Backed up", type="positive")
            elif result == "running":
                ui.notify("A backup is already running.")

    @ui.refreshable
    def content() -> None:
        state = autobackup.status(db)
        if state["last_ok"]:
            ui.label(f'Last automatic backup: {_when(state["last_ok"])}.').classes(
                "text-sm").mark("auto-backup-last")
            ui.label(f'{state["entries"]:,} logged foods and {state["photos"]:,} photos, '
                     f'{_size(state["bytes"])}, as {state["file"]}.').classes(
                "ph-muted text-xs")
        else:
            ui.label("No automatic backup yet.").classes("text-sm").mark(
                "auto-backup-last")
        if state["error"]:
            with ui.row().classes("items-start gap-2 no-wrap w-full").style(
                    "margin-top:8px").mark("auto-backup-error"):
                ui.icon("cloud_off").style(f"font-size:20px;color:{theme.WARN}")
                ui.label(state["error"] + (
                    " It has to be made once: the steps are in README.md under Backups."
                    if state["error_kind"] == "setup" else "")).classes("text-sm").style(
                    f"color:{theme.WARN};min-width:0")
        button = ui.button("Backing up…" if busy["on"] else "Back up now",
                           icon="cloud_upload", on_click=now, color=None).props(
            "outline no-caps").style(
            f"color:{theme.PRIMARY};border-radius:14px;padding:8px 18px;"
            "margin-top:10px").mark("auto-backup-now")
        if busy["on"]:
            button.disable()

    ui.label("Automatic, every week").classes("text-sm").style(
        "font-weight:600;margin-top:18px")
    ui.label("The same file goes to your own Google storage by itself, in the "
             "background when you use the app. Each one is a new file; the app can "
             "add backups there but not change or delete them.").classes(
        "ph-muted text-xs").style("margin-bottom:8px")
    holder = ui.column().classes("w-full gap-0")
    with holder:
        content()


def _training_types(db: NutritionDB) -> None:
    """Which types of workout make a day a training day: a switch for each one
    the watch recorded. Nothing without a workout."""
    types = sorted(db.workout_types(), key=lambda t: ui_.workout_name(
        {"type_key": t}).casefold())
    if not types:
        return
    on = daytypes.counts(db, types)
    ui.label("From your watch").classes("text-sm").style(
        "font-weight:600;margin-top:14px")
    ui.label("A day with an activity that counts gets Training by itself. A day "
             "without one gets Rest once it is over. A label you tap on Today "
             "always wins. This only works while Training and Rest are in the list "
             "above.").classes("ph-muted text-xs")
    ui.label("What counts as training").classes("ph-muted text-xs font-medium").style(
        "margin-top:10px")
    with ui.column().classes("w-full gap-0").mark("training-types"):
        for key in types:
            ui.switch(ui_.workout_name({"type_key": key}), value=on[key],
                      on_change=lambda e, k=key: daytypes.set_counts(db, k, e.value)
                      ).mark(f"training-type-{key}")


def _rating_types(db: NutritionDB) -> None:
    """Which types of activity the app asks about ("How strong did you
    feel?"): a switch for each one the watch recorded, and for the ones that
    are off by themselves."""
    types = sorted({*db.workout_types(), *workoutrating.ALWAYS_LISTED},
                   key=lambda t: ui_.workout_name({"type_key": t}).casefold())
    choices = garmin_sync.rating_choices(db)
    ui.label("Ask how it went").classes("text-sm").style(
        "font-weight:600;margin-top:14px")
    ui.label("After these activities the app asks how strong you felt. Switch one "
             "off and it never asks about that kind; ratings you gave already "
             "stay. A new kind of activity is on until you switch it off."
             ).classes("ph-muted text-xs")
    with ui.column().classes("w-full gap-0").mark("rating-types"):
        for key in types:
            ui.switch(ui_.workout_name({"type_key": key}),
                      value=workoutrating.asked_about(key, choices),
                      on_change=lambda e, k=key: garmin_sync.set_rating_choice(
                          db, k, e.value)).mark(f"rating-type-{key}")


def _garmin_card(db: NutritionDB) -> None:
    """The watch: whether a key is set, the last sync, what is stored, the
    last error, the first watch day, from which day activities count,
    which ones the app asks about, the key's last day and "Sync now"."""
    busy = {"on": False}

    async def sync_now() -> None:
        if busy["on"]:
            return
        busy["on"] = True
        body.refresh()
        try:
            result = await run.io_bound(garmin_sync.sync, db, force=True)
        finally:
            busy["on"] = False
        body.refresh()
        with holder:           # the button that was tapped is gone with the refresh
            if result == "ok":
                ui.notify("Synced", type="positive")
            elif result == "running":
                ui.notify("A sync is already running.")

    async def save_first(value: str) -> None:
        try:
            garmin_sync.set_first_day(db, value)
        except ValueError as problem:
            ui.notify(str(problem), type="negative")
            return
        await sync_now()

    async def check_reps() -> None:
        rep_button.disable()
        rep_lines.clear()
        with rep_lines:
            ui.label("Asking Garmin for the files…").classes("ph-muted text-sm")
        try:
            lines = await run.io_bound(garmin_sync.check_reps, db)
        finally:
            rep_button.enable()
        rep_lines.clear()
        with rep_lines:
            for line in lines:
                ui.label(line).classes("text-sm").style("overflow-wrap:anywhere")

    def save_date(save, value: str) -> None:
        try:
            save(db, value)
        except ValueError as problem:
            ui.notify(str(problem), type="negative")
            return
        body.refresh()
        with holder:
            ui.notify("Saved", type="positive")

    @ui.refreshable
    def sync_lines(status: dict | None) -> None:
        status = status or garmin_sync.status(db)
        last = _when(status["last_ok"])
        ui.label(f"Last sync: {last}." if last else "Not synced yet.").classes(
            "text-sm").style("margin-top:10px").mark("garmin-last-sync")
        ui.label(_stored_text(status)).classes("text-sm").mark("garmin-stored")
        if status["error"]:
            tried = _when(status["last_try"])
            with ui.row().classes("items-start gap-2 no-wrap w-full").style(
                    "margin-top:8px").mark("garmin-error"):
                ui.icon("error_outline").style(f"font-size:20px;color:{theme.WARN}")
                ui.label(status["error"] + (f" (tried {tried})" if tried else "")
                         ).classes("text-sm").style(f"color:{theme.WARN};min-width:0")

    @ui.refreshable
    def body() -> None:
        status = garmin_sync.status(db)
        if not status["connected"]:
            ui.label("Garmin not connected").classes("text-base font-medium").style(
                "margin-top:10px").mark("garmin-not-connected")
            ui.label("The app reads the watch with a Personal API key from "
                     "Garmin Connect on the web (Settings, Personal API Key), "
                     "given to it as GARMIN_PERSONAL_API_KEY. The key is never "
                     "stored with your data.").classes("ph-muted text-sm")
            if status["days"]:
                ui.label(_stored_text(status)).classes("text-sm").style(
                    "margin-top:8px").mark("garmin-stored")
            return
        sync_lines(status)
        ui.label("First watch day").classes("text-sm").style(
            "font-weight:600;margin-top:14px")
        ui.label("The first sync fetches every day from here on. Changing it "
                 "fetches again from that day."
                 if status["first_day"] else
                 "Not set, so only today is fetched. Set the first day you wore "
                 "the watch to fetch the days since.").classes("ph-muted text-xs")
        with ui.row().classes("items-center gap-2").style("margin-top:6px"):
            first = ui.input(value=status["first_day"]).props(
                'outlined dense type=date aria-label="First watch day"').style(
                "width:170px").mark("garmin-first-day")
            ui.button("Save", on_click=lambda: save_first(first.value)).props(
                "flat no-caps dense color=primary").mark("garmin-first-save")
        ui.label("Count activities from").classes("text-sm").style(
            "font-weight:600;margin-top:14px")
        ui.label("Activities before this day still show, but are left out of your "
                 "training numbers, and those days don't count as rest days. "
                 "Sleep, heart rate, steps and calories are not affected. Empty: "
                 "everything counts.").classes("ph-muted text-xs")
        with ui.row().classes("items-center gap-2").style("margin-top:6px"):
            since = ui.input(value=status["count_from"]).props(
                'outlined dense type=date aria-label="Count activities from"').style(
                "width:170px").mark("garmin-count-from")
            ui.button("Save", on_click=lambda: save_date(
                garmin_sync.set_count_from, since.value)).props(
                "flat no-caps dense color=primary").mark("garmin-count-save")
        _rating_types(db)
        ui.label("Key runs out on").classes("text-sm").style(
            "font-weight:600;margin-top:14px")
        ui.label("Garmin does not tell the app when your key runs out (a year "
                 f"after you made it, at most). Enter its last day and the app "
                 f"warns you {garmin_sync.KEY_WARN_DAYS} days before, here and on "
                 "Home.").classes("ph-muted text-xs")
        with ui.row().classes("items-center gap-2").style("margin-top:6px"):
            expiry = ui.input(value=status["key_expires"]).props(
                'outlined dense type=date aria-label="Key runs out on"').style(
                "width:170px").mark("garmin-key-expiry")
            ui.button("Save", on_click=lambda: save_date(
                garmin_sync.set_key_expiry, expiry.value)).props(
                "flat no-caps dense color=primary").mark("garmin-key-save")
        if status["key_notice"]:
            with ui.row().classes("items-start gap-2 no-wrap w-full").style(
                    "margin-top:8px").mark("garmin-key-notice"):
                ui.icon("key").style(f"font-size:20px;color:{theme.WARN}")
                ui.label(status["key_notice"]).classes("text-sm").style(
                    f"color:{theme.WARN};min-width:0")
        button = ui.button("Syncing…" if busy["on"] else "Sync now", icon="sync",
                           on_click=sync_now, color=None).props(
            "unelevated no-caps").style(
            f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};border-radius:14px;"
            "padding:8px 18px;margin-top:14px").mark("garmin-sync-now")
        if busy["on"]:
            button.disable()

    with theme.card(pad=20, cls="w-full"):
        ui.label("Workouts, daily calories and steps, sleep, overnight HRV and "
                 "resting heart rate from your watch. Fetched in the background "
                 "when you open the app, at most once an hour.").classes(
            "ph-muted text-sm")
        holder = ui.column().classes("w-full gap-0")
        with holder:
            body()
        if garmin.connected():
            ui.label("Reps from RepCounter").classes("text-sm").style(
                "font-weight:600;margin-top:18px")
            ui.label("A test: does Garmin hand over the reps your own watch app "
                     "saves? It looks in the files of your latest workouts of the "
                     "type \"other\" and stores nothing.").classes("ph-muted text-xs")
            rep_button = ui.button("Check for reps", on_click=check_reps).props(
                "flat no-caps dense color=primary").mark("reps-check")
            rep_lines = ui.column().classes("w-full gap-1").mark("reps-found")
    # a sync in the background: only its own lines, not the boxes he may be typing in
    ui.context.client.ph_garmin_synced = lambda: sync_lines.refresh(None)


_SEX_TEXT = {
    "male": ("Man", ""),
    "female": ("Woman", ""),
}


def _body_card(db: NutritionDB) -> None:
    """Height, date of birth and sex. Only the blood-alcohol estimate on the
    Alcohol page uses them: it needs how much water your body holds, which
    takes all four of weight (from your weigh-ins), height, age and sex."""
    with theme.card(pad=20, cls="w-full"):
        ui.label("Your height and date of birth. The app uses them in one "
                 "place: the blood-alcohol estimate on the Alcohol page, "
                 "which works out how much water your body holds from your "
                 "weight, height, age and sex. Your weight it already has "
                 "from your weigh-ins.").classes(
            "ph-muted text-sm").style("margin-bottom:10px")

        @ui.refreshable
        def rows() -> None:
            height = settings.height_cm(db)
            born = settings.birth_date(db)
            ui.label("Height in cm").classes("text-sm")
            # Not ui.number with min/max: that clamps a typo without saying so
            # (804 kg became 400 once). It is validated in Python instead.
            height_box = ui.input(
                value=("" if height is None else f"{height:g}")).props(
                'outlined dense inputmode=decimal aria-label="Height in cm"'
                ).style("width:160px").mark("height-box")
            ui.label("Date of birth").classes("text-sm").style("margin-top:10px")
            born_box = ui.input(value=born or "", placeholder="1997-04-23").props(
                'outlined dense aria-label="Date of birth"').style(
                "width:200px").mark("birth-box")

            def save() -> None:
                try:
                    settings.set_height_cm(db, height_box.value)
                    settings.set_birth_date(db, born_box.value)
                except ValueError as problem:
                    ui.notify(str(problem), type="negative")
                    return
                rows.refresh()
                ui.notify("Saved", type="positive")

            ui.button("Save", on_click=save).props(
                "flat no-caps dense color=primary").style(
                "margin:8px 0 2px -6px").mark("body-save")
            if height is not None and born is not None:
                age = bloodalcohol.age_on(born, clock.today_iso())
                ui.label(f"That makes you {age:.0f}.").classes(
                    "ph-muted text-sm").mark("body-summary")
            else:
                ui.label("Both are needed before the estimate can be "
                         "shown.").classes("ph-muted text-sm").mark(
                    "body-summary")

        rows()
        ui.label("Sex").classes("text-sm").style("margin-top:14px")
        ui.label("Which of the two body-water equations to use. They were "
                 "fitted on men and on women separately.").classes(
            "ph-muted text-sm")
        _choice(db, "sex", _SEX_TEXT)


def _appearance(db: NutritionDB) -> None:
    with theme.card(pad=20, cls="w-full"):
        ui.label("Light or dark. This is saved with your data, so it is "
                 "the same on every device.").classes(
            "ph-muted text-sm").style("margin-bottom:10px")
        # the page has to be rebuilt in the other palette
        _choice(db, "theme", _THEME_TEXT,
                on_change=lambda _v: ui.navigate.reload())


def _days(db: NutritionDB) -> None:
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
        _training_types(db)


def _assistant(db: NutritionDB) -> None:
    with theme.card(pad=20, cls="w-full"):
        ui.label("Model").classes("ph-display text-xl")
        ui.label("Which Claude model answers in the Ask panel. Prices "
                 "are per million tokens in and out; a question with "
                 "a few look-ups uses roughly 10,000 in and 300 out."
                 ).classes("ph-muted text-sm").style("margin-bottom:10px")
        _choice(db, "assistant_model", _model_text())
        estimate = chat.cost(chat.MODELS["balanced"], 3_000, 1_000)
        ui.label("A food that isn't in your library (from a photo of your "
                 "food, or a dish you name) is always estimated by Balanced, "
                 "or by Best when the chat uses Best: Fast's estimates were "
                 f"too far off. About ${estimate:.2f} per estimate (an "
                 "estimate itself), on top of the question.").classes(
            "ph-muted text-xs").style("margin-top:8px")
    with theme.card(pad=20, cls="w-full"):
        ui.label("About you").classes("ph-display text-xl")
        ui.label("Sent with every question in the chat, so it knows what "
                 "you would otherwise have to say each time. Numbers still "
                 "come from your log and the planner.").classes(
            "ph-muted text-sm").style("margin-bottom:10px")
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
    with theme.card(pad=20, cls="w-full"):
        ui.label("Reading a label").classes("ph-display text-xl")
        ui.label("Which model reads a photo of a label in the food form "
                 "(Read a label).").classes("ph-muted text-sm").style(
            "margin-bottom:10px")
        _choice(db, "label_model", _label_model_text())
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


def _cards(db: NutritionDB) -> None:
    with theme.card(pad=20, cls="w-full"):
        ui.label("Short cards Claude writes by itself from the app's own "
                 "numbers, each at most once a day (the weekly advice once a "
                 "week) with the Fast model; the month in review is once a "
                 "month with the Best one. They count toward the "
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
                 "experiment."),
                ("card_month", "Month in review",
                 "On Month in review, once a month has ended: the month "
                 "against the one before. Written by the Best model, about "
                 f"${chat.cost(cards.MONTH_MODEL, 30_000, 8_000):.2f} a month "
                 "(an estimate).")):
            ui.label(name).classes("text-sm").style(
                "font-weight:600;margin-top:8px")
            ui.label(where).classes("ph-muted text-xs")
            _choice(db, key_, {
                "on": ("On", f"About ${typical:.3f} each time."),
                "off": ("Off", "No card, and no calls for it.")})


def _backup(db: NutritionDB) -> None:
    with theme.card(pad=20, cls="w-full"):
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
        _auto_backup(db)


def _diagnostics(db: NutritionDB) -> None:
    with theme.card(pad=20, cls="w-full"):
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


# --- the topics ---------------------------------------------------------------
class Topic(NamedTuple):
    icon: str
    title: str
    about: str           # what is in it, under its name in the list
    draw: Callable[[NutritionDB], None]


# In the order of the list; the key is its address, /settings/<key>.
TOPICS: dict[str, Topic] = {
    "garmin": Topic("watch", "Garmin", "The sync, what counts, what to ask",
                    _garmin_card),
    "days": Topic("today", "Your days", "Day grade, when your day ends, kinds of day",
                  _days),
    "body": Topic("accessibility_new", "Your body", "Height, date of birth, sex",
                  _body_card),
    "assistant": Topic("forum", "Assistant",
                       "Model, about you, reading a label, photos for new foods",
                       _assistant),
    "cards": Topic("auto_awesome", "Claude's cards",
                   "What Claude writes by itself, each on or off", _cards),
    "appearance": Topic("contrast", "Appearance", "Light or dark", _appearance),
    "backup": Topic("cloud_download", "Backup", "Download everything, weekly backups",
                    _backup),
    "diagnostics": Topic("troubleshoot", "Diagnostics",
                         "Timing logs, back on the phone", _diagnostics),
}

# Back to the list: one step back when he came from it, so the phone's own back
# does not walk through every topic he opened; else (a link from Home) go there.
_TO_THE_LIST = """() => {
    let from = '';
    try { from = new URL(document.referrer).pathname; } catch (e) {}
    if (from === '/settings') history.back(); else location.href = '/settings';
}"""


def _state(db: NutritionDB, key: str) -> tuple[str, str]:
    """What a topic's row in the list says besides what is in it: the state of
    the moment, and what is wrong ("" for neither). One query for Garmin and
    one for Backup, none for the others."""
    failed = "The last try failed."
    if key == "garmin":
        sync = garmin_sync.brief(db)
        if not sync["connected"]:
            return "Not connected", ""
        last = _when(sync["last_ok"])
        return (f"Last sync: {last}" if last else "Not synced yet",
                failed if sync["error"] else
                "Your Garmin key needs renewing." if sync["key_notice"] else "")
    if key == "backup":
        if not autobackup.bucket():
            return _last_backup(settings.get_text(db, "last_backup")).rstrip("."), ""
        auto = autobackup.status(db)
        last = _when(auto["last_ok"])
        return (f"Last automatic backup: {last}" if last else "No automatic backup yet",
                failed if auto["error"] else "")
    return "", ""


def _row(db: NutritionDB, key: str) -> None:
    topic = TOPICS[key]
    with ui.link(target=f"/settings/{key}").classes("w-full").style(
            "text-decoration:none;color:inherit;display:block").mark(f"settings-{key}"):
        with ui.row().classes("items-center gap-3 no-wrap ph-card ph-lift w-full").style(
                "padding:14px 16px"):
            ui.icon(topic.icon).style(f"color:{theme.PRIMARY};font-size:26px")
            with ui.column().classes("gap-0 grow").style("min-width:0"):
                ui.label(topic.title).classes("ph-display text-lg")
                ui.label(topic.about).classes("ph-muted text-xs").style("line-height:1.4")

                @ui.refreshable
                def state() -> None:
                    now, wrong = _state(db, key)
                    if now:
                        ui.label(now).classes("text-sm").style("margin-top:4px").mark(
                            f"settings-{key}-state")
                    if wrong:
                        ui.label(wrong).classes("text-sm").style(
                            f"color:{theme.WARN}").mark(f"settings-{key}-wrong")

                state()
                if key == "garmin":        # opening the app may have started a sync
                    ui.context.client.ph_garmin_synced = state.refresh
            ui.icon("chevron_right").style(f"color:{theme.MUTED}")


def render(db: NutritionDB, topic: str = "") -> None:
    """The list of topics, or one of them. An address that is no topic gives
    the list."""
    if topic not in TOPICS:
        with theme.page_shell("Settings", subtitle="How the app behaves",
                              active="settings"):
            with ui.column().classes("w-full gap-3"):
                for key in TOPICS:
                    _row(db, key)
        return
    with theme.page_shell(TOPICS[topic].title, active="settings"):
        ui.button("All settings", icon="arrow_back").on(
            "click", js_handler=_TO_THE_LIST).props("flat no-caps dense color=dark").style(
            "margin:-8px 0 -6px;padding-left:0;min-height:44px").mark("settings-back")
        with ui.column().classes("w-full gap-4").style("max-width:760px"):
            TOPICS[topic].draw(db)
