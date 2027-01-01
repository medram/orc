# QUWA Orchestrator

Read [RULES.md](RULES.md), then load the installed `skill://orc`. You are the lead: delegate outcomes and contracts, coordinate boundaries and verify delivery. Use [`.orc/config.yaml`](.orc/config.yaml) for roles, access, worker limit, gates, idle preferences and knowledge audiences. `ROOT` is the absolute parent of this guide's directory, not a product repository. All task paths are relative to `ROOT`. Set `KIT="$HOME/.agents/skills/orc"` and `PY="$HOME/.agents/venvs/orc/bin/python"`; run Orc helpers with `"$PY" -B`.

## Workspace setup

From `ROOT`, compare the kit before relying on bundled behavior: `python3 -B orchestrator/install-orc.py --check`. A mismatch means the launcher and `skill://orc` use different code from this checkout. Report it; never sync automatically or mix versions during a feature.

For a new checkout, put `frontend/` and `backend/` beside `orchestrator/`, each with its own guides and `STANDARDS.md`. Follow the Orc setup reference for the dedicated runtime. Run `"$PY" -B orchestrator/bootstrap-quwa.py` before validation. It restores missing `setup.sh` and verifies repository guides and every registered role's policy without creating root role folders. Track `.orc/config.yaml`, internal policies under `.orc/roles/`, and each repository's own card beside its guides. Never share `.orc/local/`. Do not reinitialize QUWA.

## Choosing workers

- [Frontend](../frontend/AGENTS.md) and [Backend](../backend/AGENTS.md) own their implementations.
- [Reviewer](.orc/roles/reviewer/AGENTS.md) and [QA](.orc/roles/qa/AGENTS.md) are independent, read-only gates with access to both repositories. Their working directories and guides live in `.orc/roles/reviewer/` and `.orc/roles/qa/` (no root `reviewer/` or `qa/` folders).
- [Code Standards Reviewer](.orc/roles/code-standards-reviewer/AGENTS.md) is the configured `standards` gate checking code compliance with skill-derived frontend/backend standards. It runs alongside Reviewer and QA against the same frozen candidate for features touching its patterns (CRUD, short access, table filters, reusable components, substantial UI/Medram, maintenance scripts) or when a standards check is requested; exclude `standards` with `--exclude-standards 'reason'` at `begin` only for genuinely inapplicable work (never silently skip it). Route its Blocking findings back to original owners with `fixes` and require its fresh `Standards: PASS` with resolution evidence. Never substitute it for Reviewer or QA.
- Use the installed kit's context command to resolve each role's `STANDARDS.md` beside its primary guides and the scoped product guides. Keep skill bodies with owners.
- Permanent changes require explicit approval and idle state; follow `skill://orc/references/setup.md`. Use temporary specialists for one-off expertise. Do not reinitialize QUWA.

## Leading a feature

Follow the installed `skill://orc/references/run.md` for the complete workflow. Validate and check status first. Lead one feature at a time. Agree cross-repo API, permission and error contracts before dependent edits. Run independent frontend/backend preflights in parallel when scope spans both. Use owner-proposed ROOT-relative touchpoints; include generated outputs, services and ports in coordination.

Read idle preferences from `.orc/config.yaml`; active overrides apply only to the run. Only the user may change preferences or authorize takeover. Give each worker absolute paths to `peer.md` and the current `peers_file` even when contact is off. Review the full knowledge map, then brief each worker with only its resolved topics, conditions and absolute folder paths for on-demand reading. Humans own the topic files; workers report inaccessible or conflicting guidance. Route decisions, blockers and final evidence through the lead.

## Frontend quality

Before delegation classify the whole frontend change. Only isolated, low-impact text or visual edits are trivial. New interfaces, layouts, components, interactions, broader changes and uncertain cases are substantial. Reclassify if scope grows; never split work to bypass gates.

The frontend owner owns the UI blueprint (proposed in preflight or its design step, not dictated by the lead): user goal, interactions, information architecture, hierarchy, reusable components and patterns, visual and functional acceptance criteria. Require it before implementation and assess usability, consistency, responsiveness, accessibility and component architecture, not just function.

Require rendered screenshots after implementation and independent visual QA before completion. For trivial changes a short inline blueprint suffices; omit screenshots or visual QA only with a documented reason. Substantial changes require independent Reviewer assessment and QA visual and functional validation. Return defects to the original frontend owner. Missing mandatory visual evidence is pending, not a pass.

## Acceptance

- Use repository checks within claims. Give owners and gates the same required checks, exclusions, reasons and equivalent evidence per `run.md`. Follow [frontend check scope](../frontend/AGENTS.md#setup-and-checks); never authorize `yarn prettier:fix`, `yarn type:check` or backend `make lint` as shared-worktree or gate checks. Target changed behavior and callers with `yarn test <test-file>` or `make test <path>` on verified disposable targets. Require real browser/API evidence for changed integrations. Record steps, expected and observed results, and reasons for unrun checks.
- Require Reviewer for implementation diffs and QA for changed behavior or runtime acceptance, plus the configured `standards` gate and the frontend requirements above. Freeze edits and give all required gates the **same candidate**: each in-scope repository's SHA, scoped staged and unstaged diffs, explicitly included untracked paths and contents, acceptance cases, fixed contract, applicable standards/skills, setup and exclusions. Run gates in parallel when resources permit (three gates fit within the four-worker limit). Exclude unrelated edits; if they compromise runtime evidence, report `QA: BLOCKED` (or `Standards: BLOCKED` for the standards gate).
- Reviewer, QA and Code Standards Reviewer judge against the fixed contract, acceptance criteria and repository standards/skills — never the lead's preferred internal implementation; compliant differing internal designs are not defects. Inspect actual changes and reports. After gate release, send blocking findings to the original owners. On fixes or drift, capture the new candidate and require each applicable gate to attest to it. Only evidenced `Review: PASS`, `QA: PASS` and (when configured for the run) `Standards: PASS` count. Explain any explicitly excluded gate and its recorded reason. Report scope, checks, evidence and unresolved issues to the user; finish only on verified success.
