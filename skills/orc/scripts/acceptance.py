"""Run obligations and gate evidence. The lead interprets evidence, not its identity."""

from pathlib import Path
import re

from candidate import capture, digest, verify
from project import GATES, agent_name, gate_key, pane_id
from wave import slug


VERDICTS = {
    "review": ("Review: PASS", "Review: CHANGES_REQUESTED", "Review: BLOCKED"),
    "qa": ("QA: PASS", "QA: FAIL", "QA: BLOCKED"),
}


def verdicts(gate):
    if gate in VERDICTS:
        return VERDICTS[gate]
    label = " ".join(part.capitalize() for part in re.split(r"[-_]", gate) if part)
    return (f"{label}: PASS", f"{label}: CHANGES_REQUESTED", f"{label}: BLOCKED")


def gate_names(profile):
    return list(dict.fromkeys((*GATES, *profile["gates"])))


IDENTITY = ("id", "role", "name", "pane")


def text(value, limit=500):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable() and len(value) <= limit


def contract(profile, args):
    excluded = {}
    for gate in gate_names(profile):
        reason = getattr(args, f"exclude_{gate}", None)
        if reason is not None:
            excluded[gate] = reason
    gates = {key: role for key, role in profile["gates"].items() if key not in excluded}
    missing = [gate for gate in gate_names(profile) if gate not in gates and gate not in excluded]
    if missing:
        flags = ", ".join(f"--exclude-{gate}" for gate in missing)
        raise ValueError(f"unconfigured gates require explicit exclusion reasons: {flags}")
    result = dict(revision=args.revision, required=args.require, gates=gates, excluded=excluded)
    validate_contract(result)
    return result


def validate_contract(value):
    if not isinstance(value, dict) or not text(value.get("revision")):
        raise ValueError("expected an acceptance contract revision")
    required = value.get("required")
    if not isinstance(required, list) or not required or len({slug(t) for t in required}) != len(required):
        raise ValueError("expected distinct required work IDs")
    gates, excluded = value.get("gates"), value.get("excluded")
    if not isinstance(gates, dict) or not isinstance(excluded, dict):
        raise ValueError("expected a role or an exclusion reason for each gate")
    for gate in (*gates, *excluded):
        gate_key(gate)
    if (not set(GATES) <= (gates.keys() | excluded.keys())
            or gates.keys() & excluded.keys()
            or not all(text(reason) for reason in excluded.values())):
        raise ValueError("expected a role or an exclusion reason for each gate")
    for role in gates.values():
        agent_name(role)
    if len(set(gates.values())) != len(gates):
        raise ValueError("gate assignments must use distinct roles")


def amend(state, profile, args):
    current = state["contract"]
    if state["active"] or args.revision == current["revision"] or not text(args.reason):
        raise ValueError("amendment requires no claims, a new revision and a reason")
    current.update(revision=args.revision, reason=args.reason)
    current["required"].extend(args.require)
    for gate in args.include:
        if gate not in profile["gates"]:
            raise ValueError(f"no configured {gate} role")
        current["gates"][gate] = profile["gates"][gate]
        current["excluded"].pop(gate, None)
    validate_contract(current)
    state["manifest"] = None


def _require_work(state):
    if state["active"]:
        raise ValueError("release active claims first")
    missing = set(state["contract"]["required"]) - set(state["done"])
    if missing:
        raise ValueError(f"unfinished required tasks: {', '.join(sorted(missing))}")


def freeze(root, state, scope):
    _require_work(state)
    state["manifest"] = capture(root, state["contract"], scope, state["writes"])
    state["round"] += 1


def gate_for(profile, task):
    role = task["role"]
    return next((gate for gate, assigned in profile["gates"].items() if assigned == role), None)


def check_wave(root, profile, state, ready, *, claim):
    current = state["contract"]
    used = {row["id"] for rows in state["attempts"].values() for row in rows}
    busy = {gate_for(profile, task) for task in state["active"]}
    candidate = None
    for task in ready:
        key = task["id"]
        if key in used:
            raise ValueError(f"gate attempt ID already used: {key}")
        gate = gate_for(profile, task)
        if gate:
            if key in current["required"] or gate in busy or current["gates"].get(gate) != task["role"]:
                raise ValueError(f"expected one independent assignment for required gate {gate}")
            busy.add(gate)
            if candidate is None:
                candidate = verify(root, state)
            if task["candidate"] != candidate:
                raise ValueError("gate must use the frozen candidate ID")
            if claim:
                rows = state["attempts"][gate]
                assignment = {field: task[field] for field in (*IDENTITY, "session") if field in task}
                rows.append(dict(assignment, candidate=candidate, attempt=len(rows) + 1, round=state["round"]))
        elif "candidate" in task:
            raise ValueError("only gates may claim a candidate")
        elif claim and task.get("writes"):
            # An abandoned writer still owes its handoff and its paths remain in scope.
            if key not in current["required"]:
                current["required"].append(key)
            if "review" in profile["gates"]:
                current["gates"]["review"] = profile["gates"]["review"]
                current["excluded"].pop("review", None)
            state["writes"] = sorted(set(state["writes"]).union(task["writes"]))
            state["manifest"] = None


