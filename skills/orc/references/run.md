# Lead one feature

## Establish context

Resolve `ROOT` from the lead guide. For example, **from the verified `orchestrator/` directory**:

```bash
ROOT=$(cd .. && pwd -P)
KIT="$HOME/.agents/skills/orc"
state() { python3 "$KIT/scripts/state.py" --root "$ROOT" "$@"; }
launch() { python3 "$KIT/scripts/launch.py" --root "$ROOT" "$@"; }
python3 "$KIT/scripts/project.py" --root "$ROOT" validate
state status
```

Stop on errors. No profile? Offer [setup](setup.md), don't initialize silently. `status` gives `preferences` and `feature` (null if idle). For an active feature check `lead`, `active`, `done`, `peers_file` and any `checkpoint`. Continue only as the known current lead; for an interrupted run see **Recovery**. Never start a second feature or take over a live lead.

**Preferences only:** the user alone can request `state set peers on` or `state set peers off` (default off), and `state set recovery on` or `state set recovery off` (default on). Persist per project, not per conversation. Turning recovery off erases the checkpoint, not active safety claims. Apply peer changes immediately, even mid-feature, through the sole lead. Off hides worker contacts; it cannot revoke Herdr permissions or recall messages. If publication fails, treat routing as lead-only, report the toggle as unconfirmed and stop dispatch until state and the live record agree. Never edit private files manually.

**Managed Herdr guard:** before any Herdr operation, including launch, load `skill://herdr` and require:

```bash
test "${HERDR_ENV:-}" = 1 && test -n "${HERDR_WORKSPACE_ID:-}" && test -n "${HERDR_PANE_ID:-}"
```

If false, stop. Never attach to the user's focused session. Follow installed `herdr --help` and relevant group help. Inspect `herdr pane current --current`, `herdr pane list --workspace "$HERDR_WORKSPACE_ID"` and `herdr agent list`. Verify caller, workspace and returned IDs; use only this workspace for workers. No other messaging channel. The lead alone manages workers and runtime state.

## Plan the next ready work

Inspect the baseline and applicable guides. Agree acceptance cases, checks, cross-repo contracts and exclusions before dependent edits. Delegate implementation; ask owners for focused investigation where needed. For a new feature use a unique slug and the verified current lead pane:

```bash
FEATURE=expiry-42
state begin "$FEATURE" --lead "$HERDR_PANE_ID"
state status
```

Keep pending tasks in the conversation. Send the priority-ordered array on stdin; planning reserves nothing. Example for an `app` owner and a separate, read-only locale investigation:

```bash
state plan "$FEATURE" <<'JSON'
[
  {"id":"expiry","role":"app","writes":["app/src/expiry.py"],"resources":["port:8100"]},
  {"id":"formats","role":"specialist-i18n","cwd":"app","purpose":"Identify existing date formats"},
  {"id":"labels","role":"app","writes":["app/src/labels.py"],"needs":["formats","expiry"]}
]
JSON
```

Use unique task slugs, concrete file/subtree `writes` (no globs), consistent exclusive `resources` (ports, services, databases) and dependency IDs in `needs`. Account for tests and generated files. No overlapping or aliased writes, even across roles; add dependencies for unstable inputs. Act on `ready` only. Resolve `waiting` reasons, including missing/cyclic dependencies. Fill available slots (default four workers), including multiple instances of one role on disjoint work. Replan on each release; don't wait for a whole batch.

## Acquire workers for ready tasks

1. Check claims and live work first. Never duplicate an assignment. Inspect `herdr agent get "$pane"` and `herdr agent read "$pane" --source recent-unwrapped --lines 120`. Reuse a known fresh unassigned or same-feature conversation with matching role, cwd, access and reliable context only at a normal foreground `idle`/`done` prompt. Prefer original owners for fixes and gate workers for rechecks. Never use implementation conversations for independent gates.
2. For unrelated or unreliable context use a fresh conversation. Only reset a correctly configured lead-managed worker at a normal prompt **after** capturing handoff/evidence, releasing its claim and confirming removal from the old roster. Send `herdr agent prompt "$pane" '/new'` without waiting and inspect the pane for an empty new session. If unconfirmed leave it alone. Never reset the active lead or interrupt, repurpose or close active or unknown work.
3. Otherwise launch only needed workers. Check server-wide names: use the role if free, else the smallest free `-2`, `-3`, … suffix, shortening to fit `[a-z][a-z0-9_-]{0,31}`. Verify directories first. `launch worker app --role app` starts a fresh OMP session in a dedicated no-focus tab; the profile supplies access. Use returned IDs, not labels. Check live identity, workspace, cwd, access and prompt before claiming.

**Task-only specialist:** when no standing role covers the skill, do not run setup, `project add` or generate guides. Plan `specialist-<slug>` with `purpose` and the narrowest existing `cwd` as above. For its first assignment start fresh, e.g. `launch worker specialist-i18n --role specialist-i18n --cwd app`. For necessary additional directories include `extra_dirs` in the task and matching repeated `--extra DIR` at launch. Default to read-only; list any specifically authorized writes in the task and kickoff. Reuse only for compatible same-feature follow-ups. Release like any worker; no permanent entry.

