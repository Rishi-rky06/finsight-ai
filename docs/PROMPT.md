Build the FinSight AI MVP in this repository, Phases 0 to 7, in one continuous run.

Read these two files fully before writing any code:
- docs/ARCHITECTURE.md (what to build)
- docs/IMPLEMENTATION_PLAN.md (the order, tasks, tests and "done when" checks)

The architecture is approved, so don't ask me to approve it again. If the two files disagree, follow the plan and note it.

START
1. Look at the existing repository first. Reuse what fits and don't delete or overwrite my work.
2. Work on a new branch called finsight-mvp.
3. Create CLAUDE.md with the key rules and commands, and DEVELOPMENT_STATUS.md to track progress.
4. Check that .env exists and which keys are set. Never print, log or commit their values.

FOR EACH PHASE, IN ORDER
1. Do its tasks and write tests alongside the code.
2. Run ruff, mypy and pytest. Fix failures before moving on.
3. Check the phase's "done when" line by actually running it.
4. Update DEVELOPMENT_STATUS.md with what works, what doesn't and the real test output.
5. Commit, then continue to the next phase without waiting for me.

KEEP IT SIMPLE
- Build only what is marked MVP. No Redis, vector database, extra agents, extra tools or portfolio features.
- Prefer small, plain functions. Add a layer only when two things need it.

RULES
- The LLM never calculates or types figures. Python calculates, and reports use fact IDs such as [[F12]].
- At most 8 LLM calls per research session and 6,000 tokens per call.
- Automated tests must not call live LLMs. Use fakes or recorded responses, clearly named.
- No placeholder code, invented figures, invented sources or invented test results.
- Never hard-code or prompt in the demo answer. The system must find it from the filings.
- Take expected evaluation figures from the real filings, with page numbers, and mark each one "needs_human_review: true".
- Spend at most 60 live LLM calls in total during this run. Do not run the full evaluation or the ablations; make them ready to run and give me the command.

IF YOU GET BLOCKED
- Missing key, blocked website or no Docker: finish and test everything that doesn't need it, record it in DEVELOPMENT_STATUS.md, and carry on.
- If the same problem survives three real attempts, write down what you tried, choose the simplest working option and carry on.
- Stop and ask me only if you would have to delete my work, spend money or change the approved architecture.

FINAL TEST
1. Run the full test suite, and build the frontend.
2. Start MongoDB, the backend and the frontend, and check that they work together.
3. If keys are available, run this for real: "Why did Infosys's operating cash flow fall in FY2023 while revenue grew?"
   Expect: a replan, at most 8 LLM calls, consolidated cash flow falling from ₹23,885 crore to ₹22,467 crore, and working citations. It must not blame receivables, because they absorbed less cash than in FY2022.
4. Go through the acceptance criteria in section 27 of the architecture. Mark each one passed, failed or not tested, with evidence.

FINISH WITH A SHORT REPORT
- What works, and what doesn't
- Real test results
- Exact commands to run the app
- What I need to do myself
