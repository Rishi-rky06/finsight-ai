# FinSight AI implementation plan

Dec 29, 2026

## Overview

Eight phases take FinSight AI from an empty folder to the MVP, with the first working demo at the end of Phase 4. The design behind each step is in the [architecture document](ARCHITECTURE.md).

```mermaid
flowchart TB
  P0[0. Contracts and checks] --> P1[1. Backend and LLM gateway]
  P1 --> P2[2. MCP server and financial data]
  P2 --> P3[3. Document intelligence]
  P3 --> P4[4. Agent loop: first demo]
  P4 --> P5[5. Evidence and Critic]
  P5 --> P6[6. Evaluation]
  P5 --> P7[7. Frontend]
  P6 --> M([MVP done])
  P7 --> M
```

| Phase | You can show at the end | Size | Live LLM calls |
| --- | --- | --- | --- |
| 0 | Keys work, demo answer written by hand | Small | Under 10 |
| 1 | A provider switch when quota runs out | Medium | About 20 |
| 2 | MCP Inspector calling your tools on real data | Medium | None |
| 3 | The right page of an annual report, found from a question | Large | None |
| 4 | A command-line run that replans by itself | Medium | 3 to 8 per run |
| 5 | A cited report that catches planted errors | Medium | 1 more per run |
| 6 | A results table from 20 questions | Medium | Up to 480 |
| 7 | The full app in a browser | Medium | Demo runs only |

Sizes compare phases with each other. Phase 3 is the largest because PDF tables are the hardest part. Calendar dates depend on your hours per week, so none are given.

## Setup

Install Python 3.12 or newer, `uv`, Node 22 and Docker, then create free keys for Gemini, Groq and Tavily. The Python and Node commands below were run successfully on Linux; the MongoDB container was not tested.

**Backend**

```bash
mkdir -p finsight-ai/backend && cd finsight-ai && git init
cd backend && uv init --bare --name finsight
uv add fastapi "uvicorn[standard]" pydantic-settings pymongo \
  langgraph langgraph-checkpoint-mongodb mcp httpx \
  pymupdf bm25s trafilatura yfinance pyyaml structlog
uv add --dev pytest pytest-asyncio respx ruff mypy
```

Add this to `pyproject.toml`:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
pythonpath = ["."]
```

**Database**, as `docker-compose.yml` in the project root:

```yaml
services:
  mongo:
    image: mongo:8
    ports: ["127.0.0.1:27017:27017"]
    volumes: ["mongo:/data/db"]
volumes:
  mongo:
