"""End-to-end tests. Offline mode runs for real; Claude mode runs against a fake client
so the wiring (structured outputs, tool loop, whiteboard, cost meter) is checked for free."""

import json
from pathlib import Path
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from cactus import orchestrator
from cactus.engine import SQLError, Workspace
from cactus.llm import LLM

SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "solar_sales_messy.csv"


def offline_session():
    ws = Workspace.from_path(SAMPLE)
    return orchestrator.run_pipeline(orchestrator.start(ws, offline=True))


def test_offline_pipeline_cleans_the_sample():
    s = offline_session()
    clean = s.workspace.df("clean")
    assert len(clean) == 600  # 12 duplicates removed
    assert pd.api.types.is_numeric_dtype(clean["Amount"])
    assert pd.api.types.is_datetime64_any_dtype(clean["Order Date"])
    assert set(clean["Province"]) == {"Gauteng", "Western Cape", "KwaZulu-Natal", "Eastern Cape", "Limpopo", "Unknown"}
    assert len(s.charts) >= 3
    agents = {e.agent for e in s.board.entries}
    assert {"Orchestrator", "Profiler", "Cleaner", "Visualiser"} <= agents
    assert all(e.why for e in s.board.entries)


def test_offline_questions():
    s = offline_session()
    ans = s.analyst.ask("total Amount by Province")
    assert "Gauteng" in ans.text and ans.queries
    assert "Channel" in s.analyst.ask("SELECT Channel, COUNT(*) AS n FROM clean GROUP BY 1").text


@pytest.mark.parametrize("sql", [
    "DROP TABLE clean",
    "SELECT 1; DROP TABLE clean",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM 'secrets.csv'",
    "COPY clean TO 'out.csv'",
    "ATTACH 'x.db'",
])
def test_sql_guard_blocks_unsafe_queries(sql):
    ws = Workspace.from_path(SAMPLE)
    with pytest.raises(SQLError):
        ws.query(sql)


# ---------------- Claude mode with a fake client ----------------

def text_msg(payload, stop="end_turn"):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return NS(content=[NS(type="text", text=text)], stop_reason=stop, model="claude-opus-5-5",
              usage=NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0,
                       cache_creation_input_tokens=0))


class FakeMessages:
    def __init__(self):
        self.calls = []
        self.analyst_turn = 0

    def create(self, **params):
        self.calls.append(params)
        system = params["system"] if isinstance(params["system"], str) else params["system"][0]["text"]
        if system.startswith("You are the Profiler"):
            return text_msg({
                "dataset_type": "solar product sales", "description": "Orders of solar products.",
                "row_grain": "one order", "reasoning": "Order IDs, products and amounts.",
                "columns": [
                    {"column": "Order ID", "role": "id", "target_type": "string", "meaning": "order"},
                    {"column": "Order Date", "role": "date", "target_type": "date", "meaning": "date"},
                    {"column": "Province", "role": "location", "target_type": "string", "meaning": "province"},
                    {"column": "Amount", "role": "currency", "target_type": "float", "meaning": "rand value"},
                    {"column": "Made Up", "role": "other", "target_type": "string", "meaning": "hallucinated"},
                ],
                "issues": [{"column": "Amount", "issue": "text money", "why_it_matters": "cannot sum"}],
                "suggested_questions": ["Which province sells most?"],
            })
        if system.startswith("You are the Cleaner"):
            null = {"case": None, "dayfirst": None, "strategy": None, "value": None, "new_name": None, "mapping": None}
            return text_msg({"summary": "Fix money, dates, provinces, duplicates.", "steps": [
                {**null, "op": "to_number", "column": "Amount", "why": "money as text"},
                {**null, "op": "to_date", "column": "Order Date", "why": "dates as text", "dayfirst": True},
                {**null, "op": "trim_whitespace", "column": "Province", "why": "spaces"},
                {**null, "op": "map_values", "column": "Province", "why": "variants", "mapping": [
                    {"from": "gauteng", "to": "Gauteng"}, {"from": "GAUTENG", "to": "Gauteng"},
                    {"from": "western cape", "to": "Western Cape"}, {"from": "KZN", "to": "KwaZulu-Natal"}]},
                {**null, "op": "to_number", "column": "Does Not Exist", "why": "bad step is skipped"},
                {**null, "op": "drop_duplicates", "column": None, "why": "double counting"},
            ]})
        if system.startswith("You are the Visualiser"):
            return text_msg({"charts": [
                {"title": "Revenue by month", "chart": "line", "x": "Order Date", "y": "Amount", "agg": "sum",
                 "color": None, "time_grain": "month", "top_n": None, "why": "trend"},
                {"title": "Revenue by province", "chart": "bar", "x": "Province", "y": "Amount", "agg": "sum",
                 "color": None, "time_grain": None, "top_n": 10, "why": "where"},
            ]})
        # Analyst: one query, then an answer.
        self.analyst_turn += 1
        if self.analyst_turn == 1:
            return NS(content=[NS(type="tool_use", id="tu_1", name="run_sql", input={
                "sql": "SELECT Province, SUM(Amount) AS revenue FROM clean GROUP BY 1 ORDER BY 2 DESC",
                "purpose": "Total revenue per province"})], stop_reason="tool_use", model="claude-opus-5-5",
                usage=NS(input_tokens=3000, output_tokens=100, cache_read_input_tokens=2500,
                         cache_creation_input_tokens=0))
        return text_msg("Gauteng sells the most. Missing provinces were left out [#5].")


