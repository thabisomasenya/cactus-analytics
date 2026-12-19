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

st.set_page_config(page_title="Cactus Analytics", page_icon="🌵", layout="wide", initial_sidebar_state="collapsed")
st.markdown(ui.CSS, unsafe_allow_html=True)

AGENT_ICONS = {"Orchestrator": "🧭", "Profiler": "🔎", "Cleaner": "🧹", "Auditor": "🛡️", "Visualiser": "📊",
               "Analyst": "💬"}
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
            f'{ui.badge(AGENT_ICONS.get(e.agent, "•") + " " + e.agent, "info")}{badge}</div>'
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


def header() -> None:
    left, right = st.columns([4, 1.4], vertical_alignment="center")
    with left:
        st.markdown('<div class="eyebrow">🌵 Cactus Analytics</div>'
                    '<div class="title-xl" style="font-size:34px">Your data team</div>', unsafe_allow_html=True)
    with right:
        st.markdown(f'<div style="text-align:right">{provider_badge()}</div>', unsafe_allow_html=True)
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
                        + ui.chips(["🔎 Profile", "🧹 Clean", "🛡️ Audit", "📊 Chart", "💬 Ask"]),
                        unsafe_allow_html=True)
            st.write("")
            if st.button("▶  Try the sample sales file", width="stretch"):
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


def hero(s: orchestrator.Session) -> None:
    p = s.profile
    warnings = sum(1 for e in s.board.entries if e.kind == "warning")
    status = ui.badge("Checked", "good", dot=True) if not warnings else ui.badge(f"{warnings} notes to review", "warn", dot=True)
    with card():
        a, b = st.columns([2.2, 1], gap="large", vertical_alignment="bottom")
        with a:
            st.markdown(
                f'<div class="row"><span class="eyebrow">Dataset</span>{status}</div>'
                f'<div class="title-xl">{escape(s.workspace.name.replace("_", " ").title())}</div>'
                f'<div class="subtitle">{escape(p["dataset_type"].capitalize())} · one row = {escape(p["row_grain"])}</div>'
                + ui.chips([f"▤ {s.cleaning['rows_before']:,} → {s.cleaning['rows_after']:,} rows",
                            f"▦ {len(s.workspace.schema('clean'))} columns",
                            f"⚑ {len(p['issues'])} issues found"]),
                unsafe_allow_html=True)
        with b:
            with st.popover("⤒  Upload another file", width="stretch"):
                file = st.file_uploader("Upload", type=["csv", "txt", "xlsx", "xls", "json", "parquet"],
                                        label_visibility="collapsed", key="reupload")
                if file is not None and st.session_state.get("loaded_name") != file.name:
                    load(file.getvalue(), file.name)
                if st.button("Use the sample file", width="stretch"):
                    with open(SAMPLE, "rb") as f:
                        load(f.read(), "solar_sales_messy.csv")
            st.download_button("⤓  Download cleaned CSV", s.workspace.df("clean").to_csv(index=False),
                               file_name=f"{s.workspace.name}_clean.csv", mime="text/csv", width="stretch")


def kpis(s: orchestrator.Session) -> None:
    ws, m = s.workspace, main_measure(s)
    clean = ws.df("clean")
    fixes = sum(1 for e in s.board.entries if e.agent in ("Cleaner", "Auditor") and e.kind == "step"
                and not e.action.startswith(("Wrote", "Saved", "Reconciled", "Read")))
    flagged = int(clean["quality_flags"].notna().sum()) if "quality_flags" in clean else 0
    cards = []
    if m:
        total = clean[m].sum()
        cards.append(ui.kpi(ui.fmt_value(round(total, 2), m), f"total {m}", "◎",
                            f"from {int(clean[m].notna().sum()):,} usable rows"))
    cards.append(ui.kpi(f"{len(clean):,}", "records", "▤", f"{s.cleaning['rows_before'] - len(clean):,} removed"))
    cards.append(ui.kpi(str(fixes), "fixes applied", "✓", "by the Cleaner and Auditor"))
    cards.append(ui.kpi(f"{flagged:,}", "rows flagged", "⚑", "kept, marked for review"))
    for col, html in zip(st.columns(len(cards), gap="medium"), cards):
        col.markdown(html, unsafe_allow_html=True)
    st.write("")


