"""Visual identity + layout for the nutrition app.

Nutrition uses ``page_shell`` — a flat, calm backdrop, no menu rail;
you navigate by clicking the visuals (see ``link_card``), with a small cluster
of scattered icons as backup (``nav_cluster``).

Every page also has a button back to the hub (``hub_button``); see ``go_to_hub``
for where it goes.
"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager

from nicegui import ui

from .. import logo as _logo
from .. import tips as _tips

# --- palette -----------------------------------------------------------------
# Two palettes, light and dark. The neutral colours below (ink, paper, surface,
# lines, the primary green) are CSS variables, so the same inline style works
# in both: write ``f"color:{theme.INK}"`` and never a literal ``#1c2321`` or
# ``white`` for a neutral. The signal colours (ACCENT, GOOD, WARN, ...) and the
# nutrients' colours are variables too: the same meaning in both palettes, but
# lighter on dark, so text on them is ON_SIGNAL (never ``white``).
#
# A chart is drawn on a canvas and can't read CSS variables. ``Chart`` (which
# replaces ``ui.echart``, see the end of this file) swaps every variable in a
# chart's options for the real colour of the page's palette.
LIGHT = {
    "ink": "#101412", "paper": "#f4f6f4", "surface": "#ffffff",
    "primary": "#117a55", "primary-deep": "#0c5f42", "primary-soft": "#dff3e9",
    "on-primary": "#ffffff",    # text and icons on a primary-coloured button
    "muted": "#5f6b65", "line": "#e1e6e2", "track": "#d8dfda",
    "back-1": "#f4f6f4", "back-2": "#f4f6f4",   # the page behind the cards (flat)
    "note": "#8a5a00", "note-soft": "#fff3e0",
    # signal colours: the same meaning in both palettes, deeper on white
    "accent": "#e08a3c", "blue": "#2d7dd2", "purple": "#7768ae", "berry": "#c65b7c",
    "good": "#2f8f5b", "good-light": "#7fb96b", "warn": "#c9603f", "caution": "#c9b427",
    "on-signal": "#ffffff",     # text on a button or badge in a signal colour
    # a colour per nutrient (nutrients.py)
    "calories": "#2f4858", "protein": "#2d7dd2", "carbs": "#e0a458", "sugar": "#d64550",
    "fat": "#7768ae", "saturated": "#9a86c4", "fiber": "#4c9f70", "sodium": "#5a7d7c",
    "salt": "#8a9b9a", "alcohol": "#8c3a5c",
}
# Graphite (the redesign of December 2026; see the design brief in the Claude
# project): near-black, hairlines, mint. Mint is light, so what sits on a mint
# button is dark: use ON_PRIMARY there, never white.
DARK = {
    "ink": "#edf1ee", "paper": "#0b0d0c", "surface": "#121614",
    "primary": "#5be3a4", "primary-deep": "#3fc98b", "primary-soft": "#16261e",
    "on-primary": "#06120c",
    "muted": "#8e9893", "line": "#232a26", "track": "#1f2622",
    "back-1": "#0b0d0c", "back-2": "#0b0d0c",
    "note": "#f5be6b", "note-soft": "#2a2214",
    # lighter here, so they can be read as text on a dark card; what sits on
    # them is dark (ON_SIGNAL)
    "accent": "#f0a35a", "blue": "#74a9ff", "purple": "#b9a2ff", "berry": "#f08fb0",
    "good": "#5be3a4", "good-light": "#3fae7c", "warn": "#e8735a", "caution": "#d9c04a",
    "on-signal": "#0b0d0c",
    "calories": "#9db9cc", "protein": "#74a9ff", "carbs": "#f5be6b", "sugar": "#f0707a",
    "fat": "#b9a2ff", "saturated": "#8f7ad6", "fiber": "#5bbf8a", "sodium": "#7fa8a6",
    "salt": "#a9b8b7", "alcohol": "#d07a9f",
}
PALETTES = {"light": LIGHT, "dark": DARK}
# What the app is called where Jesse sees it (20 December 2026: the app grows
# beyond food). The code, the repository and the server keep "nutrition".
APP_NAME = "Healthbar"
INK = "var(--ph-ink)"
PAPER = "var(--ph-paper)"
SURFACE = "var(--ph-surface)"
PRIMARY = "var(--ph-primary)"
PRIMARY_DEEP = "var(--ph-primary-deep)"
PRIMARY_SOFT = "var(--ph-primary-soft)"
ON_PRIMARY = "var(--ph-on-primary)"   # on a PRIMARY background
MUTED = "var(--ph-muted)"
LINE = "var(--ph-line)"
TRACK = "var(--ph-track)"   # the empty part of a progress bar
NOTE = "var(--ph-note)"     # amber text of a gentle warning
NOTE_SOFT = "var(--ph-note-soft)"   # ...and the background behind one
ACCENT = "var(--ph-accent)"
BLUE = "var(--ph-blue)"
PURPLE = "var(--ph-purple)"
BERRY = "var(--ph-berry)"
GOOD = "var(--ph-good)"
GOOD_LIGHT = "var(--ph-good-light)"
WARN = "var(--ph-warn)"
CAUTION = "var(--ph-caution)"
ON_SIGNAL = "var(--ph-on-signal)"   # on ACCENT, BLUE, PURPLE, GOOD, WARN, a nutrient's colour
ON_CAUTION = "#1c2321"   # text on a CAUTION background (white is unreadable on yellow)

_VAR = re.compile(r"var\(--ph-([a-z0-9-]+)\)")
_MIX = re.compile(r"color-mix\(in srgb, ?var\(--ph-([a-z0-9-]+)\) ([0-9.]+)%, ?transparent\)")


def _hex_rgba(hex_color: str, alpha: float) -> str:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha:g})"


def rgba(color: str, alpha: float) -> str:
    """``color`` at ``alpha`` opacity, for translucent fills over arbitrary
    backgrounds (chart bands, overlays). A hex colour gives ``rgba(...)``; one
    of the palette variables gives a ``color-mix`` that follows the palette
    (and that ``Chart`` turns into a real ``rgba`` for a canvas)."""
    if color.startswith("#"):
        return _hex_rgba(color, alpha)
    return f"color-mix(in srgb, {color} {alpha * 100:g}%, transparent)"


def scheme() -> str:
    """"light" or "dark": the palette of the page being built or updated."""
    try:
        return getattr(ui.context.client, "ph_scheme", "light")
    except Exception:           # no page (a test of a pure function, startup)
        return "light"


def resolve(value, palette_name: str | None = None):
    """``value`` with every palette variable replaced by its real colour, for
    places that can't read CSS variables (a chart's options). Works through
    dicts and lists in place and returns the result."""
    name = palette_name or scheme()
    palette = PALETTES[name]

    def text(v: str) -> str:
        if "--ph-" in v:
            v = _MIX.sub(lambda m: _hex_rgba(palette[m.group(1)],
                                             float(m.group(2)) / 100), v)
            v = _VAR.sub(lambda m: palette[m.group(1)], v)
        return v

    def walk(v):
        if isinstance(v, str):
            return text(v)
        # Only strings are replaced, and only when they change: a chart's
        # options notify the chart on every assignment.
        if isinstance(v, dict):
            for k, item in list(v.items()):
                if isinstance(item, str):
                    new = text(item)
                    if new != item:
                        v[k] = new
                else:
                    walk(item)
        elif isinstance(v, list):
            for i, item in enumerate(v):
                if isinstance(item, str):
                    new = text(item)
                    if new != item:
                        v[i] = new
                else:
                    walk(item)
        return v

    return walk(value)


_FONTS = (
    "https://fonts.googleapis.com/css2?"
    "family=Geist:wght@400;500;600;700&"
    "family=Geist+Mono:wght@400;500;600&display=swap"
)

_CSS = f"""
html, body, body.body--dark {{ background:var(--ph-paper); color:var(--ph-ink);
  font-family:'Geist','Inter',system-ui,sans-serif; }}
/* Quasar paints its dark-mode menus and cards with its "dark" colour, which
   here is the ink (see apply_theme): give them the card colour instead. */
.q-menu, .q-menu--dark, .q-card--dark, .q-list--dark, .q-dark {{
  background:var(--ph-surface); color:var(--ph-ink); }}
