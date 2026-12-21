"""Look and feel: a light, monochrome desktop style with white rounded cards on soft grey,
big bold numbers, dark pill buttons, muted grey charts and small status badges.

All text that comes from data or a model is escaped before it goes into HTML.
"""

from __future__ import annotations

from html import escape
from typing import Any

INK = "#15161a"
MUTED = "#8b8fa3"
BLUE = "#3b4ff0"
BLUE_SOFT = "#8e9bff"
RED = "#ef4b4b"
GREEN = "#22c55e"
BAR_GREY = "#d8dae3"
CANVAS = "#eceef5"

# Clean report dashboard: a white side menu, a blue gradient hero tile, white KPI tiles with green or
# red change badges, ring gauges, grouped bars and bubbles. Headings and big numbers in a book
# serif, everything else in Inter.
CSS = f"""
<style>
:root {{
  --ink: {INK}; --muted: {MUTED}; --blue: {BLUE}; --blue-soft: {BLUE_SOFT}; --red: {RED}; --green: {GREEN};
  --canvas: {CANVAS}; --radius: 22px;
  --shadow: 0 1px 2px rgba(20,24,60,.04), 0 8px 24px rgba(20,24,60,.06);
}}
html, body, [class*="css"], .stApp {{
  font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}}
.serif, .title-xl, .kpi-value, .wb-action, .big, .page-title, h1, h2, h3 {{
  font-family: "Source Serif 4", "Iowan Old Style", Georgia, serif !important;
}}
.stApp {{ background: var(--canvas); }}
.block-container {{ max-width: 1500px; padding: 1.7rem 2rem 4rem 270px; }}
header[data-testid="stHeader"] {{ background: transparent; height: 0; }}
div[data-testid="stSidebarCollapsedControl"], section[data-testid="stSidebar"] {{ display: none; }}
#MainMenu, footer {{ visibility: hidden; }}

/* side menu */
.side {{ position: fixed; left: 18px; top: 18px; bottom: 18px; width: 220px; z-index: 999990; background: #fff;
  border-radius: 24px; box-shadow: var(--shadow); padding: 22px 16px; display: flex; flex-direction: column; overflow-y: auto; }}
.side .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 16px; color: var(--ink); margin: 0 6px 22px; }}
.side .brand i {{ width: 32px; height: 32px; border-radius: 10px; background: var(--blue); display: flex; align-items: center; justify-content: center; }}
.side .sec {{ color: #a3a7b7; font-size: 11px; font-weight: 600; letter-spacing: .06em; margin: 14px 8px 6px; }}
.side a {{ display: flex; align-items: center; gap: 12px; padding: 10px 12px; border-radius: 12px; color: #3d4152 !important;
  text-decoration: none !important; font-size: 14px; font-weight: 500; }}
.side a:hover {{ background: #f3f4f9; }}
.side a.on {{ background: var(--blue); color: #fff !important; box-shadow: 0 8px 18px rgba(59,79,240,.3); }}
.side a.on svg {{ stroke: #fff; }}
.side a .n {{ margin-left: auto; font-size: 11px; color: #a3a7b7; }}
.side a .n.warn {{ color: var(--red); font-weight: 600; }}
.side .promo {{ margin-top: auto; background: var(--ink); color: #fff; border-radius: 20px; padding: 18px 16px; position: relative; overflow: hidden; }}
.side .promo b {{ font-family: "Source Serif 4", Georgia, serif; font-size: 20px; font-weight: 600; display: block; margin: 8px 0 4px; }}
.side .promo p {{ color: #a3a7b7; font-size: 12px; margin: 0 0 12px; line-height: 1.45; }}
.side .promo span.btn {{ display: block; text-align: center; background: var(--blue); color: #fff; border-radius: 12px; padding: 9px; font-size: 13px; font-weight: 600; }}
.side .promo .dot {{ display: inline-flex; align-items: center; gap: 6px; font-size: 11px; color: #c8ccda; }}
.side .promo .dot::before {{ content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--green); }}
.side .promo .dot.off::before {{ background: #8b8fa3; }}

/* header */
.page-title {{ font-size: 32px; font-weight: 600; color: var(--ink); line-height: 1.15; }}
.eyebrow {{ color: var(--muted); font-size: 13px; font-weight: 500; }}

/* cards */
.w, div[class*="st-key-card"] {{ background: #fff !important; border: none !important; border-radius: var(--radius) !important;
  box-shadow: var(--shadow); padding: 20px 22px !important; box-sizing: border-box; }}
.w {{ position: relative; overflow: hidden; }}
.w.blue {{ background: linear-gradient(140deg, #5b6bff 0%, {BLUE} 55%, #2c3bd6 100%) !important; color: #fff;
  box-shadow: 0 16px 34px rgba(59,79,240,.35); }}
.w .k, .wk {{ color: var(--muted); font-size: 13px; font-weight: 500; }}
.w.blue .k {{ color: rgba(255,255,255,.85); }}
.w .title {{ font-family: "Source Serif 4", Georgia, serif; font-size: 20px; font-weight: 600; color: var(--ink); }}
.w .sub {{ color: var(--muted); font-size: 12px; margin-top: 2px; }}
.w .top {{ display: flex; align-items: flex-start; justify-content: space-between; }}
.ico {{ width: 40px; height: 40px; border-radius: 12px; background: #f3f4f9; display: flex; align-items: center; justify-content: center; }}
.w.blue .ico {{ background: rgba(255,255,255,.95); }}
.kv {{ display: flex; align-items: flex-end; gap: 10px; margin-top: 4px; }}
.big {{ font-size: 34px; font-weight: 600; letter-spacing: -.01em; line-height: 1.05; color: var(--ink); white-space: nowrap; }}
.w.blue .big {{ color: #fff; }}
.kv .vs {{ font-size: 12px; color: var(--muted); line-height: 1.3; max-width: 120px; padding-bottom: 3px; }}
.w.blue .kv .vs {{ color: rgba(255,255,255,.8); }}
.chg {{ display: inline-flex; align-items: center; border-radius: 999px; padding: 3px 9px; font-size: 11px; font-weight: 700; }}
.chg.up {{ background: #c9f7d8; color: #13803d; }}
.chg.down {{ background: var(--red); color: #fff; }}
.chg.flat {{ background: #eef0f6; color: #5b5f72; }}
.select-pill {{ border: 1px solid #e3e5ee; border-radius: 999px; padding: 5px 12px; font-size: 12px; color: #3d4152; }}

/* concentric rings and their legend */
.rings {{ display: flex; justify-content: center; margin: 8px 0 6px; position: relative; }}
.rings .mid {{ position: absolute; left: 58%; top: 50%; transform: translate(-50%, -50%); }}
.rings .mid b {{ font-family: "Source Serif 4", Georgia, serif; font-size: 30px; font-weight: 600; display: block; color: var(--ink); }}
.rings .mid span {{ font-size: 12px; color: var(--muted); }}
.lrow {{ display: grid; grid-template-columns: 20px 1fr auto auto; gap: 10px; align-items: center; font-size: 14px; margin: 9px 0; color: #2b2e3a; }}
.lrow i {{ width: 10px; height: 10px; border-radius: 50%; }}
.lrow b {{ font-weight: 600; }}

/* bubbles and bars */
.bubbles {{ position: relative; height: 170px; }}
.bubbles span {{ position: absolute; border-radius: 50%; display: flex; align-items: center; justify-content: center; color: #fff;
  font-weight: 700; font-size: 13px; border: 3px solid #fff; box-shadow: 0 8px 18px rgba(59,79,240,.18); }}
.brow {{ display: grid; grid-template-columns: 1fr; gap: 4px; margin: 10px 0; font-size: 13px; color: #2b2e3a; font-weight: 500; }}
.brow .t {{ height: 5px; background: #eef0f6; border-radius: 99px; overflow: hidden; }}
.brow .t i {{ display: block; height: 100%; background: var(--blue); border-radius: 99px; }}
.caveat {{ color: var(--red); font-size: 12px; font-weight: 600; margin-top: 10px; line-height: 1.4; }}

/* agent activity dots */
.dots {{ display: grid; grid-template-columns: repeat(auto-fill, 34px); gap: 8px; margin: 14px 0 12px; }}
.dots span {{ width: 34px; height: 34px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 600; background: #eef0f6; color: #8b8fa3; }}
.dots span.find {{ background: var(--blue); color: #fff; }}
.dots span.warn {{ background: #fff; border: 1.5px solid var(--red); color: var(--red); }}
.dots span.qa {{ background: #fff; border: 1.5px solid var(--blue); color: var(--blue); }}
.dlegend {{ display: flex; gap: 14px; font-size: 11px; color: var(--muted); }}
.dlegend i {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 5px; background: #eef0f6; }}
.dlegend i.find {{ background: var(--blue); }} .dlegend i.warn {{ border: 1.5px solid var(--red); background: #fff; }}
.dlegend i.qa {{ border: 1.5px solid var(--blue); background: #fff; }}
a.btn-link {{ display: inline-flex; align-items: center; gap: 8px; background: var(--blue); color: #fff !important; text-decoration: none !important;
  border-radius: 12px; padding: 9px 16px; font-weight: 600; font-size: 13px; box-shadow: 0 8px 18px rgba(59,79,240,.25); }}
a.round-link {{ width: 42px; height: 42px; border-radius: 50%; background: #fff; box-shadow: var(--shadow); display: flex;
  align-items: center; justify-content: center; }}

/* keyed cards with widgets */
div[class*="st-key-card"] div[data-baseweb="select"] > div {{ border-radius: 999px !important; border: 1px solid #e3e5ee !important;
  background: #fff !important; min-height: 34px; }}
div[class*="st-key-card"] div[data-baseweb="select"] span {{ font-size: 13px; }}

/* round icon buttons */
div[class*="st-key-round"] button {{ width: 42px !important; height: 42px !important; min-height: 42px !important; padding: 0 !important;
  border-radius: 50% !important; background: #fff !important; border: none !important; box-shadow: var(--shadow) !important; }}
div[class*="st-key-round"] button, div[class*="st-key-round"] button p, div[class*="st-key-round"] button span {{ color: var(--ink) !important; }}
div[class*="st-key-round"] div[data-testid="stPopover"] > div > button {{ background: #fff !important; width: 42px !important;
  height: 42px !important; padding: 0 !important; }}
div[class*="st-key-round"] div[data-testid="stPopover"] button > div > div[aria-hidden="true"] {{ display: none; }}

/* chips and badges */
.row {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; }}
.title-xl {{ font-size: 38px; font-weight: 600; color: var(--ink); line-height: 1.1; margin: 6px 0 4px; }}
.subtitle {{ color: var(--muted); font-size: 15px; }}
.kpi-value {{ font-size: 34px; font-weight: 600; color: var(--ink); }}
.kpi-sub {{ color: var(--muted); font-size: 12px; }}
.chips {{ display: flex; gap: 8px; flex-wrap: wrap; margin: 12px 0 4px; }}
.chip {{ background: #f3f4f9; color: #3d4152; border-radius: 999px; padding: 6px 14px; font-size: 13px; font-weight: 600; }}
.badge {{ display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 5px 12px;
  font-size: 12px; font-weight: 600; white-space: nowrap; }}
.badge.good {{ background: #c9f7d8; color: #13803d; }}
.badge.warn {{ background: #ffe3e3; color: #c42b2b; }}
.badge.info {{ background: #fff; color: #3d4152; box-shadow: var(--shadow); }}
.badge.dark {{ background: var(--ink); color: #fff; }}
.badge .dot {{ width: 7px; height: 7px; border-radius: 50%; background: currentColor; }}

/* column health */
.health {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(112px, 1fr)); gap: 8px; margin-top: 14px; }}
.pill {{ border-radius: 12px; padding: 9px 10px; font-size: 12px; font-weight: 600; text-align: center;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.pill.clean {{ background: #eef0f6; color: #3d4152; }}
.pill.fixed {{ background: var(--blue); color: #fff; }}
.pill.flag {{ background: #fff; color: #3d4152; border: 1.5px dashed #c9cde0; }}
.legend {{ display: flex; gap: 16px; color: var(--muted); font-size: 12px; margin-top: 12px; }}
.legend span::before {{ content: ""; display: inline-block; width: 12px; height: 12px; border-radius: 4px;
  margin-right: 6px; vertical-align: -2px; }}
.legend .l-clean::before {{ background: #eef0f6; }}
.legend .l-fixed::before {{ background: var(--blue); }}
.legend .l-flag::before {{ border: 1.5px dashed #c9cde0; }}

/* whiteboard */
.wb-head {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
.wb-num {{ color: var(--muted); font-size: 13px; font-weight: 600; }}
.wb-action {{ font-size: 18px; font-weight: 600; color: var(--ink); margin: 8px 0 2px; }}
.wb-why {{ color: #666a7a; font-size: 14px; }}
.wb-detail {{ color: #3d4152; font-size: 14px; margin-top: 6px; }}

/* buttons */
.stButton > button, div[data-testid="stDownloadButton"] > button, div[data-testid="stPopover"] > div > button,
button[data-testid="stBaseButton-secondary"], button[data-testid="stBaseButton-primary"] {{
  background: var(--blue) !important; color: #fff !important; border: none !important; border-radius: 12px !important;
  padding: 10px 20px !important; font-weight: 600 !important; box-shadow: 0 8px 18px rgba(59,79,240,.25);
}}
.stButton > button:hover, div[data-testid="stDownloadButton"] > button:hover {{ background: #2f42dc !important; }}
.stButton > button p, div[data-testid="stDownloadButton"] > button p {{ color: #fff !important; }}

/* tabs */
div[data-testid="stTabs"] [role="tablist"] {{ background: #fff; border-radius: 14px; padding: 4px; gap: 4px; width: fit-content;
  border: none !important; box-shadow: var(--shadow) !important; }}
div[data-testid="stTabs"] [role="tab"] {{ border-radius: 10px !important; padding: 8px 18px !important; height: auto !important; border: none !important; }}
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] {{ background: var(--blue) !important; }}
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] p, div[data-testid="stTabs"] [role="tab"][aria-selected="true"] span {{ color: #fff !important; }}
div[data-testid="stTabs"] [role="tab"] p {{ font-weight: 600; font-size: 14px; }}
div[data-testid="stTabs"] [role="tablist"]::after, div[data-testid="stTabs"] [role="tab"]::after {{ display: none !important; }}
div[data-baseweb="tab-highlight"], div[data-baseweb="tab-border"], div[data-testid="stTabs"] .react-aria-SelectionIndicator {{ display: none !important; }}

/* uploader, chat, inputs */
section[data-testid="stFileUploaderDropzone"] {{ background: #f6f7fb; border: 1.5px dashed #c9cde0; border-radius: 16px; }}
div[data-testid="stChatMessage"] {{ background: #fff; border-radius: 18px; padding: 14px 18px; box-shadow: var(--shadow); }}
div[data-testid="stChatInput"] > div {{ border-radius: 14px !important; }}
div[data-testid="stExpander"] details {{ border-radius: 14px; border-color: #e3e5ee; }}
div[data-testid="stDataFrame"] {{ border-radius: 14px; overflow: hidden; }}
h1, h2, h3 {{ letter-spacing: -.01em; }}
</style>
"""

