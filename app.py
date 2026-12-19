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


def header(s: orchestrator.Session | None) -> None:
    st.markdown(ui.rail("overview", status_title()), unsafe_allow_html=True)
    anchor("overview")
    left, right = st.columns([3, 2], vertical_alignment="center")
    with left:
        sub = "Cactus Analytics" if not s else \
            f"Cactus Analytics · {s.workspace.name.replace('_', ' ').title()}"
        st.markdown(f'<div class="page-title">Overview</div><div class="eyebrow">{escape(sub)}</div>',
                    unsafe_allow_html=True)
    with right, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                             key="round-head"):
        st.markdown(provider_badge(), unsafe_allow_html=True)
        if s:
            st.markdown('<a class="pill-link" href="#workspace" target="_self">Ask a question</a>',
                        unsafe_allow_html=True)
            upload_popover("＋", "round-upload")
            st.download_button("⤓", s.workspace.df("clean").to_csv(index=False), key="round-csv",
                               file_name=f"{s.workspace.name}_clean.csv", mime="text/csv",
                               help="Download the cleaned CSV")
    st.write("")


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


def kpis(s: orchestrator.Session) -> None:
    """Top row of widgets: the headline total, data health and flagged rows."""
    anchor("widgets")
    m, c = main_measure(s), counts(s)
    clean = s.workspace.df("clean")
    a, b, d = st.columns([2, 1, 1], gap="small")
    with a:
        if m:
            usable = int(clean[m].notna().sum())
            total = ui.fmt_value(round(clean[m].sum(), 2), m)
            prefix, num = (total[0], total[1:]) if total.startswith("R") else ("", total)
            big = (f'<span class="u" style="margin:0 4px 0 0">{prefix}</span>' if prefix else "") + escape(num)
            head = f'<div class="k">Total {escape(m)}</div><div class="big">{big}</div>'
            ring_html = ui.ring(usable / c["rows"] if c["rows"] else 0, f"{usable}", "usable rows", size=78)
        else:
            head = f'<div class="k">Records</div><div class="big">{c["rows"]:,}</div>'
            ring_html = ""
        st.markdown(
            f'<div class="w" style="height:212px"><div class="corner">{ring_html}</div>{head}'
            f'<div class="stats3"><div><div class="k">Records</div><div class="v">{c["rows"]:,}<small>rows</small></div></div>'
            f'<div><div class="k">Removed</div><div class="v">{c["removed"]:,}<small>rows</small></div></div>'
            f'<div><div class="k">Fixes applied</div><div class="v">{c["fixes"]}<small>steps</small></div></div></div></div>',
            unsafe_allow_html=True)
    clean_rows = c["rows"] - c["flagged"]
    pct = clean_rows / c["rows"] if c["rows"] else 0
    with b:
        st.markdown(
            f'<div class="w dark" style="height:212px"><div class="k">Data health</div>'
            f'<div class="corner">{ui.ring(pct, "✓", "", size=64, track="#3a3a3c", color=ui.LIME, width=6)}</div>'
            f'<div class="big" style="margin-top:44px;color:{ui.LIME}">{pct * 100:.0f}<span class="u">%</span></div>'
            f'<div class="k" style="margin-top:6px">{clean_rows:,} of {c["rows"]:,} rows clean</div></div>',
            unsafe_allow_html=True)
    share = c["flagged"] / c["rows"] if c["rows"] else 0
    with d:
        st.markdown(
            f'<div class="w" style="height:212px"><div class="k">Rows flagged</div>'
            f'<div class="big md" style="margin-top:6px">'
            f'{c["flagged"]:,}<span class="u">rows · {share * 100:.0f}%</span></div>'
            f'{ui.meter(share)}<div class="k">Kept, and marked for review</div></div>', unsafe_allow_html=True)
    st.write("")


