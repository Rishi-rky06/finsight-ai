# Plan: from answering questions to finding them

Approved by the user on 2026-12-29. It extends the MVP in [ARCHITECTURE.md](ARCHITECTURE.md); the rules in `CLAUDE.md` still hold.

## Why
A web search answers "What was Infosys's revenue?" faster than FinSight. It does not calculate across 220 companies, notice what is odd, test competing explanations against filings, or remember the case. FinSight should do that work.

## What the user can ask

| Kind | Example | Model calls |
| --- | --- | --- |
| Find | Which companies' profits are growing while cash flow is falling? | 0 |
| Investigate | Scan all companies and investigate the 5 most suspicious | up to 8 a case |
| Challenge | I think Tata Steel's recovery is real. Try to prove me wrong | up to 8 |
| Promises | What did Infosys plan in FY2023, and did it happen? | usually 2 |
| Watch | Watch Titan and ITC. What changed? | 0 |

Ordinary questions keep working. Code decides the kind; no model call is spent on it.

## Design

**0. Names first.** "Reliance Power" must not be read as Reliance Industries, and a company that is not covered must be named in the refusal, never dropped silently.

**1. Scanner** (`finsight/scan.py`, rules in `finsight_mcp/analysis/flags.py`, thresholds in `companies/flags.yaml`)
- Calls the existing `calculate_metrics` tool for each company and applies rules to three years. No new MCP tool.
- Each warning has points, a sentence with its figures, and a trend against the year before: new, worse, better, same or resolved.
- Companies are ranked by total points. A warning means "worth checking", never wrongdoing.

**2. Investigator** (`finsight/evidence/explanations.py`, the existing graph)
- A case is a research session started from a warning. Code writes the question and first plan, which saves a call.
- Code tests competing explanations against the figures: fits, small part, ruled out, or not enough data. The model then looks for the reason in the filing and must not contradict the test.
- Challenge mode counts signals for and against the user's view and asks for evidence against it first.

**3. Promise tracker** (`finsight/promises.py`)
- Reads forward-looking passages in an older annual report. One call lists the promises, each with an exact quote.
- Searches the later report for each promise. One call judges the outcome, again with a quote.
- Code rejects any quote that is not in the passage. Nothing found is reported as "not found in the passages read", not as a broken promise.

**4. Memory**
- Every scan is kept. A new scan lists what changed since the last one.
- Watched companies show their changes first. While any company is watched, the app scans at start-up if the last scan is over a week old.
- A finished case is not investigated again unless its warning changed. Cases are never reopened automatically, because that would spend model calls without asking.

**5. Proof** (`evaluation/backtest.py`)
- Compares companies with many warnings in a year with the rest: how often did profit fall the next year? The result is reported whatever it is.

## Limits
- At most 8 model calls a case, at most 5 cases a scan. Automated tests never call a live model.
- Figures come mostly from Yahoo Finance and cover about four years. A provider error can cause a false warning, so a case shows whether a filing confirmed it.
- No buy or sell advice, price predictions or claims of fraud. Results are yearly, so watching is not a daily alert.

## Done when
All five were met on 2026-12-29. Details are in [DEVELOPMENT_STATUS.md](../DEVELOPMENT_STATUS.md).

1. The names above are refused or resolved correctly.
2. A real scan of all companies finishes and its top warnings are checked by hand against the source.
3. Cases, challenges and promises run end to end on real filings with a scripted model, and in the browser.
4. The backtest has run on real data and its result is written down.
5. All earlier tests still pass.