# Small line icons (24px grid), drawn with the current stroke colour.
ICONS = {
    "grid": '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    "chat": '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>',
    "chart": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "board": '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h6M9 16h4"/>',
    "table": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 4v16"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "broom": '<path d="M14 4 10 12"/><path d="M6 13h8l2 7H4z"/>',
    "shield": '<path d="M12 3 4 6v6c0 4.5 3.4 8 8 9 4.6-1 8-4.5 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
    "bars": '<path d="M6 20V12M12 20V6M18 20v-5"/>',
    "bulb": '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0 0 12 3z"/>',
    "dollar": '<path d="M12 2v20M17 6H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
    "rows": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "flag": '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    "cactus": '<path d="M12 21V5a2 2 0 0 1 4 0v8"/><path d="M12 21V9"/><path d="M12 14H9a2 2 0 0 1-2-2V9"/><path d="M16 11h1a2 2 0 0 0 2-2V8"/><path d="M8 21h8"/>',
}


def icon(name: str, color: str = "#3d4152", size: int = 18) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round">{ICONS.get(name, "")}</svg>')


def badge(text: str, tone: str = "info", dot: bool = False) -> str:
    return f'<span class="badge {tone}">{"<span class=dot></span>" if dot else ""}{escape(str(text))}</span>'