def agents_widget(s: orchestrator.Session) -> None:
    agents = [a for a in AGENT_ICONS if a != "Orchestrator"]
    notes = {a: [e for e in s.board.entries if e.agent == a] for a in agents}
    pick = st.session_state.get("agent_pick", "Auditor" if notes.get("Auditor") else agents[0])
    with st.container(border=True, key="card-agents", height=372):
        st.markdown('<div class="wk">Your agents</div>', unsafe_allow_html=True)
        with st.container(horizontal=True, gap=None, wrap=False, key="agentrow"):
            for a in agents:
                key = f"agent-on-{a}" if a == pick else f"agent-{a}"
                if st.button(AGENT_ICONS[a], key=key, help=a):
                    st.session_state.agent_pick = a
                    st.rerun()
        mine = notes.get(pick, [])
        warn = sum(1 for e in mine if e.kind == "warning")
        last = next((e for e in reversed(mine) if e.kind == "warning"), mine[-1] if mine else None)
        st.markdown(
            f'<div class="big md" style="margin-top:8px">{escape(pick)}</div>'
            f'<div class="k" style="margin:2px 0 10px">{len(mine)} notes'
            + (f' · <span style="color:{ui.ORANGE}">{warn} need attention</span>' if warn else "") + '</div>'
            + (f'<div class="note"><b>Latest:</b> {escape(last.action)}</div>'
               f'<div class="note" style="color:#8a8a8e">{escape(last.why if len(last.why) <= 140 else last.why[:137] + "...")}</div>' if last else
               '<div class="note">No notes yet. Ask a question to wake the Analyst.</div>'),
            unsafe_allow_html=True)


def _dark_fig(fig):
    """Restyle a chart for a dark tile: lime line and leader, grey bars, light axes."""
    for tr in fig.data:
        if tr.type == "scatter":
            tr.update(line={"color": ui.LIME, "width": 2.5}, fillcolor="rgba(200,240,60,0.12)",
                      marker={"color": ui.LIME, "size": 8, "line": {"color": ui.INK, "width": 2}})
        elif tr.type == "bar":
            vals = list(tr.y)
            lead = vals.index(max(vals)) if vals else -1
            tr.update(marker={"color": [ui.LIME if i == lead else "#48484a" for i in range(len(vals))],
                              "cornerradius": 8}, textfont={"color": "#ffffff"})
    fig.update_layout(height=230, margin={"t": 24, "b": 0, "l": 0, "r": 0}, font={"color": "#ffffff"},
                      hoverlabel={"bgcolor": "#ffffff", "font": {"color": ui.INK}})
    fig.update_xaxes(title=None, tickfont={"color": "#a1a1a6"})
    fig.update_yaxes(title=None, tickfont={"color": "#a1a1a6"}, gridcolor="#3a3a3c")
    return fig


def chart_widget(s: orchestrator.Session) -> None:
    ws, m = s.workspace, main_measure(s)
    types = {c["column"]: c["type"] for c in ws.schema("clean")}
    roles = {c["column"]: c["role"] for c in s.profile["columns"]}
    dates = [c for c, t in types.items() if "DATE" in t or "TIMESTAMP" in t]
    cats = [c for c in types if roles.get(c) in ("location", "category") and c not in dates]
    cats.sort(key=lambda c: roles.get(c) != "location")
    with st.container(key="wdark-chart", height=372):
        if not m:
            st.markdown('<div class="wdk">No numeric measure found to chart.</div>', unsafe_allow_html=True)
            return
        views = (["Per month"] if dates else []) + [f"By {c}" for c in cats[:4]]
        top, pickcol = st.columns([1.3, 1], vertical_alignment="center")
        top.markdown(f'<div class="wdk">{escape(m)}</div><div class="serif" style="font-size:22px;font-weight:600">'
                     'What the Visualiser found</div>', unsafe_allow_html=True)
        if not views:
            return
        view = pickcol.selectbox("View", views, label_visibility="collapsed", key="gview")
        try:
            if view == "Per month":
                df = ws.query(f"SELECT DATE_TRUNC('month', CAST({q(dates[0])} AS TIMESTAMP)) AS period, "
                              f"SUM({q(m)}) AS value FROM clean WHERE {q(dates[0])} IS NOT NULL GROUP BY 1 ORDER BY 1",
                              limit=60)
                fig = build_figure({"title": "", "chart": "line", "x": "period", "y": m, "agg": "sum",
                                    "color": None, "time_grain": "month"}, df)
            else:
                c = view[3:]
                df = ws.query(f"SELECT {q(c)}, SUM({q(m)}) AS value FROM clean WHERE {q(c)} IS NOT NULL "
                              f"GROUP BY 1 ORDER BY 2 DESC LIMIT 8")
                fig = build_figure({"title": "", "chart": "bar", "x": c, "y": m, "agg": "sum", "color": None}, df)
        except (SQLError, ValueError, IndexError):
            st.markdown('<div class="wdk">This view could not be drawn.</div>', unsafe_allow_html=True)
            return
        st.plotly_chart(_dark_fig(fig), width="stretch", key="gchart", config={"displayModeBar": False})


