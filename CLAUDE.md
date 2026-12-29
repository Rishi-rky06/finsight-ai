# FinSight AI

Agentic financial research on 220 large NSE companies (Infosys, TCS and Wipro set up by hand, the rest in `backend/companies/nse.csv`). It scans them for figures that do not fit together, investigates why, tests opinions and checks past plans. Design: `docs/ARCHITECTURE.md`, scanner and cases: `docs/INVESTIGATOR_PLAN.md`. Build order: `docs/IMPLEMENTATION_PLAN.md`. State: `DEVELOPMENT_STATUS.md`. Evaluation results: `docs/EVALUATION.md`.

## Rules
- The LLM never calculates or types figures. Python calculates; text refers to `[[F12]]` (fact) or `[[C3]]` (calculation).
- At most 8 LLM calls a session, 6,000 tokens a call (4,500 in, 1,500 out). All calls go through `llm/gateway.py`.
- Automated tests never call a live LLM. Hand-written stand-ins live in `backend/tests/fakes.py` and are named "scripted".
- Never put demo figures, page numbers or the demo answer in prompts or production code.
- A question names at most 3 companies; code finds them, not the model. An unclear name is refused before any model call.
- Lenders and insurers get no revenue, cash flow or debt ratios from provider data (`Company.lender`).
- Never combine facts with different currency, basis or period length. Store units and currency on every fact.
- Downloads go through `finsight_mcp/web/safe_fetch.py` only. The MCP server process gets no LLM keys.
- `events` is written by `log_event` only. Never print, log or commit values from `.env`.
- Scans, warnings, explanation tests and watching are plain code and call no model. A case is opened only when the user asks.
- A warning means "worth checking": never call it fraud, a prediction or advice.
- Quotes from filings are checked word for word by code before they are shown.
- Scope is the MVP and the investigator: no Redis, vector database, extra agents, extra tools or portfolio features.

## Commands
```bash
docker compose up -d                                             # MongoDB
bash scripts/check.sh                                            # ruff, mypy and pytest side by side
cd backend && uv run uvicorn finsight.main:app --port 8000       # API (starts the MCP server)
cd frontend && npm run dev                                       # UI on http://localhost:5173
cd backend && uv run python -m finsight.cli "question"           # command-line run
PYTHONPATH=backend uv run --project backend python -m evaluation.backtest      # do warnings predict anything? (no LLM)
PYTHONPATH=backend uv run --project backend python -m evaluation.run --all   # evaluation (live LLM calls)
PYTHONPATH=backend uv run --project backend python -m evaluation.reasoning     # reasoning score of the saved answers (no LLM)
```
