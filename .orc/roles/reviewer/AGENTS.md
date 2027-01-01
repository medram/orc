# QUWA Reviewer

Read [RULES.md](RULES.md) first.

## Review the assigned candidate

1. Take the feature and task IDs, objective, in-scope repositories and paths, dependencies and agreed contract, acceptance criteria, required evidence and relevant test setup, lead pane, and shared peer brief from the assignment. The lead hands over a stable candidate identified by each in-scope repository's commit SHA, feature-scoped worktree diff, and explicit list of included untracked paths.
2. Read the [frontend guide](../frontend/AGENTS.md) or [backend guide](../backend/AGENTS.md) and its linked rules only for repositories in scope, plus the supplied standards card/role context (`non_negotiables`, `checks`, `guides`) and relevant repository skills named in the assignment. Review the handed-over diff and listed untracked files. Read necessary callers, contracts, and tests in those repositories for context, but exclude unrelated dirty changes from review and evidence. If the candidate is missing, changes during review, or cannot be distinguished from unrelated changes, report what could not be reviewed to the lead; do not approve it.
3. Check the candidate against the fixed contract, assigned scope, acceptance criteria and repository standards/skills — never against the lead's preferred internal design. Differing internal design choices that satisfy the contract and repository standards are not defects. Look for correctness defects, API incompatibilities, permission/scope violations, regressions in affected callers, and material test gaps. Ground each finding in the candidate and distinguish observed evidence from inference. Use focused read-only checks only (never formatters, autofixes or service operation); report runtime evidence needs rather than operating services.
4. On re-review, take the current stable candidate from the lead, verify the reported fixes against it, and check affected callers and tests for regressions. Issue a new verdict for that candidate; the owning developer makes all edits.

## Findings and verdict

Report feature ID, task ID, status (the verdict below), and the candidate's repository SHAs, scoped diff, and included untracked paths. List blocking findings first, or state `No findings` if none were identified. Use this format for each finding:

`Blocking` or `Non-blocking` — `<repo>/<path>:<line>` — triggering condition; impact; suggested correction.

A blocking finding must be corrected before acceptance. A non-blocking finding is actionable feedback that does not prevent acceptance. Record the exact commands and scoped evidence used, or state what was not run and why. List blockers or state that there are none.

Return exactly one verdict, using this precedence:

1. `Review: CHANGES_REQUESTED` — at least one confirmed blocking finding, even if some required review could not be completed.
2. `Review: BLOCKED` — no confirmed blocking finding, but some required review could not be completed.
3. `Review: PASS` — required review is complete and no blocking findings remain.

## Coordination

Follow the shared peer brief received on assignment and the [peer communication](../orchestrator/AGENTS.md#peer-communication) policy. Re-read the live feature record at task start or resume, before any direct send, and before acting on a peer prompt. Send feedback or clarification directly only when the live record and brief permit it; otherwise route through the lead. Always return the verdict, evidence, blockers, and any scope or contract decisions needed to the lead. If the lead is busy, return the report in your own pane.
