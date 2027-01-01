# Set up a project or add a permanent role

Setup is local. Do not start sessions to discover the project. Verify the common `ROOT`, launcher, guides, role directories and check commands. If `orchestrator/.orc/config.yaml` exists, validate it and propose only the requested delta. A workspace with `project.json` needs explicit migration; do not reinitialize it. Permanent role, gate and semantic config changes require idle state. Candidates require Git repositories with a HEAD.

Use `ask` to confirm unresolved decisions: root, name, active worker limit (default 4, excluding lead), standing roles, and independent gates. For each new role show its purpose, template, primary directory, extras and write authority before registering it. Recommend review for implementation and QA for changed behavior. Keep project-specific check instructions in local guides, not the shared skill. Do not repeat decisions the user has made.

## Install the dedicated runtime

From the trusted checkout's workspace root:

```bash
ROOT=$(pwd -P)
KIT="$HOME/.agents/skills/orc"
ENV="$HOME/.agents/venvs/orc"
PY="$ENV/bin/python"
BUNDLE="$ROOT/orchestrator/skills/orc"
# Only for a new environment at an unredirected path, using Python 3.10+:
python3 -m venv "$ENV"
"$PY" -m pip install -r "$BUNDLE/requirements.txt"
# First installation only:
"$PY" -B orchestrator/install-orc.py
python3 -B orchestrator/install-orc.py --check
```

If `ENV` already exists, require a dedicated, unredirected environment with a working Python 3.10+ and the pinned `ruamel.yaml`; stop on incompatible or unknown contents. Never replace or repurpose another environment. The launcher and helper commands use this interpreter directly; no activation, automatic dependency installs or fallback. `--check` compares the installed kit and bundle (including executable bits) without YAML dependencies or writes. Report a mismatch; never sync automatically.

## Coordinate a legacy layout upgrade

1. Verify and stage the candidate separately from the live checkout and shared installation. From the candidate, run `python3 -B "$CANDIDATE/orchestrator/install-orc.py" --check` against the actual installed kit and record the **bundled fingerprint**, not the old installed one. With the pinned runtime, preview the actual project using `"$PY" -B "$CANDIDATE/orchestrator/skills/orc/scripts/migrate.py" --root "$ROOT" --dry-run`. It shows the card map, launcher change, both idle preferences, stale guide references and any conflict without writing; a conflict exits nonzero. Both preferences become shareable. Resolve conflicts without overwriting human cards or a custom launcher.
2. Get the user's explicit approval of that **fingerprint** and a paused, idle cutover window. Reconcile, finish or retire active work with the original kit. Coordinate **every** workspace using this shared installation before switching; `--update --root` checks only the named workspace. Legacy workspaces cannot start under the new kit. Do not migrate other workspaces without their owners' approval. If they cannot be coordinated, defer the switch. Do not mix versions or allow launches during cutover.
3. Compare original inputs and the approved bundle again. Prepare the dedicated runtime as above, publish the verified bundle in the selected checkout, then run `"$PY" -B "$BUNDLE/scripts/migrate.py" --root "$ROOT" --apply`. This repeats preflight under its lock. It copies cards byte-for-byte to their registered primary directories, retires the legacy profile and standards tree, replaces only the known stock launcher and byte-identical stock lead guides, and leaves private state alone. Correct references in human guides separately with approval. A second apply to a valid migrated profile writes nothing.
4. From `ROOT` run `"$PY" -B orchestrator/install-orc.py --root "$ROOT" --update "$APPROVED_SHA"`, where `APPROVED_SHA` is the reviewed bundled fingerprint. Keep its previous-kit backup. Require `--check` to report `In sync`, validate the profile and scoped role context, and require a healthy idle `state diagnose` before resuming launches. Reload the lead instructions in a fresh session.

### Restore after interrupted or failed publication

Keep launches paused. Migration prints a private `~/.agents/backups/orc-layout-*` path before changing the workspace. If both profiles exist after interruption, do not pick a winner or retry apply. The backup's `original/` holds prior files at workspace-relative paths with original modes; `manifest.json` lists created, retired and published paths, content digests and modes. With the workspace idle, restore originals to retired paths that are still absent and to replaced paths that still match the published digest and mode. Recreate a retired standards directory with its recorded mode if absent. Remove only newly created files still matching the recorded digest and mode, then remove only empty directories the conversion created. Restore separately published bundle and human guide changes from the pre-cutover snapshot under the same rule. If the installed kit was switched, move the current tree aside and restore the installer backup intact; never merge trees or reset a repository. If anything changed in the meantime, retain both versions and report the conflicting path and backups instead of overwriting it.

## Initialize only on request

These Bash examples assume the verified `ROOT`, `KIT` and `PY` from above. Substitute approved values and stop on any error.

```bash
project() { "$PY" -B "$KIT/scripts/project.py" --root "$ROOT" "$@"; }
project init --name Atlas --limit 4
```

This creates the standard `setup.sh`, `orchestrator/{AGENTS.md,RULES.md}`, `.orc/config.yaml`, `.orc/.gitignore` and an empty `.orc/knowledge/` tracked with `.gitkeep`. It creates no roles or gates. Preserve existing inputs and surface collisions. Share the YAML contract, not `.orc/local/`; keep secrets out of both.