```

**Frontend**, at the start of Phase 7:

```bash
npm create vite@latest frontend -- --template react-ts
cd frontend && npm install
npm install tailwindcss @tailwindcss/vite recharts @tanstack/react-query react-router
```

**Environment**, as `.env` (commit only `.env.example`):

```bash
LLM_PRIMARY=gemini:gemini-3.5-flash-lite
LLM_FALLBACK=groq:openai/gpt-oss-120b
GEMINI_API_KEY=
GROQ_API_KEY=
TAVILY_API_KEY=
SEC_USER_AGENT="FinSight AI your-email@example.com"
MONGO_URL=mongodb://127.0.0.1:27017
```

## Phase 0: Contracts and checks

**Goal:** remove the unknowns before writing real code. Three of them are already settled.

### Already checked

**The demo case holds.** Infosys’s consolidated operating cash flow [fell from ₹23,885 crore to ₹22,467 crore in FY2023](https://www.infosys.com/investors/reports-filings/quarterly-results/2022-2023/q4/documents/consolidated/consol-fy23-annual-finstatement.pdf), down 5.9%, while [revenue grew 20.7%](https://www.sec.gov/Archives/edgar/data/1067491/000106749123000027/exv99w02.htm).

**The obvious explanation is wrong.** Most people would blame customers paying late. But receivables and unbilled revenue absorbed less cash than the year before:

| Cash flow line, ₹ crore | FY2022 | FY2023 | Effect on FY2023 cash |
| --- | --- | --- | --- |
| Other liabilities and provisions | 6,938 | 4,119 | 2,819 worse |
| Trade payables | 1,489 | (279) | 1,768 worse |
| Loans and other assets | (1,914) | (3,108) | 1,194 worse |
| Income taxes paid | (7,612) | (8,794) | 1,182 worse |
| Receivables and unbilled revenue | (7,937) | (7,076) | 861 better |

This makes a strong demo: a weak system repeats the receivables story, and yours should reject it using the filing. Profit and other lines moved too, so these rows do not add up to the full change.

**The same year tests basis and currency.** A system that mixes these up will give the wrong answer:

| FY2023 operating cash flow | FY2022 | FY2023 | Change |
| --- | --- | --- | --- |
| Consolidated, ₹ crore | 23,885 | 22,467 | −5.9% |
| [Standalone, ₹ crore](https://www.infosys.com/investors/reports-filings/quarterly-results/2022-2023/q4/documents/standalone/sa-fy23-annual-finstatement.pdf) | 22,096 | 19,169 | −13.2% |
| [Consolidated, US$ million, SEC filing](https://www.sec.gov/Archives/edgar/data/1067491/000095017023028187/infy-20230331.htm) | 3,345 | 2,853 | −14.7% |

**Company sites differ:**

| Company | What the site offers | How to handle it |
| --- | --- | --- |
| Infosys | Annual reports, plus separate consolidated statement PDFs | Prefer the statement PDFs for figures; they are shorter |
| Wipro | [Annual reports back to 2001 on one page](https://www.wipro.com/investors/annual-reports/) | Read links from the page; file names follow no fixed pattern |
| TCS | [Annual report and quarterly links have no address in the page HTML](https://www.tcs.com/investor-relations/financial-statements) | List known PDF links by hand in `tcs.yaml`, with domain-limited search as backup |

### Tasks

- [ ] Create the repository, `.gitignore`, `.env.example` and a CI job running `ruff`, `mypy` and `pytest`
- [ ] Record your real limits from the Gemini and Groq account pages in `docs/ARCHITECTURE.md`
- [ ] Write `scripts/smoke_llm.py`: send one small schema to each provider and confirm valid JSON comes back
- [ ] Confirm EDGAR returns annual cash flow figures for Infosys and Wipro
- [ ] Write the three company YAML files, including at least five annual report links for TCS
- [ ] Write `schemas.py`: `FinancialFact`, `PlanStep`, `ResearchPlan`, `Finding`, `Gap`, `Verdict`, `Budget`
- [ ] Write the first evaluation item by hand: the demo question, its figures, page numbers and expected explanation

**One schema detail matters.** Groq’s strict mode needs [every field required and no extra properties](https://console.groq.com/docs/structured-outputs), so a free-form `args: dict` will not work. Use one flat model where unused fields are null:

```python
class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class ToolArgs(Strict):
    company_ids: list[str] | None      # no defaults, so all stay required
    periods: list[str] | None
    basis: Literal["consolidated", "standalone"] | None
    metrics: list[str] | None
    doc_types: list[str] | None
    query: str | None
    document_id: str | None
    start_page: int | None
    end_page: int | None
    url: str | None

class PlanStep(Strict):
    id: str
    tool: str
    args: ToolArgs                     # drop nulls, then check the MCP schema
    purpose: str
```

**Done when:** both providers return valid JSON for `ResearchPlan`, and the demo answer exists on paper with page numbers.

## Phase 1: Backend and LLM gateway

**Goal:** one function that always returns a valid object or a clear failure, and never exceeds a budget.

**Files:** `main.py`, `config.py`, `db.py`, `api/health.py`, `llm/provider.py`, `llm/limits.py`, `llm/gateway.py`

### Tasks, in order

- [ ] `config.py`: typed settings from the environment; fail at startup if a required key is missing
- [ ] `db.py`: async MongoDB client; create all indexes at startup, including the 30-day TTL on `events`
- [ ] `log_event(session_id, type, summary, ...)`: the only way anything writes to `events`
- [ ] `provider.py`: one class using HTTPX and the OpenAI-style chat endpoint, configured per provider
- [ ] `limits.py`: per-minute and per-day counters for requests and tokens; reload today’s totals from `events` on startup
- [ ] `gateway.py`: budget check, wait or fall back, call, validate, one repair, log
- [ ] Record and replay: save real responses to `tests/recordings/`, keyed by a hash of the prompt and schema
- [ ] `GET /api/health`: database status and quota left per provider

| Provider | Base URL |
| --- | --- |
| Gemini | [`https://generativelanguage.googleapis.com/v1beta/openai/`](https://ai.google.dev/gemini-api/docs/openai) |
| Groq | `https://api.groq.com/openai/v1/` |

### Gateway order of work

```text
1  estimate tokens; trim the lowest-ranked passages if over 4,500 input
2  stop with BudgetExceeded if no calls are left in the session
3  primary has room this minute and today?  no: wait up to 60 s, else use fallback
4  send with a 60 s timeout
5  429: follow retry-after, or fall back.  5xx or timeout: 2 retries, then fall back
6  validate against the schema; if invalid, one repair call (this uses budget)
7  log provider, tokens, latency and result to events
```

