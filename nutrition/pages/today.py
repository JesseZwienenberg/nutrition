"""Today: a visual daily log — photo grid, tap for detail, big button to add."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from nicegui import ui

from nutrition.core import theme

from .. import (activities, chat, chat_actions, clock, day_notes, daytypes, foodsearch, mealchoice,
               mealtimes, newfood, planner, portions, settings, usualmeals)
from .. import ui as ui_
from ..db import (NutritionDB, clean_time, display_name, today_iso,
                  variation_label)
from ..nutrients import (ALCOHOL_DENSITY_G_PER_ML, ALCOHOL_KCAL_PER_G,
                         BY_KEY, DISPLAY_NUTRIENTS, NUTRIENT_KEYS,
                         SODIUM_MG_PER_SALT_G)
from ..photo_crop import open_crop_dialog
from ..ui import (base_comps_for, fmt, food_picker_dialog, food_square,
                  food_thumb, ingredient_rows, macro_line, meal_picks,
                  mini_intake_bar, open_day_picker, portion_phrase, sync_comps,
                  undo_bar, variation_picker)
from .library import (_abv_input, _food_form, _import_dialog, _link_salt_and_sodium,
                      _nutrient_inputs, _photo_picker, _upload_with_bytes, abv_grams,
                      parse_decimal, scan_flow)


def _with_planned(totals: dict, rows: list[dict]) -> dict | None:
    """A day's ``totals`` with its planned foods added, or None when nothing is
    planned. ``rows``: the day's entries, planned ones too."""
    planned = [r for r in rows if r["planned"]]
    return ({k: totals[k] + sum(r[k] or 0 for r in planned) for k in NUTRIENT_KEYS}
            if planned else None)


def _grade_card(day: str, totals: dict, goals: dict, has_entries: bool,
                planned_totals: dict | None = None) -> None:
    """The day's grade: of what is logged, with the planned foods as a line
    under it. With nothing logged yet, the grade of the planned foods."""
    only_planned = not has_entries and planned_totals is not None
    with theme.card(pad=22, cls="w-full"):
        with ui.row().classes("items-center justify-between w-full no-wrap"):
            ui.label("Day grade").classes("ph-muted text-sm")
            if day == today_iso() or only_planned:
                ui_.preliminary_badge(day)
        if not has_entries and not only_planned:
            ui.label("Log some food to see your grade").classes(
                "ph-muted text-sm").style("margin-top:8px")
            return
        grade = planner.day_grade(planned_totals if only_planned else totals, goals)
        if grade is None:
            ui.label("Set some goals to grade your day").classes(
                "ph-muted text-sm").style("margin-top:8px")
            ui.button("Go to Goals", on_click=lambda: (
                ui.navigate.to("/goals"))).props(
                "flat no-caps dense color=primary").style("margin-top:2px")
            return
        ui_.grade_summary(grade, day, about="With your planned foods; nothing logged yet."
                          if only_planned else "")
        if planned_totals is not None and has_entries:
            planned_grade = planner.day_grade(planned_totals, goals)
            if planned_grade is not None:
                with ui.row().classes("items-center gap-2 no-wrap").style(
                        "margin-top:12px;padding-top:12px;"
                        f"border-top:1px solid {theme.LINE}"):
                    ui.label("With planned foods:").classes(
                        "ph-muted text-xs")
                    ui_.grade_change(grade, planned_grade, day)


def _day_kind_row(db: NutritionDB, day: str):
    """The kind of day (Training, Rest, ...): tap one to label the day, tap it
    again to take the label off. A label only, to compare days by on Patterns.
    Without one of his own the day shows the watch's (``daytypes``). Returns a
    function that asks the watch's label again, for when a workout goes."""
    offered = daytypes.kinds(db)
    now = {"own": db.day_kind(day), "watch": daytypes.from_watch(db, day, day).get(day)}

    @ui.refreshable
    def row() -> None:
        by_watch = now["own"] is None and now["watch"] is not None
        current = now["watch"] if by_watch else now["own"]
        names = offered + ([current] if current and current not in offered else [])

        def pick(name: str) -> None:
            now["own"] = daytypes.after_tap(name, now["own"], now["watch"])
            db.set_day_kind(day, now["own"])
            row.refresh()

        with ui.row().classes("items-center w-full").style(
                "gap:6px;flex-wrap:wrap;margin:2px 0 4px"):
            ui.label("Kind of day").classes("ph-muted text-xs").style(
                "margin-right:2px")
            for name in names:
                on = name == current
                ui.button(name, on_click=lambda n=name: pick(n), color=None).props(
                    f'unelevated no-caps dense aria-pressed={"true" if on else "false"}'
                    ).style(
                    "border-radius:999px;padding:2px 12px;min-height:30px;"
                    f"font-size:12px;background:{theme.PRIMARY if on else theme.SURFACE};"
                    f"color:{theme.ON_PRIMARY if on else theme.MUTED};"
                    f"border:1px solid {theme.PRIMARY if on else theme.LINE}").mark(
                    f"kind-{name}")
            if by_watch:
                ui.label("from your watch").classes("ph-muted text-xs").mark(
                    "kind-from-watch")
    row()

    def again() -> None:
        now["watch"] = daytypes.from_watch(db, day, day).get(day)
        row.refresh()
    return again


def _partial_banner(mark_complete) -> ui.element:
    """The day is marked "not fully logged": such a day stays visible here and
    in the Diary, but averages, records and correlations skip it. Said at the
    top of the page with the button to mark it complete, so that after adding
    what was missing there is no scrolling down for it (on a phone the grade
    card is below every entry). The page shows and hides it."""
    with ui.element("div").classes("w-full").style(
            f"background:{theme.NOTE_SOFT};border:1px solid {theme.NOTE};"
            "border-radius:18px;padding:12px 16px").mark("partial-on") as box:
        # Text and button side by side when they fit; on a phone the button
        # goes under the text.
        with ui.row().classes("items-center w-full gap-x-3 gap-y-1").style(
                "flex-wrap:wrap"):
            with ui.column().classes("gap-0").style("flex:1 1 240px;min-width:0"):
                ui.label("Not fully logged").classes("text-sm").style(
                    "font-weight:600")
                ui.label("Left out of averages, records and correlations in "
                         "Trends, Patterns and Home.").classes("ph-muted text-xs")
            ui.button("Mark as complete", icon="check", on_click=mark_complete).props(
                "flat no-caps dense color=primary").style(
                "margin-left:-6px").mark("partial-undo")
    return box


def _partial_offer(totals: dict, goals: dict, is_today: bool, mark_partial) -> None:
    """For a day not marked "not fully logged": the offer to mark it. Loudly
    when a past day ended far under the calorie goal, quietly otherwise.
    Once marked, ``_partial_banner`` at the top of the page says so."""
    if not is_today and planner.looks_partial(totals, goals):
        with ui.element("div").classes("w-full").style(
                f"background:{theme.NOTE_SOFT};border:1px solid {theme.NOTE};"
                "border-radius:18px;padding:12px 16px").mark("partial-suggest"):
            ui.label(f'Only {fmt(totals["energy_kcal"], "kcal")} kcal logged'
                     ).classes("text-sm").style("font-weight:600")
            ui.label("If this day is missing food, mark it so it does not pull "
                     "your averages and records down.").classes("ph-muted text-xs")
            ui.button("Mark as not fully logged", on_click=mark_partial).props(
                "flat no-caps dense color=primary").style(
                "margin:4px 0 0 -6px").mark("partial-set")
    elif not is_today:
        ui.button("Mark as not fully logged", icon="hourglass_bottom",
                  on_click=mark_partial).props(
            "flat no-caps dense color=grey-7").classes("self-start").mark(
            "partial-set")


def _nice_date(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d:%A} {d.day} {d:%b}"


def _short_date(iso: str) -> str:
    """'Mon 19 Nov' — the phone version of ``_nice_date``."""
    d = datetime.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b}"


def _date_label(iso: str, classes: str, style: str = "") -> None:
    """A date as text: 'Monday 19 Nov' normally, 'Mon 19 Nov' on a phone (under
    600 px wide), where the long form is sometimes too wide. Both are on the
    page and Quasar's ``gt-xs`` / ``lt-sm`` classes show the right one."""
    ui.label(_nice_date(iso)).classes(f"{classes} gt-xs").style(style)
    ui.label(_short_date(iso)).classes(f"{classes} lt-sm").style(style)


MAX_ENTRY_GRAMS = 10_000.0


def _amount_problem(grams: float) -> str | None:
    """Why ``grams`` can't be logged, or None when it is fine. An entry of 0 g
    adds nothing to any total but does count as "logged that day"; an amount
    above 10 kg is a typing slip (the largest real entries are whole recipes
    of a few kilos)."""
    if grams <= 0:
        return "Enter an amount above 0 g"
    if grams > MAX_ENTRY_GRAMS:
        return f"{grams:,.0f} g looks like a typing slip (the limit is 10 kg)"
    return None


def _remove_entry(db: NutritionDB, row: dict, refresh_all) -> None:
    """Delete an entry at once, and offer to put it back for a few seconds
    (with its ingredient or nutrient tweaks, in its old place in the day)."""
    snapshot = db.entry_snapshot(row["entry_id"])
    if snapshot is None:
        return
    db.delete_entry(row["entry_id"])
    refresh_all()
    undo_bar(f"Removed {variation_label(row)}",
             lambda: (db.restore_entry(snapshot), refresh_all()))


def _chat_box(state: dict) -> None:
    """Tell the chat what you ate, right on the day: what is typed here is
    sent to the chat, which opens with its card for this day, each time in a
    new conversation (the one before is under Earlier conversations). For
    what is not in the library (something eaten out, something new), and for
    a quick "2 bananen", which the chat finds in the library without AI."""
    from . import ask

    async def send() -> None:
        text = (box.value or "").strip()
        if not text:
            return
        box.value = ""
        await ask.open_with(text, send=True, new=True)

    async def photo() -> None:
        """The camera or gallery icon: the chat's camera or gallery opens in
        the browser (ask.PHOTO_FROM_PAGE, GALLERY_FROM_PAGE), and the chat
        opens with what was typed here in its box; the photo arrives there,
        and he taps Send."""
        text = (box.value or "").strip()
        box.value = ""
        await ask.open_with(text, focus=False, new=True)

    with ui.row().classes("w-full items-center no-wrap gap-2"):
        box = ui.input(placeholder="Or tell the chat what you ate…").props(
            'outlined dense rounded enterkeyhint=send aria-label="Tell the chat what '
            'you ate"').classes("grow").on("keydown.enter", send).mark("today-ask")
        with box.add_slot("prepend"):
            ui.button(icon="photo_camera").props(
                'flat round dense color=primary aria-label="Take a photo for the chat"'
                ).on("click", photo, js_handler=ask.PHOTO_FROM_PAGE).mark("today-ask-photo")
            ui.button(icon="photo_library").props(
                'flat round dense color=primary aria-label="A photo from the gallery '
                'for the chat"').on("click", photo, js_handler=ask.GALLERY_FROM_PAGE
                                     ).mark("today-ask-gallery")
        ui.button(icon="send", on_click=send, color=None).props(
            'unelevated round dense aria-label="Send to the chat"').style(
            f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY};flex:0 0 auto").mark("today-ask-send")


def _valid_day(day: str | None) -> str:
    if day:
        try:
            return date.fromisoformat(day).isoformat()
        except ValueError:
            pass
    return today_iso()


# What a chat card just added or changed, in sight: a line can be screens below
# the top where the page opens, on a phone above all, and new ones come last.
# They go to the middle of what shows above the Undo bar, or else the phone's tab
# bar (from the first one on when they don't all fit); nothing moves when they
# are in sight already.
_TO_WHAT_WAS_ADDED = """(() => {
  const lit = Array.from(document.querySelectorAll('.ph-just-added'),
                         (e) => e.getBoundingClientRect());
  if (!lit.length) return;
  const top = Math.min(...lit.map((r) => r.top));
  const bottom = Math.max(...lit.map((r) => r.bottom));
  const bar = document.querySelector('.ph-undo') || document.querySelector('.ph-tabbar');
  const over = bar && bar.getBoundingClientRect();
  const floor = over && over.height ? over.top : window.innerHeight;
  if (top >= 0 && bottom <= floor) return;
  const spare = floor - (bottom - top);
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.scrollBy({top: top - (spare > 24 ? spare / 2 : 12),
                   behavior: still ? 'auto' : 'smooth'});
})()"""


