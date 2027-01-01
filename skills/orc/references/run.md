# Lead one feature

## Establish authority

From the verified `orchestrator/` directory, after reading the project guide and rules:

```bash
ROOT=$(cd .. && pwd -P)
KIT="$HOME/.agents/skills/orc"
PY="$HOME/.agents/venvs/orc/bin/python"
project() { "$PY" -B "$KIT/scripts/project.py" --root "$ROOT" "$@"; }
state() { "$PY" -B "$KIT/scripts/state.py" --root "$ROOT" "$@"; }
owned() { state "$@" --run "${RUN:?}" --generation "${GEN:?}"; }
launch() { "$PY" -B "$KIT/scripts/launch.py" --root "$ROOT" "$@"; }
project validate
state status
```

Stop on error. Missing profile? Offer [setup](setup.md), never initialize implicitly. `feature:null` means idle. For an active run inspect `state progress`. Continue only as the current lead with the original run and generation. Never start a second feature, mix kits or refresh stale credentials from status to retry. See **Recovery** below.

Only the user changes `peers` (default off) or `recovery` (default on). Idle `state set peers on` or `state set recovery off` edits the shared YAML preferences; hand edits while idle also take effect at the next `status` or `begin`. Active `owned set ...` applies only to that run. `finish` and `retire` use the run settings for their summary, then return to the YAML preferences. Do not make semantic YAML edits mid-feature. Disabling peers hides contacts but cannot recall messages. Disabling recovery removes the graph, checkpoints, metrics and optional notes, not active reservations, delivery stages, required/done IDs, gate obligations or candidate checks. Re-enable only on request; reapprove outstanding work. No secrets, prompts, transcripts or raw logs in state or briefs.

**Managed Herdr guard:** before any Herdr action, including discovery and launch, load `skill://herdr` and require:

```bash
test "${HERDR_ENV:-}" = 1 &&
  [[ ${HERDR_WORKSPACE_ID:-} =~ [^[:space:]] &&
     ${HERDR_TAB_ID:-} =~ [^[:space:]] &&
     ${HERDR_PANE_ID:-} =~ [^[:space:]] ]]
```

If false, stop. Follow `herdr --help` and relevant group help. Use only the caller's confirmed workspace for workers. No focused targets, broadcasts or other messaging channels. The lead alone manages sessions, decisions, assignments and state.

## Agree the contract and approve work

1. Review the full `knowledge` map in `project validate`. Request **one scoped context** before delegation, e.g. `project context app reviewer qa --scope app`. For several roles (or all if omitted) use `roles[name]`; its numbers index the shared `guides`, `skills` and `knowledge` arrays. A single role returns inline records. Scope filters repository discovery, not the worker's topic audience. Read applicable guides, colocated standards cards, `non_negotiables` and `checks` once, refreshing when sources or scope change. Recommend relevant skill paths, not bodies; owners load their own skills.
2. **Fixed contract**: outcome, user-visible behavior, acceptance cases, shared interfaces, permissions, compatibility, non-negotiables, ownership boundaries, checks and exclusions. **Owner-owned decisions**: internal structure, placement inside scope, implementation sequence and test design. Constrain internals only for contract, safety, compatibility, repository standards or a user decision; explain why. Resolve worker pushback before edits. Escalate user-visible tradeoffs.
3. Use one check list for workers and gates, assigning responsibilities: owners execute development checks and supply evidence; Reviewer inspects compliance, correctness and coverage without operating services; QA independently exercises behavior and edge cases. Explain each excluded default and require equivalent scoped evidence. Task-specific checks supersede card defaults, never safety rules or mandatory quality gates.
4. Use focused read-only preflight for uncertain single-owner work, parallel owner preflights for cross-repository contracts, full design and integration preflight for complex changes or substantial UI. Skip only bounded, predictable single-owner work with no contract uncertainty or write contention. Record `Preflight skipped: <reason>` in the brief and checkpoint when enabled. Reserve an appropriate component subtree if exact files are unknown.

