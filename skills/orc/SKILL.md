---
name: orc
description: Coordinate OMP agents through Herdr. Use when asked to set up a project orchestrator, adopt or create a worker role, delegate a feature across agents (including with domain standards, ownership boundaries or preflight), bring in a one-off specialist, coordinate review and QA, toggle peer communication or recovery, or resume interrupted orchestration. Also use when the project's lead guide directs you here.
---

# Orc

Read only the relevant workflow (e.g. `skill://orc/references/run.md`):

- **“Set up orchestration here” / “add a permanent agent”** → [Setup and roles](references/setup.md). Never initialize or register a role as a side effect of delegation.
- **Lead a feature, get temporary expertise, change preferences, recover or retire a run** → [Run](references/run.md). Start with status and progress, not a new session. Approve pending work when recovery is on. Keep the run ID and generation; reconcile uncertain deliveries, never replay them. Require recorded handoffs and gate evidence against the frozen candidate.
- **Received a worker assignment** → [Peer brief](references/peer.md) only. Use the assignment's live roster, not another run's.
- **Explicitly requested disposable Herdr exercise** → [Live check](references/live-check.md). Not part of routine setup.

Use scoped role context. The lead owns the Fixed contract; workers own internal design.

Use the dedicated Python 3.10+ runtime `PY="$HOME/.agents/venvs/orc/bin/python"` and installed directory `KIT="$HOME/.agents/skills/orc"`. Run helpers with `"$PY" -B`, without activation or automatic installs. `ROOT` is the verified absolute project workspace containing `orchestrator/`, **not** the lead's cwd. For an existing project derive it from the resolved lead guide's directory and read that guide and `RULES.md` first. All project paths in profiles and tasks are relative to `ROOT`.

Look up facts with available tools. For unresolved **decisions**, use `ask` with recommendations (ask directly if unavailable); for interdependent choices use `skill://grilling` in rounds. Keep agent contact exclusively on managed Herdr. Follow project-specific checks and safeguards; never overwrite unrelated work or assume approval for worktrees, merge, push or deployment.
