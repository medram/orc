# Set up a project or add a permanent role

Setup is local. Do not start sessions to discover the project. Inspect workspace boundaries, existing launcher, guides, role directories, manifests and check commands. Identify the common root. If `orchestrator/.orc/project.json` exists, validate it and propose only the requested delta. Permanent role and gate changes require idle state. Never mix kit versions in an active run: reconcile, finish or retire under the original kit before upgrading. Idle preferences are compatible. Candidates require Git repositories with an existing HEAD.

Use `ask` to confirm the proposed name, root, active worker limit (default 4, excluding lead), standing roles and independent gates. For each role show its purpose, template, adoption or new location, additional directories and write authority **before** creating it. Recommend review for implementation and QA for changed behavior. Confirm any optional project checks and when they apply; keep agreed project-specific instructions in the local lead guide, not the shared skill. Resolve conflicts with existing guides explicitly. Don't ask for facts already discovered or repeat decisions the user has made.

## Portable checkout and approved upgrades

From a trusted checkout, `python3 -B orchestrator/install-orc.py --check` compares the installed kit and bundle, including executable bits. Report any mismatch; never synchronize automatically. For a first installation only, run without flags. For an update, inspect differences and preserve any local edits; get explicit user approval of the **bundled fingerprint**. Reconcile other workspaces using this shared installation first. While the selected project is idle run `python3 -B orchestrator/install-orc.py --update BUNDLE_SHA256`, then `--check`. The update keeps the prior tree under `~/.agents/backups/` and prints its path. On rollback while idle, move the current tree aside and restore that backup intact. Never merge trees or switch kits mid-run.

`python3 -B orchestrator/install-orc.py --package NEW_DIRECTORY` exports the standard launcher, lead guides, profile, cards, registered `.orc/roles/` policies, installer, bundled kit and QUWA bootstrap if present. Use `--root ROOT` for a different initialized workspace. Inspect exported policies before sharing. No `.orc/local/`, product repos, external role directories or run history. Restore those external checkouts separately, run the included QUWA bootstrap where applicable, compare/install the kit and validate before launch. Prefer the standard `.orc/roles/ROLE` location for new coordinator-owned roles.

## Initialize only on request

These Bash examples assume the verified root is the current directory, with an existing `app/AGENTS.md`. Substitute approved values and stop on any error.

```bash
ROOT=$(pwd -P)
KIT="$HOME/.agents/skills/orc"
project() { python3 "$KIT/scripts/project.py" --root "$ROOT" "$@"; }
project init --name Atlas --limit 4
```

This prepares `setup.sh`, `orchestrator/{AGENTS.md,RULES.md}` and `orchestrator/.orc/{project.json,.gitignore}`. Preserve existing files; surface collisions instead of deleting, replacing or running an unknown launcher. Share the profile, never `.orc/local/` (private preferences and runtime state). Keep secrets out of both.

## Adopt or create only approved roles

For “add an agent” distinguish permanent registration from a [task-only specialist](run.md). On an existing project, use the same variables and `project` function above, skip `init`, and start with `project validate` and `python3 "$KIT/scripts/state.py" --root "$ROOT" status`.

```bash
project add app --template implementer --purpose 'Own application changes' --adopt app
project add reviewer --template reviewer --purpose 'Review application diffs' --extra app
project add qa --template qa --purpose 'Exercise acceptance cases' --create quality --extra app
```

- Use IDs matching `[a-z][a-z0-9_-]{0,31}`. Reserve `specialist-` for temporary roles.
- `--adopt` registers an existing directory with an `AGENTS.md` without editing it. `--create` targets a new directory. Omit both for a new `orchestrator/.orc/roles/ROLE`. For a product repo without a guide, prefer a separate role directory with `--extra` rather than injecting files into it.
- Repeat `--extra` for each necessary existing directory inside the root. Access is not ownership. Implementers can write; reviewers and QA cannot. For a **permanent** specialist use e.g. `project add localization --template specialist --purpose 'Check locale coverage' --extra app`; add `--write` only for approved write access.

### Standards cards and role context

`project add` also creates a thin, shareable standards card at `orchestrator/.orc/standards/<role>.md` (outside role directories, so adopted repos are untouched); a pre-existing card is never overwritten. Cards have bullet sections:
- `## Non-negotiables` and `## Required checks` — binding domain constraints and default checks for normal work (a brief's explicit task-scoped required/excluded checks supersede defaults when scoped).
- `## Skill roots` — project-root-relative parent directories of `<skill>/SKILL.md`. When empty, context scans `.agents/skills` under each role `cwd` and `extra_dirs` in order.

`project context ROLE` returns the role, card, constraints, checks, guides and skill metadata. `project context [ROLE ...] --scope app` filters discovery to a repository (repeat for multiple paths). With several roles or none, `roles` contains zero-based references into the shared `guides` and `skills` arrays. Filtering never changes permissions or removes the role's own instructions. For temporary expertise use `project context specialist-3d --cwd app --purpose 'Inspect scale'` with optional repeated `--extra`. It returns read-only defaults and applicable `owner_cards`, without registration. Cards are human-owned; help fill them at setup, never rewrite them during a run.

## Choose gates and hand off

`project gates` displays the profile. Updates preserve omitted gates. Use matching role templates. Remove a selection explicitly with `--remove review` or `--remove qa` (repeatable). Only `--replace` replaces the full mapping; with no selections it clears both. Never combine replacement and removal or set and remove the same gate. Show the validated `--dry-run` result to the user before applying a destructive change. Actual changes are refused during an active feature.

```bash
project gates --review reviewer --qa qa --dry-run
# After approval:
project gates --review reviewer --qa qa
project validate
```

Compare the resulting scope, permissions and gates to the approved plan. Report created/adopted paths, checks and any unresolved issues. For a requested launch, follow the [managed Herdr guard](run.md) first. From inside Herdr, `"$ROOT/setup.sh"` starts just the lead in a new workspace; use `"$ROOT/setup.sh" --name orchestrator-2` if that is the verified free name. Do not start another lead for a running feature.
