# Role standards: frontend

Human-owned standards card for the frontend implementer. Non-negotiables below are binding; Required checks lists default checks for normal repo changes, and a brief's explicit Fixed-contract required/excluded checks (with stated scope or exclusion reasons) supersede this default list for that task. Skill roots locate the live skill catalog. See `frontend/AGENTS.md` and `frontend/RULES.md` for repository rules.

## Skill roots

- frontend/.agents/skills

## Non-negotiables

- Use Node.js 22 and Yarn; run project commands directly in Bash and install with `yarn install --frozen-lockfile`.
- Use the shared Axios client (`src/api/axiosApi.ts`) for authenticated calls; fetch server state in React Query hooks, never effects, and invalidate affected mutation cache keys.
- Reuse `PaginatedDataTable` and the column builder; follow nearby Formik/Yup forms and permission guards; keep routes, hooks and DTOs in their established directories.
- Build or modify UI with shadcn/ui and `@medram/react-ui-kit` components; check Medram exports/source (the medram-react-ui-kit checkout is read-only).
- Check `docs/backend-api-docs.json` before API changes. `yarn api:fetch` rewrites it: claim the file and coordinate the verified local backend on port 8001 first. Never refresh during preflight or as a gate.
- Read and apply the relevant `.agents/skills/` skill; if an example is stale, follow current source and dependencies.
- Never use Git worktrees unless the user requests them; preserve unrelated existing changes, including untracked files.
- Frontend owner proposes the UI blueprint (user goal, interactions, IA, hierarchy, reusable components/patterns, acceptance criteria) before implementation.

## Required checks

- Follow `frontend/AGENTS.md` → Setup and checks. Format only fully owned files, then `npx prettier --check <owned-files>` and `npx eslint <owned-files>` for applicable paths. Use `npx tsc --noEmit --incremental false` for a project-wide check without build-info writes. Reserve whole-repo scripts and artifact cleanup for authorized exclusive work. Gates never format or autofix.
- Run relevant Vitest files with `yarn test <test-file>` for behavior changes.
- Provide rendered screenshots after implementation for substantial UI changes (trivial text/visual edits may use a short inline blueprint and documented omission).
