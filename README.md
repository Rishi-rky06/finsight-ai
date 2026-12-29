# FinSight AI

An agent that researches Indian listed companies and shows its evidence. It screens 220 large NSE companies for figures that do not fit together, using Yahoo Finance data. Then it investigates why: it plans, reads the annual report where one can be found, replans when the figures show something unexpected, checks its own claims, and writes a report where every figure opens its source.

![ITC's FY2025 profit jump, with each possible explanation tested against the figures](docs/images/itc-case.png)

*A real run on a free model, 5 model calls. Net profit rose by ₹14,301 crore, but a gain of ₹14,455 crore came from a business that was sold or closed. The normal business added ₹524 crore.*

**Built with** Python, FastAPI, LangGraph, MCP, MongoDB, React and TypeScript.

## Results in short

| Test on 20 questions about Infosys, TCS and Wipro | Result |
| --- | --- |
| Expected figures retrieved correctly, with their source | 50 of 50 |
| Quoted passages found on the cited page | 6 of 6 |
| Trick questions handled (false premise, or no data) | 4 of 4 |
| Main causes of a cash flow change named in the claims | 3 of 10 |
| Model calls and time per question, on average | 4.0 calls, 31 seconds |

7 of 9 targets are met. This is the second run, after faults found by the first one were fixed, so it is not an independent test. The scores show whether the right data was found and cited, more than whether the reasoning is right. All numbers, misses and caveats are under [Evaluation](#evaluation).

## What makes it different

- **The model never supplies a number.** Python calculates every figure. The model writes `[[F12]]`, and code inserts the value, unit, year and citation. A sentence with a typed figure is removed.
- **Replanning is driven by evidence.** If revenue rises while cash flow falls, the next step is the filing, not a guess.
- **Checks run in code first.** Wrong period, mixed currency, standalone against consolidated, false quotes, and causes that moved the other way are rejected before a model is asked about meaning.
- **Small budget.** At most 8 model calls per question, on free tiers. Scanning all companies uses none.

This is research output, not investment advice.

## What you can ask

| Kind | Example | Model calls |
| --- | --- | --- |
| Find | Which companies' profits are growing while their cash flow is falling? | 0 |
| Scan | Scan all companies and investigate the 5 most suspicious | 0, then up to 8 a case |
| Investigate | Is ITC's FY2025 profit jump from its normal business or a one-off? | up to 8 |
| Challenge | I think Tata Steel's recovery is real. Try to prove me wrong | up to 8 |
| Past plans | What did Infosys plan in FY2023, and did it happen? | usually 2 |
| Watch | Watch Titan and ITC | 0 |
| Research | Compare revenue growth at TCS, Infosys and Wipro in FY2023 | up to 8 |

![Warnings for all companies, heaviest first](docs/images/warnings.png)

Start with **Scan all companies** on the first page. It takes about one and a half minutes the first time. A warning means "worth checking". It is not proof of wrongdoing and, as [our own test](docs/BACKTEST.md) shows, it does not predict next year's profit.

## How it works

```
question -> Planner -> tools (MCP server) -> Analyst -> Critic -> Writer -> cited report
              ^                                 |          |
              +------------- replan ------------+----------+
```

React and Vite on the front, FastAPI and LangGraph behind it, a separate MCP server with 11 tools, MongoDB for sessions and checkpoints.

**Why a separate MCP server?** The tools download and read files from outside. They run in their own process, which never receives the model keys. The same tools also work in MCP Inspector or another MCP client. The checks on claims stay outside MCP, so that a model cannot skip them.

The design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Set up

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 22 or newer.

1. Get a free key from [Google AI Studio](https://aistudio.google.com/apikey), [Groq](https://console.groq.com/keys) or [NVIDIA](https://build.nvidia.com/settings/api-keys). One is enough. With several, the next takes over when one is unavailable. To use NVIDIA first, set `LLM_PRIMARY=nvidia:nvidia/nemotron-3.5-lightning-30b-a3b`. NVIDIA offers its free endpoints for development and testing, not production. A [Tavily](https://app.tavily.com/) key is optional and turns on web search.
2. Copy `.env.example` to `.env` and fill in the keys. The SEC asks automated clients for contact details, so you may put your own in `SEC_USER_AGENT`, or delete that line to use a generic name.
3. Install and start:

```bash
docker compose up -d
cd backend && uv sync && uv run uvicorn finsight.main:app --port 8000
```

In a second terminal:

```bash
cd frontend && npm ci && npm run dev
```

Open http://localhost:5173.

**Without keys** you can still look around. This starts the same backend with a scripted stand-in for the model and a few cut filing pages. It follows fixed rules and is not a demonstration of quality:

```bash
cd backend && uv run python -m tests.scripted_server
```

Other commands:

```bash
cd backend && uv run python -m finsight.cli "Give an overview of TCS for FY2023"      # one run in the terminal
cd backend && npx @modelcontextprotocol/inspector uv run python -m finsight_mcp.server # look at the tools
```

## Tests

```bash
bash scripts/check.sh                                # ruff, mypy and pytest; needs MongoDB, never calls a model
cd frontend && npm run build && npm run test:e2e     # browser test, uses your installed Chrome
cd backend && uv run pytest -m live                  # search on a full annual report, downloads it
```

After changing the API, run `npm run types` in `frontend/`.

## Evaluation

Twenty questions with expected figures and pages taken from the filings. See [docs/EVALUATION.md](docs/EVALUATION.md).

<!-- results:start -->
| Metric | Target | before_fixes (20) | baseline (20) |
| --- | --- | --- | --- |
| Financial figure accuracy | 95% | 44 of 50 | 50 of 50, met |
| Citation accuracy | 98% | 7 of 7 | 6 of 6, met |
| Claims supported (code and Critic) | 95% | 41 of 41 | 37 of 37, met |
| Correct document selected | 85% | 6 of 6 | 6 of 6, met |
| Passage recall in the top 6 | 80% | 2 of 4 | 2 of 4, missed |
| Replanned when expected, and only then | 80% | 14 of 16 | 15 of 16, met |
| Expected cash flow drivers named | 80% | 3 of 10 | 3 of 10, missed |
| Trap questions handled correctly | 100% | 3 of 4 | 4 of 4, met |
| Valid JSON on first try | 95% | 80 of 80 | 80 of 80, met |
| LLM calls per question | - | 4.0 | 4.0 |
| Tokens per question | - | 8,493.4 | 8,820.5 |
| Seconds per question | - | 31.5 | 30.8 |
| Runs that failed | - | 0 | 0 |

Models: gemini:gemini-3.5-flash-lite. Prompts: 2026-12-29.6, 2026-12-29.7. Commits: 27377db, 84c91d4. Dates: 2026-12-29 to 2026-12-29.
Eight-question runs show a direction, not proof. Interpretation quality also needs a human sample of 30.
<!-- results:end -->

How it works: code compares each finished report with expected figures, pages and cash flow lines taken from the filings. No model gives scores. The Critic is part of the app, not of the evaluation, but "Claims supported" relies on its verdicts.

What an audit of the scoring found:

- **The nine scores do not judge reasoning.** When the text of a finished report was replaced by a wrong answer, most of them stayed the same. A separate reasoning score was added for this, see below.
- **Figures** count when they are among the report's sources, with the right value, year and currency. Of the 50, 25 stand in the answer text, 22 are inputs of a calculation that the text cites, and 3 appear only elsewhere in the report, such as its tables.
- **Claims supported** is close to circular, because claims that the checks reject are removed before counting.
- **Citation accuracy** nearly always passes, because code copies each passage from the page it cites.
- **Trap questions** with a false premise are checked by looking for words such as "rose". A wrong answer can pass. The four answers counted here were also read and do handle the trap.
- The checks may be too strict: several of the 7 claims they rejected over both runs look true.

### Reasoning score

For the four questions that ask why operating cash flow changed, code checks whether the answer names the right causes, says which way they moved, blames nothing that moved the other way, and names the largest cause before small ones. The truth is each filing's own cash flow statement.

| | First run | After the fixes |
| --- | --- | --- |
| Whole report | 69% | 94% |
| Model's own words, without the sentences that code adds | 56% | 75% |

Four questions are far too few for a general claim. The rules were written after these answers had been read, and the model is shown the cash flow lines sorted by size, which makes naming them easier. The score does not judge whether a conclusion follows from the evidence. Every miss is listed in [REASONING.md](evaluation/results/REASONING.md).

Next steps would be a check of the winner in comparisons, a count of wrongly rejected claims, questions on companies outside IT, and a separate judge model that is first compared with human scores. None of these exist yet.

How to read this:

- The questions cover Infosys, TCS and Wipro only. The scanner, cases, challenges and past plans are not part of it.
- `before_fixes` is the first run and `baseline` the current version. Three faults seen in the first run were fixed in between, so the second run shows that those fixes work. It is not an independent test.
- Eight of the twenty questions had also been tried once or twice while the app was being built.
- The scores miss some faults, such as an operating margin that depends on the source used. See [docs/EVALUATION.md](docs/EVALUATION.md).
- "Claims supported" is partly judged by the same model that wrote the claims. No person has scored the answers, and the expected figures, which a program read from the filings, still need a review by a person.
- The runs without the Critic, without replanning and without documents have not been done, so it is not shown that these steps help.

## Known limits

- 220 companies, up to three per question. Add more with `cd backend && uv run python ../scripts/add_companies.py "TICKER|Everyday name"`. Companies whose reported years are not all April to March, such as Nestlé India and ABB India, are left out.
- Infosys, TCS and Wipro have filing links checked by hand. For the others, first figures come from Yahoo Finance (usually the last four years), and the annual report is searched for on the company's own site. The report says which of the two an answer rests on.
- The operating margin depends on the source. For Wipro FY2023 it is 15.4% with SEC data, as the company states, and 14.9% when worked out from its annual report.
- When asked which of two companies is better, the answer may show both figures without naming one.
- Annual reports are not always found. Some sites forbid automated downloads or drop the connection. The cause of a change is then left unresolved.
- Statement figures are used only when the statement adds up. Of ten new companies' reports, six gave checked figures. For the rest the commentary is still read, and the figures stay unconfirmed.
- Warnings rest on yearly figures from Yahoo Finance, so an error there can cause a false warning. "One-off items" follow Yahoo's classification. Brokers and asset managers get no cash or debt warnings.
- The check of past plans reads only the passages that match a search. "Not found" does not mean that a plan was dropped.
- For banks, lenders and insurers only net profit, net interest income and return on equity are used.
- TCS does not file with the SEC, so its first figures come from Yahoo Finance and are labelled as not confirmed until a filing is read.
- The Wipro FY2026 annual report has a table layout the checks refuse. SEC figures are used for that year.
- Scanned pages are reported as unreadable. There is no OCR.
- There is no login. Run it on your own machine only.
