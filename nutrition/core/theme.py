"""Visual identity + layout for the nutrition app.

Nutrition uses ``page_shell`` — a rich but calm green backdrop, no menu rail;
you navigate by clicking the visuals (see ``link_card``), with a small cluster
of scattered icons as backup (``nav_cluster``).

Every page also has a button back to the hub (``hub_button``); see ``go_to_hub``
for where it goes.
"""
from __future__ import annotations

import os
from contextlib import contextmanager

from nicegui import ui

# --- palette -----------------------------------------------------------------
INK = "#1c2321"
PAPER = "#f2f6f0"
SURFACE = "#ffffff"
PRIMARY = "#1f6f5c"
PRIMARY_DEEP = "#175544"
PRIMARY_SOFT = "#e3efe9"
ACCENT = "#e08a3c"
BLUE = "#2d7dd2"
PURPLE = "#7768ae"
BERRY = "#c65b7c"
MUTED = "#6b7671"
LINE = "#e2e8de"
GOOD = "#2f8f5b"
GOOD_LIGHT = "#7fb96b"
WARN = "#c9603f"
CAUTION = "#c9b427"
ON_CAUTION = "#1c2321"   # text on a CAUTION background (white is unreadable on yellow)

def rgba(hex_color: str, alpha: float) -> str:
    """``#1f6f5c`` -> ``rgba(31,111,92,alpha)``, for translucent fills over
    arbitrary backgrounds (chart bands, overlays) that a flat hex can't do."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


_FONTS = (
    "https://fonts.googleapis.com/css2?"
    "family=Fraunces:opsz,wght@9..144,500;9..144,600;9..144,700&"
    "family=Inter:wght@400;500;600;700&"
    "family=IBM+Plex+Mono:wght@500;600&display=swap"
)

_CSS = f"""
:root {{
  --ph-ink:{INK}; --ph-paper:{PAPER}; --ph-surface:{SURFACE};
  --ph-primary:{PRIMARY}; --ph-accent:{ACCENT}; --ph-muted:{MUTED}; --ph-line:{LINE};
}}
html, body {{ background:var(--ph-paper); color:var(--ph-ink);
  font-family:'Inter',system-ui,sans-serif; }}
.nicegui-content {{ padding:0 !important; gap:0 !important; max-width:none !important; }}
.q-page {{ background:transparent; }}
.ph-display {{ font-family:'Fraunces',Georgia,serif; letter-spacing:-.02em; }}
.ph-num {{ font-family:'IBM Plex Mono',monospace; font-variant-numeric:tabular-nums; }}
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
.ph-clamp2 {{ display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical;
  overflow:hidden; overflow-wrap:anywhere; }}

