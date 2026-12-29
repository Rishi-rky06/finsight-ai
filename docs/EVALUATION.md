# Evaluation

**Status: the 20-question baseline was run on 2026-12-29. The repeat and the four ablations have not been run.** Results: [SUMMARY.md](../evaluation/results/SUMMARY.md), one file per question in `evaluation/results/baseline/`.

## What the misses were

| Metric | Result | Cause |
| --- | --- | --- |
| Figures | 44 of 50 | q03, q05 and q08 answered in US dollars from SEC data. Rupees were expected |
| Drivers | 3 of 10 | Only claims are scored. In q01 and q09 the report text names every expected line, but the claims do not. q08 used SEC data, which has no line for other liabilities |
| Passage recall | 2 of 4 | One key sentence each in q01 and q11 was not among the passages found |
| Replanning | 14 of 16 | q08 and q11 stopped after the first filing |
| Traps | 3 of 4 | q20 said that the question is unresolved, but also stated a claim and put Wipro's revenue in the sentence, where it does not belong |

Not caught by any metric: q15 shows the same rounded 0.96x for both companies, and lists the actual answer (TCS) under "unresolved".

The scoring was not changed after the results were seen. The run paused once, at q14, because Gemini answered HTTP 503 three times, and was continued with the same command. It made 100 model attempts, retries included.

## Before you run it

The expected figures were read from the filings by a program and have `needs_human_review: true`. Please compare them with the filings yourself first. This checks only that each figure is printed on the page named, and makes no model calls:

```bash
PYTHONPATH=backend uv run --project backend python -m evaluation.run --check-dataset
```

## Run it

From the project root, with MongoDB running and keys in `.env`:

```bash
PYTHONPATH=backend uv run --project backend python -m evaluation.run --all
```

In PowerShell, use `$env:PYTHONPATH="backend"; uv run --project backend python -m evaluation.run --all`.

This makes up to 480 model calls. The free Gemini limit is about 500 a day, so expect two days. When the quota ends the run stops cleanly; the same command continues where it stopped. Only the primary model is used, so that all runs compare designs and not models.

Try a small part first: `--items q01 q02` instead of `--all`.

| Run | Questions | Switch |
| --- | --- | --- |
| Baseline | 20 | none |
| Baseline again, to see how much results vary | 8 | part of `--all` |
| No replanning | 8 | `--max-cycles 0` |
| No Critic | 8 | `--no-critic` |
| No documents | 8 | `--no-documents` |
| Single agent: fixed tools, one model call, report built by code | 8 | `--single-agent` |

Results are saved in `evaluation/results/`, one file per question, with the model, prompt version, git commit and date. The table in the README is rebuilt after every run, or with `--table`. To measure a new version, move the old results away first, because finished questions are skipped.

## What is measured

Each metric is one function in `evaluation/score.py`.

| Metric | Target | How |
| --- | --- | --- |
| Financial figure accuracy | 95% | Expected figure is cited with the right value, year, currency and basis |
| Citation accuracy | 98% | Cited passage is on the cited page |
| Claims supported | 95% | Claims that passed the code checks and the Critic |
| Correct document selected | 85% | Investigations only |
| Passage recall in the top 6 | 80% | Key sentences were found on the right page |
| Replanned when expected, and only then | 80% | Trap questions are not counted |
| Expected cash flow drivers named | 80% | The right lines are cited in accepted claims |
| Trap questions handled correctly | 100% | False premise corrected, or question left unresolved |
| Valid JSON on first try | 95% | Answers that needed no repair call |

Runs that fail count as zero.

## What it does not show

- “Claims supported” is judged partly by the same model that wrote them. Read about 30 interpretations yourself.
- The false-premise check looks for words such as “rose” beside the right figures. Read those answers too.
- Eight questions show a direction, not proof.
