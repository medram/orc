"""Plan one priority-ordered wave against existing claims."""

import re
from pathlib import Path

from project import KNOWLEDGE, agent_name, pane_id, within, worker_scope


def slug(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]*", value
    ):
        raise ValueError(f"Invalid task ID: {value!r}")
    return value


def select_wave(
    root: Path, profile: dict, active: list[dict], done: list[str], pending: list[dict]
) -> dict:
    root = root.resolve()
    knowledge = root / KNOWLEDGE

    def strings(task, key):
        values = task.get(key, [])
        if not isinstance(values, list) or any(
            not isinstance(v, str) or not v.strip() for v in values
        ):
            raise ValueError(f"{key} must be a list of nonblank strings")
        return values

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
            scope = worker_scope(
                root, profile, role, task.get("cwd"), strings(task, "extra_dirs")
            )
            spec = profile["roles"].get(role)
            if spec is None and not running and "purpose" not in task:
                raise ValueError(f"{key}: specialist requires a purpose")
            if "name" in task:
                agent_name(task["name"])
            if "pane" in task:
                pane_id(task["pane"])
            for field, limit in (("purpose", 500), ("session", 200)):
                if field in task:
                    value = task[field]
                    if (
                        not isinstance(value, str)
                        or not value.strip()
                        or not value.isprintable()
                        or len(value) > limit
                    ):
                        raise ValueError(f"{key}: invalid {field} (max {limit} characters)")

            gate = spec is not None and (
                spec["template"] in ("reviewer", "qa") or role in profile["gates"].values()
            )
            claims = [within(root, p, task=True) for p in strings(task, "writes")]
            if claims and spec is not None and (gate or not spec["write"]):
                raise ValueError(f"{key}: {role} is read-only")
            if any(not any(p.is_relative_to(d) for d in scope) for p in claims):
                raise ValueError(f"{key}: write outside {role} scope")
            if any(p.is_relative_to(knowledge) or knowledge.is_relative_to(p) for p in claims):
                raise ValueError(f"{key}: write claim overlaps human-owned knowledge")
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
                    if claims or spec is None:
                        task = task.copy()
                        if claims:
                            task["writes"] = [p.relative_to(root).as_posix() for p in claims]
                        if spec is None:
                            task["cwd"] = scope[0].relative_to(root).as_posix()
                            if "extra_dirs" in task:
                                task["extra_dirs"] = [
                                    p.relative_to(root).as_posix() for p in scope[1:]
                                ]
                    ready.append(task)
                continue

            if running:
                raise ValueError(f"Invalid active claim {key}: {reason}")
            waiting[key] = reason
    return {"ready": ready, "waiting": waiting}
