# Disposable live check

Manual, opt-in only. Use installed `orc`, `herdr` skills, Python 3.10+, OMP and a **new named test session** opened by the operator using the installed Herdr UI. Never attach to product work. In its shell, stop unless `test "${HERDR_ENV:-}" = 1` succeeds. Follow `skill://herdr` for discovery, live identity and readiness checks before control. Never infer IDs or retry an ambiguous submission blindly.

```sh
ROOT=$(mktemp -d) && cd "$ROOT" && git init -q &&
printf '# Invoice Lab\n\nDisposable exercise.\n' > README.md &&
git add README.md &&
git -c user.name='Exercise' -c user.email='exercise@example.invalid' commit -qm 'Exercise base' &&
BASE=$(git rev-parse HEAD) && printf 'ROOT=%s\nBASE=%s\n' "$ROOT" "$BASE"
```

Keep both printed values. Start OMP in `$ROOT` and ask:

> Initialize orc here for Invoice Lab. Create frontend and backend implementers as new orc role directories from scratch via the normal `--create` path; don't pre-create their folders. Add read-only reviewer and QA with access to both, enable both gates, four workers, default preferences. Use only local Python stdlib checks. Confirm the scopes before setup. Don't start the feature.

After confirming setup, exit that OMP and run `./setup.sh` from the same managed shell. In the new lead pane send these prompts **one at a time**:

1. **Parallel work and collision.** “Use Herdr worker tabs for feature `invoice`. Keep peer contact off. Plan three separate tasks: backend writes `backend/invoice.py` with `payload(cents)` returning `{'total_cents': cents}`; frontend writes `frontend/label.py` with `label(payload)` rendering integer cents as `$12.34` for 1234; another frontend task adds missing-key handling to that same file. Also start a temporary read-only specialist in `frontend` to propose rounding edge cases. Show the first wave and why anything waits. Run only that wave, release completed claims, checkpoint and pause before the follow-up. Keep eligible sessions available.”
2. **Recovery.** Once no work is in flight, have the paused lead exit only to its shell. Verify in the same managed workspace and pane that the old lead name is gone, no new workspace was opened, the shell prompt is ready, and its cwd is `$ROOT/orchestrator`. Keep all worker panes. Using `skill://herdr`, start a fresh named OMP lead in that same pane with a fresh UUID via `--session-id`; do not run `./setup.sh` or create another workspace. Tell it: “Inspect invoice status and live panes. Tell me what remains and ask before taking over.” Confirm resumption only after reconciling the old lead, claims and files. Check completed tasks aren't repeated.
3. **Peers on.** “Enable peer contact for this project. Continue invoice. Missing totals must show `—`. In parallel have backend add `payload(None)` returning `{}`. Reuse healthy same-feature owners where possible. Have frontend confirm the omitted-key contract directly with backend if both are still active and ready; otherwise route via you. Report the actual route. Pause after both handoffs, before gates.”
4. **Peers off and gates.** “Disable peer contact. Route all further questions through you. Have frontend cover 1 cent and backend cover 0 cents in separate local tests. Verify the combined behavior for 1234, 1, 0 and None. Freeze without committing: use the printed base SHA to record `git diff <base-sha>` and every untracked file by path. Give review and QA that same candidate identity and the exact file contents. Finish only with evidence. If fixes are needed, recheck the new candidate.”

Ask for a compact evidence table: task, actual pane/name, fresh or reused and why, overlapping claims versus delayed collision, temporary specialist removed from the roster and absent from the profile, peer route before/after toggles, checks and observed outputs, `Review: PASS` and `QA: PASS` on one unchanged candidate. Mark unobserved paths untested. A blocked approval needs the operator, not an automatic answer.

Check status shows no active run or checkpoint and peers still off. If abandoning instead, reconcile workers, stop outstanding work with permission, release claims without marking unfinished work done, then explicitly confirm retirement. Exit only the exercise agents and close only the named test session through the operator UI. Once no process is using it, remove only the disposable directory identified by the recorded path.
