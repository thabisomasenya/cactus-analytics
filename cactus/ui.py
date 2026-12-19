"""Look and feel: a light, monochrome desktop style with white rounded cards on soft grey,
big bold numbers, dark pill buttons, muted grey charts and small status badges.

All text that comes from data or a model is escaped before it goes into HTML.
"""

from __future__ import annotations

from html import escape
from typing import Any

INK = "#1c1c1e"
MUTED = "#8e8e93"
FAINT = "#c7c7cc"
SURFACE = "#ffffff"
CANVAS = "#f2f2f5"

CSS = f"""
<style>
:root {{
  --ink: {INK}; --muted: {MUTED}; --faint: {FAINT}; --surface: {SURFACE}; --canvas: {CANVAS};
  --radius: 22px; --shadow: 0 1px 2px rgba(0,0,0,.04), 0 8px 24px rgba(0,0,0,.05);
}}
html, body, [class*="css"], .stApp {{
  font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}}
/* headings and big numbers in a book serif, as in Claude */
.title-xl, .kpi-value, .wb-action, h1, h2, h3 {{
  font-family: "Source Serif 4", "Iowan Old Style", Georgia, serif !important;
}}
.stApp {{ background: var(--canvas); }}
.block-container {{ max-width: 1360px; padding-top: 2.2rem; padding-bottom: 4rem; }}
header[data-testid="stHeader"] {{ background: transparent; }}
#MainMenu, footer {{ visibility: hidden; }}

/* cards */
div[class*="st-key-card"] {{
  background: var(--surface) !important; border: 1px solid rgba(0,0,0,.04) !important;
  border-radius: var(--radius) !important; box-shadow: var(--shadow); padding: 22px 24px !important;
}}
.card {{ background: var(--surface); border-radius: var(--radius); box-shadow: var(--shadow);
  border: 1px solid rgba(0,0,0,.04); padding: 22px 24px; height: 100%; }}
.card.center {{ text-align: center; }}
.eyebrow {{ color: var(--muted); font-size: 14px; font-weight: 500; }}
.title-xl {{ font-size: 44px; font-weight: 600; letter-spacing: -.015em; color: var(--ink); line-height: 1.1; margin: 6px 0 4px; }}
.subtitle {{ color: #a1a1a6; font-size: 15px; }}
.kpi-icon {{ font-size: 18px; color: var(--muted); filter: grayscale(1); opacity: .8; }}
.kpi-value {{ font-size: 36px; font-weight: 600; letter-spacing: -.01em; color: var(--ink); margin: 8px 0 2px; }}
.kpi-label {{ color: #3a3a3c; font-size: 14px; font-weight: 600; }}
.kpi-sub {{ color: var(--muted); font-size: 12px; margin-top: 2px; }}
.row {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; }}

/* chips and badges */
.chips {{ display: flex; gap: 8px; flex-wrap: wrap; margin: 16px 0 4px; }}
.chip {{ background: #ececef; color: #3a3a3c; border-radius: 999px; padding: 7px 14px; font-size: 14px; font-weight: 600; }}
.badge {{ display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 5px 12px;
  font-size: 13px; font-weight: 600; white-space: nowrap; }}
.badge.good {{ background: #e6f6ec; color: #1e8e4e; }}
.badge.warn {{ background: #fdf3e1; color: #a1640b; }}
.badge.info {{ background: #ececef; color: #3a3a3c; }}
.badge.dark {{ background: var(--ink); color: #fff; }}
.badge .dot {{ width: 8px; height: 8px; border-radius: 50%; background: currentColor; }}

/* data health pills */
.health {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(118px, 1fr)); gap: 8px; margin-top: 14px; }}
.pill {{ border-radius: 12px; padding: 9px 10px; font-size: 12px; font-weight: 600; text-align: center;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.pill.clean {{ background: var(--ink); color: #fff; }}
.pill.fixed {{ background: #ececef; color: #3a3a3c; border: 1px solid #dcdce0; }}
.pill.flag {{ background: #fff; color: #3a3a3c; border: 1.5px dashed #a1a1a6; }}
.legend {{ display: flex; gap: 16px; color: var(--muted); font-size: 12px; margin-top: 12px; }}
.legend span::before {{ content: ""; display: inline-block; width: 12px; height: 12px; border-radius: 4px;
  margin-right: 6px; vertical-align: -2px; }}
.legend .l-clean::before {{ background: var(--ink); }}
.legend .l-fixed::before {{ background: #ececef; border: 1px solid #dcdce0; }}
.legend .l-flag::before {{ border: 1.5px dashed #a1a1a6; }}

/* whiteboard */
.wb-head {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
.wb-num {{ color: var(--muted); font-size: 13px; font-weight: 600; }}
.wb-action {{ font-size: 18px; font-weight: 600; color: var(--ink); margin: 8px 0 2px; }}
.wb-why {{ color: #6e6e73; font-size: 14px; }}
.wb-detail {{ color: #3a3a3c; font-size: 14px; margin-top: 6px; }}

/* buttons: dark pills */
.stButton > button, div[data-testid="stDownloadButton"] > button, div[data-testid="stPopover"] > div > button,
button[data-testid="stBaseButton-secondary"], button[data-testid="stBaseButton-primary"] {{
  background: var(--ink) !important; color: #fff !important; border: none !important; border-radius: 999px !important;
  padding: 10px 22px !important; font-weight: 600 !important; box-shadow: 0 2px 8px rgba(0,0,0,.12);
}}
.stButton > button:hover, div[data-testid="stDownloadButton"] > button:hover {{ background: #3a3a3c !important; }}
.stButton > button p, div[data-testid="stDownloadButton"] > button p {{ color: #fff !important; }}

/* tabs as a segmented pill control */
div[data-testid="stTabs"] [role="tablist"] {{ background: #e5e5ea; border-radius: 999px; padding: 4px; gap: 4px;
  width: fit-content; border: none !important; box-shadow: none !important; }}
div[data-testid="stTabs"] [role="tab"] {{ border-radius: 999px !important; padding: 8px 20px !important; height: auto !important;
  border: none !important; }}
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] {{ background: #fff !important; box-shadow: 0 1px 4px rgba(0,0,0,.1); }}
div[data-testid="stTabs"] [role="tab"] p {{ font-weight: 600; font-size: 15px; }}
div[data-testid="stTabs"] [role="tablist"]::after, div[data-testid="stTabs"] [role="tab"]::after {{ display: none !important; }}
div[data-baseweb="tab-highlight"], div[data-baseweb="tab-border"], div[data-testid="stTabs"] .react-aria-SelectionIndicator {{ display: none !important; }}

/* uploader, chat, inputs */
section[data-testid="stFileUploaderDropzone"] {{ background: #f7f7f9; border: 1.5px dashed #d1d1d6; border-radius: 18px; }}
div[data-testid="stChatMessage"] {{ background: var(--surface); border-radius: 20px; padding: 14px 18px;
  box-shadow: var(--shadow); }}
div[data-testid="stChatInput"] > div {{ border-radius: 999px !important; }}
div[data-testid="stExpander"] details {{ border-radius: 14px; border-color: #e5e5ea; }}
section[data-testid="stSidebar"] {{ background: #fafafc; }}
div[data-testid="stDataFrame"] {{ border-radius: 14px; overflow: hidden; }}
h1, h2, h3 {{ letter-spacing: -.01em; }}
</style>
"""


def badge(text: str, tone: str = "info", dot: bool = False) -> str:
    return f'<span class="badge {tone}">{"<span class=dot></span>" if dot else ""}{escape(str(text))}</span>'


def chips(items: list[str]) -> str:
    return '<div class="chips">' + "".join(f'<span class="chip">{escape(i)}</span>' for i in items) + "</div>"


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
