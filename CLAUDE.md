# FinSight AI

Agentic financial research on Infosys, TCS and Wipro. Design: `docs/ARCHITECTURE.md`. Build order: `docs/IMPLEMENTATION_PLAN.md`. State: `DEVELOPMENT_STATUS.md`.

## Rules
- The LLM never calculates or types figures. Python calculates; text refers to `[[F12]]` (fact) or `[[C3]]` (calculation).
- At most 8 LLM calls a session, 6,000 tokens a call (4,500 in, 1,500 out). All calls go through `llm/gateway.py`.
- Automated tests never call a live LLM. Hand-written stand-ins live in `backend/tests/fakes.py` and are named "scripted".
- Never put demo figures, page numbers or the demo answer in prompts or production code.
- Never combine facts with different currency, basis or period length. Store units and currency on every fact.
- Downloads go through `finsight_mcp/web/safe_fetch.py` only. The MCP server process gets no LLM keys.
- `events` is written by `log_event` only. Never print, log or commit values from `.env`.
- MVP scope only: no Redis, vector database, extra agents, extra tools or portfolio features.

## Commands
```bash
docker compose up -d                                             # MongoDB
bash scripts/check.sh                                            # ruff, mypy and pytest side by side
cd backend && uv run uvicorn finsight.main:app --port 8000       # API (starts the MCP server)
cd frontend && npm run dev                                       # UI on http://localhost:5173
cd backend && uv run python -m finsight.cli "question"           # command-line run
PYTHONPATH=backend uv run --project backend python -m evaluation.run --all   # evaluation (live LLM calls)
```
