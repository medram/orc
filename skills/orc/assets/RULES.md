# Coordination rules

- Use only managed Herdr and `skill://herdr` for agent communication. The lead alone manages sessions, assignments and live state. Never interrupt unknown or active work.
- Ask the user before adding permanent roles, changing gates or preferences, or resuming or cancelling a run. Use task-only specialists for temporary needs.
- Respect repository instructions and existing changes. No overlapping writes, silent contract changes, or unrelated cleanup. Do not merge, push or deploy without approval.
- Keep private state under `.orc/local/`. Never put secrets or transcripts in the project profile, checkpoints or messages.
- Require evidence for all applicable checks. A missing, blocked or failed check is not a pass. Return defects to their owners and escalate unresolved blockers instead of looping.
