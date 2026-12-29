# Evaluation results

| Metric | Target | baseline (20) |
| --- | --- | --- |
| Financial figure accuracy | 95% | 44 of 50, missed |
| Citation accuracy | 98% | 7 of 7, met |
| Claims supported (code and Critic) | 95% | 41 of 41, met |
| Correct document selected | 85% | 6 of 6, met |
| Passage recall in the top 6 | 80% | 2 of 4, missed |
| Replanned when expected, and only then | 80% | 14 of 16, met |
| Expected cash flow drivers named | 80% | 3 of 10, missed |
| Trap questions handled correctly | 100% | 3 of 4, missed |
| Valid JSON on first try | 95% | 80 of 80, met |
| LLM calls per question | - | 4.0 |
| Tokens per question | - | 8,493.4 |
| Seconds per question | - | 31.5 |
| Runs that failed | - | 0 |

Models: gemini:gemini-3.5-flash-lite. Prompts: 2026-12-29.6. Commits: 84c91d4. Dates: 2026-12-29 to 2026-12-29.
Eight-question runs show a direction, not proof. Interpretation quality also needs a human sample of 30.