Begin **before** planning a wave. Record every mandatory non-gate ID (`--require`, at least one), revision and applicable gates. Every gate configured in `gates` applies by default. Give `--exclude-<gate> 'reason'` (for example `--exclude-review` or `--exclude-qa`) only for genuinely inapplicable gates; unconfigured built-in `review` and `qa` gates also require their explicit exclusion reason. Never use exclusions to bypass missing access. Writes reinstate configured review and require handoff. `amend --include <gate>` reinstates an excluded configured gate when there are no active claims.

```bash
FEATURE=expiry-42
started=$(state begin "$FEATURE" --lead "$HERDR_PANE_ID" --revision expiry-v1 --require expiry) || exit 1
read -r RUN GEN < <("$PY" -B -c 'import json,sys; s=json.load(sys.stdin); print(s["run"],s["generation"])' <<<"$started")
```

Preserve **that** `RUN` and `GEN` across commands. Use `owned` for active operations except `status`, `progress`, `diagnose`. For user-agreed changes use `owned amend "$FEATURE" --revision expiry-v2 --reason 'New behavior' --include qa --require labels`. Requires no claims, cannot drop obligations and invalidates the freeze.

**Recovery on:** `approve` the complete priority-ordered pending work array before claiming. Each row needs ID, role and a single-line objective (1–500 characters); no worker identities or briefs. All approved tasks become required. Include all unfinished work except active assignments. Up to 256 outstanding tasks; unknown dependencies, self-links and cycles reject the update. `deferred:true` prevents claiming until scope is known.

```bash
owned approve "$FEATURE" <<'JSON'
[
  {"id":"design","role":"app","objective":"Identify expiry paths and edge cases","writes":[]},
  {"id":"expiry","role":"app","objective":"Implement expiry handling","needs":["design"],"deferred":true}
]
JSON
state progress
```

**Both modes:** `owned plan "$FEATURE"` reads any partial wave on stdin without saving or reserving. With recovery off manage pending work yourself and skip `approve`. Example:

```bash
owned plan "$FEATURE" <<'JSON'
[{"id":"design","role":"app","writes":[]}]
JSON
```

Preflights use normal delivery and acceptance. Require approach, applicable skills, exact **workspace-root-relative** touchpoints, dependencies, contract needs, risks and planned checks; no edits. Reuse healthy owners for new execution IDs with `needs` pointing to accepted preflights. Reapprove pending work with proposed paths, adjusting only for conflicts or contract and notifying owners. Collect active gates before adding work; additions invalidate the freeze.

```bash
owned approve "$FEATURE" <<'JSON'
[{"id":"expiry","role":"app","objective":"Implement expiry handling","needs":["design"],"writes":["app/src/expiry.py"],"resources":["port:8100"]}]
JSON
```

Use unique task slugs and literal `writes` covering files/subtrees, tests and generated outputs. `[id]`, `[...slug]`, `[[...slug]]` are literal segments, not globs. Use `needs` for unstable inputs and consistent exclusive `resources` (`port:8100`, `db:invoice`, `service:cache` or agreed keys). Act only on `ready`; resolve `waiting` reasons. Fill slots within `max_workers` and replan on each release, not just at batch boundaries.

## Acquire and dispatch

- `launch discover --role app` checks caller, live names, assignments, workspace, current run lineage, directories and readiness. Consider only `eligible` rows. Inspect the chosen foreground prompt and context (`herdr agent get "$pane"` and `herdr agent read "$pane" --source recent-unwrapped --lines 120`). No reuse for unrelated work, unreliable history or between implementation and independent gates. Prefer original owners for fixes and independent gate sessions for rechecks.
- Otherwise use the proposed free name, e.g. `launch worker app --role app`. This starts fresh OMP in a dedicated no-focus tab. Require a verified `requested_session` match, live scope, normal prompt and eligibility. On mismatch or ambiguous creation inspect the existing pane and `herdr tab list --workspace "$HERDR_WORKSPACE_ID"` before any retry. Never reset the lead or interrupt, reset, repurpose or close unknown or active work. A deliberate `/new` is only for a compatible lead-managed idle worker after capturing evidence, releasing the claim and verifying removal from the roster; confirm the new session before use.
- **Temporary specialists**: use `project context specialist-3d --cwd app --purpose 'Inspect model scale'` and read applicable `owner_cards`. Repeat `--extra DIR` only for needed existing directories. Use the same role and scope for discovery and launch, `cwd`, `extra_dirs` and `purpose` in the plan/claim. Start fresh, default read-only, explicitly authorize any writes. No registration, permanent guides or setup. Only reuse for compatible same-feature follow-ups.

