# FinSight AI architecture

Dec 29, 2026

## Summary

FinSight AI should be one FastAPI backend, one custom MCP server, one database and three LLM roles, with at most 8 LLM calls per investigation. That keeps the planning, replanning and verification you asked for while fitting inside free API limits.

Three facts found while preparing this plan shaped the design:

- **Free quotas are small.** Groq’s published limits are [100 requests a day and 8,000 tokens a minute](https://console.groq.com/docs/rate-limits) on its general-purpose models. Every call is therefore capped at 6,000 tokens, input and output together, so any call can move to any provider.
- **NSE has [no free developer API for filings](https://dev.to/datadaemon/is-there-an-nse-india-api-for-corporate-announcements-corporate-actions-and-bulk-deals-json-2d48).** Documents come from company investor-relations sites first, starting with three companies. Extended on 2026-12-29 to 220 (see README, "Known limits").
- **Yahoo mixes currencies.** For INFY.NS it shows the [price in INR but the statements in USD](https://uk.finance.yahoo.com/quote/INFY.NS/financials). Every figure must carry its currency, unit, period and basis.

### What changes from the brief

| Brief | This plan | Why |
| --- | --- | --- |
| 6 agents plus Portfolio Manager | 3 LLM roles: Planner, Analyst, Critic | Each extra agent costs scarce calls; News and Risk become Analyst profiles later |
| Technical Analyst agent | Python functions only | Indicators need no LLM |
| 37 MCP tools | 11 tools | Fewer tools make tool choice more reliable on small free models |
| 14 collections | 5 collections | The rest merge or are not needed yet |
| Redis, LangChain agents, vector database | None | One local user and one run at a time |
| 6 frontend pages | 3 screens | Ask, live run, report with evidence |
| 13 phases, frontend at phase 11 | 8 phases to MVP | Working demo sooner |
| Portfolio and backtesting | Removed | Does not support the research demo |

### Approved decisions

- Three LLM roles for the MVP, with News and Risk added in Phase 8
- Infosys, TCS and Wipro as the only MVP companies (extended to 220 on 2026-12-29 at the user's request)
- Gemini Flash-Lite as primary provider and Groq as fallback
- Portfolio features removed from scope
- Extended on 2026-12-29 with a scanner, cases, challenges, a check of past plans and a watch list. See [INVESTIGATOR_PLAN.md](INVESTIGATOR_PLAN.md). It adds the collections `scans` and `watched`, two screens and two prompts, but no MCP tool and no agent

## 1. Repository audit

This design was written without seeing the repository. Audit any existing code before Phase 0: reuse what fits, keep what works, and record conflicts in `DEVELOPMENT_STATUS.md`. If the repository is empty, start from the structure in section 22.

## 2. Requirement analysis

The core requirement is one behaviour: take a financial question, notice something unexpected, decide by itself to look further, and return a report where every figure traces to a source. Everything else is ranked by how much it helps that.

| Requirement | What limits it | Design response |
| --- | --- | --- |
| Multi-step research | 100 to 500 free LLM requests a day | Hard cap of 8 calls per session; tools run without LLM calls between them |
| Five-year analysis | Yahoo usually exposes about four fiscal years | Take older years from annual reports |
| Official Indian filings | No free official NSE or BSE filings API | Per-company source profiles pointing at investor-relations pages |
| No invented figures | LLMs misquote numbers | The LLM writes fact IDs; code inserts the numbers |
| Large PDFs | 6,000-token prompts | Page-level search; only a few passages reach the LLM |
| Resumable sessions | Quotas run out mid-run | Checkpoint after every graph step |

**Hardest parts:** table extraction from annual reports, reliable structured output from small models, and document discovery across differently built company sites. These get the most test effort.

**Postponed:** News and Risk profiles, technical indicators, OCR, authentication and deployment. Section 26 classifies every feature.

## 3. High-level architecture

The system runs as two local processes plus MongoDB: the FastAPI backend, and the MCP server it starts as a child process.

```mermaid
flowchart TB
  UI[React app] -->|REST and SSE| API[FastAPI]
  API --> RS[Research service]
  RS --> G[LangGraph workflow]
  G --> LLM[LLM gateway: budget and fallback]
  G --> MC[MCP client]
  G --> V[Evidence and verification]
  LLM --> P[Gemini, Groq, OpenRouter]
  MC -->|MCP over stdio| MS[Financial research MCP server]
  MS --> FD[Financial data adapters]
  MS --> DI[Document intelligence]
  MS --> WS[Web search and fetch]
  MS --> CA[Metrics and anomaly rules]
  RS --> DB[(MongoDB)]
  V --> DB
  MS --> DB
  DI --> FS[(Temporary file cache)]
```

**Rules that keep it simple**

- **The MCP server gets data.** It fetches, extracts, calculates, and writes facts and documents.
- **The backend makes decisions.** It owns sessions, agents, evidence, verification and reports.
- **Agents never touch the network or database.** They return structured JSON and code acts on it.
- **Tools take identifiers, never figures.** The LLM asks for `calculate_metrics(company, periods)`, so it cannot pass in a wrong number.

Inside each process, modules call each other as ordinary Python. Only two boundaries need a formal interface: MCP between backend and tools, and the `LLMProvider` interface between agents and models.

## 4. Component architecture

Ten components are enough, and the MVP needs all of them. Only web search can fail without stopping a session.

| Component | Responsibility | Input → output | Stores | When it fails |
| --- | --- | --- | --- | --- |
| React app | Ask, watch, read | Question → report view | Nothing | Reconnects and replays missed events |
| FastAPI | Validate, start runs, stream progress | HTTP → JSON or SSE | Nothing | Typed error with a readable message |
| Research service | Run one session at a time, resume, cancel | Request → session | `sessions` | Session marked `paused`, resumable |
| LangGraph workflow | Hold state, route between steps | State → next step | Checkpoints | Restarts from last checkpoint |
| LLM gateway | Budget, rate limits, retries, fallback, JSON validation | Prompt and schema → valid object | `events` | Falls back, then stops with a partial report |
| MCP client and server | Discover and run tools | Tool call → structured result | `events` | Error returned as data; Planner sees it |
| Financial data adapters | Get statements with units and currency | Company, years → facts | `facts` | Next source in order; gap recorded |
| Document intelligence | Find, rank, read filings | Question → passages with page numbers | `documents`, file cache | Document marked `failed`; next candidate tried |
| Web search and fetch | Find recent developments | Query → pages | File cache | Skipped and listed as a limitation |
| Evidence and verification | Tie claims to sources and check them | Findings → verdicts | `evidence` | Claim labelled unverified, never dropped silently |

## 5. Agent architecture

The MVP has three LLM roles, and they share one model. A role is a small configuration: a prompt, the tool groups it may request and an output schema. Adding News or Risk later means adding a profile, not a new framework.

| Role | Decides | Output | Typical calls | Priority |
| --- | --- | --- | --- | --- |
| Planner | Scope, which tools to run, whether a gap is worth another cycle | `ResearchPlan` | 1 to 3 | MVP |
| Analyst, fundamental profile | What the numbers and passages mean, what is still unexplained | `Findings` and `Gap` list | 1 to 3 | MVP |
| Critic | Whether passages really support interpretations; challenges the leading explanation | `Verdict` per claim | 0 to 1 | MVP |
| Report writer (a step, not an agent) | Wording only | Narrative with fact IDs | 1 | MVP |
| Analyst, news profile | Which developments matter | `Findings` | 1 | Enhancement |
| Analyst, risk profile | Leverage, liquidity, concentration risks | `Findings` | 1 | Enhancement |
| Technical analysis | Nothing; pure calculation | Indicator table | 0 | Enhancement |
| Portfolio Manager | – | – | – | Unnecessary; removed |

**The Planner lists tool calls as JSON** instead of using each provider’s native function calling. One LLM call can then start several tools, and the design works on every provider. It also avoids a real limit: Groq [does not combine tool use with structured outputs](https://console.groq.com/docs/structured-outputs).

**The Critic is mostly code.** Python checks figures, quotes, periods and citations first. The LLM is asked only about meaning, in one batched call, and it sees the claim and passage but not the draft report.

### Planner contract

```python
class PlanStep(BaseModel):
    id: str                 # "s1"
    tool: str               # must exist in the discovered MCP tools
    args: ToolArgs          # flat model, unused fields null; checked against the tool's schema
    purpose: str            # short text shown in the UI

class ResearchPlan(BaseModel):
    company_ids: list[str]
    periods: list[str]      # ["FY2022", "FY2023"]
    intent: Literal["overview", "investigate", "compare"]
    steps: list[PlanStep]   # at most 6 per cycle
    stop: bool              # True when the evidence is sufficient
    reason: str
```

### Analyst contract

```python
class Finding(BaseModel):
    text: str               # refers to figures as [[F12]], never digits
    kind: Literal["fact", "calculation", "interpretation", "hypothesis"]
    evidence_ids: list[str]

class Gap(BaseModel):
    key: str                # short slug, stops repeat attempts
    question: str
    why_it_matters: str
    suggested_source: Literal["filing", "financials", "web"]
    critical: bool
```

## 6. MCP architecture

One custom MCP server exposes 11 tools over stdio, using the official Python SDK. The same server also opens in MCP Inspector or any desktop MCP client, which makes a strong standalone demo.

```mermaid
sequenceDiagram
  participant B as Backend (MCP client)
  participant S as MCP server
  participant X as Data source
  B->>S: initialize
  B->>S: tools/list
  S-->>B: names, input schemas, output schemas
  Note over B: Filter by tool group, add to Planner prompt
  B->>B: Planner returns steps, args checked against schema
  B->>S: tools/call get_financial_statements
  S->>X: Fetch with timeout
  X-->>S: Raw data
  S-->>B: Structured result with fact IDs
  Note over B,S: Bad args or source errors return is_error, not a crash
```

This pattern was tested on `mcp` 2.4.1: a small server and client discovered a tool with its input and output schemas, returned a structured result, and rejected invalid arguments as an error result.

### MVP tools

| Tool | Returns | Group |
| --- | --- | --- |
| `resolve_company` | Company ID, ticker, aliases | Setup |
| `get_financial_statements` | Fact IDs by period and basis | Financials |
| `calculate_metrics` | Ratios, growth, CAGR for one or more companies | Financials |
| `detect_anomalies` | Triggered rules with the facts behind them | Financials |
| `discover_documents` | Ranked candidates, nothing downloaded | Filings |
| `research_filings` | Passages from the best 1 to 3 filings for a question | Filings |
| `search_document` | Passages from one known document | Filings |
| `read_pages` | Text of a page range, at most 3 pages | Filings |
| `extract_financial_tables` | Statement rows from one document as facts | Filings |
| `web_search` | Titles, URLs, dates | Web |
| `fetch_webpage` | Clean text and publication date | Web |

`research_filings` combines discovery, ranking, download and search. Without it the Planner would need another LLM call each time it learned a document ID.

### Design choices

- **Permissions:** only the Planner requests tools; the Analyst asks by reporting a gap. The first plan sees all groups. A replan sees only the groups that match the open gaps, and the client refuses any other name.
- **Timeouts:** 15 seconds for data and web calls, 90 seconds for document tools.
- **Verification stays out of MCP.** It must always run, so it is backend code and not something an LLM can skip.
- **Direct SDK client, no adapter.** The `langchain-mcp-adapters` repository says it is [no longer maintained](https://github.com/langchain-ai/langchain-mcp-adapters), and a direct client is a small amount of code.
- **Alternative rejected:** Streamable HTTP suits remote or shared servers. It can be switched on later without changing any tool.

## 7. Financial data architecture

Yahoo data is used to spot trends quickly, and official filings are used to confirm them. A figure is labelled verified only when it comes from a filing.

| Source | Used for | Access | Limits | Priority |
| --- | --- | --- | --- | --- |
| Company annual reports and results | Authoritative figures in INR | Public PDFs and web pages | Tables need extraction; every site differs | MVP |
| yfinance | First look at trends; prices | No key | [Not affiliated with Yahoo; for research and personal use](https://github.com/ranaroussi/yfinance); not authoritative | MVP |
| SEC EDGAR | Official structured figures for US-listed companies (Infosys, Wipro) | Free, no key | Not TCS; Infosys reports to the SEC in USD; confirm coverage in Phase 0 | MVP |
| NSE and BSE websites | Filings and announcements | Unofficial endpoints only | See section 8 | Unnecessary initially |
| Paid market-data APIs | – | – | Cost | Unnecessary initially |

Each source implements one small interface, `get_statements(company, years, basis)`, and returns the same record:

```python
class FinancialFact(BaseModel):
    id: str
    company_id: str
    metric: str             # "operating_cash_flow"
    value: Decimal
    currency: str           # "INR"
    unit: str               # "crore"
    period: str             # "FY2023", April 2022 to March 2023
    basis: Literal["consolidated", "standalone", "unknown"]
    source: Literal["filing", "edgar", "yahoo"]
    source_ref: str         # document ID and page, or URL
    retrieved_at: datetime
```

### Rules

- **Never mix.** Two facts can be combined only when currency, period length and basis match. Units are normalised first; currencies are never converted silently.
- **Fallback order:** filing, then EDGAR, then Yahoo. A Yahoo-only figure appears in the report as “provider data, not confirmed in a filing”.
- **Cross-check:** if two sources differ by more than 1% for the same metric, period, currency and basis, both are kept and a contradiction is raised.
- **Prices** are labelled with their timestamp and “delayed or historical”, never “live”.

### Deterministic calculations

| Group | Metrics | Priority |
| --- | --- | --- |
| Growth and margins | Revenue and net income growth, CAGR, operating and net margin | MVP |
| Cash quality | Operating cash flow, free cash flow, cash conversion, receivable days | MVP |
| Balance sheet and returns | Current ratio, debt to equity, interest coverage, ROE, ROCE | MVP |
| Price-based | SMA, EMA, RSI, MACD, volatility, drawdown, beta, Sharpe | Enhancement |
| Bollinger Bands, ATR, Sortino, correlation | – | Unnecessary initially |

Receivable days and cash conversion are added to your list because they often explain gaps between revenue and cash. Gross margin, quick ratio, ROA, EPS and P/E are simple additions for Phase 8. Every result stores its formula, input fact IDs and any warning, and returns “not available” for missing inputs or a zero denominator.

### Anomaly rules

These starting thresholds live in a config file and get tuned during evaluation:

- Revenue up more than 5% while operating cash flow falls
- Operating cash flow below 80% of net profit
- Receivables plus unbilled revenue growing 10 points faster than revenue
- Operating margin moving more than 2 percentage points in a year
- Debt to equity up by more than half

## 8. Document discovery

Discovery starts from a short source profile per company, not a general crawler. Each profile is a few lines of YAML, so adding a company is a configuration change.

```yaml
infosys:
  name: Infosys Limited
  tickers: {nse: INFY, yahoo: INFY.NS}
  aliases: [Infosys, INFY]
  domains: [infosys.com]
  index_pages:
    - https://www.infosys.com/investors/reports-filings.html
  sec_cik: "0001067491"
```

```mermaid
flowchart TB
  Q[Question, company, periods] --> R{Registry already covers it?}
  R -->|yes| K[Rank candidates]
  R -->|no| I[Read investor-relations pages]
  I --> E{Enough candidates?}
  E -->|no| W[Web search limited to official domains]
  E -->|yes| K
  W --> K
  K --> S[Select 1 to 3 documents]
  S --> D[Download, validate, hash]
  D --> H{Hash already processed?}
  H -->|yes| B[BM25 search over pages]
  H -->|no| X[Extract text and tables]
  X --> B
  B --> P[Passages with page numbers]
```

### Where documents can come from

| Source | What was found | Decision |
| --- | --- | --- |
| Infosys investor relations | [Lists the FY2026 annual report as PDF and HTML, plus quarterly results](https://www.infosys.com/investors/reports-filings.html); past reports sit behind another link; no call transcripts on that page | MVP |
| Wipro and TCS investor relations | Wipro lists all annual report PDFs on one page. TCS report links have no address in the page HTML | MVP; list TCS links by hand in YAML |
| Web search limited to official domains | Useful when a site changes its layout | MVP fallback |
| NSE | [No free developer API for filings](https://dev.to/datadaemon/is-there-an-nse-india-api-for-corporate-announcements-corporate-actions-and-bulk-deals-json-2d48). A sister NSE platform’s terms [bar scraping without written consent](https://analytics.nseindia.com/assets/images/FIXEDIN-Terms-of-Use.pdf) | Not in MVP; read the main site’s terms first |
| BSE | A free library works by scraping, and [its author advises against production use](https://dalalos.in/guides/bse-api) | Not in MVP |

Discovery records only the link, title, guessed type and period. Nothing is downloaded at this stage.

## 9. Document selection and ranking

Selection is code only: hard filters, then a weighted score, then a coverage check that picks the fewest documents covering the requested years.

**Hard filters** reject a document when the company does not match, no requested period is covered, the file is over 50 MB, or it is a known duplicate.

| Signal | Weight | Scored 0 to 1 by |
| --- | --- | --- |
| Document type fits the question | 0.30 | Lookup table: intent × type |
| Period coverage | 0.30 | Share of requested years covered |
| Source authority | 0.15 | Company or regulator 1.0, known third party 0.3 |
| Query relevance | 0.15 | BM25 on title and link text |
| Reporting basis | 0.10 | Consolidated 1.0, unknown 0.5, standalone 0.2 |

### Worked example

For “Infosys revenue growth and operating cash flow, FY2023 to FY2026”, an annual report shows the current and the previous year side by side. Two reports therefore cover all four years: FY2024 and FY2026.

| Candidate (illustrative scores) | Type | Period | Authority | Query | Basis | Total | Outcome |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Annual report FY2026, company site | 1.0 | 0.5 | 1.0 | 0.6 | 1.0 | 0.79 | Selected |
| Annual report FY2024, company site | 1.0 | 0.5 | 1.0 | 0.6 | 1.0 | 0.79 | Selected |
| Annual report FY2025, company site | 1.0 | 0.5 | 1.0 | 0.6 | 1.0 | 0.79 | Skipped: adds no new year |
| Annual report FY2026, third-party copy | 1.0 | 0.5 | 0.3 | 0.6 | 1.0 | 0.69 | Rejected: duplicate |
| Investor presentation FY2026 | 0.4 | 0.25 | 1.0 | 0.3 | 0.5 | 0.44 | Skipped: weaker source |

If a later year restates an earlier figure, the newer report wins and the restatement is noted. An FY2025 report is then fetched only if a figure cannot be reconciled.

The LLM helps only when rules cannot tell a document’s type. That is one batched question, and it counts against the session budget.

## 10. Company document registry

The registry is one MongoDB collection, `documents`, holding metadata only. It stops the system from rediscovering or reprocessing the same filing.

| Field group | Fields |
| --- | --- |
| Identity | `_id`, `company_id`, `title`, `doc_type` |
| Coverage | `periods`, `basis`, `published_at` |
| Source | `url`, `domain`, `authority` |
| Version | `sha256`, `etag`, `version`, `supersedes` |
| Status | `discovered`, `ready`, `failed`; `failure_reason` |
| Freshness | `discovered_at`, `last_verified_at` |

**How it prevents repeat work**

1. **Before discovery:** if the registry covers the company, type and years, and was checked recently, no site is visited. “Recently” means 30 days for past years and 1 day for the current year.
2. **Before download:** a known URL with an unchanged ETag or size is not fetched again.
3. **After download:** a matching SHA-256 reuses the existing extraction, even from a different URL.
4. **Revised filing:** same company, type and period but a new hash creates a new version that points to the old one. Evidence from the old version is marked stale.

## 11. On-demand document intelligence

A selected PDF is downloaded, read page by page, searched, and reduced to a handful of passages. The full report never reaches an LLM.

1. **Validate** the URL, content type, PDF signature and size.
2. **Hash** the file and reuse earlier work when the hash is known.
3. **Extract** text per page with PyMuPDF, keeping the PDF page number and the printed one.
4. **Find sections** from the PDF outline, or from heading patterns when there is none.
5. **Search** pages with BM25 plus a finance synonym list, such as “operating cash flow” and “net cash generated by operating activities”.
6. **Return** up to 6 passages of about 300 tokens each, with document ID, page and section.

**Tables** are extracted only from pages that look like the three main statements. Rows are matched to metric names through an alias list, and the unit is read from the table header. Simple checks then run, such as assets equalling liabilities plus equity. A table that fails is not turned into facts.

| Problem | Handling | Priority |
| --- | --- | --- |
| Long reports | Text extraction is local; only statement pages get table extraction | MVP |
| Wrong table extraction | Balance checks, then cross-check with EDGAR or Yahoo, else mark unverified | MVP |
| Mixed units | Unit read from header and stored on every fact | MVP |
| Missing or unreadable pages | Recorded on the document and shown under limitations | MVP |
| Scanned pages | Detected when a page has almost no text; reported as unreadable | MVP |
| OCR | Run on specific pages only | Enhancement |

### Why not vector search

Filings use standard wording, so keyword search with synonyms is a good fit, costs nothing and is easy to debug. Its weak spot is commentary phrased in unexpected ways. Measure passage recall on the evaluation set first, and try embeddings only if recall falls below 80%.

**Licence note:** PyMuPDF is [AGPL or commercial](https://pypi.org/project/PyMuPDF/). That suits a public portfolio repository. For a closed product, switch to pdfplumber, which is why one module wraps all PDF access.

## 12. Storage and retention

PDFs are temporary, extracted text is a cache, and only metadata, facts and cited passages are kept.

| Information | Where | Kept for |
| --- | --- | --- |
| Original PDFs | `data/cache/pdf/` | 24 hours |
| Extracted page text and tables | `data/cache/text/<sha256>.json` | 30 days since last use |
| Web page text | `data/cache/web/` | 24 hours |
| Document metadata | MongoDB `documents` | Permanent |
| Financial facts | MongoDB `facts` | Permanent, with source and date |
| Cited passages and verdicts | MongoDB `evidence` | As long as the session |
| Sessions and reports | MongoDB `sessions` | Until deleted |
| Tool and LLM logs | MongoDB `events` | 30 days, removed by a TTL index |
| Evaluation results | JSON files in the repository | Permanent, versioned in git |

```mermaid
flowchart LR
  A[PDF downloaded] --> B[Hash and extract]
  B --> C[Text cache]
  B --> D[Facts]
  C --> E[Cited passages]
  A -->|24 hours| X[Deleted]
  C -->|30 days unused| X
  D --> R[Report]
  E --> R
  D -->|newer version found| S[Marked stale]
  E -->|newer version found| S
```

A small cleanup function runs at startup and after each session. It also enforces a total cache limit, 2 GB by default, deleting the least recently used files first.

**Researching the same company again** reuses metadata, text and facts. Old facts are reused only if their document has not been superseded. Past-year figures stay valid, while prices, news and current-year results are fetched again.

## 13. Free LLM provider architecture

Use Gemini Flash-Lite as the primary model and Groq’s `gpt-oss-120b` as the fallback. Flash-Lite has the largest free daily allowance found, and Groq has clearly documented limits plus strict JSON output.

| Provider and model | Free limits | Structured output | Data and terms | Role |
| --- | --- | --- | --- | --- |
| Gemini `gemini-3.5-flash-lite` | [500 requests a day, 10 a minute, 250,000 tokens a minute](https://www.scriptbyai.com/gemini-api-free-tier-limits/), reported by third parties | Yes | Free input and output, but [content is used to improve Google products](https://aistudio.google.com/docs/pricing) | Primary |
| Groq `openai/gpt-oss-120b` | [10 requests a minute, 100 a day; 8,000 tokens a minute, 200,000 a day](https://console.groq.com/docs/rate-limits) | [Strict JSON schema](https://console.groq.com/docs/structured-outputs), not combined with tools or streaming | Check account terms | Fallback |
| Gemini `gemini-3.8-flash` | [5 a minute, 20 a day](https://www.scriptbyai.com/gemini-api-free-tier-limits/), reported by third parties | Yes | Same as Flash-Lite | Optional, report writing only |
| OpenRouter `:free` models | [20 a minute, 50 a day; 1,000 a day after buying 10 credits](https://openrouter.ai/docs/faq.md) | Depends on the model | Depends on the underlying host | Optional second fallback |
| Cerebras | [One-time $5 credit, expires after 30 days, card required](https://www.cerebras.ai/pricing) | Not checked | Trial, not a lasting free tier | Excluded |

Two cautions about these numbers:

- **Google does not publish free limits per model.** It says to [check them in AI Studio](https://ai.google.dev/gemini-api/docs/rate-limits), and third-party figures disagree. Record your own limits in Phase 0.
- **Groq labels its table as base Developer limits** and points to the account page for exact values.

Context window, native tool calling and concurrency do not affect the choice. Prompts are small, tools are requested as JSON, and only one LLM call runs at a time.

### One adapter, not four

These providers all offer an OpenAI-style chat endpoint, so one adapter class with per-provider settings replaces separate classes.

```python
class LLMProvider(Protocol):
    name: str
    async def complete(self, messages: list[Message], schema: type[BaseModel],
                       max_output_tokens: int) -> LLMResult: ...
```

```bash
LLM_PRIMARY=gemini:gemini-3.5-flash-lite
LLM_FALLBACK=groq:openai/gpt-oss-120b
LLM_WRITER=            # optional override for the report step
```

### Failure handling

1. The gateway tracks requests and tokens per minute and per day, and waits before sending if a limit would be broken.
2. On HTTP 429 it follows `retry-after`. If the wait exceeds 60 seconds, or the daily limit is reached, it moves to the fallback.
3. Timeouts and 5xx errors get 2 retries with exponential backoff, then the fallback.
4. Every response is validated against the Pydantic schema. Invalid JSON gets one repair call that includes the error.
5. If both providers fail, the session is checkpointed as `paused`, and a partial report is available.

Both providers run the same contract tests, so a switch cannot silently change output shape. LiteLLM would also work, but this adapter is small and easier to explain in an interview.

## 14. Token and usage budgeting

Every session has a fixed budget, and the router checks it before starting another cycle. The most important limit is 6,000 tokens per call, because Groq allows only 8,000 a minute.

| Limit | Quick | Standard |
| --- | --- | --- |
| LLM calls | 3 | 8 |
| Tokens per call, input plus output | 6,000 | 6,000 |
| Output tokens per call | 1,500 | 1,500 |
| Total tokens | 18,000 | 48,000 |
| Replanning cycles | 0 | 2 |
| Tool calls | 6 | 18 |
| Web searches | 1 | 3 |
| Run time | 3 minutes | 10 minutes |

### What the free tiers allow each day

These are worst-case Standard sessions, with every call at the full 6,000 tokens:

| Provider | Limit reached first | Sessions a day |
| --- | --- | --- |
| Gemini Flash-Lite, at the reported 500 requests | Requests: 500 ÷ 8 | About 62 |
| Groq | Tokens: 200,000 ÷ 48,000 | About 4 |
| OpenRouter free | Requests: 50 ÷ 8 | About 6 |

On Groq alone, full-size calls must be about 45 seconds apart, so a worst-case session takes at least 5 minutes. The UI should show “waiting for rate limit” so this does not look frozen.

### How prompts stay under 6,000 tokens

| Part | Tokens |
| --- | --- |
| Role instructions and output schema | 800 |
| Question, plan and earlier findings, as short text | 700 |
| Facts and metrics, as a compact table | 1,000 |
| Passages, 6 at about 300 each | 1,800 |
| Spare | 200 |
| Output | 1,500 |

In a Planner prompt, tool descriptions take the place of passages. If a prompt is too long, the lowest-ranked passages are removed first. No LLM call is spent on summarising.

**When the budget runs out:** the graph saves its state, writes the report with verified material if one call remains, and otherwise builds a plain report from facts and tables using code alone. Either way it lists what was not answered, and the session can be resumed with a new budget.

## 15. Agentic workflow

The path depends on what the evidence shows. The Planner chooses the steps, the Analyst reports what is still unexplained, and a code router decides whether another cycle is allowed.

```mermaid
flowchart TB
  S([Question]) --> P[Planner: LLM]
  P --> T[Run tools: no LLM]
  T --> A[Analyst: LLM]
  A --> R{Router: code}
  R -->|critical gap and budget left| P
  R -->|evidence sufficient or budget low| C[Critic: code, then LLM]
  C --> Q{Router: code}
  Q -->|critical claim failed and budget left| P
  Q -->|otherwise| W[Report writer: LLM]
  W --> F[Insert figures and final check: code]
  F --> E([Report])
```

### Routing rules

```python
def after_analyst(s):
    worth_it = any(g.critical and g.key not in s.tried_gaps for g in s.gaps)
    if worth_it and s.cycle < 2 and s.calls_left >= 4:   # plan, analyse, critic, write
        return "planner"
    return "critic" if s.calls_left >= 1 else "code_only_report"

def after_critic(s):
    if s.failed_critical and s.cycle < 2 and s.calls_left >= 3:  # plan, analyse, write
        return "planner"
    return "writer" if s.calls_left >= 1 else "code_only_report"
```

The Critic’s code checks always run. Its LLM check is skipped when there are no interpretations to judge, or when only one call is left. In the second case, affected claims are labelled “meaning not checked”.

### How the path changes with the question

| Question | Path | LLM calls |
| --- | --- | --- |
| Overview of TCS | Plan, analyse, write, with code checks only | 3 |
| Compare TCS, Infosys and Wipro | Plan, analyse, critic, write | 4 |
| Why did cash flow fall while revenue grew? | Plan, analyse, replan to filings, analyse, critic, write | 6 |
| Same, but a claim fails verification | As above, then replan, analyse, write | 8 |

### State

```python
class ResearchState(TypedDict):
    session_id: str
    question: str
    plan: ResearchPlan
    fact_ids: list[str]
    anomalies: list[Anomaly]
    findings: list[Finding]
    gaps: list[Gap]
    tried_gaps: list[str]
    verdicts: list[Verdict]
    call_hashes: list[str]      # stops duplicate tool calls
    cycle: int
    budget: Budget
    stop_reason: str | None
```

State holds IDs and short text only, so checkpoints stay small. Full passages stay in the cache and database.

### Control

- **Completion:** stop when no critical gap is open and no critical claim has failed, or when the cycle, call or time limit is reached. The reason is always recorded.
- **Duplicate calls:** tool name plus sorted arguments is hashed. A repeat returns the earlier result.
- **Checkpoints:** LangGraph saves to MongoDB after every step, so resuming repeats at most one step.
- **Tool errors:** a failed tool becomes an observation that the Planner can work around. Each tool gets one automatic retry.

## 16. Evidence and citations

The LLM never types a figure. It writes `[[F12]]`, and code replaces that with the stored value, unit, period and citation. An invented number has no ID, so it cannot appear in the report.

Evidence records are created by code when a tool returns a fact, calculation or passage. Agents can only refer to them.

| Field group | Fields |
| --- | --- |
| Identity | `_id`, `session_id`, `kind` (fact, calculation or passage), `company_id` |
| Content | `passage` or `fact_id`, `formula`, `input_ids` |
| Source | `title`, `url`, `domain`, `document_id`, `page`, `authority` |
| Dates | `published_at`, `event_date`, `period`, `retrieved_at` |
| Status | `verdict`, `checks`, `stale`, `contradicts` |

Two records are duplicates when the source, page and normalised text match, or when they point at the same fact.

### What the Critic checks

| Check | Method |
| --- | --- |
| Every ID in a claim exists | Code |
| Quoted passage really appears on that page | Code, tolerant text match |
| Calculation gives the same result when repeated | Code |
| Period, basis, unit and currency match the claim | Code |
| No digits typed directly in narrative text, except years | Code |
| Source is current and not superseded | Code |
| Two sources disagree on the same figure | Code, over 1% difference |
| Passage supports the interpretation | LLM: supports, partly, contradicts or insufficient |
| Another explanation fits as well | LLM, in the same call |

### Labels shown to the reader

| Label | Meaning |
| --- | --- |
| Verified fact | Found in a filing; all code checks passed |
| Calculated | Computed by code from listed facts |
| Interpretation | LLM reasoning whose passages support it |
| Hypothesis | Plausible, but support is partial |
| Unresolved | Needed evidence was not found |
| Unsupported | Failed a check; removed from the report body and listed in the audit view |

**Contradictions** are shown, not hidden. The report gives both values and prefers the more authoritative, more recent source, saying so.

## 17. Database schema

MongoDB with five collections covers the MVP. It fits because evidence and plans are nested and vary in shape, and TTL indexes handle expiry without extra code.

| Collection | Purpose | Main fields | Indexes |
| --- | --- | --- | --- |
| `sessions` | One per research run, including plan, findings and final report | `question`, `status`, `plan`, `budget`, `report`, `stop_reason` | `created_at` |
| `documents` | Document registry | Section 10 | Unique `sha256` when present; `url`; `company_id + doc_type + periods` |
| `facts` | Financial figures | Section 7 | Unique `company_id + metric + period + basis + currency + source + source_ref` |
| `evidence` | Passages, calculations and verdicts | Section 16 | `session_id`; `document_id` |
| `events` | Append-only log of steps, tools and LLM usage | `session_id`, `seq`, `type`, `summary`, `tokens`, `latency_ms`, `provider` | Unique `session_id + seq`; `provider + ts`; TTL on `ts` |

LangGraph adds its own checkpoint collections, managed by its MongoDB library. Section 12 lists retention.

`events` does four jobs: live progress, debugging, daily quota counting and evaluation metrics.

### What happened to the other proposed collections

| Proposed | Decision |
| --- | --- |
| `companies` | Three YAML files with checked filing links, and `nse.csv` for the rest |
| `research_tasks`, `agent_outputs` | Inside `sessions` |
| `source_metadata` | Inside `documents` and `evidence` |
| `tool_execution_logs` | `events` |
| `verification_results` | Inside `evidence` |
| `evaluation_runs` | JSON files in git |
| `users` | Advanced; add with authentication |
| Portfolio, orders, backtests | Unnecessary; removed |

**Redis is not needed.** Caching uses files and MongoDB, progress uses `events`, and rate limits live in memory with daily totals counted from `events`. Add Redis only if several backend processes run at once.

**Alternative:** SQLite would need no server and also works for one user. MongoDB stays because it was your preference and the setup cost is one Docker command.

## 18. Backend architecture

FastAPI starts research as a background asyncio task and streams progress with Server-Sent Events. One session runs at a time and others wait in a queue, because free limits make parallel runs pointless.

| Endpoint | Purpose | Priority |
| --- | --- | --- |
| `POST /api/research` | Start; returns 202 with an ID | MVP |
| `GET /api/research` | List past sessions | MVP |
| `GET /api/research/{id}` | Status, plan, budget used, report | MVP |
| `GET /api/research/{id}/events` | Live progress over SSE | MVP |
| `GET /api/research/{id}/evidence` | Evidence with verdicts | MVP |
| `POST /api/research/{id}/resume` | Continue a paused session | MVP |
| `POST /api/research/{id}/cancel` | Stop after the current step | MVP |
| `GET /api/health` | Database, MCP server, remaining quota | MVP |
| `GET /api/companies/{id}/facts` | Data for the company dashboard | Enhancement |
| `/api/evaluation/*` | Evaluation runs from the command line instead | Unnecessary initially |
| `/api/portfolio/*` | – | Unnecessary; removed |

```json
{
  "question": "Why did Infosys's operating cash flow fall while revenue grew?",
  "company_ids": ["infosys"],
  "periods": ["FY2022", "FY2023"],
  "depth": "standard"
}
```

Only `question` is required. The Planner works out the rest and shows it, so the user can cancel if it misread the question.

### One session, start to finish

```mermaid
sequenceDiagram
  participant U as Browser
  participant A as FastAPI
  participant G as LangGraph
  participant M as MCP server
  participant L as LLM gateway
  participant D as MongoDB
  U->>A: POST /api/research
  A->>D: Create session
  A-->>U: 202 with ID
  U->>A: Open event stream
  A->>G: Start background task
  loop Until evidence is sufficient or budget ends
    G->>L: Plan or replan
    G->>M: Run planned tools
    M-->>G: Facts and passages
    G->>L: Analyse
    G->>D: Checkpoint and events
    A-->>U: Progress events
  end
  G->>L: Verify meaning, then write
  G->>D: Save report
  A-->>U: Done
  U->>A: GET report and evidence
```

- **SSE over WebSockets:** updates flow one way only, and browsers reconnect by themselves. The last event ID lets the server replay missed events from `events`.
- **Errors** use one shape: `code`, `message`, `retryable`.
- **Restart:** sessions left `running` after a crash are marked `paused` at startup and can be resumed.
- **Authentication:** none in the MVP, and the server listens on localhost only. Add it before any public deployment, because visitors would otherwise use up your quota.

## 19. Frontend architecture

Three screens are enough to show the whole idea. The live run screen matters most, because it makes the replanning visible.

| Screen | Contents | Priority |
| --- | --- | --- |
| Ask | Question box, optional company, years and depth, past sessions, remaining quota today | MVP |
| Live run | Timeline of steps, tool summaries, documents selected and rejected with reasons, replanning events, budget meter | MVP |
| Report | Narrative, charts, financial tables, risks, limitations; clicking a citation opens the passage, page and verdict | MVP |
| Company dashboard | Price history, ratios, trends | Enhancement |
| Evaluation dashboard | A generated results table in the README covers this at first | Enhancement |

Your separate Evidence Explorer becomes the side panel of the report, where readers need it.

**Report structure:** summary, key figures, what changed and why, counter-arguments, risks, unresolved questions, sources. Code builds the tables, charts and sources; the LLM writes only the connecting text. Peer, technical and news sections appear only when that work was done.

**Example of a replanning event**

> Replanned: operating cash flow and revenue moved in opposite directions, and the statements do not explain why. Next: search the annual report for working capital commentary.

These lines come from the plan’s `purpose` and `reason` fields. No private model reasoning is shown.

**Stack:** React, TypeScript, Vite, Tailwind and Recharts. Use TanStack Query for server data and the browser’s built-in `EventSource` for progress. No global state library is needed.

## 20. Evaluation architecture

Evaluation runs from the command line against 20 fixed questions, and most scoring is done by code. A full run needs at most 160 LLM calls.

### Dataset

| Type | Count | Tests |
| --- | --- | --- |
| Simple overview or figure lookup | 6 | Accuracy, and not over-investigating |
| Investigation | 6 | Replanning and document use |
| Comparison | 4 | Matching periods, basis and currency |
| Trap: false premise or no available evidence | 4 | Saying “not found” instead of guessing |

Each item stores the question, expected figures with source page, acceptable documents, key evidence, and whether a replan is expected. You enter the expected values by hand from filings, never from an LLM.

### Main demo case

Infosys FY2023 is the demo for “why did cash flow fall while revenue grew?”. [Revenue rose 20.7% to ₹1,46,767 crore](https://www.sec.gov/Archives/edgar/data/1067491/000106749123000027/exv99w02.htm). In the same release, trade receivables rose about 12% and unbilled revenue about 34%.

**Confirmed:** consolidated operating cash flow [fell from ₹23,885 crore to ₹22,467 crore](https://www.infosys.com/investors/reports-filings/quarterly-results/2022-2023/q4/documents/consolidated/consol-fy23-annual-finstatement.pdf). Receivables look like the cause but are not: they absorbed less cash than in FY2022. Smaller inflows from other liabilities and payables, plus higher taxes, mattered more. The system should find this and reject the obvious answer.

### Metrics

| Metric | Scored by | MVP target |
| --- | --- | --- |
| Financial figure accuracy | Code, against expected values | 95% |
| Calculation accuracy | Unit tests | 100% |
| Citation accuracy: passage is on the cited page | Code | 98% |
| Interpretation supported by its passage | You, on a sample of 30 | 85% |
| Unsupported claims in the final report | Code and sample | Under 5% |
| Correct document selected | Code | 85% |
| Passage recall in the top 6 | Code | 80% |
| Replanned when expected, and only then | Code | 80% |
| Trap questions handled correctly | Code and review | 4 of 4 |
| Valid JSON on first try | Code | 95% |
| Calls, tokens, latency, failures | `events` | Reported, no target |

Targets are goals, not results. Nothing has been measured yet.

### Ablation studies

Use a fixed subset of 8 questions, which is at most 64 calls per variant.

| Comparison | Question answered | Priority |
| --- | --- | --- |
| One pass or up to 2 replans | Does replanning earn its extra calls? | MVP |
| Critic off or on | Does it reduce unsupported claims? | MVP |
| Web search only or with filings | Is document intelligence worth it? | MVP |
| One agent or three roles | Is multi-agent justified? | MVP |
| Gemini or Groq | Which model gives more quality per call? | Enhancement |
| Fixed or adaptive workflow | What does adaptive routing save? | Enhancement |
| Simple or ranked document selection | Does scoring help? No LLM needed | Enhancement |
| Compression strategies | – | Unnecessary initially |

With the baseline, the four MVP studies need up to 320 calls. That fits in one day at Flash-Lite’s reported limit, but takes about 10 days on Groq’s token limit.

**Keep a component only if it earns its cost.** It should clearly improve a main metric for the calls it uses; otherwise remove it and say so in the README. Eight questions give direction, not proof, so report counts such as “6 of 8”.

**Saving quota:** recorded LLM responses are replayed in all automated tests, so only evaluation runs use live calls.

## 21. Security and reliability

The main threat is hostile text inside a web page or PDF. The strongest protection is structural: passages go only to the Analyst and Critic, which cannot request tools.

| Risk | Protection | Priority |
| --- | --- | --- |
| Prompt injection | Passages are wrapped and marked as data; plans may only name known tools; arguments are schema-checked; tool lists and prompts are fixed in code | MVP |
| Server-side request forgery | One `safe_fetch` function for all downloads: http and https only, private and local addresses blocked, every redirect rechecked | MVP |
| Harmful or huge files | 50 MB limit, PDF signature check, extraction timeout | MVP |
| Leaked keys | Environment variables only, removed from logs; the MCP server process receives no LLM keys | MVP |
| Runaway cost or loops | Budgets, cycle limit, duplicate-call check | MVP |
| Losing work | Checkpoint after every step, resume endpoint | MVP |
| Burdening source sites | One request at a time per domain, 1-second gap, caching, `robots.txt` respected | MVP |
| Public misuse | Authentication and per-user limits | Advanced |

There is no code execution tool, no trading, and no tool that writes outside the cache and database. Reports carry a line saying they are research output and not investment advice.

Logs are structured JSON with the session ID on every line. No external monitoring service is needed for a local MVP.

## 22. Repository structure

The layout mirrors the two processes. Create each file only in the phase that needs it.

```text
finsight-ai/
├── backend/
│   ├── finsight/
│   │   ├── main.py  config.py  db.py  schemas.py
│   │   ├── api/            research.py  health.py
│   │   ├── graph/          state.py  nodes.py  router.py  workflow.py
│   │   ├── agents/         profiles.py  prompts/
│   │   ├── llm/            gateway.py  provider.py  limits.py
│   │   ├── evidence/       store.py  critic.py  report.py
│   │   └── tool_client.py
│   ├── finsight_mcp/
│   │   ├── server.py       all tool definitions
│   │   ├── sources/        filings.py  edgar.py  yahoo.py
│   │   ├── documents/      discovery.py  ranking.py  registry.py
│   │   │                   extract.py  tables.py  search.py  cache.py
│   │   ├── analysis/       metrics.py  anomalies.py
│   │   └── web/            search.py  safe_fetch.py
│   ├── companies/          infosys.yaml  tcs.yaml  wipro.yaml
│   └── tests/              unit/  integration/  recordings/
├── evaluation/             dataset/  run.py  results/
├── frontend/src/           screens/  components/  api/  types/
├── docs/                   ARCHITECTURE.md  EVALUATION.md
├── data/cache/             not committed
├── docker-compose.yml      MongoDB only
├── .env.example
├── README.md
└── DEVELOPMENT_STATUS.md
```

- **`services/` is gone.** Each module already holds its own logic.
- **Four documents instead of nine.** Setup goes in the README. FastAPI generates the API reference, and the MCP tool list is generated from the server’s schemas.

## 23. External dependencies and API requirements

The MVP needs three free API keys: Gemini, Groq and Tavily. Everything else is open source or needs no key.

### API keys

| Service | Variable | Free allowance | Required |
| --- | --- | --- | --- |
| Google AI Studio | `GEMINI_API_KEY` | Section 13 | Yes |
| Groq | `GROQ_API_KEY` | Section 13 | Yes, as fallback |
| Tavily search | `TAVILY_API_KEY` | [1,000 credits a month, no card](https://apidog.com/blog/free-web-search-api/); 1 credit per basic search | Yes, for web tools |
| SEC EDGAR | `SEC_USER_AGENT` | No key; send a contact string | Yes |
| OpenRouter | `OPENROUTER_API_KEY` | Section 13 | No |

At 3 searches a session, Tavily covers about 330 sessions a month. Brave Search is the alternative, but it [needs a card and has no free plan beyond a $5 monthly credit](https://www.firecrawl.dev/blog/brave-search-api-alternatives). Gemini’s built-in Google Search grounding is [not available on the free tier for its newer models](https://aistudio.google.com/docs/pricing).

### Technology

| Technology | Problem it solves | Alternative | Licence | Priority |
| --- | --- | --- | --- | --- |
| Python 3.11+ | Backend and data work | – | Open source | MVP |
| FastAPI, Pydantic v2 | API and strict schemas everywhere | Flask | MIT | MVP |
| LangGraph | Loops, conditional routing, checkpoints | Hand-written state machine | MIT | MVP |
| `mcp` Python SDK | Real tool discovery and calls | FastMCP package | MIT | MVP |
| MongoDB, PyMongo async | Sessions, facts, evidence | SQLite | SSPL server, Apache driver | MVP |
| PyMuPDF | PDF text, pages, tables | pdfplumber | AGPL or commercial | MVP |
| bm25s | Keyword ranking of pages | rank-bm25, last released in 2022 | MIT | MVP |
| HTTPX, Trafilatura | Fetching pages, extracting clean text | BeautifulSoup alone | BSD, Apache | MVP |
| yfinance | Quick trends and prices | – | Apache; Yahoo’s terms apply to the data | MVP |
| React, TypeScript, Vite, Tailwind, Recharts | Frontend | – | MIT | MVP |
| Pytest | Tests | – | MIT | MVP |
| LangChain | Nothing the plan needs beyond what LangGraph installs | – | MIT | Unnecessary initially |
| Redis | – | Section 17 | – | Unnecessary initially |
| Vector database | – | Section 11 | – | Unnecessary initially |

Current versions at the time of writing are `mcp` 2.4.1, `langgraph` 1.3.6, `fastapi` 0.170.1, `pymupdf` 2.3 and `yfinance` 1.9.0. Pin exact versions in a lock file. Many MCP tutorials use the older `FastMCP` class name; version 2 of the official SDK calls it `MCPServer`.

## 24. Implementation roadmap

Phases 0 to 7 make the MVP. The first end-to-end demo arrives at Phase 4, from the command line. No phase starts until the previous one passes its acceptance test.

| Phase | Objective | Deliverable | Acceptance test | Live LLM use |
| --- | --- | --- | --- | --- |
| 0. Contracts and checks | Remove unknowns | Keys, real quotas, checked company pages, confirmed demo case, schemas | Demo figures found by hand in the filing | A few test calls |
| 1. Backend and LLM gateway | Reliable, budgeted LLM calls | FastAPI, MongoDB, gateway with fallback | A simulated 429 switches provider and still returns valid JSON | About 20 calls |
| 2. MCP server and financial data | Real tools with real data | Server, client, 4 data and analysis tools | Client discovers tools and flags the demo anomaly | None |
| 3. Document intelligence | Find and read the right filing | 5 document tools, 2 web tools, registry, cache | Correct page found for 8 of 10 test questions; second run downloads nothing | None |
| 4. Agent loop | Investigate without a fixed path | Planner, Analyst, router, writer, checkpoints | Demo question triggers a replan; overview question does not | 3 to 8 per run |
| 5. Evidence and Critic | Trustworthy output | Evidence store, checks, labels, cited report | Planted wrong figure, quote and period are all caught | 1 more per run |
| 6. Evaluation | Prove it | 20 questions, runner, 4 ablations | Results reproducible from one command | Up to 480 in total |
| 7. Frontend | Show it | 3 screens | A new user completes a run and opens a citation without help | Demo runs only |
| 8. Enhancements | Broaden | News and risk profiles, technical metrics, OCR, dashboards, more companies | Each improves an evaluation metric | Varies |
| 9. Advanced | Share it | Authentication, deployment, PDF export | Safe for public visitors | Varies |

### Build details

| Phase | Depends on | Main files | Tests | Main challenge |
| --- | --- | --- | --- | --- |
| 0 | – | `schemas.py`, `companies/`, `evaluation/dataset/` | Schema tests | TCS report links must be collected by hand |
| 1 | 0 | `main.py`, `config.py`, `db.py`, `llm/` | Fake provider: 429, timeout, invalid JSON, budget end | Accurate rate limiting |
| 2 | 1 | `finsight_mcp/server.py`, `sources/`, `analysis/`, `tool_client.py` | Known-answer metrics; real MCP round trip; bad arguments | Currency and basis mismatches |
| 3 | 2 | `documents/`, `web/` | Saved sample PDFs; blocked private addresses; duplicates | Statement tables |
| 4 | 2, 3 | `graph/`, `agents/`, `tool_client.py` | Router truth table; replayed runs; resume after a kill | Small models making poor plans |
| 5 | 4 | `evidence/` | One planted error per check | Matching passages despite PDF spacing |
| 6 | 5 | `evaluation/run.py` | Scorer tests | Daily quotas |
| 7 | 5 | `frontend/`, `api/` | API tests; one browser test | Reconnecting to a live run |

Phase 6 and Phase 7 can overlap, which helps while evaluation waits for daily quotas.

## 25. Technical risks and mitigations

The two risks most likely to hurt the project are table extraction and shrinking free quotas. Both are tackled early.

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Annual report tables extract wrongly | High | High | Balance checks, cross-check with EDGAR and Yahoo, unverified label; if a layout still fails, add a company-specific row map |
| Free quotas change or disappear | High | High | Providers set by configuration, 6,000-token cap, two tested providers, recorded responses |
| Small models plan badly | Medium | High | Only 11 tools, strict schemas, one repair try, default plan per intent when planning fails twice |
| Company sites change or block access | Medium | High | Official-domain web search as fallback; option to paste a PDF link |
| Yahoo data breaks or is wrong | Medium | Medium | Never treated as verified; filings remain the source |
| Critic approves weak reasoning | Medium | Medium | Code checks first; human sample in evaluation; honest labels |
| Demo fails live because of quota | Medium | Medium | Replay mode that shows a saved real run, clearly labelled as a replay |
| Scope grows | High | Medium | Anything new must improve an evaluation metric |

## 26. MVP scope

The MVP answers overview, investigation and comparison questions about Infosys, TCS and Wipro, on one computer, with free APIs.

| Feature | Class |
| --- | --- |
| Planner, Analyst and Critic with up to 2 replans | Required for MVP |
| Custom MCP server with 11 tools | Required for MVP |
| LLM gateway: budgets, fallback, schema validation | Required for MVP |
| Statements from filings, EDGAR and Yahoo | Required for MVP |
| Deterministic metrics and anomaly rules | Required for MVP |
| Document discovery, ranking, registry, PDF search | Required for MVP |
| Temporary PDFs, text cache, cleanup | Required for MVP |
| Evidence store, code checks, cited report | Required for MVP |
| Basic web search and page reading | Required for MVP |
| Checkpoint, pause and resume | Required for MVP |
| Three-screen frontend with live progress | Required for MVP |
| 20-question evaluation and 4 ablations | Required for MVP |
| News and Risk analyst profiles | Useful enhancement |
| Technical indicators and price risk metrics | Useful enhancement |
| OCR for scanned pages | Useful enhancement |
| Company and evaluation dashboards | Useful enhancement |
| More companies, transcripts, credit rating reports | Useful enhancement |
| Authentication and public deployment | Advanced feature |
| PDF export of reports | Advanced feature |
| Temporary semantic search | Advanced feature, only if recall is too low |
| NSE and BSE integration | Unnecessary initially |
| Redis, microservices, persistent vector database | Unnecessary initially |
| Paper portfolio and backtesting | Unnecessary; recommend removing |

## 27. Acceptance criteria

The MVP is done when all of these are true and shown by a test or a recorded run:

- [ ] The cash flow question about Infosys produces a cited report within 8 LLM calls, using free tiers only
- [ ] That run includes at least one replan caused by the evidence, visible on screen
- [ ] A simple overview question finishes in 3 calls with no replan
- [ ] The MCP server’s tools are discovered at runtime and also work from MCP Inspector
- [ ] Every figure in a report opens its source: a filing page, a formula with inputs, or a labelled provider record
- [ ] A planted wrong figure, false quote and mismatched period are all caught
- [ ] A question with no available evidence returns “unresolved”, not a guess
- [ ] Repeating a question downloads no PDF a second time while the cache is valid
- [ ] Blocking the primary provider switches to the fallback without breaking the run
- [ ] Stopping the backend mid-run and resuming repeats at most one step
- [ ] PDFs older than 24 hours are removed automatically
- [ ] Evaluation and ablation results come from one command and are saved in git
- [ ] A new user can set up and run the project from the README alone

The build order, setup commands and tests are in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).
