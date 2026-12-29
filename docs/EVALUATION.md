# Evaluation

**Status: the 20 questions were run twice on 2026-12-29, before and after three fixes. The repeat and the four ablations have not been run.** Results: [SUMMARY.md](../evaluation/results/SUMMARY.md), one file per question.

## Second run, after the fixes

7 of 9 targets met, against 5 in the first run. It made 108 model attempts, retries included, and paused twice at q15 because the model did not answer.

| Fix | Result |
| --- | --- |
| Rupee filing is read for a single company too | q03, q05 and q08 now have the expected figures |
| No unrelated figure in a "nothing found" sentence, and such a claim is not called an interpretation | q20 now counts as handled. The label change affects the score directly |
| Cash conversion keeps a third decimal | Partly solved: q15 shows 0.962x and 0.96x, but still does not name TCS as the answer |

Still missed: drivers 3 of 10 and passage recall 2 of 4, for the same reasons as below. In q10 no claim survived the checks, so its driver score fell from 1 to 0, although the report text names receivables.

Found by reading the answers, not by the scores:

- Wipro's operating margin for FY2023 was 15.4% in the first run and 14.9% in the second. With SEC data the company's own operating profit is used, which matches the 15.4% it states. With the annual report the app works it out as profit before tax + finance cost - other income, which gives another figure.
- Some sentences read badly, for example in q01 and q14, where figures are put one after another.

The files are in `evaluation/results/before_fixes/` and `evaluation/results/baseline/`. The scoring functions and expected answers are the same for both.

## What the misses of the first run were

| Metric | Result | Cause |
| --- | --- | --- |
| Figures | 44 of 50 | q03, q05 and q08 answered in US dollars from SEC data. Rupees were expected |
| Drivers | 3 of 10 | Only claims are scored. In q01 and q09 the report text names every expected line, but the claims do not. q08 used SEC data, which has no line for other liabilities |
| Passage recall | 2 of 4 | One key sentence each in q01 and q11 was not among the passages found |
| Replanning | 14 of 16 | q08 and q11 stopped after the first filing |
| Traps | 3 of 4 | q20 said that the question is unresolved, but also stated a claim and put Wipro's revenue in the sentence, where it does not belong |

Not caught by any metric: q15 shows the same rounded 0.96x for both companies, and lists the actual answer (TCS) under "unresolved".

The scoring was not changed after the results were seen. The run paused once, at q14, because Gemini answered HTTP 503 three times, and was continued with the same command. It made 100 model attempts, retries included.

## Reasoning score

`evaluation/reasoning.py` rescores saved answers without a model. The nine metrics in `score.py` are unchanged. Results: [REASONING.md](../evaluation/results/REASONING.md).

```bash
PYTHONPATH=backend uv run --project backend python -m evaluation.reasoning
```

| Check | Passes when |
| --- | --- |
| Causes | An expected cause is used as a reason, not only listed as moving the other way |
| Direction | The text or its figure says that the cause moved the way the filing shows |
| No wrong cause | Nothing is blamed that moved cash the other way, in the filing or in the answer's own figure |
| Largest | The largest cause is named (or one within 10% of it), and no cause less than half its size comes first |

The score is the mean of the four. An answer in which no cause is recognised fails all four and is marked "read this answer". The truth is in `evaluation/causes.yaml`: 38 pairs of figures from the four cash flow statements, each compared by a program with the page named. A person has not checked them.

Limits:

- It covers q01, q08, q09 and q10 only, so 8 of the 40 saved answers. q11 and q12 also ask why, but about margin and profit.
- It finds causes with word patterns. An unusual wording can be missed, which lowers the score.
- The rules were written after the answers had been read. The unit tests use made-up answers, right and wrong.
- The prompt already lists the cash flow lines by size and the explanations tested by code. A good score shows that the model used them well, not that it found them alone.
- q08 loses a point because it repeats the company's statement that higher profit was a main reason. Profit rose by 502 crore, cash flow by 10,484.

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
