"""Cactus Analytics: upload a file, watch the agents work on the whiteboard, then ask questions.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cactus import config, free_llm, orchestrator
from cactus.engine import Workspace
from cactus.llm import LLMError
from cactus.whiteboard import Entry

st.set_page_config(page_title="Cactus Analytics", page_icon="🌵", layout="wide")

AGENT_ICONS = {"Orchestrator": "🧭", "Profiler": "🔎", "Cleaner": "🧹", "Auditor": "🛡️", "Visualiser": "📊",
               "Analyst": "💬"}
KIND_STYLE = {"warning": "⚠️ ", "finding": "💡 ", "question": "❓ ", "answer": "✅ "}


def render_entry(e: Entry) -> None:
    icon = AGENT_ICONS.get(e.agent, "•")
    with st.container(border=True):
        st.markdown(f"**#{e.id} {icon} {e.agent}** · {KIND_STYLE.get(e.kind, '')}{e.action}")
        st.caption(f"Why: {e.why}")
        if e.detail and e.kind != "answer":
            st.write(e.detail)
        if e.code:
            with st.expander("Code"):
                st.code(e.code, language="sql" if e.code.lstrip().upper().startswith(("SELECT", "WITH", "DESCRIBE", "CREATE")) else "python")


def sidebar() -> None:
    with st.sidebar:
        st.header("🌵 Cactus Analytics")
        st.write("A team of agents that profile, clean, chart and answer questions about your data.")
        free = free_llm.detect()
        if config.llm_enabled():
            st.success("Claude agents are on.")
            st.caption("  \n".join(f"{name}: {a.model} ({a.effort} effort)" for name, a in [
                ("Profiler", config.PROFILER), ("Cleaner", config.CLEANER),
                ("Visualiser", config.VISUALISER), ("Analyst", config.ANALYST)]))
        elif free:
            st.success(f"Free cloud model is on: {free.provider}.")
            st.caption(f"Model: {free.model}" + (f"  \nAnalyst: {free.analyst_model}" if free.analyst_model != free.model else ""))
            st.warning("Free tiers may keep and learn from what you send. Use sample or public data, not client data.")
        else:
            st.info("Offline mode: no API key, so rule-based agents run instead. "
                    "Everything works; questions are read by built-in rules (top N, trends, filters, comparisons, "
                    "shares), so unusual phrasings may not be understood.")
        s = st.session_state.get("session")
        if s and s.meter:
            m = s.meter
            if getattr(s.llm, "kind", "") == "openai":
                st.metric("Cost this session", "Free")
            else:
                st.metric("Estimated Claude cost this session", f"${m.cost_usd:.4f}")
            st.caption(f"{m.calls} calls · {m.input_tokens:,} in · {m.output_tokens:,} out · "
                       f"{m.cache_read_tokens:,} from cache")
            if m.by_agent:
                st.caption(" · ".join(f"{a}: ${c:.4f}" for a, c in m.by_agent.items()))
        st.divider()
        st.caption(f"Each agent sees at most {config.SAMPLE_ROWS} sample rows plus stats; "
                   "the full data stays on this server.")


def upload_section() -> None:
    col1, col2 = st.columns([3, 1])
    with col1:
        file = st.file_uploader("Upload a CSV, Excel, JSON or Parquet file",
                                type=["csv", "txt", "xlsx", "xls", "json", "parquet"])
    with col2:
        st.write("")
        st.write("")
        use_sample = st.button("Try the sample sales file", width="stretch")

    source = None
    if file is not None and st.session_state.get("loaded_name") != file.name:
        source = (file.getvalue(), file.name)
    elif use_sample:
        with open("sample_data/solar_sales_messy.csv", "rb") as f:
            source = (f.read(), "solar_sales_messy.csv")
    if source is None:
        return

    data, name = source
    try:
        ws = Workspace.from_upload(data, name)
    except Exception as e:
        st.error(f"Could not read that file: {e}")
        return
    st.session_state.loaded_name = name
    st.session_state.chat = []
    run(ws)


def run(ws: Workspace) -> None:
    live = st.empty()
    feed: list[Entry] = []

    def on_write(e: Entry) -> None:
        feed.append(e)
        with live.container():
            st.caption("Whiteboard (live)")
            for entry in feed[-4:]:
                render_entry(entry)

    session = orchestrator.start(ws, on_write=on_write)
    try:
        with st.status("Agents are working...", expanded=True) as status:
            orchestrator.run_pipeline(session, on_stage=lambda msg: status.update(label=msg + "..."))
            status.update(label="Done. Ask a question below.", state="complete", expanded=False)
    except LLMError as e:
        st.error(str(e))
        return
    live.empty()
    st.session_state.session = session


def overview_tab(s: orchestrator.Session) -> None:
    p = s.profile
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Data type", p["dataset_type"])
    c2.metric("Rows (raw → clean)", f"{s.cleaning['rows_before']:,} → {s.cleaning['rows_after']:,}")
    c3.metric("Columns", len(s.workspace.schema("clean")))
    c4.metric("Issues found", len(p["issues"]))
    st.write(p["description"], f"One row = {p['row_grain']}.")
    st.subheader("Columns")
    st.dataframe(pd.DataFrame(p["columns"]), hide_index=True, width="stretch")
    st.subheader("Cleaned data (first 200 rows)")
    st.dataframe(s.workspace.df("clean").head(200), width="stretch")
    st.download_button("Download cleaned CSV", s.workspace.df("clean").to_csv(index=False),
                       file_name=f"{s.workspace.name}_clean.csv", mime="text/csv")


def charts_tab(s: orchestrator.Session) -> None:
    if not s.charts:
        st.info("No charts could be built for this data.")
    cols = st.columns(2)
    for i, ch in enumerate(s.charts):
        with cols[i % 2]:
            st.plotly_chart(ch["figure"], width="stretch", key=f"chart-{i}")
            st.caption(ch["spec"]["why"])


def whiteboard_tab(s: orchestrator.Session) -> None:
    agents = sorted({e.agent for e in s.board.entries})
    pick = st.multiselect("Show agents", agents, default=agents)
    for e in s.board.entries:
        if e.agent in pick:
            render_entry(e)
    c1, c2 = st.columns(2)
    c1.download_button("Export whiteboard (Markdown)", s.board.to_markdown(), "whiteboard.md")
    c2.download_button("Export whiteboard (JSON)", s.board.to_json(), "whiteboard.json")


def ask_tab(s: orchestrator.Session) -> None:
    chat = st.session_state.setdefault("chat", [])
    if not chat and s.profile.get("suggested_questions"):
        st.caption("Suggested: " + " · ".join(s.profile["suggested_questions"][:4]))
    for i, turn in enumerate(chat):
        with st.chat_message(turn["role"]):
            st.markdown(turn["text"])
            for j, ch in enumerate(turn.get("charts", [])):
                st.plotly_chart(ch["figure"], width="stretch", key=f"ans-{i}-{j}")
            if turn.get("queries"):
                with st.expander(f"How I worked it out ({len(turn['queries'])} queries)"):
                    for q in turn["queries"]:
                        st.caption(q["purpose"])
                        st.code(q["sql"], language="sql")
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


def main() -> None:
    sidebar()
    st.title("🌵 Cactus Analytics")
    upload_section()
    s = st.session_state.get("session")
    if not s:
        st.write("Upload a file or try the sample. The agents will work out what the data is, clean it, "
                 "chart it, and write every decision on the whiteboard. Then ask them anything about it.")
        return
    t1, t2, t3, t4 = st.tabs(["💬 Ask", "📊 Charts", "🧠 Whiteboard", "🔎 Data"])
    with t1:
        ask_tab(s)
    with t2:
        charts_tab(s)
    with t3:
        whiteboard_tab(s)
    with t4:
        overview_tab(s)


main()
