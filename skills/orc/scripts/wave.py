"""Plan one priority-ordered wave and check the lead's completion evidence."""

import re
from pathlib import Path

from project import within


def select_wave(
    root: Path, profile: dict, active: list[dict], done: list[str], pending: list[dict]
) -> dict:
    def slug(value):
        if not isinstance(value, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]*", value
        ):
            raise ValueError(f"Invalid task ID: {value!r}")
        return value

    def strings(task, key):
        values = task.get(key, [])
        if not isinstance(values, list) or any(
            not isinstance(v, str) or not v.strip() for v in values
        ):
            raise ValueError(f"{key} must be a list of nonblank strings")
        return values

    def path(value):
        if (
            not isinstance(value, str)
            or not value.strip()
            or any(c in value for c in "*?[]")
        ):
            raise ValueError("Expected a literal project-relative path")
        return within(root, value)

    if not all(isinstance(group, list) for group in (active, done, pending)):
        raise ValueError("Expected arrays for active, done and pending")
    completed = {slug(item) for item in done}
    if len(completed) != len(done):
        raise ValueError("Duplicate completed task ID")
    seen = set()
    ready, waiting = [], {}
    writes, resources = set(), set()
    candidate = None

    # Replay existing reservations first; only selected tasks reserve more capacity.
    for running, tasks in ((True, active), (False, pending)):
        for task in tasks:
            if not isinstance(task, dict):
                raise ValueError("Expected a task object")
            key = slug(task.get("id"))
            if key in completed or key in seen:
                raise ValueError(f"Task ID already used: {key}")
            seen.add(key)
            role = task.get("role")
            if not isinstance(role, str):
                raise ValueError(f"{key}: missing role")
            spec = profile["roles"].get(role)
            claims = {path(value) for value in strings(task, "writes")}
            scope = []
            if spec is None:
                if not re.fullmatch(r"specialist-[a-z0-9][a-z0-9_-]{0,20}", role):
                    raise ValueError(f"{key}: unknown role {role}")
                purpose = task.get("purpose")
                if not running and (
                    not isinstance(purpose, str) or not purpose.strip()
                ):
                    raise ValueError(f"{key}: specialist requires a purpose")
                scope = [
                    path(task.get("cwd")),
                    *(path(d) for d in strings(task, "extra_dirs")),
                ]
                gate = False
            else:
                gate = spec["template"] in ("reviewer", "qa")
                if claims:
                    if gate or not spec["write"]:
                        raise ValueError(f"{key}: {role} is read-only")
                    scope = [
                        within(root, d) for d in (spec["cwd"], *spec["extra_dirs"])
                    ]
            if any(not any(p.is_relative_to(d) for d in scope) for p in claims):
                raise ValueError(f"{key}: write outside {role} scope")
            exclusive = set(strings(task, "resources"))
            needs = [slug(item) for item in strings(task, "needs")]
            revision = task.get("candidate") if gate else None
            if gate and (not isinstance(revision, str) or not revision.strip()):
                raise ValueError(f"{key}: gate requires a candidate")

            missing = [item for item in needs if item not in completed]
            if missing:
                reason = "Waiting for: " + ", ".join(missing)
            elif not running and len(active) + len(ready) >= profile["max_workers"]:
                reason = "Worker limit reached"
            elif (gate and writes) or (claims and candidate):
                reason = "Gates require a stable candidate without writers"
            elif gate and candidate and revision != candidate:
                reason = "Different gate candidate active"
            elif not resources.isdisjoint(exclusive):
                reason = "Exclusive resource in use"
            elif any(
                p.is_relative_to(q) or q.is_relative_to(p)
                for p in claims
                for q in writes
            ):
                reason = "Overlapping write scope"
            else:
                writes.update(claims)
                resources.update(exclusive)
                if gate:
                    candidate = revision
                if not running:
                    ready.append(task)
                continue

            if running:
                raise ValueError(f"Invalid active claim {key}: {reason}")
            waiting[key] = reason
    return {"ready": ready, "waiting": waiting}


def require_passes(profile: dict, result: dict) -> None:
    if not isinstance(result, dict):
        raise ValueError("Expected a completion object")
    for flag, gate, verdict in (
        ("implementation", "review", "Review: PASS"),
        ("behavior", "qa", "QA: PASS"),
    ):
        if not isinstance(result.get(flag), bool):
            raise ValueError(f"{flag} must be a boolean")
        role = profile["gates"].get(gate)
        if not role or not result[flag]:
            continue
        candidate = result.get("candidate")
        if not isinstance(candidate, str) or not candidate.strip():
            raise ValueError("Required gates need a nonblank candidate")
        reports = result.get("reports")
        report = reports.get(gate) if isinstance(reports, dict) else None
        if (
            not isinstance(report, dict)
            or report.get("role") != role
            or report.get("candidate") != candidate
        ):
            raise ValueError(f"Expected {gate} report from {role} for {candidate}")
        evidence = report.get("evidence")
        if (
            report.get("verdict") != verdict
            or not isinstance(evidence, str)
            or not evidence.strip()
        ):
            raise ValueError(f"{gate} requires {verdict} with evidence")