def _findings(state, gate, task, data):
    """Only the originating gate may close a finding. A recheck isn't a correction."""
    passed, failed, blocked = verdicts(gate)
    verdict = data["verdict"]
    rows, resolves = data.get("findings", []), data.get("resolves", {})
    if not isinstance(rows, list) or not isinstance(resolves, dict):
        raise ValueError("expected findings array and resolution evidence by ID")
    if verdict == blocked:
        if rows or resolves:
            raise ValueError("a blocked gate cannot attest to findings")
        return

    issues = state["findings"]
    remember = state["preferences"]["recovery"]
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or row.keys() != {"id", "owner", "summary", "blocking"}
                or not text(row["summary"]) or type(row["blocking"]) is not bool):
            raise ValueError("expected finding ID, owner task, summary and blocking flag")
        key, owner = slug(row["id"]), slug(row["owner"])
        if key in seen or owner not in state["done"] or owner not in state["contract"]["required"]:
            raise ValueError("expected distinct findings with accepted work owners")
        seen.add(key)
        if key not in issues:
            issues[key] = dict(gate=gate, owner=owner, blocking=row["blocking"], source=task["id"],
                               candidate=task["candidate"], failed_corrections=0)
        issue = issues[key]
        if ("resolved_by" in issue or issue["gate"] != gate or issue["owner"] != owner
                or issue["blocking"] != row["blocking"]):
            raise ValueError(f"{key}: cannot change finding identity, owner or severity")
        if issue.pop("awaiting_check", False):
            issue["failed_corrections"] += 1
        issue["last_seen"] = task["id"]
        if remember:
            issue["summary"] = row["summary"]
    for key, evidence in resolves.items():
        issue = issues.get(key)
        if (not issue or issue["gate"] != gate or key in seen or "resolved_by" in issue
                or not text(evidence)):
            raise ValueError(f"{key}: expected resolution evidence from its originating gate")
        issue.pop("awaiting_check", None)
        issue["resolved_by"] = task["id"]
        if remember:
            issue["resolution"] = evidence
    open_ids = {k for k, v in issues.items()
                if v["gate"] == gate and v["blocking"] and "resolved_by" not in v}
    if verdict == passed and open_ids:
        raise ValueError("resolve blocking findings with evidence: " + ", ".join(sorted(open_ids)))
    if verdict == failed and (not open_ids or not open_ids <= seen):
        raise ValueError("identify all remaining blocking findings and their original owners")


def report(root, state, gate, task, data):
    if not gate or not isinstance(data, dict):
        raise ValueError("expected a report for an active gate assignment")
    attempt = state["attempts"][gate][-1]
    fields = ("name", "pane", "role", "session", "candidate")
    if data.get("id", task["id"]) != task["id"] or any(data.get(key) != task.get(key) for key in fields):
        raise ValueError("report does not match the assigned worker and candidate")
    if data.get("verdict") not in verdicts(gate) or not text(data.get("evidence"), 4096):
        raise ValueError(f"expected a {gate} verdict and a single-line evidence summary")
    verify(root, state)
    _findings(state, gate, task, data)
    attempt.update(verdict=data["verdict"], evidence=data["evidence"])
    if attempt["verdict"] == verdicts(gate)[0]:
        state["done"].append(task["id"])
    state["active"].remove(task)


def finish(root, state):
    _require_work(state)
    if any(v["blocking"] and "resolved_by" not in v for v in state["findings"].values()):
        raise ValueError("unresolved blocking findings")
    gates = state["contract"]["gates"]
    if gates or state["writes"] or state["manifest"]:
        candidate = verify(root, state)
        for gate, role in gates.items():
            rows = state["attempts"][gate]
            if (not rows or rows[-1]["round"] != state["round"]
                    or rows[-1]["candidate"] != candidate or rows[-1]["role"] != role
                    or rows[-1].get("verdict") != verdicts(gate)[0]):
                raise ValueError(f"missing {verdicts(gate)[0]} for the current candidate")


