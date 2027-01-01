"""Private, run-scoped work records. No prompts, polling or replay."""

from graphlib import CycleError, TopologicalSorter

import metrics
from acceptance import IDENTITY, VERDICTS, gate_for, text
from candidate import Drift, verify
from project import agent_name, pane_id
from wave import select_wave, slug


SCOPE = ("role", "needs", "writes", "resources", "cwd", "extra_dirs", "purpose", "fixes")
PLAN_FIELDS = {*SCOPE, "objective", "deferred"}
TRANSITIONS = {
    "claimed": (),  # Only dispatch may cross the send boundary.
    "uncertain": ("uncertain", "submitted", "running", "blocked", "reported", "claimed", "stopped"),
    "submitted": ("uncertain", "running", "blocked", "reported", "stopped"),
    "running": ("blocked", "reported", "stopped"),
    "blocked": ("running", "reported", "stopped"),
    "reported": (),
    "stopped": (),
}


def _work_done(state):
    gates = {a["id"] for rows in state["attempts"].values() for a in rows}
    return set(state["done"]) - gates


def _graph(state, plan):
    if not isinstance(plan, dict) or len(plan) > 256:
        raise ValueError("expected at most 256 outstanding tasks")
    gate_roles = state["contract"]["gates"].values()
    known = set(plan) | _work_done(state) | {t["id"] for t in state["active"] if t["role"] not in gate_roles}
    graph = {}
    for key, row in plan.items():
        slug(key)
        if (not isinstance(row, dict) or row.keys() - PLAN_FIELDS or not text(row.get("objective"))
                or type(row.get("deferred", False)) is not bool):
            raise ValueError(f"{key}: expected a short objective and task scope only")
        agent_name(row.get("role"))
        if row["role"] in gate_roles or any(not text(row[k]) for k in ("purpose", "cwd") if k in row):
            raise ValueError(f"{key}: invalid work scope")
        _check_fixes(state, row)
        for field in ("needs", "resources", "extra_dirs", "writes"):
            values = row.get(field, [])
            if not isinstance(values, list) or any(not text(v, 4096) for v in values):
                raise ValueError(f"{key}: invalid {field}")
        needs = row.get("needs", [])
        if key in needs:
            raise ValueError(f"{key}: self-dependency")
        if len(set(needs)) != len(needs):
            raise ValueError(f"{key}: duplicate dependency")
        missing = set(needs) - known
        if missing:
            raise ValueError(f"{key}: unknown dependencies: {', '.join(sorted(missing))}")
        graph[key] = needs
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        raise ValueError("dependency cycle: " + " -> ".join(exc.args[1])) from None


def approve(root, profile, state, tasks):
    """Replace pending work only. Active scopes and accepted results are immutable."""
    if not state["preferences"]["recovery"]:
        raise ValueError("recovery is off")
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 256:
        raise ValueError("expected 1–256 pending work tasks")
    active = {t["id"] for t in state["active"]}
    used = active | set(state["done"]) | {a["id"] for rows in state["attempts"].values() for a in rows}
    plan = {k: v for k, v in state.get("plan", {}).items() if k in active}
    for task in tasks:
        if not isinstance(task, dict):
            raise ValueError("expected a work task")
        key = slug(task.get("id"))
        if key in used or key in plan:
            raise ValueError(f"task ID already used: {key}")
        # Validate even waiting work with the same scope rules as a real claim.
        normalized = select_wave(root, profile, [], [], [dict(task, needs=[])])["ready"][0]
        if gate_for(profile, normalized):
            raise ValueError("gates are assigned separately against a freeze")
        if "needs" in task:
            normalized["needs"] = task["needs"]
        else:
            del normalized["needs"]
        del normalized["id"]
        plan[key] = normalized
    required = state["contract"]["required"]
    missing = set(required) - used - plan.keys()
    if missing:
        raise ValueError("missing required tasks: " + ", ".join(sorted(missing)))
    additions = [key for key in plan if key not in required]
    if additions:
        if any(gate_for(profile, t) for t in state["active"]):
            raise ValueError("collect active gates before adding work")
        required.extend(additions)
        state["manifest"] = None
    state["plan"] = plan


def _matches(task, spec):
    return not spec.get("deferred") and all(task.get(k) == spec.get(k) for k in SCOPE)


def _check_fixes(state, task):
    fixes = task.get("fixes", [])
    if not isinstance(fixes, list) or len({slug(k) for k in fixes}) != len(fixes):
        raise ValueError("expected distinct finding IDs in fixes")
    for key in fixes:
        finding = state["findings"].get(key)
        if not finding or "resolved_by" in finding:
            raise ValueError(f"{key}: expected an open finding")
        owner = state.get("results", {}).get(finding["owner"])
        if owner and task["role"] != owner["role"]:
            raise ValueError(f"{key}: return the correction to the original owner role")