def overview_cards(s: orchestrator.Session) -> None:
    ws, m = s.workspace, main_measure(s)
    types = {c["column"]: c["type"] for c in ws.schema("clean")}
    roles = {c["column"]: c["role"] for c in s.profile["columns"]}
    dates = [c for c, t in types.items() if "DATE" in t or "TIMESTAMP" in t]
    cats = [c for c in types if roles.get(c) in ("location", "category") and c not in dates]
    cats.sort(key=lambda c: roles.get(c) != "location")
    left, right = st.columns(2, gap="medium")
    if m and dates:
        try:
            df = ws.query(f"SELECT DATE_TRUNC('month', CAST({q(dates[0])} AS TIMESTAMP)) AS period, SUM({q(m)}) AS value "
                          f"FROM clean WHERE {q(dates[0])} IS NOT NULL GROUP BY 1 ORDER BY 1", limit=60)
            if len(df) >= 2:
                with left, card():
                    best = df.loc[df["value"].idxmax()]
                    st.markdown(f'<div class="row"><span class="eyebrow">📈 Trend · per month</span>'
                                f'{ui.badge("Best: " + pd.Timestamp(best["period"]).strftime("%b %Y"), "info")}</div>'
                                f'<div class="kpi-value" style="text-align:left">{escape(ui.fmt_value(round(best["value"], 2), m))}</div>'
                                f'<div class="kpi-sub">{escape(m)} in the best month</div>', unsafe_allow_html=True)
                    fig = build_figure({"title": "", "chart": "line", "x": "period", "y": m, "agg": "sum",
                                        "color": None, "time_grain": "month"}, df)
                    fig.update_layout(height=220, margin={"t": 10, "b": 0, "l": 0, "r": 0})
                    fig.update_xaxes(title=None)
                    fig.update_yaxes(title=None)
                    st.plotly_chart(fig, width="stretch", key="trend-card", config={"displayModeBar": False})
        except SQLError:
            pass
    if m and cats:
        c = cats[0]
        try:
            df = ws.query(f"SELECT {q(c)}, SUM({q(m)}) AS value FROM clean WHERE {q(c)} IS NOT NULL "
                          f"GROUP BY 1 ORDER BY 2 DESC LIMIT 8")
            if len(df) >= 2:
                share = df["value"].iloc[0] / df["value"].sum() * 100
                caveat = next((line for line in (s.profile.get("audit") or {}).get("sensitivity", [])
                               if f"leading {c} changes" in line), "")
                tag = ui.badge("Leader changes without flagged rows", "warn") if caveat else \
                    ui.badge(f"{share:.0f}% of total", "good")
                with right, card():
                    st.markdown(f'<div class="row"><span class="eyebrow">🏆 Top {escape(c)}</span>{tag}</div>'
                                f'<div class="kpi-value" style="text-align:left">{escape(str(df[c].iloc[0]))}</div>'
                                f'<div class="kpi-sub">{escape(ui.fmt_value(round(df["value"].iloc[0], 2), m))} {escape(m)}'
                                f' · {share:.0f}% of total</div>'
                                + (f'<div class="kpi-sub" style="color:#a1640b">{escape(caveat)}</div>' if caveat else ""),
                                unsafe_allow_html=True)
                    fig = build_figure({"title": "", "chart": "bar", "x": c, "y": m, "agg": "sum", "color": None}, df)
                    fig.update_layout(height=220, margin={"t": 24, "b": 0, "l": 0, "r": 0})
                    fig.update_xaxes(title=None)
                    fig.update_yaxes(title=None, showticklabels=False, showgrid=False)
                    st.plotly_chart(fig, width="stretch", key="top-card", config={"displayModeBar": False})
        except SQLError:
            pass

    # Column health, one pill per column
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
    with card():
        st.markdown('<div class="row"><span class="eyebrow">Column health</span>'
                    f'<span class="eyebrow">{sum(1 for p in pills if p[1] == "clean")} of {len(pills)} clean as uploaded</span></div>'
                    + ui.health(pills), unsafe_allow_html=True)
    st.write("")


def ask_tab(s: orchestrator.Session) -> None:
    chat = st.session_state.setdefault("chat", [])
    if not chat and s.profile.get("suggested_questions"):
        st.markdown(ui.chips(["Try: " + qn for qn in s.profile["suggested_questions"][:3]]), unsafe_allow_html=True)
    for i, turn in enumerate(chat):
        with st.chat_message(turn["role"], avatar="🧑" if turn["role"] == "user" else "🌵"):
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
    b.download_button("⤓  Markdown", s.board.to_markdown(), "whiteboard.md", width="stretch")
    c.download_button("⤓  JSON", s.board.to_json(), "whiteboard.json", width="stretch")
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
    header()
    s = st.session_state.get("session")
    if not s:
        welcome()
        return
    hero(s)
    kpis(s)
    overview_cards(s)
    t1, t2, t3, t4 = st.tabs(["💬  Ask", "📊  Charts", "🧠  Whiteboard", "🔎  Data"])
    with t1:
        ask_tab(s)
    with t2:
        charts_tab(s)
    with t3:
        whiteboard_tab(s)
    with t4:
        data_tab(s)


main()