def leader_widget(s: orchestrator.Session) -> None:
    ws, m = s.workspace, main_measure(s)
    types = {c["column"]: c["type"] for c in ws.schema("clean")}
    roles = {c["column"]: c["role"] for c in s.profile["columns"]}
    cats = [c for c in types if roles.get(c) in ("location", "category") and "DATE" not in types[c]]
    cats.sort(key=lambda c: roles.get(c) != "location")
    if not (m and cats):
        st.markdown('<div class="w" style="height:372px"><div class="k">Top group</div>'
                    '<div class="note">No category column to compare.</div></div>', unsafe_allow_html=True)
        return
    c = cats[0]
    try:
        df = ws.query(f"SELECT {q(c)}, SUM({q(m)}) AS value FROM clean WHERE {q(c)} IS NOT NULL "
                      f"GROUP BY 1 ORDER BY 2 DESC LIMIT 5")
    except SQLError:
        return
    if df.empty:
        return
    total = df["value"].sum()
    share = df["value"].iloc[0] / total * 100 if total else 0
    caveat = next((line for line in (s.profile.get("audit") or {}).get("sensitivity", [])
                   if f"leading {c} changes" in line), "")
    top_v = df["value"].max()
    bars = "".join(
        f'<div class="hbar{" lead" if i == 0 else ""}"><span class="nm">{escape(str(r[c]))}</span>'
        f'<span class="t"><i style="width:{(r["value"] / top_v * 100) if top_v else 0:.0f}%"></i></span>'
        f'<span class="n">{escape(ui.fmt_value(round(r["value"]), m).split(".")[0])}</span></div>'
        for i, r in df.iterrows())
    st.markdown(
        f'<div class="w" style="height:372px"><div class="corner"><a class="arrow" href="#workspace" target="_self">↗</a></div>'
        f'<div class="k">Top {escape(c)}</div><div class="big md" style="margin-top:6px">{escape(str(df[c].iloc[0]))}</div>'
        f'<div class="k" style="margin:4px 0 12px">{share:.0f}% of the top {len(df)}</div>{bars}'
        + (f'<div class="caveat">{escape(caveat)}</div>' if caveat else "") + "</div>",
        unsafe_allow_html=True)


def team_row(s: orchestrator.Session) -> None:
    a, b, c = st.columns([1, 2, 1], gap="small")
    with a:
        agents_widget(s)
    with b:
        chart_widget(s)
    with c:
        leader_widget(s)
    st.write("")


def activity_widget(s: orchestrator.Session) -> None:
    cls = {"finding": "find", "warning": "warn", "question": "qa", "answer": "qa"}
    entries = s.board.entries[-36:]
    dots = "".join(f'<span class="{cls.get(e.kind, "")}" title="{escape(e.agent + ": " + e.action)}">{e.id}</span>'
                   for e in entries)
    warns = sum(1 for e in s.board.entries if e.kind == "warning")
    st.markdown(
        f'<div class="w dark" style="height:330px"><div class="row"><div><div class="k">Whiteboard</div>'
        f'<div class="serif" style="font-size:24px;font-weight:600">Agent activity</div></div>'
        f'<span class="badge dark">{len(s.board.entries)} notes · {warns} to review</span></div>'
        f'<div class="dots">{dots}</div><div class="row"><div class="dlegend"><span><i></i>step</span>'
        f'<span><i class="find"></i>finding</span><span><i class="warn"></i>needs attention</span>'
        f'<span><i class="qa"></i>question</span></div>'
        f'<a class="pill-link lime" href="#workspace" target="_self">Open whiteboard ↗</a></div></div>',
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
    n_clean = sum(1 for p in pills if p[1] == "clean")
    st.markdown(
        f'<div class="w" style="height:330px"><div class="corner">'
        f'{ui.ring(n_clean / len(pills) if pills else 0, f"{n_clean}/{len(pills)}", "clean", size=64)}</div>'
        f'<div class="k">Column health</div><div class="serif" style="font-size:24px;font-weight:600">'
        f'Every column, checked</div>' + ui.health(pills) + "</div>", unsafe_allow_html=True)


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
    sidebar()
    s = st.session_state.get("session")
    header(s)
    if not s:
        welcome()
        return
    kpis(s)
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