.q-field--outlined .q-field__control:before {{ border-color:var(--ph-line); }}
.nicegui-content {{ padding:0 !important; gap:0 !important; max-width:none !important; }}
.q-page {{ background:transparent; }}
.ph-display {{ font-family:'Geist','Inter',system-ui,sans-serif; font-weight:600;
  letter-spacing:-.03em; }}
.ph-num {{ font-family:'Geist Mono',ui-monospace,Menlo,Consolas,monospace;
  font-variant-numeric:tabular-nums; }}
.ph-muted {{ color:var(--ph-muted); }}
/* a donut's legend as a list under it, phones only (ui.pie_legend_list) */
.ph-pie-legend {{ display:none !important; }}
@media (max-width:559px) {{ .ph-pie-legend {{ display:flex !important; margin-top:4px; }} }}
/* nutrient picker beside a chart (ui.nutrient_menu): chips on a phone */
@media (max-width:760px) {{
  .ph-nutlist {{ flex-direction:row !important; flex-wrap:wrap !important;
    flex:1 1 100% !important; min-width:0 !important; gap:6px !important; }}
  .ph-nutlist .ph-nutitem {{ width:auto !important; padding:5px 12px !important;
    border-radius:999px !important; border:1px solid var(--ph-line); }}
}}
/* a name on at most two lines, the rest cut with an ellipsis */
/* the assistant: a round button on every page, and the panel it opens */
.ph-chat-fab {{ position:fixed !important; z-index:1900; left:16px;
  bottom:calc(72px + env(safe-area-inset-bottom)); width:52px; height:52px;
  background:var(--ph-primary) !important; color:var(--ph-on-primary) !important;
  box-shadow:0 6px 18px rgba(0,0,0,.22) !important; }}
/* ...with a dot on it when an answer came while the chat was put away */
.ph-chat-dot {{ position:absolute; top:1px; right:1px; width:14px; height:14px;
  border-radius:50%; background:var(--ph-accent); border:2px solid var(--ph-surface);
  pointer-events:none; animation:ph-dot-in .25s ease-out; }}
@keyframes ph-dot-in {{ from {{ transform:scale(0); }} to {{ transform:scale(1); }} }}
/* ...and a small spinner in the same place while an answer is on its way */
.ph-chat-busy {{ position:absolute; top:-1px; right:-1px; width:18px; height:18px;
  border-radius:50%; background:var(--ph-surface); pointer-events:none; }}
.ph-chat-busy::after {{ content:""; position:absolute; inset:3px; border-radius:50%;
  border:2px solid var(--ph-accent); border-right-color:transparent;
  animation:ph-spin .9s linear infinite; }}
@keyframes ph-spin {{ to {{ transform:rotate(360deg); }} }}
@media (prefers-reduced-motion: reduce) {{ .ph-chat-dot {{ animation:none; }}
  .ph-chat-busy::after {{ animation-duration:2.4s; }} }}
/* --ph-kb: how much of the screen's bottom the phone's keyboard covers, and
   --ph-vvh: the height still visible (pages/ask.py, _KEYBOARD_JS). A fixed
   panel at bottom:0 sits under the keyboard otherwise, and the browser only
   scrolls a box into view when he taps it himself. */
.ph-chat {{ position:fixed; z-index:2100; left:0; right:0; bottom:var(--ph-kb, 0px);
  height:min(82dvh, 700px, calc(var(--ph-vvh, 100dvh) - 8px));
  display:flex; flex-direction:column;
  background:var(--ph-surface); border:1px solid var(--ph-line);
  border-radius:22px 22px 0 0; box-shadow:0 -10px 40px rgba(0,0,0,.25); }}
.ph-chat-thread {{ flex:1 1 auto; min-height:0; overflow-y:auto;
  padding:14px 16px; overscroll-behavior:contain; }}
/* the earlier conversations: a page over the chat, in its panel */
.ph-convs {{ position:absolute; inset:0; z-index:5; display:flex; flex-direction:column;
  background:var(--ph-surface); border-radius:inherit; overflow:hidden; }}
.ph-convs-list {{ flex:1 1 auto; min-height:0; overflow-y:auto; overscroll-behavior:contain; }}
.ph-conv-day {{ padding:18px 16px 8px; font-size:12px; font-weight:600; color:var(--ph-muted); }}
.ph-conv {{ display:flex; align-items:center; gap:12px; width:calc(100% - 16px);
  margin:0 8px 2px; padding:12px 8px; border:0; border-radius:14px; background:transparent;
  color:var(--ph-ink); font:inherit; text-align:left; cursor:pointer; }}
.ph-conv:focus-visible {{ outline:2px solid var(--ph-primary); outline-offset:-2px; }}
.ph-conv:active {{ background:var(--ph-track); }}
@media (hover:hover) {{ .ph-conv:hover {{ background:var(--ph-track); }} }}
.ph-conv.ph-conv-open {{ background:var(--ph-primary-soft); }}
/* The microphone and its NL/EN switch stay hidden until the chat's script finds
   speech recognition and marks <html> with ph-voice-ok. Not by their own style:
   a redraw of the panel puts an element's style back as the server has it. */
html:not(.ph-voice-ok) .ph-voice {{ display:none !important; }}
/* the microphone while it listens */
.ph-listening {{ background:{WARN} !important; color:{ON_SIGNAL} !important;
  animation:ph-listen 1.2s ease-in-out infinite; }}
@keyframes ph-listen {{ 0%, 100% {{ box-shadow:0 0 0 0 rgba(201,96,63,.55); }}
  50% {{ box-shadow:0 0 0 9px rgba(201,96,63,0); }} }}
@media (min-width:600px) {{
  .ph-chat-fab {{ left:auto; right:24px; bottom:24px; }}
  .ph-chat {{ left:auto; right:24px; bottom:calc(24px + var(--ph-kb, 0px)); width:430px;
    height:min(660px, calc(100dvh - 48px), calc(var(--ph-vvh, 100dvh) - 48px));
    border-radius:22px;
    box-shadow:0 12px 44px rgba(0,0,0,.25); }}
}}
/* the assistant's answers (Markdown): never wider than the panel. Without the
   width, the answer grows to its widest table and its text with it. */
.ph-answer {{ width:100%; min-width:0; overflow-wrap:anywhere; }}
.ph-answer p {{ margin:0 0 8px; }} .ph-answer p:last-child {{ margin-bottom:0; }}
.ph-answer ul, .ph-answer ol {{ margin:0 0 8px; padding-left:20px; }}
.ph-answer table {{ border-collapse:collapse; margin:6px 0 10px; display:block;
  overflow-x:auto; max-width:100%; }}
.ph-answer table, .ph-answer th, .ph-answer td {{ border:none !important; }}
.ph-answer th, .ph-answer td {{ border-bottom:1px solid var(--ph-line) !important;
  padding:4px 12px 4px 0 !important; text-align:left; vertical-align:top; }}
/* a number stays on one line, a longer text wraps; many columns still scroll */
.ph-answer th, .ph-answer td {{ overflow-wrap:break-word; }}
.ph-answer td:not(:first-child), .ph-answer th:not(:first-child) {{ min-width:6.5em; }}
.ph-answer th {{ color:var(--ph-muted); font-weight:500; }}
.ph-answer h1, .ph-answer h2, .ph-answer h3 {{ font-size:1rem; line-height:1.4;
  margin:8px 0 4px; font-weight:600; }}
.ph-answer code {{ font-size:.85em; }}
.ph-clamp2 {{ display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical;
  overflow:hidden; overflow-wrap:anywhere; }}

/* the page: flat, no washes */
.ph-page {{ min-height:100vh; width:100%; overflow-x:clip; background:var(--ph-back-1); }}
.ph-top {{ display:flex; align-items:center; justify-content:space-between;
  padding:22px 34px 6px; }}
.ph-content {{ padding:10px 34px 54px; max-width:min(1800px,96vw); margin:0 auto; }}
/* flex children may shrink below their content, so a long name wraps or gets
   an ellipsis instead of pushing the page wider than the screen */
.ph-content .nicegui-column, .ph-content .nicegui-row {{ min-width:0; }}

/* logo: icon badge + name side by side, never stacked */
.ph-brand {{ display:flex; flex-direction:row; flex-wrap:nowrap;
  align-items:center; gap:12px; min-width:0; }}
