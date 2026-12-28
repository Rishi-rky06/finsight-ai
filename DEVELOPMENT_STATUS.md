# Development status

## Blockers and decisions
- **No `.env` and no LLM or Tavily keys were found (2026-12-29).** Live LLM runs, live web search and the evaluation are not tested. Everything else is.
- The three documents were in the project root. Copies are tracked in `docs/`; the originals are untouched and ignored by git.
- infosys.com and tcs.com answer curl with 403 but accept HTTPX with the honest `FinSightAI` user agent, which is what the app uses.
- "Fail at startup if a key is missing" means at least one LLM provider key. Without Groq there is no fallback; without Tavily, web search is off.

## Phase 0: contracts and checks
- Works: schemas, three company profiles (8 TCS report links, each opened), CI file, `scripts/smoke_llm.py`, demo item `evaluation/dataset/q01_*.yaml` with page numbers from the filings.
- EDGAR has annual cash flow figures for Infosys (USD only) and Wipro (INR and USD).
- Not done: provider quotas not recorded and the smoke script not run, because there are no keys.

## Phase 1: backend and LLM gateway
- Works: budget, limits, fallback, one repair, event log, record and replay, `/api/health`.
- Done when: `test_long_429_falls_back_and_logs_both_attempts` shows a faked Gemini 429 answered by Groq, with both attempts logged.
- `ruff` and `mypy` clean; pytest: `27 passed in 5.98s`.

## Phase 2: MCP server and financial data
- Works: `resolve_company`, `get_financial_statements`, `calculate_metrics`, `detect_anomalies` over a real MCP stdio server; EDGAR for Infosys and Wipro; Yahoo for TCS, stored with basis `unknown`.
- Done when: MCP Inspector (`--cli --method tools/list`) lists the four tools. On live EDGAR data `detect_anomalies` flags Infosys FY2023 `revenue_up_cash_down`, with operating cash flow growth of -14.7% in USD.
- The MCP child process gets a hand-picked environment without LLM keys (tested).
- pytest: `54 passed in 12.64s`; ruff clean; mypy clean for these files.

## Phase 3: document intelligence
- Works: all 11 MCP tools; discovery, ranking with reasons, registry, cache, BM25 search, checked statement tables.
- Done when, all three met on live sites (2026-12-29):
  - Right page for **10 of 10** questions on the full Infosys FY2023 annual report (`pytest -m live tests/integration/test_live_search.py`).
  - FY2023 consolidated operating cash flow extracted as 22,467 crore (FY2022: 23,885) from `infosys-statements-fy2023` page 6.
  - A second identical run downloads 0 files (0.6 s against 41 s).
- Statement tables were checked on 14 real filings (Infosys FY2022-26, TCS FY2023/24/26, Wipro FY2023/25/26). All reconcile except **Wipro FY2026**, whose wrapped labels fail the checks, so it is refused and EDGAR rupee figures are used.
- Web search is tested only with a faked Tavily reply, because there is no key.
- ruff and mypy clean; pytest: `81 passed`.

## Phase 4: agent loop
- Works: Planner, Analyst, Critic and Writer steps, code router, MongoDB checkpoints, resume, cancel, default plan, CLI.
- **All runs so far used a scripted stand-in for the model** (`backend/tests/fakes.py`), because there are no keys. How well a real model plans and explains is not tested.
- Done when, with the scripted model: the demo question replans to the filing (6 calls); "Give an overview of TCS" does not replan (3 calls); a stubborn model still stops within 8.
- The scripted demo was also run against the real MCP server and live filings: 23,885 to 22,467 crore, 6 calls, page 77 of the annual report cited.
- Decision: when an investigation finds an anomaly and no filing was read, code adds a critical gap. Code also always runs `detect_anomalies`. This does not depend on the demo question.
- The router follows the plan (`critic` always runs, its LLM part only when 2 calls are left), not the slightly different version in the architecture.

## Phase 5: evidence and Critic
- Works: evidence store, all code checks, contradiction check, one batched Critic call, cited report, code-only report, final digit check.
- Done when: every planted error is caught by code, including "cash fell because receivables grew", which a direction check rejects without an LLM.
- ruff and mypy clean; pytest: `127 passed in 16.14s`.
