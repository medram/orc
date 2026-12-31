# Set up a project or add a permanent role

Setup is local. Do not start sessions to discover the project. Inspect the requested workspace, repository boundaries, existing launcher, guides, role directories, manifests and check commands. Identify the common root, not just the current repository. If `orchestrator/.orc/project.json` exists, validate it and propose only the requested delta. Do not change the roster or gates during a feature.

Use `ask` to confirm the proposed name, root, active worker limit (default 4, excluding lead), standing roles and independent gates. For each role show its purpose, template, adoption or new location, additional directories and write authority **before** creating it. Recommend review for implementation and QA for changed behavior. Confirm any optional project checks and when they apply; keep agreed project-specific instructions in the local lead guide, not the shared skill. Resolve conflicts with existing guides explicitly. Don't ask for facts already discovered or repeat decisions the user has made.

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

## Choose gates and hand off

`gates` **replaces** the entire mapping. Preserve every gate still required, even when adding just one. Use only matching role templates. Omit a flag only by explicit choice; skip the command entirely when unchanged.

```bash
project gates --review reviewer --qa qa
project validate
```

Compare the resulting scope, permissions and gates to the approved plan. Report created/adopted paths, checks and any unresolved issues. For a requested launch, follow the [managed Herdr guard](run.md) first. From inside Herdr, `"$ROOT/setup.sh"` starts just the lead in a new workspace; use `"$ROOT/setup.sh" --name orchestrator-2` if that is the verified free name. Do not start another lead for a running feature.
