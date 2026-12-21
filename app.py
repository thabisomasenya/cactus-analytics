"""Cactus Analytics: upload a file, watch the agents work on the whiteboard, then ask questions.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import re
from html import escape

import pandas as pd
import streamlit as st

from cactus import config, free_llm, orchestrator, ui
from cactus.agents.profiler import rank_measures
from cactus.agents.visualiser import build_figure
from cactus.engine import SQLError, Workspace
from cactus.llm import LLMError
from cactus.whiteboard import Entry

st.set_page_config(page_title="Cactus Analytics", page_icon=":material/analytics:", layout="wide", initial_sidebar_state="collapsed")
st.markdown(ui.CSS, unsafe_allow_html=True)

# Plain black-and-white Material icons for the agents.
AGENT_ICONS = {"Orchestrator": ":material/hub:", "Profiler": ":material/search:", "Cleaner": ":material/cleaning_services:",
               "Auditor": ":material/verified_user:", "Visualiser": ":material/bar_chart:", "Analyst": ":material/chat_bubble:"}
KIND_BADGE = {"warning": ("Needs attention", "warn"), "finding": ("Finding", "good"),
              "question": ("Question", "info"), "answer": ("Answer", "dark")}
SAMPLE = "sample_data/solar_sales_messy.csv"


# ---------------- pieces ----------------

def provider_badge() -> str:
    free = free_llm.detect()
    if config.llm_enabled():
        return ui.badge("Claude agents", "dark", dot=True)
    if free:
        return ui.badge(f"Free model · {free.provider}", "good", dot=True)
    return ui.badge("Offline mode", "info", dot=True)


_card_n = 0


def card():
    """A white rounded card. Keys only need to be unique within one run."""
    global _card_n
    _card_n += 1
    return st.container(border=True, key=f"card-{_card_n}")


def render_entry(e: Entry) -> None:
    with card():
        badge = ui.badge(*KIND_BADGE[e.kind]) if e.kind in KIND_BADGE else ""
        st.markdown(
            f'<div class="wb-head"><span class="wb-num">#{e.id}</span>'
            f'{ui.badge(e.agent, "info")}{badge}</div>'
            f'<div class="wb-action">{escape(e.action)}</div><div class="wb-why">{escape(e.why)}</div>'
            + (f'<div class="wb-detail">{escape(e.detail)}</div>' if e.detail and e.kind != "answer" else ""),
            unsafe_allow_html=True)
        if e.code:
            with st.expander("Code"):
                st.code(e.code, language="sql" if e.code.lstrip().upper().startswith(
                    ("SELECT", "WITH", "DESCRIBE", "CREATE")) else "python")


def sidebar() -> None:
    with st.sidebar:
        st.markdown("### Settings")
        st.markdown(provider_badge(), unsafe_allow_html=True)
        free = free_llm.detect()
        if config.llm_enabled():
            st.caption("  \n".join(f"{name}: {a.model} ({a.effort} effort)" for name, a in [
                ("Profiler", config.PROFILER), ("Cleaner", config.CLEANER),
                ("Visualiser", config.VISUALISER), ("Analyst", config.ANALYST)]))
        elif free:
            st.caption(f"Model: {free.model}")
            st.warning("Free tiers may keep and learn from what you send. Use sample or public data, not client data.")
        else:
            st.caption("No API key, so rule-based agents run. Questions are read by built-in rules "
                       "(top N, trends, filters, comparisons, shares).")
        s = st.session_state.get("session")
        if s and s.meter:
            m = s.meter
            cost = "Free" if getattr(s.llm, "kind", "") == "openai" else f"${m.cost_usd:.4f}"
            st.metric("Cost this session", cost)
            st.caption(f"{m.calls} calls · {m.input_tokens:,} in · {m.output_tokens:,} out · "
                       f"{m.cache_read_tokens:,} from cache")
        st.caption(f"Each agent sees at most {config.SAMPLE_ROWS} sample rows plus stats; "
                   "the full data stays on this computer.")


def load(data: bytes, name: str) -> None:
    try:
        ws = Workspace.from_upload(data, name)
    except Exception as e:
        st.error(f"Could not read that file: {e}")
        return
    st.session_state.loaded_name = name
    st.session_state.chat = []
    live = st.empty()
    feed: list[Entry] = []

    def on_write(e: Entry) -> None:
        feed.append(e)
        with live.container():
            for entry in feed[-3:]:
                render_entry(entry)

    session = orchestrator.start(ws, on_write=on_write)
    try:
        with st.status("Agents are working...", expanded=True) as status:
            orchestrator.run_pipeline(session, on_stage=lambda msg: status.update(label=msg + "..."))
            status.update(label="Done", state="complete", expanded=False)
    except LLMError as e:
        st.error(str(e))
        return
    live.empty()
    st.session_state.session = session
    st.rerun()


def anchor(name: str) -> None:
    st.markdown(f'<div id="{name}" style="position:relative;top:-16px"></div>', unsafe_allow_html=True)


def status_title() -> str:
    free = free_llm.detect()
    if config.llm_enabled():
        return "Claude agents"
    return f"Free model: {free.provider}" if free else "Offline mode: rule-based agents"


def upload_popover(label: str, key: str) -> None:
    with st.popover(label, key=key):
        file = st.file_uploader("Upload", type=["csv", "txt", "xlsx", "xls", "json", "parquet"],
                                label_visibility="collapsed", key=f"{key}-file")
        if file is not None and st.session_state.get("loaded_name") != file.name:
            load(file.getvalue(), file.name)
        if st.button("Use the sample file", width="stretch", key=f"{key}-sample"):
            with open(SAMPLE, "rb") as f:
                load(f.read(), "solar_sales_messy.csv")


def side_status() -> tuple[str, str, bool]:
    free = free_llm.detect()
    s = st.session_state.get("session")
    if config.llm_enabled():
        cost = f"${s.meter.cost_usd:.4f}" if s and s.meter else "$0"
        return "Claude agents live", f"Opus, Sonnet and Haiku are working on your data. Cost this session: {cost}.", True
    if free:
        return f"Free model · {free.provider}", ("Good for testing. Free tiers may keep what you send, so use "
                                                 "sample or public data, not client data."), True
    return "Offline mode", "Rule-based agents are running. Add a free Groq key or a Claude key for smarter answers.", False


def header(s: orchestrator.Session | None) -> None:
    agents = []
    if s:
        icons = {"Profiler": "search", "Cleaner": "broom", "Auditor": "shield", "Visualiser": "bars", "Analyst": "bulb"}
        for a, ic in icons.items():
            mine = [e for e in s.board.entries if e.agent == a]
            agents.append((a, ic, len(mine), sum(1 for e in mine if e.kind == "warning")))
    st.markdown(ui.side_menu("overview", agents, side_status()), unsafe_allow_html=True)
    anchor("overview")
    left, right = st.columns([3, 2], vertical_alignment="center")
    with left:
        if s:
            title = s.workspace.name.replace("_", " ").title()
            sub = date_range(s) or f"{s.profile['dataset_type'].capitalize()}"
        else:
            title, sub = "Welcome", "Upload a file to get your report"
        st.markdown(f'<div class="page-title">{escape(title)}</div><div class="eyebrow">{escape(sub)}</div>',
                    unsafe_allow_html=True)
    with right, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                             key="round-head"):
        st.markdown(provider_badge(), unsafe_allow_html=True)
        if s:
            st.markdown(f'<a class="round-link" href="#workspace" target="_self" title="Ask a question">'
                        f'{ui.icon("search", "#15161a")}</a>', unsafe_allow_html=True)
            upload_popover(":material/add:", "round-upload")
            st.download_button(":material/download:", s.workspace.df("clean").to_csv(index=False), key="round-csv",
                               file_name=f"{s.workspace.name}_clean.csv", mime="text/csv",
                               help="Download the cleaned CSV")
    st.write("")


def date_range(s: orchestrator.Session) -> str:
    types = {c["column"]: c["type"] for c in s.workspace.schema("clean")}
    dates = [c for c, t in types.items() if "DATE" in t or "TIMESTAMP" in t]
    if not dates:
        return ""
    d = pd.to_datetime(s.workspace.df("clean")[dates[0]], errors="coerce").dropna()
    if d.empty:
        return ""
    return f"{d.min():%d %B %Y} to {d.max():%d %B %Y} · {len(s.workspace.df('clean')):,} records"


def welcome() -> None:
    with card():
        a, b = st.columns([1.15, 1], gap="large")
        with a:
            st.markdown('<div class="row"><span class="eyebrow">Get started</span>'
                        f'{ui.badge("Ready", "good", dot=True)}</div>'
                        '<div class="title-xl">Upload a file</div>'
                        '<div class="subtitle">CSV, Excel, JSON or Parquet. The agents work out what it is, clean it, '
                        'check it, chart it, and write every decision on the whiteboard.</div>'
                        + ui.chips(["Profile", "Clean", "Audit", "Chart", "Ask"]),
                        unsafe_allow_html=True)
            st.write("")
            if st.button("Try the sample sales file", icon=":material/play_arrow:", width="stretch"):
                with open(SAMPLE, "rb") as f:
                    load(f.read(), "solar_sales_messy.csv")
        with b:
            file = st.file_uploader("Upload", type=["csv", "txt", "xlsx", "xls", "json", "parquet"],
                                    label_visibility="collapsed")
            if file is not None and st.session_state.get("loaded_name") != file.name:
                load(file.getvalue(), file.name)


def main_measure(s: orchestrator.Session) -> str | None:
    derived = (s.profile.get("audit") or {}).get("derived", {}).get("column")
    if derived:
        return derived
    types = {c["column"]: c["type"] for c in s.workspace.schema("clean")}
    roles = {c["column"]: c["role"] for c in s.profile["columns"]}
    nums = [c for c, t in types.items() if any(k in t for k in ("INT", "DOUBLE", "FLOAT", "DECIMAL"))
            and roles.get(c) in ("currency", "measure")]
    ranked = rank_measures(nums, roles)
    return ranked[0] if ranked else None


def q(col: str) -> str:
    return '"' + col.replace('"', '""') + '"'


def counts(s: orchestrator.Session) -> dict:
    clean = s.workspace.df("clean")
    fixes = sum(1 for e in s.board.entries if e.agent in ("Cleaner", "Auditor") and e.kind == "step"
                and not e.action.startswith(("Wrote", "Saved", "Reconciled", "Read")))
    flagged = int(clean["quality_flags"].notna().sum()) if "quality_flags" in clean else 0
    return {"rows": len(clean), "removed": s.cleaning["rows_before"] - len(clean), "fixes": fixes,
            "flagged": flagged, "columns": len(s.workspace.schema("clean")),
            "warnings": sum(1 for e in s.board.entries if e.kind == "warning")}


def monthly(s: orchestrator.Session, m: str) -> pd.DataFrame | None:
    types = {c["column"]: c["type"] for c in s.workspace.schema("clean")}
    dates = [c for c, t in types.items() if "DATE" in t or "TIMESTAMP" in t]
    if not dates:
        return None
    try:
        return s.workspace.query(f"SELECT DATE_TRUNC('month', CAST({q(dates[0])} AS TIMESTAMP)) AS period, "
                                 f"SUM({q(m)}) AS value FROM clean WHERE {q(dates[0])} IS NOT NULL GROUP BY 1 ORDER BY 1",
                                 limit=60)
    except SQLError:
        return None


def kpi_card(label: str, value: str, vs: str, ic: str, chg: str, blue: bool = False) -> str:
    return (f'<div class="w{" blue" if blue else ""}" style="height:158px;margin-bottom:16px"><div class="top">'
            f'<span class="ico">{ui.icon(ic, ui.BLUE if blue else "#3d4152", 20)}</span>{chg}</div>'
            f'<div class="k" style="margin-top:14px">{escape(label)}</div>'
            f'<div class="kv"><span class="big">{escape(value)}</span><span class="vs">{escape(vs)}</span></div></div>')


def kpis(s: orchestrator.Session) -> None:
    m, c = main_measure(s), counts(s)
    clean = s.workspace.df("clean")
    month_chg = None
    if m:
        mdf = monthly(s, m)
        if mdf is not None and len(mdf) >= 2 and mdf["value"].iloc[-2]:
            month_chg = (mdf["value"].iloc[-1] / mdf["value"].iloc[-2] - 1) * 100
    cards = []
    if m:
        cards.append(kpi_card(f"Total {m}", ui.fmt_value(round(clean[m].sum(), 2), m),
                              "last month vs the month before", "dollar", ui.change(month_chg), blue=True))
    cards.append(kpi_card("Records", f"{c['rows']:,}", f"{c['removed']:,} duplicate removed" if c["removed"] == 1
                          else f"{c['removed']:,} removed", "rows",
                          ui.change(-c["removed"] / s.cleaning["rows_before"] * 100 if c["removed"] else 0.0)))
    share = c["flagged"] / c["rows"] * 100 if c["rows"] else 0
    cards.append(kpi_card("Rows flagged", f"{c['flagged']:,}", "kept, and marked for review", "flag",
                          f'<span class="chg down">{share:.1f}%</span>' if c["flagged"] else ui.change(0.0)))
    cards.append(kpi_card("Fixes applied", str(c["fixes"]), "by the Cleaner and Auditor", "check",
                          f'<span class="chg up">+{c["fixes"]}</span>'))
    for i in range(0, len(cards), 2):
        cols = st.columns(2, gap="small")
        for col, html in zip(cols, cards[i:i + 2]):
            col.markdown(html, unsafe_allow_html=True)


def chart_card(s: orchestrator.Session) -> None:
    import plotly.graph_objects as go
    ws, m = s.workspace, main_measure(s)
    types = {c["column"]: c["type"] for c in ws.schema("clean")}
    roles = {c["column"]: c["role"] for c in s.profile["columns"]}
    dates = [c for c, t in types.items() if "DATE" in t or "TIMESTAMP" in t]
    cats = [c for c in types if roles.get(c) in ("location", "category") and c not in dates]
    cats.sort(key=lambda c: roles.get(c) != "location")
    recorded = f"{m}_recorded" if m and f"{m}_recorded" in types else None
    with st.container(key="card-chart", height=404):
        if not m:
            st.markdown('<div class="title">No measure to chart</div>', unsafe_allow_html=True)
            return
        views = (["Per month"] if dates else []) + [f"By {c}" for c in cats[:4]]
        a, b = st.columns([2.2, 1], vertical_alignment="center")
        sub = "As recorded vs corrected by the Auditor" if recorded else "From the cleaned data"
        a.markdown(f'<div class="title serif" style="font-size:20px;font-weight:600">{escape(m)}</div>'
                   f'<div class="eyebrow" style="font-size:12px">{escape(sub)}</div>', unsafe_allow_html=True)
        if not views:
            return
        view = b.selectbox("View", views, label_visibility="collapsed", key="gview")
        if view == "Per month":
            dim = f"DATE_TRUNC('month', CAST({q(dates[0])} AS TIMESTAMP))"
            where, order, label = f"{q(dates[0])} IS NOT NULL", "1", lambda v: pd.Timestamp(v).strftime("%b")
        else:
            col = view[3:]
            dim, where, order, label = q(col), f"{q(col)} IS NOT NULL", "3 DESC", str
        rec = f", SUM({q(recorded)}) AS recorded" if recorded else ""
        try:
            df = ws.query(f"SELECT {dim} AS k{rec}, SUM({q(m)}) AS value FROM clean WHERE {where} "
                          f"GROUP BY 1 ORDER BY {order if recorded or order == '1' else '2 DESC'} LIMIT 12")
        except SQLError:
            st.caption("This view could not be drawn.")
            return
        xs = [label(v) for v in df["k"]]
        fig = go.Figure()
        if recorded:
            fig.add_bar(x=xs, y=df["recorded"], name="As recorded", marker={"color": ui.BAR_GREY, "cornerradius": 6})
        fig.add_bar(x=xs, y=df["value"], name="Corrected" if recorded else m, marker={"color": ui.BLUE, "cornerradius": 6})
        fig.update_layout(barmode="group", bargap=0.35, bargroupgap=0.12, height=292,
                          margin={"t": 30, "b": 0, "l": 0, "r": 0}, paper_bgcolor="rgba(0,0,0,0)",
                          plot_bgcolor="rgba(0,0,0,0)", font={"family": "Inter, sans-serif", "color": "#3d4152", "size": 12},
                          legend={"orientation": "h", "x": 0, "y": 1.14, "font": {"size": 12}},
                          showlegend=bool(recorded),
                          hoverlabel={"bgcolor": "#15161a", "font": {"color": "#ffffff"}})
        fig.update_xaxes(showgrid=False, showline=False, ticks="", tickfont={"color": "#8b8fa3"})
        fig.update_yaxes(gridcolor="#eef0f6", zeroline=False, tickfont={"color": "#8b8fa3"})
        st.plotly_chart(fig, width="stretch", key="gchart", config={"displayModeBar": False})


def health_rings(s: orchestrator.Session) -> None:
    m, c = main_measure(s), counts(s)
    clean = s.workspace.df("clean")
    rows = c["rows"] or 1
    clean_rows = c["rows"] - c["flagged"]
    usable = int(clean[m].notna().sum()) if m else clean_rows
    items = [("Rows clean", clean_rows, clean_rows / rows, ui.BLUE, "up"),
             ((f"Usable for {m}" if m else "Usable rows"), usable, usable / rows, ui.BLUE_SOFT, "up"),
             ("Rows flagged", c["flagged"], c["flagged"] / rows, ui.RED, "down")]
    legend = "".join(
        f'<div class="lrow"><i style="background:{col}"></i><span>{escape(lbl)}</span><b>{n:,}</b>'
        f'<span class="chg {tone}">{pct * 100:.0f}%</span></div>' for lbl, n, pct, col, tone in items)
    st.markdown(
        f'<div class="w" style="height:404px;margin-bottom:16px"><div class="top"><div><div class="title">Data health</div>'
        f'<div class="sub">How clean your data is after the agents</div></div><span class="select-pill">This file</span></div>'
        f'<div class="rings">{ui.arcs([(p, col) for _, _, p, col, _ in items], size=200, width=12, gap=7)}'
        f'<div class="mid"><b>{clean_rows / rows * 100:.0f}%</b><span>rows clean</span></div></div>{legend}</div>', unsafe_allow_html=True)


def bubbles_card(s: orchestrator.Session) -> None:
    ws, m = s.workspace, main_measure(s)
    types = {c["column"]: c["type"] for c in ws.schema("clean")}
    roles = {c["column"]: c["role"] for c in s.profile["columns"]}
    cats = [c for c in types if roles.get(c) in ("location", "category") and "DATE" not in types[c]]
    cats.sort(key=lambda c: roles.get(c) != "location")
    if not (m and cats):
        st.markdown('<div class="w" style="height:360px"><div class="title">Top group</div>'
                    '<div class="sub">No category column to compare</div></div>', unsafe_allow_html=True)
        return
    c = cats[0]
    try:
        df = ws.query(f"SELECT {q(c)} AS k, SUM({q(m)}) AS value FROM clean WHERE {q(c)} IS NOT NULL "
                      f"GROUP BY 1 ORDER BY 2 DESC LIMIT 4")
    except SQLError:
        return
    if df.empty:
        return
    total = ws.df("clean")[m].sum() or 1
    spots = [(70, 6, 118), (8, 30, 66), (20, 96, 80), (98, 104, 62)]
    shades = [ui.BLUE, "#5a6bff", "#7d8bff", "#a3aeff"]
    bubbles = "".join(
        f'<span style="left:{x}px;top:{y}px;width:{d}px;height:{d}px;background:{shades[i]};z-index:{4 - i}">'
        f'{r["value"] / total * 100:.0f}%</span>'
        for i, ((_, r), (x, y, d)) in enumerate(zip(df.iterrows(), spots)))
    top_v = df["value"].max() or 1
    rows = "".join(f'<div class="brow"><span>{escape(str(r["k"]))}</span><span class="t">'
                   f'<i style="width:{r["value"] / top_v * 100:.0f}%"></i></span></div>' for _, r in df.iterrows())
    caveat = next((line for line in (s.profile.get("audit") or {}).get("sensitivity", [])
                   if f"leading {c} changes" in line), "")
    st.markdown(
        f'<div class="w" style="height:330px"><div class="top"><div><div class="title">Top {escape(c)}</div>'
        f'<div class="sub">Share of {escape(m)}</div></div><span class="select-pill">All time</span></div>'
        f'<div style="display:grid;grid-template-columns:200px 1fr;gap:14px;align-items:center;margin-top:12px">'
        f'<div class="bubbles">{bubbles}</div><div>{rows}</div></div>'
        + (f'<div class="caveat">{escape(caveat)}</div>' if caveat else "") + "</div>", unsafe_allow_html=True)


def team_row(s: orchestrator.Session) -> None:
    left, right = st.columns([2.05, 1], gap="small")
    with left:
        kpis(s)
        chart_card(s)
    with right:
        health_rings(s)
        bubbles_card(s)
    st.write("")


def activity_widget(s: orchestrator.Session) -> None:
    cls = {"finding": "find", "warning": "warn", "question": "qa", "answer": "qa"}
    entries = s.board.entries[-36:]
    dots = "".join(f'<span class="{cls.get(e.kind, "")}" title="{escape(e.agent + ": " + e.action)}">{e.id}</span>'
                   for e in entries)
    warns = sum(1 for e in s.board.entries if e.kind == "warning")
    st.markdown(
        f'<div class="w" style="height:330px"><div class="top"><div><div class="title">Agent activity</div>'
        f'<div class="sub">Every note on the whiteboard, in order</div></div>'
        f'<span class="chg down">{warns} to review</span></div>'
        f'<div class="dots">{dots}</div><div class="row"><div class="dlegend"><span><i></i>step</span>'
        f'<span><i class="find"></i>finding</span><span><i class="warn"></i>needs attention</span>'
        f'<span><i class="qa"></i>question</span></div>'
        f'<a class="btn-link" href="#workspace" target="_self">Open whiteboard</a></div></div>',
        unsafe_allow_html=True)


def health_widget(s: orchestrator.Session) -> None:
    ws = s.workspace
    touched = " ".join(f"{e.action} {e.detail}" for e in s.board.entries if e.agent in ("Cleaner", "Auditor"))
    clean = ws.df("clean")
    pills = []
    for col in ws.schema("raw"):
        name = col["column"]
        flagged = "quality_flags" in clean and clean["quality_flags"].fillna("").str.contains(
            rf"\b{re.escape(name)}\b", regex=True).any()
        missing = name in clean and clean[name].isna().any()
        mentioned = f"'{name}'" in touched
        state = "flag" if flagged or missing else "fixed" if mentioned else "clean"
        tip = {"flag": "Some values excluded, missing or flagged", "fixed": "Cleaned by the agents",
               "clean": "No problems found"}[state]
        pills.append((name, state, tip))
    n_ok = sum(1 for p in pills if p[1] != "flag")
    st.markdown(
        f'<div class="w" style="height:330px"><div class="top"><div><div class="title">Column health</div>'
        f'<div class="sub">Every column, checked</div></div>'
        f'{ui.ring(n_ok / len(pills) if pills else 0, f"{n_ok}/{len(pills)}", "", size=60)}</div>'
        + ui.health(pills) + "</div>", unsafe_allow_html=True)


def health_card(s: orchestrator.Session) -> None:
    anchor("activity")
    a, b = st.columns([1, 1], gap="small")
    with a:
        activity_widget(s)
    with b:
        health_widget(s)
    st.write("")


def ask_tab(s: orchestrator.Session) -> None:
    chat = st.session_state.setdefault("chat", [])
    if not chat and s.profile.get("suggested_questions"):
        st.markdown(ui.chips(["Try: " + qn for qn in s.profile["suggested_questions"][:3]]), unsafe_allow_html=True)
    for i, turn in enumerate(chat):
        with st.chat_message(turn["role"], avatar=":material/person:" if turn["role"] == "user" else ":material/smart_toy:"):
            st.markdown(turn["text"])
            for j, ch in enumerate(turn.get("charts", [])):
                st.plotly_chart(ch["figure"], width="stretch", key=f"ans-{i}-{j}", config={"displayModeBar": False})
            if turn.get("queries"):
                with st.expander(f"How I worked it out ({len(turn['queries'])} queries)"):
                    for qq in turn["queries"]:
                        st.caption(qq["purpose"])
                        st.code(qq["sql"], language="sql")
    question = st.chat_input("Ask a question about your data")
    if question:
        chat.append({"role": "user", "text": question})
        with st.spinner("Analyst is working..."):
            try:
                ans = s.analyst.ask(question)
                chat.append({"role": "assistant", "text": ans.text, "charts": ans.charts, "queries": ans.queries})
            except LLMError as e:
                chat.append({"role": "assistant", "text": f"Sorry, that failed: {e}"})
        st.rerun()


def charts_tab(s: orchestrator.Session) -> None:
    if not s.charts:
        st.info("No charts could be built for this data.")
    cols = st.columns(2, gap="medium")
    for i, ch in enumerate(s.charts):
        with cols[i % 2], card():
            st.plotly_chart(ch["figure"], width="stretch", key=f"chart-{i}", config={"displayModeBar": False})
            st.caption(ch["spec"]["why"])


def whiteboard_tab(s: orchestrator.Session) -> None:
    agents = list(dict.fromkeys(e.agent for e in s.board.entries))
    a, b, c = st.columns([3, 1, 1], vertical_alignment="bottom")
    pick = a.multiselect("Show agents", agents, default=agents)
    b.download_button("Markdown", s.board.to_markdown(), "whiteboard.md", icon=":material/download:", width="stretch")
    c.download_button("JSON", s.board.to_json(), "whiteboard.json", icon=":material/download:", width="stretch")
    cols = st.columns(2, gap="medium")
    shown = [e for e in s.board.entries if e.agent in pick]
    for i, e in enumerate(shown):
        with cols[i % 2]:
            render_entry(e)


def data_tab(s: orchestrator.Session) -> None:
    with card():
        st.markdown('<span class="eyebrow">Columns</span>', unsafe_allow_html=True)
        st.dataframe(pd.DataFrame(s.profile["columns"]), hide_index=True, width="stretch")
    with card():
        st.markdown('<span class="eyebrow">Cleaned data · first 200 rows</span>', unsafe_allow_html=True)
        st.dataframe(s.workspace.df("clean").head(200), width="stretch")


def main() -> None:
    s = st.session_state.get("session")
    header(s)
    if not s:
        welcome()
        return
    team_row(s)
    health_card(s)
    anchor("workspace")
    t1, t2, t3, t4 = st.tabs([":material/chat_bubble: Ask", ":material/bar_chart: Charts",
                                  ":material/edit_note: Whiteboard", ":material/table_view: Data"])
    with t1:
        ask_tab(s)
    with t2:
        charts_tab(s)
    with t3:
        whiteboard_tab(s)
    with t4:
        data_tab(s)


main()