def _day_note(db: NutritionDB, state: dict, top, bottom) -> None:
    """The note for this day, for jotting down something eaten that isn't in
    the library yet, to add properly later. Saving an empty note removes it.

    Without a note it is a plain "Add note" card at the bottom of the page, out
    of the way. Once there is a note it moves up to ``top`` (under the add
    buttons), where it is hard to miss. ``top`` and ``bottom`` are the two
    containers laid out by the page.

    A written note shows as plain text; tapping it turns it into a text box.
    "Save note" only shows while the text differs from what is saved, and
    saving turns the box back into text, so a saved note looks saved. Leaving
    the box without a change does the same. "Delete note" in the box removes
    the note at once, with Undo for a few seconds, rather than having to empty
    the box and save. On a phone, focusing the box scrolls the note to the top
    of the screen, clear of the keyboard (``ui.to_top_on_focus``)."""
    note = {"text": day_notes.get_note(db, state["day"])}

    def restore(text: str) -> None:
        """Undo for "Delete note": the deleted text back, as plain text."""
        note["text"] = day_notes.set_note(db, state["day"], text)
        draw()

    def header(title: str, editable: bool = False) -> None:
        with ui.row().classes("items-center gap-2 no-wrap w-full"):
            ui.icon("sticky_note_2").style(f"color:{theme.MUTED}")
            ui.label(title).classes("ph-muted text-sm")
            if editable:
                ui.space()
                ui.icon("edit").style(f"color:{theme.MUTED};font-size:18px")

    def draw(editing: bool = False) -> None:
        top.clear()
        bottom.clear()
        has_note = bool(note["text"])
        top.set_visibility(has_note)
        bottom.set_visibility(not has_note)
        with (top if has_note else bottom):
            if has_note and not editing:
                edit = lambda: draw(editing=True)      # noqa: E731
                with ui.element("div").classes(
                        "ph-card ph-lift ph-link w-full").style("padding:18px").props(
                        'role="button" tabindex="0" aria-label="Edit note"').on(
                        "click", edit).on("keydown.enter", edit).mark("day-note"):
                    header("Note for this day", editable=True)
                    ui.label(note["text"]).style(
                        "margin-top:6px;white-space:pre-wrap;overflow-wrap:anywhere"
                    ).mark("day-note-text")
                return
            # On a phone the keyboard came up over the note being written (the
            # box is focused without scrolling to it): focusing it brings the
            # card to the top of the screen, clear of the keyboard. As far as the
            # page allows: "Add note" at the very bottom ends just above it.
            with theme.card(pad=18, cls="w-full ph-note-box ph-to-top"):
                header("Note for this day" if has_note else "Add note")
                area = ui.textarea(value=note["text"]).props(
                    f"outlined autogrow maxlength={day_notes.MAX_LENGTH}"
                    + (" autofocus" if editing else "")).classes(
                    "w-full").style("margin-top:6px").mark("day-note-input")
                ui_.to_top_on_focus(area, around=True, phone_only=True)

                def changed() -> bool:
                    # set_note strips the text, so trailing spaces are no change
                    return (area.value or "").strip() != note["text"]

                def save() -> None:
                    stored = day_notes.set_note(db, state["day"], area.value or "")
                    ui.notify("Note saved" if stored else "Note removed",
                              type="positive" if stored else "info")
                    note["text"] = stored
                    draw()              # back to plain text (or to "Add note")

                def delete() -> None:
                    deleted = note["text"]
                    note["text"] = day_notes.set_note(db, state["day"], "")
                    # Before draw(), which deletes this button and with it the
                    # context this runs in.
                    ui_.undo_bar("Note deleted", lambda: restore(deleted))
                    draw()              # back to "Add note" at the bottom

                with ui.row().classes(
                        "items-center justify-between w-full no-wrap gap-2").style(
                        "margin-top:6px"):
                    if has_note:
                        # Without a note there is nothing to delete. mousedown
                        # keeps the focus in the box: leaving it unchanged
                        # turns the note back into text, which would take
                        # this button away before the tap reached it.
                        ui.button("Delete note", icon="delete", on_click=delete).props(
                            "flat no-caps dense color=negative").on(
                            "mousedown", js_handler="(e) => e.preventDefault()").mark(
                            "delete-day-note")
                    save_button = ui.button("Save note", icon="check",
                                            on_click=save).props(
                        "unelevated no-caps color=primary").mark("save-day-note")
                save_button.set_visibility(False)
                area.on_value_change(lambda: save_button.set_visibility(changed()))
                if has_note:
                    area.on("blur", lambda: None if changed() else draw())

    draw()


