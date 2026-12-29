# Development status

A log in the order of the work, so early entries describe the state at that time. The latest state is at the end, under "Tests with real models".

## Blockers and decisions
- **No `.env` and no LLM or Tavily keys were found (2026-12-29).** Live LLM runs, live web search and the evaluation were not tested at that time. All three were done later, see below.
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

## Phase 6: evaluation
- Works: 20 questions (6 overview, 6 investigation, 4 comparison, 4 trap), nine metrics with tests, runner with resume and quota stop, four ablation switches, README table.
- `--check-dataset`: all 54 expected figures and key sentences are printed on the pages named. All are marked `needs_human_review: true`.
- **Not run in this phase, for lack of a key.** The 20 questions were run later, see the end. The ablations have still not been run, so "Done when" is only partly met. Command and steps: `docs/EVALUATION.md`.
- Fixes found on the way: two-column pages no longer mix their columns; an overview question that the evidence cannot answer is now unresolved; a comparison with a missing year now replans to the filing (Yahoo has no TCS FY2022).

## Phase 7: API and frontend
- Works: start, list, read, evidence, events, resume, cancel; one session at a time; Ask, Live run and Report screens with evidence panel, replay, and loading, empty, error and paused states; light and dark; narrow screens.
- The browser tests use the real API, graph, tools and MongoDB with a scripted model and cut filings: `3 passed`.
- "Someone who has never seen it uses it without help" was not tested with a person.

## Final test (2026-12-29)
- ruff and mypy clean; pytest `160 passed`; frontend lint and build clean; Playwright `3 passed`.
- Real app started with uvicorn and the stdio MCP server: health `ok`, 11 tools. A dummy key was used and no model was called.
- Killed the server process during a replan and restarted it: status `paused`, resumed at the interrupted tools step, finished with 6 model calls, Planner not repeated. Scripted model.
- Live filings with a scripted model: Infosys, Wipro and the three-company comparison all finished, in 6, 5 and 5 calls.
- At that time no live model call had been made. See "Live test" below.

### Acceptance criteria (architecture, section 27)

| Criterion | Result | Evidence |
| --- | --- | --- |
| Infosys cash flow question gives a cited report within 8 calls, on free tiers | Passed | Live on Gemini, twice: 6 calls, 23,885 to 22,467 crore, page 77 cited, receivables not blamed |
| That run includes a replan caused by evidence, visible on screen | Passed | Live run replanned to the annual report; shown on screen in the browser test |
| Simple overview: 3 calls, no replan | Passed | Live: TCS FY2023, 3 calls, no replan |
| Tools discovered at runtime, work from MCP Inspector | Passed | Inspector lists 11 tools; `resolve_company` called from it |
| Every figure opens its source | Passed | `test_full_path` opens every source; browser test |
| Planted wrong figure, false quote and mismatched period are caught | Passed | `test_planted_errors.py` |
| No evidence gives "unresolved" | Passed | Live: Infosys FY2035 and Wipro cryptocurrency were both unresolved |
| Repeating a question downloads no PDF again | Passed | `test_second_run_downloads_nothing`; live: 0 downloads |
| Blocked primary provider switches to the fallback | Passed | Live: invalid Gemini key, Groq finished the run |
| Stop mid-run and resume repeats at most one step | Passed | Real process kill, above |
| PDFs older than 24 hours are removed | Passed | `test_cache.py`; runs at start, after sessions and every 30 minutes when idle |
| Evaluation and ablations come from one command, saved in git | Partly | 20 questions run and saved. Ablations not run |
| New user can set up from the README alone | Partly | Fresh clone installs, builds and passes the tests; no person has tried it |

After the last extraction and label changes, the live search test passed again and the statement tables of the real filings still reconcile, with Wipro FY2026 refused as before. A fresh clone installs, builds and passes: `160 passed`. That check found that the test data had been left out of git; it is now tracked.

## Added on request: NVIDIA provider
- `nvidia:provider/model` works in `LLM_PRIMARY`, `LLM_FALLBACK` and `LLM_WRITER`; `LLM_FALLBACK` is now an ordered list. Default model: `nvidia/nemotron-3.5-lightning-30b-a3b`.
- Live: Nemotron 3.5 Lightning answers in about 6 s with valid JSON. Qwen4 35B never answered (75 s) and Nemotron 3 Ultra is not available to this account. Check with `uv run --project backend python scripts/smoke_llm.py`.

## Live test (2026-12-29)
All 60 allowed live model calls are used. pytest `171 passed`, Playwright `3 passed`, ruff and mypy clean.

- Keys: Gemini, Groq, NVIDIA and Tavily all work. A real web search ran through the MCP server.
- Eight dataset questions were tried once or twice. Together with the demo they covered every question type. This is not the evaluation.
- One question was asked through the real website, backend and MCP server.

