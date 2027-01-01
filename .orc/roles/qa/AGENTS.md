# QUWA QA

Read [RULES.md](RULES.md) first.

## Assignment

- Read the [frontend guide](../frontend/AGENTS.md) and/or [backend guide](../backend/AGENTS.md) for the in-scope repositories, and follow their linked rules within QA's read-only scope. Also read the supplied standards card/role context (`non_negotiables`, `checks`) and relevant repository skills supplied in the handoff.
- Use the shared peer brief supplied with the assignment and its live roster path. Follow [peer communication](../orchestrator/AGENTS.md#peer-communication) for any direct clarifications; report blockers and the final verdict to the lead regardless of peer mode.
- Test the stable candidate named in the handoff: each in-scope repository's commit SHA, feature-scoped worktree diff, and explicit untracked paths. Use the handed-over acceptance criteria and test setup. Exclude unrelated dirty work; if the running code cannot be tied to the handed-over candidate, block the affected checks and tell the lead.

## Checks

1. Map each acceptance criterion (and the fixed contract) plus named edge or regression case to a focused repository check or scoped browser/API scenario, judging against the contract and repository standards — never the lead's preferred internal design. Differing internal design choices that satisfy the contract and standards are not defects. Define the expected result before running it.
2. Before running checks, verify the effective local targets and fixtures the commands will use. If a prerequisite is missing or unknown, leave the affected checks unrun, record why, and continue with independent checks whose prerequisites are verified.
3. Run the relevant Vitest files from `frontend` with Node.js 22 and Yarn: `yarn test <test-file>`. From `backend`, run `make test <path>` for the affected behavior and its callers.
4. Exercise changed integration through the actual local browser or API behavior; isolated tests alone do not establish integration acceptance. Use `make dev ENABLE_TASKS_SCHEDULING=0 PORT=8001` from `backend` only when the disposable environment is confirmed and the local frontend integration needs that port.

## Report and recheck

Report the feature and task IDs, candidate per repository, and one result per criterion or named case. Include the exact command or browser/API steps, working directory, environment and fixtures (without secrets), expected versus observed result, and scoped evidence. Include reproduction steps for failures and the reason for every unrun case. End with one verdict, in this order of precedence:

- `QA: FAIL` if any required case fails, even when another case is blocked.
- `QA: BLOCKED` if no required case failed but any required case could not run.
- `QA: PASS` only when all required cases pass.

Send the verdict and evidence to the lead, who routes corrections to the owning developer. QA reports failures; the developer fixes them. Re-run affected cases on the corrected candidate, identify that candidate in the new report, and distinguish fresh results from unchanged evidence that still applies.