def check_claims(profile, state, tasks, confirmed):
    busy = {issue for t in state["active"] for issue in t.get("fixes", [])}
    has_gate = any(gate_for(profile, t) for t in (*state["active"], *tasks))
    for task in tasks:
        key = task["id"]
        gate = gate_for(profile, task)
        if not gate and state["preferences"]["recovery"]:
            spec = state.get("plan", {}).get(key)
            if not spec or not _matches(task, spec):
                raise ValueError(f"{key}: approve the complete pending plan and exact scope before claiming")
        _check_fixes(state, task)
        for issue in task.get("fixes", []):
            if escalated(state["findings"][issue]) and not confirmed:
                raise ValueError(f"{issue}: escalate to the user before another correction (--confirmed)")
            if has_gate or issue in busy:
                raise ValueError(f"{issue}: collect gates and prior corrections first")
            busy.add(issue)


def dispatch(record):
    if record["stage"] != "claimed" or record["dispatches"] >= 2:
        raise ValueError("already dispatched; reconcile delivery before any retry")
    # Commit uncertainty BEFORE returning permission to send. A crash on either
    # side of Herdr submission can never turn this into an unprompted claim.
    record.update(stage="uncertain", dispatches=record["dispatches"] + 1)
    record.pop("evidence", None)


def observe(state, task, gate, args):
    record = state["delivery"][task["id"]]
    stage = args.stage
    if stage not in TRANSITIONS[record["stage"]] or not text(args.evidence):
        raise ValueError("invalid delivery transition or missing single-line evidence")
    if stage in ("claimed", "stopped") and not args.confirmed:
        raise ValueError("confirm non-delivery or stopped activity with --confirmed")
    if stage == "claimed" and record["dispatches"] >= 2:
        raise ValueError("retry exhausted; escalate and reconcile the worker")
    if stage == "reported" and not gate:
        if not text(args.result):
            raise ValueError("expected a single-line deliverable summary with --result")
    elif args.result is not None:
        raise ValueError("only reported work takes --result")
    record["stage"] = stage
    if state["preferences"]["recovery"]:
        record["evidence"] = args.evidence
        if args.result:
            record["result"] = args.result
        if stage == "blocked":
            record["last_blocker"] = args.evidence


def release(state, task, done, reason):
    key = task["id"]
    record = state["delivery"][key]
    if done:
        if record["stage"] != "reported" or reason is not None:
            raise ValueError("accept only inspected reported work")
        spec = state.get("plan", {}).pop(key, {})
        if state["preferences"]["recovery"] and "result" in record:
            result = {k: task[k] for k in (*IDENTITY, "session", "writes", "needs", "fixes") if k in task}
            if spec:
                result["objective"] = spec["objective"]
            result.update({k: v for k, v in record.items() if k != "stage"})
            state.setdefault("results", {})[key] = result
        for issue in task.get("fixes", []):
            finding = state["findings"][issue]
            finding.update(correction=key, awaiting_check=True)
            state["manifest"] = None
        state["done"].append(key)
        state.get("changes", {}).pop(key, None)
    elif record["stage"] not in ("claimed", "stopped", "reported"):
        raise ValueError("reconcile delivery and confirm stopped work before releasing")
    elif record["stage"] in ("reported", "stopped"):
        if record["stage"] == "reported" and not text(reason):
            raise ValueError("give a --reason for rejecting a handoff")
        if key in state.get("plan", {}):
            state.setdefault("changes", {})[key] = reason if record["stage"] == "reported" else record["evidence"]
    state["active"].remove(task)


def forget(state):
    for field in ("checkpoint", "plan", "results", "changes"):
        state.pop(field, None)
    for record in state.get("delivery", {}).values():
        for key in ("result", "evidence", "last_blocker"):
            record.pop(key, None)
    for finding in state.get("findings", {}).values():
        for key in ("summary", "resolution"):
            finding.pop(key, None)


def validate(state):
    active = {task["id"]: task for task in state["active"]}
    delivery = state["delivery"]
    if not isinstance(delivery, dict) or delivery.keys() != active.keys():
        raise ValueError("delivery records must match active claims")
    enabled = state["preferences"]["recovery"]
    if not enabled and state.keys() & {"plan", "results", "changes"}:
        raise ValueError("recovery data present while disabled")
    for record in delivery.values():
        if (not isinstance(record, dict) or not isinstance(record.get("stage"), str)
                or record["stage"] not in TRANSITIONS or type(record.get("dispatches")) is not int
                or not (0 if record["stage"] == "claimed" else 1) <= record["dispatches"] <= 2
                or record.keys() - {"stage", "dispatches", "evidence", "result", "last_blocker"}
                or any(not enabled or not text(record[k]) for k in record.keys() - {"stage", "dispatches"})
                or ("result" in record and record["stage"] != "reported")):
            raise ValueError("invalid delivery record")
    results = state.get("results", {})
    if not isinstance(results, dict) or not results.keys() <= _work_done(state):
        raise ValueError("invalid accepted tasks")
    for key, row in results.items():
        if (not isinstance(row, dict) or row.get("id") != key or not text(row.get("result"))
                or not text(row.get("evidence")) or type(row.get("dispatches")) is not int
                or not 1 <= row["dispatches"] <= 2):
            raise ValueError("invalid accepted result")
        agent_name(row.get("role"))
        agent_name(row.get("name"))
        pane_id(row.get("pane"))
    plan = state.get("plan", {})
    _graph(state, plan)
    if not plan.keys() <= set(state["contract"]["required"]) - set(state["done"]):
        raise ValueError("plan conflicts with required work")
    for key in active.keys() & plan.keys():
        if not _matches(active[key], plan[key]):
            raise ValueError("active assignment differs from approved work")
        record = delivery[key]
        if record["stage"] == "reported" and not {"result", "evidence"} <= record.keys():
            raise ValueError("missing reported handoff")
        if record["stage"] == "stopped" and "evidence" not in record:
            raise ValueError("missing stopped-work evidence")
    changes = state.get("changes", {})
    if not isinstance(changes, dict) or not changes.keys() <= plan.keys() or not all(map(text, changes.values())):
        raise ValueError("invalid changes requested")


