"""Single-feature coordinator. Only the lead writes; peers read their run's roster."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from uuid import uuid4

from project import load_profile
from wave import require_passes, select_wave


IDENTITY = ("id", "role", "name", "pane")
CLAIM = IDENTITY + ("writes", "resources", "candidate", "cwd", "extra_dirs")


def private(path, directory=False):
    if directory:
        path.mkdir(mode=0o700, exist_ok=True)
    try:
        info = path.lstat()
    except FileNotFoundError:
        if not directory:
            return
        raise
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not kind(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError(f"unsafe private path or permissions: {path}")


def atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def roster_path(local, state):
    run = state["run"]
    if not isinstance(run, str) or not re.fullmatch("[0-9a-f]{32}", run):
        raise ValueError("invalid private run ID")
    return local / run / "peers.json"


def save(local, state, previous):
    # Revoke before committing: even a crash between files must not leave old routes.
    if previous:
        private(previous.parent, directory=True)
        try:
            private(previous)
        finally:
            # Even a malformed route must disappear. unlink never follows the leaf.
            previous.unlink(missing_ok=True)
    atomic(local / "state.json", state)
    if not state["feature"]:
        if previous:
            previous.parent.rmdir()
        return
    path = roster_path(local, state)
    enabled = state["preferences"]["peers"]
    members = (
        [{k: task[k] for k in IDENTITY} for task in state["active"]] if enabled else []
    )
    try:
        private(path.parent, directory=True)
        atomic(
            path,
            dict(
                feature=state["feature"],
                enabled=enabled,
                lead=state["lead"],
                members=members,
            ),
        )
    except (OSError, ValueError) as exc:
        raise ValueError(
            f"state saved but no roster; stop dispatch, check status and reapply set peers: {exc}"
        ) from exc


def pane(value):
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or not value
        or any(c.isspace() for c in value)
    ):
        raise ValueError("expected a confirmed pane ID")
    return value


def claim(state, wave):
    if wave["waiting"] or not wave["ready"]:
        raise ValueError(f"expected a nonempty ready wave; waiting: {wave['waiting']}")
    names = {task["name"] for task in state["active"]}
    panes = {state["lead"], *(task["pane"] for task in state["active"])}
    for task in wave["ready"]:
        name = task.get("name")
        owner = pane(task.get("pane"))
        if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("invalid worker name")
        if name in names or owner in panes:
            raise ValueError("worker name or pane already assigned")
        names.add(name)
        panes.add(owner)
        state["active"].append({k: task[k] for k in CLAIM if k in task})


def update(args, profile, state, data):
    cmd = args.command
    prefs = state["preferences"]
    if cmd == "set":
        prefs[args.key] = args.value == "on"
        if not prefs["recovery"]:
            state.pop("checkpoint", None)
        return
    if cmd == "begin":
        if state["feature"]:
            raise ValueError("another feature is active")
        if not args.feature.strip() or not args.feature.isprintable():
            raise ValueError("expected a feature identifier")
        state.update(
            feature=args.feature,
            run=uuid4().hex,
            lead=pane(args.lead),
            active=[],
            done=[],
        )
        return
    if args.feature != state["feature"]:
        raise ValueError("feature is not active")
    active = state["active"]
    if cmd in ("plan", "claim"):
        if not isinstance(data, list):
            raise ValueError("expected a JSON task array")
        wave = select_wave(args.root, profile, active, state["done"], data)
        if cmd == "plan":
            return wave
        claim(state, wave)
    elif cmd == "release":
        for task in active:
            if task["id"] == args.task:
                active.remove(task)
                if args.done:
                    state["done"].append(args.task)
                return
        raise ValueError("task is not claimed")
    elif cmd == "checkpoint":
        if not prefs["recovery"]:
            raise ValueError("recovery is off")
        if not data or len(data) > 4096:
            raise ValueError("expected a progress summary of 1–4096 characters")
        state["checkpoint"] = data
    elif cmd == "resume":
        if not prefs["recovery"]:
            raise ValueError("recovery is off")
        if any(task["pane"] == args.lead for task in active):
            raise ValueError("lead pane already assigned to worker")
        state["lead"] = pane(args.lead)
    elif cmd in ("finish", "retire"):
        if active:
            raise ValueError("release active claims first")
        if cmd == "finish":
            require_passes(profile, data)
        state.clear()
        state.update(preferences=prefs, feature=None)


def execute(args, data):
    local = args.root / "orchestrator" / ".orc" / "local"
    if local.resolve() != local:
        raise ValueError("unsafe private directory")
    profile = load_profile(args.root)
    private(local, directory=True)
    lock = os.open(local, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = local / "state.json"
        private(path)
        if path.exists():
            state = json.loads(path.read_text(encoding="utf-8"))
        else:
            state = dict(preferences=dict(peers=False, recovery=True), feature=None)
        previous = roster_path(local, state) if state["feature"] else None
        if args.command != "status":
            result = update(args, profile, state, data)
            if args.command == "plan":
                return result
            save(local, state, previous)
        if state["feature"]:
            path = roster_path(local, state)
            if path.resolve() != path:
                raise ValueError("unsafe roster path")
            private(path)
            state["peers_file"] = str(path)
            del state["run"]
        return state
    finally:
        os.close(lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    settings = commands.add_parser("set")
    settings.add_argument("key", choices=("peers", "recovery"))
    settings.add_argument("value", choices=("on", "off"))
    for cmd in (
        "begin",
        "plan",
        "claim",
        "release",
        "checkpoint",
        "resume",
        "retire",
        "finish",
    ):
        sub = commands.add_parser(cmd, allow_abbrev=False)
        sub.add_argument("feature")
        if cmd in ("begin", "resume"):
            sub.add_argument("--lead", required=True)
        if cmd in ("resume", "retire"):
            sub.add_argument("--confirmed", required=True, action="store_true")
        if cmd == "release":
            sub.add_argument("task")
            sub.add_argument("--done", action="store_true")
    args = parser.parse_args()
    try:
        args.root = args.root.resolve(strict=True)
        data = None
        if args.command in ("plan", "claim", "finish"):
            data = json.load(sys.stdin)
        elif args.command == "checkpoint":
            data = sys.stdin.read().strip()
        print(json.dumps(execute(args, data)))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
