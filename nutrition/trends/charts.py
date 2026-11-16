"""Shared ECharts building blocks so every Trends chart reads as one
system: the same axes, tooltip, grid and week shading."""
from __future__ import annotations

from datetime import date

from nutrition.core import theme

from ..nutrients import CURRENCY
from ..ui import chart_day_label


HIDDEN_Y_AXIS = {"type": "value", "min": 0, "max": 1, "show": False,
                 "splitLine": {"show": False}}

TOOLTIP = {"trigger": "axis", "confine": True,
           "backgroundColor": theme.SURFACE, "borderColor": theme.LINE,
           "textStyle": {"color": theme.INK, "fontSize": 12}}


def day_axis(days: list[str]) -> dict:
    return {"type": "category", "data": [chart_day_label(d) for d in days],
            "axisLabel": {"fontSize": 10, "color": theme.MUTED},
            "axisTick": {"show": False},
            "axisLine": {"lineStyle": {"color": theme.LINE}}}


def value_axis(**extra) -> dict:
    return {"type": "value",
            "axisLabel": {"fontSize": 10, "color": theme.MUTED},
            "splitLine": {"lineStyle": {"color": theme.LINE}}, **extra}


def grid(**overrides) -> dict:
    return {"left": 6, "right": 10, "top": 16, "bottom": 24,
            "containLabel": True, **overrides}


def week_shade_series(days: list[str]) -> dict:
    """A background bar series shading every other Mon-Sun ISO week, so a
    multi-week range reads as distinct weeks at a glance instead of one flat
    run of days. Grouped by real calendar week, not just chunks of 7, so the
    bands line up with actual week boundaries regardless of where the range
    starts.

    This rides on a hidden secondary y-axis (``HIDDEN_Y_AXIS``, index 1)
    rather than a markArea: a bar's cell spans from the midpoint before its
    category to the midpoint after it, so the color change lands exactly
    between the Sunday and Monday it separates. markArea coordinates on a
    category axis snap to a whole category (its cell center), which put the
    transition visibly on a specific day instead of between two days."""
    colors = []
    shade, prev_key = False, None
    for d in days:
        key = date.fromisoformat(d).isocalendar()[:2]
        if prev_key is not None and key != prev_key:
            shade = not shade
        prev_key = key
        colors.append(theme.rgba(theme.PRIMARY, .05) if shade else "transparent")
    return {"type": "bar", "yAxisIndex": 1, "silent": True,
            "tooltip": {"show": False}, "barWidth": "100%",
            "barCategoryGap": "0%", "z": 0,
            "data": [{"value": 1, "itemStyle": {"color": c}} for c in colors]}


def money_formatter() -> str:
    """A JS tooltip ``valueFormatter`` (pass under the ``":valueFormatter"``
    key so NiceGUI evaluates it) rendering a price, "–" for a gap."""
    return (f"v => v == null ? '–' : '{CURRENCY}' + "
            "v.toLocaleString(undefined, {minimumFractionDigits: 2, "
            "maximumFractionDigits: 2})")


def rounded(values: list[float | None], digits: int = 1) -> list[float | None]:
    return [None if v is None else round(v, digits) for v in values]
