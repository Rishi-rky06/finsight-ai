# Evaluation results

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