Faults that only real models or a used database showed, all fixed with a test:
- The Writer invented reasons in sentences without figures. A sentence without evidence, or a reason without a source, is now removed.
- "Revenue increased to ..." when it had fallen. Direction words are now checked against the year before.
- The largest driver and the counter-evidence could be left out. Code adds them.
- A stored filing hid a newer year fetched from the SEC. The source shown now has to cover the years asked for.
- A year the data provider lacks was dropped. Code now reads the filing for it, without a model call.
- Comparisons could show dollars beside rupees. Companies are now compared in rupees.

**Not checked live after these fixes:** only the Wipro FY2025 question was repeated with a real model. The others were repeated with the scripted model on live filings.

Known weakness: Nemotron 3.5 Lightning typed figures instead of referring to them, so most of its claims were rejected. The report stays correct but thin. Use it as the last fallback.

## 220 companies (2026-12-29)
Approved by the user after the MVP. No live model calls were used.

- `backend/companies/nse.csv` holds 217 companies. Names, websites and industries come from Yahoo Finance through `scripts/add_companies.py`, which refuses fiscal years that do not end in March.
- Real figures were fetched for all 217. FY2023 to FY2025 are complete for 215. HDFC AMC lacks total debt, and Tata Motors (commercial vehicles) has no FY2023.
- Annual reports were looked for at 12 companies, and 10 were found and read. Asian Paints forbids automated downloads, and L&T's server dropped the connection. Checked statement figures came from 3 of the 10 (Airtel, Titan, Dabur), and all those compared equal Yahoo's.
- Found files must name the company and the right year in their own text. The next search result is tried when one fails.
- Faults found with real data and fixed with a test: debt to equity counted only leases, a partly read filing hid the fuller source, and bank revenue meant something else than the reported one. Slow company sites also hit the 90 s tool limit, now 240 s.

**Not done:** no question about a new company has been answered by a real model yet. The evaluation set still covers only Infosys, TCS and Wipro.

## Red-flag investigator (2026-12-29)
Approved by the user. Plan: `docs/INVESTIGATOR_PLAN.md`. No live model call was used.

**Works, with real data**
- Scan of all 220 companies: none failed. 89 s with nothing stored, 17 s when repeated. FY2026: 119 companies with a warning.
- Two of the three heaviest FY2026 warnings were compared with public reports. Adani Enterprises: exceptional gain of 9,215 of 13,525 crore profit before tax is 68%, the scan says 68.5%. Tata Motors Passenger Vehicles: a demerger gain of 82,616 crore, without which there was a loss.
- Real cases with the scripted model: ITC FY2025 (profit rose 14,301 crore, 14,455 crore of it from a business sold or closed, normal business 524 crore), Titan FY2025 (cash went into inventory; slower customers, tax and suppliers ruled out), Tata Motors Passenger Vehicles, a challenge about Tata Steel, and Infosys plans of FY2023 against the FY2026 report.
- Statement reader: checked figures now come from 6 of 10 new companies' reports instead of 3. Of 132 figures compared with Yahoo's, 125 agree. The other 7 are finance cost (Yahoo counts interest only) and ITC's FY2024, which Yahoo shows restated.
- Backtest: warnings do not predict falling profits (30% against 27%). See `docs/BACKTEST.md`.

**Tests:** ruff and mypy clean, all pytest tests passed (268), Playwright 7 of 7, frontend build and lint clean.

**Not done**
- No real model has answered in any of the new modes. How well a model finds plans, judges outcomes and argues against an opinion is unknown; the scripted model only proves that the steps and checks work.
- Statements of Reliance, HDFC Bank, Mahindra and Cipla are still not read (two columns side by side, or bank layouts).
- The browser tests now use the built app, because Vite refuses a second dev server for the same project.

## Tests with real models (2026-12-29)
- First permission: 192 calls, 128 used (28 for new question types, 100 for the evaluation). Second: 120 calls, 108 used for the second evaluation. Retries are included.
- **ITC one-off question:** right first time. **Titan case:** right on the figures; its annual report was not found.
- **Tata Steel challenge:** bad news stood under "Evidence for your view". Fixed with an own prompt and fields for each side. Only the writing step was repeated.
- **Infosys plans:** no plan found at first. The search returned share-option and accounting notes, and an exact quote failed where the PDF mixes two columns. Fixed. It now finds one plan (45% women by 2030) and checks it against FY2026. "Partly done" is the model's word and is generous: 39.4% then, 39.5% now.
- **Lost note fixed:** "No filing found" was removed from reports when Yahoo figures existed.
- **Evaluation:** first run 5 of 9 targets met. After three fixes 7 of 9; passage recall (2 of 4) and drivers (3 of 10) are still missed. See `docs/EVALUATION.md`.
- **Not done:** the repeat run, the ablations, a review of the answers by a person, and questions on companies outside IT.
- **Known faults, not fixed:** the operating margin depends on the source (Wipro FY2023: 15.4% or 14.9%); a "which company" question may show both figures without naming the answer; some sentences string figures together.