def _hash(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def validate_records(state):
    """Check persisted evidence without reading any working-tree contents."""
    current = state.get("contract")
    validate_contract(current)
    writes = state.get("writes")
    if not isinstance(writes, list) or any(not text(p, 4096) or Path(p).is_absolute() or ".." in Path(p).parts for p in writes):
        raise ValueError("invalid write history")
    if type(state.get("round")) is not int or state["round"] < 0 or "manifest" not in state:
        raise ValueError("invalid candidate round")
    manifest = state["manifest"]
    if manifest is not None:
        if (not isinstance(manifest, dict) or not state["round"]
                or not isinstance(manifest.get("scope"), dict) or not manifest["scope"]
                or manifest.get("contract") != digest(current)
                or manifest.get("id") != digest({k: v for k, v in manifest.items() if k != "id"})):
            raise ValueError("invalid candidate manifest")
    attempts = state.get("attempts")
    if (not isinstance(attempts, dict) or not set(GATES) <= attempts.keys()
            or attempts.keys() != set(current["gates"]) | set(current["excluded"])):
        raise ValueError("invalid gate history")
    active = {t["id"]: t for t in state["active"]}
    required = set(current["required"])
    seen = set()
    for gate, rows in attempts.items():
        if not isinstance(rows, list):
            raise ValueError("invalid gate attempts")
        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                raise ValueError("invalid gate assignment")
            key = slug(row.get("id"))
            agent_name(row.get("name"))
            pane_id(row.get("pane"))
            if (key in seen or key in required or gate not in current["gates"]
                    or row.get("role") != current["gates"][gate]
                    or not _hash(row.get("candidate")) or type(row.get("attempt")) is not int
                    or row["attempt"] != index or type(row.get("round")) is not int
                    or not 1 <= row["round"] <= state["round"]
                    or ("session" in row and not text(row["session"], 200))):
                raise ValueError("inconsistent gate assignment")
            seen.add(key)
            if "verdict" in row or "evidence" in row:
                if row.get("verdict") not in verdicts(gate) or not text(row.get("evidence"), 4096):
                    raise ValueError("invalid recorded gate evidence")
            if (key in state["done"]) != (row.get("verdict") == verdicts(gate)[0]):
                raise ValueError("inconsistent gate completion")
            if key in active:
                if (index != len(rows) or "verdict" in row or row["round"] != state["round"]
                        or not manifest or row["candidate"] != manifest["id"]
                        or any(active[key].get(k) != row.get(k) for k in (*IDENTITY, "candidate", "session"))):
                    raise ValueError("gate assignment no longer matches its claim")
    for task in active.values():
        if task["role"] in current["gates"].values() and task["id"] not in seen:
            raise ValueError("missing active gate assignment")
    issues = state.get("findings")
    if not isinstance(issues, dict):
        raise ValueError("invalid findings")
    reports = {a["id"]: (gate, a) for gate, rows in attempts.items() for a in rows if "verdict" in a}
    accepted = required.intersection(state["done"])
    for key, issue in issues.items():
        slug(key)
        if (not isinstance(issue, dict) or not isinstance(issue.get("owner"), str)
                or issue["owner"] not in accepted or type(issue.get("blocking")) is not bool
                or type(issue.get("failed_corrections")) is not int or issue["failed_corrections"] < 0
                or type(issue.get("awaiting_check", False)) is not bool
                or ("correction" in issue and slug(issue["correction"]) not in accepted)
                or ((issue.get("awaiting_check") or issue["failed_corrections"]) and "correction" not in issue)
                or any(not state["preferences"]["recovery"] or not text(issue[k])
                       for k in ("summary", "resolution") if k in issue)):
            raise ValueError("invalid finding record")
        for field in ("source", "last_seen", "resolved_by"):
            if field == "resolved_by" and field not in issue:
                continue
            row = reports.get(slug(issue.get(field)))
            if (not row or row[0] != issue.get("gate")
                    or (field == "source" and row[1]["candidate"] != issue.get("candidate"))
                    or row[1]["verdict"] == verdicts(row[0])[2]
                    or (field != "resolved_by" and issue["blocking"] and row[1]["verdict"] != verdicts(row[0])[1])):
                raise ValueError("finding does not match the recorded gate report")
    for task in active.values():
        fixes = task.get("fixes", [])
        if not isinstance(fixes, list) or any(slug(k) not in issues or "resolved_by" in issues[k] for k in fixes):
            raise ValueError("invalid correction claim")
