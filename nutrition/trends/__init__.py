"""Trends: the nutrition app's big, interactive look at your history.

History is loaded once per page (``TrendData``); one page-wide date range
(``RangeState``) drives every range-bound section, each a refreshable that
re-slices that data in memory when the range changes.

Sections, top to bottom: headline cards, the explorer (explorer.py), the
calendar (calendar.py), relationships (relations.py), what moves your
grade (drivers.py), composition
(composition.py) and the top-foods race (race.py, all of history)."""
from __future__ import annotations

from typing import Callable

from nicegui import ui

from nutrition.core import theme

from ..db import NutritionDB
from ..pages.ask import where as ask_where
from . import headlines
from .data import TrendData, shift_days
from .calendar import Calendar
from .composition import Composition
from .drivers import Drivers
from .explorer import Explorer
from .race import Race
from .relations import Relations

DEFAULT_DAYS: int | None = None     # None = all of history
PRESETS = [(7, "7 days"), (30, "30 days"), (90, "90 days"),
           (365, "1 year"), (None, "All")]


class RangeState:
    """The selected [start, end] window (ISO days, inclusive), clamped to
    the known history. Sections ``subscribe`` a refresh callback that runs
    whenever the window changes."""

    def __init__(self, td: TrendData, days: int | None = DEFAULT_DAYS) -> None:
        self.td = td
        self._subs: list[Callable[[], None]] = []
        first = (td.first_day if days is None
                 else shift_days(td.last_day, -(days - 1)))
        self.start, self.end = td.clamp(first, td.last_day)

    @property
    def length(self) -> int:
        from datetime import date
        return (date.fromisoformat(self.end) -
                date.fromisoformat(self.start)).days + 1

    def subscribe(self, fn: Callable[[], None]) -> None:
        self._subs.append(fn)

    def set(self, start: str, end: str) -> None:
        start, end = self.td.clamp(start, end)
        if (start, end) == (self.start, self.end):
            return
        self.start, self.end = start, end
        for fn in self._subs:
            fn()

    def set_last(self, days: int | None) -> None:
        """The last ``days`` complete days, or all history for None."""
        if days is None:
            self.set(self.td.first_day, self.td.last_day)
        else:
            self.set(shift_days(self.td.last_day, -(days - 1)), self.td.last_day)


def _empty_state() -> None:
    with theme.card(pad=40, cls="w-full"):
        with ui.column().classes("items-center w-full gap-2"):
            ui.icon("show_chart").classes("text-5xl").style(f"color:{theme.LINE}")
            ui.label("Nothing logged yet — trends appear after your first "
                     "full day").classes("ph-muted")


def render(db: NutritionDB) -> None:
    td = TrendData.load(db)

    with theme.page_shell("Trends", subtitle="How you're doing",
                          active="trends"):
        if td.empty:
            _empty_state()
            return

        rs = RangeState(td)

        @ui.refreshable
        def chips() -> None:
            history = len(td.all_days())
            with ui.row().classes("gap-2 w-full"):
                # A preset as long as all of history would just be "All"
                # again (and light up alongside it).
                for days, lbl in PRESETS:
                    if days is not None and days >= history:
                        continue
                    span = rs.length
                    full = (rs.start, rs.end) == (td.first_day, td.last_day)
                    on = rs.end == td.last_day and (
                        full if days is None else span == days)
                    # color=None drops Quasar's default bg-primary/text-white
                    # classes (!important, would otherwise mask the custom
                    # background/color below regardless of selected state).
                    ui.button(lbl, color=None,
                              on_click=lambda d=days: rs.set_last(d)).props(
                        "unelevated no-caps").style(
                        f"border-radius:14px;min-width:76px;padding:8px 4px;"
                        f"background:{theme.PRIMARY if on else theme.SURFACE};"
                        f"color:{theme.ON_PRIMARY if on else theme.MUTED};"
                        f"border:1px solid {theme.LINE};"
                        f'{"font-weight:600;" if on else ""}')

        @ui.refreshable
        def headline_section() -> None:
            headlines.render(td, rs)

        explorer = Explorer(td, rs)
        cal = Calendar(td, rs)
        rel = Relations(td, rs)
        comp = Composition(td, rs, db)
        drivers = Drivers(td, rs, db)
        def tell_the_chat() -> None:     # "this period" is the range picked here
            ask_where(f"the range picked is {rs.start} to {rs.end}")
        tell_the_chat()
        rs.subscribe(tell_the_chat)
        rs.subscribe(chips.refresh)
        rs.subscribe(headline_section.refresh)
        rs.subscribe(explorer.on_range)
        rs.subscribe(cal.on_range)
        rs.subscribe(rel.on_range)
        rs.subscribe(comp.on_range)
        rs.subscribe(drivers.on_range)
        chips()
        headline_section()
        explorer.render()
        cal.render()
        rel.render()
        drivers.render()
        comp.render()
        Race(td, db).render()
