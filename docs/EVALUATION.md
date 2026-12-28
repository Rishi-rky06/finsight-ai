# Evaluation

**Status: ready to run, not run.** No results exist yet, because there were no model keys when it was built.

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
