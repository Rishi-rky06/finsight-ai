# Reasoning score

Written by `python -m evaluation.reasoning`. Plain code, no model. It covers the questions that ask why operating cash flow changed. "Model's own words" leaves out the sentences that code adds to a report.

| Check | before_fixes, whole report | before_fixes, model's own words | baseline, whole report | baseline, model's own words |
| --- | --- | --- | --- | --- |
| Expected causes named | 8 of 10 | 6 of 10 | 10 of 10 | 7 of 10 |
| Expected causes moving the right way | 8 of 10 | 6 of 10 | 10 of 10 | 7 of 10 |
| Nothing wrongly blamed | 3 of 4 | 3 of 4 | 4 of 4 | 4 of 4 |
| Largest cause named, and not after a small one | 2 of 4 | 1 of 4 | 3 of 4 | 2 of 4 |
| **Reasoning score** (mean of the four) | **69%** | **56%** | **94%** | **75%** |

## Each answer

| Run | Question | Text | Causes | Direction | No wrong cause | Largest | Misses |
| --- | --- | --- | --- | --- | --- | --- | --- |
| before_fixes | q01 | whole report | 4 of 4 | 4 of 4 | 1 of 1 | 1 of 1 | - |
| before_fixes | q01 | model's own words | 2 of 4 | 2 of 4 | 1 of 1 | 0 of 1 | not named: other liabilities and provisions, loans and other assets; largest cause not named: other liabilities and provisions |
| before_fixes | q08 | whole report | 1 of 2 | 1 of 2 | 0 of 1 | 0 of 1 | not named: other liabilities and provisions; moved the other way: loans and other assets; a small cause comes first: profit for the year |
| before_fixes | q08 | model's own words | 1 of 2 | 1 of 2 | 0 of 1 | 0 of 1 | not named: other liabilities and provisions; moved the other way: loans and other assets; a small cause comes first: profit for the year |
| before_fixes | q09 | whole report | 2 of 2 | 2 of 2 | 1 of 1 | 1 of 1 | - |
| before_fixes | q09 | model's own words | 2 of 2 | 2 of 2 | 1 of 1 | 1 of 1 | - |
| before_fixes | q10 | whole report | 1 of 2 | 1 of 2 | 1 of 1 | 0 of 1 | not named: unbilled revenue; largest cause not named: unbilled revenue |
| before_fixes | q10 | model's own words | 1 of 2 | 1 of 2 | 1 of 1 | 0 of 1 | not named: unbilled revenue; largest cause not named: unbilled revenue |
| baseline | q01 | whole report | 4 of 4 | 4 of 4 | 1 of 1 | 1 of 1 | - |
| baseline | q01 | model's own words | 2 of 4 | 2 of 4 | 1 of 1 | 0 of 1 | not named: other liabilities and provisions, loans and other assets; largest cause not named: other liabilities and provisions |
| baseline | q08 | whole report | 2 of 2 | 2 of 2 | 1 of 1 | 0 of 1 | a small cause comes first: profit for the year |
| baseline | q08 | model's own words | 1 of 2 | 1 of 2 | 1 of 1 | 0 of 1 | not named: other liabilities and provisions; a small cause comes first: profit for the year |
| baseline | q09 | whole report | 2 of 2 | 2 of 2 | 1 of 1 | 1 of 1 | - |
| baseline | q09 | model's own words | 2 of 2 | 2 of 2 | 1 of 1 | 1 of 1 | - |
| baseline | q10 | whole report | 2 of 2 | 2 of 2 | 1 of 1 | 1 of 1 | - |
| baseline | q10 | model's own words | 2 of 2 | 2 of 2 | 1 of 1 | 1 of 1 | - |
