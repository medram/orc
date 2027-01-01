"""Single-feature coordinator. Only the lead writes; peers read their run's roster."""

import argparse
import json
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

import acceptance
import metrics
import recovery
from acceptance import IDENTITY, gate_for, text
from candidate import Drift, digest, verify
from project import GATES, agent_name, load_profile, pane_id, set_preference
from storage import atomic, load_state, orphan_runs, private, read_private, unique_keys, workspace_lock
from wave import select_wave, slug


CLAIM = IDENTITY + (
    "writes", "resources", "candidate", "cwd", "extra_dirs", "purpose", "needs", "session", "fixes",
)
ERRORS = (OSError, ValueError, RuntimeError)


def roster_path(local, state):
    return local / state["run"] / "peers.json" if state["feature"] else None


def roster(state):
    if state["feature"] is None:
        return None
    enabled = state["preferences"]["peers"]
    members = [{k: t[k] for k in IDENTITY} for t in state["active"]] if enabled else []
    return dict(feature=state["feature"], enabled=enabled, lead=state["lead"], members=members)


def roster_status(path, expected):
    if path is None:
        return "not-required"
    try:
        private(path.parent, directory=True)
        actual = read_private(path)
    except FileNotFoundError:
        return "missing"
    except ERRORS:
        return "unsafe"
    return "consistent" if actual == expected and type(actual["enabled"]) is bool else "inconsistent"


def publish(path, contacts):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    private(path.parent, directory=True)
    atomic(path, contacts)


def save(local, state, previous, published):
    contacts = roster(state)
    # Only reuse a roster already read and verified under the workspace lock.
    if previous and contacts == published:
        atomic(local / "state.json", state)
        return
    # The old contact list must not survive a routing change, even if publication fails.
    local.mkdir(mode=0o700, exist_ok=True)
    private(local, directory=True)
    if previous:
        private(previous.parent, directory=True)
        previous.unlink(missing_ok=True)
    atomic(local / "state.json", state)
    if state["feature"]:
        try:
            publish(roster_path(local, state), contacts)
        except ERRORS as exc:
            raise ValueError(f"state saved but no roster; stop dispatch and diagnose: {exc}") from exc
    elif previous:
        try:
            previous.parent.rmdir()
        except OSError as exc:
            raise ValueError(f"feature cleared but cleanup incomplete; diagnose: {exc}") from exc


def _identity(task, names, panes):
    if not isinstance(task, dict):
        raise ValueError("expected a claimed task")
    slug(task.get("id"))
    agent_name(task.get("role"))
    name, owner = agent_name(task.get("name")), pane_id(task.get("pane"))
    if name in names or owner in panes:
        raise ValueError("worker name or pane already assigned")
    names.add(name)
    panes.add(owner)


def validate_state(state):
    if state["feature"] is None:
        return
    if "generation" not in state:
        raise ValueError("legacy or incomplete active run; reconcile with its original kit")
    if (not text(state["feature"], 4096) or not isinstance(state.get("run"), str)
            or not re.fullmatch("[a-f0-9]{32}", state["run"])
            or type(state["generation"]) is not int or state["generation"] < 1
            or not isinstance(state.get("profile"), str) or not re.fullmatch("[a-f0-9]{64}", state["profile"])
            or type(state.get("drifted")) is not bool):
        raise ValueError("invalid feature, run, generation or profile identity")
    if "checkpoint" in state:
        note = state["checkpoint"]
        if (not state["preferences"]["recovery"] or not isinstance(note, str)
                or not note.strip() or len(note) > 4096):
            raise ValueError("invalid checkpoint")
    if not isinstance(state.get("active"), list) or not isinstance(state.get("done"), list):
        raise ValueError("invalid assignments or completions")
    names, panes = set(), {pane_id(state.get("lead"))}
    for task in state["active"]:
        _identity(task, names, panes)
        if task.keys() - set(CLAIM):
            raise ValueError("unrecognized claim fields")
    ids = [slug(key) for key in state["done"]] + [t["id"] for t in state["active"]]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate task ID in state")
    if "delivery" not in state:
        raise ValueError("legacy active run; reconcile with its original kit")
    sessions = [t["session"] for t in state["active"] if "session" in t]
    if not all(text(session, 200) for session in sessions) or len(set(sessions)) != len(sessions):
        raise ValueError("invalid or already assigned worker session")
    acceptance.validate_records(state)
    recovery.validate(state)
    metrics.validate(state)


def validate_profile(root, profile, state):
    if state["feature"] is None:
        return
    if digest(profile) != state["profile"]:
        raise ValueError("project profile changed during this feature; restore the original profile")
    contract = state["contract"]
    expected = {k: v for k, v in profile["gates"].items() if k not in contract["excluded"]}
    if contract["gates"] != expected or len(state["active"]) > profile["max_workers"]:
        raise ValueError("run obligations conflict with project configuration")
    select_wave(root, profile, state["active"], state["done"], [])
    for task in state["active"]:
        gate = gate_for(profile, task)
        if gate and expected.get(gate) != task["role"]:
            raise ValueError("unconfigured gate assignment")
        if task.get("writes") and (task["id"] not in contract["required"]
                or not set(task["writes"]).issubset(state["writes"]) or state["manifest"]):
            raise ValueError("write claim inconsistent with delivery obligations")