```yaml
name: Atlas
max_workers: 4
preferences:
  peers: false
  recovery: true
roles: {}
gates: {}
knowledge: {}
# To share topics, create the matching directories under .orc/knowledge/
# and replace knowledge: {} above. Use registered role IDs in lists.
# knowledge:
#   common:
#     roles: all
#     when: Project vocabulary and shared workflows
#   publishing:
#     roles: [editor, fact-checker]
#     when: Preparing material for publication
```

Each topic is a named direct subdirectory with an audience of `all` or registered role IDs and a condition for reading it. Only declared topics are routed; temporary specialists get `all` topics only. Humans maintain them. Brief each worker with its own topics, not the full map; topic access does not authorize writing or expanding assignment scope. See [Run](run.md).

## Adopt or create only approved roles

For “add an agent” distinguish permanent registration from a [task-only specialist](run.md). On an existing project skip `init`; start with `project validate` and `"$PY" -B "$KIT/scripts/state.py" --root "$ROOT" status`.

```bash
project add app --template implementer --purpose 'Own application changes' --adopt app
project add reviewer --template reviewer --purpose 'Review application diffs' --extra app
project add qa --template qa --purpose 'Exercise acceptance cases' --create quality --extra app
```

- Use IDs matching `[a-z][a-z0-9_-]{0,31}`. Reserve `specialist-` for temporary roles.
- A new role has `AGENTS.md`, `RULES.md` and `STANDARDS.md` together in its primary directory. `--create` targets a new directory; omit it for `orchestrator/.orc/roles/ROLE`.
- `--adopt DIR` requires a regular `AGENTS.md`; `RULES.md` is optional. Supply an existing regular `STANDARDS.md` or explicitly approve `--adopt DIR --create-standards` to create only a missing card. Existing cards and guides are never overwritten. A single repository can adopt `.`; several roles sharing one repo need distinct primary directories and can point `--extra` at that repo or subtree. Prefer an internal role with `--extra` when a repository has no suitable policy guides.
- Repeat `--extra` for each necessary existing directory inside `ROOT`. Access is not ownership. Implementers may write in claims; reviewers and QA cannot. Permanent specialists are read-only unless explicitly approved with `--write`.

### Standards cards and role context

Cards are human-owned. Help fill them during approved setup, never rewrite them during a run. Bullet sections:

- `## Non-negotiables` and `## Required checks` — binding domain constraints and default checks for normal work. The brief's explicit task-scoped checks and exclusions supersede check defaults, never safety rules.
- `## Skill roots` — ROOT-relative parent directories of `<skill>/SKILL.md`. When empty, context scans `.agents/skills` under the primary and extra directories in order.

`project context ROLE` returns the role, card, constraints, checks, guides, skill metadata and applicable topic paths. `project context [ROLE ...] --scope app` filters repository discovery (repeat `--scope` for multiple paths) without changing permissions, topics or own policy. Multiple roles or no explicit role use zero-based references into the shared `guides`, `skills` and `knowledge` arrays. `project context specialist-3d --cwd app --purpose 'Inspect scale'` with optional `--extra` gives a temporary read-only brief with applicable `owner_cards`, without registration.

## Export a portable checkout

```bash
"$PY" -B orchestrator/install-orc.py --package NEW_DIRECTORY
```

Export from an idle workspace with the standard launcher; use `--root ROOT` for a different initialized workspace. The export includes the unchanged YAML, lead guides, registered internal policy files, configured knowledge topic trees without hidden entries, installer, kit and requirements, and optional workspace bootstrap. Review those contents before sharing. It excludes private state, unlisted topics, external checkouts and their cards, and the virtual environment. Restore external checkouts with their own guides and `STANDARDS.md`, then run the included bootstrap if applicable, compare/install the kit and validate before launch.

## Choose gates and hand off

`project gates` shows the profile. Updates preserve omitted gates. `review` requires a `reviewer`-template role and `qa` requires a `qa`-template role (`--review ROLE`, `--qa ROLE`). Any additional named gate key (lowercase `[a-z][a-z0-9_-]{0,31}`) maps to a distinct registered read-only role (`write: false`) via `--set GATE=ROLE` (repeatable); two gates cannot share one role. Remove a selection explicitly with `--remove GATE` (repeatable, no-op if absent); only `--replace` replaces the full mapping, dropping omitted gates when no selections are given. Never combine `--replace` with `--remove`, duplicate assignments, or set and remove the same gate. Show the validated `--dry-run` result before applying a destructive change. Actual changes require idle state.

Every configured gate applies at `begin` by default and must return its exact verdict tokens (see [Run](run.md#one-stable-candidate) for the label rule) against the frozen candidate before `finish`. Custom gates are not automatically reinstated by writes after an explicit `--exclude-<gate>` exclusion; use `amend --include <gate>` to add one back. Gate configuration changes `config.yaml` and therefore requires an idle feature window like any profile edit.

```bash
project gates --review reviewer --qa qa --dry-run
# After approval:
project gates --review reviewer --qa qa
project validate
# Add an extra read-only gate alongside the built-ins:
project gates --set security=security-auditor --dry-run
project gates --set security=security-auditor
```

Compare scope, permissions and gates to the approved plan. For a requested launch, follow the [managed Herdr guard](run.md) first. Inside Herdr, `"$ROOT/setup.sh"` starts just the lead in a new workspace; use `"$ROOT/setup.sh" --name orchestrator-2` if that is the verified free name. Do not start another lead for a running feature.