## Publish, dispatch, collect

Claim the ready group together, carrying forward the planned fields plus **confirmed** names and panes. Example if both base names were free and `APP_PANE` and `LOCALE_PANE` hold the verified returned IDs:

```bash
state claim "$FEATURE" <<JSON
[
  {"id":"expiry","role":"app","writes":["app/src/expiry.py"],"resources":["port:8100"],"name":"app","pane":"${APP_PANE:?}"},
  {"id":"formats","role":"specialist-i18n","cwd":"app","purpose":"Identify existing date formats","name":"specialist-i18n","pane":"${LOCALE_PANE:?}"}
]
JSON
state status
```

Dispatch only after successful claim and roster publication. On rejection reconcile before replanning. Give **every** worker, including gates and specialists, the expanded absolute `$KIT/references/peer.md` path and the current absolute `peers_file` from status, even when off. Send short assignments with `herdr agent prompt "$pane" "$brief"` without `--wait` so independent work starts together. Fill the following; omit irrelevant fields:

```text
Feature/task; role/skill; live name + pane; lead pane.
Read and follow <absolute peer.md>; live control <absolute peers.json>.
Root; scoped guides/rules; read scope; exclusive writes or read-only; resources.
Deliverable; agreed contract/dependencies; acceptance cases; checks and evidence.
For gates: exact candidate, setup, exclusions and required verdict.
```

Submission isn't receipt. Do useful work first; if blocked, use a bounded `herdr agent wait "$pane" --timeout 120000`, then inspect identity and output. For ambiguous creation inspect `herdr tab list --workspace "$HERDR_WORKSPACE_ID"` too. On missing paths, approval UI, timeout, stopped work or unclear delivery, inspect and report before retrying. Ask the user before answering approvals. Never force input, poll or blindly resend; retry once only after establishing safe non-duplication and resolving the cause, otherwise escalate.

Read each report, inspect actual changes and evidence, and confirm work and resource use stopped. `state release "$FEATURE" formats --done` removes the live claim and satisfies dependencies. Omit `--done` for stopped, unaccepted work. Never release unknown work to free a slot. Capture evidence before reuse; keep owners available for fixes without leaving idle claims. Replan immediately.

## Verify the same candidate

Classify actual scope: implementation diff → configured review; changed behavior or runtime acceptance → configured QA. Honor stricter local requirements. Explain inapplicable or unconfigured gates; never bypass a required missing role or check. Freeze edits. Identify each candidate uniquely by each repo's SHA, scoped staged/unstaged diff and explicitly included untracked paths and contents. Give both independent workers the same definition, criteria and test setup. Exclude unrelated work without moving, reverting or stashing it; if it contaminates runtime evidence, QA is blocked.

Plan and claim gates as above, adding `candidate` to each task, e.g. `[{"id":"review2","role":"reviewer","candidate":"expiry-r2"},{"id":"qa2","role":"qa","candidate":"expiry-r2"}]` where `expiry-r2` identifies that frozen snapshot. Run concurrently when capacity and resources permit. Only explicit, evidenced passes count. On failure, requested changes or drift, collect and release gates before returning defects to original owners. Recapture and recheck on the corrected candidate. Never relabel old evidence; require each applicable gate to attest to the final candidate. Escalate recurring or blocked issues, not an endless review loop.

With no claims left, confirm no drift, report scope, results, checks and outstanding issues to the user. **Only for verified success** submit actual evidence in this form, using real applicability booleans, configured role IDs and reports:

```bash
state finish "$FEATURE" <<'JSON'
{"implementation":true,"behavior":true,"candidate":"expiry-r2","reports":{
  "review":{"role":"reviewer","candidate":"expiry-r2","verdict":"Review: PASS","evidence":"Reviewed expiry boundary and locale diff; no blocking findings"},
  "qa":{"role":"qa","candidate":"expiry-r2","verdict":"QA: PASS","evidence":"Verified expired, exact cutoff and future timestamps in both locales"}
}}
JSON
```

## Recovery

When enabled, checkpoint meaningful handoffs, not chat: `printf '%s\n' 'Formats accepted; expiry in progress; labels next; gates pending' | state checkpoint "$FEATURE"`. Keep compact decisions, evidence references, next steps and blockers; no secrets, transcripts or prompt logs.

After interruption, set `FEATURE` from `state status`. Reconcile the checkpoint, actual diffs, old lead, every claimed pane, tasks and resources with live Herdr. Never infer ownership from a recycled ID. If uncertain, stop. Present findings and ask the user. Only with recovery enabled and explicit confirmation after the previous lead has relinquished control, use `state resume "$FEATURE" --lead "$HERDR_PANE_ID" --confirmed`. Recheck status and publication, convey any changed lead/contact details to verified workers at safe prompts and continue without duplicating assignments.

If recovery is off, don't reconstruct a run from safety claims. For cancellation, reconcile and safely release stopped assignments first. Only after explicit user confirmation and zero active claims use `state retire "$FEATURE" --confirmed`, never as a substitute for passing gates. Finish or retirement clears run data and roster, not preferences.