def diagnose(root):
    """Report components independently; never create directories or publish contacts."""
    result = dict(profile_valid=False, state_valid=False, roster="unknown", cleanup=[], errors=[])
    try:
        profile = load_profile(root)
        result["profile_valid"] = True
    except ERRORS as exc:
        result["errors"].append(f"profile: {exc}")
    try:
        local, state = load_state(root)
        validate_state(state)
        result["state_valid"] = True
        result.update({key: state[key] for key in ("feature", "lead", "run", "generation") if key in state})
        result["active"] = [{k: t[k] for k in (*IDENTITY, "writes", "resources") if k in t}
                            for t in state.get("active", [])]
        if state["feature"]:
            result["delivery"] = {key: row["stage"] for key, row in state["delivery"].items()}
        result["cleanup"] = orphan_runs(local, state)
        result["roster"] = roster_status(roster_path(local, state), roster(state))
        if result["profile_valid"]:
            validate_profile(root, profile, state)
    except ERRORS as exc:
        result["errors"].append(f"runtime: {exc}")
    result["healthy"] = (not result["errors"] and not result["cleanup"]
                         and result["roster"] in ("consistent", "not-required"))
    return result


def check_lead(args, state):
    if state["feature"] is None:
        if args.run is not None or args.generation is not None:
            raise ValueError("stale leadership: feature is not active")
    elif args.run != state["run"] or args.generation != state["generation"]:
        raise ValueError("stale leadership: expected current --run and --generation")
    caller = os.environ.get("HERDR_PANE_ID")
    owner = args.lead if args.command in ("begin", "resume") else state.get("lead")
    if owner and caller and caller != owner:
        raise ValueError("caller is not the lead pane")


def assignment(state, task_id):
    for task in state["active"]:
        if task["id"] == task_id:
            return task
    raise ValueError("task is not claimed")


def update(args, profile, state, data):
    cmd = args.command
    prefs = state["preferences"]
    if cmd == "set":
        prefs[args.key] = args.value == "on"
        if not prefs["recovery"]:
            recovery.forget(state)
            state.pop("timing", None)
        elif args.key == "recovery":
            metrics.begin(state, partial=True)
        return
    if cmd == "begin":
        if state["feature"] is not None:
            raise ValueError("another feature is active")
        state.update(
            feature=args.feature, run=uuid4().hex, generation=1, lead=pane_id(args.lead),
            active=[], done=[], profile=digest(profile), contract=acceptance.contract(profile, args),
            writes=[], manifest=None, round=0, drifted=False, attempts={k: [] for k in acceptance.gate_names(profile)},
            delivery={}, findings={},
        )
        metrics.begin(state)
        return
    if args.feature != state["feature"]:
        raise ValueError("feature is not active")
    active = state["active"]
    if cmd == "approve":
        recovery.approve(args.root, profile, state, data)
    elif cmd in ("plan", "claim"):
        wave = select_wave(args.root, profile, active, state["done"], data)
        if cmd == "claim" and (wave["waiting"] or not wave["ready"]):
            raise ValueError(f"expected a nonempty ready wave; waiting: {wave['waiting']}")
        if cmd == "claim":
            recovery.check_claims(profile, state, wave["ready"], args.confirmed)
        acceptance.check_wave(args.root, profile, state, wave["ready"], claim=cmd == "claim")
        if cmd == "plan":
            return wave
        names = {t["name"] for t in active}
        panes = {state["lead"], *(t["pane"] for t in active)}
        for task in wave["ready"]:
            _identity(task, names, panes)
            active.append({k: task[k] for k in CLAIM if k in task})
            state["delivery"][task["id"]] = dict(stage="claimed", dispatches=0)
    elif cmd in ("release", "report", "dispatch", "delivery"):
        task = assignment(state, args.task)
        gate = gate_for(profile, task)
        record = state["delivery"][args.task]
        if cmd == "dispatch":
            if gate:
                verify(args.root, state)
            recovery.dispatch(record)
            metrics.dispatch(state, task)
            return task
        if cmd == "delivery":
            recovery.observe(state, task, gate, args)
            return
        if cmd == "report":
            if record["stage"] in ("claimed", "stopped"):
                raise ValueError("expected a dispatched gate handoff")
            acceptance.report(args.root, state, gate, task, data)
            metrics.close(state, task, "gate", args.route)
        else:
            if gate and args.done:
                raise ValueError("use report to accept a gate assignment")
            recovery.release(state, task, args.done, args.reason)
            metrics.close(state, task, "accepted" if args.done else "released", args.route)
        del state["delivery"][args.task]
    elif cmd == "amend":
        acceptance.amend(state, profile, args)
    elif cmd == "freeze":
        acceptance.freeze(args.root, state, data)
        state["drifted"] = False
    elif cmd == "checkpoint":
        if not prefs["recovery"]:
            raise ValueError("recovery is off")
        if not data or len(data) > 4096:
            raise ValueError("expected a progress summary of 1–4096 characters")
        state["checkpoint"] = data
    elif cmd == "resume":
        if not prefs["recovery"]:
            raise ValueError("recovery is off")
        state["lead"] = pane_id(args.lead)
        state["generation"] += 1
    elif cmd in ("finish", "retire"):
        if active:
            raise ValueError("release active claims first")
        if cmd == "finish":
            acceptance.finish(args.root, state)
        summary = recovery.summary(args.root, profile, state, "completed" if cmd == "finish" else "retired")
        state.clear()
        state.update(preferences=dict(profile["preferences"]), feature=None)
        return dict(state, summary=summary)