def claude_session():
    fake = FakeMessages()
    llm = LLM(client=NS(beta=NS(messages=fake)))
    ws = Workspace.from_path(SAMPLE)
    s = orchestrator.run_pipeline(orchestrator.start(ws, llm=llm, offline=False))
    return s, fake


def test_claude_mode_wiring():
    s, fake = claude_session()
    # Every call uses the configured model and effort, structured outputs for planning, and the fallback beta.
    models = [c["model"] for c in fake.calls]
    assert models == ["claude-sonnet-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
    for call in fake.calls:
        assert call["output_config"]["effort"] in ("low", "medium")
        assert "thinking" not in call
        # Haiku has no server-side refusal fallback, so it is only sent to the others.
        assert ("fallbacks" in call) == (call["model"] != "claude-haiku-5-5")
    assert fake.calls[0]["output_config"]["format"]["type"] == "json_schema"
    # Hallucinated column dropped; skipped step logged as a warning, not a crash.
    assert "Made Up" not in [c["column"] for c in s.profile["columns"]]
    assert any(e.kind == "warning" and "Does Not Exist" in e.action for e in s.board.entries)
    clean = s.workspace.df("clean")
    assert pd.api.types.is_numeric_dtype(clean["Amount"]) and len(clean) == 600
    assert len(s.charts) == 2

    ans = s.analyst.ask("Which province sells the most?")
    assert ans.text.startswith("Gauteng") and ans.cited == [5]
    assert ans.queries[0]["rows"][0]["Province"] == "Gauteng"
    analyst_call = fake.calls[-1]
    assert analyst_call["model"] == "claude-opus-5-5" and analyst_call["output_config"]["effort"] == "medium"
    assert analyst_call["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert all(t["strict"] for t in analyst_call["tools"])
    # The tool result went back to the model in the same conversation.
    assert s.analyst.messages[2]["content"][0]["type"] == "tool_result"
    assert s.meter.calls == 5 and s.meter.cost_usd > 0


# ---------------- offline question reader ----------------

@pytest.fixture(scope="module")
def offline():
    return offline_session()


@pytest.mark.parametrize("question, expect_text, expect_sql", [
    ("total Amount by Province", "**Gauteng** has the highest total Amount", 'GROUP BY 1'),
    ("top 3 products by revenue", "**Battery 10kWh**", "LIMIT 3"),
    ("best selling product", "**Battery 10kWh**", 'SUM("Amount")'),
    ("which channel has the most orders", "**Store**", "COUNT(*)"),
    ("which province sells the least", "**Limpopo** has the lowest", "ORDER BY value ASC"),
    ("revenue per month", "The best month was", "DATE_TRUNC('month'"),
    ("sales growth over time", "went from", "change_pct"),
    ("revenue by quarter", "quarter", "DATE_TRUNC('quarter'"),
    ("average Amount in Gauteng in 2025", "The average Amount is", "YEAR(\"Order Date\") = 2025"),
    ("Gauteng vs Western Cape revenue", "Western Cape has", "IN ('Western Cape', 'Gauteng')"),
    ("share of revenue by Channel", "% of the total", "share_pct"),
    ("how many unique products", "is **5**", "COUNT(DISTINCT \"Product\")"),
    ("How many Battery 10kWh were sold?", "The total Qty is", 'SUM("Qty")'),
    ("revenue by product in Western Cape", "highest total Amount", "IN ('Western Cape')"),
    ("monthly orders for Online", "went from", "IN ('Online')"),
])
def test_offline_reader(offline, question, expect_text, expect_sql):
    ans = offline.analyst.ask(question)
    assert expect_text in ans.text, ans.text
    assert ans.queries and expect_sql in ans.queries[0]["sql"], ans.queries


def test_offline_reader_numbers_are_right(offline):
    clean = offline.workspace.df("clean")
    ans = offline.analyst.ask("total Amount by Province")
    top = ans.queries[0]["rows"][0]
    assert top["value"] == pytest.approx(clean.groupby("Province")["Amount"].sum().max(), abs=0.01)
    assert ans.charts  # grouped answers come with a chart


def test_offline_reader_overviews_and_help(offline):
    assert "600 rows" in offline.analyst.ask("give me a summary").text
    assert "missing values" in offline.analyst.ask("any missing values?").text
    assert "offline mode I can answer" in offline.analyst.ask("hello there").text


# ---------------- free OpenAI-compatible provider with a sloppy fake model ----------------

from cactus.free_llm import FreeLLM, FreeSettings, _extract_json  # noqa: E402
from cactus.repair import repair  # noqa: E402


def chat_reply(content=None, tool_calls=None):
    msg = NS(content=content, tool_calls=tool_calls)
    return NS(choices=[NS(message=msg)], usage=NS(prompt_tokens=900, completion_tokens=150))


class FakeChat:
    def __init__(self):
        self.calls = []
        self.analyst_turn = 0

    def create(self, **params):
        self.calls.append(params)
        system = params["messages"][0]["content"]
        if system.startswith("You are the Profiler"):
            # Fenced, chatty, missing fields, wrong-case enum, made-up column.
            return chat_reply('Sure! Here it is:\n```json\n{"dataset_type": "solar sales", "row_grain": "one order", '
                              '"columns": [{"column": "Amount", "role": "Currency"}, {"column": "Ghost", "role": "id"}], '
                              '"issues": [{"column": "Amount", "issue": "text money"}]}\n```')
        if system.startswith("You are the Cleaner"):
            return chat_reply('{"summary": "fix it", "steps": ['
                              '{"op": "to_number", "column": "Amount", "why": "money as text"},'
                              '{"op": "explode_everything", "column": "Amount"},'
                              '{"op": "standardise_case", "column": "Channel", "case": "TITLE"},'
                              '{"op": "drop_duplicates"}]}')
        if system.startswith("You are the Visualiser"):
            return chat_reply('{"charts": [{"title": "Revenue by channel", "chart": "bar", "x": "Channel", '
                              '"y": "Amount", "agg": "sum"}, {"chart": "pie", "x": "Channel"}]}')
        self.analyst_turn += 1
        if self.analyst_turn == 1:
            call = NS(id="call_1", function=NS(name="run_sql", arguments=json.dumps(
                {"sql": "SELECT Channel, SUM(Amount) AS revenue FROM clean GROUP BY 1 ORDER BY 2 DESC",
                 "purpose": "Revenue per channel"})))
            return chat_reply(None, [call])
        return chat_reply("Reseller brings in the most revenue.")


def test_extract_json_handles_chatty_replies():
    assert _extract_json('Here you go: {"a": {"b": "}"}} thanks') == {"a": {"b": "}"}}
    assert _extract_json('```json\n{"x": 1}\n```') == {"x": 1}


def test_repair_fills_and_drops():
    from cactus.agents.cleaner import SCHEMA
    fixed = repair({"steps": [{"op": "to_number", "column": "A", "extra": 1}]}, SCHEMA)
    step = fixed["steps"][0]
    assert step["case"] is None and "extra" not in step and fixed["summary"] is None


def test_free_provider_pipeline():
    fake = FakeChat()
    llm = FreeLLM(FreeSettings("groq", "https://example.invalid", "k", "openai/gpt-oss-120b", "openai/gpt-oss-120b"),
                  client=NS(chat=NS(completions=fake)))
    s = orchestrator.run_pipeline(orchestrator.start(Workspace.from_path(SAMPLE), llm=llm))
    assert s.profile["dataset_type"] == "solar sales"
    cols = {c["column"]: c for c in s.profile["columns"]}
    assert "Ghost" not in cols and cols["Amount"]["role"] == "currency"
    assert cols["Province"]["role"]  # skipped columns filled in by the rule-based guess
    clean = s.workspace.df("clean")
    assert pd.api.types.is_numeric_dtype(clean["Amount"]) and len(clean) == 600
    assert not any("explode" in e.action for e in s.board.entries)  # unknown operation never runs
    assert [c["spec"]["title"] for c in s.charts] == ["Revenue by channel"]  # invalid 'pie' chart dropped
    assert fake.calls[0]["response_format"] == {"type": "json_object"}

    ans = s.analyst.ask("Which channel makes the most?")
    assert ans.text.startswith("Reseller") and ans.queries[0]["rows"][0]["Channel"] == "Reseller"
    tool_msg = s.analyst.messages[-2]
    assert s.analyst._recent[-1][0] == "Which channel makes the most?"
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "call_1"
    assert s.meter.cost_usd == 0 and s.meter.calls == 5


def test_provider_choice(monkeypatch):
    from cactus import config, free_llm
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "GROQ_API_KEY", "GEMINI_API_KEY",
              "OPENROUTER_API_KEY", "CACTUS_FREE_API_KEY", "CACTUS_PROVIDER", "CACTUS_OFFLINE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(config, "claude_signed_in", lambda: True)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    assert not config.llm_enabled() and free_llm.detect().provider == "groq"  # free key beats a CLI sign-in
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert config.llm_enabled()  # a Claude key wins once it is added
    monkeypatch.setenv("CACTUS_PROVIDER", "groq")
    assert not config.llm_enabled() and free_llm.detect().provider == "groq"


def test_groq_key_on_the_claude_line_is_moved(monkeypatch):
    from cactus import config, free_llm
    for k in ("GROQ_API_KEY", "CACTUS_PROVIDER", "CACTUS_OFFLINE", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "gsk_abc123")
    config._move_misplaced_keys()
    assert not config.claude_key_set()
    assert free_llm.detect().provider == "groq" and free_llm.detect().api_key == "gsk_abc123"


# ---------------- data quality test file vs the reference report ----------------

DQ = Path(__file__).resolve().parent / "data" / "data_quality_test.csv"


@pytest.fixture(scope="module")
def dq():
    return orchestrator.run_pipeline(orchestrator.start(Workspace.from_path(DQ), offline=True))


def test_dq_totals_match_reference_report(dq):
    c = dq.workspace.df("clean")
    assert len(c) == 261                                  # 262 rows less 1 exact duplicate
    assert c["revenue_ZAR"].notna().sum() == 254          # revenue-eligible records
    assert c["revenue_ZAR"].sum() == pytest.approx(42824.10, abs=0.01)
    by = lambda col: pytest.approx(c.groupby(col)["revenue_ZAR"].sum().to_dict(), abs=0.011)  # report rounds to cents
    assert {"Johannesburg": 15459.19, "Pretoria": 12889.28, "Centurion": 7396.63, "Soweto": 7079.00} == by("region")
    assert {"Sandwich": 12552.65, "Coffee": 11703.92, "Tea": 8285.75, "Juice": 5397.70, "Muffin": 4884.08} == by("product")
    assert {"In-store": 19090.88, "Delivery": 13648.60, "Online": 10084.61} == by("sales_channel")
    monthly = c.groupby(c["date"].dt.month)["revenue_ZAR"].agg(["sum", "count"]).round(2)
    assert monthly["sum"].to_dict() == {1: 7408.12, 2: 9227.14, 3: 9544.78, 4: 5818.02, 5: 6014.81, 6: 4529.62}
    assert monthly["count"].to_dict() == {1: 50, 2: 43, 3: 55, 4: 36, 5: 37, 6: 32}
    assert c["customer_rating"].count() == 256 and c["customer_rating"].mean() == pytest.approx(2.95, abs=0.005)


def test_dq_issues_are_logged_with_ids(dq):
    board = " ".join(f"{e.action} {e.why} {e.detail}" for e in dq.board.entries if e.agent == "Auditor")
    for expected in ["TX0083", "TX_DUPLICATE_LOOKALIKE", "'cofee' to 'Coffee'", "TX0042: '31/02/2026'",
                     "TX0073: 0", "TX0156: -15", "TX0091: 1.5", "TX0215: -0.1", "TX0131: 8",
                     "TX0106 recorded 9,999.00, should be 182.88", "TX0231", "TX0161",
                     "leading region changes from Johannesburg to Pretoria", "39,824.10"]:
        assert expected in board, expected
    c = dq.workspace.df("clean")
    assert set(c["region"]) == {"Johannesburg", "Pretoria", "Centurion", "Soweto"}
    assert c.loc[c["is_outlier"], "transaction_id"].tolist() == ["TX0161"]
    assert c.loc[c["transaction_id"] == "TX0106", "revenue_ZAR_recorded"].item() == 9999.0


def test_dq_charts_and_answers_use_clean_revenue(dq):
    titles = [ch["spec"]["title"] for ch in dq.charts]
    assert titles[0] == "revenue_ZAR per month" and not any("recorded" in t for t in titles)
    ans = dq.analyst.ask("total revenue by region")
    assert "**Johannesburg**" in ans.text and "Pretoria" in ans.text and "Caution" in ans.text
    assert "impossible date" in dq.analyst.ask("revenue per month").text
    assert "42,824.10" in dq.analyst.ask("total revenue").text
