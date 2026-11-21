"""Ask: a chat with the assistant about your own data. The conversation loop
is ``chat.py``; this page only shows it. The conversation lives in the page:
a reload starts a new one, and nothing of it is stored."""
from __future__ import annotations

from nicegui import ui

from nutrition.core import theme

from .. import chat
from ..db import NutritionDB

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


def render(db: NutritionDB) -> None:
    history: list[dict] = []
    state = {"busy": False}
    with theme.page_shell("Ask", subtitle="Questions about your own data",
                          active="ask"):
        with ui.column().classes("w-full gap-3").style(
                "max-width:760px;margin:0 auto"):
            if not chat.available():
                with theme.card(pad=18, cls="w-full"):
                    ui.label("No API key yet").classes("ph-display text-xl")
                    ui.label("The assistant needs ANTHROPIC_API_KEY. On your PC: "
                             "a Windows environment variable, then restart the "
                             "app. Online: the nutrition-anthropic-key secret."
                             ).classes("ph-muted text-sm")
            thread = ui.column().classes("w-full gap-3")
            starters = ui.row().classes("w-full gap-2").style("flex-wrap:wrap")

            def bubble_question(text: str) -> None:
                with thread:
                    with ui.row().classes("w-full justify-end"):
                        ui.label(text).classes("text-sm").style(
                            f"background:{theme.PRIMARY_SOFT};color:{theme.INK};"
                            "border-radius:18px 18px 4px 18px;padding:10px 14px;"
                            "max-width:88%;white-space:pre-wrap")

            def bubble_answer(reply: chat.Reply) -> None:
                with thread:
                    with theme.card(pad=16, cls="w-full"):
                        if reply.error:
                            ui.label(reply.text).classes("text-sm").style(
                                f"color:{theme.WARN}")
                        else:
                            ui.markdown(reply.text).classes("text-sm ph-answer")
                        if reply.lookups or reply.cost:
                            looked = " · ".join(_lookup_text(n, a)
                                                for n, a in reply.lookups)
                            parts = ([f"Looked up: {looked}"] if looked else []) + (
                                [_money(reply.cost)] if reply.cost else [])
                            ui.label(" — ".join(parts)).classes(
                                "ph-muted").style("font-size:11px;margin-top:8px")

            async def send(text: str | None = None) -> None:
                question = (text if text is not None else box.value or "").strip()
                if not question or state["busy"]:
                    return
                state["busy"] = True
                box.value = ""
                starters.set_visibility(False)
                send_button.disable()
                bubble_question(question)
                with thread:
                    waiting = ui.row().classes("items-center gap-2")
                    with waiting:
                        ui.spinner(size="sm", color="primary")
                        ui.label("Looking it up…").classes("ph-muted text-sm")
                try:
                    reply = await chat.ask(db, history, question)
                finally:
                    state["busy"] = False
                    waiting.delete()
                    send_button.enable()
                if not reply.error:
                    history.append({"role": "user", "content": question})
                    history.append({"role": "assistant", "content": reply.text})
                bubble_answer(reply)
                spent.refresh()
                ui.run_javascript(
                    "window.scrollTo({top: document.body.scrollHeight, "
                    "behavior: 'smooth'})")

            with starters:
                for suggestion in SUGGESTIONS:
                    ui.button(suggestion,
                              on_click=lambda s=suggestion: send(s)).props(
                        "outline no-caps dense color=primary").style(
                        "border-radius:999px;padding:4px 12px;text-align:left")

            with ui.row().classes("w-full items-end gap-2 no-wrap").style(
                    "margin-top:6px"):
                box = ui.textarea(placeholder="Ask about your food log…").props(
                    'outlined autogrow rows=1 aria-label="Your question"').classes(
                    "grow").mark("ask-box")
                box.on("keydown.enter.exact.prevent", lambda: send())
                send_button = ui.button(icon="send", on_click=lambda: send(),
                                        color=None).props(
                    'unelevated round aria-label="Send"').style(
                    f"background:{theme.PRIMARY};color:white;width:48px;"
                    "height:48px;flex:0 0 auto").mark("ask-send")

            @ui.refreshable
            def spent() -> None:
                now = chat.usage(db)
                ui.label(
                    f"Answers come from Claude ({chat.model(db)}, change it in Settings), which can only "
                    f"read your data. This month: {now['questions']} "
                    f"question{'s' if now['questions'] != 1 else ''}, about "
                    f"{_money(now['cost'])} of ${chat.budget():.0f}. Enter sends, "
                    "Shift+Enter starts a new line. The conversation is not saved."
                    ).classes("ph-muted").style("font-size:11px")
            spent()
