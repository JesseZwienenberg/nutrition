"""Ask: the assistant, as a panel that opens on top of whatever page you are
on. A round button (bottom left on a phone, bottom right on a wide screen) is
on every page; the panel can be put away and brought back, and the
conversation stays while you move between pages in the same tab.

The conversation loop is ``chat.py``; this only shows it. ``install`` is
called for every page by the page wrapper in ``main.py``.

The conversation is kept in the server's memory for this browser tab
(``app.storage.tab``): closing the tab, or a restart of the app, ends it.
Nothing of it is written to the database.
"""
from __future__ import annotations

from nicegui import app, ui

from nutrition.core import theme

from .. import chat, chat_actions
from ..db import NutritionDB, today_iso
from ..ui import fmt
from .library import _food_form

SUGGESTIONS = [
    "Why was last Friday graded so low?",
    "What gave me the most saturated fat in the last 30 days?",
    "How did last week compare with the week before?",
    "On which weekdays do I eat the most sugar?",
]


def _lookup_text(name: str, arguments: dict) -> str:
    inside = ", ".join(str(v) for v in arguments.values())
    return f"{name.replace('_', ' ')}" + (f" ({inside})" if inside else "")


def _money(dollars: float) -> str:
    return f"${dollars:.2f}" if dollars >= 0.005 or dollars == 0 else "under $0.01"


def _store() -> dict:
    """This tab's conversation: ``{"open": bool, "busy": bool, "messages":
    [{"role", "text", "lookups", "cost", "error"}]}``."""
    return app.storage.tab.setdefault("ask", {"open": False, "busy": False,
                                              "messages": []})


def _history(messages: list[dict]) -> list[dict]:
    """What is sent along as the earlier conversation: questions and real
    answers, in pairs (a question whose answer failed is left out)."""
    out: list[dict] = []
    for m in messages:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["text"]})
        elif m.get("error"):
            if out and out[-1]["role"] == "user":
                out.pop()
        else:
            out.append({"role": "assistant", "content": m["text"]})
    if out and out[-1]["role"] == "user":       # still waiting for its answer
        out.pop()
    return out


