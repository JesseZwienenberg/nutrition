"""Month in review: once a month has ended, the Best model's look at it
against the month before, from the app's own sums (monthly.py; the card kind
"month" in cards.py). The latest month is written the first time the page is
opened after it ended; an earlier month only at a tap, because each costs
money."""
from __future__ import annotations

from nicegui import ui

from nutrition.core import theme

from .. import cards, chat, clock, monthly
from ..db import NutritionDB
from ..ui import ai_card

EARLIER_SHOWN = 12        # months listed under the latest
FOOTNOTE = ("Written once by Claude from the app's own sums. A difference is "
            "called real only when its 95% interval says so; days are not "
            "independent, so that is a guide and not proof.")


def _price() -> str:
    return f"${chat.cost(cards.MONTH_MODEL, 30_000, 8_000):.2f}"


def _unchecked(row: dict, _hide) -> None:
    """Under a review: the numbers in it that are none of the app's facts."""
    numbers = cards.data(row).get("unchecked") or []
    if numbers:
        ui.label("Not among the app's numbers, so not checked: "
                 + ", ".join(numbers) + ".").classes("text-xs").style(
            f"color:{theme.WARN};margin-top:6px").mark("month-unchecked")


def _review(db: NutritionDB, month: str, *, generate: bool) -> None:
    ai_card(db, "month", title=monthly.label(month), day=month,
            subject={"month": month}, generate=generate, extra=_unchecked,
            writing="Reading your month. This takes a minute or two; you can "
                    "leave the page.",
            footnote=FOOTNOTE, next_time="")


def _why_not(db: NutritionDB) -> str:
    """Why no review can be written now; "" when one can."""
    if not chat.available():
        return "There is no Claude key, so no review can be written."
    if not cards._wanted(db, "month"):
        return ("Reviews are switched off (Settings → Claude's cards) or this "
                "month's assistant budget is used up.")
    return ""


def _month(db: NutritionDB, month: str, *, latest: bool, blocked: str) -> None:
    row = cards.get(db, "month", month)
    state = cards.status(row)
    with ui.column().classes("w-full gap-2").mark(f"month-{month}"):
        if state == "skipped":
            ui.label(monthly.label(month)).classes("text-sm").style("font-weight:600")
            ui.label(f"No review: {row['text']}").classes("ph-muted text-sm")
        elif row is not None or (latest and not blocked):
            _review(db, month, generate=latest)
        else:
            holder = ui.row().classes("items-center w-full no-wrap gap-3 ph-card").style(
                "padding:12px 16px")

            def write() -> None:
                holder.delete()
                with place:
                    _review(db, month, generate=True)

            with holder:
                ui.label(monthly.label(month)).classes("text-sm grow").style(
                    "font-weight:600")
                if not blocked:
                    ui.button(f"Write it (about {_price()})", on_click=write).props(
                        "flat dense no-caps color=primary").mark(f"month-write-{month}")
            place = ui.column().classes("w-full gap-0")


def render(db: NutritionDB) -> None:
    found = monthly.months(db, clock.today())
    with theme.page_shell("Month in review", subtitle="Each month against the one "
                          "before: what got better, what got worse, what to try",
                          active="month"):
        if not found:
            with theme.card(pad=20, cls="w-full"):
                ui.label("No month has ended yet with something logged. The first "
                         "review comes when this month is over.").classes("ph-muted text-sm")
            return
        blocked = _why_not(db)
        if blocked:
            ui.label(blocked).classes("ph-muted text-sm").mark("month-blocked")
        _month(db, found[0], latest=True, blocked=blocked)
        if len(found) > 1:
            ui.label("Earlier months").classes("ph-display text-xl").style("margin-top:22px")
            for month in found[1:EARLIER_SHOWN + 1]:
                _month(db, month, latest=False, blocked=blocked)
        ui.label(f"A review is written by the Best model and costs about {_price()} "
                 "(an estimate); it counts toward the assistant's monthly budget. "
                 "Each month is written once.").classes("ph-muted text-xs").style(
            "margin:14px 0 0 4px")