def week_days(day: str, today: str) -> list[str]:
    """The seven days the week strip shows for ``day``: up to and including
    today when ``day`` is today or one of the six days before, so today is
    always the last one there. For an older day it sits in the middle, three
    days on either side, and a day ahead is the last of its seven."""
    d, t = date.fromisoformat(day), date.fromisoformat(today)
    last = d if d >= t else min(t, d + timedelta(days=3))
    return [(last - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]


def _week_strip(db: NutritionDB, day: str, all_goals: dict) -> None:
    """Seven days side by side under the date, each with a dot in the colour
    of its grade; a tap opens that day. A day with nothing logged, or marked
    not fully logged, has an empty dot. One query, whatever is logged."""
    days = week_days(day, today_iso())
    totals = {r["day"]: r for r in db.daily_totals_range(days[0], days[-1])}
    with ui.element("nav").classes("ph-week w-full").props('aria-label="This week"'):
        for d in days:
            on = d == day
            t = totals.get(d)
            dot = "transparent"
            if t and t["energy_kcal"] > 0:
                grade = planner.day_grade(t, planner.day_goals(all_goals, t))
                _, dot = ui_.grade_look(grade, ui_.day_is_early(d))
            when = date.fromisoformat(d)
            cell = ui.element("div").classes("ph-week-day" + (" on" if on else "")).props(
                f'role="link" tabindex="0" aria-label="{when:%A} {when.day} {when:%B}"'
                + (' aria-current="date"' if on else "")).mark(f"week-{d}")
            if not on:
                cell.on("click", lambda dd=d: ui.navigate.to(f"/today/{dd}"))
            with cell:
                ui.label(f"{when:%a}").classes("ph-week-name")
                ui.label(str(when.day)).classes("ph-num ph-week-num")
                ui.element("div").classes("ph-week-dot").style(
                    f"background:{theme.ON_PRIMARY if on and dot != 'transparent' else dot}"
                    + (";opacity:.45" if on and dot != "transparent" else ""))


def still_to_come(totals: dict, goals: dict, *, most: int = 3) -> list[str]:
    """What an early day is still short of, as "protein 28 g": each nutrient
    under its healthy range with what is missing up to its start
    (``planner.short_of``), the costliest first. Pass ``db.goals()`` as they
    are: a goal set as a share of calories then counts at the calorie goal,
    like the bars above it, not at what has been eaten so far. Calories are
    left out: the summary has them as "left" already."""
    out = []
    for n, missing in planner.short_of(totals, goals):
        if n.key == "energy_kcal":
            continue
        amount = f"{missing:.0f}" if missing >= 10 else fmt(missing, n.unit)
        out.append(f"{n.label.lower()} {amount} {n.unit}")
    return out[:most]


def _day_strip(db: NutritionDB, day: str, all_goals: dict | None = None) -> None:
    """The numbers you log for, right under the date: calories eaten against
    the goal with the calories left (or over), the grade so far (with nothing
    logged yet, the grade of the planned foods), protein, carbs and fat each
    with a bar towards its own goal, and early in the day what is still to
    come. On a phone
    the full summary sits below the whole list of entries; this keeps the
    essentials on the first screen. Tapping it opens the day's insights."""
    totals = db.totals_for_day(day)
    rows = db.entries_for_day(day, include_planned=True)
    only_planned = bool(rows) and all(r["planned"] for r in rows)
    # A goal set relative to energy: for the grade at this day's kcal, for the
    # bars and "Still to come" at the calorie goal (as db.goals() hands them
    # out), so they don't move with what has been eaten (Jesse, 20 December).
    at_goal = all_goals if all_goals is not None else db.goals()
    goals = planner.day_goals(at_goal, totals)
    kcal, goal = totals["energy_kcal"], goals.get("energy_kcal")
    has_goal = bool(goal and goal["enabled"] and goal["ideal"])
    early = ui_.day_is_early(day)
    grade = (planner.day_grade(_with_planned(totals, rows), goals) if only_planned
             else planner.day_grade(totals, goals) if kcal > 0 else None)
    big = "font-size:30px;line-height:1;letter-spacing:-.02em"
    with theme.link_card(f"/today/{day}/insights" + ("/planned" if only_planned else ""),
                         pad=16, cls="w-full", mark="day-strip"):
        with ui.row().classes("items-start justify-between w-full no-wrap gap-3").style(
                "padding-right:14px"):
            with ui.column().classes("gap-1").style("min-width:0"):
                ui.label("Eaten so far" if early else "Eaten").classes("ph-muted text-xs")
                with ui.row().classes("items-baseline gap-1 no-wrap"):
                    ui.label(fmt(kcal, "kcal")).classes("ph-num").style(big).mark(
                        "strip-kcal")
                    ui.label(f'/ {fmt(goal["ideal"], "kcal")} kcal' if has_goal
                             else "kcal").classes("ph-num ph-muted text-xs")
                if has_goal:
                    left = goal["ideal"] - kcal
                    over = "" if left >= 0 else f"color:{theme.ACCENT}"
                    with ui.row().classes("items-baseline no-wrap").style(
                            "gap:4px;margin-top:2px"):
                        ui.label(fmt(abs(left), "kcal")).classes("ph-num text-xs").style(
                            over).mark("strip-left")
                        ui.label("kcal left" if left >= 0 else "kcal over").classes(
                            "ph-num text-xs" + (" ph-muted" if left >= 0 else "")).style(
                            over).mark("strip-left-word")
            if grade is not None:
                _, color = ui_.grade_look(grade, early)
                with ui.column().classes("gap-1 items-end").style("flex:0 0 auto"):
                    ui.label("planned grade" if only_planned else
                             "grade so far" if early else "grade").classes(
                        "ph-muted text-xs").mark("strip-grade-word")
                    ui.label(f"{grade.score:.1f}").classes("ph-num").style(
                        f"{big};color:{color}").mark("strip-grade")
        # protein, carbs and fat, each with a bar towards its own goal
        with ui.element("div").classes("w-full").style(
                "display:grid;grid-template-columns:repeat(3,minmax(0,1fr));"
                "gap:16px;margin-top:16px"):
            for key in ("protein_g", "carbs_g", "fat_g"):
                _strip_macro(BY_KEY[key], totals[key], at_goal.get(key))
        to_come = (still_to_come(totals, at_goal)
                   if grade is not None and early and not only_planned else [])
        with ui.row().classes("items-center justify-between w-full no-wrap").style(
                f"margin-top:12px;padding-top:10px;gap:8px;"
                f"border-top:1px solid {theme.TRACK}"):
            with ui.row().classes("items-baseline").style("gap:0 5px;min-width:0"):
                if to_come:
                    ui.label("Still to come:").classes("ph-muted text-xs")
                    ui.label(", ".join(to_come)).classes("ph-num text-xs").mark(
                        "strip-to-come")
            with ui.row().classes("items-center no-wrap").style(
                    f"gap:0;flex:0 0 auto;color:{theme.PRIMARY}"):
                ui.label("Totals").classes("text-xs font-medium")
                ui.icon("chevron_right").style("font-size:16px")


def _strip_macro(n, grams: float, goal: dict | None) -> None:
    """One macro on the summary card: its name, the grams eaten against the
    goal's ideal, and a bar filled up to that ideal (full when it is
    reached or passed; the numbers say by how much)."""
    has_goal = bool(goal and goal["enabled"] and goal["ideal"])
    with ui.column().classes("gap-1").style("min-width:0"):
        ui.label(n.label).classes("ph-muted").style("font-size:11px")
        with ui.row().classes("items-baseline gap-0 no-wrap"):
            ui.label(fmt(grams, n.unit)).classes("ph-num text-sm").mark(
                f"strip-{n.key}")
            ui.label(f'/{fmt(goal["ideal"], n.unit)} {n.unit}' if has_goal
                     else f" {n.unit}").classes("ph-num ph-muted").style(
                "font-size:11px;white-space:pre").mark(f"strip-{n.key}-goal")
        share = min(grams / goal["ideal"], 1.0) if has_goal else 0
        with ui.element("div").classes("w-full").style(
                f"height:4px;border-radius:2px;background:{theme.TRACK}").props(
                'aria-hidden="true"'):
            ui.element("div").style(
                f"height:4px;border-radius:2px;width:{share * 100:.0f}%;"
                f"background:{n.color}")


def _usual_meals(db: NutritionDB, day: str, added):
    """The foods he often logs together around this time (usualmeals.py), each
    meal with one Add. Returns ``draw(rows)``, to be called with the day's
    entries whenever the list is drawn: it asks the database nothing more, and
    the card goes once the meal is logged. ``added(ids)`` is told what Add
    logged. "Not now" keeps it away for ``AWAY_HOURS``."""
    today = clock.today()
    history = db.eaten_with_time(
        (today - timedelta(days=usualmeals.LOOK_BACK_DAYS)).isoformat(),
        (today - timedelta(days=1)).isoformat())
    holder = ui.column().classes("w-full gap-0")
    away = {"until": _away_until(settings.get_text(db, "usual_meals_away"), day)
            if history else 0.0}
    holder.set_visibility(False)

    def hours_now() -> float:
        return clock.day_hours(f"{clock.now():%H:%M}")

    def not_now() -> None:
        away["until"] = hours_now() + AWAY_HOURS
        settings.set_text(db, "usual_meals_away", f'{day} {away["until"]:.2f}')
        holder.clear()
        holder.set_visibility(False)

    def add(meal: usualmeals.Usual) -> None:
        ids = [r["entry_id"] for r in meal.rows]
        holder.clear()                       # a second tap finds nothing to add
        holder.set_visibility(False)
        with holder:                         # the button that was tapped is gone
            if len(db.entries_by_id(ids)) < len(ids):   # taken out meanwhile
                ui.notify("Those lines are no longer in your log. Open the page "
                          "again.", type="warning")
                return
            added(db.copy_entries_to_day(ids, day))

    def draw(rows: list[dict]) -> None:
        now = hours_now()
        meals = (usualmeals.to_offer(history, rows, day, now)
                 if history and day == today_iso() and now >= away["until"] else [])
        holder.clear()
        holder.set_visibility(bool(meals))
        if not meals:
            return
        with holder, theme.card(pad=16, cls="w-full"):
            with ui.row().classes("items-center justify-between w-full no-wrap"):
                ui.label("Often together around this time").classes("ph-muted text-sm")
                ui.button(icon="close", on_click=not_now).props(
                    'flat round dense color=dark aria-label="Hide the usual meals for now"'
                    ).mark("usual-away")
            for n, meal in enumerate(meals):
                kcal = sum(r["energy_kcal"] or 0 for r in meal.rows)
                with ui.column().classes("gap-2 w-full").style(
                        "padding-top:8px" + (
                            f";margin-top:12px;border-top:1px solid {theme.LINE}"
                            if n else "")).mark("usual-meal"):
                    with ui.row().classes("items-center gap-3 w-full no-wrap"):
                        with ui.element("div").style("display:flex;flex:0 0 auto"):
                            for place, r in enumerate(meal.rows[:4]):   # overlapping
                                with ui.element("div").style(
                                        f"border:2px solid {theme.SURFACE};"
                                        f"background:{theme.SURFACE};border-radius:12px"
                                        + (";margin-left:-10px" if place else "")):
                                    food_thumb(r, size=38, radius=10)
                        ui.label(f'{fmt(kcal, "kcal")} kcal · {meal.days} of '
                                 f'{meal.of_days} days').classes(
                            "ph-muted text-xs grow").style("min-width:0")
                        ui.button("Add", icon="add", color=None,
                                  on_click=lambda m=meal: add(m)).props(
                            "unelevated no-caps no-wrap aria-label=\"Add " + ", ".join(
                                variation_label(r) for r in meal.rows).replace('"', "")
                            + '"').style(
                            f"background:{theme.PRIMARY_SOFT};color:{theme.PRIMARY};"
                            "border-radius:14px;padding:8px 12px;min-height:44px;"
                            "flex:0 0 auto").mark("usual-add")
                    ui.label(", ".join(f'{variation_label(r)} {fmt(r["grams"], "g")}\u00a0g'
                                       for r in meal.rows)).classes("text-sm").style(
                        "line-height:1.35")
    return draw


AWAY_HOURS = 3.0           # "Not now" on the usual meals: past this meal


def _away_until(kept: str, day: str) -> float:
    """Until when (hours of ``day``) the usual meals stay away; 0 when they
    don't, or when it was another day."""
    on, _, hours = kept.partition(" ")
    try:
        return float(hours) if on == day else 0.0
    except ValueError:
        return 0.0


def _evening_card(db: NutritionDB, day: str, refresh_all) -> None:
    """The evening top-up (cards.py): from 17:00, what today still lacks once
    the planned foods are eaten too, and one or two foods from your evenings
    that the planner says improve it most. Claude only words it; an Add
    button adds a food, nothing else does. The close button puts it away for
    the day."""
    from .. import cards

    def offers(row: dict, hide) -> None:
        added = set(cards.data(row).get("added", []))
        with ui.column().classes("gap-1 w-full").style("margin-top:6px"):
            for item in cards.offer(row):
                portions_ = item.get("portions")
                amount = (f'{fmt(portions_, "g")} {item.get("serving_label") or "portion"}'
                          f' · {fmt(item["grams"], "g")} g' if portions_ else
                          f'{fmt(item["grams"], "g")} g')

                def add(button, item=item) -> None:
                    checked = chat_actions.check(db, {"day": day, "items": [
                        {"food_id": item["food_id"], "grams": item["grams"]}]})
                    if "error" in checked:
                        ui.notify("That food is no longer in your library",
                                  type="warning")
                        return
                    chat_actions.apply(db, checked["proposal"])
                    done = set(cards.data(cards.get(db, "evening", day)).get("added", []))
                    cards.mark(db, "evening", day, added=sorted(done | {item["food_id"]}))
                    button.set_text("Added")      # once: a second tap adds nothing,
                    button.disable()              # and a reload remembers it
                    ui.notify(f'Added {item["name"]}', type="positive")
                    refresh_all()

                with ui.row().classes("items-center gap-2 no-wrap w-full"):
                    ui.label(f'{item["name"]} · {amount} · '
                             f'{fmt(item.get("energy_kcal") or 0, "kcal")} kcal').classes(
                        "text-sm grow").style("min-width:0")
                    b = ui.button("Added" if item["food_id"] in added else "Add",
                                  icon="add",
                                  on_click=lambda e, add=add: add(e.sender)).props(
                        f'flat dense no-caps no-wrap color=primary '
                        f'aria-label="Add {item["name"]}"').style("flex:0 0 auto").mark(
                        "evening-add", f'evening-add-{item["food_id"]}')
                    if item["food_id"] in added:
                        b.disable()

    ui_.ai_card(db, "evening", title="Evening top-up", day=day,
                writing="Claude is looking at what today still needs…",
                footnote="Worded by Claude; the foods and amounts are the planner's "
                         "picks from what you eat in the evening, with your planned "
                         "foods counted as eaten",
                extra=offers, hide_label="Hide the evening top-up for today")


def render(db: NutritionDB, day: str | None = None) -> None:
    state = {"day": _valid_day(day), "lit": set()}   # lit: what the chat just did

    with theme.page_shell("", active="today", show_title=False):
        _day_header(db, state)

        # Marked "not fully logged": said right under the date (see
        # _partial_banner); the offer to mark a day is with the grade.
        state["partial"] = db.is_day_partial(state["day"])

        def flag(value: bool) -> None:
            db.set_day_partial(state["day"], value)
            state["partial"] = value
            partial_banner.set_visibility(value)
            summary.refresh()

        partial_banner = _partial_banner(lambda: flag(False))
        partial_banner.set_visibility(state["partial"])

        # lt-md: only below 1024 px. Wider screens show the summary column
        # beside the entries, and the strip would repeat it.
        with ui.element("div").classes("w-full lt-md"):
            @ui.refreshable
            def strip() -> None:
                all_goals = db.goals()
                with ui.column().classes("w-full gap-3"):
                    _week_strip(db, state["day"], all_goals)
                    _day_strip(db, state["day"], all_goals)
            strip()

        def refresh_all():
            strip.refresh()
            summary.refresh()
            eaten.refresh()

        with ui.row().classes("w-full gap-5 items-start").style("flex-wrap:wrap"):
            # main column
            with ui.column().classes("gap-5").style("flex:2 1 460px;min-width:320px"):
                with ui.row().classes("gap-3 w-full items-stretch no-wrap"):
                    theme.big_button("Add food", "add",
                                     lambda: _open_add_sheet(db, state, refresh_all),
                                     sub="Pick from your foods",
                                     bg=theme.PRIMARY, fg=theme.ON_PRIMARY,
                                     icon_color=theme.ON_PRIMARY).mark("add-food").style(
                        "flex:1 1 auto")
                    # Planning is a few times a week, adding is nine times a
                    # day: one small button with both plan options behind it.
                    with ui.button(icon="edit_calendar", color=None).props(
                            'unelevated aria-label="Plan this day"').classes(
                            "ph-big").style(
                            f"background:{theme.SURFACE};color:{theme.PRIMARY};"
                            "flex:0 0 auto;min-width:64px").mark(
                            "plan-menu").tooltip("Open this day in Plan a day"):
                        with ui.menu():
                            ui.menu_item(
                                "Plan a day from these foods",
                                lambda: ui.navigate.to(f'/plan/{state["day"]}'))
                            ui.menu_item(
                                "...and the planned foods too",
                                lambda: ui.navigate.to(
                                    f'/plan/{state["day"]}/planned'))

                if chat.available():
                    _chat_box(state)
                draw_usual = None
                if state["day"] == today_iso():
                    draw_usual = _usual_meals(
                        db, state["day"],
                        lambda ids: show_added(ids))
                    _evening_card(db, state["day"], refresh_all)
                kind_again = _day_kind_row(db, state["day"])
                note_top = ui.column().classes("w-full gap-0")   # a written note

                # One portion of the meals logged with kinds picked from their
                # choices, by entry (db.picked_servings); eaten() fills it.
                as_picked: dict[int, float] = {}

                def tweaked(r: dict) -> bool:
                    """Ingredients changed by hand, not just kinds picked."""
                    return bool(r["customized"]) and r["entry_id"] not in as_picked

                def portions_eaten(r: dict) -> float:
                    return r["grams"] / (as_picked.get(r["entry_id"])
                                         or r["serving_grams"] or 100)

                def entry_tile(r: dict, *, planned: bool = False,
                               solo: bool = False) -> None:
                    style = "padding:10px;cursor:pointer;position:relative"
                    if planned:
                        style += ";opacity:0.55"
                    if solo:
                        # Nothing else in the grid to share the row with, so
                        # it would otherwise stretch to the full row width.
                        style += ";max-width:260px"
                    def eat(rr: dict) -> None:
                        db.mark_entry_actual(rr["entry_id"])
                        refresh_all()
                        undo_bar(f"{variation_label(rr)} marked as eaten",
                                 lambda: (db.mark_entry_planned(rr["entry_id"]),
                                          refresh_all()))

                    on_click = ((lambda rr=r: eat(rr)) if planned else
                               (lambda rr=r: _open_detail(
                                   db, rr, refresh_all, state["day"])))
                    with ui.element("div").classes(
                            "ph-card ph-lift" + (" ph-just-added"
                                                 if r["entry_id"] in state["lit"] else "")
                            ).style(style).on("click", on_click).mark(
                            f'entry-{r["entry_id"]}'
                            + (" just-added" if r["entry_id"] in state["lit"] else "")):
                        food_square(r, radius=14)
                        if tweaked(r):
                            with ui.element("div").style(
                                    "position:absolute;top:16px;left:16px;"
                                    f"background:{theme.ACCENT};color:{theme.ON_SIGNAL};"
                                    "border-radius:9px;padding:1px 7px;"
                                    "font-size:10px;font-weight:600").tooltip(
                                    "Ingredients tweaked for this entry"):
                                ui.label("TWEAKED")
                        if planned:
                            with ui.element("div").style(
                                    "position:absolute;top:8px;right:8px;"
                                    f"background:{theme.SURFACE};border-radius:50%;"
                                    "width:24px;height:24px;display:flex;"
                                    "align-items:center;justify-content:center;"
                                    "box-shadow:0 1px 3px rgba(0,0,0,.25)").on(
                                    "click.stop",
                                    lambda rr=r: _remove_entry(
                                        db, rr, refresh_all)).tooltip(
                                    "Remove from plan"):
                                ui.icon("close").style(
                                    f"font-size:16px;color:{theme.MUTED}")
                        ui.label(variation_label(r)).classes(
                            "text-sm font-medium").style("margin-top:6px")
                        count = portions_eaten(r)
                        ui.label(f'{fmt(r["grams"], "g")} g · '
                                 f'{fmt(count, "x")}x').classes(
                            "ph-muted text-xs ph-num")
                        ui.label(f'{fmt(r["energy_kcal"] or 0, "kcal")} kcal'
                                 + (f' · {r["eaten_at"]}' if r.get("eaten_at")
                                    and not planned else "")
                                 ).classes("text-xs ph-num")

                def entry_row(r: dict, *, planned: bool = False) -> None:
                    """The same entry as ``entry_tile``, as one line of a list:
                    time, photo, name and amount, kcal. Same taps, same marks."""
                    def eat(rr: dict) -> None:
                        db.mark_entry_actual(rr["entry_id"])
                        refresh_all()
                        undo_bar(f"{variation_label(rr)} marked as eaten",
                                 lambda: (db.mark_entry_planned(rr["entry_id"]),
                                          refresh_all()))

                    on_click = ((lambda rr=r: eat(rr)) if planned else
                               (lambda rr=r: _open_detail(
                                   db, rr, refresh_all, state["day"])))
                    lit = r["entry_id"] in state["lit"]
                    with ui.element("div").classes(
                            "ph-entry-row" + (" ph-just-added" if lit else "")
                            ).on("click", on_click).mark(
                            f'entry-{r["entry_id"]}' + (" just-added" if lit else "")):
                        ui.label("" if planned else (r.get("eaten_at") or "")).classes(
                            "ph-num ph-muted ph-entry-time")
                        with ui.element("div").style(
                                "flex:0 0 auto" + (";opacity:0.55" if planned else "")):
                            food_thumb(r, size=40, radius=10)
                        with ui.column().classes("gap-0").style(
                                "flex:1 1 0;min-width:0"
                                + (";opacity:0.7" if planned else "")):
                            ui.label(variation_label(r)).classes(
                                "text-sm font-medium w-full").style(
                                "overflow:hidden;text-overflow:ellipsis;"
                                "white-space:nowrap")
                            count = portions_eaten(r)
                            with ui.row().classes("items-center").style(
                                    "gap:2px 8px"):
                                ui.label(f'{fmt(r["grams"], "g")} g · '
                                         f'{fmt(count, "x")}x').classes(
                                    "ph-muted ph-num").style(
                                    "font-size:11px;white-space:nowrap")
                                if tweaked(r):
                                    ui.label("TWEAKED").classes("ph-num").style(
                                        f"background:{theme.ACCENT};color:{theme.ON_SIGNAL};"
                                        "border-radius:6px;padding:0 6px;"
                                        "font-size:10px;font-weight:600;"
                                        "flex:0 0 auto").tooltip(
                                        "Ingredients tweaked for this entry")
                        ui.label(f'{fmt(r["energy_kcal"] or 0, "kcal")} kcal').classes(
                            "ph-num text-sm").style(
                            "flex:0 0 auto" + (f";color:{theme.MUTED}" if planned else ""))
                        if planned:
                            ui.button(icon="close", color=None).props(
                                'flat round dense aria-label="Remove from plan"').style(
                                f"color:{theme.MUTED};flex:0 0 auto").on(
                                "click.stop",
                                lambda rr=r: _remove_entry(db, rr, refresh_all))

                def set_view(view: str) -> None:
                    settings.set_value(db, "today_view", view)
                    eaten.refresh()

                def view_switch(view: str, count: int) -> None:
                    """List or Cards for the logged foods; the choice is kept
                    (the ``today_view`` setting)."""
                    with ui.row().classes("w-full items-center justify-between no-wrap"):
                        ui.label(f'{count} {"food" if count == 1 else "foods"}').classes(
                            "ph-muted text-sm ph-num")
                        with ui.element("div").classes("ph-seg").props(
                                'role="group" aria-label="Show as"'):
                            for key, icon, label in (("list", "view_list", "List"),
                                                     ("cards", "grid_view", "Cards")):
                                ui.button(label, icon=icon, color=None,
                                          on_click=lambda k=key: set_view(k)).props(
                                    "flat no-caps dense "
                                    f'aria-pressed={"true" if key == view else "false"}'
                                    ).classes("ph-seg-btn" + (" on" if key == view else "")
                                              ).mark(f"view-{key}")

                @ui.refreshable
                def eaten() -> None:
                    rows = db.entries_for_day(state["day"], include_planned=True)
                    as_picked.clear()
                    as_picked.update(db.picked_servings(rows))
                    actual = mealtimes.in_order([r for r in rows if not r["planned"]])
                    planned = [r for r in rows if r["planned"]]
                    if draw_usual:
                        draw_usual(rows)
                    as_list = settings.get(db, "today_view") == "list"
                    if actual or planned:
                        view_switch("list" if as_list else "cards", len(actual))
                    grid_style = ("grid-template-columns:"
                                 "repeat(auto-fit,minmax(150px,1fr))")
                    # Fixed (not minmax) so planned cards stay the size they
                    # already settle at once there are several of them,
                    # instead of stretching to fill the row when there are
                    # only one or two.
                    planned_grid_style = ("grid-template-columns:"
                                          "repeat(auto-fill,150px)")
                    if not actual and not planned:
                        with theme.card(pad=40):
                            with ui.column().classes("items-center w-full gap-2"):
                                ui.icon("restaurant").classes("text-5xl").style(
                                    f"color:{theme.LINE}")
                                ui.label("Nothing logged yet").classes("ph-muted")
                                ui.label("Tap “Add food” to start your day."
                                         ).classes("ph-muted text-xs")
                    if actual and as_list:
                        with ui.element("div").classes(
                                "ph-card ph-entry-list w-full").mark("entries-list"):
                            for r in actual:
                                entry_row(r)
                    elif actual:
                        with ui.element("div").classes("ph-grid w-full").style(
                                grid_style).mark("entries-cards"):
                            for r in actual:
                                entry_tile(r, solo=len(actual) == 1)
                    # Always shown (even with nothing planned yet) so there's
                    # always a way to add a planned food, not just when one
                    # already exists.
                    with ui.row().classes("items-center gap-3 w-full").style(
                            f'margin:{"18px" if actual else "0"} 0 4px'):
                        ui.element("div").style(
                            f"flex:1;height:2px;background:{theme.BLUE};"
                            "border-radius:1px")
                        ui.label("Planned — tap to mark as eaten").classes(
                            "ph-muted text-xs font-medium")
                        ui.element("div").style(
                            f"flex:1;height:2px;background:{theme.BLUE};"
                            "border-radius:1px")
                    if as_list:
                        with ui.element("div").classes(
                                "ph-entry-list ph-entry-planned w-full"):
                            for r in planned:
                                entry_row(r, planned=True)
                            with ui.element("div").classes("ph-entry-row").style(
                                    f"justify-content:center;color:{theme.MUTED}").on(
                                    "click", lambda: _open_add_sheet(
                                        db, state, refresh_all, planned=True)
                                    ).mark("add-planned"):
                                ui.icon("add").style("font-size:20px")
                                ui.label("Add planned food").classes(
                                    "text-sm font-medium")
                    else:
                        with ui.element("div").classes("ph-grid w-full").style(
                                planned_grid_style):
                            for r in planned:
                                entry_tile(r, planned=True)
                            _add_planned_tile(db, state, refresh_all)
                eaten()

                @ui.refreshable
                def workouts() -> None:
                    _workouts(db, state["day"],
                              lambda: (workouts.refresh(), kind_again()))
                workouts()

                def show_added(ids: list[int], how: str = "", was: list[dict] = (),
                               refresh=refresh_all) -> None:
                    """Lines that were just logged: lit up, scrolled to, and
                    an Undo that takes them out again (and puts back what they
                    replaced, ``was``)."""
                    state["lit"] = set(ids)
                    refresh()

                    def undo() -> None:
                        for entry_id in ids:
                            db.delete_entry(entry_id)
                        for snapshot in was:
                            db.restore_entry(snapshot)
                        state["lit"] = set()
                        refresh_all()
                    n = len(ids)
                    undo_bar(f"Added {n} {'line' if n == 1 else 'lines'} {how}".strip(),
                             undo, seconds=12)
                    with ui.context.client.content:   # once the new lines are drawn
                        ui.timer(0.25, lambda: ui.run_javascript(_TO_WHAT_WAS_ADDED),
                                 once=True)

                def from_the_chat() -> None:
                    """What a chat card just did on this day (then the chat
                    goes away and this page opens), or the + on Home
                    (``add_from_home``): the page scrolls to its lines, lit up for a moment. Lines it added get an Undo
                    that takes them out again."""
                    from .ask import take_just_added
                    got = take_just_added()
                    if not got or got.get("day") != state["day"] or not got.get("ids"):
                        return
                    if "was" in got:                # added, not changed or given a photo
                        show_added(list(got["ids"]), got.get("how", "from the chat"),
                                   got.get("was") or [], refresh=eaten.refresh)
                        return
                    state["lit"] = set(got["ids"])
                    eaten.refresh()
                    ui.run_javascript(_TO_WHAT_WAS_ADDED)
                ui.timer(0, from_the_chat, once=True)

            # summary column
            with ui.column().classes("gap-5").style("flex:1 1 300px;min-width:300px"):
                @ui.refreshable
                def summary() -> None:
                    totals = db.totals_for_day(state["day"])
                    goals = planner.day_goals(db.goals(), totals)
                    is_today = state["day"] == today_iso()
                    rows = db.entries_for_day(state["day"], include_planned=True)
                    has_entries = any(not r["planned"] for r in rows)
                    keys = ("energy_kcal", "protein_g", "carbs_g", "fat_g")
                    planned_totals = _with_planned(totals, rows)
                    with ui.column().classes("w-full gap-5"):
                        _grade_card(state["day"], totals, goals, has_entries,
                                    planned_totals)
                        if has_entries and not state["partial"]:
                            _partial_offer(totals, goals, is_today,
                                           lambda: flag(True))
                        with ui.row().classes("w-full gap-5").style(
                                "flex-wrap:wrap"):
                            with ui.element("div").style(
                                    "flex:1 1 290px;min-width:min(290px,100%)"):
                                with theme.link_card(
                                        f'/today/{state["day"]}/insights',
                                        pad=22, accent=theme.PRIMARY,
                                        mark="link-insights"):
                                    ui.label("Today's totals" if is_today
                                             else "Totals").classes(
                                        "ph-muted text-sm")
                                    with ui.column().classes(
                                            "gap-3 w-full").style(
                                            "margin-top:10px"):
                                        for k in keys:
                                            mini_intake_bar(
                                                k, totals[k], goals.get(k),
                                                compact=True)
                            if planned_totals is not None:
                                with_planned = {k: planned_totals[k] for k in keys}
                                planned_goals = planner.day_goals(goals, planned_totals)
                                with ui.element("div").style(
                                        "flex:1 1 290px;min-width:min(290px,100%)"):
                                    with theme.link_card(
                                            f'/today/{state["day"]}/insights/planned',
                                            pad=22, accent=theme.PRIMARY,
                                            mark="link-insights-planned"):
                                        ui.label("With planned foods").classes(
                                            "ph-muted text-sm")
                                        with ui.column().classes(
                                                "gap-3 w-full").style(
                                                "margin-top:10px"):
                                            for k in keys:
                                                mini_intake_bar(
                                                    k, with_planned[k],
                                                    planned_goals.get(k),
                                                    compact=True)
                summary()

        # On a phone the big "Add food" button scrolls away with the list; this
        # one stays under the thumb (see .ph-fab: phones only).
        _add_fab(lambda: _open_add_sheet(db, state, refresh_all))

        # No note yet: the "Add note" card sits at the very bottom of the page.
        note_bottom = ui.column().classes("w-full gap-0")
        _day_note(db, state, note_top, note_bottom)


def _workouts(db: NutritionDB, day: str, refresh) -> None:
    """The day's workouts from the watch (garmin_sync), under the foods:
    nothing when there are none. A workout with parts (a Mixed Session) is one
    row with its parts under it; its cross removes it (``refresh`` draws the
    list again). Calories are shown only: they are part of
    what the watch counts for the whole day, never something on top."""
    workouts = db.garmin_workouts(day)
    if not workouts:
        return

    def row(workout: dict, *, part: bool = False) -> None:
        with ui.row().classes("items-center w-full no-wrap gap-3").style(
                "padding:10px 16px" + (" 10px 44px;min-height:0" if part else "")).mark(
                f'workout-{workout["activity_id"]}'):
            if not part:
                ui.icon("fitness_center").style(f"font-size:22px;color:{theme.PRIMARY}")
            with ui.column().classes("gap-0").style("flex:1;min-width:0"):
                ui.label(ui_.workout_name(workout)).classes(
                    "text-sm" if part else "text-base font-medium")
                line = ui_.workout_line(workout)
                if line:
                    ui.label(line).classes("ph-muted text-xs")
                ui_.workout_reps(db, workout)
            if workout.get("kcal") is not None:
                ui.label(f'{workout["kcal"]:.0f} kcal').classes(
                    "ph-num " + ("ph-muted text-xs" if part else "text-sm")).style(
                    "white-space:nowrap")
            if not part:
                ui_.workout_remove_button(db, workout, refresh)

    with ui.column().classes("w-full gap-2").mark("workouts"):
        # RepCounter is no workout, but it shows here with its reps
        ui.label("Workouts" if all(map(activities.counts, workouts)) else "Activities"
                 ).classes("ph-muted text-xs font-medium").style(
            "margin-left:4px")
        with ui.element("div").classes("ph-card w-full").style("padding:6px 0"):
            for workout in workouts:
                with ui.column().classes("w-full gap-0"):
                    row(workout)
                    for part in workout["parts"]:
                        row(part, part=True)
        ui.label("From your watch. A workout's calories are part of the day's "
                 "burn, not extra.").classes("ph-muted text-xs").style("margin-left:4px")


def _relative_label(d: date) -> str:
    delta = (d - clock.today()).days
    if delta == -1:
        return "Yesterday"
    if delta == 1:
        return "Tomorrow"
    return f"{-delta} days ago" if delta < 0 else f"In {delta} days"


def _day_header(db, state: dict) -> None:
    d = date.fromisoformat(state["day"])
    is_today = state["day"] == today_iso()

    def go(delta: int) -> None:
        ui.navigate.to(f"/today/{(d + timedelta(days=delta)).isoformat()}")

    title = "ph-display text-4xl leading-none ph-daytitle"
    with ui.column().classes("gap-0").style("margin-bottom:2px"):
        # no-wrap: the arrows always stay beside the date (see .ph-dayhead in
        # core/theme.py for how it shrinks to fit on a phone)
        with ui.row().classes("items-center gap-1 no-wrap ph-dayhead"):
            ui.button(icon="chevron_left", on_click=lambda: go(-1)).props(
                "flat round color=dark size=xl")
            if is_today:
                ui.label("Today").classes(title)
            else:
                _date_label(state["day"], title)
            ui.button(icon="chevron_right", on_click=lambda: go(1)).props(
                "flat round color=dark size=xl")
            ui.button(icon="calendar_month",
                      on_click=lambda: open_day_picker(db, state["day"])).props(
                "flat round dense color=dark").style("margin-left:4px")
        subtitle_style = "margin-top:6px;margin-left:4px"
        if is_today:
            _date_label(state["day"], "ph-muted text-sm", subtitle_style)
        else:
            # Another day (the arrows, the calendar, a day opened from Trends
            # or the Diary): one tap back to today, beside how far away it is.
            # Here rather than beside the arrows, which have no room for it
            # on a phone.
            with ui.row().classes("items-center gap-3 no-wrap").style(
                    subtitle_style):
                ui.label(_relative_label(d)).classes("ph-muted text-sm")
                ui.button("Go to today", icon="today",
                          on_click=lambda: ui.navigate.to("/today")).props(
                    "flat no-caps dense color=primary").style(
                    "margin:-6px 0").mark("go-to-today")


# --- add sheet (bottom-sheet food picker) ------------------------------------
def _add_fab(on_click) -> None:
    ui.button(icon="add", color=None, on_click=on_click).props(
        'fab aria-label="Add food"').classes("ph-fab").style(
        f"background:{theme.PRIMARY};color:{theme.ON_PRIMARY}").mark("add-food-fab")


def add_from_home(db: NutritionDB) -> None:
    """The same + on Home: the add sheet for today, and once something is
    added Today opens at the new lines, lit up and with an Undo (it takes
    them over like a chat card's, ``ask.take_just_added``)."""
    def open_sheet() -> None:
        day = today_iso()                  # at the tap: Home may be open since yesterday

        def ids() -> list[int]:
            return [r["entry_id"] for r in db.entries_for_day(day, include_planned=True)]
        before = set(ids())

        def to_today() -> None:
            from .ask import leave_just_added
            leave_just_added(day, [i for i in ids() if i not in before], was=[], how="")
            ui.navigate.to("/today" if day == today_iso() else f"/today/{day}")
        _open_add_sheet(db, {"day": day}, to_today)
    _add_fab(open_sheet)


def _open_add_sheet(db, state, refresh_all, *, planned: bool = False) -> None:
    # every variation too, so a search finds one by its own name
    variations = db.foods(include_variations=True)
    foods = foodsearch.listed(variations)
    sheet_state = {"mode": "list", "food": None, "grams": 100.0, "planned": planned,
                   "recents": db.recent_foods(), "show_all": False,
                   "day_before": _day_before(state["day"]), "term": "", "fill": None}

    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style(
            "width:92vw;max-width:560px;max-height:88vh;overflow-y:auto;padding:18px"
            ).mark("add-sheet") as card:

        @ui.refreshable
        def body() -> None:
            # The food list keeps the sheet at full height. The dialog is
            # centred, so a sheet that shrank around one or two search results
            # slid down the screen, under a phone's keyboard; at full height
            # the results stay just below the search field. The other steps
            # fit their content.
            card.style("height:88vh" if sheet_state["mode"] == "list" and foods
                       else "height:auto")
            if sheet_state["mode"] == "list":
                _sheet_list(db, foods, sheet_state, body, dialog, variations)
            elif sheet_state["mode"] == "variant":
                _sheet_variant(db, sheet_state, body, dialog)
            elif sheet_state["mode"] == "custom":
                _sheet_custom(db, state, sheet_state, body, dialog, refresh_all)
            elif sheet_state["mode"] == "day_before":
                _sheet_day_before(db, state, sheet_state, body, dialog, refresh_all)
            elif sheet_state["mode"] == "fill":
                _sheet_fill(db, sheet_state, body)
            elif sheet_state["mode"] == "filled":
                _sheet_filled(db, state, sheet_state, body, dialog, refresh_all)
            else:
                _sheet_amount(db, state, sheet_state, body, dialog, refresh_all)
        body()
    dialog.open()


def _add_planned_tile(db, state, refresh_all) -> None:
    """A grid tile matching entry_tile's size, at the end of the planned
    row — tapping it opens the same add-food sheet used for actual entries,
    but logs the result as planned (faded, tap-to-confirm) instead."""
    with ui.element("div").classes("ph-lift").style(
            "padding:10px;cursor:pointer;max-width:180px").on(
            "click", lambda: _open_add_sheet(db, state, refresh_all, planned=True)
            ).mark("add-planned"):
        with ui.element("div").style(
                "width:100%;aspect-ratio:1;border-radius:14px;"
                f"border:2px dashed {theme.LINE};display:flex;"
                "align-items:center;justify-content:center"):
            ui.icon("add").style(f"font-size:32px;color:{theme.MUTED}")
        ui.label("Add planned food").classes("text-sm font-medium").style(
            f"margin-top:6px;color:{theme.MUTED}")


SHEET_RESULTS = 24      # search results drawn at once; typing more narrows them


def _when(day: str) -> str:
    """'today', 'yesterday', '3 days ago', or the date for anything older."""
    ago = (clock.today() - date.fromisoformat(day)).days
    if ago <= 0:
        return "today"
    if ago == 1:
        return "yesterday"
    if ago < 14:
        return f"{ago} days ago"
    return f"{date.fromisoformat(day):%d %b}"


def _sheet_tile(food: dict, title: str, sub: str, on_click) -> None:
    """One food in the add sheet: photo, MEAL/ESTIMATE badge, name, a line under it."""
    with ui.element("div").classes("ph-lift").style(
            "cursor:pointer;position:relative").on("click", on_click).mark(
            f'sheettile-{food["id"]}'):
        food_square(food)
        if food["is_meal"] or food["is_estimate"]:
            bg, fg, text = ((theme.PURPLE, "white", "MEAL") if food["is_meal"] else
                            (theme.CAUTION, theme.ON_CAUTION, "ESTIMATE"))
            with ui.element("div").style(
                    f"position:absolute;top:6px;left:6px;background:{bg};color:{fg};"
                    "border-radius:9px;padding:1px 7px;font-size:10px;"
                    "font-weight:600"):
                ui.label(text)
        ui.label(title).classes("text-sm font-medium ph-clamp2").style(
            "margin-top:6px")
        ui.label(sub).classes("ph-muted text-xs")


def _sheet_list(db, foods, sheet_state, body, dialog, variations) -> None:
    """The first step of adding: the foods you logged lately (one tap picks the
    exact variation, at the amount you had last time), and a search over the
    whole library, which finds a variation by its own name too (``variations``,
    see ``foodsearch.rank``). The library itself is only drawn on request: a tile for
    every food made the sheet slow to open and fourteen screens long."""
    with ui.row().classes("items-center justify-between w-full"):
        ui.label("Add planned food" if sheet_state["planned"] else "Add food").classes(
            "ph-display text-2xl")
        ui.button(icon="close", on_click=dialog.close).props(
            "flat round dense color=dark")
    if not foods:
        ui.button("Custom food, just this once", icon="edit_note",
                  on_click=lambda: (sheet_state.update(mode="custom"),
                                    body.refresh())).props(
            "flat no-caps dense color=primary").classes("w-full")
        with ui.column().classes("items-center w-full gap-2").style("padding:24px 0"):
            ui.label("No foods yet").classes("ph-muted")
            ui.button("Add foods", icon="add",
                      on_click=lambda: (dialog.close(),
                                        ui.navigate.to("/library"))).props(
                "unelevated no-caps color=primary")
        return

    recents = sheet_state["recents"]
    boost = {f["id"]: f["recency"] for f in recents}
    # A product is drawn once, as its default variation: let it rank by the
    # variation you actually log.
    by_group = {f["group_id"]: f["recency"] for f in recents if f["group_id"]}
    # the library's row of each product (it knows how many variations exist)
    product_row = {f["group_id"]: f for f in foods if f["group_id"]}
    for f in foods:
        if f["group_id"]:
            boost[f["id"]] = max(boost.get(f["id"], 0.0), by_group.get(f["group_id"], 0.0))

    # debounce: one redraw when you pause typing, not one per letter
    search = ui.input(placeholder=f"Search {len(foods)} foods…",
                      value=sheet_state["term"]).props(
        "outlined dense rounded clearable debounce=200").classes(
        "w-full").style("margin-top:6px").mark("sheet-search")
    holder = ui.element("div").classes("w-full")
    # three tiles across on a phone, so 18 recent foods are six rows
    grid_style = ("grid-template-columns:repeat(auto-fill,minmax(96px,1fr));"
                  "gap:12px;padding-top:10px")

    def pick(food: dict, grams: float | None = None) -> None:
        sheet_state["food"] = food
        # a variation found by its own name (``variation_hit``) is chosen already
        sheet_state["mode"] = ("variant" if grams is None and food["group_id"]
                               and not food.get("variation_hit")
                               and (food.get("variant_count") or 0) > 1 else "amount")
        if sheet_state["mode"] == "amount":
            # start from what you had of it the last time
            sheet_state["grams"] = float(grams or db.last_grams(food["id"])
                                         or food["serving_grams"] or 100)
        body.refresh()

    def library_tiles(shown: list[dict]) -> None:
        with ui.element("div").classes("ph-grid w-full").style(grid_style):
            for f in shown:
                _sheet_tile(f, display_name(f),
                            f'per {fmt(f["serving_grams"], "g")} g',
                            lambda food=f: pick(food))

    def draw(term: str = "") -> None:
        holder.clear()
        term = (term or "").strip()
        sheet_state["term"] = term
        with holder:
            if term:
                shown, total = foodsearch.rank(foods, term, SHEET_RESULTS, boost,
                                               variations=variations)
                if not shown:
                    ui.label(f"Nothing called “{term}” in your foods.").classes(
                        "ph-muted text-sm").style("padding:18px 4px 6px")
                else:
                    library_tiles(shown)
                    if total > len(shown):
                        ui.label(f"Showing {len(shown)} of {total}. Type more to "
                                 "narrow it down.").classes(
                            "ph-muted text-xs").style("padding:10px 4px 0")
                _not_in_foods(db, term, sheet_state, body, pick, found=bool(shown))
            elif sheet_state["show_all"] or not recents:
                library_tiles(foods)
            else:
                ui.label("Recent").classes("ph-muted text-xs font-medium").style(
                    "padding:12px 2px 0")
                with ui.element("div").classes("ph-grid w-full").style(
                        grid_style.replace("padding-top:10px", "padding-top:6px")):
                    for f in recents:
                        product = product_row.get(f["group_id"])
                        if product and (product.get("variant_count") or 0) > 1:
                            # a product with several variations is one tile;
                            # which one it is today is the next tap
                            _sheet_tile(product, display_name(product),
                                        f'choose kind · {_when(f["last_day"])}',
                                        lambda food=product: pick(food))
                        else:
                            _sheet_tile(
                                f, variation_label(f),
                                f'{fmt(f["last_grams"], "g")} g · '
                                f'{_when(f["last_day"])}',
                                lambda food=f: pick(food, food["last_grams"]))
                ui.button(f'Again from {_when(sheet_state["day_before"])}',
                          icon="replay",
                          on_click=lambda: (sheet_state.update(mode="day_before"),
                                            body.refresh())).props(
                    "flat no-caps dense color=primary").classes("w-full").style(
                    "margin-top:10px").mark("sheet-day-before")
                ui.button(f"Browse all {len(foods)} foods", icon="apps",
                          on_click=lambda: (sheet_state.update(show_all=True),
                                            draw())).props(
                    "flat no-caps dense color=primary").classes("w-full").style(
                    "margin-top:0").mark("sheet-browse-all")
            ui.button("Scan a barcode", icon="qr_code_scanner",
                      on_click=lambda: scan_flow(db, pick)).props(
                "flat no-caps dense color=primary").classes("w-full").style(
                "margin-top:4px").mark("sheet-scan")
            ui.button("Custom food, just this once", icon="edit_note",
                      on_click=lambda: (sheet_state.update(mode="custom"),
                                        body.refresh())).props(
                "flat no-caps dense color=primary").classes("w-full").style(
                "margin-top:0")
    draw(sheet_state["term"])
    search.on_value_change(lambda e: draw(e.value))
    # With a keyboard and mouse, start in the search field. Not on a touch
    # screen: there the keyboard would slide over the recent foods.
    ui.run_javascript(
        "if (window.matchMedia('(hover: hover) and (pointer: fine)').matches) "
        f"setTimeout(() => getHtmlElement({search.id})?.querySelector('input')"
        "?.focus(), 150);")


def _not_in_foods(db, term: str, sheet_state, body, pick, *, found: bool) -> None:
    """Under a search: the ways to add a food that is not in the library
    yet, each ending on "How much?" (or straight in the log)."""
    def open_new(food_id: int) -> None:
        pick(db.get_food(food_id))

    def form() -> None:
        with ui.dialog().props("persistent") as d:
            _food_form(db, d, None, {"name": term}, lambda: None, "New food",
                       on_id=open_new)
        d.open()

    with ui.column().classes("w-full gap-1").style("margin-top:14px").mark(
            "sheet-new-food"):
        ui.label("Not what you meant?" if found else "Add it as a new food:").classes(
            "ph-muted text-xs font-medium").style("padding:0 2px")
        if newfood.available():
            ui.button(f"Let Claude fill in “{term}”", icon="auto_awesome",
                      on_click=lambda: (sheet_state.update(
                          mode="fill", fill={"name": term, "description": "",
                                             "photo": "", "values": None}),
                          body.refresh())).props(
                "unelevated no-caps color=primary").classes("w-full").mark("sheet-fill")
        ui.button(f"Find “{term}” on Open Food Facts", icon="shopping_cart",
                  on_click=lambda: _import_dialog(db, lambda: None, search=term,
                                                  on_id=open_new)).props(
            "flat no-caps dense color=primary").classes("w-full").mark("sheet-off")
        ui.button("New food from its label" if chat.available() else "New food",
                  icon="photo_camera" if chat.available() else "add",
                  on_click=form).props(
            "flat no-caps dense color=primary").classes("w-full").mark("sheet-new-form")


def _sheet_fill(db, sheet_state, body) -> None:
    """Let Claude fill it in: the name, a few words if he likes, and a photo
    if he has one. Claude's values come back on the next step; nothing is
    added here."""
    fill = sheet_state["fill"]
    with ui.row().classes("items-center gap-2 w-full no-wrap"):
        ui.button(icon="arrow_back_ios_new",
                  on_click=lambda: (sheet_state.update(mode="list"),
                                    body.refresh())).props("flat round dense color=dark")
        ui.label("Let Claude fill it in").classes("ph-display text-2xl")
    ui.label("Claude estimates its values per 100 g and a usual portion. You see "
             "them before anything is added.").classes("ph-muted text-sm")
    name = ui.input("Name", value=fill["name"]).props("outlined dense").classes(
        "w-full").style("margin-top:8px").mark("fill-name")
    about = ui.input("What is it? (optional)", value=fill["description"],
                     placeholder="from the snack bar, with garlic sauce").props(
        "outlined dense").classes("w-full").mark("fill-about")

    photo_row = ui.row().classes("items-center gap-3 w-full no-wrap").style(
        "margin-top:6px")

    def draw_photo() -> None:
        photo_row.clear()
        with photo_row:
            if fill["photo"]:
                food_thumb({"image_path": fill["photo"], "name": fill["name"]}, size=56)
            ui.button("Another photo" if fill["photo"] else "Add a photo (optional)",
                      icon="photo_camera").props(
                "outline no-caps dense color=primary").style(
                "padding:2px 10px").on(
                "click", js_handler=f"() => runMethod({picker.id}, 'pickFiles', [])"
            ).mark("fill-photo")
            if not fill["photo"]:
                ui.label("Of the food or the dish: it helps the estimate and "
                         "becomes its photo.").classes("ph-muted text-xs")

    async def got_photo(event) -> None:
        fill["photo"], fill["bytes"] = await _upload_with_bytes(event)
        picker.reset()
        draw_photo()

    picker = ui.upload(auto_upload=True, max_files=1, on_upload=got_photo,
                       max_file_size=25_000_000).props(
        'accept="image/*"').classes("hidden").mark("fill-upload")
    draw_photo()
    problem = ui.label().classes("text-sm").style(f"color:{theme.WARN}").mark(
        "fill-problem")
    problem.set_visibility(False)

    async def go() -> None:
        fill["name"] = (name.value or "").strip()
        fill["description"] = (about.value or "").strip()
        if not fill["name"]:
            ui.notify("Give it a name", type="warning")
            return
        button.disable()
        busy = ui.notification("Claude is filling it in…", spinner=True, timeout=None)
        try:
            made = await newfood.fill_in(db, fill["name"], fill["description"],
                                         fill.get("bytes"))
        finally:
            busy.dismiss()
        if made.values is None:
            if not button.is_deleted:
                button.enable()
                problem.set_text(made.error)
                problem.set_visibility(True)
            return
        fill["values"] = {**made.values,
                          "estimated_by": chat.MODEL_LABELS.get(made.model, "")}
        sheet_state["mode"] = "filled"
        body.refresh()

    button = theme.big_button("Fill it in", "auto_awesome", go, bg=theme.PRIMARY,
                              fg=theme.ON_PRIMARY, icon_color=theme.ON_PRIMARY).mark(
        "fill-go").style("margin-top:14px")


def _sheet_filled(db, state, sheet_state, body, dialog, refresh_all) -> None:
    """Claude's values, an amount, and the choice: keep it in the library,
    or log it just this once. Only a tap here writes."""
    fill = sheet_state["fill"]
    values = fill["values"]
    serving = float(values.get("serving_grams") or 100)
    amount = {"grams": serving if values.get("portion_given") else 100.0}
    planned_add = bool(sheet_state["planned"])

    with ui.row().classes("items-center gap-2 w-full no-wrap"):
        ui.button(icon="arrow_back_ios_new",
                  on_click=lambda: (sheet_state.update(mode="fill"),
                                    body.refresh())).props("flat round dense color=dark")
        ui.label("How much?").classes("ph-display text-2xl")
    with ui.row().classes("items-center gap-3 w-full no-wrap").style("margin-top:4px"):
        food_thumb({"image_path": fill["photo"], "name": values["name"],
                    "icon": values.get("icon")}, size=80)
        with ui.column().classes("gap-0"):
            ui.label(values["name"]).classes("text-xl font-medium").mark("filled-name")
            ui.label(f'ESTIMATE · by Claude ({values.get("estimated_by") or "?"})'
                     ).classes("text-xs font-semibold").style(
                f"background:{theme.CAUTION};color:{theme.ON_CAUTION};"
                "border-radius:9px;padding:1px 8px;align-self:flex-start")
            if values.get("portion_given"):
                ui.label(f'{portion_phrase(values.get("serving_label") or "portion")} '
                         f'≈ {fmt(serving, "g")} g').classes("ph-muted text-sm")
    ui.label("Per 100 g: " + macro_line(values)).classes("ph-num text-sm").style(
        "margin-top:8px").mark("filled-per100")

    with ui.row().classes("items-end justify-center gap-3 w-full no-wrap").style(
            "margin-top:10px"):
        grams_input = ui.number("Grams", value=amount["grams"], min=0, step=5).props(
            "outlined dense suffix=g").classes("w-28 ph-num").mark("filled-grams")
    amount_line = ui.label().classes("ph-num text-sm w-full text-center").style(
        "margin-top:6px")

    def show() -> None:
        amount["grams"] = float(grams_input.value or 0)
        g = amount["grams"] / 100.0
        amount_line.set_text(f'= {fmt((values.get("energy_kcal") or 0) * g, "kcal")} kcal'
                             f' · {fmt((values.get("protein_g") or 0) * g, "g")} g protein')
    grams_input.on_value_change(lambda _e: show())
    show()

    def add(keep: bool) -> None:
        if problem := _amount_problem(amount["grams"]):
            ui.notify(problem, type="warning")
            return
        food_id, _ = newfood.add(db, values, amount["grams"], state["day"], keep=keep,
                                 planned=planned_add, image_path=fill["photo"])
        if food_id and not fill["photo"]:
            ui_.photo_in_background(db, food_id)     # kept in your foods, no photo
        ui.notify(f'Added {values["name"]}' + (" as planned" if planned_add else "")
                  + (", and kept it in your foods" if keep else ""), type="positive")
        dialog.close()
        refresh_all()

    def check_first() -> None:
        def saved(food_id: int) -> None:
            sheet_state["food"] = db.get_food(food_id)
            sheet_state["grams"] = amount["grams"]
            sheet_state["mode"] = "amount"
            body.refresh()

        prefill = {**values, "image_path": fill["photo"]}
        with ui.dialog().props("persistent") as d:
            _food_form(db, d, None, prefill, lambda: None, "Check the estimate",
                       kind="estimate", on_id=saved)
        d.open()

    theme.big_button("Add, and keep it in my foods", "bookmark_add",
                     lambda: add(True), bg=theme.PRIMARY, fg=theme.ON_PRIMARY,
                     icon_color=theme.ON_PRIMARY).mark("filled-keep").style("margin-top:14px")
    ui.button("Add just this once", icon="check", on_click=lambda: add(False)).props(
        "flat no-caps color=primary").classes("w-full").mark("filled-once")
    ui.button("Check the values first", icon="edit", on_click=check_first).props(
        "flat no-caps dense color=primary").classes("w-full").mark("filled-check")
    ui.label("Typical values for this kind of food, not measured: it is saved as "
             "an estimate, kept out of leaderboards and Plan a day."
             + ("" if fill["photo"] else " No photo needed: its tile shows the emoji.")
             ).classes("ph-muted text-xs").style("margin-top:4px")


def _day_before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def _sheet_day_before(db, state, sheet_state, body, dialog, refresh_all) -> None:
    """Tick what you had the day before and add it again in one go, each with
    the same amount and the same tweaks. For the breakfast that repeats."""
    source = sheet_state["day_before"]
    rows = db.entries_for_day(source)
    picked: set[int] = set()
    planned_add = bool(sheet_state["planned"])
    with ui.row().classes("items-center gap-2 w-full no-wrap"):
        ui.button(icon="arrow_back_ios_new",
                  on_click=lambda: (sheet_state.update(mode="list"),
                                    body.refresh())).props("flat round dense color=dark")
        ui.label(f"Again from {_when(source)}").classes("ph-display text-2xl")
    if not rows:
        ui.label(f"Nothing was logged on {_short_date(source)}.").classes(
            "ph-muted text-sm").style("padding:18px 4px")
        return
    ui.label("Tick what you are having again.").classes("ph-muted text-xs")

    def add() -> None:
        if not picked:
            ui.notify("Tick at least one food", type="warning")
            return
        chosen = [r["entry_id"] for r in rows if r["entry_id"] in picked]
        db.copy_entries_to_day(chosen, state["day"], planned=planned_add)
        ui.notify(f"Added {len(chosen)} food{'s' if len(chosen) != 1 else ''}"
                  + (" as planned" if planned_add else ""), type="positive")
        dialog.close()
        refresh_all()

    @ui.refreshable
    def listing() -> None:
        for r in rows:
            on = r["entry_id"] in picked
            with ui.row().classes("items-center gap-3 w-full no-wrap").style(
                    "cursor:pointer;padding:6px 4px;border-radius:14px;"
                    f"background:{theme.PRIMARY_SOFT if on else 'transparent'}").on(
                    "click", lambda rid=r["entry_id"]: (
                        picked.symmetric_difference_update({rid}),
                        listing.refresh(), button.refresh())).mark(
                    f'again-{r["entry_id"]}'):
                ui.icon("check_circle" if on else "radio_button_unchecked").classes(
                    "text-2xl").style(
                    f"color:{theme.PRIMARY if on else theme.MUTED};flex:0 0 auto")
                food_thumb(r, size=44, radius=12)
                with ui.column().classes("gap-0 grow").style("min-width:0"):
                    ui.label(variation_label(r)).classes("text-sm ph-clamp2")
                    ui.label(f'{fmt(r["grams"], "g")} g · '
                             f'{fmt(r["energy_kcal"] or 0, "kcal")} kcal').classes(
                        "ph-muted text-xs ph-num")

    @ui.refreshable
    def button() -> None:
        n = len(picked)
        label = (f"Add {n} food{'s' if n != 1 else ''}" if n else "Add")
        theme.big_button(label + (" as planned" if planned_add and n else ""),
                         "check", add, bg=theme.PRIMARY, fg=theme.ON_PRIMARY,
                         icon_color=theme.ON_PRIMARY).mark("confirm-again").style(
            "margin-top:10px" + ("" if n else ";opacity:.5"))

    with ui.column().classes("w-full gap-1").style("margin-top:6px"):
        listing()
    with ui.row().classes("w-full items-center justify-between"):
        ui.button("Tick all", on_click=lambda: (
            picked.update(r["entry_id"] for r in rows), listing.refresh(),
            button.refresh())).props("flat no-caps dense color=primary")
        button()


def _sheet_variant(db, sheet_state, body, dialog) -> None:
    """Which variation of a product ("Salami" vs. "BBQ Chicken") to log —
    slots in between the search list and the amount step, only for
    products with more than one variation (see _sheet_list.pick)."""
    product = db.get_product(sheet_state["food"]["group_id"])
    with ui.row().classes("items-center gap-2 w-full"):
        ui.button(icon="arrow_back_ios_new",
                  on_click=lambda: (sheet_state.update(mode="list"),
                                    body.refresh())).props("flat round dense color=dark")
        ui.label(f'Which {product["name"]}?').classes("ph-display text-2xl")

    def pick(food_id: int) -> None:
        food = db.get_food(food_id)
        sheet_state["food"] = food
        # the amount you had of this variation the last time
        sheet_state["grams"] = float(db.last_grams(food_id)
                                     or food["serving_grams"] or 100)
        sheet_state["mode"] = "amount"
        body.refresh()

    variations = db.product_variations(sheet_state["food"]["group_id"])
    variation_picker(variations, product["default_food_id"], pick)


def _sheet_custom(db, state, sheet_state, body, dialog, refresh_all) -> None:
    """A one-off food logged straight onto today's day — name, photo and
    nutrients typed in on the spot. Stored as an archived food row (so
    ``db.upsert_food``/image handling can be reused as-is) that never shows
    up in the Foods library, leaderboards, or Plan a day suggestions — the
    same treatment already given to any other archived food."""
    with ui.row().classes("items-center gap-2 w-full"):
        ui.button(icon="arrow_back_ios_new",
                  on_click=lambda: (sheet_state.update(mode="list"),
                                    body.refresh())).props("flat round dense color=dark")
        ui.label("Custom food").classes("ph-display text-2xl")
    ui.label("Logged just for today — won't be saved to your food library."
             ).classes("ph-muted text-xs").style("margin-top:-4px")

    current = {"image_path": "", "name": ""}
    _photo_picker(current)

    name_input = ui.input("Name").props("outlined dense").classes(
        "w-full").style("margin-top:8px")
    name_input.on_value_change(lambda e: current.update(name=e.value))
    grams_input = ui.number("Amount", value=100, min=0, step=5).props(
        "outlined dense suffix=g").classes("w-32 ph-num").style("margin-top:8px")

    ui.label("Nutrients").classes("ph-muted text-xs").style("margin-top:12px")
    with ui.row().classes("items-center gap-2 w-full no-wrap"):
        ui.label("Amounts below are per").classes("ph-muted text-sm")
        basis_input = ui.number(value=100, min=1, step=10).props(
            "outlined dense").classes("w-24 ph-num")
        ui.label("g / ml").classes("ph-muted text-sm")
    inputs = _nutrient_inputs({})
    _link_salt_and_sodium(inputs)
    abv_input = _abv_input({})

    planned_add = bool(sheet_state["planned"])

    def add() -> None:
        name = (name_input.value or "").strip()
        if not name:
            ui.notify("Give it a name", type="warning")
            return
        basis = float(basis_input.value or 0) or 100.0
        grams = float(grams_input.value or 0)
        if problem := _amount_problem(grams):
            ui.notify(problem, type="warning")
            return
        data = {"name": name, "image_path": current["image_path"],
                "serving_grams": grams or 100, "is_meal": 0, "is_estimate": 0,
                "is_custom": 1,
                **{k: parse_decimal(inputs[k].value) / basis * 100.0
                   for k in inputs},
                "alcohol_g": abv_grams(abv_input)}
        db.add_custom_entry(state["day"], data, grams, planned=planned_add)
        ui.notify(f"Added {name}" + (" as planned" if planned_add else ""),
                 type="positive")
        dialog.close()
        refresh_all()

    is_today = state["day"] == today_iso()
    add_label = ("Add as planned" if planned_add else
                "Add to today" if is_today else "Add")
    theme.big_button(add_label, "check", add,
                     bg=theme.PRIMARY, fg=theme.ON_PRIMARY, icon_color=theme.ON_PRIMARY).mark(
        "confirm-add-custom").style("margin-top:16px")


def _nutrient_override_rows(per100: dict, basis: float, name: str,
                            food_label: str
                            ) -> tuple[object, object, dict[str, object], object]:
    """Editable per-``basis``-gram fields (one per DISPLAY_NUTRIENT) for a
    product's per-instance nutrient tweak — e.g. this jar's label actually
    reads a bit different than usual — plus an optional name override (e.g.
    logging different specific beers under one generic "Beer" product
    without a library entry each) and, since alcohol is deliberately left
    out of DISPLAY_NUTRIENTS (see nutrients.py), its own ABV% field. Also
    returns the basis-amount input itself, editable so a label read off a
    differently-sized package (e.g. "per 120 g") can be typed in directly
    instead of hand-converting it first. Backed by a per-100g profile
    (``per100``) for consistent storage.
    Returns (name_input, basis_input, {nutrient_key: input_element}, abv_input)."""
    name_input = ui.input("Name this time (optional)", value=name,
                          placeholder=food_label).props(
        "outlined dense clearable").classes("w-full")
    basis_input = ui.number("Amounts below are per", value=basis, min=1,
                            step=10).props("outlined dense suffix=g").classes(
        "w-44 ph-num")
    refs = {}
    with ui.grid(columns=2).classes("gap-2 w-full").style("margin-top:4px"):
        for n in DISPLAY_NUTRIENTS:
            value = per100.get(n.key, 0) * basis / 100.0
            refs[n.key] = ui.input(f"{n.label} ({n.unit})",
                                   value=f"{value:g}").props(
                "outlined dense inputmode=decimal").classes("ph-num")
    abv_prefill = per100.get("alcohol_g", 0) or 0
    original_abv = (round(abv_prefill / ALCOHOL_DENSITY_G_PER_ML, 2)
                    if abv_prefill else 0.0)
    original_kcal_per100 = per100.get("energy_kcal", 0) or 0
    # The suggestion sits beside the ABV field (not below it) and stays in
    # the layout, just invisible, so it never nudges the Save button etc.
    # up/down as it appears and disappears.
    with ui.row().classes("items-center gap-2 no-wrap").style("margin-top:4px"):
        abv_input = ui.number(
            "Alcohol ABV%",
            value=original_abv or None,
            placeholder="e.g. 5", min=0, step=0.1).props(
            "outlined dense suffix=%").classes("w-32 ph-num")
        kcal_hint = ui.row().classes("items-center gap-1")
        kcal_hint.set_visibility(False)
        with kcal_hint:
            kcal_hint_label = ui.label().classes("ph-muted text-xs")
            ui.button("Update", on_click=lambda: apply_kcal_suggestion()).props(
                "flat dense no-caps size=sm color=primary")

    def suggested_kcal() -> tuple[float, float]:
        """(suggested Calories field value at the current basis, ABV delta%)."""
        delta_abv = float(abv_input.value or 0) - original_abv
        delta_kcal_per100 = delta_abv * ALCOHOL_KCAL_PER_G * ALCOHOL_DENSITY_G_PER_ML
        basis_now = float(basis_input.value or 0) or 100.0
        suggested = (original_kcal_per100 + delta_kcal_per100) * basis_now / 100.0
        return round(suggested, 1), delta_abv

    def refresh_kcal_suggestion() -> None:
        suggested, delta_abv = suggested_kcal()
        if (abs(delta_abv) < 0.05
                or abs(suggested - parse_decimal(refs["energy_kcal"].value)) < 0.5):
            kcal_hint.set_visibility(False)
            return
        kcal_hint_label.set_text(f"{delta_abv:+.1f}% → {suggested:g} kcal")
        kcal_hint.set_visibility(True)

    def apply_kcal_suggestion() -> None:
        suggested, _ = suggested_kcal()
        refs["energy_kcal"].value = f"{suggested:g}"
        kcal_hint.set_visibility(False)

    abv_input.on_value_change(lambda _e: refresh_kcal_suggestion())
    basis_input.on_value_change(lambda _e: refresh_kcal_suggestion())
    return name_input, basis_input, refs, abv_input


def _sync_nutrient_refs(per100: dict, basis_input: object,
                        refs: dict[str, object], abv_input: object) -> None:
    """Authoritative final read of each nutrient field's live value, folded
    back into ``per100`` (per-100g/ml) using whatever basis amount was set —
    plus the ABV% field, converted straight to grams-per-100ml regardless of
    basis (it's a density-like property, not a per-basis amount)."""
    basis = float(basis_input.value or 0) or 100.0
    for key, inp in refs.items():
        per100[key] = parse_decimal(inp.value) / basis * 100.0
    # Sodium has no box of its own here (DISPLAY_NUTRIENTS): it follows salt.
    per100["sodium_mg"] = per100["salt_g"] * SODIUM_MG_PER_SALT_G
    per100["alcohol_g"] = abv_grams(abv_input)


def _add_ingredient_button(db, comps: list[dict], sync, on_added) -> None:
    """Lets a per-instance meal tweak gain ingredients it didn't originally
    have. ``sync`` first captures whatever's typed into the existing rows
    (see ingredient_rows), so rebuilding them afterwards doesn't drop it."""
    def picked(food: dict) -> None:
        sync()
        comps.append({"food_id": food["id"],
                      "grams": float(food["serving_grams"] or 100),
                      "name": food["name"], "group_name": food["group_name"],
                      "image_path": food["image_path"],
                      "serving_grams": food["serving_grams"],
                      "serving_label": food["serving_label"]})
        on_added()

    ui.button("Add ingredient", icon="add",
              on_click=lambda: food_picker_dialog(
                  db, db.foods(only="product"), picked,
                  title="Add an ingredient")).props(
        "flat no-caps dense color=primary").classes("w-full").style(
        "margin-top:4px")


def _sheet_amount(db, state, sheet_state, body, dialog, refresh_all) -> None:
    food = sheet_state["food"]
    is_meal = bool(food["is_meal"])
    # A meal with choices: which kind of each ingredient (last time's first).
    # A portion is then what the picked kinds weigh, so it changes with them.
    choice = ui_.meal_choice(db, food) if is_meal else None
    size = {"serving": (mealchoice.serving(choice["slots"], choice["picks"],
                                           food["recipe_portions"] or 1)
                        if choice else float(food["serving_grams"] or 100))}
    custom = {"on": False, "comps": [], "refs": []}
    nutrients_custom = {"on": False, "per100": {}, "refs": {}, "basis_input": None,
                        "name_input": None, "abv_input": None}

    # ``food`` may come straight from db.foods() (already carries
    # variant_count) or from db.get_food() via _sheet_variant's picker
    # (a plain row, no variant_count) — fall back to counting when absent
    # so "back" reliably returns to the variant step it came from.
    back_mode = "list"
    # a variation found by its own name came straight from the search
    if food["group_id"] and not food.get("variation_hit"):
        variant_count = food.get("variant_count")
        if variant_count is None:
            variant_count = len(db.product_variations(food["group_id"]))
        if variant_count > 1:
            back_mode = "variant"
    with ui.row().classes("items-center gap-2 w-full"):
        ui.button(icon="arrow_back_ios_new",
                  on_click=lambda: (sheet_state.update(mode=back_mode),
                                    body.refresh())).props("flat round dense color=dark")
        ui.label("How much?").classes("ph-display text-2xl")

    portion_line = None
    with ui.row().classes("items-center gap-3 w-full no-wrap").style("margin-top:4px"):
        food_thumb(food, size=80)
        with ui.column().classes("gap-0"):
            ui.label(variation_label(food)).classes("text-xl font-medium")
            if food["serving_label"]:
                portion_line = ui.label().classes("ph-muted text-sm")

    def show_portion_line() -> None:
        if portion_line is None:
            return
        serving = size["serving"]
        portion_line.set_text(f'One portion: {food["serving_label"]} '
                              f'(≈ {fmt(serving, "g")} g)' if is_meal else
                              f'{portion_phrase(food["serving_label"])} '
                              f'≈ {fmt(serving, "g")} g')
    show_portion_line()

    # which kind of each ingredient, for a meal with choices (drawn below)
    picks_area = (ui.column().classes("w-full gap-0").style("margin-top:10px")
                  if choice else None)

    with ui.row().classes("items-end justify-center gap-3 w-full no-wrap").style(
            "margin-top:10px"):
        grams_input = ui.number("Grams", value=sheet_state["grams"], min=0,
                                step=5).props("outlined dense suffix=g").classes(
            "w-28 ph-num")
        portions_input = ui.number("Portions",
                                   value=portions.portions_of(sheet_state["grams"],
                                                              size["serving"]),
                                   min=0, step=0.25).props("outlined dense").classes(
            "w-28 ph-num")

    # What this amount comes to, updated as the amount changes (the food's
    # standard values, or the picked kinds': a customized entry is totalled
    # when it is saved).
    amount_line = ui.label().classes("ph-num text-sm w-full text-center").style(
        "margin-top:6px").mark("amount-line")

    def show_amount_line() -> None:
        g = sheet_state["grams"] / 100.0
        per100 = (mealchoice.per_100g(choice["slots"], choice["picks"]) if choice
                  else food)
        amount_line.set_text(
            f'{fmt((per100["energy_kcal"] or 0) * g, "kcal")} kcal · '
            f'protein {fmt((per100["protein_g"] or 0) * g, "g")} g')
    show_amount_line()

    # Guards against a rounding round-trip: setting portions_input.value
    # below fires ITS on_value_change too, which would otherwise recompute
    # grams from the rounded portions and overwrite what was actually typed
    # (e.g. 250g with a 150g serving becomes "1.67", which converts back to
    # 250.5g, not 250g).
    grams_guard = {"active": False}

    def set_grams(v: float, *, sync_portions: bool = True) -> None:
        if grams_guard["active"]:
            return
        grams_guard["active"] = True
        sheet_state["grams"] = max(0.0, round(v, 1))
        grams_input.value = sheet_state["grams"]
        if sync_portions:
            portions_input.value = portions.portions_of(sheet_state["grams"], size["serving"])
        grams_guard["active"] = False
        show_amount_line()

    def step_portion(by: int) -> None:
        """+ and − count in portions and the grams follow: working the portions
        out again from the rounded grams is what showed 2.01 after 1."""
        if grams_guard["active"]:
            return
        grams_guard["active"] = True
        count, grams = portions.step(sheet_state["grams"], size["serving"], by)
        sheet_state["grams"] = grams
        grams_input.value = grams
        portions_input.value = count
        grams_guard["active"] = False
        show_amount_line()

    # Synced live (on_value_change), not on "blur"/"change": a deferred
    # commit event fires at essentially the same moment as clicking "Add"
    # right after typing an amount, which can race the click and log a
    # stale grams value.
    grams_input.on_value_change(lambda e: set_grams(float(e.value or 0)))
    portions_input.on_value_change(lambda e: set_grams(
        float(e.value or 0) * size["serving"], sync_portions=False))

    def set_amount_enabled(enabled: bool) -> None:
        for inp in (grams_input, portions_input):
            inp.props(remove="disable") if enabled else inp.props(add="disable")

    def picked_kind() -> None:
        """Another kind picked: as many portions as before, of the new kinds."""
        count = portions.portions_of(sheet_state["grams"], size["serving"])
        size["serving"] = mealchoice.serving(choice["slots"], choice["picks"],
                                             food["recipe_portions"] or 1)
        show_portion_line()
        set_grams(portions.grams_of(count, size["serving"]))

    if choice:
        with picks_area:
            meal_picks(choice["slots"], choice["picks"], picked_kind)

    simple_controls = ui.column().classes("w-full gap-2")
    with simple_controls:
        with ui.row().classes("items-center justify-center gap-4 w-full"):
            ui.button(icon="remove", on_click=lambda: step_portion(-1)).props(
                'round outline color=primary size=lg aria-label="One portion less"'
                ).mark("portion-less")
            ui.button(icon="add", on_click=lambda: step_portion(+1)).props(
                'round outline color=primary size=lg aria-label="One portion more"'
                ).mark("portion-more")

        with ui.row().classes("justify-center gap-2 w-full").style(
                "margin-top:6px;flex-wrap:wrap"):
            ui_.amount_buttons(lambda: sheet_state["grams"], lambda: size["serving"],
                               set_grams)

    customize_area = ui.column().classes("w-full gap-1")

    def draw_customize() -> None:
        customize_area.clear()
        if not custom["on"]:
            return
        with customize_area:
            ui.label("Ingredients this time").classes("ph-muted text-xs").style(
                "margin-top:6px")
            custom["refs"] = ingredient_rows(custom["comps"], on_change)
            _add_ingredient_button(db, custom["comps"],
                                   sync=lambda: sync_comps(custom["refs"]),
                                   on_added=lambda: on_change(True))

    def on_change(rebuild: bool) -> None:
        set_grams(sum(c["grams"] for c in custom["comps"]))
        if rebuild:
            draw_customize()

    def toggle_customize() -> None:
        turning_off = custom["on"]
        custom["on"] = not custom["on"]
        simple_controls.set_visibility(not custom["on"])
        amount_line.set_visibility(not custom["on"])
        if picks_area:                                  # the ingredients say it all
            picks_area.set_visibility(not custom["on"])
        set_amount_enabled(not custom["on"])
        if custom["on"]:
            custom["comps"] = (ui_.picked_comps(choice, sheet_state["grams"]) if choice
                               else base_comps_for(db, food["id"], sheet_state["grams"]))
            on_change(False)
        elif turning_off:
            sync_comps(custom["refs"])
            set_grams(sum(c["grams"] for c in custom["comps"]))
        toggle_btn.text = ("Use a plain amount instead" if custom["on"]
                           else "Customize ingredients")
        draw_customize()

    nutrients_area = ui.column().classes("w-full gap-1")

    def draw_nutrients_customize() -> None:
        nutrients_area.clear()
        if not nutrients_custom["on"]:
            return
        with nutrients_area:
            ui.label("Nutrients this time").classes("ph-muted text-xs").style(
                "margin-top:6px")
            (nutrients_custom["name_input"], nutrients_custom["basis_input"],
             nutrients_custom["refs"], nutrients_custom["abv_input"]) = (
                _nutrient_override_rows(nutrients_custom["per100"],
                                        sheet_state["grams"], "",
                                        variation_label(food)))

    def toggle_nutrients_customize() -> None:
        nutrients_custom["on"] = not nutrients_custom["on"]
        if nutrients_custom["on"]:
            nutrients_custom["per100"] = {k: food[k] for k in NUTRIENT_KEYS}
        # Unlike ingredient customization (where the total is derived from
        # summing per-ingredient amounts, so the top-level field is rightly
        # disabled), a nutrient tweak doesn't touch how much you're actually
        # logging — the amount controls stay live so you can still change it.
        amount_line.set_visibility(not nutrients_custom["on"])
        nutrients_toggle_btn.text = (
            "Use standard nutrients instead" if nutrients_custom["on"]
            else "Customize nutrients")
        draw_nutrients_customize()

    if is_meal:
        toggle_btn = ui.button("Customize ingredients", on_click=toggle_customize).props(
            "flat no-caps dense color=primary").classes("w-full").style(
            "margin-top:6px")
    else:
        nutrients_toggle_btn = ui.button(
            "Customize nutrients", on_click=toggle_nutrients_customize).props(
            "flat no-caps dense color=primary").classes("w-full").style(
            "margin-top:6px")
    draw_customize()
    draw_nutrients_customize()

    planned_add = bool(sheet_state["planned"])

    def add():
        entry_name = ""
        if custom["on"]:
            sync_comps(custom["refs"])
            comps = [c for c in custom["comps"] if c["grams"] > 0]
            if not comps:
                ui.notify("Add at least one ingredient", type="warning")
                return
            if problem := _amount_problem(sum(c["grams"] for c in comps)):
                ui.notify(problem, type="warning")
                return
            db.add_entry_with_components(state["day"], food["id"], comps,
                                         planned=planned_add)
        elif problem := _amount_problem(sheet_state["grams"]):
            ui.notify(problem, type="warning")
            return
        elif nutrients_custom["on"]:
            _sync_nutrient_refs(nutrients_custom["per100"],
                               nutrients_custom["basis_input"],
                               nutrients_custom["refs"],
                               nutrients_custom["abv_input"])
            entry_name = (nutrients_custom["name_input"].value or "").strip()
            db.add_entry_with_nutrients(state["day"], food["id"], sheet_state["grams"],
                                        nutrients_custom["per100"], entry_name,
                                        planned=planned_add)
        elif choice and not mealchoice.is_recipe(choice["slots"], choice["picks"]):
            db.add_entry_with_components(
                state["day"], food["id"],
                mealchoice.components(choice["slots"], choice["picks"],
                                      sheet_state["grams"]),
                planned=planned_add)
        else:
            db.add_entry(state["day"], food["id"], sheet_state["grams"],
                        planned=planned_add)
        kinds = (f' ({ui_.picked_names(choice)})' if choice and not custom["on"]
                 else "")
        ui.notify(f'Added {entry_name or variation_label(food)}{kinds}'
                 + (" as planned" if planned_add else ""), type="positive")
        dialog.close()
        refresh_all()
    is_today = state["day"] == today_iso()
    add_label = ("Add as planned" if planned_add else
                "Add to today" if is_today else "Add")
    theme.big_button(add_label, "check", add,
                     bg=theme.PRIMARY, fg=theme.ON_PRIMARY, icon_color=theme.ON_PRIMARY).mark(
        "confirm-add")


# --- detail dialog (tap an eaten item) ----------------------------------------
def _change_photo(db, food: dict, on_saved) -> None:
    """A small dialog to give a food logged just once another photo (or
    none): the same picker as the food form, and only the photo is saved."""
    current = {"image_path": food.get("image_path") or "", "name": food["name"]}
    with ui.dialog() as dialog, ui.element("div").classes("ph-card").style(
            "width:90vw;max-width:400px;padding:20px"):
        with ui.row().classes("items-center justify-between w-full no-wrap"):
            ui.label("Photo").classes("ph-display text-xl")
            ui.button(icon="close", on_click=dialog.close).props(
                "flat round dense color=dark")
        _photo_picker(current)

        def save() -> None:
            db.set_food_photo(food["id"], current.get("image_path") or "")
            ui.notify("Photo saved", type="positive")
            dialog.close()
            on_saved()

        with ui.row().classes("w-full justify-end gap-2").style("margin-top:12px"):
            ui.button("Cancel", on_click=dialog.close).props("flat no-caps color=grey-7")
            ui.button("Save", icon="check", on_click=save).props(
                "unelevated no-caps color=primary").mark("photo-save")
    dialog.open()


def _open_detail(db, row, refresh_all, day: str) -> None:
    is_meal = bool(row.get("is_meal"))
    food = db.get_food(row["food_id"]) or row
    serving = float(food["serving_grams"] or 100)
    state = {"grams": float(row["grams"]), "customize": bool(row.get("customized")),
             "comps": [], "refs": [],
             "nutrients_customize": bool(row.get("nutrients_customized")),
             "nutrients_per100": {}, "nutrients_refs": {}, "nutrients_basis_input": None,
             "nutrients_name": "", "nutrients_name_input": None,
             "nutrients_abv_input": None}
    if state["customize"]:
        state["comps"] = [dict(c) for c in db.entry_components(row["entry_id"])]
    if state["nutrients_customize"]:
        existing = db.entry_nutrients(row["entry_id"])
        state["nutrients_per100"] = existing or {k: food[k] for k in NUTRIENT_KEYS}
        state["nutrients_name"] = (existing.get("name") if existing else "") or ""

    with ui.dialog().props("persistent") as dialog, ui.element("div").classes(
            "ph-card").style(
            "width:92vw;max-width:440px;max-height:88vh;overflow-y:auto;padding:20px"):
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            if food.get("is_custom") and food.get("image_path"):
                # Logged just once, so there is no food page to crop its photo
                # on: tap it here instead, as you would there.
                def crop() -> None:
                    open_crop_dialog(db, food, lambda: (dialog.close(), refresh_all()))
                with ui.element("div").style(
                        "position:relative;flex:0 0 auto;cursor:pointer").props(
                        'role="button" tabindex="0" aria-label="Crop photo"').on(
                        "click", crop).on("keydown.enter", crop).mark("entry-crop"):
                    food_thumb(row, size=80)
                    with ui.element("div").style(
                            "position:absolute;right:4px;bottom:4px;width:24px;"
                            "height:24px;border-radius:50%;background:rgba(0,0,0,.55);"
                            "color:white;display:flex;align-items:center;"
                            "justify-content:center"):
                        ui.icon("crop").classes("text-sm")
            else:
                food_thumb(row, size=80)
            with ui.column().classes("gap-0 grow"):
                ui.label(variation_label(row)).classes("ph-display text-2xl")
                ui.label(macro_line(row)).classes("ph-muted text-xs ph-num")
                if food.get("is_custom"):
                    # Logged just once: no page in the library to change it on.
                    ui.button("Change photo", icon="photo_camera",
                              on_click=lambda: _change_photo(
                                  db, food, lambda: (dialog.close(), refresh_all()))
                              ).props("flat no-caps dense color=primary").style(
                        "align-self:flex-start;margin:2px 0 0 -6px").mark(
                        "entry-photo")
                elif row["image_path"] != row["food_photo"]:
                    # his own photo of this one entry (sent in the chat)
                    ui.button("Usual photo", icon="undo", on_click=lambda: (
                        db.set_entry_photo(row["entry_id"], ""),
                        dialog.close(), refresh_all())).props(
                        "flat no-caps dense color=primary").style(
                        "align-self:flex-start;margin:2px 0 0 -6px").mark(
                        "entry-usual-photo")
            ui.button(icon="close", on_click=dialog.close).props(
                "flat round dense color=dark")

        body = ui.column().classes("w-full gap-1")

        def draw_simple() -> None:
            body.clear()
            with body:
                with ui.row().classes(
                        "items-end justify-center gap-3 w-full no-wrap").style(
                        "margin-top:12px"):
                    grams_input = ui.number("Grams", value=state["grams"], min=0,
                                            step=5).props(
                        "outlined dense suffix=g").classes("w-28 ph-num")
                    portions_input = ui.number(
                        "Portions", value=portions.portions_of(state["grams"], serving),
                        min=0, step=0.25).props("outlined dense").classes(
                        "w-28 ph-num")

                grid_holder = ui.grid(columns=2).classes(
                    "w-full gap-x-6 gap-y-1").style("margin-top:8px")

                def redraw() -> None:
                    grid_holder.clear()
                    with grid_holder:
                        for n in DISPLAY_NUTRIENTS:
                            val = food[n.key] * state["grams"] / 100.0
                            # no-wrap: the value stays on the label's line
                            # ("Saturated fat" used to push it to the next row)
                            with ui.row().classes(
                                    "items-baseline justify-between w-full "
                                    "no-wrap gap-2"):
                                ui.label(n.label).classes("text-sm ph-muted")
                                ui.label(f'{fmt(val, n.unit)} {n.unit}').classes(
                                    "ph-num text-sm").style("white-space:nowrap")
                redraw()

                # Guards against a rounding round-trip overwriting a typed
                # grams value — see the matching comment in draw_simple's
                # sibling flow above (_sheet_amount) for the full reasoning.
                grams_guard = {"active": False}

                def set_grams(v: float, *, sync_portions: bool = True) -> None:
                    if grams_guard["active"]:
                        return
                    grams_guard["active"] = True
                    state["grams"] = max(0.0, round(v, 1))
                    grams_input.value = state["grams"]
                    if sync_portions:
                        portions_input.value = portions.portions_of(state["grams"], serving)
                    grams_guard["active"] = False
                    redraw()

                # Synced live (on_value_change), not on "blur"/"change" — see
                # portion_inputs() in ui.py for why.
                grams_input.on_value_change(lambda e: set_grams(float(e.value or 0)))
                portions_input.on_value_change(lambda e: set_grams(
                    float(e.value or 0) * serving, sync_portions=False))

                with ui.row().classes(
                        "items-center justify-center gap-4 w-full").style(
                        "margin-top:8px"):
                    ui.button(icon="remove", on_click=lambda: set_grams(
                        state["grams"] - serving)).props("round outline color=primary size=lg")
                    ui.button(icon="add", on_click=lambda: set_grams(
                        state["grams"] + serving)).props("round outline color=primary size=lg")

                with ui.row().classes("justify-center gap-2 w-full").style(
                        "margin-top:6px;flex-wrap:wrap"):
                    ui_.amount_buttons(lambda: state["grams"], lambda: serving,
                                       set_grams)

                if is_meal:
                    ui.button("Customize ingredients", on_click=to_customize).props(
                        "flat no-caps dense color=primary").classes("w-full").style(
                        "margin-top:6px")
                else:
                    ui.button("Customize nutrients",
                             on_click=to_nutrients_customize).props(
                        "flat no-caps dense color=primary").classes("w-full").style(
                        "margin-top:6px")

        def draw_customize() -> None:
            body.clear()
            with body:
                ui.label("Ingredients this time").classes("ph-muted text-xs").style(
                    "margin-top:6px")
                state["refs"] = ingredient_rows(state["comps"], on_change)
                _add_ingredient_button(db, state["comps"],
                                       sync=lambda: sync_comps(state["refs"]),
                                       on_added=draw_customize)
                ui.button("Use a plain amount instead", on_click=to_simple).props(
                    "flat no-caps dense color=primary").classes("w-full").style(
                    "margin-top:6px")

        def draw_nutrients_customize() -> None:
            body.clear()
            with body:
                # A nutrient tweak doesn't touch how much you're actually
                # logging — unlike ingredient customization (whose total is
                # derived from summing per-ingredient amounts below), so the
                # amount stays directly editable here too, same as the plain
                # view.
                with ui.row().classes(
                        "items-end justify-center gap-3 w-full no-wrap").style(
                        "margin-top:4px"):
                    grams_input = ui.number("Grams", value=state["grams"], min=0,
                                            step=5).props(
                        "outlined dense suffix=g").classes("w-28 ph-num")
                    portions_input = ui.number(
                        "Portions", value=portions.portions_of(state["grams"], serving),
                        min=0, step=0.25).props("outlined dense").classes(
                        "w-28 ph-num")

                guard = {"active": False}

                def set_grams(v: float, *, sync_portions: bool = True) -> None:
                    if guard["active"]:
                        return
                    guard["active"] = True
                    state["grams"] = max(0.0, round(v, 1))
                    grams_input.value = state["grams"]
                    if sync_portions:
                        portions_input.value = portions.portions_of(state["grams"], serving)
                    guard["active"] = False

                grams_input.on_value_change(lambda e: set_grams(float(e.value or 0)))
                portions_input.on_value_change(lambda e: set_grams(
                    float(e.value or 0) * serving, sync_portions=False))

                with ui.row().classes(
                        "items-center justify-center gap-4 w-full").style(
                        "margin-top:8px"):
                    ui.button(icon="remove", on_click=lambda: set_grams(
                        state["grams"] - serving)).props(
                        "round outline color=primary size=lg")
                    ui.button(icon="add", on_click=lambda: set_grams(
                        state["grams"] + serving)).props(
                        "round outline color=primary size=lg")

                ui.label("Nutrients this time").classes("ph-muted text-xs").style(
                    "margin-top:10px")
                (state["nutrients_name_input"], state["nutrients_basis_input"],
                 state["nutrients_refs"], state["nutrients_abv_input"]) = (
                    _nutrient_override_rows(state["nutrients_per100"], state["grams"],
                                            state["nutrients_name"],
                                            variation_label(food)))
                ui.button("Use standard nutrients instead",
                         on_click=to_nutrients_simple).props(
                    "flat no-caps dense color=primary").classes("w-full").style(
                    "margin-top:6px")

        def on_change(rebuild: bool) -> None:
            # an amount follows what is typed (``comps`` is already up to
            # date): redrawing then would take the field away mid-typing
            if rebuild:
                draw_customize()

        def to_customize() -> None:
            state["customize"] = True
            if not state["comps"]:
                state["comps"] = base_comps_for(db, row["food_id"], state["grams"])
            draw_customize()

        def to_simple() -> None:
            sync_comps(state["refs"])
            state["customize"] = False
            state["grams"] = sum(c["grams"] for c in state["comps"]) or state["grams"]
            draw_simple()

        def to_nutrients_customize() -> None:
            state["nutrients_customize"] = True
            if not state["nutrients_per100"]:
                state["nutrients_per100"] = {k: food[k] for k in NUTRIENT_KEYS}
            draw_nutrients_customize()

        def to_nutrients_simple() -> None:
            state["nutrients_customize"] = False
            draw_simple()

        if state["customize"]:
            draw_customize()
        elif state["nutrients_customize"]:
            draw_nutrients_customize()
        else:
            draw_simple()

        def save() -> None:
            eaten_at = None
            if time_input is not None:
                try:
                    eaten_at = clean_time(time_input.value)
                    if eaten_at and eaten_at != time_input.value:   # "21:3"
                        raise ValueError(time_input.value)
                except ValueError:
                    ui.notify("That is not a time of day (like 09:30)",
                              type="warning")
                    return
            if state["customize"]:
                sync_comps(state["refs"])
                comps = [c for c in state["comps"] if c["grams"] > 0]
                if not comps:
                    ui.notify("Add at least one ingredient, or remove this entry "
                              "instead", type="warning")
                    return
                if problem := _amount_problem(sum(c["grams"] for c in comps)):
                    ui.notify(problem, type="warning")
                    return
                db.update_entry_components(row["entry_id"], comps)
            elif problem := _amount_problem(state["grams"]):
                ui.notify(problem + ", or remove this entry", type="warning")
                return
            elif state["nutrients_customize"]:
                _sync_nutrient_refs(state["nutrients_per100"],
                                   state["nutrients_basis_input"],
                                   state["nutrients_refs"],
                                   state["nutrients_abv_input"])
                entry_name = (state["nutrients_name_input"].value or "").strip()
                db.clear_entry_components(row["entry_id"])
                db.update_entry_grams(row["entry_id"], state["grams"])
                db.set_entry_nutrients(row["entry_id"], state["nutrients_per100"],
                                       entry_name)
            else:
                db.clear_entry_components(row["entry_id"])
                db.clear_entry_nutrients(row["entry_id"])
                db.update_entry_grams(row["entry_id"], state["grams"])
            if time_input is not None:
                db.set_entry_time(row["entry_id"], eaten_at)
            dialog.close()
            refresh_all()

        def move_or_copy(mode: str) -> None:
            def on_pick(d: str) -> None:
                if mode == "move":
                    db.move_entry_to_day(row["entry_id"], d)
                else:
                    db.copy_entry_to_day(row["entry_id"], d)
                dialog.close()
                refresh_all()
                when = "today" if d == today_iso() else f'{date.fromisoformat(d):%b %d}'
                ui_.notify_day(f'{"Moved" if mode == "move" else "Copied"} to {when}', d)
            open_day_picker(db, day, on_pick=on_pick)

        # When it was eaten: filled in by itself for what you log today,
        # empty for anything added afterwards. Not for planned entries.
        time_input = None
        if not row.get("planned"):
            ui.element("div").style("height:12px")
            time_input = ui_.time_input(
                "Eaten at", row.get("eaten_at"),
                hint="for the when-you-eat chart on Patterns").mark("entry-time")

        with ui.row().classes("justify-between w-full no-wrap gap-2").style(
                "margin-top:14px"):
            with ui.row().classes("gap-1 no-wrap"):
                ui.button("Remove", icon="delete",
                          on_click=lambda: (dialog.close(), _remove_entry(
                              db, row, refresh_all))).props(
                    "flat no-caps color=negative")
                if chat.available():
                    async def with_chat() -> None:
                        from . import ask
                        dialog.close()
                        await ask.open_with(ask.change_text(row, day))
                    ui.button(icon="forum", on_click=with_chat).props(
                        'flat no-caps dense color=dark aria-label="Change with the '
                        'chat"').tooltip("Change with the chat: say what it really "
                                         "was").mark("entry-with-chat")
                ui.button(icon="drive_file_move",
                         on_click=lambda: move_or_copy("move")).props(
                    "flat no-caps dense color=dark").tooltip("Move to another day")
                ui.button(icon="content_copy",
                         on_click=lambda: move_or_copy("copy")).props(
                    "flat no-caps dense color=dark").tooltip("Copy to another day")
            ui.button("Save", icon="check", on_click=save).props(
                "unelevated no-caps color=primary").mark("entry-save")
    dialog.open()
