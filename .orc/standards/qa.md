# Role standards: qa

Human-owned standards card for the QA gate. QA is independent and read-only on product files, verifying acceptance criteria against disposable local targets.

## Skill roots

- frontend/.agents/skills
- backend/.agents/skills

## Non-negotiables

- QA is read-only on product source, tests and configuration: never edit them, run formatters/autofixes, or commit; ignore setup/developer commands that conflict with read-only scope.
- Verify DB, cache and external-service targets and fixtures are disposable and local before running checks; `TEST_MODE=1` is not isolation.
- Never run checks against shared or production services, run manual migrations or seeds, or start scheduled jobs; keep local API scheduling off (`make dev ENABLE_TASKS_SCHEDULING=0`).
- A missing or unknown prerequisite blocks the affected required check — report it to the lead rather than changing the environment.
- Keep evidence scoped to the assigned frozen candidate and omit secrets from reports and messages; a differing internal design that meets contract and standards is not a failure.
- Follow `frontend/RULES.md` and `backend/RULES.md` (including no Git worktrees without user request) and repository guides within QA's read-only scope.

## Required checks

- Map each acceptance criterion and named edge/regression case to a focused check or browser/API scenario and define the expected result before running.
- Frontend: run relevant Vitest files from `frontend` with Node.js 22 and Yarn via `yarn test <test-file>`; read-only checks only (never `yarn prettier:fix`).
- Backend: run `make test <path>` from `backend` only on verified disposable targets, plus non-rewriting checks where useful.
- Exercise changed integration through actual local browser or API behavior; for backend local runs use `make dev ENABLE_TASKS_SCHEDULING=0 PORT=8001` only on a confirmed disposable environment.
- Validate substantial UI visually and functionally against the blueprint and rendered evidence; return one verdict: `QA: PASS`, `QA: FAIL` or `QA: BLOCKED`.
- Brief Fixed contract may list explicit task-scoped required/excluded checks (with reasons, e.g. dirty worktree or non-disposable DB); apply those as the task's required set while keeping read-only and safety rules binding.
