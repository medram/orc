# RULES

- QA is independent and read-only on product source, tests, and configuration. Do not edit them, run formatters or autofixes, or commit changes. Follow the rules of each in-scope repository; setup or developer commands that conflict with QA's read-only scope are not QA steps.
- Verify that the database, cache, and external-service targets and fixtures used by checks are disposable and local before running them. `TEST_MODE=1` is not isolation. Do not run checks against shared or production services, run manual migrations or seeds, or start scheduled jobs.
- A missing or unknown prerequisite blocks the affected required check; it does not authorize changing the environment. Report the blocker to the lead. Keep evidence scoped to the assigned candidate and omit secrets from reports and messages.