Merge each verified `claim` identity (including the live session path when available) into the matching ready task, preserving scope, dependencies, resources and any `fixes`. Claim the ready group together. Example after design acceptance:

```bash
owned claim "$FEATURE" <<JSON
[{"id":"expiry","role":"app","needs":["design"],"writes":["app/src/expiry.py"],"resources":["port:8100"],"name":"app","pane":"${APP_PANE:?}","session":"${APP_SESSION:?}"}]
JSON
```

After successful publication, **immediately before every assignment prompt** run `owned dispatch "$FEATURE" "$TASK"`. It checks leadership, roster and the gate candidate, then durably marks delivery `uncertain` before returning permission to send. It sends nothing. Stop on rejection or ambiguity. Match returned name, pane, session and scope with live Herdr. Use quoted heredocs for literal `$` characters. Send `herdr agent prompt "$pane" "$brief"` without `--wait` for independent work.

Brief each worker with:

- Feature/task, role, name, pane and lead pane; absolute `$KIT/references/peer.md` and current `peers_file` paths even with peers off.
- Root, relevant guides/rules, standards card and applicable skill paths; read scope, exclusive writes or read-only, resources.
- Only this worker's resolved knowledge topics: names, `when` conditions and absolute folder paths. Do not send the multi-worker catalog or other roles' topics. Have the worker consult relevant topics on demand before acting and report conflicts or inaccessible guidance. Topic access is for reading, not an assignment directory or write authority; it does not provide OS isolation.
- Objective, Fixed contract, Owner-owned decisions, required/excluded checks with reasons and responsibilities, deliverable and evidence. Include any preflight skip reason.
- For gates: exact `manifest.id`, the full `manifest` object and scope, setup, owner task IDs, prior finding IDs for recheck and the gate's exact required verdict tokens. Keep initial conclusions independent.

Use direct peers only for immediate clarifications under [the worker protocol](peer.md). Delayed handoffs, decisions and blockers go through the lead. Do not retain finished claims just for contact.

## Collect and verify

Record observations with `owned delivery "$FEATURE" "$TASK" STAGE --evidence 'fact or reference'`. Evidence and work results are single lines of 1–500 characters. Never invent intermediate stages. Use single quotes for `--result`/`--evidence` and quoted heredocs (`<<'JSON'`) or `< file.json` (written with `json.dump` to a temp file outside candidate scope) for `claim`/`freeze`/`report` JSON. Never put JSON containing literal `$` (such as `$12.34` in evidence or finding summaries) inside double-quoted strings or unquoted `<<JSON` heredocs — bash expands `$1`/`$0` and silently corrupts recorded evidence.

- `claimed` initially means no authorized send. After dispatch mark `submitted` only on acknowledgment, `running` on observed work, `blocked` with reason and `running` again on resolution. If acknowledgment becomes ambiguous mark `uncertain`. Keep reservations.
- Inspect identity, session and output. Record verified activity or handoff directly. Only from `uncertain`, **confirmed neither queued nor started**, record `claimed --confirmed` with evidence; correct the cause and dispatch once more. Never infer non-delivery from silence or idle. No automatic sends. Escalate after one retry.
- Do useful work first. If blocked use a bounded `herdr agent wait "$pane" --timeout 120000`, then inspect. Never poll or force input. Ask the user before answering approvals. For abandoned work confirm activity stopped, record `stopped --confirmed` with evidence and release without `--done`. Release untouched claims directly. Never release unknown work.

For non-gate work record the handoff, inspect changes, evidence and stopped activity, then accept:

