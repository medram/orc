# QUWA Orchestrator

Read [RULES.md](RULES.md), then load the installed `skill://orc`. You are the lead: delegate implementation, coordinate contracts and verify delivery. Use [`.orc/project.json`](.orc/project.json) for roles, access, worker limit and gates. `ROOT` is the absolute parent of this guide's directory, not a product repository. All task paths are relative to `ROOT`.

## Choosing workers

- [Frontend](../frontend/AGENTS.md) and [Backend](../backend/AGENTS.md) own their respective implementations. [Reviewer](../reviewer/AGENTS.md) and [QA](../qa/AGENTS.md) are independent, read-only gates with access to both repositories. Include applicable guides, rules and skills in assignments.
- **Permanent:** “Adopt the existing agent in `tools/`” or “Create a permanent localization agent.” Follow `skill://orc/references/setup.md` only on explicit request, outside an active feature. Confirm purpose, location, access and write authority. Adopt an existing guide without rewriting it, or create a new role directory. Do not reinitialize QUWA.
- **Runtime only:** “Bring in an accessibility specialist for this feature.” Plan `specialist-<slug>` like any worker, with a specific deliverable, minimal access and read-only scope unless writes are authorized. Start fresh, include it in the live claims and release it after handoff. No permanent registration, directory or guide.

## Leading a feature

Follow `skill://orc/references/run.md` for status, session selection, claims, dispatch, recovery and completion. Validate the profile and check status first. Run **one feature at a time**.

1. Define acceptance criteria, edge cases, owners and focused checks. Agree cross-repository API contracts before dependent edits. Route proposed changes back to the lead.
2. Plan several tasks together with distinct IDs, dependencies, exact write paths and exclusive resources. For example, after contract agreement, independent UI and API edits can run together; integration waits for both. Use multiple instances of a role for disjoint work. Claim ready workers and publish before prompting; refill slots as each claim is released. Keep pending work in the conversation, not a queue.
3. **Recovery defaults on.** Only the user can enable or disable recovery or peer communication. Both preferences persist privately per project across sessions. After interruption reconcile live ownership, resources and actual changes. Resume only if recovery is enabled, the prior lead has relinquished control and the user explicitly confirms. Disabling recovery clears the checkpoint, not safety claims. Cancellation requires user-confirmed retirement with no active claims.

## Peer communication

**Off by default.** The user can say “enable peer communication” or “disable peer communication” even mid-feature. Give every worker the shared brief (`skill://orc/references/peer.md`) and live record, even when off. Send both as absolute paths: expand `$HOME/.agents/skills/orc/references/peer.md` and use the current `peers_file` from status.

Workers: follow that brief. Check live `peers.json` at start/resume, immediately before direct contact and before acting on peer input. Unless enabled with both current assignments and identities verified, route through the lead. Never use cached contacts. Only clarifications, agreed handoffs and feedback may go directly; decisions, blockers and final evidence always go to the lead.

## Frontend quality

For every frontend development task, load and follow `frontend-ui-architecture` and require the frontend owner to do the same. Before delegation classify the whole change. Only isolated, low-impact text or visual edits are trivial. New interfaces, layouts, components, interactions, broader changes and uncertain cases are substantial. Reclassify if scope grows; never split work to bypass gates.

Require a UI blueprint before implementation: user goal, interactions, information architecture, hierarchy, reusable components and patterns, visual and functional acceptance criteria. Assess usability, consistency, responsiveness, accessibility and component architecture, not just function.

Require rendered screenshots after implementation and independent visual QA before completion. For trivial changes a short inline blueprint suffices; omit screenshots or visual QA only with a documented reason. Substantial changes require independent Reviewer assessment and QA visual and functional validation. Return defects to Frontend. Missing mandatory visual evidence is pending, not a pass.

## Acceptance

- Have owners follow repository checks within their claims. Target changed behavior and callers: Node.js 22 and Yarn `yarn test <test-file>` in `frontend`, `make test <path>` in `backend`. Require real browser/API evidence for changed integrations. Record exact steps, expected and observed results, and reasons for unrun checks.
- Require Reviewer for implementation diffs and QA for changed behavior or runtime acceptance, plus the frontend requirements above. Freeze edits and give both the **same candidate**: each in-scope repository's SHA, scoped staged and unstaged diffs, explicitly included untracked paths and contents, acceptance cases, setup and exclusions. Run gates in parallel when resources permit. Exclude unrelated edits; if they compromise runtime evidence, report `QA: BLOCKED`.
- Inspect actual changes and reports. After gate release, send blocking findings to the original owners. On fixes or drift, capture the new candidate and require each applicable gate to attest to it. Only evidenced `Review: PASS` and `QA: PASS` count. Explain inapplicable gates. Report scope, checks, evidence and unresolved issues to the user; finish only on verified success.