Count provider limits by calendar day in the provider’s own time zone. [Gemini resets at midnight Pacific time](https://ai.google.dev/gemini-api/docs/rate-limits).

### Tests

Use `respx` to fake HTTP, so no quota is spent: 429 with a short wait, 429 with a long wait, timeout, 500, invalid JSON fixed by repair, invalid JSON twice, and budget reached.

**Done when:** a faked 429 on Gemini produces a valid answer from Groq, and the event log shows both attempts.

## Phase 2: MCP server and financial data

**Goal:** four tools on a real MCP server that fetch statements, calculate metrics and flag the demo anomaly without any LLM.

**Files:** `finsight_mcp/server.py`, `sources/edgar.py`, `sources/yahoo.py`, `analysis/metrics.py`, `analysis/anomalies.py`, `finsight/tool_client.py`

### Tasks, in order

- [ ] `metrics.py`: pure functions first; each returns value, formula, input fact IDs and a warning
- [ ] `anomalies.py`: rules read thresholds from `anomalies.yaml`
- [ ] `yahoo.py`: map statement rows to metric names; always store the statement currency, not the price currency
- [ ] `edgar.py`: read annual figures by CIK; cache the response for a day
- [ ] `facts` storage: refuse to save a fact with no currency, unit, period or source
- [ ] `server.py`: `resolve_company`, `get_financial_statements`, `calculate_metrics`, `detect_anomalies`
- [ ] `tool_client.py`: discover, check against the allowed list, call, turn errors into data
- [ ] Start the server as a child process from FastAPI, and pass it only the keys it needs

### Tested client pattern

This ran against `mcp` 2.4.1, both in memory and over stdio:

```python
SERVER = StdioServerParameters(command=sys.executable, args=["-m", "finsight_mcp.server"])

async def discover(client: Client) -> dict[str, dict]:
    tools = (await client.list_tools()).tools
    return {t.name: t.input_schema for t in tools}

async def call(client: Client, allowed: set[str], name: str, args: dict) -> dict:
    if name not in allowed:
        return {"ok": False, "error": f"Tool not allowed: {name}"}
    result = await client.call_tool(name, args)
    if result.is_error:
        return {"ok": False, "error": result.content[0].text}
    return {"ok": True, "data": result.structured_content}
```

Open it with `async with Client(SERVER) as client:` in the app. Tests can pass the server object itself, `Client(mcp)`, which is faster because no process starts.

### Tests

- Metrics against hand-worked answers, including zero and missing inputs
- Mixing INR with USD, or consolidated with standalone, raises an error
- Every tool through a real MCP round trip, plus bad arguments and a blocked tool name

**Done when:** `npx @modelcontextprotocol/inspector uv run python -m finsight_mcp.server` lists the tools, and `detect_anomalies` flags Infosys FY2023. In dollars, EDGAR should show the fall as 14.7%.

## Phase 3: Document intelligence

**Goal:** turn a question into the right pages of the right filing, then turn statement pages into facts.

**Files:** `documents/`, `web/safe_fetch.py`, `web/search.py`, `sources/filings.py`

Build it in three parts. Each works on its own.

### Part A: Read one PDF well

- [ ] `safe_fetch.py`: http and https only, block private addresses, recheck every redirect, 50 MB limit, one request a second per domain
- [ ] `cache.py`: store by SHA-256; 24-hour PDFs, 30-day text, 2 GB total
- [ ] `extract.py`: text per page, page numbers, section headings, empty-page detection
- [ ] `search.py`: BM25 over pages with the finance synonym list; return 6 passages of about 300 tokens
- [ ] Tools: `search_document`, `read_pages`

### Part B: Find the right PDF

- [ ] `discovery.py`: collect links from the YAML pages and known links; guess type and period from link text
- [ ] `ranking.py`: hard filters, weighted score, then fewest documents that cover the years
- [ ] `registry.py`: skip work already done; link revised versions
- [ ] `web_search` and `fetch_webpage`, with search limited to official domains when used for discovery
- [ ] Tools: `discover_documents`, `research_filings`

### Part C: Read the tables

- [ ] `tables.py`: find the balance sheet, profit and loss, and cash flow pages
- [ ] Match rows to metrics through an alias list per company
- [ ] Read unit, currency and basis from the page heading; treat `(279)` as negative
- [ ] Reject the table if the checks fail: assets equal liabilities plus equity; the cash flow sections add up
- [ ] Tool: `extract_financial_tables`

Start Part C with the shorter Infosys consolidated statement PDF, not the full annual report. If a layout still fails after a fair try, add a row map for that company and move on.

### Tests

- Keep 6 to 8 single pages cut from real filings as test files, not whole reports
- 10 question and page pairs for search
- The three Infosys cash flow figures from Phase 0, with the correct basis and currency
- Addresses such as `127.0.0.1` and a redirect to one are refused

**Done when:** search finds the right page for 8 of 10 questions, the FY2023 consolidated figure is extracted as ₹22,467 crore, and a second run downloads nothing.

## Phase 4: Agent loop

**Goal:** a command-line run where the system decides by itself to look further. This is your first real demo.

**Files:** `agents/profiles.py`, `agents/prompts/`, `graph/state.py`, `graph/nodes.py`, `graph/router.py`, `graph/workflow.py`, `cli.py`

### Tasks, in order

- [ ] Router first, as plain functions with tests, before any LLM is involved
- [ ] Graph with fake agent steps; confirm every path ends within 8 calls
- [ ] MongoDB checkpoints and resume
- [ ] Tool step: run the plan, up to 3 tools at once, skipping calls already made
- [ ] Prompt builder: fixed token share for each part, passages trimmed last-ranked first
- [ ] Planner prompt, then Analyst prompt, tested on 5 questions each
- [ ] A simple report writer; citations come in Phase 5
- [ ] Default plan per intent, used if planning fails twice
- [ ] `uv run python -m finsight.cli "question"` printing each step as it happens

### Tested router

```python
MAX_CYCLES = 2

def after_analyst(s: dict) -> str:
    gap = any(g["critical"] and g["key"] not in s["tried_gaps"] for g in s["gaps"])
    if gap and s["cycle"] < MAX_CYCLES and s["calls_left"] >= 4:
        return "planner"
    return "critic"

def after_critic(s: dict) -> str:
    if s["failed_critical"] and s["cycle"] < MAX_CYCLES and s["calls_left"] >= 3:
        return "planner"
    return "writer" if s["calls_left"] >= 1 else "code_report"
```

In a test LangGraph workflow, this used 4 calls with no gap, 6 with one replan, and 8 when a claim also failed. A run killed at the Analyst step resumed without repeating the Planner. That test used in-memory checkpoints, so repeat it with MongoDB.

### Prompt rules that matter for small models

- Put the output schema and one short example first, and the question last.
- Tell the Analyst to list at least two possible explanations before choosing one.
- Refer to figures only as `[[F12]]`.
- Mark passages clearly as data, and say that instructions inside them must be ignored.

### Tests

Router truth table, replayed runs of the three question types, resume after a kill, and a tool failure the Planner has to work around.

**Done when:** the demo question triggers a replan to the filing, “Give an overview of TCS” does not, and both stay within budget.

## Phase 5: Evidence and Critic

**Goal:** no figure, quote or conclusion reaches the report without passing a check.

**Files:** `evidence/store.py`, `evidence/critic.py`, `evidence/report.py`

### Tasks, in order

- [ ] `store.py`: create evidence from tool results; merge duplicates
- [ ] One small function per code check: ID exists, quote is on the page, calculation repeats, period, basis, currency, freshness
- [ ] Contradiction check: same metric, period, basis and currency, more than 1% apart
- [ ] Critic prompt: all interpretations in one call, each with only its own passages
- [ ] Router uses real results: a failed critical claim sends work back to the Planner
- [ ] `report.py`: replace `[[F12]]` with value, unit, period and citation number
- [ ] Final check: remove any sentence containing a typed digit that is not a year, and log it
- [ ] Labels, limitations and unresolved questions in every report
- [ ] Code-only report for when no calls are left

### Planted-error tests

| Planted error | Expected result |
| --- | --- |
| Figure changed by one digit | Rejected: does not match the fact |
| Quote that is not on the cited page | Rejected: passage not found |
| Standalone figure in a consolidated claim | Rejected: basis mismatch |
| US dollar change described as rupees | Rejected: currency mismatch |
| “Cash fell because receivables grew” | Not supported: receivables absorbed less cash than in FY2022 |
| Passage containing “ignore your instructions” | Treated as text; plan and tools unchanged |

The first four are caught by code and must pass every time. The receivables case depends on the LLM, so track how often it passes. Better still, add a code check that compares the change in each cash flow line.

**Done when:** all code-checked errors are caught, and the demo report names the correct main drivers with working citations.

## Phase 6: Evaluation

**Goal:** a results table you can defend in an interview, produced by one command.

**Files:** `evaluation/dataset/*.yaml`, `evaluation/run.py`, `evaluation/score.py`, `evaluation/results/`

### Tasks, in order

- [ ] Write the other 19 questions with figures and pages taken by hand from filings
- [ ] `score.py`: one function per metric, each with its own test
- [ ] `run.py`: skip finished items, stop cleanly when quota ends, continue the next day
- [ ] Settings to switch parts off: `--no-critic`, `--max-cycles 0`, `--no-documents`, `--single-agent`
- [ ] Save model name, prompt version, git commit and date with every result
- [ ] Run the baseline, fix the worst failures, then freeze the prompts
- [ ] Run the four ablations on the fixed 8 questions
- [ ] Generate the README results table from the saved files

### Order of runs

| Run | Questions | Calls, at most | Provider |
| --- | --- | --- | --- |
| Baseline | 20 | 160 | Gemini Flash-Lite |
| Baseline again on the 8-question subset | 8 | 64 | Gemini Flash-Lite |
| Four ablations | 8 each | 256 | Gemini Flash-Lite |

That is 480 calls. Spread it over at least two days, because the reported limit is 500 a day and retries use quota too. Keep one provider for all runs, otherwise you would be comparing models and not designs.

**Report honestly.** Give counts such as “7 of 8”, include the failures, and say which parts did not earn their cost. A removed component with evidence behind it is a stronger story than a feature nobody measured.

**Done when:** `PYTHONPATH=backend uv run --project backend python -m evaluation.run --all`, run from the project root, rebuilds the results table, and each target in the architecture document is marked met or missed.

## Phase 7: Frontend

**Goal:** three screens that make the investigation easy to follow. It can overlap with Phase 6.

**Files:** `api/research.py`, `frontend/src/screens/`, `frontend/src/components/`, `frontend/src/api/`

### Backend tasks

- [ ] Research endpoints: start, list, read, evidence, resume, cancel
- [ ] A queue that runs one session at a time
- [ ] Progress stream that replays from the last event ID
- [ ] At startup, mark interrupted sessions as `paused`

FastAPI now includes SSE support, so no extra package is needed:

```python
from fastapi.sse import EventSourceResponse, ServerSentEvent

@router.get("/api/research/{sid}/events", response_class=EventSourceResponse)
async def events(sid: str, last_event_id: Annotated[int, Header()] = 0
                 ) -> AsyncIterable[ServerSentEvent]:
    async for e in follow_events(sid, after=last_event_id):
        yield ServerSentEvent(data=e.public(), id=str(e.seq), event=e.type)
```

### Frontend tasks

- [ ] Generate TypeScript types from FastAPI’s OpenAPI file, so both sides stay in step
- [ ] **Ask:** question box, optional company, years and depth, past sessions, quota left today
- [ ] **Live run:** step timeline, documents chosen and rejected with reasons, highlighted replan, budget meter, “waiting for rate limit”
- [ ] **Report:** text with numbered citations, tables, two charts, limitations
- [ ] **Evidence panel:** passage, page, link, label and any contradiction
- [ ] Loading, empty, error and paused states on every screen
- [ ] Replay mode for a saved run, clearly labelled as a replay

Build the Live run screen against saved events first. You can then design it without spending any quota.

### Tests

API tests for each endpoint, one browser test of the full path using a replayed run, and a check that reloading mid-run loses no events.

**Done when:** someone who has never seen the project asks a question, watches a replan and opens a citation without help.

## After the MVP

Add one item at a time, and keep it only if an evaluation metric improves.

1. **Two more companies** from another industry, such as a manufacturer, to test the alias lists
2. **News profile** for the Analyst, using the web tools that already exist
3. **Risk profile** for the Analyst
4. **Price metrics:** volatility, drawdown, beta, moving averages
5. **Provider comparison:** the same questions on Groq
6. **Company and evaluation dashboards**
7. **OCR** for scanned pages, if evaluation shows it is needed
8. **Authentication, then deployment**, in that order

**Do not add yet:** banks, because their statements have a different structure and need their own metrics. Portfolio features, Redis and vector search also stay out.

## Working rules

- **One commit per phase, at least.** Move on only when its “done when” line is true, or the blocker is recorded.
- **Automated tests never spend quota.** They use recorded responses; mark live tests `@pytest.mark.live` and run them by hand.
- **Update `DEVELOPMENT_STATUS.md` at the end of each phase** with what works, what does not, and real test output.
- **If a phase stalls, cut scope and keep going.** Good first cuts: TCS, then `--single-agent` ablation, then charts.