def execute(args, data):
    with workspace_lock(args.root):
        if args.command == "diagnose":
            return diagnose(args.root)
        local, state = load_state(args.root)
        validate_state(state)
        profile = load_profile(args.root)
        validate_profile(args.root, profile, state)
        if state["feature"] is None:
            state["preferences"] = dict(profile["preferences"])
        if args.command not in ("status", "progress"):
            check_lead(args, state)
        previous = roster_path(local, state)
        published = roster(state)
        health = roster_status(previous, published)
        leftovers = orphan_runs(local, state)
        if args.command == "repair":
            for name in leftovers:
                private(local / name, directory=True)
                (local / name).rmdir()  # Never remove files or nonempty directories.
            if previous and health != "consistent":
                publish(previous, published)
        elif leftovers or health not in ("consistent", "not-required"):
            if previous and health == "unsafe" and args.command not in ("status", "progress", "plan", "dispatch"):
                private(previous.parent, directory=True)
                previous.unlink(missing_ok=True)
            raise ValueError("incomplete publication or cleanup; stop dispatch, diagnose and repair")
        elif args.command == "progress":
            return recovery.summary(args.root, profile, state)
        elif args.command == "set" and state["feature"] is None:
            enabled = args.value == "on"
            set_preference(args.root, profile, args.key, enabled)
            state["preferences"][args.key] = enabled
        elif args.command != "status":
            try:
                result = update(args, profile, state, data)
            except Drift:
                if args.command != "plan":
                    state["drifted"] = True
                    atomic(local / "state.json", state)
                raise
            if args.command == "plan":
                return result
            validate_state(state)
            save(local, state, previous, published)
            if result is not None:
                return result
        if state["feature"]:
            state["peers_file"] = str(roster_path(local, state))
            state.pop("timing", None)  # Internal sampling windows; progress returns aggregates.
        return state


def _cli_gate_names():
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--root", required=True)
    known, _ = pre.parse_known_args()
    try:
        profile = load_profile(Path(known.root).resolve(strict=True))
    except (OSError, RuntimeError, ValueError):
        return list(GATES)
    return acceptance.gate_names(profile)


def main():
    gate_names = _cli_gate_names()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("diagnose")
    commands.add_parser("progress")
    for cmd in ("set", "begin", "amend", "approve", "plan", "claim", "dispatch", "delivery", "release", "freeze",
                "report", "checkpoint", "resume", "retire", "finish", "repair"):
        sub = commands.add_parser(cmd, allow_abbrev=False)
        sub.add_argument("--run")
        sub.add_argument("--generation", type=int)
        if cmd == "set":
            sub.add_argument("key", choices=("peers", "recovery"))
            sub.add_argument("value", choices=("on", "off"))
        elif cmd != "repair":
            sub.add_argument("feature")
        if cmd in ("begin", "resume"):
            sub.add_argument("--lead", required=True)
        if cmd in ("begin", "amend"):
            sub.add_argument("--revision", required=True)
            sub.add_argument("--require", action="append", required=cmd == "begin", default=[])
        if cmd == "begin":
            for gate in gate_names:
                sub.add_argument(f"--exclude-{gate}", dest=f"exclude_{gate}", metavar="REASON")
        if cmd == "amend":
            sub.add_argument("--include", choices=gate_names, action="append", default=[])
            sub.add_argument("--reason", required=True)
        if cmd in ("resume", "retire", "repair"):
            sub.add_argument("--confirmed", required=True, action="store_true")
        if cmd in ("claim", "delivery"):
            sub.add_argument("--confirmed", action="store_true")
        if cmd in ("release", "report", "dispatch", "delivery"):
            sub.add_argument("task")
        if cmd == "delivery":
            sub.add_argument("stage", choices=recovery.TRANSITIONS)
            sub.add_argument("--evidence", required=True)
            sub.add_argument("--result")
        if cmd in ("release", "report"):
            sub.add_argument("--route", choices=metrics.ROUTES)
        if cmd == "release":
            sub.add_argument("--done", action="store_true")
            sub.add_argument("--reason")
    args = parser.parse_args()
    try:
        args.root = args.root.resolve(strict=True)
        data = None
        if args.command in ("approve", "plan", "claim", "freeze", "report"):
            data = json.load(sys.stdin, object_pairs_hook=unique_keys)
        elif args.command == "checkpoint":
            data = sys.stdin.read().strip()
        print(json.dumps(execute(args, data)))
    except ERRORS as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