/* rich, calm nutrition backdrop */
.ph-page {{ min-height:100vh; width:100%; overflow-x:clip;
  background:
    radial-gradient(1000px 560px at 10% -10%, #e6f2ea 0%, transparent 55%),
    radial-gradient(860px 520px at 104% -4%, #fceede 0%, transparent 52%),
    radial-gradient(760px 760px at 88% 116%, #e7f1e6 0%, transparent 55%),
    linear-gradient(180deg, #f3f7f1 0%, #eef3ec 100%);
}}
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
.ph-logo-badge {{ width:36px; height:36px; border-radius:12px; flex:0 0 auto;
  display:flex; align-items:center; justify-content:center; color:#fff;
  background:linear-gradient(135deg,#f0a35a 0%,{ACCENT} 100%);
  box-shadow:0 3px 10px rgba(224,138,60,.35); }}
.ph-logo-name {{ font-size:1.4rem; line-height:1; white-space:nowrap; }}
.ph-nav {{ display:flex; flex-wrap:wrap; align-items:center; gap:6px; }}

/* cards + tiles */
.ph-card {{ background:var(--ph-surface); border:1px solid var(--ph-line);
  border-radius:24px; box-shadow:0 4px 18px rgba(28,45,38,.05); }}
.ph-lift {{ transition:transform .18s ease, box-shadow .18s ease; }}
.ph-lift:hover {{ transform:translateY(-4px);
  box-shadow:0 16px 34px rgba(28,45,38,.13); }}

/* diegetic link cards — the visual IS the button */
.ph-link {{ position:relative; cursor:pointer; }}
.ph-link .ph-arrow {{ position:absolute; top:14px; right:16px; opacity:0;
  transition:opacity .18s ease, transform .18s ease; }}
.ph-link:hover .ph-arrow {{ opacity:.85; transform:translate(2px,-2px); }}
.ph-link .ph-echart {{ pointer-events:none; }}

/* scattered round icon nav */
.ph-navdot {{ width:44px; height:44px; border-radius:50%; }}

/* phone navigation: a labelled bar at the bottom (theme.tab_bar) */
.ph-tabbar {{ display:none; }}
@media (max-width:599px) {{
  .ph-nav {{ display:none !important; }}
  .ph-tabbar {{ display:flex; position:fixed; left:0; right:0; bottom:0; z-index:2000;
    background:var(--ph-surface); border-top:1px solid var(--ph-line);
    padding:4px 6px calc(4px + env(safe-area-inset-bottom));
    box-shadow:0 -4px 18px rgba(28,45,38,.06); }}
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

.ph-big {{ border-radius:18px !important; padding:15px 20px !important;
  box-shadow:none !important; }}
.ph-tile {{ border-radius:24px !important; padding:22px !important;
  box-shadow:0 6px 20px rgba(28,45,38,.08) !important;
  transition:transform .16s ease, box-shadow .16s ease; }}
.ph-tile:hover {{ transform:translateY(-4px);
  box-shadow:0 16px 32px rgba(28,45,38,.16) !important; }}
.ph-big .q-btn__content, .ph-tile .q-btn__content {{ width:100%; }}
.q-btn {{ text-transform:none; }}

.ph-grid {{ display:grid; gap:18px;
  grid-template-columns:repeat(auto-fit, minmax(260px, 1fr)); }}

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
    -webkit-overflow-scrolling:touch; scrollbar-width:none; padding:2px 0; }}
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


def apply_theme() -> None:
    ui.add_head_html(f'<link rel="stylesheet" href="{_FONTS}">')
    ui.add_css(_CSS)
    ui.colors(primary=PRIMARY, secondary=INK, accent=ACCENT,
              positive=GOOD, negative=WARN, dark=INK)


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
        "round flat").classes("ph-navdot").style(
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
        ("alcohol", "wine_bar", "/alcohol", "Alcohol"),
        ("settings", "settings", "/settings", "Settings")]
# Phones get a bar at the bottom instead: four labelled tabs, and everything
# else (also the pages that are not in the top row) under "More".
_TABS = ["today", "foods", "patterns", "trends"]
_MORE = [("home", "Home", "/"), ("menu_book", "Diary", "/diary"),
         ("edit_calendar", "Plan a day", "/plan"),
         ("leaderboard", "Leaderboards", "/leaderboards"),
         ("compare_arrows", "Compare foods", "/compare"),
         ("flag", "Goals", "/goals"), ("wine_bar", "Alcohol", "/alcohol"),
         ("settings", "Settings", "/settings")]


def logo() -> None:
    """The app logo: a rounded icon badge with the name right next to it."""
    with ui.element("div").classes("ph-logo").on(
            "click", lambda: ui.navigate.to("/")).mark("logo"):
        with ui.element("div").classes("ph-logo-badge"):
            ui.icon("restaurant").classes("text-xl")
        ui.label("Nutrition").classes("ph-display ph-logo-name")


@contextmanager
def page_shell(title: str, *, subtitle: str = "", active: str = "",
               show_title: bool = True):
    with ui.element("div").classes("ph-page"):
        with ui.element("div").classes("ph-top"):
            with ui.element("div").classes("ph-brand"):
                hub_button()
                logo()
            nav_cluster(active)
        tab_bar(active)
        with ui.element("div").classes("ph-content"):
            with ui.column().classes("w-full gap-5"):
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
            on = key == active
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
         bg: str = PRIMARY, fg: str = "white"):
    b = ui.button(on_click=on_click).props("unelevated no-caps").classes(
        "ph-tile").style(f"background:{bg};color:{fg};min-height:150px")
    with b:
        with ui.column().classes("items-start justify-between h-full w-full gap-3"):
            ui.icon(icon).classes("text-4xl")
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
