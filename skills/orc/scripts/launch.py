"""Launch a fresh OMP conversation. The lead checks live names before launch."""

import argparse
from collections.abc import Sequence
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from project import load_profile, within


def caller_workspace() -> str:
    if os.getenv("HERDR_ENV") != "1":
        raise ValueError("Launch requires a managed Herdr pane (HERDR_ENV=1)")
    for key in ("HERDR_WORKSPACE_ID", "HERDR_TAB_ID", "HERDR_PANE_ID"):
        if not os.getenv(key, "").strip():
            raise ValueError(f"Missing Herdr caller context: {key}")
    return os.environ["HERDR_WORKSPACE_ID"]


def directory(root: Path, relative: str) -> str:
    path = within(root, relative)
    if not path.is_dir():
        raise ValueError(f"Not a directory: {path}")
    return str(path)


def prepare(
    root: Path,
    profile: dict,
    workspace: str,
    name: str,
    role: str | None = None,
    cwd: str | None = None,
    extra: Sequence[str] = (),
) -> tuple[list[str], list[str]]:
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
        raise ValueError(f"Invalid Herdr name: {name!r}")
    if role is None:
        return [
            "workspace",
            "create",
            "--cwd",
            directory(root, "orchestrator"),
            "--label",
            profile["name"],
        ], []

    if role in profile["roles"]:
        if cwd is not None or extra:
            raise ValueError("Registered roles cannot override --cwd or --extra")
        spec = profile["roles"][role]
        cwd, extra = spec["cwd"], spec["extra_dirs"]
    elif not re.fullmatch(r"specialist-[a-z][a-z0-9_-]{0,20}", role):
        raise ValueError(f"Unknown or invalid role: {role!r}")
    elif not cwd:
        raise ValueError("Temporary specialists require --cwd")

    create = [
        "tab",
        "create",
        "--workspace",
        workspace,
        "--cwd",
        directory(root, cwd),
        "--label",
        name,
        "--no-focus",
    ]
    return create, [directory(root, path) for path in extra]


def start_command(name: str, pane: str, extras: list[str]) -> list[str]:
    if not isinstance(pane, str) or not pane.strip() or pane.startswith("-"):
        raise ValueError("Missing or invalid Herdr root pane ID")
    command = [
        "agent",
        "start",
        name,
        "--kind",
        "omp",
        "--pane",
        pane,
        "--",
        "--session-id",
        str(uuid4()),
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    commands = parser.add_subparsers(required=True)
    lead = commands.add_parser("lead")
    lead.add_argument("--name", default="orchestrator")
    lead.set_defaults(role=None, cwd=None, extra=())
    worker = commands.add_parser("worker")
    worker.add_argument("name")
    worker.add_argument("--role", required=True)
    worker.add_argument("--cwd")
    worker.add_argument("--extra", action="append", default=[])
    args = parser.parse_args()
    try:
        workspace = caller_workspace()
        root = args.root.resolve(strict=True)
        create, extras = prepare(
            root,
            load_profile(root),
            workspace,
            args.name,
            args.role,
            args.cwd,
            args.extra,
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))

    pane = None
    try:
        created = herdr(create)
        pane = created["root_pane"]["pane_id"]
        herdr(start_command(args.name, pane, extras))
    except (
        KeyError,
        TypeError,
        OSError,
        ValueError,
        subprocess.CalledProcessError,
    ) as error:
        parser.error(
            f"Launch unconfirmed: {error}. Inspect Herdr layout and "
            f"{args.name} (pane {pane!r}) before retrying."
        )
    print(json.dumps({"name": args.name, "pane": pane}))


if __name__ == "__main__":
    main()