def chips(items: list[str]) -> str:
    return '<div class="chips">' + "".join(f'<span class="chip">{escape(i)}</span>' for i in items) + "</div>"


def side_menu(active: str, agents: list[tuple[str, str, int, int]], status: tuple[str, str, bool]) -> str:
    """The white side menu. agents: (name, icon, notes, warnings). status: (title, text, live)."""
    def link(key, ic, label, extra=""):
        on = key == active
        return (f'<a href="#{key}" target="_self" class="{"on" if on else ""}">'
                f'{icon(ic, "#ffffff" if on else "#3d4152")}{escape(label)}{extra}</a>')
    menu = (link("overview", "grid", "Overview") + link("workspace", "chat", "Ask")
            + link("workspace", "chart", "Charts") + link("activity", "board", "Whiteboard")
            + link("workspace", "table", "Data"))
    ag = "".join(link("activity", ic, name, f'<span class="n{" warn" if warn else ""}">{warn or n}</span>')
                 for name, ic, n, warn in agents)
    title, text, live = status
    return (f'<div class="side"><div class="brand"><i>{icon("cactus", "#ffffff", 18)}</i>Cactus Analytics</div>'
            f'<div class="sec">MENU</div>{menu}'
            + (f'<div class="sec">AGENTS</div>{ag}' if agents else "")
            + f'<div class="promo"><span class="dot{"" if live else " off"}">{escape(title)}</span>'
              f'<b>{"Claude agents" if live and "Claude" in title else "Go further"}</b><p>{escape(text)}</p>'
              f'<span class="btn">Add a key in .env</span></div></div>')


