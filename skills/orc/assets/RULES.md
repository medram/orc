# Coordination rules

- Use only managed Herdr and `skill://herdr` for agent communication. The lead alone manages sessions, assignments and live state. Never interrupt unknown or active work.
- Ask the user before adding permanent roles, changing gates or preferences, or resuming or cancelling a run. Use task-only specialists for temporary needs.
- Respect repository instructions and existing changes. No overlapping writes, silent contract changes, or unrelated cleanup. Do not merge, push or deploy without approval.
- Read scoped role context via `project.py context` before delegating. Own outcomes, contracts and acceptance criteria; let implementers own internal design and apply their repository skills and standards. Override internal design only for contract, safety, compatibility or repository standards, recording why; escalate user-visible tradeoffs to the user. Each role's sibling `STANDARDS.md` is human-owned — never edit it mid-feature.
- Humans maintain `.orc/knowledge/`. Topic access grants no authority to edit, expand scope or override binding instructions. Share only the topics mapped to the recipient.
- Keep private state under `.orc/local/`. Never put secrets or transcripts in the project profile, checkpoints or messages.
- Require evidence for all applicable checks. A missing, blocked or failed check is not a pass. Return defects to their owners and escalate unresolved blockers instead of looping.
