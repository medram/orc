# Role standards: backend

Human-owned standards card for the backend implementer. Non-negotiables below are binding; Required checks lists default checks for normal repo changes, and a brief's explicit Fixed-contract required/excluded checks (with stated scope or exclusion reasons) supersede this default list for that task. Skill roots locate the live skill catalog. See `backend/AGENTS.md` and `backend/RULES.md` for repository rules.

## Skill roots

- backend/.agents/skills

## Non-negotiables

- Follow Django Ninja structure: API mounted at `/api/v1/` with JWT auth (`app/api.py`); start from the owning module's router, schemas and filters, and read the matching `.agents/skills/` skill first.
- Preserve authentication, action permissions and record scope unless explicitly tasked otherwise; `@requires_permissions` is not a substitute for scoping list queries, detail lookups or write targets, and client filters must not widen scope.
- For access changes, verify allowed and denied requests, including cross-scope cases where applicable.
- `/shorts/` endpoints stay lightweight, read-only lookups with JWT auth and existing access checks/record scope, returning only fields the caller needs.
- Verify DB, Redis and external-service targets before running commands: use disposable local services only, and stop/get explicit approval before touching shared or production services.
- Keep scheduling off for local API checks (`make dev ENABLE_TASKS_SCHEDULING=0`); never run migrations, `make sync_dbseeds`, `manage.py runscript` or RQ workers/schedulers without verifying targets and explicit authorization.
- Never use Git worktrees unless the user requests them; preserve unrelated existing changes.

## Required checks

- Run non-rewriting `poetry run ruff check <paths>` and `poetry run ruff format --check <paths>` on changed paths; `make lint` rewrites files and must not be a gate step.
- Run `make test <path>` for affected behavior and its callers — note `TEST_MODE=1` does not isolate the database, so verify a disposable target first.
- Use `make mypy` or `make ty` for type checks when relevant; verify allowed/denied API behavior for permission or scope changes.
