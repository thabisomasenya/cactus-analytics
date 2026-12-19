"""Look and feel: a light, monochrome desktop style with white rounded cards on soft grey,
big bold numbers, dark pill buttons, muted grey charts and small status badges.

All text that comes from data or a model is escaped before it goes into HTML.
"""

from __future__ import annotations

from html import escape
from typing import Any

INK = "#1c1c1e"
DARK2 = "#2c2c2e"
MUTED = "#8a8a8e"
LIME = "#c8f03c"
ORANGE = "#ff5b24"
CANVAS = "#e9e9eb"

# A widget-grid look: a bento grid of white and near-black rounded tiles on soft grey, a slim icon
# rail, lime and orange-red accents used sparingly, big numbers with small units, ring gauges and
# bar meters. Headings and big numbers in a book serif, everything else in Inter.
CSS = f"""
<style>
:root {{
  --ink: {INK}; --dark2: {DARK2}; --muted: {MUTED}; --lime: {LIME}; --orange: {ORANGE}; --canvas: {CANVAS};
  --radius: 26px; --shadow: 0 1px 2px rgba(0,0,0,.04), 0 6px 14px rgba(0,0,0,.05), 0 18px 40px rgba(0,0,0,.07);
  --shadow-up: 0 2px 4px rgba(0,0,0,.05), 0 12px 24px rgba(0,0,0,.08), 0 28px 56px rgba(0,0,0,.10);
}}
html, body, [class*="css"], .stApp {{
  font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}}
.serif, .title-xl, .kpi-value, .wb-action, .big, .page-title, h1, h2, h3 {{
  font-family: "Source Serif 4", "Iowan Old Style", Georgia, serif !important;
}}
.stApp {{ background: var(--canvas); }}
.block-container {{ max-width: 1440px; padding: 1.6rem 2.2rem 4rem 6.2rem; }}
header[data-testid="stHeader"] {{ background: transparent; }}
#MainMenu, footer {{ visibility: hidden; }}

/* slim left icon rail */
.rail {{ position: fixed; left: 22px; top: 0; bottom: 0; width: 48px; z-index: 999990;
  display: flex; flex-direction: column; align-items: center; justify-content: space-between; padding: 64px 0 26px; }}
.rail .mid {{ display: flex; flex-direction: column; gap: 14px; }}
.rail a, .rail span {{ width: 40px; height: 40px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  border: 1px solid rgba(0,0,0,.12); color: var(--ink); text-decoration: none; font-size: 16px; background: transparent; }}
.rail a:hover {{ background: #fff; }}
.rail a.on {{ background: var(--ink); color: #fff; border-color: var(--ink); }}
.rail .logo {{ width: 44px; height: 44px; background: var(--ink); border: none; font-size: 20px; }}
.rail .status {{ font-size: 10px; color: var(--lime); background: var(--ink); border: none; }}

/* tiles: HTML (.w) and keyed containers (card, wdark) */
.w, div[class*="st-key-card"] {{ background: #fff !important; border: none !important; border-radius: var(--radius) !important;
  box-shadow: var(--shadow); padding: 20px 22px !important; box-sizing: border-box; }}
.w {{ position: relative; overflow: hidden; }}
.w, div[class*="st-key-card"], div[class*="st-key-wdark"] {{ transition: transform .2s ease, box-shadow .2s ease; }}
.w:hover, div[class*="st-key-card"]:hover {{ transform: translateY(-3px); box-shadow: var(--shadow-up) !important; }}
.w.dark:hover, div[class*="st-key-wdark"]:hover {{ transform: translateY(-3px);
  box-shadow: 0 4px 10px rgba(0,0,0,.14), 0 24px 50px rgba(0,0,0,.26) !important; }}
.w.dark, div[class*="st-key-wdark"] {{ background: var(--ink) !important; color: #fff; border: none !important;
  border-radius: var(--radius) !important; box-shadow: 0 2px 6px rgba(0,0,0,.10), 0 16px 36px rgba(0,0,0,.20); padding: 20px 22px !important; }}
div[class*="st-key-wdark"] p, div[class*="st-key-wdark"] span {{ color: #fff; }}
div[class*="st-key-wdark"] div[data-baseweb="select"] > div {{ background: var(--dark2) !important; border-radius: 999px !important;
  border: none !important; }}
div[class*="st-key-wdark"] div[data-baseweb="select"] span, div[class*="st-key-wdark"] div[data-baseweb="select"] svg {{ color: #fff !important; fill: #fff !important; }}
.w .k, .wk {{ color: var(--muted); font-size: 13px; font-weight: 500; }}
.w.dark .k, .wdk {{ color: #a1a1a6; font-size: 13px; }}
.big {{ font-size: 46px; font-weight: 600; letter-spacing: -.02em; line-height: 1.05; color: inherit; }}
.big.md {{ font-size: 36px; }}
.big .u, .unit {{ font-family: "Inter", sans-serif; font-size: 15px; font-weight: 500; color: var(--muted); margin-left: 4px; letter-spacing: 0; }}
.w.dark .big .u {{ color: #a1a1a6; }}
.w .corner {{ position: absolute; top: 18px; right: 18px; }}
.arrow {{ width: 34px; height: 34px; border-radius: 50%; border: 1px solid rgba(0,0,0,.12); display: flex; align-items: center;
  justify-content: center; font-size: 15px; color: var(--ink); text-decoration: none !important; }}
.stats3 {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; border-top: 1px solid #ececee; padding-top: 14px; margin-top: 16px; }}
.stats3 .k {{ font-size: 12px; }}
.stats3 .v {{ font-family: "Source Serif 4", Georgia, serif; font-size: 22px; font-weight: 600; color: var(--ink); }}
.stats3 .v small {{ font-family: "Inter", sans-serif; font-size: 11px; color: var(--muted); font-weight: 500; margin-left: 2px; }}
.w.dark .stats3 {{ border-color: #3a3a3c; }}
.w.dark .stats3 .v {{ color: #fff; }}
.ring {{ position: relative; display: inline-flex; align-items: center; justify-content: center; }}
.ring svg {{ display: block; }}
.ring .in {{ position: absolute; text-align: center; line-height: 1.1; }}
.ring .in b {{ font-family: "Source Serif 4", Georgia, serif; font-size: 18px; font-weight: 600; display: block; }}
.ring .in span {{ font-size: 10px; color: var(--muted); }}
.meter {{ display: flex; gap: 6px; align-items: flex-end; height: 58px; margin: 14px 0 8px; }}
.meter i {{ flex: 1; border-radius: 9px; background: #f0f0f2; height: 100%; }}
.meter i.on {{ background: var(--orange); }}
.meter i.lime {{ background: var(--lime); }}
.hbar {{ display: grid; grid-template-columns: 110px 1fr 64px; gap: 10px; align-items: center; font-size: 13px; margin: 7px 0; color: #3a3a3c; }}
.hbar .t {{ height: 8px; background: #f0f0f2; border-radius: 99px; overflow: hidden; }}
.hbar .t i {{ display: block; height: 100%; background: #c7c7cc; border-radius: 99px; }}
.hbar.lead .t i {{ background: var(--ink); }}
.hbar .n {{ text-align: right; color: var(--muted); font-size: 12px; }}
.hbar .nm {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.caveat {{ color: var(--orange); font-size: 12px; font-weight: 600; margin-top: 10px; }}
.dots {{ display: grid; grid-template-columns: repeat(9, 34px); gap: 8px; margin: 14px 0 12px; }}
.dots span {{ width: 34px; height: 34px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 600; background: var(--dark2); color: #8e8e93; }}
.dots span.find {{ background: var(--lime); color: var(--ink); }}
.dots span.warn {{ background: transparent; border: 1.5px solid var(--orange); color: var(--orange); }}
.dots span.qa {{ background: transparent; border: 1.5px solid var(--lime); color: var(--lime); }}
.dlegend {{ display: flex; gap: 14px; font-size: 11px; color: #a1a1a6; }}
.dlegend i {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 5px; background: var(--dark2); }}
.dlegend i.find {{ background: var(--lime); }} .dlegend i.warn {{ border: 1.5px solid var(--orange); background: transparent; }}
.dlegend i.qa {{ border: 1.5px solid var(--lime); background: transparent; }}
.note {{ font-size: 13px; color: #3a3a3c; margin-top: 8px; }}

/* header */
.page-title {{ font-size: 34px; font-weight: 600; color: var(--ink); line-height: 1.1; }}
.eyebrow {{ color: var(--muted); font-size: 13px; font-weight: 500; }}
.title-xl {{ font-size: 40px; font-weight: 600; letter-spacing: -.015em; color: var(--ink); line-height: 1.1; margin: 6px 0 4px; }}
.subtitle {{ color: var(--muted); font-size: 15px; }}
.kpi-value {{ font-size: 34px; font-weight: 600; color: var(--ink); margin: 6px 0 2px; }}
.kpi-sub {{ color: var(--muted); font-size: 12px; }}
.row {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; }}

/* agent buttons: round icons, the chosen one in lime */
div[class*="st-key-agent-"] button {{ width: 42px !important; height: 42px !important; min-height: 42px !important; padding: 0 !important;
  border-radius: 50% !important; background: #fff !important; border: 1px solid rgba(0,0,0,.14) !important; box-shadow: none !important; }}
div[class*="st-key-agent-"] button, div[class*="st-key-agent-"] button p, div[class*="st-key-agent-"] button span {{ color: var(--ink) !important; }}
div[class*="st-key-agent-"] button span {{ font-size: 20px !important; }}
div[class*="st-key-agentrow"] {{ gap: 8px !important; }}
div[class*="st-key-agent-"] button p {{ font-size: 17px !important; }}
div[class*="st-key-agent-"] button:hover {{ background: #f2f2f4 !important; }}
div[class*="st-key-agent-on-"] button {{ background: var(--ink) !important; border-color: var(--ink) !important; }}
div[class*="st-key-agent-on-"] button, div[class*="st-key-agent-on-"] button p, div[class*="st-key-agent-on-"] button span {{ color: #fff !important; }}

/* round icon buttons */
div[class*="st-key-round"] button {{ width: 44px !important; height: 44px !important; min-height: 44px !important; padding: 0 !important;
  border-radius: 50% !important; background: #fff !important; border: 1px solid rgba(0,0,0,.08) !important;
  box-shadow: var(--shadow) !important; color: var(--ink) !important; }}
div[class*="st-key-round"] button p {{ color: var(--ink) !important; font-size: 17px !important; }}
div[class*="st-key-round"] div[data-testid="stPopover"] > div > button {{ background: #fff !important;
  border: 1px solid rgba(0,0,0,.08) !important; width: 44px !important; height: 44px !important; padding: 0 !important; }}
div[class*="st-key-round"] div[data-testid="stPopover"] button p {{ color: var(--ink) !important; font-size: 18px !important; }}
div[class*="st-key-round"] div[data-testid="stPopover"] button > div > div[aria-hidden="true"] {{ display: none; }}

/* chips and badges */
.chips {{ display: flex; gap: 8px; flex-wrap: wrap; margin: 12px 0 4px; }}
.chip {{ background: #f2f2f4; color: #3a3a3c; border-radius: 999px; padding: 6px 14px; font-size: 13px; font-weight: 600; }}
.badge {{ display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 5px 12px;
  font-size: 12px; font-weight: 600; white-space: nowrap; }}
.badge.good {{ background: #eef9cc; color: #4d6b00; }}
.badge.warn {{ background: #ffe9e0; color: #c53d0b; }}
.badge.info {{ background: #fff; color: #3a3a3c; border: 1px solid rgba(0,0,0,.06); }}
.badge.dark {{ background: var(--ink); color: var(--lime); }}
.badge.lime {{ background: var(--lime); color: var(--ink); }}
.badge .dot {{ width: 7px; height: 7px; border-radius: 50%; background: currentColor; }}

/* column health */
.health {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(112px, 1fr)); gap: 8px; margin-top: 14px; }}
.pill {{ border-radius: 12px; padding: 9px 10px; font-size: 12px; font-weight: 600; text-align: center;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.pill.clean {{ background: var(--ink); color: #fff; }}
.pill.fixed {{ background: var(--lime); color: var(--ink); }}
.pill.flag {{ background: #f7f7f8; color: #3a3a3c; border: 1.5px dashed #b8b8bd; }}
.legend {{ display: flex; gap: 16px; color: var(--muted); font-size: 12px; margin-top: 12px; }}
.legend span::before {{ content: ""; display: inline-block; width: 12px; height: 12px; border-radius: 4px;
  margin-right: 6px; vertical-align: -2px; }}
.legend .l-clean::before {{ background: var(--ink); }}
.legend .l-fixed::before {{ background: var(--lime); }}
.legend .l-flag::before {{ border: 1.5px dashed #b8b8bd; }}

/* whiteboard */
.wb-head {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
.wb-num {{ color: var(--muted); font-size: 13px; font-weight: 600; }}
.wb-action {{ font-size: 18px; font-weight: 600; color: var(--ink); margin: 8px 0 2px; }}
.wb-why {{ color: #66696b; font-size: 14px; }}
.wb-detail {{ color: #3a3a3c; font-size: 14px; margin-top: 6px; }}

/* buttons: dark pills */
.stButton > button, div[data-testid="stDownloadButton"] > button, div[data-testid="stPopover"] > div > button,
button[data-testid="stBaseButton-secondary"], button[data-testid="stBaseButton-primary"] {{
  background: var(--ink) !important; color: #fff !important; border: none !important; border-radius: 999px !important;
  padding: 10px 22px !important; font-weight: 600 !important; box-shadow: 0 6px 16px rgba(0,0,0,.14);
}}
.stButton > button:hover, div[data-testid="stDownloadButton"] > button:hover {{ background: #3a3a3c !important; }}
.stButton > button p, div[data-testid="stDownloadButton"] > button p {{ color: #fff !important; }}
a.pill-link {{ display: inline-flex; align-items: center; justify-content: center; gap: 8px; background: var(--ink); color: #fff !important;
  text-decoration: none !important; border-radius: 999px; padding: 10px 18px; font-weight: 600; font-size: 13px; }}
a.pill-link.lime {{ background: var(--lime); color: var(--ink) !important; }}
a.pill-link:hover {{ opacity: .9; }}

/* tabs as a segmented pill control */
div[data-testid="stTabs"] [role="tablist"] {{ background: #fff; border-radius: 999px; padding: 4px; gap: 4px; width: fit-content;
  border: none !important; box-shadow: var(--shadow) !important; }}
div[data-testid="stTabs"] [role="tab"] {{ border-radius: 999px !important; padding: 8px 20px !important; height: auto !important;
  border: none !important; }}
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] {{ background: var(--ink) !important; }}
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] p {{ color: #fff !important; }}
div[data-testid="stTabs"] [role="tab"] p {{ font-weight: 600; font-size: 14px; }}
div[data-testid="stTabs"] [role="tablist"]::after, div[data-testid="stTabs"] [role="tab"]::after {{ display: none !important; }}
div[data-baseweb="tab-highlight"], div[data-baseweb="tab-border"], div[data-testid="stTabs"] .react-aria-SelectionIndicator {{ display: none !important; }}

/* uploader, chat, inputs */
section[data-testid="stFileUploaderDropzone"] {{ background: #f7f7f8; border: 1.5px dashed #c7c7cc; border-radius: 18px; }}
div[data-testid="stChatMessage"] {{ background: #fff; border-radius: 20px; padding: 14px 18px; box-shadow: var(--shadow); }}
div[data-testid="stChatInput"] > div {{ border-radius: 999px !important; }}
div[data-testid="stExpander"] details {{ border-radius: 14px; border-color: #e5e5ea; }}
section[data-testid="stSidebar"] {{ background: #f4f4f6; }}
div[data-testid="stDataFrame"] {{ border-radius: 14px; overflow: hidden; }}
h1, h2, h3 {{ letter-spacing: -.01em; }}
</style>
"""