.ph-logo {{ display:flex; flex-direction:row; flex-wrap:nowrap;
  align-items:center; gap:10px; cursor:pointer; }}
.ph-logo-badge {{ width:34px; height:34px; flex:0 0 auto; display:flex; }}
.ph-logo-badge svg {{ display:block; }}
.ph-logo-name {{ font-size:1.4rem; line-height:1; white-space:nowrap; }}
.ph-nav {{ display:flex; flex-wrap:wrap; align-items:center; gap:6px;
  margin-left:auto; }}
/* the way back to the hub: at the right end of the top bar, after the page
   buttons, with a little more room so it doesn't read as one of them */
.ph-hub {{ flex:0 0 auto; margin-left:14px; }}

/* cards + tiles */
.ph-card {{ background:var(--ph-surface); border:1px solid var(--ph-line);
  border-radius:18px; }}
.ph-lift {{ transition:transform .18s ease, border-color .18s ease; }}
.ph-lift:hover {{ transform:translateY(-2px);
  border-color:color-mix(in srgb, var(--ph-primary) 45%, var(--ph-line)); }}

/* diegetic link cards — the visual IS the button */
.ph-link {{ position:relative; cursor:pointer; }}
.ph-link .ph-arrow {{ position:absolute; top:14px; right:16px; opacity:0;
  transition:opacity .18s ease, transform .18s ease; }}
.ph-link:hover .ph-arrow {{ opacity:.85; transform:translate(2px,-2px); }}
.ph-link .ph-echart {{ pointer-events:none; }}

/* scattered round icon nav */
.ph-navdot {{ width:44px; height:44px; border-radius:50%; }}

/* Not connected (see _CONNECTION_SCRIPT): the page goes grey and blurred behind
   a card that says so, and takes no taps. NiceGUI's own small "Connection
   lost" note in the corner is replaced by it. */
#popup {{ display:none !important; }}
#ph-offline {{ display:none; }}
html.ph-offline #ph-offline {{ display:flex; position:fixed; inset:0; z-index:100000;
  align-items:center; justify-content:center; padding:24px;
  background:color-mix(in srgb, var(--ph-back-1) 60%, transparent);
  -webkit-backdrop-filter:grayscale(1) blur(3px); backdrop-filter:grayscale(1) blur(3px); }}
.ph-offline-card {{ display:flex; flex-direction:column; align-items:center; gap:6px;
  text-align:center; max-width:320px; padding:26px 26px 20px; border-radius:24px;
  background:var(--ph-surface); color:var(--ph-ink); border:2px solid var(--ph-ink);
  box-shadow:0 18px 50px rgba(0,0,0,.35); }}
.ph-offline-card .material-icons {{ font-size:54px; }}
.ph-offline-card b {{ font-size:20px; }}
.ph-offline-card span.ph-offline-text {{ color:var(--ph-muted); font-size:14px; }}
.ph-offline-card button {{ margin-top:12px; padding:10px 26px; border-radius:999px;
  border:none; background:var(--ph-ink); color:var(--ph-surface); font:inherit;
  font-weight:600; cursor:pointer; }}

/* a line a chat card just added to the day (pages/today.py): lit for a moment,
   and until the page has scrolled to it (the delay) */
.ph-just-added {{ animation:ph-lit 2.6s ease-out .7s 1 backwards; }}
@keyframes ph-lit {{
  0%, 35% {{ box-shadow:0 0 0 3px var(--ph-primary); }}
  100% {{ box-shadow:0 0 0 3px transparent; }} }}
@media (prefers-reduced-motion: reduce) {{
  .ph-just-added {{ animation:none; box-shadow:0 0 0 2px var(--ph-primary); }} }}

/* Foods: the word on a tile's photo (MEAL, ESTIMATE) */
.ph-food-tag {{ position:absolute; top:6px; left:6px; padding:2px 7px; border-radius:7px;
  background:var(--ph-surface); border:1px solid var(--ph-line);
  font-family:'Geist Mono',ui-monospace,Menlo,Consolas,monospace;
  font-size:10px; font-weight:600; letter-spacing:.06em; }}

/* Today's week strip (pages/today.py, _week_strip): seven days, a dot each */
.ph-week {{ display:grid; grid-template-columns:repeat(7, minmax(0, 1fr)); gap:6px; }}
.ph-week-day {{ display:flex; flex-direction:column; align-items:center; gap:4px;
  min-height:60px; padding:8px 0; border-radius:12px; cursor:pointer;
  -webkit-tap-highlight-color:transparent; }}
.ph-week-day.on {{ background:var(--ph-primary); color:var(--ph-on-primary); cursor:default; }}
.ph-week-name {{ font-size:11px; color:var(--ph-muted); }}
.ph-week-day.on .ph-week-name {{ color:inherit; font-weight:500; }}
.ph-week-num {{ font-size:15px; line-height:1.2; }}
.ph-week-dot {{ width:6px; height:6px; border-radius:50%;
  box-shadow:0 0 0 1px var(--ph-line); }}
.ph-week-day.on .ph-week-dot {{ box-shadow:none; }}

/* Today's logged foods as a list (pages/today.py, entry_row), and the List /
   Cards switch above them */
.ph-entry-list {{ padding:6px 0; }}
.ph-entry-row {{ display:flex; align-items:center; gap:12px; min-height:56px;
  padding:6px 14px; cursor:pointer; -webkit-tap-highlight-color:transparent; }}
.ph-entry-row + .ph-entry-row {{ border-top:1px solid var(--ph-track); }}
.ph-entry-row:hover {{ background:color-mix(in srgb, var(--ph-primary) 6%, transparent); }}
.ph-entry-time {{ flex:0 0 auto; width:38px; font-size:11px; }}
.ph-entry-planned {{ border:1px dashed var(--ph-line); border-radius:18px; padding:2px 0; }}
.ph-seg {{ display:flex; gap:2px; padding:2px; border-radius:12px; flex:0 0 auto;
  background:var(--ph-surface); border:1px solid var(--ph-line); }}
.ph-seg-btn {{ min-height:40px; padding:0 12px !important; border-radius:10px !important;
  color:var(--ph-muted); border:1px solid transparent; font-size:13px; }}
.ph-seg-btn.on {{ color:var(--ph-ink); background:var(--ph-primary-soft);
  border-color:var(--ph-primary); }}
.ph-seg-btn .q-icon {{ font-size:18px; }}
/* one row across the page (ui.range_picker): equal parts, never wrapping */
.ph-seg-full {{ display:flex; width:100%; }}
.ph-seg-full .ph-seg-btn {{ flex:1 1 0; min-width:0; padding:0 4px !important;
  white-space:nowrap; }}
/* from one health page to the other (theme.health_switch): equal parts, a line
   under the one you are on */
.ph-switch {{ display:flex; width:100%; border-bottom:1px solid var(--ph-line); }}
.ph-switch a {{ flex:1 1 0; min-width:0; min-height:44px; display:flex;
  align-items:center; justify-content:center; font-size:13px; white-space:nowrap;
  color:var(--ph-muted) !important; text-decoration:none !important;
  border-bottom:2px solid transparent; margin-bottom:-1px; }}
.ph-switch a.on {{ color:var(--ph-ink) !important; font-weight:600;
  border-bottom-color:var(--ph-primary); }}
@media (min-width:600px) {{ .ph-switch a {{ flex:0 0 auto; padding:0 18px; font-size:14px; }} }}
/* a page's headline numbers (ui.stat_grid, ui.stat) */
.ph-stats {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr));
  gap:20px 16px; padding:4px 2px; }}
@media (min-width:600px) {{ .ph-stats {{ grid-template-columns:repeat(4,minmax(0,1fr)); }} }}
.ph-stat {{ min-width:0; }}
.ph-stat-value {{ font-size:26px; line-height:1.1; font-weight:500;
  letter-spacing:-.02em; white-space:nowrap; }}
.ph-stat-unit {{ font-size:13px; white-space:nowrap; }}
.ph-stat-label {{ font-size:12px; line-height:1.3; margin-top:5px; }}

/* a box brought to the top of the screen when it gets the focus (ui.to_top_on_focus) */
.ph-to-top {{ scroll-margin-top:8px; }}