def ring(pct: float, top: str, bottom: str = "", size: int = 74, track: str = "#eef0f6",
         color: str = BLUE, width: int = 6) -> str:
    """A progress ring with a short value in the middle."""
    r = (size - width) / 2 - 1
    circ = 2 * 3.14159 * r
    done = max(0.0, min(1.0, pct)) * circ
    c = size / 2
    return (f'<div class="ring" style="position:relative;display:inline-flex;align-items:center;justify-content:center">'
            f'<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}">'
            f'<circle cx="{c}" cy="{c}" r="{r:.1f}" fill="none" stroke="{track}" stroke-width="{width}"/>'
            f'<circle cx="{c}" cy="{c}" r="{r:.1f}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" '
            f'stroke-dasharray="{done:.1f} {circ:.1f}" transform="rotate(-90 {c} {c})"/></svg>'
            f'<div style="position:absolute;text-align:center"><b class="serif">{escape(top)}</b><br>'
            f'<span style="font-size:10px;color:{MUTED}">{escape(bottom)}</span></div></div>')


def arcs(values: list[tuple[float, str]], size: int = 230, width: int = 13, gap: int = 7) -> str:
    """Concentric open arcs (270 degrees), outermost first. values: (fraction 0-1, colour)."""
    c = size / 2
    out = []
    for i, (pct, color) in enumerate(values):
        r = c - width / 2 - i * (width + gap)
        if r <= width:
            break
        full = 2 * 3.14159 * r * 0.75
        done = max(0.0, min(1.0, pct)) * full
        circ = 2 * 3.14159 * r
        out.append(f'<circle cx="{c}" cy="{c}" r="{r:.1f}" fill="none" stroke="{BAR_GREY}" stroke-width="{width}" '
                   f'stroke-linecap="round" stroke-dasharray="{full:.1f} {circ:.1f}" transform="rotate(90 {c} {c})"/>')
        out.append(f'<circle cx="{c}" cy="{c}" r="{r:.1f}" fill="none" stroke="{color}" stroke-width="{width}" '
                   f'stroke-linecap="round" stroke-dasharray="{done:.1f} {circ:.1f}" transform="rotate(90 {c} {c})"/>')
    return f'<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}">{"".join(out)}</svg>'