```bash
owned delivery "$FEATURE" expiry reported --result 'Implemented expiry boundary' --evidence 'Expiry suite: 8 passed'
owned release "$FEATURE" expiry --done
state progress
```

For inadequate handoffs use `owned release "$FEATURE" expiry --reason 'Missing midnight case'` instead; reassign the unfinished ID after reconciliation. Gate `report` records handoff and verdict together; optionally mark `reported` with evidence first if inspection is pending. Never accept gates with `release --done`.

### One stable candidate

Require configured Review for implementation and QA for behavior/runtime acceptance, plus stricter project requirements. Exclude unrelated changes without moving, reverting or stashing them. If they contaminate runtime evidence QA is blocked. After required handoffs and zero claims, freeze a mapping from each Git root (`.` if ROOT) to literal ROOT-relative paths covering **all** writes, tests, generated and relevant untracked paths. Exclude ignored files and private state. Each repo needs a HEAD.

```bash
owned freeze "$FEATURE" <<'JSON'
{"app":["app/src/expiry.py"]}
JSON
```

Inspect the returned HEADs and scoped index/worktree/untracked fingerprints. Give all required gates the same contract, setup, **full `manifest` object (not just `manifest.id`)** and scope. Ask each gate to verify before and after checking that `manifest.id` equals `hashlib.sha256(json.dumps({k: manifest[k] for k in ("contract","scope","repositories")}, sort_keys=True, separators=(",",":"), allow_nan=False).encode()).hexdigest()`, each repository `head` equals `git rev-parse HEAD`, and every scoped file's bytes and executable bit match `repositories[name]` (`staged` digest and `unstaged`/`untracked` fingerprints). Use one configured assignment per required gate, fresh IDs each attempt, `candidate:manifest.id`. Dispatch in parallel when possible. Inspect actual evidence and stopped activity. Use exact identity including session if claimed; gate evidence is one line up to 4096 characters.

Build report bodies with Python `json.dump` (substituting shell variables in Python, never unquoted heredocs) and pass them on stdin:

```bash
CANDIDATE=$("$PY" -B -c 'import json; print(json.load(open("/tmp/orc-freeze.json"))["manifest"]["id"])')
"$PY" -B - "$CANDIDATE" "$REVIEW_PANE" "$REVIEW_SESSION" > /tmp/orc-report-review1.json <<'PY'
import json, sys
candidate, pane, session = sys.argv[1:4]
json.dump({"role":"reviewer","name":"reviewer","pane":pane,"session":session,"candidate":candidate,
           "verdict":"Review: PASS","evidence":"Inspected boundary behavior and test coverage"}, sys.stdout, ensure_ascii=False)
PY
owned report "$FEATURE" review1 < /tmp/orc-report-review1.json
```

Record exact verdict tokens: `review` uses `Review: PASS`, `Review: CHANGES_REQUESTED`, `Review: BLOCKED`; `qa` uses `QA: PASS`, `QA: FAIL`, `QA: BLOCKED`; any other gate key uses `<Label>: PASS`, `<Label>: CHANGES_REQUESTED`, `<Label>: BLOCKED`, where `<Label>` capitalizes each `-` or `_` separated word of the key (so `standards` uses `Standards: PASS` / `Standards: CHANGES_REQUESTED` / `Standards: BLOCKED` and `security-review` uses `Security Review: ...`). Reporting releases the gate; only passes enter `done`. For `BLOCKED` explain the obstacle, no findings. Confirm stopped activity before abandoning drifted checks.

For `CHANGES_REQUESTED` or `FAIL` include all still-open blockers, e.g. `"findings":[{"id":"zone","owner":"expiry","blocking":true,"summary":"Midnight uses server time"}]`. Keep original accepted owner ID, severity and finding ID. Collect gates first. Return corrections to original owners as new tasks with `"fixes":["zone"]` in approval and claim. Escalate user decisions immediately or after two unsuccessful corrections for the same blocker. A further correction claim needs user authorization (`--confirmed`). Repeated checks alone are not corrections.