/* the clock under a time box (ui.time_input): as wide as its card, a low header */
.ph-clock.q-time {{ width:100%; min-width:0; max-width:300px; margin:4px auto 0;
  background:transparent; }}
.ph-clock.q-time:not(.hidden) {{ display:flex; }}   /* inline-flex does not centre */
.ph-clock .q-time__header {{ background:transparent; color:var(--ph-primary);
  padding:4px; min-height:0; }}
.ph-clock .q-time__header-label {{ font-size:26px; }}
.ph-clock .q-time__main {{ min-width:0; }}
.ph-clock .q-time__content {{ padding:4px; }}
.ph-clock .q-time__container-child {{ background:var(--ph-track); }}
.ph-clock .q-time__clock-position--active {{ color:var(--ph-on-primary); }}

/* "Removed ... Undo" (ui.undo_bar): inverted colours, above the tab bar; a click on
   it (not on Undo) closes it */
.ph-undo {{ cursor:pointer; position:fixed; left:50%; transform:translateX(-50%); bottom:24px;
  z-index:7000; display:flex; align-items:center; gap:14px; max-width:min(92vw,460px);
  padding:10px 10px 10px 18px; border-radius:16px; background:var(--ph-ink);
  color:var(--ph-paper); box-shadow:0 10px 30px rgba(0,0,0,.25); }}
.ph-undo .ph-undo-btn {{ color:var(--ph-paper) !important; font-weight:700;
  border:1px solid color-mix(in srgb, var(--ph-paper) 35%, transparent);
  border-radius:10px; padding:2px 12px; flex:0 0 auto; }}
@media (max-width:599px) {{ .ph-undo {{ bottom:calc(76px + env(safe-area-inset-bottom)); }} }}

/* phone navigation: a labelled bar at the bottom (theme.tab_bar) */
.ph-tabbar {{ display:none; }}
@media (max-width:599px) {{
  .ph-nav {{ display:none !important; }}
  .ph-tabbar {{ display:flex; position:fixed; left:0; right:0; bottom:0; z-index:2000;
    background:var(--ph-surface); border-top:1px solid var(--ph-line);
    padding:4px 6px calc(4px + env(safe-area-inset-bottom));
    }}
  .ph-tab {{ flex:1 1 0; min-width:0; min-height:52px; display:flex;
    flex-direction:column; align-items:center; justify-content:center; gap:1px;
    border-radius:14px; cursor:pointer; color:var(--ph-muted); font-size:11px;
    -webkit-tap-highlight-color:transparent; }}
  .ph-tab .q-icon {{ font-size:24px; }}
  .ph-tab.on {{ color:var(--ph-primary); font-weight:600; }}
  .ph-tab.on .q-icon {{ background:{PRIMARY_SOFT}; border-radius:12px; padding:2px 14px; }}
  /* room for the bar under the last card, and for a floating add button */
  .ph-content {{ padding-bottom:calc(96px + env(safe-area-inset-bottom)) !important; }}
  .ph-fab {{ position:fixed !important; right:16px; z-index:1900;
    bottom:calc(72px + env(safe-area-inset-bottom)); }}
}}
@media (min-width:600px) {{ .ph-fab {{ display:none !important; }} }}

.ph-big {{ border-radius:16px !important; padding:15px 20px !important;
  box-shadow:none !important; }}
.ph-tile {{ border-radius:18px !important; padding:22px !important;
  box-shadow:none !important; transition:transform .16s ease; }}
.ph-tile:hover {{ transform:translateY(-2px); }}
.ph-big .q-btn__content, .ph-tile .q-btn__content {{ width:100%; }}
.q-btn {{ text-transform:none; }}
.q-btn.q-btn--rectangle {{ border-radius:12px; }}
/* a kind to pick for a meal (ui.meal_picks): a pill on one line; a long name
   wraps beside its tick, from the left, with the same corners */
.q-btn.ph-pick {{ border-radius:16px; max-width:100%; }}
.ph-pick .q-btn__content {{ flex-wrap:nowrap; }}
.ph-pick .q-btn__content > .q-icon {{ flex:none; }}
.ph-pick .q-btn__content > .block {{ min-width:0; text-align:left; line-height:1.3;
  padding:3px 0; overflow-wrap:anywhere; }}
/* Quasar writes white on its primary colour. On mint that can't be read, so
   what sits on primary takes the palette's on-primary. Quasar's own rule is
   !important in the last layer; only an earlier layer beats that. */
@layer theme {{ .bg-primary.text-white {{ color:var(--ph-on-primary) !important; }}
  .bg-accent.text-white, .bg-positive.text-white, .bg-negative.text-white {{
    color:var(--ph-on-signal) !important; }} }}
.q-checkbox__inner--truthy .q-checkbox__svg, .q-checkbox__inner--indet .q-checkbox__svg {{
  color:var(--ph-on-primary); }}

.ph-grid {{ display:grid; gap:18px;
  grid-template-columns:repeat(auto-fit, minmax(260px, 1fr)); }}

/* cards in balanced columns, each at its own height (Home): no card is
   stretched to its neighbour's height and left half empty. At most four
   columns, none narrower than 260px; one on a phone, in page order. */
.ph-masonry {{ columns:4 260px; column-gap:24px; width:100%; }}
.ph-masonry > * {{ display:inline-block; width:100%; margin:0 0 24px;
  break-inside:avoid; vertical-align:top; }}
/* Home on a phone: the Today card (the calorie ring) above the notices and the
   AI cards, so it shows without scrolling. The masonry steps aside so its cards
   can be ordered together with the rows above it (pages/home.py). .ph-home
   spaces its rows like the page column it sits in (gap-5), so wider screens
   look exactly as before; on a phone 4px + the gap keeps the cards 24px apart. */
.ph-home {{ display:flex; flex-direction:column; align-items:flex-start; gap:1.25rem; }}
/* the health and stamina bars at its top (pages/home_bars.py): side by side on
   a wide screen, under each other with a line between them on a phone. */
.ph-bars {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr));
  column-gap:40px; align-items:start; }}
.ph-bar-head {{ display:flex; align-items:center; gap:8px; width:100%; min-height:44px;
  padding:0; margin:0; border:0; background:none; color:inherit; font:inherit;
  text-align:left; cursor:pointer; }}
/* a buff or debuff under the stamina bar: a small label in a button that is
   high enough for a thumb */
.ph-effect {{ display:inline-flex; align-items:center; min-height:44px; padding:0;
  margin:0; border:0; background:none; font:inherit; cursor:pointer; }}
.ph-effect > span {{ display:inline-flex; align-items:center; gap:5px; padding:3px 10px;
  border:1px solid {LINE}; border-radius:999px; font-size:12px; font-weight:500; }}
.ph-effect[aria-expanded=true] > span {{ border-color:currentColor; }}
@media (max-width:759px) {{
  .ph-bars {{ grid-template-columns:minmax(0,1fr); }}
  .ph-bars > * + * {{ border-top:1px solid {LINE}; }}
}}
@media (max-width:599px) {{
  .ph-home .ph-home-bars {{ order:-2; }}
}}
@media (max-width:599px) {{
  .ph-home > .ph-masonry {{ display:contents; }}
  .ph-home > .ph-masonry > * {{ margin-bottom:4px; }}
  .ph-home .ph-home-today {{ order:-1; }}
}}

/* a food in the list of Plan a day (pages/plan.py). On a wide screen one line,
   where the name gives way (an ellipsis) and the amounts keep their width. On a
   phone that line doesn't fit: the name may take two lines, the buttons go to
   the top right and the amounts get a line of their own under the name. */
.ph-plan-lead, .ph-plan-amount, .ph-plan-actions {{ flex:0 0 auto; }}
.ph-plan-name {{ flex:1 1 0; }}
.ph-plan-title {{ max-width:100%; overflow:hidden; text-overflow:ellipsis;
  white-space:nowrap; }}