def badge(text: str, tone: str = "info", dot: bool = False) -> str:
    return f'<span class="badge {tone}">{"<span class=dot></span>" if dot else ""}{escape(str(text))}</span>'


def chips(items: list[str]) -> str:
    return '<div class="chips">' + "".join(f'<span class="chip">{escape(i)}</span>' for i in items) + "</div>"


def rail(active: str = "overview", status_title: str = "") -> str:
    """The slim icon rail on the left. Each icon jumps to a section of the page."""
    items = [("overview", "⌂", "Overview"), ("widgets", "◎", "Numbers and agents"),
             ("activity", "▦", "Whiteboard activity and column health"), ("workspace", "✎", "Ask, charts, whiteboard and data")]
    links = "".join(f'<a href="#{key}" target="_self" title="{escape(tip)}" class="{"on" if key == active else ""}">{icon}</a>'
                    for key, icon, tip in items)
    return (f'<div class="rail"><span class="logo" title="Cactus Analytics"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21V5a2 2 0 0 1 4 0v8"/><path d="M12 21V9"/><path d="M12 14H9a2 2 0 0 1-2-2V9"/><path d="M16 11h1a2 2 0 0 0 2-2V8"/><path d="M8 21h8"/></svg></span><div class="mid">{links}</div>'
            f'<span class="status" title="{escape(status_title)}">●</span></div>')