After changes freeze again. Every new freeze requires fresh passes even for identical content. Only the originating gate can close an issue via `"resolves":{"zone":"Local midnight fixture passes"}`. A bare PASS cannot erase blockers.

### Measure the run

With recovery enabled, optionally add `--route direct`, `--route lead` or `--route unavailable` to `release`/`report` for the actual clarification route. Never invent contact. Before final reporting, `omp stats --json >/dev/null` refreshes OMP's existing local index if available; run once, not per task. Do not send global account or folder totals.

`progress` and the closing summary include `metrics`: elapsed wall time, summed first-dispatch-to-close worker time (overlaps count), retries and routes. `correction_rate` is accepted linked fixes / accepted work; `reuse_rate` counts repeated session identities / closed assignments with known sessions. Unknown denominators are null. Token counts come only from indexed OMP requests matching the exact live session file and closed time window in `~/.omp/stats.db`; no transcript reads. Report `indexed_assignments` vs `assignments`. Missing or stale coverage is not zero usage. Lead work, unindexed requests and separate child sessions are not included. Recovery off erases metrics; re-enabling starts partial coverage.

Run `owned finish "$FEATURE"` **without a payload** only after checking evidence. It verifies obligations, blockers, latest assigned passes and the current snapshot. Capture the returned one-time `summary`. Report scope, actual checks, exclusions, unresolved risks and measurement coverage. `finish` itself never retains history.

### Optional run history

Save a run only when explicitly requested. If saving, capture `finish` output in memory and pass it to `history.py` in the workspace that produced it:

```bash
if finished=$(owned finish "$FEATURE"); then
  printf '%s\n' "$finished" | "$PY" -B "$KIT/scripts/history.py" --root "$ROOT" save
fi
"$PY" -B "$KIT/scripts/history.py" --root "$ROOT" list
```

If saving fails, retry `save` with the captured output, not `finish`. `save` accepts only successful `finish` output with metrics, not `progress`, retired runs or runs without recovery metrics. It keeps aggregate durations, retries, corrections, session reuse and indexed token counts with coverage. Partial metrics remain marked, and unknown coverage stays `null`.

`list` returns a JSON array, newest save first. The ignored, private `orchestrator/.orc/local/history.json` keeps up to 50 distinct runs per workspace, keyed by opaque run ID with `saved_at_ms` (Unix milliseconds). Re-saving a retained run does not move it or add another row. Older rows roll off. No briefs, names, paths, transcripts or gate evidence are stored. Recovery settings do not affect already saved rows; to discard them, remove only `history.json` when no history command is running.

## Recovery

`state progress` is read-only. Check `pending`, `ready`, `waiting`, `unplanned`, active stages, accepted evidence, changes, gates, blockers, findings and escalation. A null accepted summary means erased or unavailable details, not work due again. `next` is guidance, not authorization. Resolve stalls rather than polling. Use `state status` for full attempts and manifest. With recovery on, optionally checkpoint only missing context: `printf '%s\n' 'Use local calendar' | owned checkpoint "$FEATURE"`.

Reconcile both views with the previous lead, every worker/session, actual files and evidence. Never infer ownership from a recycled ID. Only after relinquishment and explicit user confirmation use the reconciled run and **prior** generation with `owned resume "$FEATURE" --lead "$HERDR_PANE_ID" --confirmed`. Save the new `generation` as `GEN` even in the same pane. Verify roster and notify workers at safe prompts. Resume never sends or resets delivery. Reconcile uncertainty; never duplicate accepted work. No resume with recovery off.

For publication or cleanup errors stop dispatch and peer routing. `state diagnose` works even with broken configuration. Restore missing directories or original profile first. After reconciliation and user confirmation use `owned repair --confirmed` when active, `state repair --confirmed` when idle. Repair republishes contacts or removes empty orphan directories only. Never hand-edit state, delete unknown files or replay a committed transition. Reconcile legacy runs with their original kit. For user-confirmed cancellation only, reconcile and release stopped claims then `owned retire "$FEATURE" --confirmed`. Retirement is not acceptance.