@media (max-width:599px) {{
  .ph-plan-item {{ display:grid; grid-template-columns:auto minmax(0,1fr) auto;
    grid-template-areas:"lead name actions" "lead amount amount"; row-gap:6px; }}
  .ph-plan-lead {{ grid-area:lead; }}
  .ph-plan-name {{ grid-area:name; align-self:center; }}
  .ph-plan-actions {{ grid-area:actions; align-self:start; gap:4px; }}
  .ph-plan-amount {{ grid-area:amount; gap:8px; }}
  .ph-plan-amount .q-field {{ flex:0 1 auto; min-width:64px; }}
  .ph-plan-title {{ white-space:normal; display:-webkit-box; -webkit-line-clamp:2;
    -webkit-box-orient:vertical; overflow-wrap:anywhere; }}
}}

/* the saved plans of Plan a day (pages/plan.py): a column beside the plan, or
   one row above it that unfolds, where the two columns don't fit side by side
   (280 + 600 px and the gap, inside .ph-content). */
.ph-saved-toggle {{ display:none !important; }}
@media (max-width:1008px) {{
  .ph-saved-toggle {{ display:inline-flex !important; width:100%; min-height:48px;
    border:1px solid var(--ph-line); border-radius:14px; }}
  .ph-saved-title, .ph-saved-body:not(.ph-open) {{ display:none !important; }}
}}

/* a day in the Diary (pages/diary.py), on a card of its own. On a phone the
   card runs out to the sides, so its photos are as large as without a card. */
.ph-diary-day {{ width:100%; padding:16px 18px 18px; }}
.ph-goal-box .q-field__control {{ padding:0 4px; }}
.ph-goal-box input {{ font-size:14px; -moz-appearance:textfield; }}
.ph-goal-box input::-webkit-outer-spin-button,
.ph-goal-box input::-webkit-inner-spin-button {{ -webkit-appearance:none; margin:0; }}
.ph-diary-rows {{ padding:2px 16px; gap:0 !important; }}
.ph-diary-rows > .ph-diary-row + .ph-diary-row {{ border-top:1px solid var(--ph-track); }}
.ph-diary-row {{ width:100%; padding:13px 0; cursor:pointer; gap:10px; }}
@media (max-width:599px) {{
  .ph-diary-day {{ width:calc(100% + 24px); margin:0 -12px; padding:13px 11px 15px;
    border-radius:22px; }}
}}

/* month calendar dialog (ui.open_day_picker): the close button is pinned to
   the card's top right corner, so the scrolling body leaves room for it */
.ph-daypicker-close {{ position:absolute; top:10px; right:10px; z-index:2; }}
.ph-daypicker-body {{ padding:56px 32px 32px; overflow-y:auto; box-sizing:border-box;
  max-height:min(92vh, calc(100vh - 48px)); }}

@media (max-width: 640px) {{
  .ph-top {{ padding:16px; flex-wrap:wrap; gap:10px; }}
  .ph-content {{ padding:8px 16px 40px; }}
  /* the page buttons stay on ONE row; when they don't fit, the row scrolls
     sideways (scrollbar hidden) instead of wrapping onto a second line */
  .ph-nav {{ width:100%; flex-wrap:nowrap; overflow-x:auto;
    -webkit-overflow-scrolling:touch; scrollbar-width:none; padding:2px 0;
    order:1; margin-left:0; }}
  /* the hub button stays on the logo's line, at its right end; the page
     buttons (600-640 px) take the line under it */
  .ph-hub {{ margin-left:auto; }}
  .ph-nav::-webkit-scrollbar {{ display:none; }}
  .ph-navdot {{ width:40px; height:40px; flex:0 0 auto; }}
}}

/* phone (Quasar's xs, under 600 px; same cut-off as the gt-xs / lt-sm classes):
   the prev / next arrows stay beside the date or month text, which shrinks a
   little with the screen instead of pushing an arrow onto the next line */