def change(pct: float | None) -> str:
    """A green or red change badge such as +2.1% or -3.4%."""
    if pct is None:
        return ""
    cls = "up" if pct > 0.05 else "down" if pct < -0.05 else "flat"
    return f'<span class="chg {cls}">{pct:+.1f}%</span>'


def kpi(value: str, label: str, icon: str = "", sub: str = "") -> str:
    return (f'<div class="card center"><div class="kpi-icon">{escape(icon)}</div>'
            f'<div class="kpi-value">{escape(value)}</div><div class="kpi-label">{escape(label)}</div>'
            + (f'<div class="kpi-sub">{escape(sub)}</div>' if sub else "") + "</div>")


def health(columns: list[tuple[str, str, str]]) -> str:
    """columns: (name, state, tooltip) with state in clean | fixed | flag."""
    pills = "".join(f'<div class="pill {state}" title="{escape(tip)}">{escape(name)}</div>'
                    for name, state, tip in columns)
    legend = ('<div class="legend"><span class="l-clean">clean as uploaded</span>'
              '<span class="l-fixed">fixed by the agents</span><span class="l-flag">values excluded or flagged</span></div>')
    return f'<div class="health">{pills}</div>{legend}'


def money_like(col: str) -> bool:
    import re
    return bool(re.search(r"zar|rand|revenue|sales|amount|price|cost|income|turnover|value|spend", col, re.I))


def fmt_value(v: Any, col: str = "") -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if money_like(col):
        return f"R{f:,.2f}"
    return f"{f:,.0f}" if f.is_integer() else f"{f:,.2f}"