def install(db: NutritionDB) -> None:
    client = ui.context.client

    launcher = ui.button(icon="forum", color=None).props(
        'round unelevated aria-label="Ask the assistant"').classes(
        "ph-chat-fab").mark("ask-open")
    panel = ui.element("div").classes("ph-chat").props(
        'role="dialog" aria-label="Assistant"')
    panel.set_visibility(False)

    with panel:
        with ui.row().classes("items-center w-full no-wrap").style(
                f"padding:10px 10px 8px 16px;border-bottom:1px solid {theme.LINE};"
                "gap:6px;flex:0 0 auto"):
            ui.icon("forum").style(f"color:{theme.PRIMARY};font-size:20px")
            ui.label("Ask").classes("ph-display text-xl grow")
            new_button = ui.button(icon="restart_alt").props(
                'flat round dense color=grey-7 aria-label="Start a new conversation"'
                ).mark("ask-new")
            new_button.tooltip("New conversation")
            ui.button(icon="expand_more", on_click=lambda: put_away()).props(
                'flat round dense color=grey-7 aria-label="Put the assistant away"'
                ).mark("ask-close")
        scroller = ui.element("div").classes("ph-chat-thread")
        with scroller:
            thread = ui.column().classes("w-full gap-3")
        with ui.column().classes("w-full gap-1").style(
                f"padding:8px 12px calc(10px + env(safe-area-inset-bottom));"
                f"border-top:1px solid {theme.LINE};flex:0 0 auto"):
            with ui.row().classes("w-full items-end gap-2 no-wrap"):
                box = ui.textarea(placeholder="Ask about your food log…").props(
                    'outlined dense autogrow rows=1 aria-label="Your question"'
                    ).classes("grow").style("max-height:120px;overflow-y:auto").mark(
                    "ask-box")
                send_button = ui.button(icon="send", color=None).props(
                    'unelevated round aria-label="Send"').style(
                    f"background:{theme.PRIMARY};color:white;width:42px;"
                    "height:42px;flex:0 0 auto").mark("ask-send")
            footer = ui.label("").classes("ph-muted").style("font-size:10.5px")

    def to_bottom() -> None:
        ui.run_javascript(
            # after the new content is on the page (twice: Markdown arrives late)
            f"for (const ms of [40, 350]) setTimeout(() => {{ const e = "
            f"getHtmlElement({scroller.id}); if (e) e.scrollTop = e.scrollHeight; }}, ms);")

    def draw() -> None:
        """The whole thread, from the stored conversation. Runs in the panel's
        own context: the button that asked for a redraw (a suggestion, Cancel)
        is itself deleted by it."""
        with panel:
            _draw()

    def _draw() -> None:
        state = _store()
        thread.clear()
        with thread:
            if not chat.available():
                ui.label("No API key yet. The assistant needs ANTHROPIC_API_KEY: "
                         "on your PC a Windows environment variable (then "
                         "restart the app), online the nutrition-anthropic-key "
                         "secret.").classes("ph-muted text-sm").mark("ask-no-key")
            if not state["messages"]:
                ui.label("Ask anything about what you logged, or tell it what "
                         "you ate. It reads your data; anything it wants to add "
                         "you confirm first.").classes("ph-muted text-sm")
                for suggestion in SUGGESTIONS:
                    ui.button(suggestion,
                              on_click=lambda s=suggestion: send(s)).props(
                        "outline no-caps dense color=primary").style(
                        "border-radius:999px;padding:4px 12px;text-align:left")
            for m in state["messages"]:
                if m["role"] == "user":
                    with ui.row().classes("w-full justify-end"):
                        ui.label(m["text"]).classes("text-sm").style(
                            f"background:{theme.PRIMARY_SOFT};color:{theme.INK};"
                            "border-radius:18px 18px 4px 18px;padding:9px 13px;"
                            "max-width:88%;white-space:pre-wrap")
                    continue
                with ui.column().classes("w-full gap-0"):
                    if m.get("error"):
                        ui.label(m["text"]).classes("text-sm").style(
                            f"color:{theme.WARN}")
                    else:
                        ui.markdown(m["text"]).classes("text-sm ph-answer")
                    if m.get("proposal"):
                        proposal_card(m)
                    if m.get("new_food"):
                        food_card(m)
                    looked = " · ".join(_lookup_text(n, a) for n, a in m["lookups"])
                    parts = ([f"Looked up: {looked}"] if looked else []) + (
                        [_money(m["cost"])] if m["cost"] else [])
                    if parts:
                        ui.label(" — ".join(parts)).classes("ph-muted").style(
                            "font-size:10.5px;margin-top:6px")
            if state["busy"]:
                with ui.row().classes("items-center gap-2"):
                    ui.spinner(size="sm", color="primary")
                    ui.label("Looking it up…").classes("ph-muted text-sm")
        now = chat.usage(db)
        footer.set_text(
            f"Claude ({chat.model(db)}; change in Settings) · this month "
            f"{now['questions']} question{'s' if now['questions'] != 1 else ''}, "
            + (f"{now['cards']} card{'s' if now['cards'] != 1 else ''}, "
               if now["cards"] else "")
            + (f"{now['labels']} label{'s' if now['labels'] != 1 else ''}, "
               if now["labels"] else "")
            + f"{_money(now['cost'])} of ${chat.budget():.0f}")
        send_button.set_enabled(not state["busy"])
        to_bottom()

    def proposal_card(message: dict) -> None:
        """Foods the assistant suggests logging. Nothing is saved until Add."""
        proposal = message["proposal"]
        state = message.get("proposal_state", "open")      # open | added | cancelled
        day = proposal["day"]
        when = "today" if day == today_iso() else day
        with ui.element("div").classes("w-full").style(
                f"border:1px solid {theme.LINE};border-radius:16px;"
                f"padding:10px 12px;margin-top:8px;background:{theme.PAPER}"):
            ui.label(("Plan for " if proposal["planned"] else "Add to ") + when
                     ).classes("text-sm").style("font-weight:600")
            for item in proposal["items"]:
                with ui.row().classes("items-baseline w-full no-wrap gap-2"):
                    ui.label(item["name"]).classes("text-sm grow").style(
                        "min-width:0;overflow-wrap:anywhere")
                    ui.label(f'{fmt(item["grams"], "g")} g · '
                             f'{item["energy_kcal"]} kcal').classes(
                        "ph-num text-xs ph-muted").style("white-space:nowrap")
            ui.label(f'{proposal["energy_kcal"]} kcal together').classes(
                "ph-num text-xs").style("margin-top:2px")

            def add() -> None:
                if message.get("proposal_state", "open") != "open":
                    return
                chat_actions.apply(db, proposal)
                message["proposal_state"] = "added"
                ui.notify("Added", type="positive")
                # show it: the day's page, with this panel open on top again
                ui.navigate.to(f"/today/{day}")

            def cancel() -> None:
                message["proposal_state"] = "cancelled"
                draw()

            if state == "open":
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:6px"):
                    ui.button("Cancel", on_click=cancel).props(
                        "flat no-caps dense color=grey-7").mark("ask-cancel")
                    ui.button("Add", icon="check", on_click=add, color=None).props(
                        "unelevated no-caps dense").style(
                        f"background:{theme.PRIMARY};color:white;border-radius:12px;"
                        "padding:2px 14px").mark("ask-add")
            else:
                ui.label("Added to your log." if state == "added"
                         else "Cancelled, nothing was added.").classes(
                    "text-xs").style(
                    f"color:{theme.GOOD if state == 'added' else theme.MUTED};"
                    "margin-top:4px")

    def food_card(message: dict) -> None:
        """A new food the assistant filled in. Nothing is saved until you
        save it in the food form, where every value can be checked first."""
        food = message["new_food"]
        state = message.get("new_food_state", "open")      # open | saved | cancelled
        estimate = bool(food["is_estimate"])
        with ui.element("div").classes("w-full").style(
                f"border:1px solid {theme.LINE};border-radius:16px;"
                f"padding:10px 12px;margin-top:8px;background:{theme.PAPER}"):
            ui.label("New food: an estimate" if estimate else "New food").classes(
                "text-sm").style("font-weight:600")
            ui.label(food["name"] + (f' · {food["brand"]}' if food["brand"] else "")
                     ).classes("text-sm").style("overflow-wrap:anywhere")
            ui.label(f'Per 100 g: {fmt(food["energy_kcal"], "kcal")} kcal · '
                     f'protein {fmt(food["protein_g"], "g")} g · '
                     f'carbs {fmt(food["carbs_g"], "g")} g · '
                     f'fat {fmt(food["fat_g"], "g")} g').classes(
                "ph-num text-xs ph-muted")
            ui.label(f'sugar {fmt(food["sugar_g"], "g")} g · '
                     f'saturated fat {fmt(food["saturated_g"], "g")} g · '
                     f'fiber {fmt(food["fiber_g"], "g")} g · '
                     f'salt {fmt(food["salt_g"], "g")} g').classes(
                "ph-num text-xs ph-muted")
            if estimate:
                ui.label("Claude's estimate, not from a label. It is saved as an "
                         "estimate, so it stays out of the leaderboards and "
                         "Plan a day.").classes(
                    "text-xs").style(f"color:{theme.NOTE}")

            def saved(food_id: int) -> None:
                message["new_food_state"] = "saved"
                message["new_food_id"] = food_id
                draw()

            def check() -> None:
                if message.get("new_food_state", "open") != "open":
                    return
                prefill = {**food, "source": "manual", "image_path": ""}
                with panel, ui.dialog().props("persistent") as form:
                    _food_form(db, form, None, prefill, lambda: None,
                               "Check the new food",
                               kind="estimate" if estimate else "product",
                               on_id=saved)
                form.open()

            def cancel() -> None:
                message["new_food_state"] = "cancelled"
                draw()

            if state == "open":
                with ui.row().classes("w-full justify-end gap-2").style(
                        "margin-top:6px"):
                    ui.button("Cancel", on_click=cancel).props(
                        "flat no-caps dense color=grey-7").mark("ask-food-cancel")
                    ui.button("Check and save", icon="edit_note", on_click=check,
                              color=None).props("unelevated no-caps dense").style(
                        f"background:{theme.PRIMARY};color:white;border-radius:12px;"
                        "padding:2px 14px").mark("ask-food-check")
            elif state == "saved":
                with ui.row().classes("w-full items-center gap-2 no-wrap").style(
                        "margin-top:4px"):
                    ui.label("Saved in your library.").classes("text-xs grow").style(
                        f"color:{theme.GOOD}")
                    ui.button("Open", on_click=lambda: ui.navigate.to(
                        f'/food/{message["new_food_id"]}')).props(
                        "flat no-caps dense color=primary").mark("ask-food-open")
            else:
                ui.label("Cancelled, nothing was saved.").classes("text-xs").style(
                    f"color:{theme.MUTED};margin-top:4px")

    def show() -> None:
        _store()["open"] = True
        panel.set_visibility(True)
        launcher.set_visibility(False)
        draw()

    def put_away() -> None:
        _store()["open"] = False
        panel.set_visibility(False)
        launcher.set_visibility(True)

    def start_over() -> None:
        state = _store()
        if state["busy"]:
            return
        state["messages"] = []
        draw()

    async def send(text: str | None = None) -> None:
        state = _store()
        question = (text if text is not None else box.value or "").strip()
        if not question or state["busy"]:
            return
        box.value = ""
        earlier = _history(state["messages"])
        state["messages"].append({"role": "user", "text": question})
        state["busy"] = True
        draw()
        try:
            reply = await chat.ask(db, earlier, question)
        except Exception as problem:            # chat.ask should not raise; be sure
            reply = chat.Reply(f"Something went wrong: {problem}", error=True)
        # Into the stored conversation first: if you moved to another page
        # while waiting, the answer is there when you open the panel again.
        state["messages"].append({
            "role": "assistant", "text": reply.text, "error": reply.error,
            "lookups": [[n, a] for n, a in reply.lookups], "cost": reply.cost,
            "proposal": reply.proposal, "new_food": reply.new_food})
        state["busy"] = False
        if not client.has_socket_connection or panel.is_deleted:
            return
        with panel:
            draw()

    launcher.on_click(show)
    new_button.on_click(start_over)
    send_button.on_click(lambda: send())
    box.on("keydown.enter.exact.prevent", lambda: send())

    async def restore() -> None:
        """After moving to another page: open again if it was open."""
        try:
            await client.connected(timeout=30)
        except TimeoutError:
            return
        if _store()["open"]:
            with panel:
                show()

    ui.timer(0, restore, once=True)
