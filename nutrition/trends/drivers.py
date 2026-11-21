"""What moves your grade: the foods with the most leverage, and the foods
that keep company with your best and worst days (see nutrition/levers.py for
the calculations and what they do and don't prove). Follows the selected
range; needs a few weeks before it has anything to say."""
from __future__ import annotations

from nicegui import ui

from nutrition.core import theme

from .. import levers
from ..db import NutritionDB
from .data import TrendData

TOP = 5


class Drivers:
    def __init__(self, td: TrendData, rs, db: NutritionDB) -> None:
        self.td, self.rs = td, rs
        # every entry of all history, split into products, read once
        self.foods = levers.by_food(db.expanded_entries(td.first_day, td.last_day))

    def render(self) -> None:
        with theme.card(pad=16, cls="w-full"):
            ui.label("What moves your grade").classes("ph-display text-xl")
            self._body()

    def on_range(self) -> None:
        self._body.refresh()

    @ui.refreshable_method
    def _body(self) -> None:
        td = self.td
        days = td.logged_days(self.rs.start, self.rs.end)
        totals = {d: td.totals[d] for d in days}
        grades = {d: td.grades[d] for d in days if d in td.grades}
        found = [x for x in levers.levers(totals, self.foods, td.goals)
                 if x.gain >= 0.05][:TOP]
        company = levers.companions(grades, self.foods)
        if not found and not company:
            ui.label(f"Needs foods you ate on at least {levers.MIN_DAYS} days in "
                     "this range. Pick a longer range, or keep logging."
                     ).classes("ph-muted text-sm").style("padding:18px 0")
            return
        ui.label(f"from the {len(grades)} graded days in the selected range · "
                 "tap a food to open it").classes("ph-muted text-xs")
        with ui.element("div").classes("ph-grid w-full").style(
                "grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));"
                "margin-top:10px"):
            with ui.column().classes("gap-1 w-full"):
                ui.label("Half as much of one food").classes("text-sm font-medium")
                ui.label("What your average grade would have been if you had "
                         "eaten half as much of it, every time. Calculated with "
                         "the grade's own formula on your own days.").classes(
                    "ph-muted text-xs").style("margin-bottom:4px")
                if not found:
                    ui.label("No single food would have moved it by 0.05 or more."
                             ).classes("ph-muted text-sm")
                for x in found:
                    self._row(x.food_id, x.name, f"+{x.gain:.2f}", theme.GOOD,
                              f"eaten on {x.days} days")
            with ui.column().classes("gap-1 w-full"):
                ui.label("Days with and without").classes("text-sm font-medium")
                ui.label("Your average grade on the days a food appeared, against "
                         "the other days. This is company, not cause: a food can "
                         "come along with a kind of day.").classes(
                    "ph-muted text-xs").style("margin-bottom:4px")
                best = [c for c in company if c.diff > 0][:3]
                worst = [c for c in reversed(company) if c.diff < 0][:3]
                if not best and not worst:
                    ui.label("No food stands out yet.").classes("ph-muted text-sm")
                for c in best + worst:
                    self._row(c.food_id, c.name, f"{c.with_avg:.1f}",
                              theme.GOOD if c.diff > 0 else theme.WARN,
                              f"on {c.days} days · {c.without_avg:.1f} without")

    @staticmethod
    def _row(food_id: int, name: str, figure: str, color: str, note: str) -> None:
        with ui.row().classes("items-center w-full no-wrap gap-3 ph-lift").style(
                f"cursor:pointer;padding:8px 2px;border-top:1px solid {theme.LINE}"
                ).on("click", lambda: ui.navigate.to(f"/food/{food_id}")):
            with ui.column().classes("gap-0 grow").style("min-width:0"):
                ui.label(name).classes("text-sm ph-clamp2")
                ui.label(note).classes("ph-muted text-xs")
            ui.label(figure).classes("ph-num text-base font-semibold").style(
                f"color:{color};flex:0 0 auto")
