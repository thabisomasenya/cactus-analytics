# 🌵 Cactus Analytics

A team of AI agents for business data. Upload a file and they:

1. **Profile** it: work out what kind of data it is, what one row means, and the role of every column.
2. **Clean** it: fix numbers stored as text (`R1 200,00`), mixed date formats, spelling variants
   (`gauteng`, `GAUTENG`, `KZN`), missing values and duplicates.
3. **Audit** it with rule-based checks that run whatever model is used: exact and possible duplicates,
   alias and typo spellings (`JHB`, `pta`, `cofee`), out-of-range values (zero or negative prices, discounts
   outside 0-1, a rating of 8 on a 1-5 scale), impossible dates (31/02), derived columns recalculated from
   their inputs (revenue = units x price x (1 - discount)), and extreme values flagged with a check of whether
   leaving them out changes the conclusions. Source values are never overwritten: the raw table stays, and
   recalculated columns keep the original beside them (`revenue_ZAR_recorded`).
4. **Visualise** it: pick the 3 to 5 charts that tell its story.
5. **Answer questions** about it in plain language, backed by SQL it runs on the cleaned data.

Every step is written to a **whiteboard**: what the agent did, why, and the code it ran. The Analyst
reads the whiteboard and cites it (`[#4]`) when an answer depends on how the data was cleaned.
The whiteboard exports as Markdown or JSON, so it doubles as an audit trail.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ant auth login                # or put ANTHROPIC_API_KEY in .env (copy .env.example); skip both for offline mode
streamlit run app.py
```

Then open http://localhost:8501 and upload a CSV, or click **Try the sample sales file**.

`ant auth login` (the Anthropic CLI) signs you in through the browser with a Claude Console account; an API key from https://platform.claude.com works too. Without a key the app runs in **offline mode**: rule-based
agents profile, clean and chart the data, and a built-in question reader answers common questions with a
chart and a plain-language summary, for free:

- `total Amount by Province`, `top 3 products by revenue`, `which channel has the most orders`
- `revenue per month`, `sales growth over time`, `revenue by quarter`
- `average Amount in Gauteng in 2025`, `revenue by product in Western Cape`
- `Gauteng vs Western Cape revenue`, `share of revenue by Channel`
- `how many unique products`, `how many Battery 10kWh were sold`, `summary`, `missing values`
- or any SQL against the table `clean`

Each answer starts with how the question was read (for example "total Amount by Province, for Channel =
Online"), so a wrong reading is easy to spot.

### Try it on a free cloud model first

Before buying Claude credits you can run the same agents on a free cloud model. Put one free key in `.env`:

| Provider | Free key | Default model |
|---|---|---|
| Groq (recommended) | https://console.groq.com/keys | `openai/gpt-oss-120b` |
| Google Gemini | https://aistudio.google.com/apikey | `gemini-3.8-flash` |
| OpenRouter | https://openrouter.ai/keys | `openai/gpt-oss-120b:free` |

Change the model with `CACTUS_FREE_MODEL`. The app picks, in order: `CACTUS_PROVIDER` if set, a Claude key,
a free key, then offline mode. So adding `ANTHROPIC_API_KEY` later switches to Claude with no other change.

Free models follow instructions less reliably, so their replies are repaired against each agent's schema, bad
cleaning steps and charts are skipped (and logged on the whiteboard), and each question is capped at 6 queries.
Free tiers have per-minute and daily limits and usually let the provider keep and learn from what you send:
use the sample file or public data with them, not client data.

Docker: `docker build -t cactus . && docker run -p 8501:8501 --env-file .env cactus`

Tests: `pytest` (they use offline mode and fake model clients, so they cost nothing). `tests/data/data_quality_test.csv`
is a deliberately messy retail file; the tests check the app reproduces an independent analysis of it exactly:
R42,824.10 revenue across 254 revenue-eligible records, and every regional, product, channel and monthly total.

## How it keeps costs low

- **The model never reads your rows.** Agents get the schema, per-column stats and at most 8 sample rows
  (`CACTUS_SAMPLE_ROWS`, set 0 for sensitive data). DuckDB does the real work, so a 1-million-row file costs
  about the same as a 100-row one, and numbers are exact.
- **Plans, not free-form code.** The Cleaner and Visualiser return small JSON plans from a fixed menu of
  operations, which code then runs. That is cheaper than generating code, safe to run on client data
  without a sandbox, and repeatable.
- **One call per routine agent.** Profiling, cleaning and charting are one call each, at `low` effort.
- **Prompt caching** on the Analyst: the dataset context and whiteboard are cached, so follow-up questions
  pay about a tenth of the input price for them.
- **Hard caps.** `CACTUS_MAX_ANALYST_STEPS` (default 6) limits queries per question; at most 50 rows go
  back to the model per query.
- **Per-agent models**, accuracy where it counts:

  | Agent | Default model | Why |
  |---|---|---|
  | Analyst | `claude-opus-5-5` (medium effort) | Its answers are what the client sees |
  | Profiler, Cleaner | `claude-sonnet-5-5` (low effort) | A wrong cleaning step makes every answer wrong, so not the smallest model |
  | Visualiser | `claude-haiku-5-5` (low effort) | Picking charts is low risk |

  Change any of them in `.env` (`CACTUS_MODEL_ANALYST=...`, or `CACTUS_MODEL=...` for all).
- **Live cost meter** in the sidebar, per agent.

## Safety for business data

- The Analyst's SQL is read-only: one `SELECT`/`WITH` statement, no file access functions, and DuckDB
  external access is switched off for its queries.
- Cleaning never invents numbers: values that cannot be parsed become missing and are reported; outliers
  are flagged in a new column, not deleted.
- Data stays on your server; only stats and samples are sent to Claude. For POPIA, set
  `CACTUS_SAMPLE_ROWS=0` for personal data, and tell clients which fields leave the server.

## Layout

```
app.py                       Streamlit UI: upload, Ask, Charts, Whiteboard, Data tabs
cactus/orchestrator.py       Runs the agents in order and passes findings along
cactus/agents/profiler.py    What is this data? Column roles, issues, suggested questions
cactus/agents/cleaner.py     Cleaning plan from a fixed set of operations, executed in pandas
cactus/agents/visualiser.py  Chart specs turned into SQL and Plotly figures
cactus/agents/analyst.py     Q&A tool loop: run_sql and show_chart
cactus/whiteboard.py         The shared reasoning log
cactus/engine.py             DuckDB workspace and the SQL guard
cactus/llm.py                Claude calls, structured outputs, cost meter
cactus/config.py             Models, effort, limits (all overridable from .env)
```

## Next steps

- Per-company workspaces and sign-in (Supabase Auth + Postgres for whiteboards and saved questions).
- Usage limits per company, using the cost meter.
- A Next.js front end once the flow is proven.