@media (max-width: 599px) {{
  .ph-dayhead {{ flex-wrap:nowrap !important; max-width:100%; }}
  .ph-dayhead .q-btn {{ font-size:min(15px, 4.2vw) !important; flex:0 0 auto; }}
  .ph-dayhead .ph-daytitle {{ font-size:min(2.25rem, 7.8vw) !important;
    white-space:nowrap; min-width:0; }}
  .ph-daypicker-body {{ padding:52px 14px 16px; }}
  .ph-daypicker-head {{ flex-wrap:nowrap !important; }}
  .ph-daypicker-head .ph-daypicker-title {{ font-size:min(1.875rem, 6.6vw) !important;
    white-space:nowrap; min-width:0; }}
}}
"""


SCHEME_COOKIE = "ph_scheme"


def _device_scheme() -> str | None:
    """What the device asked for on its last visit (a cookie written by
    ``_SCHEME_SCRIPT``), or None on a first visit."""
    try:
        value = ui.context.client.request.cookies.get(SCHEME_COOKIE)
    except Exception:
        return None
    return value if value in PALETTES else None


# "auto" only. The server has to know the palette while it builds the page
# (charts get real colours, not CSS variables), but only the browser knows
# whether the device is in dark mode. So the browser writes it in a cookie,
# and reloads once when the page it got was built for the other palette (a
# first visit, or the device just switched). sessionStorage stops a reload
# loop when cookies are blocked.
# Makes a lost connection impossible to miss, and finds out about it sooner.
#
# A page whose connection is gone looks exactly like a working one, except
# that taps do nothing. So: when the connection is lost for more than a
# moment, the whole page is covered (CSS above). And a phone that comes back
# from the background may have dropped the connection without the page having
# noticed yet (it can take most of a minute); after HIDDEN_CHECK_MS away the
# page therefore reconnects on purpose, which either works at once or shows
# the cover. The same when the page does know: NiceGUI's own retries wait longer
# and longer, and one that was under way when the phone froze the page can hang
# for 20 s, so that one is dropped (disconnect) and a new one started. The
# server keeps a page for NUTRITION_RECONNECT_SECONDS; after that the reconnect
# ends in a reload, or core/idle.py reloads at once (phReloading). While it loads
# again the card is a game's loading screen: "Respawning…" with one of the tips
# kept in the browser (tips.py). One tip per card: show() runs four times a second.
_CONNECTION_SCRIPT = ("""<script>
(function () {
  var HIDDEN_CHECK_MS = 15000, SHOW_AFTER_MS = 700;
  var hiddenAt = 0, lostAt = 0, cover = null, tip = null;
  function state() {
    if (navigator.onLine === false) return 'offline';
    var s = window.socket;
    return (s && window.did_handshake && !s.connected) ? 'lost' : '';
  }
  function show(now) {
    if (!cover) {
      cover = document.createElement('div');
      cover.id = 'ph-offline';
      cover.setAttribute('role', 'alert');
      cover.innerHTML = '<div class="ph-offline-card">' +
        '<span class="material-icons" aria-hidden="true">cloud_off</span>' +
        '<b></b><span class="ph-offline-text"></span>' +
        '<button type="button">Reload</button></div>';
      cover.querySelector('button').addEventListener('click', function () { location.reload(); });
      document.body.appendChild(cover);
    }
    var loading = window.phReloading && now !== 'offline';
    if (loading && tip === null) tip = __TIP__;
    cover.querySelector('.material-icons').textContent = loading ? 'refresh' : 'cloud_off';
    cover.querySelector('b').textContent = now === 'offline' ? 'No internet'
      : loading ? 'Respawning…' : 'Not connected';
    cover.querySelector('.ph-offline-text').textContent = now === 'offline'
      ? 'Waiting for your connection to come back.'
      : loading ? tip || 'You were away for a while. One moment…' : 'Trying to reconnect…';
    document.documentElement.classList.add('ph-offline');
  }
  function check() {
    var now = state();
    if (!now) { lostAt = 0; document.documentElement.classList.remove('ph-offline'); return; }
    if (!lostAt) lostAt = Date.now();
    if (Date.now() - lostAt >= SHOW_AFTER_MS) show(now);
  }
  setInterval(check, 250);
  window.addEventListener('online', check);
  window.addEventListener('offline', check);
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) { hiddenAt = Date.now(); return; }
    var away = hiddenAt ? Date.now() - hiddenAt : 0;
    hiddenAt = 0;
    var s = window.socket;
    if (window.phReloading) { check(); return; }
    if (s && window.did_handshake && (!s.connected || away > HIDDEN_CHECK_MS)) {
      try {
        s.disconnect();
        // as NiceGUI does before its own retries; without it the server sees a
        // stale message number and answers with a full reload
        s.io.opts.query.next_message_id = window.nextMessageId;
        s.connect();
      } catch (e) {}
    }
    check();
  });
})();
</script>""").replace("__TIP__", _tips.PICK)

_SCHEME_SCRIPT = """<script>
(function () {{
  var mq = window.matchMedia('(prefers-color-scheme: dark)');
  function sync() {{
    var want = mq.matches ? 'dark' : 'light';
    document.cookie = '{cookie}=' + want + ';path=/;max-age=31536000;samesite=lax';
    if (want === '{built}') {{ try {{ sessionStorage.removeItem('ph_scheme_try'); }} catch (e) {{}} return; }}
    try {{
      if (sessionStorage.getItem('ph_scheme_try') === want) return;
      sessionStorage.setItem('ph_scheme_try', want);
    }} catch (e) {{ return; }}
    location.reload();
  }}
  sync();
  if (mq.addEventListener) mq.addEventListener('change', sync);
}})();
</script>"""

# The back gesture on a phone. Every page is loaded as a page of its own, so
# back already goes to the page before. This handles a page with no page of
# this app before it (the app was just opened there: Today, the Weigh in
# shortcut, a link): back goes Home instead of closing the app. Home itself is
# left alone, so back there still closes the app.
#
# How, in two parts, because Chrome doesn't let a page hold on to back before
# it has been tapped (so that sites can't trap people):
# - At the first tap, Home goes into the history under this page: the
#   page's entry is renamed to / and the page is pushed again on top. Back
#   then lands on that entry, and popstate (or Chrome itself, if the page has
#   been left meanwhile) loads Home there. It waits for a tap because Chrome's
#   back skips history entries that a page added before it was tapped.
# - Before any tap, a CloseWatcher. Chrome on Android hands back to it only
#   while its CloseListenerManager.java holds a yes, and that yes is (a) for
#   the frame Chrome holds as focused and (b) as of the last re-check: when
#   the tab's navigation state changed (a new title counts) or the page's
#   close-watcher status changed for the focused frame. Back right after
#   opening still closed the app on Jesse's phone (13 and 14 Dec 2026, also
#   with the page focusing an element of its own once), so the page now makes
#   sure of both, at load, a few times in the first seconds and when it is
#   shown again (nudge): focus goes into a hidden frame and back, so Chrome
#   notes the focused frame twice and the page's status flips off and on, and
#   the title changes for a moment (poke), so Chrome re-checks.
# Entries of the Google sign-in in front of the app (IAP, /_gcp_...) don't
# count as a page before: Chrome's back skips them. Each first page writes
# what happened to the phone's localStorage ("ph-back-log": the last 8 pages,
# 30 lines each, 16,000 characters in all), shown under Settings > Diagnostics
# (backlog.py): if back still closes the app, the log says why. That is how
# Samsung Internet showed up: there back right after opening never reached the
# page (15 Dec 2026); installed through Chrome instead, it goes Home.
# Only on a touch screen: on a computer Esc triggers a CloseWatcher too, and
# Esc is how a dialog is closed there. Also on the idle page (core/idle.py).
BACK_HOME_SCRIPT = r"""<script>
(function () {
  if (!window.matchMedia || !matchMedia('(pointer: coarse)').matches) return;
  var nav = window.navigation, before = [];
  if (nav && nav.entries && nav.currentEntry) {
    nav.entries().forEach(function (e) {
      if (e.index < nav.currentEntry.index) {
        before.push(e.url ? new URL(e.url).pathname : '?');
      }
    });
  }
  var pageBefore = nav && nav.currentEntry
    ? before.some(function (p) { return p.indexOf('/_gcp_') !== 0; })
    : history.length > 1;
  if (pageBefore) return;
  var t0 = Date.now(), ua = navigator.userAgent, leaving = false;
  var rec = {
    id: t0 + '-' + Math.random().toString(36).slice(2, 7),
    at: new Date(t0).toLocaleString('en-GB', {day: 'numeric', month: 'short',
      hour: '2-digit', minute: '2-digit', second: '2-digit'}),
    page: cut(location.pathname + location.search, 120),
    how: (matchMedia('(display-mode: standalone)').matches ? 'app' : 'browser')
      + ', ' + (ua.match(/SamsungBrowser\/\d+|Chrome\/\d+|Firefox\/\d+/) || ['?'])[0]
        .replace('/', ' '),
    history: cut(history.length + (before.length ? ', before it: ' + before.join(' ') : ''), 160),
    ev: []};
  function cut(text, n) { return text.length > n ? text.slice(0, n - 3) + '...' : text; }
  // The log stays small: the quick-log page's queue is in the same storage.
  // At most 8 pages, 30 lines each (then one line saying so), 16,000
  // characters in all (the oldest pages go first).
  function note(what) {
    if (rec.ev.length > 30) return;
    rec.ev.push([Date.now() - t0, rec.ev.length < 30 ? what : 'later lines not kept']);
    var all = [];
    try { all = JSON.parse(localStorage.getItem('ph-back-log') || '[]'); } catch (e) {}
    if (!Array.isArray(all)) all = [];
    all = all.filter(function (r) { return r && r.id !== rec.id; }).slice(-7);
    all.push(rec);
    var text = JSON.stringify(all);
    while (text.length > 16000 && all.length > 1) {
      all.shift();
      text = JSON.stringify(all);
    }
    try { localStorage.setItem('ph-back-log', text); } catch (e) {}
  }
  addEventListener('pagehide', function () { leaving = true; note('page left'); });
  document.addEventListener('visibilitychange', function () {
    if (leaving) return;
    note(document.hidden ? 'hidden: the app closed or went to the background'
                         : 'shown again');
    if (!document.hidden) nudge('shown again');
  });
  if (location.pathname === '/') { note('Home: back closes the app here'); return; }
  var watcher = null;
  if (window.CloseWatcher) {
    watcher = new CloseWatcher();
    watcher.onclose = function () {
      watcher = null;
      note('back reached the page: to Home');
      location.replace('/');
    };
    note('waiting for back');
  } else {
    note('no CloseWatcher in this browser: back goes Home only after a tap');
  }
  function yes(b) { return b ? 'yes' : 'no'; }
  var poking = null;
  function poke() {
    if (poking) return;   // the change still pending makes Chrome re-check
    var title = document.title, marked = title + '\u200b';
    poking = setTimeout(function () {
      poking = null;
      if (document.title === marked) document.title = title;
    }, 50);
    document.title = marked;
  }
  var HIDDEN = 'position:fixed;top:0;left:0;width:1px;height:1px;border:0;'
    + 'opacity:0;outline:none;pointer-events:none';
  function nudge(when) {
    var body = document.body, at = document.activeElement;
    if (!watcher || !body) return;
    var had = document.hasFocus();
    if (at && at !== body && at !== document.documentElement) {
      poke();
      note(when + ': focus ' + yes(had) + ', left on a ' + at.tagName.toLowerCase());
      return;
    }
    var frame = document.createElement('iframe'), spot = document.createElement('span');
    frame.tabIndex = spot.tabIndex = -1;
    frame.setAttribute('aria-hidden', 'true');
    frame.style.cssText = spot.style.cssText = HIDDEN;
    body.appendChild(frame);
    body.appendChild(spot);
    var inside = false, back = false;
    try {
      var doc = frame.contentDocument, x = doc.createElement('span');
      x.tabIndex = -1;
      doc.body.appendChild(x);
      x.focus({preventScroll: true});
      inside = doc.activeElement === x;
    } catch (e) {}
    try {
      spot.focus({preventScroll: true});
      back = document.activeElement === spot;
    } catch (e) {}
    body.removeChild(spot);
    body.removeChild(frame);
    poke();
    note(when + ': focus ' + yes(had) + ' -> ' + yes(document.hasFocus())
      + (inside ? '' : ', the hidden frame took no focus')
      + (back ? '' : ', the page took no focus'));
  }
  if (watcher) {
    document.addEventListener('DOMContentLoaded', function () { nudge('page ready'); });
    addEventListener('load', function () { nudge('page loaded'); });
    addEventListener('pageshow', function (e) { if (e.persisted) nudge('page back'); });
    [1000, 3000, 6000].forEach(function (ms) {
      setTimeout(function () { nudge('after ' + ms / 1000 + ' s'); }, ms);
    });
  }
  var taps = ['pointerup', 'click', 'keydown'];
  function homeUnderneath(e) {
    var activation = navigator.userActivation;
    if ((activation && !activation.isActive) || e.key === 'Escape') return;
    taps.forEach(function (t) { removeEventListener(t, homeUnderneath, true); });
    if (watcher) watcher.destroy();
    watcher = null;
    var here = location.pathname + location.search + location.hash;
    history.replaceState({phHome: 1}, '', '/');
    history.pushState(null, '', here);
    note('tapped: Home is now under this page in the history');
    addEventListener('popstate', function (e) {
      if (e.state && e.state.phHome) {
        leaving = true;
        note('back: to Home through the history');
        location.reload();
      }
    });
  }
  taps.forEach(function (t) { addEventListener(t, homeUnderneath, true); });
})();
</script>"""

# A green message that names the day something went to (ui.notify_day): a tap on
# it opens that day. The message is Quasar's own, so the tap is caught here.
_DAY_MESSAGE_SCRIPT = """<script>
document.addEventListener('click', function (e) {
  var note = e.target.closest && e.target.closest('.q-notification[data-ph-day]');
  if (note) location.href = '/today/' + note.getAttribute('data-ph-day');
});
</script>"""


def apply_theme(choice: str = "auto") -> str:
    """Style the page being built. ``choice`` is the Appearance setting:
    "light", "dark", or "auto" to follow the device. Returns the palette used."""
    name = choice if choice in PALETTES else (_device_scheme() or "light")
    try:
        ui.context.client.ph_scheme = name
    except Exception:
        pass
    palette = PALETTES[name]
    variables = "".join(f"--ph-{key}:{value};" for key, value in palette.items())
    ui.add_head_html(
        f'<meta name="color-scheme" content="{name}">'
        f'<meta name="theme-color" content="{palette["back-1"]}">'
        # use-credentials: the manifest sits behind the same sign-in as the app
        '<link rel="manifest" href="/manifest.webmanifest" '
        'crossorigin="use-credentials">'
        '<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">'
        '<meta name="mobile-web-app-capable" content="yes">'
        f'<link rel="stylesheet" href="{_FONTS}">')
    ui.add_head_html(_CONNECTION_SCRIPT)
    ui.add_head_html(BACK_HOME_SCRIPT)
    ui.add_head_html(_DAY_MESSAGE_SCRIPT)
    if choice not in PALETTES:
        ui.add_head_html(_SCHEME_SCRIPT.format(cookie=SCHEME_COOKIE, built=name))
    ui.add_css(f":root {{ {variables} }}\n" + _CSS)
    # Quasar's own colours need real values. Its "dark" is used for text all
    # over the app (``color=dark`` buttons), so it is the ink of the palette:
    # nearly black on light, nearly white on dark.
    ui.colors(primary=palette["primary"], secondary=palette["ink"],
              accent=palette["accent"], positive=palette["good"],
              negative=palette["warn"], dark=palette["ink"])
    ui.dark_mode(name == "dark")
    return name


# -----------------------------------------------------------------------------
# Back to the hub
# -----------------------------------------------------------------------------
def hub_url() -> str:
    """``HUB_URL`` if it is set, otherwise ``""``."""
    return os.environ.get("HUB_URL", "").strip().rstrip("/")


def _hub_script(port: str) -> str:
    """JavaScript that opens the hub, built from the address this app was opened
    with: on Cloud Run (``<service>-<project number>.<region>.run.app``) the hub
    is the ``hub`` service in the same project and region; anywhere else it is the
    same host on ``port``, which also works from a phone on the local network."""
    return (
        "(function () {"
        " var h = window.location.hostname;"
        " if (/\\.run\\.app$/.test(h)) {"
        " window.location.href = window.location.protocol + '//'"
        " + h.replace(/^.+?(?=-\\d+\\.)/, 'hub') + '/';"
        " } else {"
        f" window.location.href = window.location.protocol + '//' + h + ':{port}/';"
        " } })();")


def go_to_hub() -> None:
    """Open the hub in this window, from any page and however many pages deep
    (browser back only walks the history one page at a time).

    ``HUB_URL`` decides where it goes when it is set; otherwise see
    ``_hub_script`` (``HUB_PORT``, default 8000, is the local hub's port)."""
    url = hub_url()
    if url:
        ui.navigate.to(url)
        return
    port = os.environ.get("HUB_PORT", "8000").strip() or "8000"
    ui.run_javascript(_hub_script(port))


def hub_button() -> None:
    # color=None: otherwise Quasar's primary colour classes win over the style.
    ui.button(icon="apps", color=None, on_click=go_to_hub).props(
        "round flat").classes("ph-navdot ph-hub").style(
        f"background:{PRIMARY_SOFT};color:{PRIMARY}").tooltip(
        "Back to the hub").mark("hub-link")


# -----------------------------------------------------------------------------
# Nutrition page shell: rich calm backdrop, wordmark home, scattered icon nav
# -----------------------------------------------------------------------------
# (key, icon, url, label). The key is what a page passes as ``active``.
_NAV = [("home", "home", "/", "Home"), ("today", "wb_sunny", "/today", "Today"),
        ("foods", "photo_library", "/library", "Foods"),
        ("trends", "show_chart", "/trends", "Trends"),
        ("patterns", "insights", "/patterns", "Patterns"),
        ("leaderboards", "leaderboard", "/leaderboards", "Leaderboards"),
        ("goals", "flag", "/goals", "Goals"),
        ("health", "favorite", "/health", "Health"),
        ("experiments", "science", "/experiments", "Experiments"),
        ("settings", "settings", "/settings", "Settings")]
# The pages behind Health, each its own. The bars show Health lit on all of
# them, and ``health_switch`` at their top goes from one to the other.
HEALTH = [("sleep", "bedtime", "/sleep", "Sleep"),
          ("activities", "directions_run", "/activities", "Activities"),
          ("body", "monitor_heart", "/body", "Body"),
          ("weight", "monitor_weight", "/weight", "Weight"),
          ("alcohol", "wine_bar", "/alcohol", "Alcohol")]
# Phones get a bar at the bottom instead: four labelled tabs, and everything
# else (also the pages that are not in the top row) under "More".
_TABS = ["today", "foods", "patterns", "health"]
_MORE = [("home", "Home", "/"), ("show_chart", "Trends", "/trends"),
         ("event_note", "Weekly review", "/week"),
         ("calendar_month", "Month in review", "/month"),
         ("menu_book", "Diary", "/diary"),
         ("edit_calendar", "Plan a day", "/plan"),
         ("leaderboard", "Leaderboards", "/leaderboards"),
         ("compare_arrows", "Compare foods", "/compare"),
         ("flag", "Goals", "/goals"),
         ("science", "Experiments", "/experiments"),
         ("settings", "Settings", "/settings")]


def _bar_key(active: str) -> str:
    """The entry of the bars that a page belongs to."""
    return "health" if active in {key for key, *_ in HEALTH} else active


def health_switch(active: str) -> None:
    """The five health pages in one row, at the top of each of them."""
    with ui.element("nav").classes("ph-switch").props('aria-label="Health pages"'):
        for key, _icon, url, label in HEALTH:
            on = key == active
            ui.link(label, url).classes("on" if on else "").props(
                'aria-current="page"' if on else "").mark(f"switch-{key}")


def logo() -> None:
    """The app logo: the hearts badge (``logo.svg``, the same drawing as the
    app's icons) with the name right next to it."""
    with ui.element("div").classes("ph-logo").on(
            "click", lambda: ui.navigate.to("/")).mark("logo"):
        ui.html(_logo.svg(34, edge=LINE, scale=1.12)).classes("ph-logo-badge")
        ui.label(APP_NAME).classes("ph-display ph-logo-name")


@contextmanager
def page_shell(title: str, *, subtitle: str = "", active: str = "",
               show_title: bool = True):
    with ui.element("div").classes("ph-page"):
        with ui.element("div").classes("ph-top"):
            with ui.element("div").classes("ph-brand"):
                logo()
            nav_cluster(active)
            hub_button()
        tab_bar(active)
        with ui.element("div").classes("ph-content"):
            with ui.column().classes("w-full gap-5"):
                if active in {key for key, *_ in HEALTH}:
                    health_switch(active)
                if show_title and title:
                    with ui.column().classes("gap-0").style("margin-bottom:2px"):
                        ui.label(title).classes("ph-display text-4xl leading-none")
                        if subtitle:
                            ui.label(subtitle).classes("ph-muted text-sm").style(
                                "margin-top:6px")
                yield


def nav_cluster(active: str = "") -> None:
    """The round icon links at the top right, each with its name as a tooltip
    and for screen readers. Hidden on a phone, which has ``tab_bar``."""
    with ui.element("div").classes("ph-nav"):
        for key, icon, url, label in _NAV:
            on = key == _bar_key(active)
            b = ui.button(icon=icon, on_click=lambda u=url: ui.navigate.to(u)).props(
                f'round flat aria-label="{label}"').classes("ph-navdot").tooltip(label)
            if on:
                b.style(f"background:{PRIMARY_SOFT};color:{PRIMARY}")
            else:
                b.style(f"color:{MUTED}")


def tab_bar(active: str = "") -> None:
    """Phone navigation: a bar fixed to the bottom of the screen, under the
    thumb, with a label under every icon (see .ph-tabbar; shown below 600 px).
    Pages without a tab of their own light up "More"."""
    by_key = {key: (icon, url, label) for key, icon, url, label in _NAV}
    active = _bar_key(active)

    def tab(icon: str, label: str, on: bool, mark: str):
        el = ui.element("div").classes(f'ph-tab{" on" if on else ""}').props(
            'role="link" tabindex="0"').mark(mark)
        with el:
            ui.icon(icon)
            ui.label(label)
        return el

    with ui.element("nav").classes("ph-tabbar").props('aria-label="Pages"'):
        for key in _TABS:
            icon, url, label = by_key[key]
            tab(icon, label, key == active, f"tab-{key}").on(
                "click", lambda u=url: ui.navigate.to(u))
        with tab("more_horiz", "More", active not in _TABS, "tab-more"):
            with ui.menu().props('anchor="top right" self="bottom right"'):
                for icon, label, url in _MORE:
                    with ui.menu_item(on_click=lambda u=url: ui.navigate.to(u)):
                        with ui.row().classes("items-center gap-3 no-wrap"):
                            ui.icon(icon).classes("text-xl").style(f"color:{PRIMARY}")
                            ui.label(label)


# -----------------------------------------------------------------------------
# Building blocks
# -----------------------------------------------------------------------------
@contextmanager
def card(*, pad: int = 20, cls: str = ""):
    with ui.element("div").classes(f"ph-card {cls}").style(f"padding:{pad}px"):
        yield


@contextmanager
def link_card(url: str, *, pad: int = 20, cls: str = "", accent: str = PRIMARY,
              span: str = "", mark: str = ""):
    """A card that navigates on click, with a hover arrow affordance."""
    style = f"padding:{pad}px;{span}"
    el = ui.element("div").classes(f"ph-card ph-lift ph-link {cls}").style(
        style).on("click", lambda: ui.navigate.to(url))
    if mark:
        el.mark(mark)
    with el:
        ui.icon("arrow_outward").classes("ph-arrow").style(f"color:{accent}")
        yield


@contextmanager
def click_card(on_click, *, pad: int = 20, cls: str = "", accent: str = PRIMARY,
               icon: str = "arrow_outward", mark: str = ""):
    """Like ``link_card``, but runs a callback (e.g. opening a dialog) instead
    of navigating to a URL."""
    el = ui.element("div").classes(f"ph-card ph-lift ph-link {cls}").style(
        f"padding:{pad}px").on("click", on_click)
    if mark:
        el.mark(mark)
    with el:
        ui.icon(icon).classes("ph-arrow").style(f"color:{accent}")
        yield


def tile(title: str, icon: str, on_click, *, sub: str = "",
         bg: str = SURFACE, fg: str = INK, icon_color: str | None = None):
    """A large action tile. By default a quiet card with the icon in the
    primary colour; give ``bg``/``fg`` for the one action that leads."""
    quiet = bg == SURFACE
    b = ui.button(on_click=on_click, color=None).props("unelevated no-caps").classes(
        "ph-tile").style(f"background:{bg};color:{fg};min-height:150px"
                         + (f";border:1px solid {LINE}" if quiet else ""))
    with b:
        with ui.column().classes("items-start justify-between h-full w-full gap-3"):
            ui.icon(icon).classes("text-4xl").style(
                f"color:{icon_color or (PRIMARY if quiet else fg)}")
            with ui.column().classes("gap-0 items-start"):
                ui.label(title).classes("text-xl font-semibold leading-tight")
                if sub:
                    ui.label(sub).classes("text-sm").style("opacity:.85")
    return b


def big_button(title: str, icon: str, on_click, *, sub: str = "",
               bg: str = SURFACE, fg: str = INK, icon_color: str | None = None):
    # color=None: ui.button() defaults to Quasar's "primary" color, which
    # adds a bg-primary class that overrides bg/fg below regardless of what
    # the caller asked for — pin it off so the requested colors actually
    # show up.
    b = ui.button(on_click=on_click, color=None).props("unelevated no-caps").classes(
        "ph-big").style(f"background:{bg};color:{fg}")
    with b:
        with ui.row().classes("items-center gap-4 w-full no-wrap"):
            ui.icon(icon).classes("text-3xl").style(f"color:{icon_color or fg}")
            with ui.column().classes("gap-0 items-start"):
                ui.label(title).classes("text-lg font-semibold leading-tight")
                if sub:
                    ui.label(sub).classes("text-xs").style("opacity:.7")
    return b


@contextmanager
def auto_grid(min_px: int = 260, gap: int = 18):
    with ui.element("div").classes("ph-grid w-full").style(
            f"grid-template-columns:repeat(auto-fit,minmax({min_px}px,1fr));gap:{gap}px"):
        yield


# -----------------------------------------------------------------------------
# Charts
# -----------------------------------------------------------------------------
class Chart(ui.echart):
    """``ui.echart`` whose options may use the palette variables (theme.INK,
    theme.SURFACE, theme.rgba(theme.LINE, .5), ...) like any other style. A
    canvas can't read CSS variables, so they are replaced by the real colours
    of the page's palette before the options go to the browser."""

    def __init__(self, options: dict, *args, **kwargs) -> None:
        super().__init__(resolve(options), *args, **kwargs)

    def update(self) -> None:
        # resolve() may assign into the options, which calls update() again
        if not getattr(self, "_resolving", False):
            self._resolving = True
            try:
                resolve(self.options)
            finally:
                self._resolving = False
        super().update()


# Every chart in the app is made with ``ui.echart(...)``; from here on that
# is ``Chart``. (theme is imported by every module that draws anything.)
ui.echart = Chart


# -----------------------------------------------------------------------------
# Buttons and photos that say what they are
# -----------------------------------------------------------------------------
# What a screen reader says for a button that is only an icon. A button built
# with its own ``aria-label`` in ``.props(...)`` keeps that one.
ICON_LABELS = {
    "close": "Close", "arrow_back_ios_new": "Back", "arrow_back": "Back",
    "chevron_left": "Previous", "chevron_right": "Next",
    "remove": "Less", "add": "More", "delete": "Delete",
    "calendar_month": "Pick a day", "tune": "Adjust", "link": "Use this link",
    "swap_horiz": "Swap", "apps": "All apps", "more_vert": "More actions",
    "drive_file_move": "Move to another day",
    "content_copy": "Copy to another day", "edit": "Edit", "search": "Search",
}


class Button(ui.button):
    """``ui.button`` that gives an icon-only button a spoken name."""

    def __init__(self, text: str = "", *args, **kwargs) -> None:
        super().__init__(text, *args, **kwargs)
        icon = kwargs.get("icon")
        if not text and icon:
            self.props["aria-label"] = ICON_LABELS.get(
                icon, icon.replace("_", " ").capitalize())


class Image(ui.image):
    """``ui.image`` with an (empty) alt text by default: the food photos sit
    next to the food's name, so a screen reader should skip them rather than
    read out a file name. Pass ``.props('alt="..."')`` where a photo stands
    alone."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.props["alt"] = ""


ui.button = Button
ui.image = Image
