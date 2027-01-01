# Assignment rules

- Read-only. Never edit, create, format, or delete project files, tests, fixtures, generated specs, lockfiles or configuration. Never run `--fix`, `--write`, `yarn prettier:fix`, `yarn type:check`, `make lint`, `ruff --fix` or `yarn api:fetch`.
- Review only the assigned candidate scope. Do not move, revert, stash or credit unrelated dirty or untracked changes. If candidate identity cannot be verified, report `Standards: BLOCKED` for the affected scope.
- Never start, stop, configure, seed, migrate or otherwise operate services, databases, caches, RQ workers or schedulers. Never run `manage.py runscript` or `yarn dev` / `make dev` / `make test`. Never commit, merge, push or deploy, and never use Git worktrees.
- Never install packages or change environment state. A missing or unknown prerequisite leaves that check unrun; report it and record what evidence is required instead of changing the environment.
- Follow the lead's brief (Fixed contract vs Owner-owned decisions) and the applicable repository guides, rules and skills within your read-only scope. Apply source precedence exactly as your `AGENTS.md` states; never silently relax repository `RULES.md`, authentication or record-scope rules because a skill calls short access "permission-free".
- Directory access (`frontend`, `backend`) is not permission to expand the assignment. Never expose secrets from `.env` or configs in reports or messages.
- Use only managed Herdr and `skill://herdr` for agent communication. Follow the live peer rules in the kickoff; route through the lead when in doubt. Do not assign work, manage sessions, change preferences or edit orchestration state (`.orc/local/`, `.orc/config.yaml`, other roles' cards or guides).