def escalated(finding):
    return finding["blocking"] and "resolved_by" not in finding and finding["failed_corrections"] >= 2


def summary(root, profile, state, outcome="active"):
    """A snapshot, not an authorization to dispatch or proof of completion."""
    if state["feature"] is None:
        return {"feature": None, "outcome": "idle"}
    contract = state["contract"]
    active = {t["id"]: {**t, **state["delivery"][t["id"]]} for t in state["active"]}
    plan = state.get("plan", {})
    for key in active.keys() & plan.keys():
        active[key]["objective"] = plan[key]["objective"]
    pending = [dict(spec, id=k) for k, spec in plan.items() if k not in active]
    unplanned = sorted(set(contract["required"]) - set(state["done"]) - plan.keys() - active.keys())
    escalations = {key for key, row in state["findings"].items() if escalated(row)}
    waiting, candidates = {}, []
    for task in pending:
        if task.get("deferred"):
            waiting[task["id"]] = "Approve the final scope"
        elif not escalations.isdisjoint(task.get("fixes", [])):
            waiting[task["id"]] = "User decision required"
        elif outcome == "active":
            candidates.append(task)
    wave = select_wave(root, profile, state["active"], state["done"], candidates)
    ready = [t["id"] for t in wave["ready"]]
    waiting.update(wave["waiting"])
    manifest = state["manifest"]
    drifted = state["drifted"]
    if manifest and not drifted and outcome == "active":
        try:
            verify(root, state)
        except Drift:
            drifted = True
    gates = {}
    for gate, role in contract["gates"].items():
        rows = state["attempts"][gate]
        row = rows[-1] if rows else {}
        if not row:
            status = "pending"
        elif drifted or not manifest or row["round"] != state["round"]:
            status = "stale"
        elif row["id"] in active:
            status = active[row["id"]]["stage"]
        elif "verdict" not in row:
            status = "abandoned"
        else:
            status = ("passed", "failed", "blocked")[VERDICTS[gate].index(row["verdict"])]
        gates[gate] = dict(row, role=role, status=status)
    blockers = {k: t["stage"] for k, t in active.items() if t["stage"] in ("uncertain", "blocked", "stopped")}
    if drifted:
        blockers.update({key: "stale candidate" for key, task in active.items() if "candidate" in task})
    blockers.update({v["id"]: v["status"] for v in gates.values() if v["status"] in ("failed", "blocked")})
    open_issues = [k for k, v in state["findings"].items() if v["blocking"] and "resolved_by" not in v]
    if outcome != "active":
        action = None
    elif ready:
        action = "claim"
    elif active.keys() - blockers.keys():
        action = "collect" if not any(t["stage"] == "claimed" for t in active.values()) else "dispatch"
    elif active:
        action = "reconcile"
    elif escalations and not all(state["findings"][key].get("awaiting_check") for key in escalations):
        action = "escalate"
    elif waiting or unplanned:
        action = "approve" if state["preferences"]["recovery"] else "plan"
    elif drifted or (not manifest and (gates or state["writes"])):
        action = "freeze"
    elif blockers:
        action = "resolve"
    elif any(g["status"] != "passed" for g in gates.values()):
        action = "gates"
    else:
        action = "finish"
    stalled = action in ("reconcile", "escalate", "approve", "resolve") or (drifted and action == "freeze")
    return dict(feature=state["feature"], run=state["run"], generation=state["generation"], lead=state["lead"],
                outcome=outcome, recovery=state["preferences"]["recovery"], revision=contract["revision"],
                pending=pending, active=active, ready=ready, waiting=waiting, unplanned=unplanned,
                accepted={k: state.get("results", {}).get(k) for k in sorted(_work_done(state))},
                changes=state.get("changes", {}), stalled=stalled, blockers=blockers, drifted=drifted,
                candidate=manifest["id"] if manifest else None, round=state["round"], gates=gates,
                excluded=contract["excluded"], findings=state["findings"], open_issues=open_issues,
                escalate=sorted(escalations), next=action, checkpoint=state.get("checkpoint"),
                metrics=metrics.summary(state))