def ring(pct: float, top: str, bottom: str = "", size: int = 74, track: str = "#ececee",
         color: str = INK, width: int = 5) -> str:
    """A progress ring with a short value in the middle."""
    r = (size - width) / 2 - 1
    circ = 2 * 3.14159 * r
    done = max(0.0, min(1.0, pct)) * circ
    c = size / 2
    return (f'<div class="ring"><svg width="{size}" height="{size}" viewBox="0 0 {size} {size}">'
            f'<circle cx="{c}" cy="{c}" r="{r:.1f}" fill="none" stroke="{track}" stroke-width="{width}"/>'
            f'<circle cx="{c}" cy="{c}" r="{r:.1f}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" '
            f'stroke-dasharray="{done:.1f} {circ:.1f}" transform="rotate(-90 {c} {c})"/></svg>'
            f'<div class="in"><b>{escape(top)}</b><span>{escape(bottom)}</span></div></div>')


def meter(pct: float, bars: int = 8, cls: str = "on") -> str:
    """Vertical bar meter, like a battery: filled bars show pct (at least one bar when pct > 0)."""
    n = 0 if pct <= 0 else max(1, round(pct * bars))
    return '<div class="meter">' + "".join(f'<i class="{cls if i < n else ""}"></i>' for i in range(bars)) + "</div>"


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
