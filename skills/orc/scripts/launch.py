"""Discover compatible workers or launch a fresh OMP conversation through Herdr."""

import argparse
from collections.abc import Sequence
import json
import os
from pathlib import Path
import subprocess
from uuid import UUID, uuid4

from project import agent_name, knowledge_for, load_profile, pane_id, within, worker_scope
from storage import load_state, workspace_lock


def caller_workspace() -> str:
    if os.getenv("HERDR_ENV") != "1":
        raise ValueError("Launch requires a managed Herdr pane (HERDR_ENV=1)")
    for key in ("HERDR_WORKSPACE_ID", "HERDR_TAB_ID", "HERDR_PANE_ID"):
        if not os.getenv(key, "").strip():
            raise ValueError(f"Missing Herdr caller context: {key}")
    return os.environ["HERDR_WORKSPACE_ID"]


def _launch_scope(root, profile, role, cwd, extra):
    scope = worker_scope(root, profile, role, cwd, extra)
    for topic in knowledge_for(root, profile, role):
        directory = root / topic["path"]
        if not any(directory.is_relative_to(path) for path in scope):
            scope.append(directory)
    return scope


def prepare(
    root: Path,
    profile: dict,
    workspace: str,
    name: str,
    role: str | None = None,
    cwd: str | None = None,
    extra: Sequence[str] = (),
) -> tuple[list[str], list[str]]:
    agent_name(name)
    if role is None:
        lead = within(root, "orchestrator")
        if not lead.is_dir():
            raise ValueError(f"Not a directory: {lead}")
        return [
            "workspace",
            "create",
            "--cwd",
            str(lead),
            "--label",
            profile["name"],
        ], []

    workdir, *extras = _launch_scope(root, profile, role, cwd, extra)
    create = [
        "tab",
        "create",
        "--workspace",
        workspace,
        "--cwd",
        str(workdir),
        "--label",
        name,
        "--no-focus",
    ]
    return create, [str(path) for path in extras]


def start_command(name: str, pane: str, extras: list[str], session: str) -> list[str]:
    command = [
        "agent",
        "start",
        name,
        "--kind",
        "omp",
        "--pane",
        pane_id(pane),
        "--",
        "--session-id",
        session,
    ]
    for path in extras:
        command.extend(["--add-dir", path])
    return command


def herdr(command: list[str]) -> dict:
    caller_workspace()
    output = subprocess.run(["herdr", *command], check=True, stdout=subprocess.PIPE)
    reply = json.loads(output.stdout)
    if (
        not isinstance(reply, dict)
        or reply.get("error")
        or not isinstance(reply.get("result"), dict)
    ):
        raise ValueError(f"Unconfirmed Herdr response to {command[0]} {command[1]}")
    return reply["result"]


def session_id(value):
    """Herdr reports either an OMP UUID or a timestamp_UUID.jsonl path."""
    if not isinstance(value, str):
        return None
    if value.endswith(".jsonl"):
        value = Path(value).stem.rsplit("_", 1)[-1]
    try:
        return str(UUID(value))
    except ValueError:
        return None


def _access_matches(pane, cwd, extras):
    info = herdr(["pane", "process-info", "--pane", pane])["process_info"]
    processes = info["foreground_processes"]
    if info["pane_id"] != pane or len(processes) != 1:
        return False
    proc = processes[0]
    argv = proc.get("argv")
    if proc.get("name") != "omp" or not isinstance(argv, list) or not argv:
        return False
    paths = []
    for index, flag in enumerate(argv):
        if flag == "--add-dir":
            if index + 1 == len(argv):
                return False
            paths.append(argv[index + 1])
        elif flag.startswith("--add-dir="):
            paths.append(flag.partition("=")[2])
    return all(paths) and {(cwd / p).resolve() for p in paths} == set(extras)


def _worker(row, workspace, role, scope, *, history=(), active=(), requested=None):
    name, pane = row.get("name"), pane_id(row["pane_id"])
    identity = row.get("agent_session")
    session = identity.get("value") if isinstance(identity, dict) else None
    status = row.get("agent_status")
    cwd, *extras = scope
    reasons = []
    if row.get("workspace_id") != workspace or pane == os.environ.get("HERDR_PANE_ID"):
        reasons.append("wrong workspace or caller pane")
    if not name or row.get("agent") != "omp":
        reasons.append("not a named OMP worker")
    else:
        agent_name(name)
    if any(t["name"] == name or t["pane"] == pane or (session and t.get("session") == session)
           for t in active):
        reasons.append("already claimed")
    if status not in ("idle", "done") or row.get("interactive_ready") is not True:
        reasons.append("not confirmed ready for input")
    if row.get("cwd") != str(cwd) or row.get("foreground_cwd") != str(cwd):
        reasons.append("working directory mismatch")
    if not session_id(session) or identity.get("agent", "omp") != "omp":
        reasons.append("unverified session")
    elif requested is not None:
        if session_id(session) != requested:
            reasons.append("requested session mismatch")
    else:
        prior = [t for t in history if t.get("session") == session]
        if not prior or any((t["name"], t["pane"], t["role"]) != (name, pane, role) for t in prior):
            reasons.append("no matching same-run role and session lineage")
    if not reasons and not _access_matches(pane, cwd, extras):
        reasons.append("foreground process or extra directories mismatch")
    result = dict(name=name, pane=pane, workspace=row.get("workspace_id"), role=role,
                  session=session, cwd=row.get("cwd"), status=status, eligible=not reasons, reasons=reasons)
    if not reasons:
        result["claim"] = dict(name=name, pane=pane, session=session, role=role)
    return result


def discover(root, profile, workspace, role, cwd, extra):
    """Suggest, never reset, prompt or acquire. Claim is still authoritative."""
    from state import validate_profile, validate_state

    scope = _launch_scope(root, profile, role, cwd, extra)
    caller = herdr(["pane", "current", "--current"])["pane"]
    if (caller["workspace_id"], caller["tab_id"], caller["pane_id"]) != (
            workspace, os.environ["HERDR_TAB_ID"], os.environ["HERDR_PANE_ID"]):
        raise ValueError("Herdr caller changed; reconcile the workspace")
    with workspace_lock(root):
        _, state = load_state(root)
        validate_state(state)
        validate_profile(root, profile, state)
        if state["feature"] and state["lead"] != caller["pane_id"]:
            raise ValueError("caller is not the lead pane")
    history = list(state.get("results", {}).values())
    for rows in state.get("attempts", {}).values():
        history.extend(row for row in rows if "verdict" in row)
    agents = herdr(["agent", "list"])["agents"]
    active = state.get("active", [])
    names = {row.get("name") for row in agents} | {task["name"] for task in active}
    name, n = role, 1
    while name in names:
        n += 1
        suffix = f"-{n}"
        name = role[:32 - len(suffix)] + suffix
    workers = [_worker(row, workspace, role, scope, history=history, active=active)
               for row in agents if row["workspace_id"] == workspace and row["pane_id"] != caller["pane_id"]]
    return dict(workspace=workspace, role=role, next_name=name, workers=workers)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    lead = commands.add_parser("lead")
    lead.add_argument("--name", default="orchestrator")
    lead.set_defaults(role=None, cwd=None, extra=())
    for kind in ("worker", "discover"):
        worker = commands.add_parser(kind)
        if kind == "worker":
            worker.add_argument("name")
        worker.add_argument("--role", required=True)
        worker.add_argument("--cwd")
        worker.add_argument("--extra", action="append", default=[])
    args = parser.parse_args()
    try:
        workspace = caller_workspace()
        root = args.root.resolve(strict=True)
        profile = load_profile(root)
        if args.command == "discover":
            print(json.dumps(discover(root, profile, workspace, args.role, args.cwd, args.extra)))
            return
        create, extras = prepare(
            root,
            profile,
            workspace,
            args.name,
            args.role,
            args.cwd,
            args.extra,
        )
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.error(str(error))

    pane = None
    requested = str(uuid4())
    try:
        created = herdr(create)
        pane = created["root_pane"]["pane_id"]
        live = herdr(start_command(args.name, pane, extras, requested))["agent"]
        if live.get("name") != args.name or live.get("pane_id") != pane:
            raise ValueError("started worker identity mismatch")
        scope = [Path(create[create.index("--cwd") + 1]), *map(Path, extras)]
        expected = workspace if args.role else created["root_pane"]["workspace_id"]
        result = _worker(live, expected, args.role, scope, requested=requested)
        result["requested_session"] = requested
    except (
        KeyError,
        TypeError,
        OSError,
        ValueError,
        subprocess.CalledProcessError,
        RuntimeError,
    ) as error:
        parser.error(
            f"Launch unconfirmed: {error}. Inspect Herdr layout and "
            f"{args.name} (pane {pane!r}, requested session {requested}) before retrying."
        )
    print(json.dumps(result))
    if not result["eligible"]:
        parser.error("launch identity or readiness unconfirmed; inspect the existing pane, do not relaunch")


if __name__ == "__main__":
    main()
